"""0.9.0: Šymkos sąrašas - užstrigusi juoda vėliava, OBS dydis tik vieną kartą, aukų juosta, žiūrovai, ekranas."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

from lth_timing.engine import Snapshot  # noqa: E402
from lth_timing.player import PenaltyFilter, PlayerState  # noqa: E402

BLACK = 0x00010000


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
    app = OverlayApp(qapp, DemoSource, Config(str(tmp_path / "config.json")),
                     virtual_screen=QRect(0, 0, 1920, 1080))
    yield app
    for w in app.widgets.values():
        w.close()


def _flags_widget(oapp):
    from lth_overlays.widgets.race import FlagsWidget
    w = FlagsWidget(oapp)
    w.preview_mode = True
    return w


def _snap(t, flags=()):
    s = Snapshot()
    s.connected, s.t, s.session_type, s.session_state = True, t, "race", 4
    s.player = PlayerState(valid=True, t=t)
    s.player.flags = flags
    return s


# ---------------------------------------------------------------- juoda vėliava
def test_flag_does_not_stick_when_session_time_restarts(oapp):
    """Praktika -> lenktynės: SessionTime vėl nuo 0. Anksčiau sena vėliava kabėjo, kol laikas pasivydavo."""
    w = _flags_widget(oapp)
    for key, txt in (("black", "BLACK FLAG"), ("yellow", "YELLOW"), ("blue", "BLUE FLAG")):
        w.push(_snap(1800.0, ((key, txt),)))
        assert w._view and w._view[0] == key
        w.push(_snap(3.0))
        assert w._view is None, key
        w.push(_snap(400.0))
        assert w._view is None, key


def test_black_flag_goes_away_with_the_flag(oapp):
    w = _flags_widget(oapp)
    w.push(_snap(10.0, (("black", "BLACK FLAG"),)))
    assert w._view[0] == "black"
    w.push(_snap(10.1))
    assert w._view is None  # juoda / meatball / DQ nelaikoma papildomai
    w.push(_snap(20.0, (("yellow", "YELLOW"),)))
    w.push(_snap(21.0))
    assert w._view[0] == "yellow"  # trumpos (mirksinčios) - laikomos


def test_penalty_filter_ignores_glitches_keeps_real_flags():
    f = PenaltyFilter(4)
    raw = np.zeros(4, dtype=np.int64)
    t = 0.0

    def run(bits, secs, dt=0.05):
        nonlocal t
        out = None
        for _ in range(int(round(secs / dt))):
            t += dt
            raw[1] = bits
            out = f.update(raw, t)
        return int(out[1])
    assert run(0, 1) == 0
    assert run(BLACK, 0.3) == 0  # trumpas blyksnis - ne vėliava
    assert run(0, 2) == 0
    assert run(BLACK, 2) == BLACK  # tikra
    assert run(0, 0.2) == BLACK  # vienas pradingęs kadras jos nenuima
    assert run(0, 2) == 0  # baigėsi
    shown = 0
    for _ in range(12):  # iRacing mirksina: vis tiek rodoma
        run(BLACK, 0.5)
        shown = run(0, 0.5)
    assert shown == BLACK
    t = 1.0  # nauja sesija
    raw[1] = 0
    assert int(f.update(raw, t)[1]) == 0
    raw[1] = 0x20 | 0x00040000  # kiti bitai nekeičiami
    assert int(f.update(raw, t + 0.05)[1]) == 0x20 | 0x00040000


# ---------------------------------------------------------------- OBS: visas monitorius Not in game / BRB rėme
def test_screen_in_the_frame_instead_of_iracing_ui(qapp):
    from test_stream import FakeObs, _connected, _last, _wait
    from lth_overlays import obsws, streampkg
    fake = FakeObs()
    ws = _connected(qapp, fake)
    lay = streampkg.load_layout()
    S, U, G = obsws.SCREEN, obsws.UI, obsws.GAME

    def sync(**st):
        c = ws.sync_count
        ws.sync_sources(lay, dict({"scene": "starting", "camera": {}, "game_frame": "screen"}, **st))
        assert _wait(lambda: ws.sync_count == c + 1, qapp=qapp)
        return tuple(fake.enabled(n) for n in (S, U, G) if any(i["sourceName"] == n for i in fake.scenes["LTH Stream"]))
    try:
        ws.setup_stream("http://127.0.0.1:8399", lay, {"scene": "starting", "camera": {}}).result(10)
        assert S not in fake.inputs  # nepasirinkus ekranas nefiksuojamas
        assert sync() == (True, False, False)  # pasirinkus - sukuriamas ir rodomas pagrindinis monitorius
        assert fake.inputs[S][0] == "monitor_capture" and fake.inputs[S][1]["monitor_id"] == "mon-main"
        sid = next(i["sceneItemId"] for i in fake.scenes["LTH Stream"] if i["sourceName"] == S)
        t = _last(fake, "SetSceneItemTransform", sid)["sceneItemTransform"]
        assert (t["positionX"], t["positionY"], t["boundsWidth"], t["boundsHeight"]) == (560.0, 300.0, 800.0, 450.0)
        order = [i["sourceName"] for i in fake.scenes["LTH Stream"]]
        assert order.index(S) < order.index("LTH Graphics")
        assert sync(scene="live") == (False, False, True)  # eteryje Live - tik žaidimas, monitorius niekada
        assert sync(scene="brb") == (True, False, False)
        assert sync(scene="intro") == sync(scene="outro") == (False, False, False)
        assert sync(scene="brb", game_frame="ui") == (False, True, False)
        n = len(fake.requests)
        rep = ws.setup_stream("http://127.0.0.1:8399", lay,
                              {"scene": "brb", "camera": {}, "game_frame": "screen"}).result(10)
        assert not rep["created"] and fake.enabled(S) and not fake.enabled(U)
        assert not any(t == "SetInputSettings" and d["inputName"] == S for t, d in fake.requests[n:])
    finally:
        ws.disconnect()
        fake.close()


def test_main_monitor_pick():
    from lth_overlays.obsws import main_monitor
    assert main_monitor([]) == main_monitor(None) == ""
    assert main_monitor([{"itemName": "A: 1x1 @ 0,01", "itemValue": "x"}, {"itemName": "B: 2x2 @ 0,0", "itemValue": "y"}]) == "y"
    assert main_monitor([{"itemName": "?", "itemValue": "DUMMY"}, {"itemName": "B", "itemValue": "z"}]) == "z"


# ---------------------------------------------------------------- aukos, tikslas, žiūrovai
def _pkg(data=None):
    from test_stream import _Ctx
    from lth_overlays import streampkg
    ctx = _Ctx()
    ctx.config.data.update(data or {})
    return ctx, streampkg.StreamPackage(ctx)


def _don(name, value, cur="EUR", i=""):
    return {"kind": "donation", "name": name, "amount": f"{value:.2f} {cur}", "value": value, "currency": cur, "id": i}


def test_donations_stay_for_the_next_stream(qapp):
    ctx, pkg = _pkg()
    for ev in (_don("Regis", 20.0, i="1"), _don("Mika", 5.0, i="2"), {"kind": "follow", "name": "jonas"},
               _don("Test", 99.0) | {"test": True}):
        if pkg.live.apply(ev):
            pkg.live_event.emit(ev)
    qapp.processEvents()
    assert pkg.get("goal.raised") == 25.0
    _, again = _pkg({"stream_live": ctx.config.data["stream_live"]})  # kitas paleidimas
    li = again.live_info()
    assert li["last_donation"]["name"] == "Mika" and li["top_donor"]["name"] == "Regis" and li["last_follow"] == "jonas"
    again.live.apply(_don("Mažesnis", 10.0))
    assert again.live_info()["top_donor"]["name"] == "Regis"  # top suma irgi įsiminta
    again.clear_live()
    li = again.live_info()
    assert li["last_donation"] is li["top_donor"] is li["last_follow"] is None and again.get("goal.raised") == 0
    for bad in (None, [], "x", {"last_donation": 5, "top_donor": {"name": 1}, "top_value": "x", "last_follow": 3}):
        _, p = _pkg({"stream_live": bad})
        assert p.live_info()["last_donation"] is None and p.live_info()["last_follow"] is None


def test_goal_counts_only_its_currency_and_survives_a_stale_studio(qapp):
    _, pkg = _pkg()
    pkg._live_event(_don("A", 10.0))
    pkg._live_event(_don("B", 7.0, "USD"))  # kursų nežinom
    pkg._live_event(_don("C", 2.5, ""))
    pkg._live_event({"kind": "donation", "name": "D", "amount": "?", "value": None})
    assert pkg.get("goal.raised") == 12.5
    stale = {"goal": {"title": "Wheel", "target": 300, "currency": "EUR", "raised": 0, "raised_edit": 0}}
    pkg.apply_studio(stale)  # Studio dar nežino apie aukas - jų nenutrina
    assert pkg.get("goal.raised") == 12.5 and pkg.get("goal.title") == "Wheel"
    pkg.apply_studio({"goal": dict(stale["goal"], raised=50, raised_edit=1798068515104)})  # žmogus įrašė pats
    assert pkg.get("goal.raised") == 50
    pkg.apply_studio({"goal": dict(stale["goal"], raised=50, raised_edit=1798068515104)})
    for bad in ({"target": -1}, {"raised": "5"}, {"title": 5}, {"title": "x" * 200}, {"currency": "TOOLONGNAME"}):
        with pytest.raises(ValueError):
            pkg.apply_studio({"goal": bad})
    for k in ("game_frame", "quality"):
        with pytest.raises(ValueError):
            pkg.apply_studio({k: "nope"})
    pkg.apply_studio({"game_frame": "screen", "quality": "still"})
    assert pkg.get("game_frame") == "screen" and pkg.get("quality") == "still"


def test_viewers_from_twitch_and_youtube(qapp):
    from lth_overlays.chat import ChatHub, youtube_viewers
    vc = lambda r: {"actions": [{"x": 1}, {"updateViewershipAction": {"viewCount": {"videoViewCountRenderer": r}}}]}  # noqa: E731
    assert youtube_viewers(vc({"viewCount": {"simpleText": "1,234 watching now"}, "isLive": True})) == 1234
    assert youtube_viewers(vc({"viewCount": {"runs": [{"text": "56"}, {"text": " watching now"}]}, "isLive": True})) == 56
    assert youtube_viewers(vc({"viewCount": {}, "originalViewCount": "7", "isLive": True})) == 7
    assert youtube_viewers(vc({"viewCount": {"simpleText": "9,999 views"}, "isLive": False})) is None
    assert youtube_viewers({}) is youtube_viewers(None) is None
    import time
    ctx, pkg = _pkg()
    ctx.chat = hub = ChatHub()
    assert pkg.live_info()["viewers"] is None
    hub._yt_viewers = (40, time.monotonic())
    assert pkg.live_info()["viewers"] == 40
    pkg.live.set_viewers(100)
    li = pkg.live_info()
    assert li["viewers"] == 140 and li["viewers_by"] == {"twitch": 100, "youtube": 40}
    hub._yt_viewers = (40, time.monotonic() - 1000)
    assert pkg.live_info()["viewers"] == 100
    # kanalas nenurodytas chat valdiklyje, bet yra prie socials
    assert pkg.twitch_channel() == ""
    pkg.set("brand.socials", ["https://twitch.tv/Regis_Racing", "", ""])
    assert pkg.twitch_channel() == "regis_racing"


# ---------------------------------------------------------------- stream langeliai: ryškūs ir vienodo mastelio
def test_stream_widget_is_drawn_sharp_at_logical_size(oapp):
    from PySide6.QtGui import QImage
    snap = oapp.preview_snapshot()

    def size(zoom):
        with oapp.obs._lock:
            oapp.obs._zoom.clear()
        oapp.obs.frame("relative", True, zoom)
        oapp.obs._render("relative", True, snap)
        _, png, z = oapp.obs.frame("relative", True)
        img = QImage.fromData(png)
        return img.width() / z, img.height() / z, z
    w, h, z = size("")
    assert z == 1.0 and w == oapp.obs._inst[("relative", True, 0)].target_width()
    w2, h2, z2 = size("2")
    assert z2 == 2.0 and (w2, h2) == (w, h)
    assert size("1.6")[2] == 1.5 and size("99")[2] == 1.0 and size("nan")[2] == 1.0 and size("x")[2] == 1.0
    rev = oapp.obs.rev
    oapp.widget_changed("relative")
    assert oapp.obs.rev == rev + 1


def test_broken_config_is_kept_aside(tmp_path):
    from lth_overlays.config import Config
    p = tmp_path / "config.json"
    for bad in ("{broken", "[1, 2]", '{"version": 10, "profiles": 5}', '{"version": 10, "profiles": {"race": 5}}', "\x00" * 40):
        p.write_text(bad, encoding="utf-8")
        c = Config(str(p))
        assert c.widget("relative") and (tmp_path / "config.json.bad").read_text(encoding="utf-8") == bad


# ---------------------------------------------------------------- kodo peržiūros radiniai
def test_name_with_lost_bytes_does_not_kill_the_session():
    from lth_timing.irsdk import clean_yaml, decode_session, repair, repair_text
    from lth_timing.sessioninfo import build_model, parse_yaml
    broken = "Jonas Kučinskas".encode("utf-8").decode("latin-1")  # dvigubai užkoduota: „Ä“ + 0x8D
    raw = ("WeekendInfo:\n TrackName: spa\nDriverInfo:\n DriverCarIdx: 0\n Drivers:\n"
           f" - CarIdx: 0\n   UserName: {broken}\n   CarNumber: \"7\"\n   UserID: 5\n   IsSpectator: 0\n"
           " - CarIdx: 1\n   UserName: Žydrūnas \x01Savickas\n   CarNumber: \"8\"\n   UserID: 6\n   IsSpectator: 0\n")
    m = build_model(repair(parse_yaml(clean_yaml(decode_session(raw.encode("utf-8"))))), 1)
    assert [m.drivers[i].name for i in (0, 1)] == ["Jonas Kučinskas", "Žydrūnas Savickas"]
    assert repair_text("Åsa Ängström") == "Åsa Ängström"


def _lap(n, track="spa"):
    from lth_timing import telemetry as T
    grid = np.linspace(0, 1, 50, dtype=np.float32)
    return T.Lap(n, 90.0 + n, True, meta={"track_key": track, "track": track, "car": "x", "session_num": 0}, grid=grid,
                 data={"time": grid * 90, "speed": grid * 0 + 50})


def test_every_lap_is_saved(tmp_path):
    """Anksčiau įrašyti ratai buvo žymimi id(lap): atminties adresas pasikartoja, ir nauji ratai dingdavo."""
    from lth_overlays.sessions import SessionStore

    class Rec:
        version, laps = 0, []
    r, store, n = Rec(), SessionStore(str(tmp_path)), 0
    for track in ("spa", "monza", "imola"):
        r.laps = []
        for i in range(60):
            r.laps = (r.laps + [_lap(i, track)])[-5:]
            r.version += 1
            n += store.observe(r)
    assert n == 180 and sum(f.suffix == ".lthlap" for f in tmp_path.rglob("*")) == 180


def test_damaged_lap_file_is_skipped(tmp_path):
    from lth_overlays.sessions import SessionStore
    from lth_timing import telemetry as T
    good, bad = tmp_path / "lap_001.lthlap", tmp_path / "lap_002.lthlap"
    T.save_lap(str(good), _lap(1))
    assert not list(tmp_path.glob("*.tmp"))
    data = good.read_bytes()
    for junk in (data[: len(data) // 2], b"", b"PK\x03\x04junk", data.replace(b"meta.json", b"mata.json")):
        bad.write_bytes(junk)
        with pytest.raises((ValueError, KeyError)):
            T.load_lap(str(bad))
        assert len(SessionStore.load(str(tmp_path))) == 1
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("meta.json", "{}")
        z.writestr("data.npz", b"\0" * 60_000_000)
    bad.write_bytes(buf.getvalue())
    with pytest.raises(ValueError, match="too large"):
        T.load_lap(str(bad))


def test_failed_update_keeps_the_current_version(tmp_path, monkeypatch):
    """Nepavykus išskleisti naujos versijos, lieka dabartinė, o ne dar senesnė iš _prev."""
    import hashlib
    import json
    import zipfile
    import lth_boot
    app, data = tmp_path / "app", tmp_path / "data"
    for d, v in ((app, "0.8.9"), (app / "_prev", "0.8.8")):
        for pkg in ("lth_overlays", "lth_timing"):
            (d / pkg).mkdir(parents=True)
            (d / pkg / "__init__.py").write_text(v)
    z = tmp_path / "u.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("app/lth_overlays/__init__.py", "0.9.0")
        f.writestr("app/lth_timing/__init__.py", "0.9.0")
    monkeypatch.setattr(lth_boot, "data_dir", lambda: str(data))
    (data / "updates").mkdir(parents=True)

    def pend():
        (data / "updates" / "pending.json").write_text(json.dumps(
            {"zip": str(z), "sha256": hashlib.sha256(z.read_bytes()).hexdigest(), "version": "0.9.0"}))
    pend()
    real = lth_boot.shutil.copyfileobj
    monkeypatch.setattr(lth_boot.shutil, "copyfileobj", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    assert lth_boot.apply_pending(str(app)) is None
    assert (app / "lth_timing" / "__init__.py").read_text() == "0.8.9"
    monkeypatch.setattr(lth_boot.shutil, "copyfileobj", real)
    pend()
    assert lth_boot.apply_pending(str(app)) == "0.9.0"
    assert (app / "lth_timing" / "__init__.py").read_text() == "0.9.0"
    assert (app / "_prev" / "lth_timing" / "__init__.py").read_text() == "0.8.9"


def test_tank_size_survives_a_new_session():
    from lth_timing.player import PlayerTracker
    p = PlayerTracker()
    p.fuel_max_l = 104.0
    p.reset()
    assert p.fuel_max_l == 104.0


def test_filtered_flags_copy_shows_its_own_flag(oapp):
    w = _flags_widget(oapp)
    w.cfg["only"] = {"yellow": False}
    w.push(_snap(10.0, (("yellow", "YELLOW"), ("blue", "BLUE FLAG"))))
    assert w._view[0] == "blue"


def test_garage_cover_starts_in_the_middle(oapp):
    g = oapp.widgets["garage_cover"].geometry()
    assert 0 <= g.y() and g.bottom() <= 1080
    c = oapp.config.widget("garage_cover")
    c["y"], c["pos_v"] = 1059, 2  # taip išsaugojo senos versijos
    oapp.widgets["garage_cover"].apply_settings()
    assert oapp.widgets["garage_cover"].geometry().bottom() <= 1080


def test_auto_profile_refreshes_open_settings(oapp):
    from lth_overlays.control.center import ControlCenter
    oapp.control = c = ControlCenter(oapp)
    try:
        c.show()
        c.open_widget("standings")
        old = c._current
        oapp.config.data["auto_profile"] = True
        s = _snap(1.0)
        s.session_type = "qualify"
        oapp._auto_profile(s)
        assert oapp.config.profile_key == "race"  # sesijos aprašas dar neperskaitytas
        s.track_key = "spa"
        oapp._auto_profile(s)
        assert oapp.config.profile_key == "qualify" and c._current is not old
        c.hide()
        cur = c._current
        c.profile_changed()  # uždarytas langas nestabdo programos - persikurs atidarant
        assert c._stale and c._current is cur
        c.open()
        assert not c._stale and c._current is not cur
    finally:
        oapp.control = None
        c.deleteLater()


def test_telemetry_chart_zooms_with_the_mouse(oapp, qapp):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from lth_overlays.control.telemetry_page import TraceView, TrackMini
    v = TraceView()
    v.resize(900, 500)
    v.set_laps(_lap(1), _lap(2), 7000.0)
    v.show()
    r = v._rects()[0][2]
    y = int(r.center().y())
    QTest.mousePress(v, Qt.MouseButton.LeftButton, pos=QPoint(int(r.left() + r.width() * .25), y))
    QTest.mouseMove(v, QPoint(int(r.left() + r.width() * .5), y))
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton, pos=QPoint(int(r.left() + r.width() * .5), y))
    assert 0.2 < v.x0 < 0.3 and 0.45 < v.x1 < 0.55
    m = TrackMini()
    got = []
    m.clicked.connect(got.append)
    m.show()
    xy = m._xy()
    QTest.mouseClick(m, Qt.MouseButton.LeftButton, pos=QPoint(int(xy[5][0]), int(xy[5][1])))
    assert got


def test_youtube_history_is_not_repeated():
    from lth_overlays.chat import ChatHub, ChatMsg
    h = ChatHub()
    ev = [("msg", ChatMsg(f"id{i}", 1.0, "y", "a", "a", "", "hi")) for i in range(3)]
    for _ in range(4):
        h._apply(ev)
    assert len(h.messages) == 3


def test_widget_returns_to_obs_after_reconnect(oapp):
    from lth_timing.engine import Snapshot
    oapp.obs.frame("incidents", False)
    s = _snap(5.0)
    s.connected = True

    def tick(snap):
        oapp.engine.latest = snap
        oapp.obs._tick()
        return oapp.obs.frame("incidents", False)[:2]
    from lth_overlays.obs import BLANK_PNG
    a = tick(s)
    assert a[1] != BLANK_PNG and tick(s) == a  # tas pats momentas antrą kartą nepiešiamas
    assert tick(Snapshot())[1] == BLANK_PNG
    assert tick(s)[1] == a[1]


# ---------------------------------------------------------------- saugumas
def test_share_code_cannot_break_or_track_the_app():
    from lth_overlays import share
    import base64
    import json
    import zlib

    def code(d):
        raw = d if isinstance(d, bytes) else json.dumps(d).encode()
        return share.PREFIX + base64.urlsafe_b64encode(zlib.compress(raw)).decode().rstrip("=")
    d = {"lth_layout": 1, "name": '<img src="file://host/x">', "screen": [1920, 1080], "widgets": {
        "relative": {"visible": True, "opacity": float("nan"), "scale": 1e308, "width": 10 ** 40, "x": 5, "height": float("inf")},
        "garage_cover": {"visible": True, "image": r"\\198.51.100.7\s\a.png"},
        "inputs": {"visible": True, "wheel_image": r"\\198.51.100.7\s\a.png"}}}
    out = share.decode(code(d))
    r = out["widgets"]["relative"]
    assert r["x"] == 5 and not {"opacity", "scale", "width", "height"} & set(r)
    assert "image" not in out["widgets"]["garage_cover"] and "wheel_image" not in out["widgets"]["inputs"]
    assert "<" not in out["name"]
    with pytest.raises(ValueError):
        share.decode(code(b"[" + b"0," * 3_000_000 + b"0]"))


def test_server_answers_only_local_pages(oapp):
    import http.client
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    oapp.config.data["obs"] = {"enabled": True, "port": port, "fps": 30}
    oapp.obs.apply()
    try:
        def get(path, host):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("GET", path, headers={"Host": host})
            r = c.getresponse()
            r.read()
            return r
        for path in ("/", "/layout.json", "/w/relative", "/stream/program", "/stream/live.json"):
            r = get(path, f"127.0.0.1:{port}")
            assert r.status == 200 and r.getheader("Access-Control-Allow-Origin") is None
            assert "script-src-attr 'none'" in r.getheader("Content-Security-Policy")
            assert get(path, f"evil.example:{port}").status == 403  # DNS rebinding
        assert get("/", f"localhost:{port}").status == 200
    finally:
        oapp.obs.stop()


def test_server_can_be_switched_off_and_on_quickly(oapp):
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    c = oapp.config.data["obs"] = {"enabled": True, "port": port, "fps": 30}
    oapp.obs.apply()
    for on in (False, True, False, True):
        c["enabled"] = on
        oapp.obs.apply()
        assert oapp.obs.running() is on, oapp.obs.error
    oapp.obs.stop()
