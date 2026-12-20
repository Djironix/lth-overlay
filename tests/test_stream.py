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

    def _item(self, scene, source):
        self._id += 1
        self.scenes[scene].append({"sourceName": source, "sceneItemId": self._id})
        return self._id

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
            return {"sceneItemId": self._item(d["sceneName"], d["inputName"])}
        if rt == "CreateSceneItem":
            return {"sceneItemId": self._item(d["sceneName"], d["sourceName"])}
        if rt == "SetInputSettings":
            kind, st = self.inputs[d["inputName"]]
            self.inputs[d["inputName"]] = (kind, dict(st or {}, **d["inputSettings"]) if d.get("overlay") else d["inputSettings"])
            return {}
        if rt in ("SetSceneItemTransform", "SetSceneItemEnabled"):
            return {}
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


def _connected(qapp, fake, password=FakeObs.PASSWORD, windows=True):
    ws = obsws.ObsWs()
    ws.windows = windows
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
    S, C = obsws.SCREEN, obsws.CAMERA
    cam = {"source": "obs", "show": True, "corner": "br", "size": "m"}
    p = P(lay, {"scene": "live", "camera": cam})
    assert p[S] == ((0, 0, 1920, 1080), True) and p[C] == ((1400, 770, 480, 270), True)
    assert P(lay, {"scene": "starting", "camera": cam})[S] == ((560, 300, 800, 450), True)
    assert P(lay, {"scene": "brb", "camera": cam})[S] == ((560, 300, 800, 450), True)
    p = P(lay, {"scene": "intro", "camera": cam})
    assert p[S] == (None, False) and p[C][1] is False
    assert P(lay, {"scene": "outro", "camera": cam})[C][1] is False
    # studijos perstumti rėmai
    st = {"scene": "brb", "camera": cam,
          "layout": {"brb": {"game": {"rect": [100, 120, 640, 360]}, "cam": {"rect": [10, 20, 300, 200]}}}}
    p = P(lay, st)
    assert p[S] == ((100, 120, 640, 360), True) and p[C] == ((10, 20, 300, 200), True)
    assert P(lay, {"scene": "brb", "camera": cam, "layout": {"brb": {"game": {"hidden": True}}}})[S] == \
        ((560, 300, 800, 450), False)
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
        assert rep["created"] == ["LTH Screen", "LTH Camera", "LTH Graphics"] and not rep["notes"]
        assert _wait(lambda: done, qapp=qapp) and done[0] == (True, "Created LTH Screen, LTH Camera, LTH Graphics")
        assert not fake.names("CreateScene")
        created = {d["inputName"]: d for d in fake.names("CreateInput")}
        assert all(d["sceneName"] == "LTH Stream" for d in created.values())
        assert created["LTH Screen"]["inputKind"] == "monitor_capture" and created["LTH Screen"]["inputSettings"] == {}
        assert created["LTH Camera"]["inputKind"] == "dshow_input"
        g = created["LTH Graphics"]
        assert g["inputKind"] == "browser_source"
        assert g["inputSettings"] == {"url": "http://127.0.0.1:8399/stream/program", "width": 1920, "height": 1080,
                                      "reroute_audio": True, "shutdown": False}
        # tvarka: ekranas apačioje, kamera, grafika viršuje; žmogaus šaltinis liko
        assert [i["sourceName"] for i in fake.scenes["LTH Stream"]] == ["LTH Screen", "My mic", "LTH Camera",
                                                                         "LTH Graphics"]
        assert not any(d.get("sceneItemId") == 7 for _, d in fake.requests)
        assert fake.scenes["Gaming"] == []
        # stačiakampiai perskaičiuoti į tikrą OBS drobę (2560x1440)
        ids = _item_ids(fake)
        scr = _last(fake, "SetSceneItemTransform", ids["LTH Screen"])["sceneItemTransform"]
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
        assert not rep2["created"] and not rep2["added"] and "LTH Screen" in rep2["moved"]
        kind, st = fake.inputs["LTH Graphics"]
        assert st["url"] == "http://127.0.0.1:8500/stream/program" and st["reroute_audio"] is True
        assert [d["inputName"] for d in fake.names("SetInputSettings")] == ["LTH Graphics"]
        assert _last(fake, "SetSceneItemEnabled", ids["LTH Camera"], n0)["sceneItemEnabled"] is False
        scr = _last(fake, "SetSceneItemTransform", ids["LTH Screen"], n0)["sceneItemTransform"]
        assert _box(scr) == (0.0, 0.0, 2560.0, 1440.0)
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
        assert any("LTH Screen" in n for n in rep["notes"]) and any("LTH Camera" in n for n in rep["notes"])
        assert "LTH Screen" in obsws.setup_text(rep)
        assert fake.names("CreateInput")[0]["inputSettings"]["url"] == "http://127.0.0.1:9000/stream/program"
        assert fake.program == "LTH Stream"
        # žmogus pats pridėjo „LTH Screen“ - antrą kartą jis įdedamas ir išdėstomas
        fake.inputs["LTH Screen"] = ("xshm_input", {})
        rep2 = ws.setup_stream("http://127.0.0.1:9000/", streampkg.load_layout(),
                               {"scene": "live", "camera": {"source": "lth"}}).result(10)
        assert rep2["added"] == ["LTH Screen"]
        assert [i["sourceName"] for i in fake.scenes["LTH Stream"]] == ["LTH Screen", "LTH Graphics"]
    finally:
        ws.disconnect()
        fake.close()


