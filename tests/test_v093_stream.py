"""0.9.3: OBS serveris ir Studio - kitų svetainių užklausos, slapti Streamlabs adresai, Studio nebeužrašo programos
pakeitimų, vienodos taisyklės JS ir Python pusėse (tests/js/logic.test.js per Node)."""
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from lth_overlays import obs as obsmod
from lth_overlays import obsws, streampkg

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGIC = os.path.join(streampkg.DATA_DIR, "logic.js")
NODE = shutil.which("node")
need_node = pytest.mark.skipif(NODE is None, reason="no Node.js")
ALERT = "https://streamlabs.com/alert-box/v3/0A1B2C3D4E5F60718293"
CHAT = "https://streamlabs.com/widgets/chat-box/v1/9F8E7D6C5B4A32100000"


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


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


@pytest.fixture()
def port(oapp):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        p = s.getsockname()[1]
    oapp.obs.cfg.update({"enabled": True, "port": p})
    oapp.obs.apply()
    assert oapp.obs.running()
    oapp.obs.timer.stop()  # piešiam tik patys
    return p


def _req(port, path, headers=None, method="GET", body=None, timeout=10):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    finally:
        c.close()


def _in_thread(qapp, fn, *a, **k):
    out = {}

    def run():
        try:
            out["r"] = fn(*a, **k)
        except Exception as e:  # noqa: BLE001
            out["e"] = e
    th = threading.Thread(target=run)
    th.start()
    while th.is_alive():
        qapp.processEvents()
        time.sleep(0.003)
    if "e" in out:
        raise out["e"]
    return out["r"]


def _post(oapp, qapp, port, path, data, key=True, headers=None):
    h = {"Content-Type": "application/json", **({"X-LTH-Studio": oapp.obs.studio_key} if key else {}), **(headers or {})}
    body = data if isinstance(data, bytes) else json.dumps(data).encode()
    st, _, b = _in_thread(qapp, _req, port, path, h, "POST", body)
    return st, json.loads(b)


# ---------------------------------------------------------------- 1, 2: kitos svetainės
def _fetch(site, mode="no-cors", dest="image"):
    return {"Sec-Fetch-Site": site, "Sec-Fetch-Mode": mode, "Sec-Fetch-Dest": dest}


ROUTES = ("/", "/w/standings", "/layout", "/layout.json", "/f/standings.png?demo=1&lw=1000", "/stream/program", "/stream/live",
          "/stream/preview", "/stream/state.json", "/stream/live.json", "/stream/widgets.json", "/stream/logo",
          "/stream/assets/engine.js", "/stream/feed.json")


def test_other_web_pages_get_nothing(oapp, port):
    for path in ROUTES:
        for site in ("cross-site", "same-site"):
            for h in (_fetch(site), _fetch(site, "cors", "empty"), _fetch(site, "navigate", "iframe")):
                assert _req(port, path, h)[0] == 403, (path, h)
    assert not oapp.obs._wanted and not oapp.obs._frames  # atmesta dar prieš įrašant
    assert _req(port, "/stream/state.json", {"Origin": "http://evil.example"})[0] == 403  # be Sec-Fetch (sena naršyklė)


