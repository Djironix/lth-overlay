"""Stream paketas: websocket klientas, OBS websocket v5 (netikras serveris), Streamlabs socket.io,
HTTP maršrutai (long-poll, kelio apsauga, live.json) ir Stream puslapis (offscreen)."""
import base64
import hashlib
import http.client
import json
import os
import socket
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from lth_overlays import obsws, streampkg, wsclient  # noqa: E402


# ====================================================================== netikras websocket serveris
class FakeWsServer:
    """Vieno kliento websocket serveris (stdlib). handler(conn) gauna _ServerConn."""

    def __init__(self, handler):
        self.handler = handler
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(4)
        self.port = self.sock.getsockname()[1]
        self.paths = []
        self.errors = []
        self._stop = False
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        self.sock.settimeout(0.2)
        while not self._stop:
            try:
                c, _ = self.sock.accept()
            except (socket.timeout, OSError):
                continue
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    def _one(self, c):
        try:
            conn = _ServerConn(c)
            self.paths.append(conn.path)
            self.handler(conn)
        except (OSError, ConnectionError, wsclient.WsError):
            pass
        except Exception as e:  # noqa: BLE001
            self.errors.append(e)
        finally:
            try:
                c.close()
            except OSError:
                pass

    def close(self):
        self._stop = True
        self.sock.close()


class _ServerConn:
    def __init__(self, c):
        self.c = c
        c.settimeout(5)
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = c.recv(4096)
            if not chunk:
                raise ConnectionError("eof")
            buf += chunk
        head, _, rest = buf.partition(b"\r\n\r\n")
        lines = head.decode().split("\r\n")
        self.path = lines[0].split(" ")[1]
        hdr = {k.strip().lower(): v.strip() for k, _, v in (ln.partition(":") for ln in lines[1:])}
        key = hdr["sec-websocket-key"]
        c.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Accept: {wsclient.accept_key(key)}\r\n\r\n").encode())
        self.buf = bytearray(rest)

    def send(self, obj):
        text = obj if isinstance(obj, str) else json.dumps(obj)
        self.c.sendall(wsclient.encode_frame(wsclient.OP_TEXT, text.encode(), mask=False))

    def close(self, code=1000):
        import struct
        self.c.sendall(wsclient.encode_frame(wsclient.OP_CLOSE, struct.pack("!H", code), mask=False))

    def recv(self, timeout=5.0):
        self.c.settimeout(timeout)
        while True:
            fr = wsclient.parse_frame(self.buf)
            if fr is not None:
                fin, op, payload, used = fr
                del self.buf[:used]
                if op == wsclient.OP_CLOSE:
                    raise ConnectionError("closed")
                if op == wsclient.OP_TEXT:
                    return payload.decode()
                continue
            chunk = self.c.recv(65536)
            if not chunk:
                raise ConnectionError("eof")
            self.buf += chunk


# ====================================================================== netikras OBS (obs-websocket v5)
class FakeObs:
    PASSWORD = "secret pw"
    SALT = "c2FsdA=="
    CHALLENGE = "Y2hhbGxlbmdl"

    def __init__(self, platform="windows", scenes=None, canvas=(1920, 1080)):
        self.platform = platform
        self.canvas = canvas
        self.scenes = scenes or {}  # vardas -> [{"sourceName", "sceneItemId"}]
        self.inputs = {}  # vardas -> (rūšis, nustatymai)
        self.sizes = {}  # šaltinio vardas -> (sourceWidth, sourceHeight); nėra - 0x0 (dar nepagautas)
        self.monitors = [{"itemName": "[Select a display to capture]", "itemValue": "DUMMY", "itemEnabled": False},
                         {"itemName": "LG: 1920x1080 @ -1920,0", "itemValue": "mon-left", "itemEnabled": True},
                         {"itemName": "Dell: 2560x1440 @ 0,0 (Pagrindinis)", "itemValue": "mon-main", "itemEnabled": True}]
        self.requests = []
        self.program = None
        self.auth_ok = None
        self._id = 100
        self.server = FakeWsServer(self._handle)
        self.port = self.server.port

    def expected_auth(self):
        sec = base64.b64encode(hashlib.sha256((self.PASSWORD + self.SALT).encode()).digest()).decode()
        return base64.b64encode(hashlib.sha256((sec + self.CHALLENGE).encode()).digest()).decode()

    def _handle(self, conn):
        conn.send({"op": 0, "d": {"obsWebSocketVersion": "5.5.0", "rpcVersion": 1,
                                  "authentication": {"challenge": self.CHALLENGE, "salt": self.SALT}}})
        ident = json.loads(conn.recv())
        assert ident["op"] == 1
        self.auth_ok = ident["d"].get("authentication") == self.expected_auth()
        if not self.auth_ok:
            conn.close(4009)
            return
        conn.send({"op": 2, "d": {"negotiatedRpcVersion": 1}})
        while True:
            m = json.loads(conn.recv(30))
            d = m["d"]
            rt, data = d["requestType"], d.get("requestData") or {}
            self.requests.append((rt, data))
            ok, resp, comment = True, self._answer(rt, data), ""
            if isinstance(resp, Exception):
                ok, resp, comment = False, {}, str(resp)
            conn.send({"op": 7, "d": {"requestType": rt, "requestId": d["requestId"],
                                      "requestStatus": {"result": ok, "code": 100 if ok else 600, "comment": comment},
                                      "responseData": resp}})

    def _item(self, scene, source, enabled=True):
        self._id += 1
        self.scenes[scene].append({"sourceName": source, "sceneItemId": self._id, "sceneItemEnabled": enabled})
        return self._id

    def enabled(self, source, scene="LTH Stream"):
        it = next(i for i in self.scenes[scene] if i["sourceName"] == source)
        return it.get("sceneItemEnabled", True)

    def _answer(self, rt, d):
        if rt == "GetVersion":
            return {"platform": self.platform, "obsWebSocketVersion": "5.5.0"}
        if rt == "GetVideoSettings":
            return {"baseWidth": self.canvas[0], "baseHeight": self.canvas[1]}
        if rt == "GetSceneList":
            return {"scenes": [{"sceneName": n} for n in self.scenes]}
        if rt == "GetInputList":
            return {"inputs": [{"inputName": n, "inputKind": k} for n, (k, _) in self.inputs.items()]}
        if rt == "CreateScene":
            self.scenes[d["sceneName"]] = []
            return {}
        if rt == "GetSceneItemList":
            if d["sceneName"] not in self.scenes:
                return ValueError("No source was found")
            items = self.scenes[d["sceneName"]]
            return {"sceneItems": [dict(it, sceneItemIndex=i) for i, it in enumerate(items)]}
        if rt == "CreateInput":
            if d["inputName"] in self.inputs:
                return ValueError("exists")
            self.inputs[d["inputName"]] = (d["inputKind"], d.get("inputSettings"))
            return {"sceneItemId": self._item(d["sceneName"], d["inputName"], d.get("sceneItemEnabled", True))}
        if rt == "CreateSceneItem":
            return {"sceneItemId": self._item(d["sceneName"], d["sourceName"], d.get("sceneItemEnabled", True))}
        if rt == "SetInputSettings":
            kind, st = self.inputs[d["inputName"]]
            self.inputs[d["inputName"]] = (kind, dict(st or {}, **d["inputSettings"]) if d.get("overlay") else d["inputSettings"])
            return {}
        if rt == "SetSceneItemEnabled":
            for it in self.scenes[d["sceneName"]]:
                if it["sceneItemId"] == d["sceneItemId"]:
                    it["sceneItemEnabled"] = d["sceneItemEnabled"]
            return {}
        if rt == "SetSceneItemTransform":
            return {}
        if rt == "GetInputPropertiesListPropertyItems":
            return {"propertyItems": self.monitors}
        if rt == "GetSceneItemTransform":
            it = next((i for i in self.scenes.get(d["sceneName"], []) if i["sceneItemId"] == d["sceneItemId"]), None)
            if it is None:
                return ValueError("No scene item")
            w, h = self.sizes.get(it["sourceName"], (0, 0))
            return {"sceneItemTransform": {"sourceWidth": float(w), "sourceHeight": float(h), "positionX": 0.0}}
        if rt == "SetSceneItemIndex":
            items = self.scenes[d["sceneName"]]
            it = next(i for i in items if i["sceneItemId"] == d["sceneItemId"])
            items.remove(it)
            items.insert(d["sceneItemIndex"], it)
            return {}
        if rt == "SetCurrentProgramScene":
            self.program = d["sceneName"]
            return {}
        return ValueError("unknown request")

    def names(self, rtype):
        return [d for t, d in self.requests if t == rtype]

    def close(self):
        self.server.close()


def _wait(cond, timeout=5.0, qapp=None):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if qapp is not None:
            qapp.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ====================================================================== wsclient
def test_ws_frames_roundtrip():
    for n in (0, 5, 125, 126, 70000):
        data = os.urandom(n)
        for mask in (True, False):
            fr = wsclient.parse_frame(bytearray(wsclient.encode_frame(wsclient.OP_BINARY, data, mask=mask)))
            assert fr[0] and fr[1] == wsclient.OP_BINARY and fr[2] == data
    half = wsclient.encode_frame(wsclient.OP_TEXT, b"hello world")[:5]
    assert wsclient.parse_frame(bytearray(half)) is None


def test_ws_client_fragments_ping_and_timeout():
    def handler(conn):
        conn.c.sendall(wsclient.encode_frame(wsclient.OP_PING, b"p", mask=False))
        conn.c.sendall(wsclient.encode_frame(wsclient.OP_TEXT, b"hel", mask=False, fin=False))
        conn.c.sendall(wsclient.encode_frame(wsclient.OP_CONT, "lo ą".encode(), mask=False, fin=True))
        echo = conn.recv()
        conn.send("echo:" + echo)
        time.sleep(0.5)
    srv = FakeWsServer(handler)
    try:
        ws = wsclient.connect(f"ws://127.0.0.1:{srv.port}/x?y=1")
        assert ws.recv(2) == "hello ą"
        ws.send_text("hi")
        assert ws.recv(2) == "echo:hi"
        with pytest.raises(TimeoutError):
            ws.recv(0.05)
        ws.close()
        assert srv.paths == ["/x?y=1"]
    finally:
        srv.close()


# ====================================================================== OBS websocket
def test_auth_string_matches_spec():
    pw, salt, ch = "supersecretpassword", "lM1GncleQOaCu9lT1yeUZhFYnqhsLLP1G5lAGo3ixaI=", \
        "+IxH4CnCiqpX1rM9scsNynZzbOe4KhDeYcTNS3PDaeY="
    sec = base64.b64encode(hashlib.sha256((pw + salt).encode()).digest()).decode()
    want = base64.b64encode(hashlib.sha256((sec + ch).encode()).digest()).decode()
    assert obsws.auth_string(pw, salt, ch) == want


def test_camera_and_game_rects():
    lay = streampkg.DEFAULT_LAYOUT
    assert obsws.camera_rect(lay, {"corner": "br", "size": "m"}) == (1400, 770, 480, 270)
    assert obsws.camera_rect(lay, {"corner": "tl", "size": "s"}) == (40, 40, 384, 216)
    assert obsws.camera_rect(lay, {"corner": "tr", "size": "l"}) == (1240, 40, 640, 360)
    assert obsws.camera_rect(lay, {"corner": "bl", "size": "l"}) == (40, 680, 640, 360)
    assert obsws.game_rect(lay, "starting") == (560, 300, 800, 450)
    assert obsws.game_rect(lay, "live") == (0, 0, 1920, 1080)
    assert obsws.game_rect(lay, "intro") is None
    t = obsws.rect_transform((560, 300, 800, 450), (1920, 1080), (2560, 1440))
    assert (t["positionX"], t["positionY"], t["boundsWidth"], t["boundsHeight"]) == (746.667, 400.0, 1066.667, 600.0)


def _connected(qapp, fake, password=FakeObs.PASSWORD, windows=True, check_s=None):
    ws = obsws.ObsWs()
    ws.windows = windows
    if check_s is not None:
        ws.check_s = check_s
    ws.connect("127.0.0.1", fake.port, password)
    assert _wait(lambda: ws.connected, qapp=qapp), ws.state
    return ws


def _item_ids(fake, scene="LTH Stream"):
    return {it["sourceName"]: it["sceneItemId"] for it in fake.scenes[scene]}


def _last(fake, rtype, item_id, since=0):
    out = [d for t, d in fake.requests[since:] if t == rtype and d.get("sceneItemId") == item_id]
    return out[-1] if out else None


def _box(tr):
    return (tr["positionX"], tr["positionY"], tr["boundsWidth"], tr["boundsHeight"])


def test_source_plan_rules():
    lay = streampkg.DEFAULT_LAYOUT
    P = obsws.source_plan
    S, C, U, G = obsws.UI, obsws.CAMERA, obsws.UI, obsws.GAME
    OLD = obsws.SCREEN
    cam = {"source": "obs", "show": True, "corner": "br", "size": "m"}
    # Live: žaidimas per visą ekraną, UI išjungta
    p = P(lay, {"scene": "live", "camera": cam})
    assert p[G] == ((0, 0, 1920, 1080), True) and p[U] == (None, False) and p[C] == ((1400, 770, 480, 270), True)
    assert p[OLD] == ((0, 0, 1920, 1080), True)  # senas ekranas (jei nemigruota) - kaip anksčiau
    # Starting soon / BRB: iRacing UI žaidimo rėme, žaidimas išjungtas
    for sc in ("starting", "brb"):
        p = P(lay, {"scene": sc, "camera": cam})
        assert p[U] == ((560, 300, 800, 450), True) and p[G] == (None, False) and p[OLD] == p[U]
    # Intro / Outro: nė vieno
    for sc in ("intro", "outro"):
        p = P(lay, {"scene": sc, "camera": cam})
        assert p[U] == p[G] == p[OLD] == (None, False) and p[C][1] is False
    # studijos perstumti rėmai
    st = {"scene": "brb", "camera": cam,
          "layout": {"brb": {"game": {"rect": [100, 120, 640, 360]}, "cam": {"rect": [10, 20, 300, 200]}}}}
    p = P(lay, st)
    assert p[S] == ((100, 120, 640, 360), True) and p[C] == ((10, 20, 300, 200), True)
    assert P(lay, {"scene": "brb", "camera": cam, "layout": {"brb": {"game": {"hidden": True}}}})[S] == \
        ((560, 300, 800, 450), False)
    # „game“ perrašymas live scenoje žaidimo nepaslepia (rėmas - tik Starting soon / BRB)
    assert P(lay, {"scene": "live", "camera": cam, "layout": {"live": {"game": {"hidden": True}}}})[G][1] is True
    # hidden true/false nugali numatytą taisyklę
    assert P(lay, {"scene": "intro", "camera": cam, "layout": {"intro": {"cam": {"hidden": False}}}})[C][1] is True
    assert P(lay, {"scene": "live", "camera": cam, "layout": {"live": {"cam": {"hidden": True}}}})[C][1] is False
    assert P(lay, {"scene": "live", "camera": dict(cam, show=False)})[C][1] is False
    # kamerą rodo puslapis - OBS kamera išjungta
    assert P(lay, {"scene": "live", "camera": dict(cam, source="lth")})[C][1] is False
    # blogi duomenys - numatytos reikšmės
    p = P(lay, {"scene": "nope", "camera": cam, "layout": {"starting": {"game": {"rect": [1, 2, -3, 4]}, "cam": "x"}}})
    assert p[S] == ((560, 300, 800, 450), True) and p[C] == ((1400, 770, 480, 270), True)
    assert P(lay, {"scene": "starting", "camera": cam, "layout": "bad"})[S][0] == (560, 300, 800, 450)


def test_obs_setup_stream_windows(qapp):
    fake = FakeObs(scenes={"LTH Stream": [{"sourceName": "My mic", "sceneItemId": 7}], "Gaming": []},
                   canvas=(2560, 1440))
    ws = _connected(qapp, fake)
    layout = streampkg.load_layout()
    state = {"scene": "starting", "camera": {"source": "obs", "show": True, "corner": "br", "size": "m"}, "layout": {}}
    done = []
    ws.setup_done.connect(lambda ok, text: done.append((ok, text)))
    try:
        assert fake.auth_ok
        rep = ws.setup_stream("http://127.0.0.1:8399", layout, state).result(10)
        assert rep["created"] == ["LTH iRacing UI", "LTH Game", "LTH Camera", "LTH Graphics"] and not rep["notes"]
        assert _wait(lambda: done, qapp=qapp) and done[0] == (
            True, "Created LTH iRacing UI, LTH Game, LTH Camera, LTH Graphics")
        assert not fake.names("CreateScene")
        created = {d["inputName"]: d for d in fake.names("CreateInput")}
        assert all(d["sceneName"] == "LTH Stream" for d in created.values())
        assert "LTH Screen" not in created
        ui = created["LTH iRacing UI"]
        assert ui["inputKind"] == "window_capture" and ui["inputSettings"] == {
            "window": "iRacing UI:Chrome_WidgetWin_1:iRacingUI.exe", "priority": 2, "method": 2, "cursor": False}
        gm = created["LTH Game"]
        assert gm["inputKind"] == "game_capture" and gm["inputSettings"] == {
            "capture_mode": "window", "window": "iRacing.com Simulator:SimWinClass:iRacingSim64DX11.exe",
            "priority": 2, "capture_cursor": False}
        # Starting soon: UI įjungta, žaidimas ne
        assert ui["sceneItemEnabled"] is True and gm["sceneItemEnabled"] is False
        assert fake.enabled("LTH iRacing UI") is True and fake.enabled("LTH Game") is False
        assert created["LTH Camera"]["inputKind"] == "dshow_input"
        g = created["LTH Graphics"]
        assert g["inputKind"] == "browser_source"
        assert g["inputSettings"] == {"url": "http://127.0.0.1:8399/stream/program", "width": 1920, "height": 1080,
                                      "reroute_audio": True, "shutdown": False}
        # tvarka: vaizdo šaltiniai apačioje, kamera, grafika viršuje; žmogaus šaltinis liko
        assert [i["sourceName"] for i in fake.scenes["LTH Stream"]] == ["LTH Game", "LTH iRacing UI", "My mic",
                                                                         "LTH Camera", "LTH Graphics"]
        assert not any(d.get("sceneItemId") == 7 for _, d in fake.requests)
        assert fake.scenes["Gaming"] == []
        # stačiakampiai perskaičiuoti į tikrą OBS drobę (2560x1440)
        ids = _item_ids(fake)
        scr = _last(fake, "SetSceneItemTransform", ids["LTH iRacing UI"])["sceneItemTransform"]
        assert _box(scr) == (746.667, 400.0, 1066.667, 600.0) and scr["boundsType"] == "OBS_BOUNDS_SCALE_INNER"
        cam = _last(fake, "SetSceneItemTransform", ids["LTH Camera"])["sceneItemTransform"]
        assert _box(cam) == (1866.667, 1026.667, 640.0, 360.0)
        gr = _last(fake, "SetSceneItemTransform", ids["LTH Graphics"])["sceneItemTransform"]
        assert gr["boundsType"] == "OBS_BOUNDS_STRETCH" and (gr["boundsWidth"], gr["boundsHeight"]) == (2560, 1440)
        assert fake.program == "LTH Stream"
        # antras kartas, kitas portas, kamerą rodo puslapis: nieko nekuria, atnaujina tik grafikos URL
        n0 = len(fake.requests)
        state2 = {"scene": "live", "camera": {"source": "lth"}, "layout": {}}
        rep2 = ws.setup_stream("http://127.0.0.1:8500/", layout, state2).result(10)
        again = [t for t, _ in fake.requests[n0:]]
        assert "CreateInput" not in again and "CreateScene" not in again and "CreateSceneItem" not in again
        assert not rep2["created"] and not rep2["added"] and {"LTH iRacing UI", "LTH Game"} <= set(rep2["moved"])
        kind, st = fake.inputs["LTH Graphics"]
        assert st["url"] == "http://127.0.0.1:8500/stream/program" and st["reroute_audio"] is True
        assert [d["inputName"] for d in fake.names("SetInputSettings")] == ["LTH Graphics"]
        assert _last(fake, "SetSceneItemEnabled", ids["LTH Camera"], n0)["sceneItemEnabled"] is False
        scr = _last(fake, "SetSceneItemTransform", ids["LTH Game"], n0)["sceneItemTransform"]
        assert _box(scr) == (0.0, 0.0, 2560.0, 1440.0)
        assert fake.enabled("LTH Game") is True and fake.enabled("LTH iRacing UI") is False
        assert obsws.setup_text(rep2) == "Updated LTH Stream"
    finally:
        ws.disconnect()
        fake.close()