def test_obs_sync_coalesces(qapp):
    fake = FakeObs(scenes={"LTH Stream": [{"sourceName": "LTH Screen", "sceneItemId": 5},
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


def test_obs_wrong_password(qapp):
    fake = FakeObs()
    ws = obsws.ObsWs()
    statuses = []
    ws.status.connect(lambda t, c: statuses.append(t))
    ws.connect("127.0.0.1", fake.port, "nope")
    try:
        assert _wait(lambda: ws.state[0] == "Wrong password", qapp=qapp), ws.state
        assert fake.auth_ok is False and not ws.connected
        assert ws.set_program_scene("x").exception() is not None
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
    assert ev == [{"name": "Jonas", "test": False, "id": "d1", "kind": "donation", "amount": "€5.00", "value": 5.0}]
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
    assert li.test_seen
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
    try:
        assert _wait(lambda: pkg.live.snapshot()["last_follow"] == "viewer_one", qapp=qapp)
        assert pkg.live.snapshot()["last_donation"] == {"name": "Jonas", "amount": "€5.00"}
        assert pkg.sl_status[0].startswith("Connected")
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
    assert st["brand"]["title"] == "LTH Racing" and st["brand"]["subtitle"] == ""
    assert st["camera"] == {"show": True, "name": "Ignas", "corner": "br", "size": "m", "source": "lth", "device": "",
                            "mirror": False}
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
    v2, body = pkg.state_json()
    pub = json.loads(body)
    assert v2 == pkg.version and pub["brand"]["title"] == "Team X"
    assert "obs_ws" not in pub and "socket_token" not in pub["streamlabs"] and "alert_url" in pub["streamlabs"]
    assert "obs_exe" not in pub and pub["streamlabs"]["chat_url"] == "" and pub["camera"]["source"] == "lth"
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
                  "live": False}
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
            tr = _last(fake, "SetSceneItemTransform", ids[name], n0)
            en = _last(fake, "SetSceneItemEnabled", ids[name], n0)
            return (_box(tr["sceneItemTransform"]) if tr else None, en["sceneItemEnabled"] if en else None)

        n0 = len(fake.requests)
        pkg.set("scene", "live")
        assert _wait(lambda: state_of("LTH Screen", n0) == ((0.0, 0.0, 1920.0, 1080.0), True), qapp=qapp)
        assert _wait(lambda: state_of("LTH Camera", n0) == ((1400.0, 770.0, 480.0, 270.0), True), qapp=qapp)
        n0 = len(fake.requests)
        pkg.set("scene", "intro")
        assert _wait(lambda: state_of("LTH Screen", n0)[1] is False and state_of("LTH Camera", n0)[1] is False,
                     qapp=qapp)
        n0 = len(fake.requests)
        pkg.set("layout", {"brb": {"game": {"rect": [100, 100, 640, 360]}, "cam": {"hidden": True}}})
        pkg.set("scene", "brb")
        assert _wait(lambda: state_of("LTH Screen", n0) == ((100.0, 100.0, 640.0, 360.0), True)
                     and state_of("LTH Camera", n0)[1] is False, qapp=qapp)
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
        assert len(real) == 68 and real[0]["id"] == "night3d-gold" and any(t["id"] == "trackmap-gold" for t in real)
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
    return oapp.obs.port()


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
                              "last_sub": None, "live": False}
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
    assert rw.status == 200 and rw.getheader("Access-Control-Allow-Origin") == "*"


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
    hdr = {"X-LTH-Studio": "1"} if studio else {}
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
        (dict(headers={"X-LTH-Studio": "yes"}, studio=False), 403),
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
    assert st == 200 and data == {"ok": True, "version": v + 1} and "access-control-allow-origin" not in h


def test_post_state_replaces_and_keeps_secrets(oapp, server, qapp):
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
            "layout": {"live": {"bug": {"x": 100, "y": 50, "s": 1.5}, "cam": {"rect": [0, 0, 320, 180], "hidden": None}}},
            "style": {"title": {"color": "#ff0000", "opacity": 0.5, "font": "Oswald"}},
            "custom": {"starting": [{"id": "t1", "text": "Hi"}]},
            "media": {"intro": {"loop": False, "file": "../../x", "kind": "video"}},
            "streamlabs": {"alert_url": "https://streamlabs.com/alert-box/v3/x", "chat_url": "https://c",
                           "socket_token": "HACK"},
            "obs_ws": {"password": "hack"}, "obs_exe": "evil.exe"}
    st, h, data = _post(qapp, port, "/stream/state.json", json.dumps(body).encode(),
                        headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"})
    assert st == 200 and data == {"ok": True, "version": v + 1}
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
    assert s["streamlabs"] == {"alert_url": "https://streamlabs.com/alert-box/v3/x", "chat_url": "https://c",
                               "socket_token": "tok"}
    assert s["obs_ws"]["password"] == "pw" and s["obs_exe"] == "C:/OBS/obs64.exe"
    assert "obs_exe" not in pub and "obs_ws" not in pub and "socket_token" not in pub["streamlabs"]
    # tas pats dar kartą - versija nesikeičia; vienas laukas - viena versija
    assert _post(qapp, port, "/stream/state.json", json.dumps(body).encode())[2]["version"] == v + 1
    st, _, data = _post(qapp, port, "/stream/state.json", b'{"texts": {"starting": "Later"}, "theme": "glow-rose"}')
    assert data["version"] == v + 2 and pkg.get("texts.starting") == "Later" and pkg.get("texts.brb") == "Be right back"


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
    # puslapis (engine.js) siunčia be X-LTH-Studio, bet su application/json - tai irgi neleidžia CORS be preflight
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
    assert _get(port, "/stream/studio")[0].status == 404
    (d / "studio.html").write_text("<html>studio</html>")
    r, b = _get(port, "/stream/studio")
    assert r.status == 200 and b == b"<html>studio</html>" and r.getheader("Access-Control-Allow-Origin") is None
    r, _ = _get(port, "/stream/studio/")
    assert r.status == 301 and r.getheader("Location") == "/stream/studio"
    r, b = _get(port, "/w/chat?fit=1")
    assert r.status == 200 and b"object-fit:contain" in b and b"100vw" in b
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
    assert cc._compact == 0  # numatytame dydyje viskas telpa su profilio užrašu
    cc.resize(cc.minimumWidth(), 760)
    qapp.processEvents()
    cc._fit_topnav()
    assert cc._compact <= 2 and cc._topbar_w.layout().sizeHint().width() <= cc.width() - 44
    cc.go("stream")
    assert cc._nav["stream"].isChecked()


def test_stream_page_controls(oapp, qapp, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    oapp.open_control_center()
    cc = oapp.control
    cc.go("stream")
    qapp.processEvents()
    page = cc._pages["stream"]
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
    assert pkg.get("brand.title") == "LTH Racing" and pkg.version == v
    assert _wait(lambda: pkg.get("brand.title") == "LTH Racing!", 2, qapp)
    page.e_socials[1].setText("youtube.com/@lth")
    page.e_socials[1].textEdited.emit("youtube.com/@lth")
    page._flush("brand.socials")
    assert pkg.get("brand.socials") == ["", "youtube.com/@lth", ""]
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
    page = cc._pages["stream"]
    pkg = oapp.stream
    toasts = []
    monkeypatch.setattr(cc, "toast", lambda t: toasts.append(t))
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: opened.append(u.toString()))
    # studija: įjungia serverį ir atidaro /stream/studio
    oapp.obs.cfg["port"] = _free_port()
    page._open_studio()
    assert oapp.obs.running() and opened[-1] == f"{oapp.obs.base_url()}/stream/studio"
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
    assert pkg.get("brand.logo") == "" and page.logo_name.text() == "LTH logo"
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
    # chat box URL - paprastas laukas
    page.e_chat.setText("https://streamlabs.com/widgets/chat-box/v1/abc")
    page.e_chat.textEdited.emit(page.e_chat.text())
    page._flush("streamlabs.chat_url")
    assert pkg.get("streamlabs.chat_url") == "https://streamlabs.com/widgets/chat-box/v1/abc"
    from PySide6.QtWidgets import QLineEdit
    assert page.e_chat.echoMode() == QLineEdit.EchoMode.Normal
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
    page._start_obs()
    assert toasts[-1] == "Close OBS first, then press Start OBS." and not started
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