def test_obs_the_studio_and_typed_addresses_still_work(oapp, port):
    nav = {"Sec-Fetch-Site": "none", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
    for path in ROUTES:
        if "feed" in path:
            continue  # atsako UI gija
        for h in ({}, nav, _fetch("same-origin", "navigate", "iframe"), _fetch("same-origin", "cors", "empty")):
            assert _req(port, path, h)[0] in (200, 204), (path, h)
    for path in ("/", "/w/standings", "/layout", "/stream/program", "/stream/live"):  # nuoroda iš Discord, OBS forumo...
        assert _req(port, path, _fetch("cross-site", "navigate", "document"))[0] == 200, path
    for path in ("/stream/state.json", "/f/standings.png"):
        assert _req(port, path, _fetch("cross-site", "navigate", "document"))[0] == 403, path
    assert _req(port, f"/stream/studio?k={oapp.obs.studio_key}", nav)[0] == 200


def test_every_answer_has_the_safety_headers(oapp, port, tmp_path):
    f = tmp_path / "stream_media_intro.mp4"
    f.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x01" * 5000)
    oapp.stream.set("media", {"intro": {"file": f.name, "kind": "video"}})
    for path, h, code in (("/", {}, 200), ("/w/standings", {}, 200), ("/stream/live", {}, 200), ("/nope", {}, 404),
                          ("/stream/media/intro", {}, 200), ("/stream/media/intro", {"Range": "bytes=0-9"}, 206),
                          ("/stream/media/intro", {"Range": "bytes=9999999-"}, 416), ("/", _fetch("cross-site"), 403)):
        st, r, _ = _req(port, path, h)
        assert st == code, path
        assert r["x-content-type-options"] == "nosniff" and r["cross-origin-resource-policy"] == "same-origin", path
        assert "frame-ancestors 'self'" in r["content-security-policy"], path
        assert "access-control-allow-origin" not in r, path


def test_many_widths_never_block_the_window(oapp, port, monkeypatch):
    """Puslapis su 150 <img src=".../f/standings.png?lw=...">: anksčiau 150 valdiklių vienu žingsniu (3 s)."""
    obs = oapp.obs
    oapp.preview_snapshot(wait=True)
    made = []
    real = obs._widget
    monkeypatch.setattr(obs, "_widget", lambda key: (made.append(key) if key not in obs._inst else None, real(key))[1])
    clock = [time.monotonic()]
    monkeypatch.setattr(obsmod.time, "monotonic", lambda: clock[0])
    for lw in range(1000, 1150):
        obs.frame("standings", True, "2", lw)
    assert len(obs._wanted) <= obsmod.LW_MAX and len(obs._zoom) <= obsmod.LW_MAX
    for _ in range(10):
        n = len(made)
        obs._tick()
        assert len(made) - n <= obsmod.NEW_PER_TICK
    assert len(obs._inst) == obsmod.LW_MAX
    clock[0] += 1
    # tempiant Studio: kas 100 ms naujas plotis - naujausias visada nupiešiamas, seniausi išmetami
    for lw in range(400, 700, 4):
        for _ in range(3):
            clock[0] += 0.033
            obs.frame("standings", True, "", lw)
            obs._tick()
        assert obs.frame("standings", True, "", lw)[1] is not None, lw
        assert len(obs._inst) <= obsmod.LW_MAX
    for d in (obs._wanted, obs._frames, obs._widths, obs._zoom, obs._done, obs._state):
        assert len(d) <= obsmod.LW_MAX
    # nežinomas vardas neįrašomas niekur
    obs.frame("no-such", True, "", 5)
    assert not any(k[0] == "no-such" for k in obs._wanted)
    obs.drop("standings")
    assert not (obs._wanted or obs._frames or obs._widths or obs._zoom or obs._done or obs._state or obs._inst or obs._idle)


def test_a_width_still_on_screen_is_not_thrown_out(oapp, port):
    obs = oapp.obs
    for lw in range(100, 100 + obsmod.LW_MAX):
        obs.frame("relative", False, "", lw)
    assert obs.frame("relative", False, "", 999) == (0, None, 1.0)
    assert {k[2] for k in obs._wanted} == set(range(100, 100 + obsmod.LW_MAX))


# ---------------------------------------------------------------- 2: ryšių skaičius ir tyla
def _silent(port):
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    s.sendall(b"GET / HTTP/1.1\r\nHost: 127")
    return s


def test_silent_connections_do_not_take_the_places(oapp, port, monkeypatch):
    monkeypatch.setattr(obsmod, "MAX_CONNS", 12)
    v = oapp.stream.version
    got = []
    polls = [threading.Thread(target=lambda: got.append(_req(port, f"/stream/state.json?v={v}")[0])) for _ in range(8)]
    for t in polls:
        t.start()
    httpd = oapp.obs._httpd

    def waiting():
        return sum(1 for w in list(httpd._conns.values()) if not w)
    t0 = time.monotonic()
    while waiting() < 8 and time.monotonic() - t0 < 5:
        time.sleep(0.01)
    socks = [_silent(port) for _ in range(40)]
    try:
        for _ in range(10):
            assert _req(port, "/w/relative", timeout=3)[0] == 200
        assert len(httpd._conns) <= 12
        assert not got  # ilgos užklausos tebelaukia
        oapp.stream.set("scene", "live")
        for t in polls:
            t.join(5)
        assert got == [200] * 8
    finally:
        for s in socks:
            s.close()


def test_a_silent_connection_is_closed(oapp, monkeypatch, port):
    monkeypatch.setattr(obsmod._Handler, "timeout", 0.3)
    s = _silent(port)
    try:
        s.settimeout(5)
        t0 = time.monotonic()
        try:
            assert s.recv(100) == b""
        except ConnectionResetError:
            pass
        assert time.monotonic() - t0 < 4
    finally:
        s.close()
    v = oapp.stream.version  # ilgas laukimas nenutrūksta
    monkeypatch.setattr(streampkg, "LONGPOLL_S", 1.0)
    assert _req(port, f"/stream/state.json?v={v}")[0] == 204


# ---------------------------------------------------------------- 3: slapti adresai
def test_pages_never_get_the_streamlabs_links(oapp, port, qapp):
    pkg = oapp.stream
    pkg.set("streamlabs.alert_url", ALERT)
    pkg.set("streamlabs.chat_url", CHAT)
    pkg.set("streamlabs.socket_token", "SECRETSOCKET")
    st, _, body = _req(port, "/stream/state.json")
    assert json.loads(body)["streamlabs"] == {"alert_set": True, "alert_bad": False, "chat_set": True, "chat_bad": False}
    st, data = _post(oapp, qapp, port, "/stream/state.json", {"brand": {"title": "T"}, "streamlabs": data_flags(body)})
    assert st == 200 and data["state"]["brand"]["title"] == "T"
    for raw in (body, json.dumps(data).encode(), _in_thread(qapp, _req, port, "/stream/feed.json")[2]):
        assert b"0A1B2C3D" not in raw and b"9F8E7D6C" not in raw and b"SECRETSOCKET" not in raw
    assert pkg.get("streamlabs.alert_url") == ALERT and pkg.get("streamlabs.chat_url") == CHAT  # Studio jų nenutrina
    # pakeisti ir pašalinti galima nematant senos
    new = ALERT.replace("0A1B", "FFFF")
    st, data = _post(oapp, qapp, port, "/stream/state.json", {"streamlabs": {"alert_url": f' "{new}" '}})
    assert pkg.get("streamlabs.alert_url") == new and pkg.get("streamlabs.chat_url") == CHAT
    assert pkg._obs_state()["streamlabs"] == {"alert_url": new, "chat_url": CHAT}  # į OBS - tikros nuorodos
    st, data = _post(oapp, qapp, port, "/stream/state.json", {"streamlabs": {"alert_url": ""}})
    assert data["state"]["streamlabs"]["alert_set"] is False and pkg.get("streamlabs.alert_url") == ""
    pkg.set("streamlabs.chat_url", "https://streamlabs.com/dashboard#/chatbox")
    assert streampkg.public_state(pkg.state)["streamlabs"]["chat_bad"] is True


def data_flags(body):
    return json.loads(body)["streamlabs"]


def test_links_are_masked_in_the_app(oapp, qapp):
    from PySide6.QtWidgets import QLineEdit
    oapp.open_control_center()
    oapp.control.go("stream")
    page = oapp.control._pages["stream"].settings
    for e in (page.e_alert, page.e_chat, page.e_token):
        assert e.echoMode() == QLineEdit.EchoMode.Password
        e._eye.setChecked(True)
        assert e.echoMode() == QLineEdit.EchoMode.Normal
        e._eye.setChecked(False)
        assert e.echoMode() == QLineEdit.EchoMode.Password


# ---------------------------------------------------------------- 4, 5: Studio ir programa keičia tą pačią būseną
def test_studio_save_keeps_what_the_app_changed(oapp, port, qapp):
    pkg = oapp.stream
    before = streampkg.public_state(pkg.state)
    pkg.set("streamlabs.alert_url", ALERT)
    pkg.apply_studio(before)  # sena visa būsena nuorodos nebenutrina
    assert pkg.get("streamlabs.alert_url") == ALERT
    pkg.set("camera.name", "New")
    pkg.set("scene", "live")
    pkg.set("layout", {"live": {"bug": {"x": 1, "y": 2}, "goal": {"hidden": False}}})
    st, data = _post(oapp, qapp, port, "/stream/state.json",
                     {"camera": {"corner": "tl"}, "layout": {"live": {"bug": {"y": None, "s": 2}, "goal": None}}})
    assert st == 200 and data["version"] == pkg.version
    assert pkg.get("camera.name") == "New" and pkg.get("camera.corner") == "tl" and pkg.get("scene") == "live"
    assert pkg.get("layout") == {"live": {"bug": {"x": 1, "s": 2}}} == data["state"]["layout"]


def test_a_bad_change_changes_nothing(oapp):
    pkg = oapp.stream
    pkg.set("custom", {"live": [{"id": "t1", "text": "a"}]})
    v, st = pkg.version, json.dumps(pkg.state)
    for bad in ({"theme": None}, {"brand": None}, {"brand": []}, {"layout": {"live": {"bug": {"x": "1"}}}}, {"camera": {"show": 1}},
                {"custom": {"live": [{"text": "no id"}]}}, {"theme": "x" * 101}, {"streamlabs": {"alert_url": None}},
                {"streamlabs": {"alert_url": "x" * 3000}}, [], None, "x"):
        with pytest.raises(ValueError):
            pkg.apply_studio(bad)
    assert pkg.version == v and json.dumps(pkg.state) == st
    pkg.apply_studio({"bar": {"items": ["viewers", "<img src=x>", "last_sub"]}})
    assert pkg.get("bar.items") == ["viewers", "last_sub"] and pkg.get("bar.pos") == "bottom"


def test_changes_need_the_key_of_this_run(oapp, port, qapp):
    ok = {"theme": "glow-rose"}
    for h in ({}, {"X-LTH-Studio": "1"}, {"X-LTH-Studio": oapp.obs.studio_key[:-1]}):
        for path in ("/stream/state.json", "/stream/logo", "/stream/media?scene=intro"):
            assert _post(oapp, qapp, port, path, ok, key=False, headers=h)[0] == 403, (path, h)
    assert _post(oapp, qapp, port, "/stream/state.json", ok, headers=_fetch("cross-site", "cors", "empty"))[0] == 403
    assert _post(oapp, qapp, port, "/stream/state.json", ok, headers=_fetch("same-origin", "cors", "empty"))[0] == 200
    assert _post(oapp, qapp, port, "/stream/devices", {"cameras": []}, key=False)[0] == 200  # siunčia ir OBS puslapis


# ---------------------------------------------------------------- 7, 8, 9
def test_open_settings_page_follows_the_studio(oapp, qapp):
    oapp.open_control_center()
    oapp.control.go("stream")
    page, pkg = oapp.control._pages["stream"].settings, oapp.stream
    pkg.apply_studio({"game_frame": "screen", "quality": "still"})
    assert page.s_frame.value == "screen" and page.s_quality.value == "still"
    pkg.set("obs_ws.host", "10.0.0.5")
    pkg.set("obs_ws.port", 4460)
    pkg.set("brand.title", "Other")
    pkg.set("bar.show", False)
    pkg.set("streamlabs.chat_url", CHAT)
    assert page.e_host.text() == "10.0.0.5" and page.n_port.text() == "4460" and page.e_title.text() == "Other"
    assert not page.t_bar.isChecked() and page.e_chat.text() == CHAT


def test_a_widget_that_cannot_be_drawn_is_logged_once(oapp, port, monkeypatch):
    seen = []
    monkeypatch.setattr(obsmod, "log_once", lambda key, text: seen.append((key, text)))
    oapp.preview_snapshot(wait=True)
    monkeypatch.setattr(oapp.obs, "_render", lambda *a: 1 / 0)
    oapp.obs.frame("relative", True)
    oapp.obs.frame("standings", True)
    oapp.obs._tick()
    assert {k for k, _ in seen} == {"obs-draw:relative", "obs-draw:standings"}
    assert "ZeroDivisionError" in seen[0][1]


def test_local_log_writes_a_line_once(oapp, tmp_path):
    if not hasattr(obsmod, "_logged"):
        pytest.skip("lth_overlays/log.py is used")
    for _ in range(3):
        obsmod.log_once("test-key", "something broke")
    files = [os.path.join(d, f) for d, _, fs in os.walk(tmp_path) for f in fs if f == "ui.log"]
    assert len(files) == 1
    with open(files[0], encoding="utf-8") as fh:
        assert fh.read().count("something broke") == 1


def test_active_names(oapp, port, monkeypatch):
    assert oapp.obs.active_names() == set()
    _req(port, "/f/inputs.png?demo=1&lw=500")
    _req(port, "/f/relative.png")
    assert oapp.obs.active_names() == {"inputs", "relative"}
    now = time.monotonic()
    monkeypatch.setattr(obsmod.time, "monotonic", lambda: now + obsmod.IDLE_S + 1)
    assert oapp.obs.active_names() == set()


# ---------------------------------------------------------------- 10, 11: puslapių kodas
def _read(name):
    with open(os.path.join(streampkg.DATA_DIR, name), encoding="utf-8") as fh:
        return fh.read()


def test_pages_load_the_shared_rules():
    scene, studio, engine = _read("scene.html"), _read("studio.html"), _read("engine.js")
    assert scene.index("assets/logic.js") < scene.index("assets/engine.js") and "assets/logic.js" in studio
    for gone in ("LTH_STATE", "LTH_TRACKS", "localStorage", "lastFeed", "!APP", "k.bits"):
        assert gone not in studio + engine, gone
    assert "alert_url" not in engine and "chat_url" not in studio + engine
    assert not re.search(r"JSON\.stringify\(S\)", studio)  # visa būsena nebesiunčiama


def _node(*args, **kw):
    return subprocess.run([NODE, *args], capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=ROOT, **kw)


@need_node
def test_js_rules():
    r = _node("--test", os.path.join("tests", "js", "logic.test.js"))
    assert r.returncode == 0, r.stdout + r.stderr


@need_node
def test_js_syntax(tmp_path):
    for name in ("engine.js", "logic.js", "themes.js", "scene3d.js"):
        r = _node("--check", os.path.join(streampkg.DATA_DIR, name))
        assert r.returncode == 0, r.stderr
    for i, code in enumerate(re.findall(r"<script>(.*?)</script>", _read("studio.html"), re.S)):
        p = tmp_path / f"studio{i}.js"
        p.write_text(code, encoding="utf-8")
        assert _node("--check", str(p)).returncode == 0


def _js(expr):
    """JS reiškinio reikšmė (L - logic.js)."""
    r = _node("-e", f"const L=require({json.dumps(LOGIC)});process.stdout.write(JSON.stringify({expr}))")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@need_node
def test_js_and_python_agree():
    js = _js("{s: L.SCENES, b: L.BAR_ITEMS, d: L.DEFAULT_STATE, l: L.LAYOUT}")
    assert tuple(js["s"]) == streampkg.SCENES == obsws.SCENES == obsmod.STREAM_SCENES
    assert tuple(js["b"]) == streampkg.BAR_ITEMS
    py = streampkg.public_state(streampkg.defaults())
    js["d"].pop("version"), py.pop("version")
    assert js["d"] == py
    lay = streampkg.load_layout()
    assert lay == streampkg.DEFAULT_LAYOUT and js["l"]["camera"] == lay["camera"]
    assert js["l"]["game"] == {k: v["game"] for k, v in lay["scenes"].items() if v["game"]}
    # kameros ir žaidimo stačiakampiai: puslapis palieka skyles ten, kur OBS padeda šaltinius
    cams = [{"corner": c, "size": s} for c in ("tl", "tr", "bl", "br") for s in ("s", "m", "l")] + [{}, {"size": "xl"}]
    assert _js(f"{json.dumps(cams)}.map((c) => L.camRect(c, {{}}))") == [list(obsws.camera_rect(lay, c)) for c in cams]
    own = [10, 20, 300, 200]
    for sc in ("starting", "brb"):
        for over in ({}, {"cam": {"rect": own}, "game": {"rect": own}}):
            plan = obsws.source_plan(lay, {"scene": sc, "camera": {"source": "obs"}, "layout": {sc: over}})
            o = json.dumps(over)
            assert _js(f"[L.gameRect('{sc}', ({o}).game), L.camRect({{}}, ({o}).cam)]") == [
                list(plan[obsws.UI][0]), list(plan[obsws.CAMERA][0])]
    assert _js("['live','intro','outro'].map((s) => L.gameRect(s, {}))") == [None] * 3


@need_node
def test_js_and_python_patches_agree():
    a = {"x": {"a": 1, "b": {"c": [1, 2]}}, "y": 5, "z": {"q": 1}, "k": "same"}
    for b in ({"x": {"b": {"c": [2]}}, "z": {}, "n": {"m": {"o": 1}}, "k": "same"}, {}, {"x": 3, "y": {"a": 1}}, a):
        d = _js(f"L.diff({json.dumps(a)}, {json.dumps(b)})")
        assert streampkg.merge_patch(a, d) == b == _js(f"L.patch({json.dumps(a)}, {json.dumps(d)})")
    assert a["y"] == 5


@need_node
def test_js_and_python_accept_the_same_links():
    tok = "0A1B2C3D4E5F60718293"
    urls = [ALERT, CHAT, f' "http://twitchalerts.com/alert-box/v3/{tok}" ', f"https://beta.streamlabs.com/chat-box/{tok}/?x=1",
            "https://streamlabs.com/dashboard#/alertbox", "https://streamlabs.com/alert-box/v3/••••••••••",
            f"https://evil.example/alert-box/v3/{tok}", "javascript:alert(1)"]
    for kind in ("alert-box", "chat-box"):
        assert _js(f"{json.dumps(urls)}.map((u) => L.linkOk(u, '{kind}'))") == [
            streampkg.widget_problem(u, kind) == "" for u in urls]
    assert _js(f"{json.dumps(urls)}.map((u) => L.cleanLink(u))") == [streampkg.clean_widget_url(u) for u in urls]