def test_obs_setup_stream_other_platform(qapp):
    fake = FakeObs(platform="linux")
    ws = _connected(qapp, fake, windows=None)
    try:
        rep = ws.setup_stream("http://127.0.0.1:9000/", streampkg.load_layout(),
                              {"scene": "live", "camera": {"source": "obs"}}).result(10)
        assert {d["inputKind"] for d in fake.names("CreateInput")} == {"browser_source"}
        assert rep["created"] == ["LTH Stream", "LTH Graphics"]
        for n in ("LTH iRacing UI", "LTH Game", "LTH Camera"):
            assert any(n in note for note in rep["notes"])
        assert "LTH iRacing UI" in obsws.setup_text(rep) and "LTH Game" in obsws.setup_text(rep)
        assert fake.names("CreateInput")[0]["inputSettings"]["url"] == "http://127.0.0.1:9000/stream/program"
        assert fake.program == "LTH Stream"
        # žmogus pats pridėjo „LTH Game“ - antrą kartą jis įdedamas ir išdėstomas (nustatymai neliečiami)
        fake.inputs["LTH Game"] = ("xcomposite_input", {"x": 1})
        rep2 = ws.setup_stream("http://127.0.0.1:9000/", streampkg.load_layout(),
                               {"scene": "live", "camera": {"source": "lth"}}).result(10)
        assert rep2["added"] == ["LTH Game"]
        assert fake.inputs["LTH Game"] == ("xcomposite_input", {"x": 1})
        assert any("LTH iRacing UI" in n for n in rep2["notes"]) and not any("LTH Game" in n for n in rep2["notes"])
        assert [i["sourceName"] for i in fake.scenes["LTH Stream"]] == ["LTH Game", "LTH Graphics"]
        assert fake.enabled("LTH Game") is True
    finally:
        ws.disconnect()
        fake.close()


def test_obs_sync_coalesces(qapp):
    fake = FakeObs(scenes={"LTH Stream": [{"sourceName": "LTH iRacing UI", "sceneItemId": 5},
                                          {"sourceName": "Other", "sceneItemId": 6}]})
    ws = _connected(qapp, fake)
    lay = streampkg.load_layout()
    try:
        n0 = len(fake.requests)
        for i in range(40):
            ws.sync_sources(lay, {"scene": "starting", "camera": {},
                                  "layout": {"starting": {"game": {"rect": [i, 0, 800, 450]}}}})
            time.sleep(0.002)
        assert _wait(lambda: (_last(fake, "SetSceneItemTransform", 5, n0) or {}).get("sceneItemTransform", {})
                     .get("positionX") == 39.0, qapp=qapp)
        time.sleep(0.4)
        moves = [d for t, d in fake.requests[n0:] if t == "SetSceneItemTransform"]
        assert 1 <= len(moves) <= 3 and ws.sync_count <= 3
        assert all(d["sceneItemId"] == 5 for d in moves)  # kiti šaltiniai neliečiami
        # nėra mūsų scenos - tyliai nieko
        fake.scenes.pop("LTH Stream")
        c0 = ws.sync_count
        ws.sync_sources(lay, {"scene": "live"})
        assert _wait(lambda: ws.sync_count == c0 + 1, qapp=qapp) and ws.connected
    finally:
        ws.disconnect()
        fake.close()


def test_obs_setup_migrates_old_screen(qapp):
    """Senas „LTH Screen“ lieka (žmogaus šaltinis neištrinamas), bet išjungiamas; sync jo nebeįjungia."""
    fake = FakeObs(scenes={"LTH Stream": [{"sourceName": "Cam", "sceneItemId": 3},
                                          {"sourceName": "LTH Screen", "sceneItemId": 4, "sceneItemEnabled": True},
                                          {"sourceName": "LTH Graphics", "sceneItemId": 9}]})
    fake.inputs = {"LTH Screen": ("monitor_capture", {"monitor": 1}),
                   "LTH Graphics": ("browser_source", {"url": "http://127.0.0.1:8399/stream/program"}),
                   "LTH iRacing UI": ("window_capture", {"window": "mine"})}  # žmogaus pačio sukurtas
    ws = _connected(qapp, fake)
    lay = streampkg.load_layout()
    try:
        rep = ws.setup_stream("http://127.0.0.1:8399", lay, {"scene": "live", "camera": {}}).result(10)
        assert rep["created"] == ["LTH Game"] and rep["added"] == ["LTH iRacing UI"]
        assert any("LTH Screen" in n for n in rep["notes"]) and "Turned off" in obsws.setup_text(rep)
        assert "LTH Screen" in fake.inputs and fake.inputs["LTH Screen"] == ("monitor_capture", {"monitor": 1})
        assert fake.inputs["LTH iRacing UI"] == ("window_capture", {"window": "mine"})  # nustatymai neliečiami
        assert not any(t == "RemoveInput" or t == "RemoveSceneItem" for t, _ in fake.requests)
        assert fake.enabled("LTH Screen") is False and fake.enabled("LTH Game") is True
        assert fake.enabled("LTH iRacing UI") is False
        order = [i["sourceName"] for i in fake.scenes["LTH Stream"]]
        assert order[:2] == ["LTH Game", "LTH iRacing UI"] and order[-1] == "LTH Graphics"
        # antras kartas: jau išjungtas - pastabos nebėra
        rep2 = ws.setup_stream("http://127.0.0.1:8399", lay, {"scene": "live", "camera": {}}).result(10)
        assert not rep2["notes"] and obsws.setup_text(rep2) == "Updated LTH Stream"
        # sync: scenos keičiasi, senas ekranas lieka išjungtas
        for sc in ("starting", "live", "brb"):
            n0 = len(fake.requests)
            c0 = ws.sync_count
            ws.sync_sources(lay, {"scene": sc, "camera": {}})
            assert _wait(lambda: ws.sync_count == c0 + 1, qapp=qapp)
            assert fake.enabled("LTH Screen") is False
            assert _last(fake, "SetSceneItemTransform", 4, n0) is None
            assert fake.enabled("LTH Game") is (sc == "live") and fake.enabled("LTH iRacing UI") is (sc != "live")
    finally:
        ws.disconnect()
        fake.close()


def test_obs_sync_old_screen_until_migrated(qapp):
    """Nemigruota scena (tik „LTH Screen“): sync jį valdo kaip anksčiau."""
    fake = FakeObs(scenes={"LTH Stream": [{"sourceName": "LTH Screen", "sceneItemId": 4}]})
    ws = _connected(qapp, fake)
    lay = streampkg.load_layout()
    try:
        for sc, want in (("live", ((0.0, 0.0, 1920.0, 1080.0), True)), ("intro", (None, False)),
                         ("starting", ((560.0, 300.0, 800.0, 450.0), True))):
            n0 = len(fake.requests)
            c0 = ws.sync_count
            ws.sync_sources(lay, {"scene": sc, "camera": {}})
            assert _wait(lambda: ws.sync_count == c0 + 1, qapp=qapp)
            tr = _last(fake, "SetSceneItemTransform", 4, n0)
            assert ((_box(tr["sceneItemTransform"]) if tr else None), fake.enabled("LTH Screen")) == want
    finally:
        ws.disconnect()
        fake.close()


def test_wide_game_crop_rules():
    """Platesnis už 16:9 žaidimo vaizdas apkarpomas iš šonų po lygiai: matosi centras 16:9 per visą ekraną."""
    C = obsws.wide_crop
    assert C(5760, 1080, 1920, 1080) == 1920  # 3x16:9 - lygiai vidurinis monitorius
    assert C(5120, 1440, 1920, 1080) == 1280  # 32:9 (49") - centras 2560x1440
    assert C(3440, 1440, 1920, 1080) == 440  # 21:9 - centras 2560x1440
    assert C(5760, 1200, 1920, 1080) == 1813  # 3x16:10 - vidurinio monitoriaus vidurys
    assert C(1920, 1080, 1920, 1080) == 0 and C(2560, 1440, 2560, 1440) == 0
    assert C(1920, 1200, 1920, 1080) == 0 and C(1600, 1200, 1920, 1080) == 0  # siauresni - nepjaunami
    assert C(1930, 1080, 1920, 1080) == 0  # iki 1 % platesnis - nepjaunamas
    assert C(0, 0, 1920, 1080) == 0 and C(5760, 0, 1920, 1080) == 0 and C(None, None, 1920, 1080) == 0
    full = (0, 0, 1920, 1080)
    for size, crop in (((5760, 1080), 1920), ((5120, 1440), 1280), ((3440, 1440), 440), ((1920, 1080), 0),
                       ((1920, 1200), 0), ((0, 0), 0)):
        for out in ((1920, 1080), (2560, 1440)):
            t = obsws.capture_transform(full, (1920, 1080), out, size)
            assert (t["cropLeft"], t["cropRight"], t["cropTop"], t["cropBottom"]) == (crop, crop, 0, 0), (size, out)
            assert _box(t) == (0.0, 0.0, float(out[0]), float(out[1]))
            assert (t["boundsType"], t["alignment"], t["boundsAlignment"]) == ("OBS_BOUNDS_SCALE_INNER", 5, 0)
    # iRacing UI langas žaidimo rėme: talpinamas į rėmą, nepjaunamas
    ui = obsws.rect_transform((560, 300, 800, 450), (1920, 1080), (1920, 1080))
    assert _box(ui) == (560.0, 300.0, 800.0, 450.0) and ui["boundsType"] == "OBS_BOUNDS_SCALE_INNER"
    assert ui["cropLeft"] == ui["cropRight"] == 0


def test_order_fixes_rules():
    def L(*names):
        return [{"sourceName": n, "sceneItemId": i + 1, "sceneItemIndex": i} for i, n in enumerate(names)]

    def apply(names):
        order = list(names)
        for iid, index in obsws.order_fixes(L(*names)):
            n = names[iid - 1]
            order.remove(n)
            order.insert(index, n)
        return order
    good = ("LTH Game", "LTH iRacing UI", "My mic", "LTH Camera", "LTH Graphics")
    assert obsws.order_fixes(L(*good)) == []
    assert obsws.order_fixes(L("LTH Game", "Other")) == []  # nei kameros, nei grafikos - nieko
    assert obsws.order_fixes([]) == []
    # grafika apačioje, žaidimas virš kameros
    assert apply(["LTH Graphics", "My mic", "LTH Game", "LTH Camera"]) == ["LTH Game", "My mic", "LTH Camera",
                                                                         "LTH Graphics"]
    # žmogus įdėjo savo šaltinį virš grafikos - grafika vėl viršuje, kitkas savo vietose
    assert apply(["LTH Game", "LTH Graphics", "Their capture"]) == ["LTH Game", "Their capture", "LTH Graphics"]
    # senas ekranas irgi po grafika
    assert apply(["LTH Graphics", "LTH Screen"]) == ["LTH Screen", "LTH Graphics"]
    # pataisyta tvarka stabili
    for names in (["LTH Graphics", "My mic", "LTH Game", "LTH Camera"], ["LTH Camera", "LTH Game", "LTH Graphics"]):
        fixed = apply(names)
        assert obsws.order_fixes(L(*fixed)) == [], fixed
    # alertai - pats viršus, grafika tiesiai po jais
    assert obsws.order_fixes(L(*good, "LTH Alerts")) == []
    assert apply(["LTH Alerts", "LTH Graphics", "LTH Game"]) == ["LTH Game", "LTH Graphics", "LTH Alerts"]
    assert apply(["LTH Graphics", "Mic", "LTH Alerts", "LTH Camera"]) == ["Mic", "LTH Camera", "LTH Graphics",
                                                                        "LTH Alerts"]
    assert apply(["LTH Alerts", "Theirs", "LTH Game"]) == ["LTH Game", "Theirs", "LTH Alerts"]
    for names in (["LTH Alerts", "LTH Graphics", "LTH Game"], ["LTH Graphics", "Mic", "LTH Alerts", "LTH Camera"]):
        assert obsws.order_fixes(L(*apply(names))) == []
    # pokalbiai (Streamlabs Chat Box) - tarp grafikos ir alertų
    assert obsws.order_fixes(L(*good, "LTH Chat", "LTH Alerts")) == []
    assert obsws.order_fixes(L(*good, "LTH Chat")) == []
    assert apply(["LTH Chat", "LTH Alerts", "LTH Graphics", "LTH Game"]) == ["LTH Game", "LTH Graphics", "LTH Chat",
                                                                           "LTH Alerts"]
    assert apply(["LTH Game", "LTH Graphics", "LTH Alerts", "LTH Chat"]) == ["LTH Game", "LTH Graphics", "LTH Chat",
                                                                           "LTH Alerts"]
    assert apply(["LTH Chat", "LTH Game", "Theirs"]) == ["LTH Game", "Theirs", "LTH Chat"]
    for names in (["LTH Chat", "LTH Alerts", "LTH Graphics", "LTH Game"], ["LTH Alerts", "LTH Chat", "Mic"]):
        assert obsws.order_fixes(L(*apply(names))) == []
    # be sceneItemIndex - pagal sąrašo tvarką
    assert obsws.order_fixes([{"sourceName": "LTH Graphics", "sceneItemId": 1},
                              {"sourceName": "X", "sceneItemId": 2}]) == [(1, 1)]


def test_obs_wide_game_fit_and_order(qapp):
    """Grafika buvo po žaidimu; žaidimo dydis 0x0, kol nepagautas, vėliau - trys monitoriai, 32:9, 16:10."""
    fake = FakeObs(scenes={"LTH Stream": [{"sourceName": "LTH Graphics", "sceneItemId": 1},
                                          {"sourceName": "My mic", "sceneItemId": 2},
                                          {"sourceName": "LTH iRacing UI", "sceneItemId": 3},
                                          {"sourceName": "LTH Game", "sceneItemId": 4},
                                          {"sourceName": "LTH Camera", "sceneItemId": 5}]})
    ws = _connected(qapp, fake, check_s=0.05)
    lay = streampkg.load_layout()
    live = {"scene": "live", "camera": {"source": "obs"}}

    def crop(since):
        t = _last(fake, "SetSceneItemTransform", 4, since)
        return t and (t["sceneItemTransform"]["cropLeft"], t["sceneItemTransform"]["cropRight"])
    try:
        n0 = len(fake.requests)
        ws.sync_sources(lay, live)
        assert _wait(lambda: ws.sync_count == 1, qapp=qapp)
        order = [i["sourceName"] for i in fake.scenes["LTH Stream"]]
        assert order[-1] == "LTH Graphics" and order.index("LTH Game") < order.index("LTH Camera")
        assert order.index("LTH iRacing UI") < order.index("LTH Camera") and "My mic" in order
        assert _last(fake, "SetSceneItemTransform", 4, n0) is None  # dydis nežinomas - nespėliojam
        # dar nepagautas: periodinis patikrinimas nieko nesiunčia (nei tvarkos, nei transformacijos)
        c0 = ws.check_count
        assert _wait(lambda: ws.check_count >= c0 + 3, qapp=qapp)
        n1 = len(fake.requests)
        assert _wait(lambda: ws.check_count >= c0 + 6, qapp=qapp)
        sent = [t for t, _ in fake.requests[n1:]]
        assert "SetSceneItemTransform" not in sent and "SetSceneItemIndex" not in sent
        # žaidimas paleistas per tris monitorius - matosi tik vidurinis
        for size, want in (((5760, 1080), (1920, 1920)), ((5120, 1440), (1280, 1280)),
                           ((3440, 1440), (440, 440)), ((1920, 1200), (0, 0))):
            n2 = len(fake.requests)
            fake.sizes["LTH Game"] = size
            assert _wait(lambda: crop(n2) == want, qapp=qapp), size
            t = _last(fake, "SetSceneItemTransform", 4, n2)["sceneItemTransform"]
            assert _box(t) == (0.0, 0.0, 1920.0, 1080.0)
            assert (t["boundsType"], t["alignment"], t["boundsAlignment"]) == ("OBS_BOUNDS_SCALE_INNER", 5, 0)
            assert _wait(lambda: ws.game_fit == (*size, 1920, 1080), qapp=qapp)  # įrašo kita gija, jau išsiuntusi
            # nesikeičia - nebesiunčiama
            n3 = len(fake.requests)
            c1 = ws.check_count
            assert _wait(lambda: ws.check_count >= c1 + 4, qapp=qapp)
            assert _last(fake, "SetSceneItemTransform", 4, n3) is None
        # 16:9 po 16:10 - ta pati transformacija (be apkarpymo), todėl nesiunčiama
        n2 = len(fake.requests)
        fake.sizes["LTH Game"] = (1920, 1080)
        c1 = ws.check_count
        assert _wait(lambda: ws.check_count >= c1 + 4, qapp=qapp)
        assert _last(fake, "SetSceneItemTransform", 4, n2) is None
        fake.sizes["LTH Game"] = (5760, 1080)
        assert _wait(lambda: crop(n2) == (1920, 1920), qapp=qapp)
        # Live įjungiamas vėl ir vėl (OBS išjungto šaltinio dydį rodo 0x0): vaizdas nebeliečiamas
        n4 = len(fake.requests)
        for i in range(3):
            for sc in ("brb", "live"):
                fake.sizes["LTH Game"] = (0, 0)
                c4, k4 = ws.sync_count, ws.check_count
                ws.sync_sources(lay, dict(live, scene=sc))
                assert _wait(lambda: ws.sync_count == c4 + 1, qapp=qapp)
                assert fake.enabled("LTH Game") is (sc == "live")
                assert _wait(lambda: ws.check_count >= k4 + 2, qapp=qapp)
            fake.sizes["LTH Game"] = (5760, 1080)
            k4 = ws.check_count
            assert _wait(lambda: ws.check_count >= k4 + 3, qapp=qapp)
        assert _last(fake, "SetSceneItemTransform", 4, n4) is None
        # žmogus įdėjo savo šaltinį virš grafikos - pataisoma be jokio veiksmo
        fake._item("LTH Stream", "Their game capture")
        assert _wait(lambda: fake.scenes["LTH Stream"][-1]["sourceName"] == "LTH Graphics", qapp=qapp)
        # ne Live: žaidimo transformacijos nesiunčiamos
        c2 = ws.sync_count
        ws.sync_sources(lay, {"scene": "starting", "camera": {}})
        assert _wait(lambda: ws.sync_count == c2 + 1, qapp=qapp)
        n5 = len(fake.requests)
        fake.sizes["LTH Game"] = (3440, 1440)
        c3 = ws.check_count
        assert _wait(lambda: ws.check_count >= c3 + 4, qapp=qapp)
        assert _last(fake, "SetSceneItemTransform", 4, n5) is None
    finally:
        ws.disconnect()
        fake.close()


