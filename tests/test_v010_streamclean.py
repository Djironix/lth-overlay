"""0.10.0: Stream dalies tvarkymas - vienas ekranų sąrašas, OBS paruošimo eiga, Studio būsenos tikrinimas, bendras
Stream puslapio ir Stream Control kodas, klaidos žurnale. Studio skydeliai ir Undo - tests/js/studio.test.js (Node)."""
import json
import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from test_v093_stream import _js, _node, need_node, oapp  # noqa: F401
from lth_overlays import log, obsws, streampkg
from lth_overlays import obs as obsmod

ALERT = "https://streamlabs.com/alert-box/v3/0A1B2C3D4E5F60718293"
CHAT = "https://streamlabs.com/widgets/chat-box/v1/9F8E7D6C5B4A32100000"


@pytest.fixture()
def logged(monkeypatch):
    """Kas įrašyta į ui.log ir ką pamatytų žmogus."""
    out = {"log": [], "seen": []}
    monkeypatch.setattr(log, "_write", out["log"].append)
    monkeypatch.setattr(log, "_seen", {})
    monkeypatch.setattr(log, "_told", set())
    monkeypatch.setattr(log, "_notices", out["seen"])
    return out


# ---------------------------------------------------------------- ekranai
def test_one_list_of_screens():
    from lth_overlays.control import stream_common
    assert streampkg.SCENES is obsws.SCENES is obsmod.STREAM_SCENES
    assert tuple(obsmod.STREAM_TITLES) == tuple(stream_common.SCENE_ICONS) == streampkg.SCENES
    for sc in streampkg.SCENES:
        assert streampkg._MEDIA_RE.fullmatch(f"stream_media_{sc}-5.webm").group(1) == sc
    with open(os.path.join(streampkg.DATA_DIR, "studio.html"), encoding="utf-8") as fh:
        assert not re.search(r'"intro", *"starting"', fh.read())


@need_node
def test_screen_names_agree_with_the_pages():
    assert _js("L.SCENE_TITLES") == obsmod.STREAM_TITLES


@need_node
def test_studio_panes_and_undo():
    r = _node("--test", os.path.join("tests", "js", "studio.test.js"))
    assert r.returncode == 0, r.stdout + r.stderr


# ---------------------------------------------------------------- Studio būsenos tikrinimas
@pytest.mark.parametrize("part,bad,text", [
    ("scene", "menu", "Bad scene"), ("quality", "x", "Bad quality"), ("game_frame", 1, "Bad game_frame"),
    ("theme", "t" * 101, "Bad theme"), ("brand", [], "Bad brand"), ("brand", {"title": 1}, "Bad brand.title"),
    ("brand", {"socials": [1]}, "Bad brand.socials"), ("brand", {"palette": {"bg": 1}}, "Bad brand.palette"),
    ("camera", {"source": "x"}, "Bad camera.source"), ("camera", {"mirror": 1}, "Bad camera.mirror"),
    ("goal", {"title": "t" * 81}, "Bad goal"), ("goal", {"raised": -1}, "Bad goal"),
    ("texts", {"brb": None}, "Bad texts"), ("countdown", {"end_ms": True}, "Bad countdown.end_ms"),
    ("bar", {"items": "viewers"}, "Bad bar.items"), ("streamlabs", {"alert_url": 1}, "Bad streamlabs"),
    ("layout", {"live": {"cam": {"rect": [0, 0, 0, 5]}}}, "Bad layout rect"),
    ("layout", {"live": {"cam": {"hidden": 1}}}, "Bad layout"), ("style", {"cam": {"color": []}}, "Bad style"),
    ("custom", {"live": [{"text": "x"}]}, "Bad custom"), ("custom", {"live": [{"id": "a", "w": "../x"}]}, "Bad custom"),
    ("media", {"menu": {}}, "Bad media"), ("media", {"intro": {"volume": 2}}, "Bad media.volume"),
])
def test_studio_state_is_checked(part, bad, text):
    with pytest.raises(ValueError, match="^" + re.escape(text) + "$"):
        streampkg.check_studio_state({part: bad})


def test_studio_state_keeps_only_what_it_may_change():
    assert set(streampkg.STUDIO_KEYS) == set(streampkg.defaults()) - {"version", "obs_ws", "obs_exe"}
    ok = streampkg.check_studio_state({
        "obs_ws": {"password": "x"}, "scene": "live", "bar": {"items": ["viewers", "nope"], "show": True},
        "goal": {"title": "Rig", "target": 5, "extra": 1}, "streamlabs": {"alert_url": "", "socket_token": "x"},
        "custom": {"live": [{"id": "w1", "w": "relative", "nw": 400, "nh": 200, "lw": 400}]}})
    assert ok == {"scene": "live", "bar": {"items": ["viewers"], "show": True}, "goal": {"title": "Rig", "target": 5},
                  "streamlabs": {"alert_url": ""},
                  "custom": {"live": [{"id": "w1", "w": "relative", "nw": 400, "nh": 200, "lw": 400}]}}


