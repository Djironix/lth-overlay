"""0.9.3: nustatymai nedingsta (užrakintas / sugadintas failas), tylios klaidos, boksų mygtukai, laikų formatai, kodai."""
import base64
import builtins
import copy
import json
import os
import zlib

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

REAL_OPEN = builtins.open


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """Savas programos aplankas ir „naujas paleidimas" žurnalui."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "home"))
    try:
        from lth_overlays import log
    except ImportError:  # senas kodas
        return
    log._seen.clear()
    log._told.clear()
    log._notices.clear()


@pytest.fixture()
def oapp(qapp, tmp_path):
    from PySide6.QtCore import QRect
    from lth_overlays.app import OverlayApp
    from lth_overlays.config import Config
    from lth_overlays.sources import DemoSource
    app = OverlayApp(qapp, DemoSource, Config(str(tmp_path / "config.json")), virtual_screen=QRect(0, 0, 1920, 1080))
    yield app
    for w in app.widgets.values():
        w.close()


@pytest.fixture()
def lock(monkeypatch):
    """lock(kelias, n) - n kartų (None - visada) failo nepavyksta atidaryti, kaip kai jį laiko antivirusas."""
    left = {}

    def fake(path, *a, **k):
        p = str(path)
        if left.get(p, 0) is None or left.get(p, 0) > 0:
            if left[p] is not None:
                left[p] -= 1
            raise PermissionError(13, "used by another process", p)
        return REAL_OPEN(path, *a, **k)
    monkeypatch.setattr(builtins, "open", fake)
    monkeypatch.setattr("time.sleep", lambda s: None)

    def do(path, n=None):
        left[str(path)] = n
    return do


def _cfg(path):
    from lth_overlays.config import Config
    return Config(str(path))


def _json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _notices():
    from lth_overlays import log
    return log.take_notices()


@pytest.fixture()
def snap(oapp):
    s = copy.copy(oapp.preview_snapshot(wait=True))
    s.connected = True
    s.player = copy.copy(s.player)
    return s


# ---------------------------------------------------------------- 1. nustatymų failas
def test_short_lock_is_waited_out(tmp_path, lock):
    p = tmp_path / "config.json"
    c = _cfg(p)
    c.data["theme"] = "minimal"
    c.save()
    lock(p, 2)
    assert _cfg(p).data["theme"] == "minimal"
    assert not _notices()


def test_locked_settings_are_never_overwritten(tmp_path, lock):
    p = tmp_path / "config.json"
    c = _cfg(p)
    c.data["theme"] = "minimal"
    c.save()
    before = p.read_bytes()
    lock(p)
    c = _cfg(p)
    assert not c.fresh and c.data["theme"] == "lth"
    lock(p, 0)
    c.data["font"] = "kanit"
    c.save()
    assert p.read_bytes() == before  # be atsarginės kopijos - nerašoma nieko
    assert "Restart the app" in _notices()[0]
    assert _cfg(p).data["theme"] == "minimal"


def test_locked_settings_with_backup_keep_both_changes(tmp_path, lock):
    p = tmp_path / "config.json"
    c = _cfg(p)
    c.data["friends"] = {"1": {"name": "A"}}
    c.save()
    c = _cfg(p)  # čia padaroma config.json.bak
    c.data["theme"] = "minimal"  # vėlesnis pakeitimas - atsarginėje kopijoje jo nėra
    c.widget("relative")["x"] = 777
    c.save()
    lock(p)
    c = _cfg(p)
    assert c.data["friends"] == {"1": {"name": "A"}} and "last backup" in _notices()[0]
    c.data["font"] = "kanit"
    with pytest.raises(OSError):
        c.save()
    lock(p, 0)
    for font in ("oswald", "teko"):
        c.data["font"] = font
        c.save()
        d = _json(p)
        assert (d["theme"], d["font"], d["friends"]) == ("minimal", font, {"1": {"name": "A"}})
        assert d["profiles"]["race"]["widgets"]["relative"]["x"] == 777


@pytest.mark.parametrize("bad", ["", "\x00" * 60, '{"version": 10, "profiles": {"race": {"na', "[1]",
                                 '{"version": 10, "profiles": {"race": {"widgets": 5}}}'],
                         ids=["empty", "zeros", "cut", "list", "bad_widgets"])
def test_damaged_settings_come_back_from_backup(tmp_path, bad):
    p = tmp_path / "config.json"
    c = _cfg(p)
    c.data["theme"] = "minimal"
    c.save()
    _cfg(p)
    p.write_text(bad, encoding="utf-8")
    c = _cfg(p)
    assert c.data["theme"] == "minimal" and _json(p)["theme"] == "minimal"
    assert (tmp_path / "config.json.bad").read_text(encoding="utf-8") == bad
    assert "restored" in _notices()[0]


def test_damaged_settings_without_backup_tell_the_user(tmp_path):
    p = tmp_path / "config.json"
    p.write_text("{broken", encoding="utf-8")
    assert _cfg(p).data["theme"] == "lth"
    assert "reset" in _notices()[0]


def test_backup_is_the_file_before_the_version_upgrade(tmp_path):
    p = tmp_path / "config.json"
    old = json.dumps({"version": 9, "theme": "minimal", "hotkey": "Ctrl+Shift+E", "profiles": {}})
    p.write_text(old, encoding="utf-8")
    c = _cfg(p)
    c.save()
    assert (tmp_path / "config.json.bak").read_text(encoding="utf-8") == old
    assert _json(p)["version"] > 9 and "hotkey" not in _json(p)


def test_unknown_active_profile_falls_back(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"version": 10, "profile": "gone", "profiles": {}}), encoding="utf-8")
    assert _cfg(p).widget("relative")


def test_first_start_is_silent(tmp_path):
    c = _cfg(tmp_path / "config.json")
    assert c.fresh and not _notices()


# ---------------------------------------------------------------- 2-4. lenktynių valdikliai
def _click(w, key):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QMouseEvent
    pos = w._rects()[key].center()
    w.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, pos, pos, Qt.MouseButton.LeftButton,
                                  Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))


def test_pit_button_confirms_only_a_sent_command(oapp, snap, monkeypatch):
    from lth_overlays import win32
    sent, answer = [], [True]
    monkeypatch.setattr(win32, "pit_command", lambda m, v=0: sent.append((m, v)) or answer[0])
    w = oapp.widgets["pit_commands"]
    w.resize(260, 260)
    snap.player.fuel_to_finish = None
    w.push(snap, force=True)
    _click(w, "finish")
    assert not sent and w._view[3] is None and w._view[1] == "No fuel data yet"
    w._end_flash()
    assert w._view[1] != "No fuel data yet"
    snap.player.fuel_to_finish, snap.player.fuel_l = 50.0, 10.0
    w.push(snap, force=True)
    _click(w, "finish")
    assert sent and w._view[3] == "finish"
    answer[0] = False  # Windows komandos nepriėmė
    _click(w, "full")
    assert w._view[3] is None and w._view[1] == "Not sent"


def test_team_incidents_are_compared_with_the_limit(oapp, snap):
    from PySide6.QtGui import QColor, QImage
    w = oapp.widgets["incidents"]
    bars = []
    w.bar = lambda p, rect, frac, color, back=None: bars.append((frac, QColor(color)))
    snap.incident_limit = 25
    snap.player.valid = True
    for mine, team, frac, col in ((5, 24, 24 / 25, w.pal.bad), (5, 0, 5 / 25, w.pal.text), (20, 0, 0.8, w.pal.bad)):
        snap.player.inc_my, snap.player.inc_team = mine, team
        w.push(snap, force=True)
        img = QImage(200, 120, QImage.Format.Format_ARGB32_Premultiplied)
        w.render(img)
        assert bars[-1][0] == pytest.approx(frac) and bars[-1][1] == col


def test_no_blue_flag_in_the_pits(oapp, snap):
    snap.session_type = "race"
    snap.relative = copy.deepcopy(snap.relative)
    snap.cars = copy.deepcopy(snap.cars)
    me = next(r for r in snap.cars if r.is_me)
    me.in_pit, me.status = False, "track"
    snap.player.on_pit_road = snap.player.in_stall = False
    snap.player.flags = ()
    o = next(r for r in snap.relative if not r.is_me)
    o.gap, o.lap_rel, o.car.status = -1.0, 1, "track"
    w = oapp.widgets["flags"]
    w.content_key(snap)
    assert w._view == ("blue", "BLUE FLAG")
    snap.player.on_pit_road = True
    w.content_key(snap)
    assert w._view is None  # ir užsilikusi vėliava iškart dingsta
    snap.player.on_pit_road, me.in_pit = False, True
    snap.player.flags = (("blue", "BLUE FLAG"),)
    w.content_key(snap)
    assert w._view is None


# ---------------------------------------------------------------- 5. Inputs tik OBS'e
def test_inputs_shown_only_in_obs_still_get_data(oapp):
    oapp.config.widget("inputs")["visible"] = False
    oapp._update_inputs_flag()
    assert not oapp.engine.inputs_wanted
    oapp.obs.frame("inputs", False)
    oapp._tick = 6
    oapp._on_tick()
    assert oapp.engine.inputs_wanted
    oapp.obs._wanted.clear()
    oapp._update_inputs_flag()
    assert not oapp.engine.inputs_wanted
    oapp.obs.active_names = lambda: {"inputs"}
    oapp._update_inputs_flag()
    assert oapp.engine.inputs_wanted


# ---------------------------------------------------------------- 6. atnaujinimas važiuojant
def test_update_waits_until_iracing_is_closed(oapp, monkeypatch):
    from lth_timing.engine import Snapshot
    u = oapp.updater
    started = []
    monkeypatch.setattr(u, "restart", lambda: started.append(1))
    monkeypatch.setattr(u, "enabled", lambda: False)
    u.info = {"version": "99.0.0", "page": ""}
    live = Snapshot()
    live.connected = live.on_track = True
    oapp.engine.latest = live
    u._result = ("download", True, "x.zip")
    u.tick()
    assert not started and u.state == "ready" and "close iRacing" in u.ready_text()
    assert "close iRacing" in oapp.notifications[-1][1]
    live.on_track = False  # garaže tarp sesijų - dar ne
    for _ in range(20):
        u.tick()
    assert not started
    oapp.engine.latest = Snapshot()
    for _ in range(20):
        u.tick()
        if started:
            break
    assert started == [1]


def test_update_restarts_at_once_when_not_driving(oapp, monkeypatch):
    u = oapp.updater
    started = []
    monkeypatch.setattr(u, "restart", lambda: started.append(1))
    u.info = {"version": "99.0.0", "page": ""}
    u._finish("download", True, "x.zip")
    assert started == [1] and not getattr(u, "waiting", False)


def test_general_page_shows_the_waiting_update(oapp):
    from lth_timing.engine import Snapshot
    oapp.open_control_center("general")
    page = oapp.control._pages["general"]
    u = oapp.updater
    u.info, u.state, u.waiting = {"version": "99.0.0", "page": ""}, "ready", True
    live = Snapshot()
    live.connected = live.on_track = True
    oapp.engine.latest = live
    page._up_refresh()
    assert "close iRacing" in page.up_state.text() and page.b_update.isHidden()
    live.on_track = False
    page._up_refresh()
    assert page.b_update.text() == "Restart now" and not page.b_update.isHidden()


# ---------------------------------------------------------------- 7. laikai
def test_times_never_show_sixty_seconds(oapp, snap):
    from lth_overlays.theme import fmt_gap, fmt_lap
    from lth_overlays.widgets.panel import fmt_time
    assert fmt_lap(119.9996) == fmt_time(119.9996) == "2:00.000"
    assert fmt_lap(119.9994) == fmt_time(119.9994) == "1:59.999"
    assert fmt_time(59.96, 1) == "1:00.0" and fmt_time(59.94, 1) == "59.9" and fmt_time(8.25) == "8.250"
    assert fmt_lap(83.4567) == "1:23.457" and fmt_lap(0) == fmt_time(None) == "–"
    assert fmt_gap(119.97) == "+2:00.0" and fmt_gap(59.96) == "+1:00.0" and fmt_gap(-59.96) == "-1:00.0"
    assert fmt_gap(59.94) == "+59.9" and fmt_gap(-0.34) == "-0.3" and fmt_gap(None) == ""
    snap.player.valid, snap.player.stint_avg = True, 119.9996
    w = oapp.widgets["stint"]
    w.content_key(snap)
    assert ("Average lap", "2:00.000", "text") in w._view


# ---------------------------------------------------------------- 8. dalinimosi kodai
def _code(d):
    raw = d if isinstance(d, bytes) else json.dumps(d).encode("utf-8")
    return "LTH1:" + base64.urlsafe_b64encode(zlib.compress(raw)).decode("ascii").rstrip("=")


def _layout(**widgets):
    return {"lth_layout": 1, "name": "X", "screen": [1920, 1080], "widgets": widgets}


def test_malformed_codes_raise_only_value_error(tmp_path):
    from lth_overlays import share
    huge = 10 ** 400
    ok = share.decode(_code(_layout(relative={"visible": True, "width": huge, "x": huge, "opacity": huge})))
    assert ok["widgets"]["relative"] == {"visible": True}
    for d in (b"[" * 100_000, b"\xff\xfe", b"", {"lth_layout": huge}, {"lth_layout": 1, "widgets": []}):
        with pytest.raises(ValueError):
            share.decode(_code(d))
    p = tmp_path / "x.lthlayout"
    for raw in (b"[" * 100_000, b"\xff\xfe\x00", b'{"lth_overlays_profile": 1, "widgets": [1]}'[:-1], b" " * (3 << 20)):
        p.write_bytes(raw)
        with pytest.raises(ValueError):
            share.read_file(str(p))


def test_absurd_values_are_clamped(oapp):
    from lth_overlays import share
    d = share.decode(_code(_layout(
        relative={"visible": True, "width": 20000, "height": 20000, "scale": 3, "name_mode": "evil", "opacity": 50},
        standings={"visible": True, "top_n": 5.4, "around_n": -900, "scale": -5})))
    r, s = d["widgets"]["relative"], d["widgets"]["standings"]
    assert r["opacity"] == 1.0 and "name_mode" not in r
    assert s["top_n"] == 5 and isinstance(s["top_n"], int) and s["around_n"] == 1 and s["scale"] == 0.5
    w = oapp.config.data["profiles"][share.import_layout(oapp, d)]["widgets"]["relative"]
    assert w["width"] * w["scale"] <= 1920 and w["height"] * w["scale"] <= 1080


def test_shared_layout_has_no_chat_channel(oapp):
    from lth_overlays import share
    chat = oapp.config.widget("chat")
    chat.update(visible=True, twitch="sharer", youtube="@sharer")
    assert "sharer" not in json.dumps(share.export_layout(oapp))
    chat.update(twitch="mine", youtube="@mine")
    d = share.decode(_code(_layout(chat={"visible": True, "twitch": "evil", "youtube": "@evil"})))
    got = oapp.config.data["profiles"][share.import_layout(oapp, d)]["widgets"]["chat"]
    assert (got["twitch"], got["youtube"], got["visible"]) == ("mine", "@mine", True)


def test_code_text_can_always_be_saved(oapp):
    from lth_overlays import share
    d = _layout(garage_cover={"visible": True, "text": "\ud800"})
    d["name"] = "\ud800"
    share.import_layout(oapp, share.decode(_code(d)))
    oapp.config.save()


# ---------------------------------------------------------------- 9. tylios klaidos
def _log_text(tmp_path):
    p = tmp_path / "home" / "LTH Overlays" / "ui.log"
    return p.read_text(encoding="utf-8") if p.exists() else ""


def test_log_is_limited_and_never_raises(tmp_path, monkeypatch):
    from lth_overlays import log
    for _ in range(500):
        log.log_once("a", "same problem")
    assert _log_text(tmp_path).count("same problem") == 1
    monkeypatch.setattr(log, "MAX_BYTES", 2000)
    for i in range(200):
        log.log_once(f"k{i}", "x" * 100 + "\ud800")
    p = tmp_path / "home" / "LTH Overlays" / "ui.log"
    assert p.stat().st_size < 2300 and (p.parent / "ui.log.old").exists()

    def boom(*a, **k):
        raise RuntimeError("disk")
    monkeypatch.setattr(builtins, "open", boom)
    log.log_once("b", boom)
    log.notice("n", "Hello")
    log.notice("n", "Hello")
    assert log.take_notices() == ["Hello"] and log.take_notices() == []


def test_settings_save_failure_is_told_once(oapp, tmp_path, monkeypatch):
    oapp._tick = 100
    real = oapp.config.save

    def full():
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(oapp.config, "save", full)
    oapp.save_config()
    oapp._show_notices()
    assert not oapp.notifications  # pirmas nepavykimas - bandoma vėl
    assert oapp._save_timer.isActive()
    for _ in range(8):
        oapp.save_config()
    oapp._show_notices()
    oapp._show_notices()
    assert [t for _, t in oapp.notifications] == ["Settings could not be saved. Check disk space."]
    assert "No space left" in _log_text(tmp_path)
    monkeypatch.setattr(oapp.config, "save", real)
    assert oapp.save_config() is True and oapp._save_fails == 0


def test_notices_wait_while_driving(oapp):
    from lth_overlays import log
    from lth_timing.engine import Snapshot
    live = Snapshot()
    live.connected = live.on_track = True
    oapp.engine.latest = live
    oapp._tick = 100
    log.notice("x", "Something")
    oapp._show_notices()
    assert not oapp.notifications
    live.on_track = False
    oapp._show_notices()
    assert oapp.notifications[-1][1] == "Something"


def _pb_snap(best):
    from types import SimpleNamespace as NS
    return NS(connected=True, replay=False, player=NS(valid=True, best_lap=best), track_key="spa", car_key="bmw",
              track_name="Spa", cars=[])


def test_locked_personal_bests_are_not_lost(tmp_path, lock):
    from lth_overlays.pb import PersonalBests
    p = tmp_path / "pb.json"
    p.write_text(json.dumps({"spa": {"bmw": {"lap": 130.0}, "audi": {"lap": 131.0}}, "monza": {"bmw": {"lap": 100.0}}}),
                 encoding="utf-8")
    lock(p)
    pbs = PersonalBests(str(p))
    for _ in range(6):
        pbs.observe(_pb_snap(135.0))
    lock(p, 0)
    assert _json(p)["spa"]["bmw"]["lap"] == 130.0
    assert _notices() == ["Personal best could not be saved. Check disk space."]
    pbs.observe(_pb_snap(135.0))  # atrakintas: failo įrašai lieka, geresnis laikas laimi
    assert _json(p)["spa"] == {"bmw": {"lap": 130.0}, "audi": {"lap": 131.0}} and "monza" in _json(p)
    pbs.observe(_pb_snap(129.0))
    assert _json(p)["spa"]["bmw"]["lap"] == 129.0 and not pbs.dirty


@pytest.mark.parametrize("found", [None, b"{broken"])
def test_personal_best_is_saved_when_the_locked_file_is_gone_or_damaged(tmp_path, lock, found):
    from lth_overlays.pb import PersonalBests
    p = tmp_path / "pb.json"
    p.write_bytes(found or b"{}")
    lock(p)
    pbs = PersonalBests(str(p))
    lock(p, 0)
    if found is None:
        p.unlink()
    pbs.observe(_pb_snap(135.0))
    assert _json(p)["spa"]["bmw"]["lap"] == 135.0
    assert (tmp_path / "pb.json.bad").exists() == (found is not None)


def test_damaged_personal_bests_come_back(tmp_path):
    from lth_overlays.pb import PersonalBests
    p = tmp_path / "pb.json"
    p.write_text(json.dumps({"spa": {"bmw": {"lap": 130.0}}}), encoding="utf-8")
    PersonalBests(str(p))
    p.write_bytes(b"\x00" * 50)
    assert PersonalBests(str(p)).get("spa", "bmw") == 130.0
    assert _json(p)["spa"]["bmw"]["lap"] == 130.0 and (tmp_path / "pb.json.bad").exists()


def _lap(n, t=90.0):
    import numpy as np
    from lth_timing import telemetry as T
    grid = np.linspace(0, 1, 50, dtype=np.float32)
    return T.Lap(n, t, True, meta={"track_key": "spa", "track": "spa", "car": "x", "session_num": 0}, grid=grid,
                 data={"time": grid * t, "speed": grid * 0 + 50})


def test_session_save_failure_is_logged_and_told(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS
    from lth_overlays import sessions
    monkeypatch.setattr("time.sleep", lambda s: None)

    def full(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(sessions.T, "save_lap", full)
    lap = _lap(1)
    assert sessions.SessionStore(str(tmp_path / "s")).observe(NS(version=1, laps=[lap])) == 0
    assert not lap.saved
    assert _notices() == ["Session laps could not be saved. Check disk space."]
    assert "No space left" in _log_text(tmp_path)


def test_locked_session_summary_keeps_old_laps(tmp_path, lock):
    from types import SimpleNamespace as NS
    from lth_overlays.sessions import SessionStore
    s = SessionStore(str(tmp_path / "s"))
    a, b, c = _lap(1), _lap(2), _lap(3)
    s.observe(NS(version=1, laps=[a]))
    path = next((tmp_path / "s").glob("*/session.json"))
    lock(path)
    s.observe(NS(version=2, laps=[b]))
    lock(path, 0)
    assert list(_json(path)["laps"]) == ["1"]
    s.observe(NS(version=3, laps=[b, c]))
    assert list(_json(path)["laps"]) == ["1", "2", "3"]


def test_locked_best_lap_is_not_replaced_by_a_slower_one(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS
    from lth_timing import telemetry as T
    from lth_overlays.control.telemetry_page import autosave_best, best_path
    monkeypatch.setattr("time.sleep", lambda s: None)
    path = best_path("spa", "x")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    T.save_lap(path, _lap(1, 90.0))
    slow = _lap(2, 95.0)
    rec = NS(version=1, meta=slow.meta, best=lambda: slow)
    real = T.load_lap

    def locked(p):
        raise PermissionError(13, "used by another process")
    monkeypatch.setattr(T, "load_lap", locked)
    state = {}
    assert autosave_best(rec, state) is None
    monkeypatch.setattr(T, "load_lap", real)
    assert T.load_lap(path).lap_time == pytest.approx(90.0)
    rec.version = 2
    assert autosave_best(rec, state) is None  # dabar perskaitytas - lėtesnis neįrašomas
    rec.version, rec.best = 3, lambda: _lap(3, 89.0)
    assert autosave_best(rec, state) == path


def test_track_map_save_failure_is_logged(tmp_path, oapp):
    import numpy as np
    from lth_timing.trackmap import BINS, TrackMap
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    tm = TrackMap(str(blocker / "maps"))
    tm.key = "spa"
    a = np.linspace(0, 2 * np.pi, BINS, endpoint=False)
    tm._laps = [np.stack([np.cos(a), np.sin(a)], axis=1)]
    tm._rebuild()
    assert tm.points is not None and "track map spa not saved" in _log_text(tmp_path)


def test_smooth_update_error_is_logged_once(oapp, tmp_path, monkeypatch):
    w = oapp.widgets["dash"]
    monkeypatch.setattr(w, "fast_source", lambda: object())

    def broken(timing):
        raise ZeroDivisionError("bad frame")
    monkeypatch.setattr(w, "fast_tick", broken)
    for _ in range(60):
        w._on_fast()
    assert _log_text(tmp_path).count("ZeroDivisionError: bad frame") == 1
    assert "dash: smooth update failed" in _log_text(tmp_path)


# ---------------------------------------------------------------- nereikalingas kodas
def test_every_text_font_has_its_metrics(oapp):
    """draw_text ima m_<šriftas> pagal vardą: ištrynus m_big, m_mid..., tekstas pasislinktų vertikaliai."""
    f = oapp.widgets["relative"].fonts
    for k in ("base", "bold", "small", "tiny", "big", "huge", "mid"):
        assert getattr(f, "m_" + k).capHeight() > 0