def test_obs_setup_wide_game_and_graphics_on_top(qapp):
    """Setup: jau pagautas trijų monitorių žaidimas apkarpomas; grafika (buvo apačioje) - viršuje,
    nauji vaizdo šaltiniai (CreateInput deda į viršų) - po ja."""
    fake = FakeObs(scenes={"LTH Stream": [{"sourceName": "LTH Graphics", "sceneItemId": 1},
                                          {"sourceName": "Their overlay", "sceneItemId": 2}]})
    fake.inputs = {"LTH Graphics": ("browser_source", {"url": "http://127.0.0.1:8399/stream/program"})}
    fake.sizes["LTH Game"] = (5760, 1080)
    ws = _connected(qapp, fake)
    try:
        ws.setup_stream("http://127.0.0.1:8399", streampkg.load_layout(), {"scene": "live", "camera": {}}).result(10)
        order = [i["sourceName"] for i in fake.scenes["LTH Stream"]]
        assert order == ["LTH Game", "LTH iRacing UI", "Their overlay", "LTH Graphics"]
        ids = _item_ids(fake)
        t = _last(fake, "SetSceneItemTransform", ids["LTH Game"])["sceneItemTransform"]
        assert (t["cropLeft"], t["cropRight"]) == (1920, 1920) and _box(t) == (0.0, 0.0, 1920.0, 1080.0)
        t = _last(fake, "SetSceneItemTransform", ids["LTH iRacing UI"])["sceneItemTransform"]
        assert (t["cropLeft"], t["cropRight"]) == (0, 0)
        assert ws._check_data is not None  # periodinis patikrinimas žino būseną ir be sync
    finally:
        ws.disconnect()
        fake.close()


ALERT_URL = "https://streamlabs.com/alert-box/v3/ABCDEFGH12345678"


def test_alert_url_rules():
    A = obsws.alert_url
    assert A({}) is None and A({"streamlabs": {}}) is None and A({"streamlabs": "x"}) is None  # nežinoma
    assert A({"streamlabs": {"alert_url": ""}}) == "" and A({"streamlabs": {"alert_url": None}}) == ""
    assert A({"streamlabs": {"alert_url": "https://example.com/alert-box/v3/ABCDEFGH12345678"}}) == ""
    assert A({"streamlabs": {"alert_url": "https://streamlabs.com/chat-box/v1/ABCDEFGH12345678"}}) == ""
    assert A({"streamlabs": {"alert_url": " http://streamlabs.com/alert-box/v3/ABCDEFGH12345678 "}}) == ALERT_URL
    assert A({"streamlabs": {"alert_url": ALERT_URL}}) == ALERT_URL


def test_obs_alerts_source_on_top(qapp):
    """Streamlabs alertai - atskiras naršyklės šaltinis „LTH Alerts“ pačiame „LTH Stream“ viršuje."""
    fake = FakeObs(scenes={"LTH Stream": [{"sourceName": "My mic", "sceneItemId": 7}]}, canvas=(2560, 1440))
    ws = _connected(qapp, fake, check_s=0.05)
    lay = streampkg.load_layout()

    def st(scene, url):
        return {"scene": scene, "camera": {}, "streamlabs": {"alert_url": url}}

    def sync(state):
        c0 = ws.sync_count
        ws.sync_sources(lay, state)
        assert _wait(lambda: ws.sync_count == c0 + 1, qapp=qapp)
    try:
        rep = ws.setup_stream("http://127.0.0.1:8399", lay, st("starting", " http://streamlabs.com/alert-box/v3/"
                                                                            "ABCDEFGH12345678")).result(10)
        assert rep["created"] == ["LTH iRacing UI", "LTH Game", "LTH Graphics", "LTH Alerts"]
        assert rep["notes"] == ['Streamlabs alerts are on top in "LTH Alerts".']
        created = {d["inputName"]: d for d in fake.names("CreateInput")}
        a = created["LTH Alerts"]
        assert a["inputKind"] == "browser_source" and a["sceneName"] == "LTH Stream" and a["sceneItemEnabled"] is True
        assert a["inputSettings"] == {"url": ALERT_URL, "width": 2560, "height": 1440, "shutdown": False,
                                      "restart_when_active": False}  # reroute_audio - OBS numatytas
        assert [i["sourceName"] for i in fake.scenes["LTH Stream"]] == ["LTH Game", "LTH iRacing UI", "My mic",
                                                                         "LTH Graphics", "LTH Alerts"]
        ids = _item_ids(fake)
        t = _last(fake, "SetSceneItemTransform", ids["LTH Alerts"])["sceneItemTransform"]
        assert _box(t) == (0.0, 0.0, 2560.0, 1440.0) and (t["cropLeft"], t["cropRight"]) == (0, 0)
        # įjungtas visose scenose; ta pati nuoroda - SetInputSettings nesiunčiamas
        for sc in ("intro", "live", "brb", "outro"):
            n0 = len(fake.requests)
            sync(st(sc, ALERT_URL))
            assert fake.enabled("LTH Alerts") is True
            assert not [t for t, d in fake.requests[n0:] if t == "SetInputSettings"]
        # nuoroda pakeista - OBS seka (vieną kartą)
        new = "https://streamlabs.com/alert-box/v3/ZZZZZZZZ99999999"
        n0 = len(fake.requests)
        sync(st("live", new))
        assert [d for t, d in fake.requests[n0:] if t == "SetInputSettings"] == [
            {"inputName": "LTH Alerts", "inputSettings": {"url": new}, "overlay": True}]
        assert fake.inputs["LTH Alerts"][1]["url"] == new and fake.inputs["LTH Alerts"][1]["width"] == 2560
        n0 = len(fake.requests)
        sync(st("brb", new))
        assert not [t for t, d in fake.requests[n0:] if t == "SetInputSettings"]
        # nuoroda ištrinta / bloga - išjungiamas, neištrinamas; vėl gera - įjungiamas
        sync(st("live", ""))
        assert fake.enabled("LTH Alerts") is False and "LTH Alerts" in fake.inputs
        sync(st("live", "https://streamlabs.com/chat-box/v1/ABCDEFGH12345678"))
        assert fake.enabled("LTH Alerts") is False
        sync(st("live", new))
        assert fake.enabled("LTH Alerts") is True
        # būsenoje nuorodos nėra (nežinoma) - neliečiamas
        n0 = len(fake.requests)
        sync({"scene": "live", "camera": {}})
        assert _last(fake, "SetSceneItemEnabled", ids["LTH Alerts"], n0) is None and fake.enabled("LTH Alerts")
        # grafika užkelta virš alertų - periodinis patikrinimas pataiso
        items = fake.scenes["LTH Stream"]
        gfx = next(i for i in items if i["sourceName"] == "LTH Graphics")
        items.remove(gfx)
        items.append(gfx)
        assert _wait(lambda: fake.scenes["LTH Stream"][-1]["sourceName"] == "LTH Alerts", qapp=qapp)
        assert fake.scenes["LTH Stream"][-2]["sourceName"] == "LTH Graphics"
        # setup be nuorodos: išjungia, pasako, ką daryti
        rep2 = ws.setup_stream("http://127.0.0.1:8399", lay, st("live", "")).result(10)
        assert fake.enabled("LTH Alerts") is False
        assert "Add your Streamlabs Alert Box link to show alerts." in rep2["notes"]
        assert "LTH Alerts" not in rep2["moved"] and len(fake.names("CreateInput")) == 4
        # setup su nuoroda: esamas šaltinis naudojamas iš naujo, nuoroda atnaujinama, viršuje
        rep3 = ws.setup_stream("http://127.0.0.1:8399", lay, st("live", ALERT_URL)).result(10)
        assert not rep3["created"] and "LTH Alerts" in rep3["moved"] and not rep3["notes"]
        assert fake.enabled("LTH Alerts") is True and fake.inputs["LTH Alerts"][1]["url"] == ALERT_URL
        assert fake.scenes["LTH Stream"][-1]["sourceName"] == "LTH Alerts"
        assert fake.inputs["LTH Graphics"][1]["url"] == "http://127.0.0.1:8399/stream/program"
    finally:
        ws.disconnect()
        fake.close()


def test_obs_alerts_added_by_sync_after_setup(qapp):
    """Setup be alertų nuorodos; žmogus ją įklijavo vėliau - sync įdeda „LTH Alerts“ į viršų."""
    fake = FakeObs()
    ws = _connected(qapp, fake)
    lay = streampkg.load_layout()
    try:
        rep = ws.setup_stream("http://127.0.0.1:8399", lay,
                              {"scene": "live", "camera": {}, "streamlabs": {"alert_url": ""}}).result(10)
        assert "LTH Alerts" not in rep["created"] and "LTH Alerts" not in fake.inputs
        assert rep["notes"] == ["Add your Streamlabs Alert Box link to show alerts."]
        assert "Add your Streamlabs Alert Box link" in obsws.setup_text(rep)
        # be nuorodos būsenoje (senas kvietėjas) - nieko
        rep0 = ws.setup_stream("http://127.0.0.1:8399", lay, {"scene": "live", "camera": {}}).result(10)
        assert not rep0["notes"] and "LTH Alerts" not in fake.inputs
        c0 = ws.sync_count
        ws.sync_sources(lay, {"scene": "brb", "camera": {}, "streamlabs": {"alert_url": ALERT_URL}})
        assert _wait(lambda: ws.sync_count == c0 + 1, qapp=qapp)
        assert fake.inputs["LTH Alerts"] == ("browser_source", {"url": ALERT_URL, "width": 1920, "height": 1080,
                                                                "shutdown": False, "restart_when_active": False})
        assert fake.scenes["LTH Stream"][-1]["sourceName"] == "LTH Alerts" and fake.enabled("LTH Alerts")
        assert fake.scenes["LTH Stream"][-2]["sourceName"] == "LTH Graphics"
        n = len(fake.names("CreateInput"))
        c0 = ws.sync_count
        ws.sync_sources(lay, {"scene": "live", "camera": {}, "streamlabs": {"alert_url": ALERT_URL}})
        assert _wait(lambda: ws.sync_count == c0 + 1, qapp=qapp)
        assert len(fake.names("CreateInput")) == n and not [d for d in fake.names("SetInputSettings")
                                                           if d["inputName"] == "LTH Alerts"]
    finally:
        ws.disconnect()
        fake.close()


CHAT_URL = "https://streamlabs.com/widgets/chat-box/v1/CHATCHAT12345678"


def test_chat_url_and_plan_rules():
    C = obsws.chat_url
    assert C({}) is None and C({"streamlabs": {"alert_url": ALERT_URL}}) is None  # nežinoma
    assert C({"streamlabs": {"chat_url": ""}}) == "" and C({"streamlabs": {"chat_url": None}}) == ""
    assert C({"streamlabs": {"chat_url": ALERT_URL}}) == ""  # ne Chat Box
    assert C({"streamlabs": {"chat_url": " http://streamlabs.com/widgets/chat-box/v1/CHATCHAT12345678 "}}) == CHAT_URL
    P = obsws.chat_plan
    assert P({"scene": "live"}) == ((1460, 140, 420, 560), False)  # numatytai paslėptas
    assert P({"scene": "live", "layout": {"live": {"chat": {"hidden": True}}}}) == ((1460, 140, 420, 560), False)
    assert P({"scene": "live", "layout": {"live": {"chat": {"hidden": False}}}}) == ((1460, 140, 420, 560), True)
    assert P({"scene": "brb", "layout": {"live": {"chat": {"hidden": False}}}})[1] is False  # kitos scenos
    assert P({"scene": "live", "layout": {"live": {"chat": {"hidden": False, "rect": [10, 20, 300, 400]}}}}) == \
        ((10, 20, 300, 400), True)
    assert P({"scene": "live", "layout": {"live": {"chat": {"rect": [1, 2, 0, 5]}}}})[0] == (1460, 140, 420, 560)
    assert obsws.chat_settings(CHAT_URL, (10, 20, 300.4, 400)) == {
        "url": CHAT_URL, "width": 300, "height": 400, "shutdown": False, "restart_when_active": False}


def test_obs_chat_source(qapp):
    """Streamlabs pokalbiai - atskiras naršyklės šaltinis „LTH Chat“ pokalbių langelio vietoje, po alertais."""
    fake = FakeObs(scenes={"LTH Stream": [{"sourceName": "My mic", "sceneItemId": 7}]}, canvas=(2560, 1440))
    ws = _connected(qapp, fake, check_s=0.05)
    lay = streampkg.load_layout()

    def st(scene, url, chat=None, alert=ALERT_URL):
        s = {"scene": scene, "camera": {}, "streamlabs": {"alert_url": alert, "chat_url": url}}
        if chat is not None:
            s["layout"] = {scene: {"chat": chat}}
        return s

    def sync(state):
        c0 = ws.sync_count
        ws.sync_sources(lay, state)
        assert _wait(lambda: ws.sync_count == c0 + 1, qapp=qapp)

    def chat_sets(since):
        return [d for t, d in fake.requests[since:] if t == "SetInputSettings" and d["inputName"] == "LTH Chat"]
    shown = {"hidden": False}
    try:
        rep = ws.setup_stream("http://127.0.0.1:8399", lay, st("live", CHAT_URL, shown)).result(10)
        assert rep["created"] == ["LTH iRacing UI", "LTH Game", "LTH Graphics", "LTH Chat", "LTH Alerts"]
        assert rep["notes"] == ['Streamlabs chat is in "LTH Chat".', 'Streamlabs alerts are on top in "LTH Alerts".']
        c = {d["inputName"]: d for d in fake.names("CreateInput")}["LTH Chat"]
        assert c["inputKind"] == "browser_source" and c["sceneItemEnabled"] is True
        assert c["inputSettings"] == {"url": CHAT_URL, "width": 420, "height": 560, "shutdown": False,
                                      "restart_when_active": False}
        assert [i["sourceName"] for i in fake.scenes["LTH Stream"]] == ["LTH Game", "LTH iRacing UI", "My mic",
                                                                         "LTH Graphics", "LTH Chat", "LTH Alerts"]
        ids = _item_ids(fake)
        t = _last(fake, "SetSceneItemTransform", ids["LTH Chat"])["sceneItemTransform"]
        assert _box(t) == (1946.667, 186.667, 560.0, 746.667) and t["boundsType"] == "OBS_BOUNDS_SCALE_INNER"
        # tas pats - nieko nesiunčiama
        n0 = len(fake.requests)
        sync(st("live", CHAT_URL, shown))
        assert not chat_sets(n0) and _last(fake, "SetSceneItemTransform", ids["LTH Chat"], n0) is None
        assert _last(fake, "SetSceneItemEnabled", ids["LTH Chat"], n0) is None
        # kitoje scenoje pokalbiai paslėpti (numatytai) - išjungiamas
        sync(st("brb", CHAT_URL))
        assert fake.enabled("LTH Chat") is False
        sync(st("brb", CHAT_URL, {"hidden": True}))
        assert fake.enabled("LTH Chat") is False
        sync(st("live", CHAT_URL, shown))
        assert fake.enabled("LTH Chat") is True
        # nuoroda pakeista - vienas SetInputSettings
        new = "https://streamlabs.com/chat-box/v1/NEWCHAT987654321"
        n0 = len(fake.requests)
        sync(st("live", new, shown))
        assert chat_sets(n0) == [{"inputName": "LTH Chat", "inputSettings": {"url": new}, "overlay": True}]
        assert fake.inputs["LTH Chat"][1]["url"] == new and fake.inputs["LTH Chat"][1]["width"] == 420
        # langelis perkeltas ir padidintas - transformacija ir dydis (tik pasikeitus)
        moved = {"hidden": False, "rect": [40, 100, 600, 800]}
        n0 = len(fake.requests)
        sync(st("live", new, moved))
        assert chat_sets(n0) == [{"inputName": "LTH Chat", "inputSettings": {"width": 600, "height": 800},
                                  "overlay": True}]
        t = _last(fake, "SetSceneItemTransform", ids["LTH Chat"], n0)["sceneItemTransform"]
        assert _box(t) == (53.333, 133.333, 800.0, 1066.667)
        n0 = len(fake.requests)
        sync(st("live", new, {"hidden": False, "rect": [400, 100, 600, 800]}))  # tik vieta
        assert not chat_sets(n0)
        assert _box(_last(fake, "SetSceneItemTransform", ids["LTH Chat"], n0)["sceneItemTransform"])[0] == 533.333
        # nuoroda ištrinta / bloga - išjungiamas, neištrinamas (rodo LTH pokalbiai); be pastabos
        sync(st("live", "", shown))
        assert fake.enabled("LTH Chat") is False and "LTH Chat" in fake.inputs
        sync(st("live", ALERT_URL, shown))
        assert fake.enabled("LTH Chat") is False
        # būsenoje nuorodos nėra (nežinoma) - neliečiamas
        n0 = len(fake.requests)
        sync({"scene": "live", "camera": {}, "streamlabs": {"alert_url": ALERT_URL},
              "layout": {"live": {"chat": shown}}})
        assert _last(fake, "SetSceneItemEnabled", ids["LTH Chat"], n0) is None and not chat_sets(n0)
        # grafika ir pokalbiai užkelti virš alertų - periodinis patikrinimas pataiso
        sync(st("live", new, shown))
        items = fake.scenes["LTH Stream"]
        for name in ("LTH Chat", "LTH Graphics"):
            it = next(i for i in items if i["sourceName"] == name)
            items.remove(it)
            items.append(it)
        assert _wait(lambda: [i["sourceName"] for i in fake.scenes["LTH Stream"]][-3:] == [
            "LTH Graphics", "LTH Chat", "LTH Alerts"], qapp=qapp)
        # setup be nuorodos: išjungia, pastabos nėra
        rep2 = ws.setup_stream("http://127.0.0.1:8399", lay, st("live", "", shown)).result(10)
        assert fake.enabled("LTH Chat") is False and not any("chat" in n.lower() for n in rep2["notes"])
        assert "LTH Chat" not in rep2["moved"]
        # setup su nuoroda: esamas šaltinis naudojamas iš naujo, viskas atnaujinama, tvarka Alerts > Chat > Graphics
        rep3 = ws.setup_stream("http://127.0.0.1:8399", lay, st("brb", CHAT_URL)).result(10)
        assert not rep3["created"] and "LTH Chat" in rep3["moved"] and not rep3["notes"]
        assert fake.enabled("LTH Chat") is False  # BRB scenoje pokalbiai paslėpti
        assert fake.inputs["LTH Chat"][1] == {"url": CHAT_URL, "width": 420, "height": 560, "shutdown": False,
                                              "restart_when_active": False}
        assert [i["sourceName"] for i in fake.scenes["LTH Stream"]][-3:] == ["LTH Graphics", "LTH Chat",
                                                                              "LTH Alerts"]
        assert len([d for d in fake.names("CreateInput") if d["inputName"] == "LTH Chat"]) == 1
    finally:
        ws.disconnect()
        fake.close()