# ---------------------------------------------------------------- OBS paruošimas (be tinklo)
class FakeObs(obsws.ObsConnection):
    def __init__(self, items=(), platform="windows", refuse=()):  # be ryšio
        self.sent, self.game_fit, self.new_size, self.screen_failed = {}, None, (None, 0), False
        self.alerts_url = self.alerts_failed = self.chat_url = self.chat_size = self.chat_failed = None
        self.platform, self.refuse, self.asked = platform, refuse, []
        self.items = [{"sourceName": n, "sceneItemId": i + 1, "sceneItemEnabled": True} for i, n in enumerate(items)]
        self.scenes = [obsws.STREAM_SCENE] if items else []

    def _add(self, name, on):
        iid = max([i["sceneItemId"] for i in self.items], default=0) + 1
        self.items.append({"sourceName": name, "sceneItemId": iid, "sceneItemEnabled": on})
        return {"sceneItemId": iid}

    def request(self, rtype, data=None, check=True):
        d = data or {}
        self.asked.append((rtype, d.get("inputName") or d.get("sourceName")))
        if d.get("inputName") in self.refuse and rtype == "CreateInput":
            raise obsws.ObsError("CreateInput: no")
        item = next((i for i in self.items if i["sceneItemId"] == d.get("sceneItemId")), None)
        if rtype == "CreateInput":
            return self._add(d["inputName"], d["sceneItemEnabled"])
        if rtype == "SetSceneItemEnabled":
            item["sceneItemEnabled"] = d["sceneItemEnabled"]
        elif rtype == "SetSceneItemIndex":
            self.items.remove(item)
            self.items.insert(d["sceneItemIndex"], item)
        elif rtype == "CreateScene":
            self.scenes.append(d["sceneName"])
        return {"GetVersion": {"platform": self.platform}, "GetSceneList": {"scenes": [{"sceneName": s} for s in self.scenes]},
                "GetInputList": {"inputs": [{"inputName": i["sourceName"]} for i in self.items]},
                "GetSceneItemList": {"sceneItems": [dict(it, sceneItemIndex=n) for n, it in enumerate(self.items)]},
                }.get(rtype, {})

    def on(self):
        return [i["sourceName"] for i in self.items if i["sceneItemEnabled"]]


def _state(**kw):
    return {"scene": "live", "camera": {"source": "lth"}, "streamlabs": {"alert_url": ALERT, "chat_url": CHAT}, **kw}


def test_obs_setup_layers_and_second_run():
    c, lay = FakeObs(), streampkg.load_layout()
    rep = c.setup_stream("http://127.0.0.1:1/", lay, _state(camera={"source": "obs"}, game_frame="screen"))
    names = [i["sourceName"] for i in c.items]
    assert set(names[:3]) == {obsws.SCREEN, obsws.UI, obsws.GAME}
    assert names[3:] == [obsws.CAMERA, obsws.GRAPHICS, obsws.CHAT, obsws.ALERTS]
    assert c.on() == [n for n in names if n in (obsws.GAME, obsws.CAMERA, obsws.GRAPHICS, obsws.ALERTS)]
    assert rep["created"][0] == obsws.STREAM_SCENE and set(rep["created"][1:]) == set(names)
    c.asked.clear()
    rep = c.setup_stream("http://127.0.0.1:1", lay, _state())  # dar kartą, be OBS kameros ir ekrano
    assert not [a for a in c.asked if a[0].startswith("Create")] and rep["created"] == rep["added"] == []
    assert obsws.CAMERA not in c.on() and obsws.SCREEN not in c.on()
    assert c.asked[-1][0] == "SetCurrentProgramScene"


def test_obs_setup_elsewhere_only_says_what_to_add():
    c = FakeObs(platform="macos")
    rep = c.setup_stream("http://127.0.0.1:1", streampkg.load_layout(), _state(streamlabs={}, game_frame="screen"))
    assert [i["sourceName"] for i in c.items] == [obsws.GRAPHICS]
    assert [re.search(r'"(.+)"', n).group(1) for n in rep["notes"]] == [obsws.UI, obsws.GAME, obsws.SCREEN]