def test_obs_chat_added_by_sync_after_setup(qapp):
    """Setup be pokalbių nuorodos; žmogus ją įklijavo vėliau - sync įdeda „LTH Chat“ po alertais."""
    fake = FakeObs()
    ws = _connected(qapp, fake)
    lay = streampkg.load_layout()
    shown = {"live": {"chat": {"hidden": False, "rect": [100, 200, 300, 500]}}}
    try:
        rep = ws.setup_stream("http://127.0.0.1:8399", lay,
                              {"scene": "live", "camera": {}, "streamlabs": {"alert_url": ALERT_URL, "chat_url": ""},
                               "layout": shown}).result(10)
        assert "LTH Chat" not in fake.inputs and not any("chat" in n.lower() for n in rep["notes"])
        # be nuorodos būsenoje (senas kvietėjas) - nieko
        c0 = ws.sync_count
        ws.sync_sources(lay, {"scene": "live", "camera": {}, "streamlabs": {"alert_url": ALERT_URL},
                              "layout": shown})
        assert _wait(lambda: ws.sync_count == c0 + 1, qapp=qapp)
        assert "LTH Chat" not in fake.inputs
        c0 = ws.sync_count
        ws.sync_sources(lay, {"scene": "live", "camera": {}, "layout": shown,
                              "streamlabs": {"alert_url": ALERT_URL, "chat_url": CHAT_URL}})
        assert _wait(lambda: ws.sync_count == c0 + 1, qapp=qapp)
        assert fake.inputs["LTH Chat"] == ("browser_source", {"url": CHAT_URL, "width": 300, "height": 500,
                                                              "shutdown": False, "restart_when_active": False})
        assert [i["sourceName"] for i in fake.scenes["LTH Stream"]][-3:] == ["LTH Graphics", "LTH Chat",
                                                                              "LTH Alerts"]
        assert fake.enabled("LTH Chat") is True
        iid = _item_ids(fake)["LTH Chat"]
        assert _box(_last(fake, "SetSceneItemTransform", iid)["sceneItemTransform"]) == (100.0, 200.0, 300.0, 500.0)
        n = len(fake.names("CreateInput"))
        n0 = len(fake.requests)
        c0 = ws.sync_count
        ws.sync_sources(lay, {"scene": "live", "camera": {}, "layout": shown,
                              "streamlabs": {"alert_url": ALERT_URL, "chat_url": CHAT_URL}})
        assert _wait(lambda: ws.sync_count == c0 + 1, qapp=qapp)
        assert len(fake.names("CreateInput")) == n
        assert not [d for t, d in fake.requests[n0:] if t == "SetInputSettings" and d["inputName"] == "LTH Chat"]
        # sukurtas paslėptas, jei langelis scenoje nerodomas
        fake2 = FakeObs()
        ws2 = _connected(qapp, fake2)
        try:
            ws2.setup_stream("http://127.0.0.1:8399", lay, {"scene": "starting", "camera": {}}).result(10)
            c0 = ws2.sync_count
            ws2.sync_sources(lay, {"scene": "starting", "camera": {}, "streamlabs": {"chat_url": CHAT_URL}})
            assert _wait(lambda: ws2.sync_count == c0 + 1, qapp=qapp)
            assert "LTH Chat" in fake2.inputs and fake2.enabled("LTH Chat") is False
            assert fake2.scenes["LTH Stream"][-1]["sourceName"] == "LTH Chat"
        finally:
            ws2.disconnect()
            fake2.close()
    finally:
        ws.disconnect()
        fake.close()


def test_obs_wrong_password(qapp):
    fake = FakeObs()
    ws = obsws.ObsWs()
    statuses = []
    ws.status.connect(lambda t, c: statuses.append(t))
    ws.connect("127.0.0.1", fake.port, "nope")
    try:
        assert _wait(lambda: ws.state[0] == "Wrong password", qapp=qapp), ws.state
        assert fake.auth_ok is False and not ws.connected
        assert ws.request("SetCurrentProgramScene", {"sceneName": "x"}).exception() is not None
    finally:
        ws.disconnect()
        fake.close()
    assert ws.state == ("Off", "faint")


def test_obs_not_running(qapp):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    ws = obsws.ObsWs()
    ws.connect("127.0.0.1", port, "")
    try:
        assert _wait(lambda: ws.state[1] == "bad", qapp=qapp)
        assert ws.state[0] in ("OBS not running", "Can't reach OBS")
    finally:
        ws.disconnect()


# ====================================================================== Streamlabs socket.io
DONATION = ('42["event",{"type":"donation","message":[{"name":"Jonas","amount":"5.0000000000",'
            '"formatted_amount":"€5.00","currency":"EUR","message":"Gaz!","_id":"d1"}],"for":"streamlabs",'
            '"event_id":"evt_1"}]')
BIG = ('42["event",{"type":"donation","message":[{"name":"Rasa","amount":25,"formatted_amount":"€25.00",'
       '"_id":"d2"}],"for":"streamlabs"}]')
SMALL = ('42["event",{"type":"donation","message":[{"name":"Tomas","amount":"1.00","currency":"EUR",'
         '"_id":"d3"}],"for":"streamlabs"}]')
FOLLOW = '42["event",{"type":"follow","message":[{"name":"viewer_one","_id":"f1"}],"for":"twitch_account"}]'
SUB = ('42["event",{"type":"subscription","message":[{"name":"subber","months":3,"sub_plan":"1000","_id":"s1"}],'
       '"for":"twitch_account"}]')
YT_SUB = '42["event",{"type":"follow","message":[{"id":"UC1","name":"YT Fan"}],"for":"youtube_account"}]'
TEST_DON = ('42["event",{"type":"donation","message":[{"name":"Test","amount":"99","formatted_amount":"$99.00",'
            '"isTest":true,"_id":"t1"}],"for":"streamlabs"}]')


def test_parse_socketio_frames():
    assert streampkg.parse_socketio('0{"sid":"abc","upgrades":[],"pingInterval":25000,"pingTimeout":60000}') == \
        ("open", {"sid": "abc", "upgrades": [], "pingInterval": 25000, "pingTimeout": 60000})
    assert streampkg.parse_socketio("40") == ("connect", None)
    assert streampkg.parse_socketio("3") == ("pong", "")
    assert streampkg.parse_socketio("2") == ("ping", "")
    assert streampkg.parse_socketio("41") == ("disconnect", None)
    assert streampkg.parse_socketio('44"Not authorized"') == ("error", "Not authorized")
    assert streampkg.parse_socketio('42/ns,["event",{"type":"x"}]')[0] == "event"
    assert streampkg.parse_socketio('4212["event",{}]') == ("event", ["event", {}])
    assert streampkg.parse_socketio("") == ("unknown", None)
    assert streampkg.parse_socketio(b"\x00") == ("unknown", None)
    assert streampkg.parse_socketio("42[broken") == ("unknown", None)
    kind, data = streampkg.parse_socketio(DONATION)
    assert kind == "event" and data[0] == "event"
    ev = streampkg.streamlabs_events(data[1])
    assert ev == [{"name": "Jonas", "test": False, "id": "d1", "kind": "donation", "amount": "€5.00", "value": 5.0,
                   "type": "donation", "platform": "streamlabs", "currency": "EUR", "message": "Gaz!"}]
    assert streampkg.streamlabs_events(streampkg.parse_socketio(SMALL)[1][1])[0]["amount"] == "1.00 EUR"
    assert streampkg.streamlabs_events(streampkg.parse_socketio(FOLLOW)[1][1])[0]["kind"] == "follow"
    assert streampkg.streamlabs_events(streampkg.parse_socketio(SUB)[1][1])[0]["kind"] == "sub"
    assert streampkg.streamlabs_events(streampkg.parse_socketio(YT_SUB)[1][1])[0]["name"] == "YT Fan"
    assert streampkg.streamlabs_events({"type": "bits", "message": [{"name": "a", "amount": 100}]}) == []
    assert streampkg.streamlabs_events({"type": "donation", "message": [{"name": "", "amount": 1}]}) == []
    assert streampkg.streamlabs_events("nope") == []
    sc = streampkg.streamlabs_events({"type": "superchat", "message": [{"name": "Ona", "amount": "2000000",
                                                                         "displayString": "€2.00"}]})
    assert sc[0]["kind"] == "donation" and sc[0]["value"] == 2.0


def test_live_info_session_values():
    li = streampkg.LiveInfo()
    assert li.snapshot() == {"viewers": None, "last_donation": None, "top_donor": None, "last_follow": None,
                             "last_sub": None}
    for fr in (DONATION, BIG, SMALL, FOLLOW, SUB, TEST_DON, DONATION):
        for ev in streampkg.streamlabs_events(streampkg.parse_socketio(fr)[1][1]):
            li.apply(ev)
    s = li.snapshot()
    assert s["last_donation"] == {"name": "Tomas", "amount": "1.00 EUR"}  # dublikatas d1 ignoruotas
    assert s["top_donor"] == {"name": "Rasa", "amount": "€25.00"}
    assert s["last_follow"] == "viewer_one" and s["last_sub"] == "subber"
    li.set_viewers(37)
    assert li.snapshot()["viewers"] == 37
    li.viewers_t -= streampkg.VIEWERS_STALE_S + 1
    assert li.snapshot()["viewers"] is None


def test_parse_viewers():
    assert streampkg.parse_viewers("37") == 37
    assert streampkg.parse_viewers(" 1,204\n") == 1204
    assert streampkg.parse_viewers("lthracing is offline") is None
    assert streampkg.parse_viewers("") is None


class _Ctx:
    def __init__(self, data=None):
        class C:
            pass
        self.config = C()
        self.config.data = data if data is not None else {"driver_name": "Ignas Petraitis", "profile": "race",
                                                          "profiles": {"race": {"widgets": {}}}}
        self.saves = 0
        self.chat = None

    def save_config_soon(self):
        self.saves += 1


def test_streamlabs_client_against_fake_socketio(qapp):
    def handler(conn):
        conn.send('0{"sid":"x","upgrades":[],"pingInterval":5000,"pingTimeout":5000}')
        conn.send("40")
        conn.send(DONATION)
        conn.send(FOLLOW)
        conn.send(TEST_DON)
        conn.send("2")  # serverio ping (EIO4) - atsakom 3
        assert conn.recv() == "3"
        time.sleep(1.0)
    srv = FakeWsServer(handler)
    pkg = streampkg.StreamPackage(_Ctx())
    stop = threading.Event()
    th = threading.Thread(target=pkg._sl_run, args=("tok", stop, f"ws://127.0.0.1:{srv.port}/socket.io/?EIO=3"),
                          daemon=True)
    th.start()
    added = []
    pkg.event_added.connect(lambda: added.append(1))
    try:
        assert _wait(lambda: pkg.live.snapshot()["last_follow"] == "viewer_one", qapp=qapp)
        assert pkg.live.snapshot()["last_donation"] == {"name": "Jonas", "amount": "€5.00"}
        assert pkg.sl_status[0].startswith("Connected")
        # Stream Control įvykių sąrašas: naujausias pirmas, bandomasis pažymėtas
        assert _wait(lambda: len(pkg.recent_events()) == 3 and len(added) == 3, qapp=qapp)
        evs = pkg.recent_events()
        assert [e["type"] for e in evs] == ["donation", "follow", "donation"]
        assert evs[0]["test"] and evs[0]["name"] == "Test" and not evs[2]["test"]
        assert evs[2]["amount"] == "€5.00" and evs[2]["currency"] == "EUR" and evs[2]["message"] == "Gaz!"
        assert evs[1]["platform"] == "twitch" and evs[2]["platform"] == "streamlabs"
        assert not srv.errors
    finally:
        stop.set()
        th.join(5)
        srv.close()
        pkg.stop()


# ====================================================================== StreamPackage
def test_package_defaults_set_and_private_fields():
    ctx = _Ctx()
    pkg = streampkg.StreamPackage(ctx)
    st = ctx.config.data["stream_pkg"]
    assert st["theme"] == "trackmap-gold" and st["scene"] == "starting"
    assert st["brand"]["title"] == "Your Channel" and st["brand"]["subtitle"] == ""
    assert st["brand"]["socials"] == ["twitch.tv/yourname", "youtube.com/@yourname", "discord.gg/yourserver"]
    assert st["camera"] == {"show": True, "name": "", "corner": "br", "size": "m", "source": "lth", "device": "",
                            "device_name": "", "mirror": False}
    assert st["layout"] == {} and st["style"] == {} and st["custom"] == {} and st["media"] == {}
    assert st["brand"]["palette"] == {} and st["obs_exe"] == ""
    assert st["bar"] == {"show": True, "pos": "bottom",
                         "items": ["viewers", "last_donation", "top_donor", "last_follow"]}
    assert st["streamlabs"] == {"alert_url": "", "socket_token": "", "chat_url": ""}
    assert st["obs_ws"]["host"] == "127.0.0.1" and st["obs_ws"]["port"] == 4455
    assert st["countdown"] == {"end_ms": 0}
    v = pkg.version
    assert pkg.set("brand.title", "Team X") and pkg.version == v + 1 and ctx.saves == 1
    assert not pkg.set("brand.title", "Team X") and pkg.version == v + 1
    pkg.set("obs_ws.password", "pw")
    pkg.set("obs_exe", "C:\\obs\\obs64.exe")
    v2, body = pkg.wait_state(-1)
    pub = json.loads(body)
    assert v2 == pkg.version and pub["brand"]["title"] == "Team X"
    assert "obs_ws" not in pub and "obs_exe" not in pub
    assert pub["streamlabs"] == {"alert_set": False, "alert_bad": False, "chat_set": False, "chat_bad": False}
    assert pub["camera"]["source"] == "lth"
    # long-poll pažadinimas
    got = {}

    def waiter():
        got["r"] = pkg.wait_state(pkg.version, timeout=5)
    th = threading.Thread(target=waiter)
    th.start()
    time.sleep(0.1)
    pkg.set("scene", "live")
    th.join(3)
    assert got["r"][1] is not None and json.loads(got["r"][1])["scene"] == "live"
    assert pkg.wait_state(pkg.version, timeout=0.05)[1] is None
    assert pkg.wait_state(-1, timeout=5)[1] is not None
    # nėra žinių - null
    li = pkg.live_info()
    assert li == {"viewers": None, "last_donation": None, "top_donor": None, "last_follow": None, "last_sub": None,
                  "live": False, "obs_camera_error": "", "viewers_by": {"twitch": None, "youtube": None}}
    # OBS praneša, kad kameros negavo; kitas puslapis (naršyklė) - nieko nekeičia
    pkg.set_cameras({"cameras": [], "error": "OBS was started without camera access", "obs": True})
    assert pkg.live_info()["obs_camera_error"] == "OBS was started without camera access"
    pkg.set_cameras({"cameras": [{"id": "a", "name": "C922"}], "error": "Camera not found"})
    assert pkg.obs_camera_error.startswith("OBS was") and pkg.cameras == [{"id": "a", "name": "C922"}]
    pkg.set_cameras({"cameras": [{"id": "b", "name": "C922"}], "error": "", "obs": True})
    assert pkg.obs_camera_error == "" and pkg.cameras[0]["id"] == "b"
    assert pkg.twitch_channel() == ""
    pkg.stop()


def test_scene_change_moves_obs_sources(qapp):
    fake = FakeObs()
    ctx = _Ctx()
    pkg = streampkg.StreamPackage(ctx)
    pkg.set("obs_ws.port", fake.port)
    pkg.set("obs_ws.password", FakeObs.PASSWORD)
    pkg.set("camera.source", "obs")
    pkg.obs.windows = True
    pkg.connect_obs()
    try:
        assert pkg.get("obs_ws.auto") is True
        assert _wait(lambda: pkg.obs.connected, qapp=qapp), pkg.obs.state
        pkg.setup_obs("http://127.0.0.1:8399").result(10)
        assert fake.program == "LTH Stream"
        ids = _item_ids(fake)

        def state_of(name, n0):
            tr = _last(fake, "SetSceneItemTransform", ids[name])  # kas OBS'e dabar (siunčiama tik pasikeitus)
            return (_box(tr["sceneItemTransform"]) if tr else None, fake.enabled(name))

        n0 = len(fake.requests)
        pkg.set("scene", "live")
        assert _wait(lambda: state_of("LTH Game", n0) == ((0.0, 0.0, 1920.0, 1080.0), True), qapp=qapp)
        assert _wait(lambda: state_of("LTH iRacing UI", n0)[1] is False, qapp=qapp)
        assert _wait(lambda: state_of("LTH Camera", n0) == ((1400.0, 770.0, 480.0, 270.0), True), qapp=qapp)
        n0 = len(fake.requests)
        pkg.set("scene", "intro")
        assert _wait(lambda: state_of("LTH Game", n0)[1] is False and state_of("LTH iRacing UI", n0)[1] is False
                     and state_of("LTH Camera", n0)[1] is False, qapp=qapp)
        n0 = len(fake.requests)
        pkg.set("layout", {"brb": {"game": {"rect": [100, 100, 640, 360]}, "cam": {"hidden": True}}})
        pkg.set("scene", "brb")
        assert _wait(lambda: state_of("LTH iRacing UI", n0) == ((100.0, 100.0, 640.0, 360.0), True)
                     and state_of("LTH Game", n0)[1] is False and state_of("LTH Camera", n0)[1] is False, qapp=qapp)
        n0 = len(fake.requests)
        pkg.set("layout.brb.game", {"rect": [100, 100, 640, 360], "hidden": True})
        assert _wait(lambda: state_of("LTH iRacing UI", n0)[1] is False, qapp=qapp)
        n0 = len(fake.requests)
        pkg.set("layout.brb.cam", {"hidden": False, "rect": [0, 0, 320, 180]})
        assert _wait(lambda: state_of("LTH Camera", n0) == ((0.0, 0.0, 320.0, 180.0), True), qapp=qapp)
        # programos scena nekeičiama: puslapis pats seka sceną
        assert [d["sceneName"] for d in fake.names("SetCurrentProgramScene")] == ["LTH Stream"]
        pkg.disconnect_obs()
        assert pkg.get("obs_ws.auto") is False and not pkg.obs.active()
    finally:
        pkg.stop()
        fake.close()


def test_parse_themes_formats():
    literal = """window.LTH_THEMES = [{id: "trackmap-gold", name: 'Track Map', idea: "x", palette: {a: 1}},
                 {"id": "neon-x", "name": "Neon \\"X\\""}]"""
    assert streampkg.parse_themes(literal) == [{"id": "trackmap-gold", "name": "Track Map", "idea": "x"},
                                               {"id": "neon-x", "name": 'Neon "X"', "idea": ""}]
    gen = """const P = { gold: {bg: "#0b0b0d", bg2: "#17150f", fg: "#f7f3ea", accent: "#f2b632", accent2: "#ffffff"} };
    const IDEAS = [
      ["trackmap", "Track Map", "gold", "ice", "Saira", "sharp"],
      ["glow", "Minimal Glow", "sunset", "rose", "Outfit", "round"],
    ];
    T.push({id: idea + "-" + p, name: label});"""
    t = streampkg.parse_themes(gen)
    assert [x["id"] for x in t] == ["trackmap-gold", "trackmap-ice", "glow-sunset", "glow-rose"]
    assert t[0]["name"] == "Track Map · Gold" and t[0]["colors"]["accent"] == "#f2b632"
    assert streampkg.parse_themes("") == [] and streampkg.parse_themes("garbage {") == []
    real = streampkg.load_themes()
    if os.path.isfile(os.path.join(streampkg.DATA_DIR, "themes.js")):
        assert len(real) == 108 and real[0]["id"] == "night3d-gold" and any(t["id"] == "trackmap-gold" for t in real)
    assert streampkg.load_themes("/nonexistent/themes.js") == []


def test_safe_file(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x.js").write_text("1")
    (tmp_path / "secret.txt").write_text("s")
    base = str(tmp_path / "a")
    assert streampkg.safe_file(base, "x.js") == os.path.realpath(str(tmp_path / "a" / "x.js"))
    for bad in ("../secret.txt", "a/../../secret.txt", "/etc/passwd", "..", "", "x.js/", "C:/x", "..\\secret.txt",
                "x\x00.js", "./x.js", "missing.js"):
        assert streampkg.safe_file(base, bad) is None, bad


def test_load_layout_fallback(tmp_path):
    assert streampkg.load_layout(str(tmp_path / "none.json")) == streampkg.DEFAULT_LAYOUT
    p = tmp_path / "l.json"
    p.write_text(json.dumps({"camera": {"m": [500, 280]}, "scenes": {"brb": {"game": [1, 2, 3, 4]}}}))
    lay = streampkg.load_layout(str(p))
    assert lay["camera"]["m"] == [500, 280] and lay["camera"]["margin"] == 40
    assert lay["scenes"]["brb"]["game"] == [1, 2, 3, 4] and lay["scenes"]["starting"]["game"] == [560, 300, 800, 450]


# ====================================================================== HTTP maršrutai (tikra programa)
@pytest.fixture()
def oapp(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from PySide6.QtCore import QRect
    from lth_overlays.app import OverlayApp
    from lth_overlays.config import Config
    from lth_overlays.sources import DemoSource
    cfg = Config(str(tmp_path / "config.json"))
    cfg.data["onboarding_done"] = True
    app = OverlayApp(qapp, DemoSource, cfg, virtual_screen=QRect(0, 0, 1920, 1080))
    yield app
    app.obs.stop()
    app.stream.stop()
    for w in app.widgets.values():
        w.close()
    if app.control is not None:
        app.control.deleteLater()


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _get(port, path, timeout=10):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    c.request("GET", path)
    r = c.getresponse()
    body = r.read()
    c.close()
    return r, body


@pytest.fixture()
def server(oapp):
    oapp.obs.cfg.update({"enabled": True, "port": _free_port()})
    oapp.obs.apply()
    assert oapp.obs.running()
    _KEY[0] = oapp.obs.studio_key
    return oapp.obs.port()


_KEY = [""]  # paskutinio serverio studijos raktas


def test_http_stream_routes(oapp, server, monkeypatch):
    port = server
    pkg = oapp.stream
    # būsena
    r, body = _get(port, "/stream/state.json")
    assert r.status == 200 and int(r.getheader("X-Version")) == pkg.version
    assert r.getheader("Access-Control-Allow-Origin") is None
    st = json.loads(body)
    assert st["theme"] == "trackmap-gold" and "obs_ws" not in st and "socket_token" not in st["streamlabs"]
    # long-poll: versijos pasikeitimas pažadina laukiantį
    v = pkg.version
    out = {}

    def poll():
        out["r"] = _get(port, f"/stream/state.json?v={v}")
    th = threading.Thread(target=poll)
    t0 = time.monotonic()
    th.start()
    time.sleep(0.3)
    assert th.is_alive()  # laukia
    pkg.set("brand.title", "Changed")
    th.join(5)
    r2, b2 = out["r"]
    assert r2.status == 200 and json.loads(b2)["brand"]["title"] == "Changed"
    assert int(r2.getheader("X-Version")) == v + 1 and time.monotonic() - t0 < 4
    # timeout -> 204
    monkeypatch.setattr(streampkg, "LONGPOLL_S", 0.3)
    r3, b3 = _get(port, f"/stream/state.json?v={pkg.version}")
    assert r3.status == 204 and b3 == b"" and int(r3.getheader("X-Version")) == pkg.version
    # live.json - nieko nežinom: null
    r4, b4 = _get(port, "/stream/live.json")
    assert r4.status == 200 and r4.getheader("Content-Type") == "application/json"
    assert json.loads(b4) == {"viewers": None, "last_donation": None, "top_donor": None, "last_follow": None,
                              "last_sub": None, "live": False, "obs_camera_error": "", "viewers_by": {"twitch": None, "youtube": None}}
    # kelio apsauga
    for bad in ("/stream/assets/../obs.py", "/stream/assets/../../lth_overlays/obs.py",
                "/stream/assets/%2e%2e/%2e%2e/obs.py", "/stream/assets/..%2f..%2fobs.py",
                "/stream/fonts/../brand/lth-logo.png", "/stream/fonts/%2e%2e%2fbrand%2flth-logo.png",
                "/stream/assets/", "/stream/assets/nope.js", "/stream/nope", "/stream/assets//etc/passwd"):
        rb, _ = _get(port, bad)
        assert rb.status == 404, bad
    # failai ir tipai
    font = sorted(f for f in os.listdir(streampkg.FONTS_DIR) if f.endswith(".ttf"))[0]
    rf, bf = _get(port, f"/stream/fonts/{font}")
    assert rf.status == 200 and rf.getheader("Content-Type") == "font/ttf" and len(bf) > 1000
    rl, bl = _get(port, "/stream/logo")
    assert rl.status == 200 and rl.getheader("Content-Type") == "image/png" and bl[:4] == b"\x89PNG"
    rc, _ = _get(port, "/stream/assets/CONTRACT.md")
    assert rc.status == 200
    if os.path.isfile(os.path.join(streampkg.DATA_DIR, "themes.js")):
        rj, _ = _get(port, "/stream/assets/themes.js")
        assert rj.status == 200 and rj.getheader("Content-Type").startswith("text/javascript")
    if os.path.isfile(os.path.join(streampkg.DATA_DIR, "scene.html")):
        for sc in ("intro", "starting", "live", "brb", "outro"):
            rs, bs = _get(port, f"/stream/{sc}?demo=1&theme=glow-rose")
            assert rs.status == 200 and rs.getheader("Content-Type").startswith("text/html") and b"<" in bs
        rr, _ = _get(port, "/stream/live/?demo=1")
        assert rr.status == 301 and rr.getheader("Location") == "/stream/live?demo=1"
    # senieji valdiklių maršrutai nepakeisti, sąraše yra scenos
    ri, bi = _get(port, "/")
    assert ri.status == 200 and b"/stream/starting" in bi and b"/w/standings" in bi
    rw, _ = _get(port, "/w/standings")
    assert rw.status == 200 and rw.getheader("Access-Control-Allow-Origin") is None


def test_logo_route_legacy_path(oapp, server, tmp_path):
    from lth_overlays.obs import BLANK_PNG
    p = tmp_path / "old.png"
    p.write_bytes(BLANK_PNG)
    oapp.stream.set("brand.logo", str(p))  # senesnė versija saugojo kelią
    r, b = _get(server, "/stream/logo")
    assert r.status == 200 and b == BLANK_PNG
    for bad in ("mine.svg", "x.exe"):
        (tmp_path / bad).write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
        oapp.stream.set("brand.logo", str(tmp_path / bad))
        r, b = _get(server, "/stream/logo")
        assert r.getheader("Content-Type") == "image/png" and b != BLANK_PNG and b[:4] == b"\x89PNG"


# ====================================================================== POST (studija)
def _post(qapp, port, path, body=b"", headers=None, studio=True, host=None, length=True, method="POST"):
    """Užklausa kitoje gijoje (serveris darbą perduoda UI gijai), o čia sukam Qt įvykius."""
    hdr = {"X-LTH-Studio": _KEY[0]} if studio else {}
    hdr.update(headers or {})
    out = {}

    def run():
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
            c.putrequest(method, path, skip_host=host is not None, skip_accept_encoding=True)
            if host is not None:
                c.putheader("Host", host)
            for k, v in hdr.items():
                c.putheader(k, v)
            if length:
                c.putheader("Content-Length", str(len(body)))
            c.endheaders(body or None)
            r = c.getresponse()
            out["r"] = (r.status, {k.lower(): v for k, v in r.getheaders()}, r.read())
            c.close()
        except Exception as e:  # noqa: BLE001
            out["e"] = e
    th = threading.Thread(target=run)
    th.start()
    while th.is_alive():
        qapp.processEvents()
        time.sleep(0.003)
    if "e" in out:
        raise out["e"]
    status, h, data = out["r"]
    if h.get("content-type") == "application/json" and data:
        data = json.loads(data)
    return status, h, data


def test_post_security(oapp, server, qapp):
    port = server
    pkg = oapp.stream
    v = pkg.version
    good = json.dumps({"theme": "glow-rose"}).encode()
    p = "/stream/state.json"
    cases = [
        (dict(studio=False), 403),
        (dict(headers={"X-LTH-Studio": "1"}, studio=False), 403),  # iki 0.9.2 užteko šito
        (dict(headers={"X-LTH-Studio": "\u00e9"}, studio=False), 403),
        (dict(host=f"evil.example:{port}"), 403),
        (dict(host="127.0.0.1:1"), 403),
        (dict(headers={"Origin": "http://evil.example"}), 403),
        (dict(headers={"Origin": "null"}), 403),
        (dict(headers={"Origin": f"https://127.0.0.1:{port}"}), 403),
        (dict(length=False), 411),
    ]
    for kw, code in cases:
        st, h, data = _post(qapp, port, p, good, **kw)
        assert st == code, (kw, st, data)
        assert data["ok"] is False and "access-control-allow-origin" not in h
    st, h, data = _post(qapp, port, p, b"{" + b" " * (512 * 1024) + b"}")
    assert st == 413
    for bad in (b"{nope", b"[1, 2]", b'{"theme": NaN}', "{\"theme\": \"\xff\"}".encode("latin-1"),
                b'{"scene": "nope"}', b'{"brand": "x"}', b'{"layout": {"live": {"bug": {"x": "10"}}}}',
                b'{"layout": {"live": {"game": {"rect": [1, 2, 3]}}}}', b'{"camera": {"source": "usb"}}',
                b'{"custom": {"starting": [{"text": "no id"}]}}', b'{"media": {"intro": {"volume": 2}}}',
                b'{"streamlabs": {"alert_url": 5}}', b'{"countdown": {"end_ms": true}}'):
        st, h, data = _post(qapp, port, p, bad)
        assert st == 400, bad
    assert pkg.version == v and pkg.get("theme") == "trackmap-gold"
    # kiti tinklalapiai negauna CORS leidimo
    st, h, _ = _post(qapp, port, p, b"", method="OPTIONS", length=False)
    assert st == 405 and "access-control-allow-origin" not in h and "access-control-allow-methods" not in h
    # nežinomas kelias
    assert _post(qapp, port, "/stream/other", b"{}")[0] == 404
    # localhost ir tikras Origin - tinka
    st, h, data = _post(qapp, port, p, good, host=f"localhost:{port}", headers={"Origin": f"http://localhost:{port}"})
    assert st == 200 and data["ok"] and data["version"] == v + 1 and "access-control-allow-origin" not in h
    assert data["state"]["theme"] == "glow-rose"


def test_post_state_changes_only_what_is_sent_and_keeps_secrets(oapp, server, qapp):
    port = server
    pkg = oapp.stream
    pkg.set("streamlabs.socket_token", "tok")
    pkg.set("obs_ws.password", "pw")
    pkg.set("obs_exe", "C:/OBS/obs64.exe")
    pkg.set("brand.socials", ["a", "b", "c"])
    v = pkg.version
    got = {}

    def poll():
        got["r"] = _get(port, f"/stream/state.json?v={v}")
    th = threading.Thread(target=poll)
    th.start()
    time.sleep(0.2)
    body = {"version": 999, "theme": "glow-rose", "scene": "live",
            "brand": {"title": "Team", "subtitle": "GT3", "logo": "C:/Windows/evil.png", "accent": "#ff0000",
                      "accent2": "", "socials": ["x"], "palette": {"bg": "#000000"}},
            "texts": {"starting": "Soon"}, "camera": {"show": True, "source": "obs", "device": "abc", "mirror": True},
            "countdown": {"end_ms": 123}, "bar": {"show": False, "pos": "top", "items": ["viewers"]},
            "layout": {"live": {"bug": {"x": 100, "y": 50, "s": 1.5}, "cam": {"rect": [0, 0, 320, 180]}}},
            "style": {"title": {"color": "#ff0000", "opacity": 0.5, "font": "Oswald"}},
            "custom": {"starting": [{"id": "t1", "text": "Hi"}]},
            "media": {"intro": {"loop": False, "file": "../../x", "kind": "video"}},
            "streamlabs": {"alert_url": "https://streamlabs.com/alert-box/v3/0A1B2C3D", "chat_url": "https://c",
                           "socket_token": "HACK"},
            "obs_ws": {"password": "hack"}, "obs_exe": "evil.exe"}
    st, h, data = _post(qapp, port, "/stream/state.json", json.dumps(body).encode(),
                        headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"})
    assert st == 200 and data["ok"] and data["version"] == v + 1
    th.join(5)
    r, b = got["r"]
    pub = json.loads(b)
    assert r.status == 200 and int(r.getheader("X-Version")) == v + 1 and pub["theme"] == "glow-rose"
    s = pkg.state
    assert s["scene"] == "live" and s["version"] == v + 1
    assert s["brand"]["title"] == "Team" and s["brand"]["socials"] == ["x"] and s["brand"]["logo"] == ""
    assert s["camera"]["source"] == "obs" and s["camera"]["mirror"] is True
    assert s["camera"]["corner"] == "br"  # trūkstami raktai - numatytieji
    assert s["layout"] == body["layout"] and s["style"] == body["style"] and s["custom"] == body["custom"]
    assert s["media"] == {}  # failo nėra - studija medijos nesukuria
    assert s["streamlabs"] == {"alert_url": "https://streamlabs.com/alert-box/v3/0A1B2C3D", "chat_url": "https://c",
                               "socket_token": "tok"}
    assert s["obs_ws"]["password"] == "pw" and s["obs_exe"] == "C:/OBS/obs64.exe"
    assert "obs_exe" not in pub and "obs_ws" not in pub and data["state"] == pub
    assert pub["streamlabs"] == {"alert_set": True, "alert_bad": False, "chat_set": False, "chat_bad": True}
    # tas pats dar kartą - versija nesikeičia; vienas laukas - viena versija
    assert _post(qapp, port, "/stream/state.json", json.dumps(body).encode())[2]["version"] == v + 1
    st, _, data = _post(qapp, port, "/stream/state.json", b'{"texts": {"starting": "Later"}, "theme": "glow-rose"}')
    assert data["version"] == v + 2 and pkg.get("texts.outro") == "Thanks for watching" and pkg.get("texts.starting") == "Later" and pkg.get("texts.brb") == "Be right back"


def _png(w=2, h=2):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImage
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(0xFF336699)
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba.data())


def test_post_logo(oapp, server, qapp, tmp_path):
    port, pkg = server, oapp.stream
    png = _png()
    st, h, data = _post(qapp, port, "/stream/logo", png, headers={"Content-Type": "image/png"})
    assert st == 200 and data["ok"] and data["logo"].startswith("stream_logo.png?")
    assert pkg.get("brand.logo") == data["logo"] and (tmp_path / "stream_logo.png").read_bytes() == png
    r, b = _get(port, "/stream/logo")
    assert r.status == 200 and r.getheader("Content-Type") == "image/png" and b == png
    gif = b"GIF89a" + b"\x01\x00\x01\x00" + b"\x00" * 20
    st, _, data2 = _post(qapp, port, "/stream/logo", gif)
    assert st == 200 and data2["logo"].startswith("stream_logo.gif?") and data2["logo"] != data["logo"]
    assert not (tmp_path / "stream_logo.png").exists() and (tmp_path / "stream_logo.gif").exists()
    r, b = _get(port, "/stream/logo")
    assert r.getheader("Content-Type") == "image/gif" and b == gif
    # kas kartą kita reikšmė (puslapiai parsisiunčia iš naujo)
    assert _post(qapp, port, "/stream/logo", gif)[2]["logo"] != data2["logo"]
    for bad in (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', b"MZ\x90\x00" * 10,
                b"", b"RIFF\x00\x00\x00\x00WAVE"):
        st, _, d = _post(qapp, port, "/stream/logo", bad)
        assert st == 415 and not d["ok"], bad
    assert _post(qapp, port, "/stream/logo", b"\x89PNG" + b"\x00" * (4 * 1024 * 1024))[0] == 413
    assert _post(qapp, port, "/stream/logo", png, studio=False)[0] == 403
    webp = b"RIFF\x10\x00\x00\x00WEBPVP8 " + b"\x00" * 8
    assert _post(qapp, port, "/stream/logo", webp)[2]["logo"].startswith("stream_logo.webp?")
    assert streampkg.sniff_image(b"\xff\xd8\xff\xe0") == "jpg"
    # atstatymas - LTH logotipas, failai pašalinti
    pkg.clear_logo()
    r, b = _get(port, "/stream/logo")
    assert b[:4] == b"\x89PNG" and b != png and not list(tmp_path.glob("stream_logo*"))
    # įrašytas logo kelias iš studijos nepriimamas
    _post(qapp, port, "/stream/state.json", json.dumps({"brand": {"logo": "/etc/passwd.png"}}).encode())
    assert pkg.get("brand.logo") == ""


def test_post_devices(oapp, server, qapp):
    port, pkg = server, oapp.stream
    seen = []
    pkg.status_changed.connect(lambda: seen.append(1))
    body = json.dumps({"cameras": [{"id": "abc", "name": "Logitech C920"}, {"bad": 1}, {"id": "", "name": "x"},
                                   {"id": "d2", "name": "OBS Virtual Camera"}]}).encode()
    st, h, data = _post(qapp, port, "/stream/devices", body)
    assert st == 200 and data == {"ok": True, "cameras": 3} and seen
    assert pkg.cameras[0] == {"id": "abc", "name": "Logitech C920"} and pkg.cameras[2]["id"] == "d2"
    # puslapis (engine.js, taip pat ir OBS) rakto neturi: užtenka application/json - kitos svetainės taip siųsti negali
    st, _, _ = _post(qapp, port, "/stream/devices", body, studio=False, headers={"Content-Type": "application/json"})
    assert st == 200
    assert _post(qapp, port, "/stream/devices", body, studio=False, headers={"Content-Type": "text/plain"})[0] == 403
    assert _post(qapp, port, "/stream/devices", body, headers={"Origin": "http://evil.example"})[0] == 403
    assert _post(qapp, port, "/stream/devices", b'{"cameras": 5}')[0] == 400
    assert _post(qapp, port, "/stream/devices", b"{" + b" " * 70000 + b"}")[0] == 413


MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + bytes(range(256)) * 40
MOV = b"\x00\x00\x00\x14ftypqt  \x00\x00\x02\x00" + b"\x01" * 100
WEBM = b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\x82\x84webm" + b"\x02" * 100


def test_sniff_media():
    assert streampkg.sniff_media(MP4) == ("video", "mp4")
    assert streampkg.sniff_media(MOV) == ("video", "mov")
    assert streampkg.sniff_media(WEBM) == ("video", "webm")
    assert streampkg.sniff_media(b"\x1a\x45\xdf\xa3" + b"\x00" * 40 + b"matroska") == ("video", "mkv")
    assert streampkg.sniff_media(_png()) == ("image", "png")
    assert streampkg.sniff_media(b"GIF87a" + b"\x00" * 10) == ("image", "gif")
    for bad in (b"<svg", b"\x00" * 16, b"ID3\x03" + b"\x00" * 20, b"PK\x03\x04" + b"\x00" * 20):
        assert streampkg.sniff_media(bad) is None


def test_store_media_chunked(tmp_path, monkeypatch, qapp):
    pkg = streampkg.StreamPackage(_Ctx())
    pkg.files_dir = str(tmp_path)
    monkeypatch.setattr(streampkg, "CHUNK", 1000)
    data = MP4 + b"\x07" * 5000
    asked = []
    pos = [0]

    def read(n):
        asked.append(n)
        out = data[pos[0]:pos[0] + n]
        pos[0] += len(out)
        return out
    entry = pkg.store_media("outro", read, len(data))
    assert max(asked) <= 1000 and len(asked) >= len(data) // 1000
    assert entry["kind"] == "video" and entry["file"].startswith("stream_media_outro.mp4?")
    assert (tmp_path / "stream_media_outro.mp4").read_bytes() == data
    assert not list(tmp_path.glob(".stream_media_*"))  # laikini failai nelieka
    # nutrūkęs įkėlimas - nieko nekeičia, laikinas failas pašalintas
    pos[0] = 0
    with pytest.raises(streampkg.UploadError):
        pkg.store_media("intro", read, len(data) + 10)
    assert "intro" not in pkg.get("media") and not list(tmp_path.glob(".stream_media_*"))
    pkg.stop()


def test_post_media_and_ranges(oapp, server, qapp, tmp_path, monkeypatch):
    port, pkg = server, oapp.stream
    v = pkg.version
    st, h, data = _post(qapp, port, "/stream/media?scene=intro", MP4)
    assert st == 200 and data["ok"]
    m = data["media"]
    assert m["kind"] == "video" and m["file"].startswith("stream_media_intro.mp4?")
    assert {k: m[k] for k in ("fit", "loop", "sound", "volume", "graphics")} == streampkg.MEDIA_DEFAULTS
    assert pkg.version == v + 1 and json.loads(_get(port, "/stream/state.json")[1])["media"]["intro"] == m
    size = len(MP4)
    r, b = _get(port, "/stream/media/intro")
    assert r.status == 200 and b == MP4 and r.getheader("Content-Type") == "video/mp4"
    assert r.getheader("Accept-Ranges") == "bytes" and r.getheader("Access-Control-Allow-Origin") is None

    def ranged(rng):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", "/stream/media/intro", headers={"Range": rng})
        rr = c.getresponse()
        body = rr.read()
        c.close()
        return rr, body
    rr, body = ranged("bytes=0-99")
    assert rr.status == 206 and body == MP4[:100] and rr.getheader("Content-Range") == f"bytes 0-99/{size}"
    assert rr.getheader("Content-Length") == "100"
    rr, body = ranged("bytes=100-")
    assert rr.status == 206 and body == MP4[100:] and rr.getheader("Content-Range") == f"bytes 100-{size - 1}/{size}"
    rr, body = ranged("bytes=-10")
    assert rr.status == 206 and body == MP4[-10:]
    rr, body = ranged(f"bytes=5-{size * 3}")
    assert rr.status == 206 and body == MP4[5:]
    for bad in (f"bytes={size}-", "bytes=abc", "bytes=9-3", "bytes=-0", "items=0-1", "bytes=0-1,4-5", "bytes=-"):
        rr, body = ranged(bad)
        assert rr.status == 416 and rr.getheader("Content-Range") == f"bytes */{size}", bad
    # parinktys lieka, pakeitus failą į paveikslėlį
    pkg.set("media.intro.loop", False)
    png = _png()
    st, _, data = _post(qapp, port, "/stream/media?scene=intro", png)
    assert data["media"]["kind"] == "image" and data["media"]["loop"] is False
    assert data["media"]["file"].startswith("stream_media_intro.png?")
    assert not (tmp_path / "stream_media_intro.mp4").exists()
    r, b = _get(port, "/stream/media/intro")
    assert r.getheader("Content-Type") == "image/png" and b == png
    st, _, data = _post(qapp, port, "/stream/media?scene=outro", MOV)
    assert _get(port, "/stream/media/outro")[0].getheader("Content-Type") == "video/quicktime"
    st, _, data = _post(qapp, port, "/stream/media?scene=live", WEBM)
    assert _get(port, "/stream/media/live")[0].getheader("Content-Type") == "video/webm"
    # studija keičia tik parinktis
    _post(qapp, port, "/stream/state.json", json.dumps({"media": {
        "intro": {"volume": 0.5, "fit": "contain", "file": "../../config.json", "kind": "video"},
        "brb": {"loop": True}}}).encode())
    mi = pkg.get("media")
    assert mi["intro"]["volume"] == 0.5 and mi["intro"]["fit"] == "contain" and mi["intro"]["kind"] == "image"
    assert mi["intro"]["file"].startswith("stream_media_intro.png?") and "brb" not in mi and "outro" in mi
    # atmetimai
    assert _post(qapp, port, "/stream/media?scene=intro", b"<svg></svg>" + b" " * 20)[0] == 415
    assert _post(qapp, port, "/stream/media?scene=intro", b"\x00\x01")[0] == 415
    assert _post(qapp, port, "/stream/media?scene=nope", MP4)[0] == 400
    assert _post(qapp, port, "/stream/media?scene=intro", MP4, studio=False)[0] == 403
    assert _post(qapp, port, "/stream/media?scene=intro", MP4, host="evil:1")[0] == 403
    assert _post(qapp, port, "/stream/media?scene=intro", MP4, length=False)[0] == 411
    monkeypatch.setattr(streampkg, "MEDIA_MAX", 1000)
    assert _post(qapp, port, "/stream/media?scene=intro", MP4)[0] == 413
    monkeypatch.setattr(streampkg, "MEDIA_MAX", 300 * 1024 * 1024)
    assert pkg.get("media.intro.kind") == "image"
    # pašalinimas
    v = pkg.version
    st, _, data = _post(qapp, port, "/stream/media?scene=intro&clear=1", b"")
    assert st == 200 and data == {"ok": True, "media": None} and pkg.version == v + 1
    assert "intro" not in pkg.get("media") and not list(tmp_path.glob("stream_media_intro*"))
    assert _get(port, "/stream/media/intro")[0].status == 404
    assert _post(qapp, port, "/stream/media?scene=intro&clear=1", b"", studio=False)[0] == 403
    for bad in ("/stream/media/brb", "/stream/media/../config.json", "/stream/media/", "/stream/media/x"):
        assert _get(port, bad)[0].status == 404, bad
    # failas dingo iš disko - 404
    os.remove(pkg.media_file("outro")[0])
    assert _get(port, "/stream/media/outro")[0].status == 404


def test_program_studio_and_fit_routes(oapp, server, tmp_path, monkeypatch):
    port = server
    d = tmp_path / "stream"
    d.mkdir()
    (d / "scene.html").write_text("<html>scene</html>")
    monkeypatch.setattr(streampkg, "DATA_DIR", str(d))
    r, b = _get(port, "/stream/program?demo=1")
    assert r.status == 200 and b == b"<html>scene</html>" and r.getheader("Content-Type").startswith("text/html")
    r, _ = _get(port, "/stream/program/?x=1")
    assert r.status == 301 and r.getheader("Location") == "/stream/program?x=1"
    k = oapp.obs.studio_key
    assert _get(port, "/stream/studio")[0].status == 403  # naršyklei - ne
    assert _get(port, f"/stream/studio?k={k}")[0].status == 404
    (d / "studio.html").write_text("<html>studio</html>")
    r, b = _get(port, f"/stream/studio?k={k}")
    assert r.status == 200 and b == b"<html>studio</html>" and r.getheader("Access-Control-Allow-Origin") is None
    r, _ = _get(port, "/stream/studio/")
    assert r.status == 301 and r.getheader("Location") == "/stream/studio"
    r, b = _get(port, "/w/chat?fit=1")
    assert r.status == 200 and b"fit=true" in b
    r, b = _get(port, "/w/chat")
    assert r.status == 200 and b"object-fit" not in b
    ri, bi = _get(port, "/")
    assert b"/stream/program" in bi


def test_obslaunch_find_and_launch(tmp_path):
    from lth_overlays import obslaunch as L
    pf = str(tmp_path / "pf")
    env = {"ProgramFiles": pf, "ProgramFiles(x86)": str(tmp_path / "pf86")}
    reg = {}
    exe_pf = os.path.join(pf, "obs-studio", "bin", "64bit", "obs64.exe")
    exe_reg = os.path.join(str(tmp_path / "reg"), "bin", "64bit", "obs64.exe")
    exe_wow = os.path.join(str(tmp_path / "wow"), "bin", "64bit", "obs64.exe")
    exists = set()
    isfile = exists.__contains__
    assert L.find_obs("", env, reg.get, isfile) == ""
    assert exe_pf in L.candidates(env, reg.get)
    exists.add(exe_pf)
    assert L.find_obs("", env, reg.get, isfile) == exe_pf
    reg[r"SOFTWARE\WOW6432Node\OBS Studio"] = str(tmp_path / "wow")
    exists.add(exe_wow)
    assert L.find_obs("", env, reg.get, isfile) == exe_wow  # registras pirmiau Program Files
    reg[r"SOFTWARE\OBS Studio"] = str(tmp_path / "reg")
    exists.add(exe_reg)
    assert L.candidates(env, reg.get)[0] == exe_reg and L.find_obs("", env, reg.get, isfile) == exe_reg
    saved = os.path.join(str(tmp_path), "D", "obs64.exe")
    exists.add(saved)
    assert L.find_obs(saved, env, reg.get, isfile) == saved
    assert L.find_obs(os.path.join(str(tmp_path), "gone", "obs64.exe"), env, reg.get, isfile) == exe_reg
    other = os.path.join(str(tmp_path), "D", "evil.exe")
    exists.add(other)
    assert L.find_obs(other, env, reg.get, isfile) == exe_reg
    assert L.is_obs_exe("C:/x/OBS64.EXE") and not L.is_obs_exe("C:/x/obs.exe")
    # ar veikia: tasklist be konsolės, be shell
    calls = []

    class R:
        def __init__(self, out):
            self.stdout = out

    def run_yes(args, **kw):
        calls.append((args, kw))
        return R('"obs64.exe","4120","Console","1","250,000 K"\r\n')
    assert L.obs_running(run_yes)
    args, kw = calls[0]
    assert args[0].lower().endswith("tasklist.exe") and args[1:3] == ["/FI", "IMAGENAME eq obs64.exe"]
    assert kw["creationflags"] == L.CREATE_NO_WINDOW and not kw.get("shell")
    assert not L.obs_running(lambda a, **k: R("INFO: No tasks are running which match the specified criteria."))

    def boom(*a, **k):
        raise OSError("no tasklist")
    assert not L.obs_running(boom)
    # paleidimas: vėliavėlė, darbo katalogas, atskirtas procesas, be konsolės ir shell
    assert L.launch_args(exe_reg) == ([exe_reg, "--enable-media-stream"], os.path.dirname(exe_reg))
    started = []
    L.start_obs(exe_reg, lambda args, **kw: started.append((args, kw)))
    args, kw = started[0]
    assert args == [exe_reg, "--enable-media-stream"] and kw["cwd"] == os.path.dirname(exe_reg)
    assert kw["creationflags"] & L.DETACHED_PROCESS and not kw.get("shell") and kw["close_fds"]


# ====================================================================== Control Center
def test_stream_tab_is_top_level(oapp, qapp):
    from lth_overlays.control.center import NAV_MAIN, NAV_MORE
    keys = [k for k, _ in NAV_MAIN]
    assert keys[-1] == "stream" and keys[keys.index("drivers") + 1] == "stream"
    assert "stream" not in {k for k, _, _ in NAV_MORE}
    oapp.open_control_center()
    cc = oapp.control
    assert cc.minimumWidth() >= 1180
    cc.resize(1400, 880)
    qapp.processEvents()
    cc._compact = -1
    cc._fit_topnav()
    if cc.width() >= 1400:  # Windows neleidžia lango, platesnio už ekraną (CI ekranas 1024 px)
        assert cc._compact == 0  # numatytame dydyje viskas telpa su profilio užrašu
    cc.resize(cc.minimumWidth(), 760)
    qapp.processEvents()
    cc._fit_topnav()
    tight = 2 if cc.width() >= cc.minimumWidth() else 3
    assert cc._compact <= tight and cc._topbar_w.layout().sizeHint().width() <= cc.width() - 44, cc.width()
    cc.go("stream")
    assert cc._nav["stream"].isChecked()


def test_stream_page_controls(oapp, qapp, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    oapp.open_control_center()
    cc = oapp.control
    cc.go("stream")
    qapp.processEvents()
    page = cc._pages["stream"].settings
    pkg = oapp.stream
    # scenos
    page.scene_btns["live"].click()
    assert pkg.get("scene") == "live" and page.scene_btns["live"].isChecked()
    assert not page.scene_btns["starting"].isChecked()
    # atgalinis laikmatis
    t0 = time.time() * 1000
    page._countdown(5)
    assert abs(pkg.get("countdown.end_ms") - (t0 + 300_000)) < 5000
    assert "left" in page.cd_state.text()
    pkg.set("countdown.end_ms", 0)
    assert page.cd_state.text() == "Off"
    # temos
    if page._tiles:
        key = list(page._tiles)[3]
        QTest.mouseClick(page._tiles[key], Qt.MouseButton.LeftButton)
        assert pkg.get("theme") == key and page._tiles[key].selected
        assert sum(t.selected for t in page._tiles.values()) == 1
    # tekstas su atidėjimu
    v = pkg.version
    page.e_title.setFocus()
    QTest.keyClicks(page.e_title, "!")
    assert pkg.get("brand.title") == "Your Channel" and pkg.version == v
    assert _wait(lambda: pkg.get("brand.title") == "Your Channel!", 2, qapp)
    page.e_socials[1].setText("youtube.com/@lth")
    page.e_socials[1].textEdited.emit("youtube.com/@lth")
    page._flush("brand.socials")
    assert pkg.get("brand.socials") == ["twitch.tv/yourname", "youtube.com/@lth", "discord.gg/yourserver"]
    # kamera, juosta
    page.s_corner.changed.emit("tl")
    page.s_size.changed.emit("l")
    page.t_cam.click()
    assert pkg.get("camera.corner") == "tl" and pkg.get("camera.size") == "l" and pkg.get("camera.show") is False
    page.chips["last_sub"].click()
    page.chips["viewers"].click()
    assert pkg.get("bar.items") == ["last_donation", "top_donor", "last_follow", "last_sub"]
    page.s_pos.changed.emit("top")
    assert pkg.get("bar.pos") == "top"
    # spalvos
    page.c_acc.changed.emit("#ff0000")
    assert pkg.get("brand.accent") == "#ff0000"
    page._theme_colours()
    assert pkg.get("brand.accent") == "" and pkg.get("brand.accent2") == ""
    # Streamlabs laukai slapti, akutė rodo
    from PySide6.QtWidgets import QLineEdit
    assert page.e_token.echoMode() == QLineEdit.EchoMode.Password
    assert page.e_alert.echoMode() == QLineEdit.EchoMode.Password
    page.e_alert._eye.click()
    assert page.e_alert.echoMode() == QLineEdit.EchoMode.Normal
    # OBS: neprisijungus scenų mygtukas išjungtas
    assert not page.b_setup.isEnabled()
    # Preview atidaro demo URL ir įjungia vietinį serverį
    opened = []
    from PySide6.QtGui import QDesktopServices
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: opened.append(u.toString()))
    oapp.obs.cfg["port"] = _free_port()
    page._preview()
    assert oapp.obs.running() and opened == [f"{oapp.obs.base_url()}/stream/live?demo=1"]
    # URL sąrašas: scenos matomos, valdikliai suskleisti
    assert page._widget_rows and not page._widget_rows[0][1].isVisibleTo(page)
    page.b_more.click()
    assert page._widget_rows[0][1].isVisibleTo(page)
    assert not cc.grab().isNull()


def test_stream_page_studio_logo_camera_media_obs(oapp, qapp, monkeypatch, tmp_path):
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QFileDialog
    from lth_overlays import obslaunch
    from lth_overlays.control import stream_page as sp
    oapp.open_control_center()
    cc = oapp.control
    cc.go("stream")
    qapp.processEvents()
    page = cc._pages["stream"].settings
    pkg = oapp.stream
    toasts = []
    monkeypatch.setattr(cc, "toast", lambda t: toasts.append(t))
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: opened.append(u.toString()))
    oapp.obs.cfg["port"] = _free_port()
    assert page._ensure_server() and oapp.obs.running()
    # logotipas per failo langą
    logo = tmp_path / "team.png"
    logo.write_bytes(_png(8, 8))
    pick = {"path": str(logo)}
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (pick["path"], "")))
    page._pick_logo()
    assert pkg.get("brand.logo").startswith("stream_logo.png?") and page.logo_name.text() == "Your logo"
    assert page.b_logo_reset.isVisibleTo(page)
    bad = tmp_path / "x.svg"
    bad.write_text("<svg/>")
    pick["path"] = str(bad)
    page._pick_logo()
    assert toasts[-1].startswith("Use a PNG") and pkg.get("brand.logo").startswith("stream_logo.png?")
    page.b_logo_reset.click()
    assert pkg.get("brand.logo") == "" and page.logo_name.text() == "Sample logo"
    assert not page.b_logo_reset.isVisibleTo(page)
    # kamera: šaltinis, sąrašas iš naršyklės, veidrodis
    assert page.s_src.value == "lth" and page.row_dev.isVisibleTo(page) and page.cam_note.isVisibleTo(page)
    pkg.set_cameras({"cameras": [{"id": "c1", "name": "Logitech C920"}, {"id": "c2", "name": "Elgato"}]})
    qapp.processEvents()
    assert [page.c_dev.itemText(i) for i in range(page.c_dev.count())] == ["Default camera", "Logitech C920",
                                                                         "Elgato"]
    assert not page.cam_note.isVisibleTo(page)
    page.c_dev.setCurrentIndex(2)
    assert pkg.get("camera.device") == "c2"
    page.t_mirror.click()
    assert pkg.get("camera.mirror") is True
    page.s_src.changed.emit("obs")
    assert pkg.get("camera.source") == "obs" and not page.row_dev.isVisibleTo(page)
    pkg.set("camera.source", "lth")
    assert page.s_src.value == "lth" and page.row_dev.isVisibleTo(page) and page.c_dev.currentIndex() == 2
    # chat box URL - paslėpta: nuorodoje slaptas raktas
    page.e_chat.setText("https://streamlabs.com/widgets/chat-box/v1/abc")
    page.e_chat.textEdited.emit(page.e_chat.text())
    page._flush("streamlabs.chat_url")
    assert pkg.get("streamlabs.chat_url") == "https://streamlabs.com/widgets/chat-box/v1/abc"
    from PySide6.QtWidgets import QLineEdit
    assert page.e_chat.echoMode() == QLineEdit.EchoMode.Password
    # medija: intro ir outro eilutės visada; įkėlimas fone
    assert list(page._media_w) == ["intro", "outro"]
    vid = tmp_path / "intro.mp4"
    vid.write_bytes(MP4)
    pick["path"] = str(vid)
    page._pick_media("intro")
    assert _wait(lambda: pkg.get("media.intro.kind") == "video" and not page._media_busy, 5, qapp)
    qapp.processEvents()
    w = page._media_w["intro"]
    assert set(w["chips"]) == {"loop", "sound", "graphics"} and w["chips"]["loop"].isChecked()
    assert w["vol"].isVisibleTo(page)
    w["chips"]["sound"].click()
    assert pkg.get("media.intro.sound") is False
    w["chips"]["graphics"].click()
    assert pkg.get("media.intro.graphics") is False
    w["vol"].changed.emit(0.4)
    page._flush("media.intro.volume")
    assert pkg.get("media.intro.volume") == 0.4
    pick["path"] = str(bad)
    page._pick_media("outro")
    assert _wait(lambda: toasts and toasts[-1].startswith("Use a PNG") and not page._media_busy, 5, qapp)
    assert "outro" not in pkg.get("media")
    page.b_media_all.click()
    assert list(page._media_w) == list(STREAM_SCENES_T)
    page.b_media_all.click()
    pkg.clear_media("intro")
    qapp.processEvents()
    assert "intro" not in pkg.get("media") and "loop" not in page._media_w["intro"]["chips"]
    # išvalius - atidėtas garsumas nebesukuria įrašo
    page._debounce("media.intro.volume", lambda: sp._SKIP)
    page._flush("media.intro.volume")
    assert "intro" not in pkg.get("media")
    # OBS: Start OBS (Windows imitacija)
    monkeypatch.setattr(obslaunch, "supported", lambda: True)
    monkeypatch.setattr(obslaunch, "find_obs", lambda saved="": "C:/OBS/bin/64bit/obs64.exe")
    monkeypatch.setattr(obslaunch, "obs_running", lambda: True)
    started = []
    monkeypatch.setattr(obslaunch, "start_obs", lambda exe: started.append(exe))
    from PySide6.QtWidgets import QMessageBox
    restarted = []
    monkeypatch.setattr(page, "_restart_obs", lambda exe: restarted.append(exe))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    page._start_obs()  # OBS veikia - atsisakė perkrauti
    assert not started and not restarted
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    page._start_obs()
    assert restarted == ["C:/OBS/bin/64bit/obs64.exe"] and not started
    assert pkg.get("obs_exe") == "C:/OBS/bin/64bit/obs64.exe"
    monkeypatch.setattr(obslaunch, "obs_running", lambda: False)
    page._start_obs()
    assert started == ["C:/OBS/bin/64bit/obs64.exe"]
    monkeypatch.setattr(obslaunch, "find_obs", lambda saved="": "")
    pick["path"] = "C:/Other/notobs.exe"
    page._start_obs()
    assert toasts[-1] == "Pick obs64.exe" and len(started) == 1
    assert page.b_setup.text() == "Set up in OBS" and page.b_start.text() == "Start OBS"
    # naršyklės šaltiniai: vienas pagrindinis URL, scenų URL suskleisti
    assert page.program_url.text().endswith("/stream/program")
    assert page.grid.itemAtPosition(0, 1).widget() is page.program_url  # pirma eilutė
    assert page._screen_rows and not page._screen_rows[0][1].isVisibleTo(page)
    page.b_screens.click()
    assert page._screen_rows[0][1].isVisibleTo(page)
    # studijos pakeitimai atsinaujina skirtuke
    pkg.apply_studio({"camera": {"source": "obs", "name": "Studio"}, "brand": {"title": "From studio"}})
    qapp.processEvents()
    assert page.s_src.value == "obs" and page.e_title.text() == "From studio" and page.e_cam.text() == "Studio"