@pytest.mark.parametrize("name", [obsws.ALERTS, obsws.CHAT, obsws.SCREEN])
def test_a_source_obs_refuses_is_told_once(name, logged):
    c = FakeObs(items=(obsws.UI, obsws.GAME, obsws.GRAPHICS), refuse=(name,))
    for _ in range(3):
        c.sync_sources(streampkg.load_layout(), _state(game_frame="screen"))
    assert [a for a in c.asked if a == ("CreateInput", name)] == [("CreateInput", name)]  # nebebandoma
    assert len(logged["seen"]) == 1 and name in logged["seen"][0] and "Set up in OBS" in logged["seen"][0]
    assert sum(f"{name} not added" in t for t in logged["log"]) == 1
    assert not any(ALERT in t or CHAT in t for t in logged["log"])  # nuorodose - slapti raktai


def test_obs_errors_while_updating_are_logged(qapp, logged):  # noqa: F811
    class Bad:
        game_fit = None

        def sync_sources(self, *a):
            raise obsws.ObsError("SetSceneItemTransform: no")
        check_sources = sync_sources
    ws = obsws.ObsWs()
    for _ in range(3):
        ws.sync_sources({}, {"scene": "live"})
        ws._sync_last = 0.0
        ws._maybe_sync(Bad())
        ws._maybe_check(Bad(), 0.0)
    assert ws.sync_count == ws.check_count == 0
    assert len(logged["log"]) == 2 and not logged["seen"]  # po vieną įrašą, žmogus netrukdomas


# ---------------------------------------------------------------- Stream puslapis ir Stream Control
def test_page_and_window_share_the_same_controls(oapp, qapp, monkeypatch):  # noqa: F811
    from lth_overlays.control import stream_common
    monkeypatch.setattr(oapp.stream, "touch_live", lambda: None)
    oapp.open_control_center()
    oapp.control.go("stream")
    page, win, pkg = oapp.control._pages["stream"].settings, oapp.open_stream_control(), oapp.stream
    try:
        assert list(win.cd_btns) == list(stream_common.COUNTDOWN_MIN)
        for sc in streampkg.SCENES:
            pkg.set("scene", sc)
            for btns in (page.scene_btns, win.screen_btns):
                assert [k for k, b in btns.items() if b.isChecked()] == [sc]
        win.cd_btns[2].click()
        assert page.cd_state.text() == win.cd_state.text() and re.fullmatch(r"[12]:\d\d left · ends \d\d:\d\d", win.cd_state.text())
        pkg.set("countdown.end_ms", 1000)
        assert page.cd_state.text() == win.cd_state.text() == "Done"
        win.b_cd_clear.click()
        assert page.cd_state.text() == win.cd_state.text() == "Off"
        win.s_frame.changed.emit("screen")
        assert page.s_frame.value == win.s_frame.value == "screen"
    finally:
        win.hide()


def test_opening_the_page_writes_nothing(oapp, qapp):  # noqa: F811
    """Laukeliai pildomi iš būsenos - pats puslapio atidarymas jos nekeičia."""
    pkg = oapp.stream
    pkg.apply_studio({"bar": {"items": ["last_sub"], "show": False}, "brand": {"title": "T", "socials": ["a"]},
                      "camera": {"source": "obs", "mirror": True, "size": "l"}, "quality": "still"})
    before, v = json.dumps(pkg.state), pkg.version
    oapp.open_control_center()
    oapp.control.go("stream")
    oapp.control._pages["stream"].set_mode("settings")
    qapp.processEvents()
    page = oapp.control._pages["stream"].settings
    page.on_show()
    page.hide()
    assert pkg.version == v and json.dumps(pkg.state) == before
    assert [k for k, c in page.chips.items() if c.isChecked()] == ["last_sub"] and page.s_quality.value == "still"


def test_unexpected_error_in_the_obs_thread_reconnects(monkeypatch, logged):
    """Iki 0.10 gija žūdavo, o būsena likdavo „Connected“."""
    made = []

    class Conn:
        def __init__(self, *a, **k):
            made.append(self)

        def idle(self, s):
            raise RuntimeError("odd")

        def close(self):
            pass
    monkeypatch.setattr(obsws, "ObsConnection", Conn)
    ws = obsws.ObsWs()
    ws.check_s = 1e9
    states = []
    ws._set_status = lambda text, color: states.append(text)
    import threading
    ws._stop = threading.Event()
    th = threading.Thread(target=ws._run, args=(("127.0.0.1", 1, ""), ws._stop, ws._q), daemon=True)
    th.start()
    end = __import__("time").monotonic() + 5
    while "OBS closed" not in states and __import__("time").monotonic() < end:
        __import__("time").sleep(0.02)
    assert th.is_alive() and states[-1] == "OBS closed" and not ws.connected
    ws._stop.set()
    th.join(3)
    assert not th.is_alive() and any("odd" in str(x) for x in logged["log"])


def test_full_disk_is_named():
    import errno
    assert streampkg.file_error(OSError(errno.ENOSPC, "No space left")) == "The disk is full"
    assert "Can't read the file" in streampkg.file_error(OSError(errno.EACCES, "Permission denied"))