STREAM_SCENES_T = ("intro", "starting", "live", "brb", "outro")


# ====================================================================== 0.8.1: neutralūs numatytieji, įvykiai
def test_fresh_defaults_are_neutral_but_saved_values_stay(tmp_path, monkeypatch):
    pkg = streampkg.StreamPackage(_Ctx())
    assert "LTH" not in json.dumps(pkg.state["brand"]) and pkg.get("camera.name") == ""
    old = {"driver_name": "Ignas Petraitis", "profile": "race", "profiles": {"race": {"widgets": {}}},
           "stream_pkg": {"version": 7, "brand": {"title": "LTH Racing", "socials": ["twitch.tv/lth", "", ""]},
                          "camera": {"name": "Ignas"}}}
    pkg = streampkg.StreamPackage(_Ctx(old))
    assert pkg.get("brand.title") == "LTH Racing" and pkg.get("brand.socials") == ["twitch.tv/lth", "", ""]
    assert pkg.get("camera.name") == "Ignas" and pkg.get("camera.corner") == "br" and pkg.version == 7
    # logotipas: neutralus pavyzdys, o jei jo dar nėra - senas paketo logotipas (niekada 404)
    ph = tmp_path / "placeholder-logo.png"
    ph.write_bytes(_png(4, 4))
    monkeypatch.setattr(streampkg, "PLACEHOLDER_LOGO", str(ph))
    assert pkg.logo_file() == str(ph) == streampkg.default_logo()
    monkeypatch.setattr(streampkg, "PLACEHOLDER_LOGO", str(tmp_path / "missing.png"))
    assert pkg.logo_file() == streampkg.DEFAULT_LOGO and os.path.isfile(streampkg.DEFAULT_LOGO)


def test_streamlabs_event_details():
    sc = streampkg.streamlabs_events({"type": "superchat", "for": "youtube_account", "message": [
        {"name": "Ona", "amount": "2000000", "displayString": "€2.00", "currency": "EUR", "comment": "Labas!",
         "id": "x1"}]})[0]
    assert (sc["type"], sc["platform"], sc["currency"], sc["message"], sc["kind"]) == \
        ("superchat", "youtube", "EUR", "Labas!", "donation")
    rs = streampkg.streamlabs_events({"type": "resub", "for": "twitch_account", "message": [
        {"name": "subber", "months": "12", "message": "a year!"}]})[0]
    assert rs["kind"] == "sub" and rs["months"] == 12 and rs["message"] == "a year!" and rs["platform"] == "twitch"
    yt = streampkg.streamlabs_events(streampkg.parse_socketio(YT_SUB)[1][1])[0]
    assert yt["type"] == "follow" and yt["platform"] == "youtube" and yt["message"] == ""
    don = streampkg.streamlabs_events({"type": "donation", "message": [{"name": "A", "amount": 3, "message": {}}]})[0]
    assert don["message"] == "" and don["amount"] == "3.00"


def test_event_log_dedupe_order_and_cap(qapp):
    pkg = streampkg.StreamPackage(_Ctx())
    n = []
    pkg.event_added.connect(lambda: n.append(1))
    assert pkg.recent_events() == []
    assert pkg.record_event({"kind": "follow", "name": "a", "id": "f1"}, when=100)
    assert not pkg.record_event({"kind": "follow", "name": "a", "id": "f1"}, when=101)  # dublikatas
    assert not pkg.record_event({"kind": "bits", "name": "x"}) and not pkg.record_event({"kind": "follow"})
    assert pkg.record_event({"kind": "sub", "name": "b", "months": 3}, when=102)
    ev = pkg.recent_events()
    assert [e["name"] for e in ev] == ["b", "a"] and ev[0]["type"] == "subscription" and ev[0]["months"] == 3
    assert ev[1]["time"] == 100 and len(n) == 2
    for i in range(250):
        pkg.record_event({"kind": "follow", "name": f"n{i}", "id": f"x{i}"})
    ev = pkg.recent_events()
    assert len(ev) == streampkg.EVENTS_MAX == 200 and ev[0]["name"] == "n249"


def test_stream_control_helpers():
    from lth_overlays.control import stream_control as SC
    assert [SC.rel_time(x) for x in (5, 120, 7300, 90000)] == ["now", "2 min", "2 h", "1 d"]
    assert SC.clock(3_723_000) == "1:02:03" and SC.clock(65_000) == "1:05" and SC.clock(None) == "0:00"
    assert SC.event_title({"type": "resub", "months": 7}) == "Resub · 7 months"
    assert SC.event_title({"type": "subscription", "platform": "youtube", "months": 1}) == "Member"
    assert SC.event_title({"type": "follow", "platform": "youtube"}) == "Subscribe"
    assert SC.event_title({"type": "superchat"}) == "Super Chat"
    assert SC.readable("#0000aa").lightnessF() > 0.55 and SC.readable("#ffcc00").name() == "#ffcc00"
    assert SC._named("OBS", "OBS not running") == "OBS not running"
    assert SC._named("Streamlabs", "Token rejected") == "Streamlabs: token rejected"
    data = {"profile": "race", "profiles": {
        "race": {"widgets": {"chat": {"twitch": "", "youtube": "", "visible": False}}},
        "stream": {"widgets": {"chat": {"twitch": "Chan", "youtube": "@yt"}}}}}
    assert SC.chat_source(data) == ("Chan", "@yt")  # dabartinis profilis be kanalo ir nerodomas
    data["profiles"]["race"]["widgets"]["chat"]["visible"] = True
    assert SC.chat_source(data) == ("", "")  # rodomas valdiklis - jo nustatymai (centras nešokinėja)
    data["profiles"]["race"]["widgets"]["chat"]["twitch"] = "mine"
    assert SC.chat_source(data) == ("mine", "")
    assert SC.chat_source({}) == ("", "")


def _sc_hub(oapp, monkeypatch):
    hub = oapp.chat
    monkeypatch.setattr(hub, "touch", lambda: None)  # jokio tinklo
    return hub


def _push(hub, msgs):
    with hub._lock:
        hub.messages.extend(msgs)
        hub.seq += 1


def test_stream_control_window(oapp, qapp, monkeypatch):
    from PySide6.QtCore import Qt
    from lth_overlays.chat import ChatMsg
    from lth_overlays.control import stream_control as SC
    from lth_overlays import webview
    monkeypatch.setattr(oapp.stream, "touch_live", lambda: None)
    hub = _sc_hub(oapp, monkeypatch)
    pkg = oapp.stream
    sc = oapp.open_stream_control()
    qapp.processEvents()
    assert sc.isVisible() and sc.windowTitle() == "Stream Control" and oapp.open_stream_control() is sc
    # ekranai: abi pusės sinchronizuotos
    sc.screen_btns["live"].click()
    assert pkg.get("scene") == "live" and sc.screen_btns["live"].isChecked()
    pkg.set("scene", "brb")
    assert sc.screen_btns["brb"].isChecked() and not sc.screen_btns["live"].isChecked()
    oapp.open_control_center()
    oapp.control.go("stream")
    page = oapp.control._pages["stream"].settings
    page.scene_btns["intro"].click()
    assert sc.screen_btns["intro"].isChecked()
    # klavišai 1..5 tik šiame lange
    keys = [s for s in sc._shortcuts if s.key().toString() == "3"]
    assert len(sc._shortcuts) == 10 and keys and keys[0].context() == Qt.ShortcutContext.WindowShortcut
    keys[0].activated.emit()
    assert pkg.get("scene") == "live"
    # laikmatis
    sc.cd_btns[5].click()
    assert "left" in sc.cd_state.text() and pkg.get("countdown.end_ms") > 0
    sc.b_cd_clear.click()
    assert sc.cd_state.text() == "Off"
    # chat: be kanalo - patarimas
    sc._sync_chat()
    assert sc.chat.stack.currentIndex() == 0 and sc.chat.empty.text() == SC.EMPTY_CHAT
    oapp.config.widget("chat")["twitch"] = "somechan"
    sc._sync_chat()
    assert sc.chat.empty.text() == "No messages yet" and hub._cfg[0] == "somechan"
    now = time.time()
    _push(hub, [ChatMsg(f"m{i}", now - 100 + i, "t" if i % 2 else "y", f"user{i}", f"u{i}", "", f"hello {i}")
                for i in range(60)])
    sc._sync_chat()
    assert sc.chat.stack.currentIndex() == 1
    txt = sc.chat.view.toPlainText()
    assert "user0: hello 0" in txt and "user59: hello 59" in txt and txt.count("\n") == 59
    assert sc.chat.status.toolTip() == ""  # be ryšio būsenos (tinklas išjungtas)
    sc.resize(1000, 600)
    qapp.processEvents()
    sb = sc.chat.view.verticalScrollBar()
    assert sb.maximum() > 0 and sb.value() == sb.maximum()  # prie apačios
    sb.setValue(0)
    _push(hub, [ChatMsg("new", now, "t", "late", "late", "#123456", "<b>not html</b>")])
    sc._sync_chat()
    assert sb.value() == 0 and sc.chat.b_new.isVisible()  # neslenka, kai žiūri senas
    assert "late: <b>not html</b>" in sc.chat.view.toPlainText()
    sc.chat.b_new.click()
    assert sb.value() == sb.maximum() and not sc.chat.b_new.isVisible()
    _push(hub, [ChatMsg("new2", now, "y", "next", "next", "", "auto")])
    sc._sync_chat()
    qapp.processEvents()
    assert sb.value() == sb.maximum() and not sc.chat.b_new.isVisible()
    # moderatorius ištrynė - perpiešiama; seniausių nebelieka (atnaujinama be perpiešimo)
    hub._apply([("del", "m5")])
    sc._sync_chat()
    assert "hello 5\n" not in sc.chat.view.toPlainText() and "hello 6" in sc.chat.view.toPlainText()
    with hub._lock:
        for _ in range(3):
            hub.messages.popleft()
        hub.messages.append(ChatMsg("new3", now, "t", "z", "z", "", "last"))
        hub.seq += 1
    sc._sync_chat()
    t = sc.chat.view.toPlainText()
    assert "hello 0" not in t and "hello 3" in t and t.endswith("z: last") and len(sc.chat._mids) == len(hub.messages)
    assert sc.chat.view.document().blockCount() == len(hub.messages)
    sc.chat.size_seg.changed.emit("l")
    assert oapp.config.data["stream_control"]["font"] == "l" and sc.chat.view.toPlainText() == t
    # įvykiai
    sc._sync_events()
    assert sc.events.stack.currentIndex() == 0 and sc.events.empty.text() == SC.EMPTY_EVENTS
    pkg.state["streamlabs"]["socket_token"] = "tok"
    sc._sync_events()
    assert sc.events.empty.text() == "No events yet"
    pkg.record_event({"kind": "donation", "type": "donation", "name": "Jonas", "amount": "€5.00", "message": "Go",
                      "id": "d1"}, when=now - 125)
    pkg.record_event({"kind": "follow", "type": "follow", "name": "fan", "id": "f1", "test": True}, when=now)
    qapp.processEvents()
    rows = sc.events._rows
    assert sc.events.stack.currentIndex() == 1 and [r.ev["name"] for r in rows] == ["fan", "Jonas"]
    assert rows[1].when.text() == "2 min" and rows[0].when.text() == "now"
    pkg.record_event({"kind": "sub", "type": "resub", "name": "s", "months": 4, "id": "s1"}, when=now)
    qapp.processEvents()
    assert [r.ev["name"] for r in sc.events._rows] == ["s", "fan", "Jonas"] and sc.events._rows[1] is rows[0]
    # peržiūra: be WebEngine jos nėra
    assert sc.preview.isVisible() == webview.available()
    # siauras langas - viskas vienas po kito
    sc.resize(460, 900)
    qapp.processEvents()
    assert sc.split.orientation() == Qt.Orientation.Vertical and sc._cols == 2
    assert sc.screen_btns["outro"].width() > 150
    sc.resize(1400, 900)
    qapp.processEvents()
    assert sc.split.orientation() == Qt.Orientation.Horizontal and sc._cols == 5
    # visada viršuje
    sc.t_top.click()
    assert oapp.config.data["stream_control"]["on_top"] is True
    assert sc.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    sc.t_top.click()
    assert not sc.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    # uždarius - tik paslepiama, laikmačiai sustoja, vieta įsimenama
    assert sc.t_fast.isActive()
    sc.close()
    qapp.processEvents()
    assert not sc.isVisible() and not sc.t_fast.isActive() and oapp.stream_control is sc
    assert oapp.config.data["stream_control"].get("geometry")
    assert not sc.grab().isNull()


def test_stream_control_obs_status(oapp, qapp, monkeypatch):
    from concurrent.futures import Future
    monkeypatch.setattr(oapp.stream, "touch_live", lambda: None)
    ws = oapp.stream.obs
    asked = []

    def fake(rtype, data=None):
        asked.append(rtype)
        f = Future()
        f.set_result({"outputActive": rtype == "GetStreamStatus", "outputDuration": 3_723_000,
                      "outputPaused": False})
        return f
    monkeypatch.setattr(ws, "request", fake)
    sc = oapp.open_stream_control()
    assert not sc.p_live.isVisibleTo(sc) and asked == []  # neprisijungus - nieko neklausia
    ws.connected = True
    ws._thread = object()
    try:
        sc._sync_status()
        assert sc.p_obs.text == "OBS connected"
        sc._poll_obs()
        sc._poll_obs()  # antras kartas - tik paima atsakymą ir klausia iš naujo
        assert asked.count("GetStreamStatus") == 2
        assert sc.p_live.isVisibleTo(sc) and sc.p_live.text.startswith("LIVE 1:02:0")
        assert not sc.p_rec.isVisibleTo(sc)
        assert sc.t_obs.interval() >= 2000
    finally:
        ws.connected = False
        ws._thread = None
    sc._poll_obs()
    assert not sc.p_live.isVisibleTo(sc)
    oapp.stream.sl_status = ("Token rejected", "bad")
    sc._sync_status()
    assert sc.p_sl.text == "Streamlabs: token rejected" and sc.p_obs.text == "OBS off"
    sc.hide()


class _FakeView:
    """Vietoj QWebEngineView (WebEngine šioje aplinkoje nėra)."""
    made = []

    def __init__(self, url):
        from PySide6.QtWidgets import QWidget
        self.w = QWidget()
        self.url = url
        self.destroyed_now = None
        _FakeView.made.append(self)

    def destroy_later(self, now=False):
        self.destroyed_now = now
        self.w.deleteLater()


def test_webview_helpers(monkeypatch):
    from PySide6.QtCore import QUrl
    from lth_overlays import webview
    assert webview.is_local(QUrl("http://127.0.0.1:8399/stream/studio"))
    assert webview.is_local(QUrl("http://localhost:1/x")) and webview.is_local(QUrl("about:blank"))
    assert not webview.is_local(QUrl("https://streamlabs.com/dashboard"))
    assert not webview.is_local(QUrl("file:///C:/Windows/win.ini"))
    assert not webview.is_local(QUrl("http://127.0.0.1.evil.com/"))
    monkeypatch.setattr(webview, "_available", None)
    monkeypatch.setenv("LTH_NO_WEBENGINE", "1")
    assert webview.available() is False
    monkeypatch.setattr(webview, "_available", None)
    monkeypatch.delenv("LTH_NO_WEBENGINE")
    import importlib.util
    assert webview.available() == (importlib.util.find_spec("PySide6.QtWebEngineWidgets") is not None)
    webview.destroy_view(None)
    monkeypatch.delenv("QTWEBENGINE_CHROMIUM_FLAGS", raising=False)
    webview._flags()
    assert os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] == "--lang=en-US"
    monkeypatch.setenv("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --lang=de")
    webview._flags()
    assert os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] == "--disable-gpu --lang=de"


def _build_dist():
    import importlib.util
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location("build_dist", os.path.join(root, "packaging", "build_dist.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_build_runtime_and_web_files(tmp_path, monkeypatch):
    bd = _build_dist()
    assert bd.runtime_id().startswith("py3.13") and not bd.runtime_id().endswith("-web")
    # 0.8.0 / 0.8.1 programos skaito tik „runtime:“ - kol bazė ta pati, jos nėra (mažas atnaujinimas visiems)
    import re
    assert bd.release_runtime_lines(bd.LEGACY_RUNTIME) == f"runtime-base: {bd.LEGACY_RUNTIME}\n"
    assert not re.search(r"runtime:\s*([A-Za-z0-9_.-]+)", bd.release_runtime_lines(bd.LEGACY_RUNTIME))
    assert "runtime: py3.14.0-qt6.13.0" in bd.release_runtime_lines("py3.14.0-qt6.13.0")
    assert bd.WEB_PACKAGES == [f"PySide6-Addons=={bd.QT}", f"PySide6-WebEngine=={bd.QT}.140"]
    assert bd.PACKAGES[0] == f"PySide6-Essentials=={bd.QT}"
    for need in ("QtWebEngineProcess.exe", "QtWebEngineWidgets.pyd", "QtQuick.pyd", "Qt6WebEngineCore.dll",
                 "resources/icudtl.dat", "resources/qtwebengine_resources.pak",
                 "translations/qtwebengine_locales/en-US.pak"):
        assert need in bd.WEB_KEEP
    assert not any(".debug." in k for k in bd.WEB_KEEP)
    # prune: kas reikalinga - lieka ir išbrauktuose aplankuose
    site = tmp_path / "site"
    for rel in ("PySide6/Qt6Qml.dll", "PySide6/Qt6QmlCompiler.dll", "PySide6/QtNetwork.pyd", "PySide6/Qt6Core.dll",
                "PySide6/resources/icudtl.dat", "PySide6/resources/other.pak", "PySide6/translations/qt_de.qm",
                "PySide6/designer.exe"):
        f = site / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
    bd.prune(str(site), {"PySide6/" + k for k in bd.WEB_KEEP})
    left = sorted(str(p.relative_to(site)).replace(os.sep, "/") for p in site.rglob("*") if p.is_file())
    assert left == ["PySide6/Qt6Core.dll", "PySide6/Qt6Qml.dll", "PySide6/QtNetwork.pyd",
                    "PySide6/resources/icudtl.dat"]
    bd.prune(str(site), set())  # be WebEngine - kaip anksčiau
    left = sorted(str(p.relative_to(site)).replace(os.sep, "/") for p in site.rglob("*") if p.is_file())
    assert left == ["PySide6/Qt6Core.dll"]


def test_updates_ignore_web_suffix(monkeypatch):
    from lth_overlays import updater as U
    up = U.Updater.__new__(U.Updater)
    up.info = {"version": "0.8.2", "runtime": "py3.13.18-qt6.12.0", "zip_url": "u", "sha_url": "s"}
    for mine in ("py3.13.18-qt6.12.0", "py3.13.18-qt6.12.0-web"):  # 0.8.0 ir 0.8.1 pilni paketai
        monkeypatch.setattr(U, "runtime_id", lambda m=mine: m)
        assert not up.needs_full()
    up.info["runtime"] = "py3.13.18-qt6.12.0-web"  # 0.8.1 išleidimas
    assert not up.needs_full()
    up.info["runtime"] = "py3.14.0-qt6.13.0"
    assert up.needs_full()


def test_check_release_reads_runtime_base_and_engine(monkeypatch):
    import io
    import json as _json
    from lth_overlays import updater as U
    monkeypatch.setattr(U, "runtime_id", lambda: "py3.13.18-qt6.12.0")
    rel = {"tag_name": "v0.8.2", "html_url": "p", "body": "Notes\n\nruntime-base: py3.13.18-qt6.12.0\n",
           "assets": [{"name": n, "browser_download_url": "https://x/" + n, "size": 7}
                      for n in ("LTH-Overlays-0.8.2-update.zip", "LTH-Overlays-0.8.2-update.zip.sha256",
                                "LTH-Overlays-webengine-py3.13.18-qt6.12.0.zip",
                                "LTH-Overlays-webengine-py3.13.18-qt6.12.0.zip.sha256")]}

    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(U, "_get", lambda url, timeout=15.0: R(_json.dumps(rel).encode()))
    info = U.check_release("a/b")
    assert info["runtime"] == "py3.13.18-qt6.12.0"
    assert info["web_url"].endswith("webengine-py3.13.18-qt6.12.0.zip") and info["web_sha_url"].endswith(".sha256")
    assert info["web_size"] == 7
    monkeypatch.setattr(U, "runtime_id", lambda: "py3.13.18-qt6.12.0-web")  # tas pats variklis
    assert U.check_release("a/b")["web_url"]
    monkeypatch.setattr(U, "runtime_id", lambda: "py3.14.0-qt6.13.0")  # kitas Qt - svetimas variklis netinka
    assert U.check_release("a/b")["web_url"] is None


def test_pending_keeps_update_and_engine(tmp_path):
    from lth_overlays import updater as U
    U._write_pending(str(tmp_path), {"zip": "z", "sha256": "a" * 64, "version": "0.8.2"})
    U._write_pending(str(tmp_path), {"addon": "w", "addon_sha256": "b" * 64})
    import json as _json
    d = _json.loads((tmp_path / "pending.json").read_text())
    assert d == {"zip": "z", "sha256": "a" * 64, "version": "0.8.2", "addon": "w", "addon_sha256": "b" * 64}


def test_boot_installs_studio_engine(tmp_path, monkeypatch):
    import hashlib
    import zipfile
    import lth_boot
    root = tmp_path / "LTH Overlays"
    app = root / "app"
    app.mkdir(parents=True)
    pys = root / "python" / "Lib" / "site-packages" / "PySide6"
    pys.mkdir(parents=True)
    (pys / "Qt6Core.dll").write_bytes(b"core")
    data = tmp_path / "data"
    monkeypatch.setattr(lth_boot, "data_dir", lambda: str(data))
    (data / "updates").mkdir(parents=True)
    z = data / "updates" / "LTH-Overlays-webengine-x.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("python/Lib/site-packages/PySide6/QtWebEngineWidgets.pyd", b"w")
        zf.writestr("python/Lib/site-packages/PySide6/resources/icudtl.dat", b"i")
        zf.writestr("python/Lib/site-packages/PySide6/../../evil.txt", b"e")  # išeina iš PySide6 - praleidžiama
        zf.writestr("app/lth_overlays/x.py", b"a")  # ne variklio dalis - praleidžiama
    sha = hashlib.sha256(z.read_bytes()).hexdigest()
    (data / "updates" / "pending.json").write_text(_json_dump({"addon": str(z), "addon_sha256": sha}))
    assert lth_boot.apply_pending(str(app)) is None  # programos versija nesikeičia
    assert (pys / "QtWebEngineWidgets.pyd").read_bytes() == b"w"
    assert (pys / "resources" / "icudtl.dat").read_bytes() == b"i"
    assert (pys / "Qt6Core.dll").read_bytes() == b"core"
    assert not (root / "python" / "Lib" / "evil.txt").exists() and not (app / "lth_overlays").exists()
    assert not (root / "python" / "_addon").exists() and not z.exists()
    assert not (data / "updates" / "pending.json").exists()
    # sugadintas failas - nieko neliečia
    (pys / "QtWebEngineWidgets.pyd").unlink()
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("python/Lib/site-packages/PySide6/QtWebEngineWidgets.pyd", b"w")
    (data / "updates" / "pending.json").write_text(_json_dump({"addon": str(z), "addon_sha256": "0" * 64}))
    lth_boot.apply_pending(str(app))
    assert not (pys / "QtWebEngineWidgets.pyd").exists()
    # be pagrindinio modulio - ne variklis
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("python/Lib/site-packages/PySide6/Qt6Other.dll", b"o")
    assert not lth_boot.apply_addon(str(z), hashlib.sha256(z.read_bytes()).hexdigest(), str(app))
    assert not (pys / "Qt6Other.dll").exists()


def _json_dump(d):
    import json as _json
    return _json.dumps(d)


def test_restart_obs_closes_then_starts(monkeypatch):
    from lth_overlays import obslaunch as L
    state = {"running": True, "polls": 0}
    calls = []

    def run(args, **k):
        import types
        calls.append(os.path.basename(args[0]).lower())
        if args[0].lower().endswith("taskkill.exe"):
            assert "/F" not in args  # tvarkingai, ne per jėgą
            return types.SimpleNamespace(returncode=0, stdout="")
        state["polls"] += 1
        if state["polls"] > 3:
            state["running"] = False
        return types.SimpleNamespace(returncode=0, stdout='"obs64.exe","1"' if state["running"] else "")
    started = []
    err = L.restart_obs("C:/OBS/bin/64bit/obs64.exe", run=run, popen=lambda a, **k: started.append(a), sleep=lambda s: None)
    assert err == "" and calls[1] == "taskkill.exe" and started == [["C:/OBS/bin/64bit/obs64.exe", L.FLAG]]
    state.update(running=True, polls=-1000)  # neužsidaro
    started.clear()
    err = L.restart_obs("C:/OBS/bin/64bit/obs64.exe", wait_s=2, run=run, popen=lambda a, **k: started.append(a),
                        sleep=lambda s: None)
    assert err.startswith("OBS didn't close") and not started


def test_stream_page_studio_switch(oapp, qapp, monkeypatch):
    from lth_overlays import webview
    from lth_overlays.control import stream_page as sp
    oapp.obs.cfg["port"] = _free_port()
    monkeypatch.setattr(webview, "available", lambda: False)
    oapp.open_control_center()
    cc = oapp.control
    cc.go("stream")
    qapp.processEvents()
    page = cc._pages["stream"]
    # be WebEngine: Studio skiltis rodo tik atsisiuntimą (naršyklės nebėra)
    assert page.mode.value == "studio" and page.note.text() == sp.NOTE_ENGINE
    assert page.view is None and page.fallback.isVisibleTo(page)
    page.set_mode("settings")
    assert oapp.config.data["stream_ui"]["view"] == "settings"
    # su WebEngine (imitacija): vaizdas kuriamas rodant, naikinamas išeinant
    monkeypatch.setattr(webview, "available", lambda: True)
    views = []

    def make(holder, url, muted=False, camera=False):
        assert camera  # Studio gali naudoti kamerą
        v = _FakeView(url)
        views.append(v)
        return v.w
    monkeypatch.setattr(webview, "make_view", make)
    destroyed = []
    monkeypatch.setattr(webview, "destroy_view", lambda v, now=False: destroyed.append((v, now)))
    page.set_mode("studio")
    qapp.processEvents()
    assert len(views) == 1 and views[0].url == oapp.obs.studio_url() and "?k=" in views[0].url and oapp.obs.running()
    assert page.view is views[0].w and not page.fallback.isVisibleTo(page)
    page.on_show()
    assert len(views) == 1  # antro nekuria
    cc.go("drivers")
    qapp.processEvents()
    assert destroyed and destroyed[-1] == (views[0].w, False) and page.view is None
    cc.go("stream")
    qapp.processEvents()
    assert len(views) == 2 and page.view is views[1].w
    page.set_mode("settings")
    assert destroyed[-1][0] is views[1].w and page.view is None and page.stack.currentWidget() is page.settings
    page.set_mode("studio")
    qapp.processEvents()
    assert len(views) == 3
    page.release()
    assert destroyed[-1] == (views[2].w, True)
    # make_view nepavyko - lieka kortelė
    monkeypatch.setattr(webview, "make_view", lambda *a, **k: None)
    page.set_mode("settings")
    page.set_mode("studio")
    assert page.view is None and page.fallback.isVisibleTo(page)
    # Stream Control mygtukas
    page.b_control.click()
    assert oapp.stream_control.isVisible()
    oapp.stream_control.hide()
    page.set_mode("settings")




def test_studio_view_made_once_when_window_is_recreated(oapp, qapp, monkeypatch):
    """Pirmas WebEngine vaizdas perkuria langą (hide + show) - Studio neturi atsirasti du kartus."""
    from lth_overlays import webview
    oapp.obs.cfg["port"] = _free_port()
    monkeypatch.setattr(webview, "available", lambda: True)
    oapp.open_control_center()
    cc = oapp.control
    views = []
    holder = {}

    def make(holder_w, url, muted=False, camera=False):
        v = _FakeView(url)
        views.append(v)
        holder["page"].hide()  # kaip Qt, perkuriantis langą kuriant vaizdą
        holder["page"].show()
        return v.w
    monkeypatch.setattr(webview, "make_view", make)
    monkeypatch.setattr(webview, "destroy_view", lambda v, now=False: None)
    import lth_overlays.control.stream_page as sp
    orig = sp.StreamPage.__init__

    def init(self, center):
        holder["page"] = self
        orig(self, center)
    monkeypatch.setattr(sp.StreamPage, "__init__", init)
    cc.go("stream")
    page = holder["page"]
    page.set_mode("studio")
    qapp.processEvents()
    assert len(views) == 1 and page.view is views[0].w


def test_studio_only_with_key(oapp, server):
    port = server
    r, b = _get(port, "/stream/studio")
    assert r.status == 403 and b"Stream &gt; Studio" in b
    r, b = _get(port, "/stream/studio?k=wrong")
    assert r.status == 403
    r, b = _get(port, f"/stream/studio?k={oapp.obs.studio_key}")
    assert r.status == 200 and b"Stream studio" in b


def test_stream_page_offers_studio_engine(oapp, qapp, monkeypatch):
    from lth_overlays import updater as U
    from lth_overlays import webview
    oapp.obs.cfg["port"] = _free_port()
    monkeypatch.setattr(webview, "available", lambda: False)
    monkeypatch.setattr(U, "runtime_id", lambda: "py3.13.18-qt6.12.0")  # supakuotas 0.8.0 diegimas
    calls = []
    monkeypatch.setattr(oapp.updater, "download_engine", lambda: (calls.append(1),
                                                                  setattr(oapp.updater, "engine_state", "downloading")))
    oapp.open_control_center()
    cc = oapp.control
    cc.go("stream")
    page = cc._pages["stream"]
    page.set_mode("studio")
    qapp.processEvents()
    assert page.engine_row.isVisibleTo(page) and "100 MB" in page.engine_msg.text()
    page.b_engine.click()
    assert calls == [1] and not page.b_engine.isEnabled()
    oapp.updater.engine_progress = 0.42
    page.tick(oapp.engine.latest)
    assert page.engine_msg.text() == "Downloading… 42%"
    oapp.updater.engine_state, oapp.updater.engine_error = "error", "HTTP 404"
    page.tick(oapp.engine.latest)
    assert page.b_engine.isEnabled() and page.b_engine.text() == "Retry" and "HTTP 404" in page.engine_msg.text()
    import os
    if os.environ.get("LTH_SHOT"):
        oapp.updater.engine_state = "idle"
        page.tick(oapp.engine.latest)
        cc.resize(1280, 760)
        qapp.processEvents()
        cc.grab().save(os.environ["LTH_SHOT"])
    # kūrimo aplinkoje (be runtime.txt) - nesiūloma
    monkeypatch.setattr(U, "runtime_id", lambda: "")
    page._engine_refresh()
    assert not page.engine_row.isVisibleTo(page)


def test_streamlabs_widget_links():
    from lth_overlays.streampkg import clean_widget_url, widget_problem
    tok, long_tok = "0A1B2C3D4E5F60718293", "AB" * 125
    for u in (f"https://streamlabs.com/alert-box/v3/{tok}", f"https://streamlabs.com/alert-box/v3/{long_tok}",
              f"https://streamlabs.com/alert-box/v3/{tok}?follows=1&donations=1&mute=1",
              f"https://www.streamlabs.com/widgets/frame/alertbox/{tok}", f" http://streamlabs.com/alert-box/v3/{tok} ",
              f'"https://twitchalerts.com/alert-box/v3/{tok}"'):
        assert widget_problem(u, "alert-box") == "", u
    for u in (f"https://streamlabs.com/widgets/chat-box/v1/{tok}", f"https://streamlabs.com/chat-box/v1/{tok}",
              f"https://streamlabs.com/widgets/chat-box/{tok}"):
        assert widget_problem(u, "chat-box") == "", u
    for u, kind in (("https://streamlabs.com/dashboard#/alertbox", "alert-box"),
                    ("https://streamlabs.com/widgets/alert-box", "alert-box"),
                    ("https://streamlabs.com/alert-box/v3/••••••••••", "alert-box"),
                    (f"https://streamlabs.com/widgets/chat-box/v1/{tok}", "alert-box"),
                    (f"https://streamlabs.com/alert-box/v3/{tok}", "chat-box"),
                    (f"https://evil.example/alert-box/v3/{tok}", "alert-box")):
        assert widget_problem(u, kind).startswith("Not a"), u
    assert clean_widget_url(f" 'http://streamlabs.com/alert-box/v3/{tok}?A=1' ") == \
        f"https://streamlabs.com/alert-box/v3/{tok}?A=1"  # žetono / užklausos raidės nekeičiamos


def test_stream_overlays_list_and_state(oapp, server):
    """LTH overlays (Relative, Standings...) can be put on a stream screen."""
    import json as _json
    from lth_overlays import streampkg
    r, b = _get(server, "/stream/widgets.json")
    lst = _json.loads(b)
    assert r.status == 200 and any(w["name"] == "relative" and w["title"] and w["w"] > 0 and w["h"] > 0 for w in lst)
    ok = streampkg.check_studio_state({"custom": {"live": [{"id": "w1", "w": "relative", "name": "Relative"},
                                                          {"id": "t1", "text": "Hi"}]}})
    assert ok["custom"]["live"][0]["w"] == "relative"
    for bad in ({"id": "w1", "w": "../etc"}, {"id": "w1", "w": 3}, {"id": "w1", "w": "relative", "name": 5}):
        try:
            streampkg.check_studio_state({"custom": {"live": [bad]}})
        except ValueError:
            continue
        raise AssertionError(bad)


def test_alert_link_reaches_obs(oapp, monkeypatch):
    pkg = oapp.stream
    calls = []
    monkeypatch.setattr(pkg.obs, "active", lambda: True)
    monkeypatch.setattr(pkg.obs, "sync_sources", lambda layout, st: calls.append(st))
    url = "https://streamlabs.com/alert-box/v3/0A1B2C3D4E5F60718293"
    pkg.set("streamlabs.alert_url", url)
    assert calls and calls[-1]["streamlabs"]["alert_url"] == url
    calls.clear()
    pkg.apply_studio({"streamlabs": {"alert_url": "", "chat_url": ""}})
    assert calls and calls[-1]["streamlabs"]["alert_url"] == ""
