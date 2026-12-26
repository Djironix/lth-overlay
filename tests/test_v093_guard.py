"""0.9.3: guard.py - programa niekada nepakenkia kompiuteriui. Windows dalis (Job Object, GDI, prioritetai) tikrinama
tikrame Windows'e (.github/workflows/ci.yml)."""
import hashlib
import json
import os
import subprocess
import sys
import textwrap
import time
import types
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

import lth_boot
from lth_overlays import guard as G
from lth_overlays import win32

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
windows = pytest.mark.skipif(sys.platform != "win32", reason="tik Windows")


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    monkeypatch.setattr(G, "LOG", G._Log())
    monkeypatch.setattr(win32, "limit_own_memory", lambda mb: False)  # riba liktų visam testų procesui
    import faulthandler
    monkeypatch.setattr(faulthandler, "enable", lambda *a, **k: None)  # pytest naudoja savo
    monkeypatch.setattr(faulthandler, "dump_traceback_later", lambda *a, **k: None)
    monkeypatch.setattr(faulthandler, "cancel_dump_traceback_later", lambda: None)


def _script(body: str, *args, timeout=60) -> subprocess.CompletedProcess:
    """Atskiras procesas: tikri Windows kvietimai ir tikras išėjimas."""
    env = dict(os.environ, PYTHONPATH=ROOT, PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, "-c", textwrap.dedent(body), *map(str, args)], capture_output=True,
                          text=True, encoding="utf-8", timeout=timeout, env=env, cwd=ROOT)


# ---------------------------------------------------------------- paleidimų žymė, saugus režimas
def _run(folder, **data):
    d = {"state": "running", "stable": False, "points": 0, "boot": win32.boot_id(), "studio": False}
    (folder / "run.json").write_text(json.dumps(dict(d, **data)))
    return G.RunMarker(str(folder))


def test_three_short_crashes_in_a_row_start_safe_mode(tmp_path):
    for n in (1, 2):
        g = G.Guard(str(tmp_path))
        assert g.marker.points == n - 1 and not g.marker.safe
        assert g.begin("0.9.3", ask=lambda: pytest.fail("per anksti"))
    G.Guard(str(tmp_path)).begin("0.9.3", ask=lambda: pytest.fail("per anksti"))
    g = G.Guard(str(tmp_path))
    assert g.marker.points == 3 and g.marker.safe
    assert g.begin("0.9.3", autostart=True) is False  # su Windows - nebebandom
    assert G.Guard(str(tmp_path)).marker.points == 3  # ir taškai nuo to nesikeičia
    g = G.Guard(str(tmp_path))
    assert g.begin("0.9.3", ask=lambda: False) and g.safe
    g.marker.end()
    assert G.Guard(str(tmp_path)).marker.points == 0  # tvarkingai uždarius - vėl įprastai


def test_start_normally_then_stable_run_forgets_the_crashes(tmp_path):
    _run(tmp_path, points=2)
    g = G.Guard(str(tmp_path))
    assert g.begin("1", ask=lambda: True) and not g.safe
    g.marker.settled()
    m = G.RunMarker(str(tmp_path))  # vėliau užmušta per Task Manager
    assert m.crashed and m.points == 0 and not m.safe


def test_normal_ends_do_not_count(tmp_path):
    assert _run(tmp_path, state="ended").points == 0
    assert _run(tmp_path, stable=True).points == 0
    (tmp_path / "run.json").write_text("{broken")
    assert G.RunMarker(str(tmp_path)).points == 0
    (tmp_path / "run.json").write_text("[1]")
    assert G.RunMarker(str(tmp_path)).points == 0


def test_pc_going_down_counts_double(tmp_path):
    m = _run(tmp_path, boot=win32.boot_id() - 5000)
    assert m.pc_down and m.points == 2 and not m.safe  # vieną kartą dingo elektra - dar nieko
    m = _run(tmp_path, boot=win32.boot_id() - 5000, points=2)
    assert m.points == 4 and m.safe
    assert _run(tmp_path, boot=win32.boot_id() - 5000, stable=True).points == 0


def test_studio_without_graphics_card_after_two_falls(tmp_path):
    assert not _run(tmp_path, stable=True, studio=True).soft_studio
    assert _run(tmp_path, stable=True, studio=True, studio_falls=1).soft_studio
    assert not _run(tmp_path, stable=True, studio=False, studio_falls=1).soft_studio
    assert _run(tmp_path, state="ended", soft_studio=True).soft_studio


# ---------------------------------------------------------------- ribos
def _feed(dog, seconds, t0=0.0, **usage):
    base = {"mem_mb": 200, "gdi": 300, "user": 200, "handles": 800, "threads": 12}
    return [(i, a) for i in range(seconds) if (a := dog.sample(dict(base, **usage), t0 + i)) is not None]


def test_normal_use_never_triggers():
    dog = G.Watchdog()
    assert _feed(dog, 7200) == []
    assert _feed(dog, 7200, 7200, mem_mb=890, gdi=2900, handles=4900, threads=119) == []
    for i in range(500):  # trumpi šuoliai virš kietos ribos (pvz. didelis paveikslėlis) - jokio veiksmo
        usage = {"mem_mb": 5000 if i % 10 < 4 else 300}
        assert dog.sample(usage, 20000 + i) is None


def test_soft_limit_frees_caches_rarely():
    acts = _feed(G.Watchdog(), 1000, mem_mb=1000)
    assert [a.kind for _, a in acts] == ["soft"] * 4 and acts[0][0] == 4 and acts[1][0] - acts[0][0] == G.SOFT_EVERY_S


def test_hard_limit_goes_step_by_step():
    acts = [(t, a.kind) for t, a in _feed(G.Watchdog(), 100, mem_mb=2000) if a.kind != "soft"]
    assert acts[:3] == [(19, "studio"), (39, "obs"), (59, "exit")]
    dog = G.Watchdog()  # po pirmo žingsnio atmintis nukrito - toliau nebeinam, kitą kartą vėl nuo pradžių
    assert [a.kind for _, a in _feed(dog, 25, gdi=7000) if a.kind != "soft"] == ["studio"]
    _feed(dog, 5, 100)
    assert [a.kind for _, a in _feed(dog, 25, 200, gdi=7000) if a.kind != "soft"] == ["studio"]


def test_unknown_values_are_not_a_problem():
    dog = G.Watchdog()
    for i in range(100):
        assert dog.sample({}, i) is None and dog.sample({"mem_mb": None, "gdi": 0}, i) is None


# ---------------------------------------------------------------- žurnalai
def test_log_cannot_fill_the_disk(tmp_path, monkeypatch):
    path = str(tmp_path / "ui.log")
    log = G._Log()
    for _ in range(5000):  # ta pati klaida kiekviename kadre
        log.write(path, "Traceback ... ZeroDivisionError")
    assert os.path.getsize(path) < 200
    for i in range(5000):  # vis kita
        log.write(path, f"error {i} " + "x" * 1000)
    assert os.path.getsize(path) < 40_000
    monkeypatch.setattr(G, "LOG_MAX", 10_000)
    log = G._Log()
    monkeypatch.setattr(log, "PER_MIN", 10 ** 9)
    for i in range(500):
        log.write(path, f"e{i} " + "x" * 200)
    assert os.path.getsize(path) < 11_000 and os.path.getsize(path + ".old") < 45_000
    log.disk_low = True
    size = os.path.getsize(path)
    log.write(path, "new")
    assert os.path.getsize(path) == size


# ---------------------------------------------------------------- mūsų failų valymas
def _session(root, name, laps, best, age, size=1000):
    d = root / "sessions" / name
    d.mkdir(parents=True)
    for n in range(1, laps + 1):
        (d / f"lap_{n:03d}.lthlap").write_bytes(b"x" * size)
    (d / "session.json").write_text(json.dumps({"laps": {str(n): [90.0 + (n != best), True, False]
                                                         for n in range(1, laps + 1)}}))
    t = time.time() - age
    os.utime(d, (t, t))
    return d


def test_old_laps_are_removed_but_never_the_best_or_exported(tmp_path):
    old = _session(tmp_path, "a", 10, 3, 5000)
    mid = _session(tmp_path, "b", 10, 7, 4000)
    new = _session(tmp_path, "c", 10, 1, 10)
    (old / "my export.lthlap").write_bytes(b"x" * 5000)
    os.utime(old, (time.time() - 5000,) * 2)
    laps = tmp_path / "laps" / "spa"
    laps.mkdir(parents=True)
    (laps / "gt3_best.lthlap").write_bytes(b"x" * 9000)
    mb = 1 / 1048576
    assert G.clean_data(str(tmp_path), 40_000 * mb) == {"laps": 0, "parts": 0}
    assert G.clean_data(str(tmp_path), 15_000 * mb)["laps"] == 15
    left = sorted(p.name for p in old.iterdir())
    assert left == ["lap_003.lthlap", "my export.lthlap", "session.json"]
    assert len(list(mid.glob("lap_*"))) == 4 and (mid / "lap_007.lthlap").exists()
    G.clean_data(str(tmp_path), 0)
    assert [p.name for p in mid.glob("lap_*")] == ["lap_007.lthlap"]
    assert len(list(new.glob("lap_*"))) == 10  # dabartinė sesija - niekada
    assert (laps / "gt3_best.lthlap").exists()


def test_stale_downloads_are_removed(tmp_path):
    upd = tmp_path / "updates"
    upd.mkdir()
    keep, old = upd / "wanted.zip", time.time() - 3 * 86400
    names = ["a-update.zip.part", "old-update.zip", "wanted.zip", "update.log"]
    for n in names:
        (upd / n).write_bytes(b"x")
        os.utime(upd / n, (old, old))
    (upd / "fresh.zip.part").write_bytes(b"x")
    (upd / "pending.json").write_text(json.dumps({"zip": str(keep)}))
    for n in (".stream_media_abc.part", "stream_media_live.mp4", "config.json"):
        (tmp_path / n).write_bytes(b"x")
        os.utime(tmp_path / n, (old, old))
    assert G.clean_data(str(tmp_path))["parts"] == 3
    assert sorted(os.listdir(upd)) == ["fresh.zip.part", "pending.json", "update.log", "wanted.zip"]
    assert (tmp_path / "stream_media_live.mp4").exists() and not (tmp_path / ".stream_media_abc.part").exists()


# ---------------------------------------------------------------- programoje
@pytest.fixture
def oapp(qapp, tmp_path):
    from PySide6.QtCore import QRect
    from lth_overlays import app as A
    from lth_overlays.config import Config
    a = A.OverlayApp(qapp, lambda: None, Config(str(tmp_path / "config.json")), QRect(0, 0, 1920, 1080))
    yield a
    a.obs.stop()
    for w in a.widgets.values():
        w.hide()


def _attached(oapp, tmp_path, **kw):
    g = G.Guard(str(tmp_path))
    assert g.begin("0.9.3", **kw)
    g.attach(oapp)
    return g


def _detach(g, qapp):
    g._stop.set()
    g._timer.stop()
    qapp.aboutToQuit.disconnect(g.leaving)


def test_tick_and_soft_limit_in_the_app(oapp, qapp, tmp_path):
    g = _attached(oapp, tmp_path)
    try:
        for _ in range(int(G.STABLE_S)):
            g.tick()
        assert json.loads((tmp_path / "run.json").read_text())["stable"] is True
        assert g.usage["mem_mb"] > 0 and g.usage["threads"] >= 1
        w = oapp.widgets["relative"]
        w.push(oapp.preview_snapshot(wait=True), force=True)
        w.grab()
        assert w._texts
        g._act(G.Action("soft", "test"))
        assert not w._texts
        w.grab()  # piešiama toliau
        assert w._texts
        assert "guard error" not in _text(tmp_path / "guard.log")
    finally:
        _detach(g, qapp)


def _text(p):
    return p.read_text(encoding="utf-8") if p.exists() else ""


def test_hard_steps_close_studio_then_obs_then_the_app(oapp, qapp, tmp_path, monkeypatch):
    g = _attached(oapp, tmp_path)
    try:
        page = types.SimpleNamespace(view=object(), dropped=0)

        def drop():
            page.view, page.dropped = None, page.dropped + 1
        page._drop_view = drop
        oapp.control = types.SimpleNamespace(_pages={"stream": page}, isVisible=lambda: False, _toast=None)
        g._act(G.Action("studio", "mem"))
        assert page.dropped == 1
        oapp.config.data["obs"] = {"enabled": True, "port": 0, "fps": 10}
        monkeypatch.setattr(type(oapp.obs), "port", lambda self: 0)
        assert oapp.obs.start()
        g._act(G.Action("obs", "mem"))
        assert not oapp.obs.running()
        assert oapp.config.data["obs"]["enabled"]  # nustatymas lieka: kitą kartą įsijungs
        oapp.widgets["relative"].show()
        quits = []
        monkeypatch.setattr(oapp, "quit", lambda: quits.append(1))
        g._act(G.Action("exit", "mem"))
        assert not any(w.isVisible() for w in oapp.widgets.values()) and oapp.hidden_all
        assert json.loads((tmp_path / "run.json").read_text())["closed"] == "limit"
        end = time.monotonic() + 6
        while not quits and time.monotonic() < end:
            qapp.processEvents()
            time.sleep(0.02)
        assert quits
    finally:
        oapp.control = None
        _detach(g, qapp)


def test_safe_mode_keeps_everything_off(oapp, qapp, tmp_path, monkeypatch):
    from lth_overlays import webview
    monkeypatch.setattr(webview, "_available", True)
    _run(tmp_path, points=5)
    oapp.config.data["obs"] = {"enabled": True, "port": 0, "fps": 10}
    g = _attached(oapp, tmp_path, ask=lambda: False)
    try:
        assert not webview.available()
        started = []
        monkeypatch.setattr(oapp.obs, "apply", lambda: started.append("obs"))
        monkeypatch.setattr(oapp.stream, "start", lambda: started.append("stream"))
        monkeypatch.setattr(oapp.engine, "start", lambda: None)
        monkeypatch.setattr(oapp, "register_hotkeys", lambda: {})
        oapp.start(tray=False)
        assert started == [] and oapp.hidden_all and oapp.safe_mode
        g._tell_last_time()
        assert "Safe mode" in oapp.notifications[-1][1]
    finally:
        for t in (oapp.timer, oapp.top_timer):
            t.stop()
        qapp.aboutToQuit.disconnect(oapp._shutdown)
        _detach(g, qapp)


def test_studio_page_crash_reloads_once_then_closes(oapp, qapp, tmp_path):
    from PySide6.QtCore import QObject, Signal

    class View(QObject):
        renderProcessTerminated = Signal(object, int)
        reloads = 0

        def reload(self):
            self.reloads += 1
    g = _attached(oapp, tmp_path)
    try:
        v = View()
        page = types.SimpleNamespace(view=v, dropped=0)
        page._drop_view = lambda: setattr(page, "dropped", page.dropped + 1)
        oapp.control = types.SimpleNamespace(_pages={"stream": page}, isVisible=lambda: False)
        g.tick()
        g.tick()  # antrą kartą neprisijungia
        assert json.loads((tmp_path / "run.json").read_text())["studio"] is True
        v.renderProcessTerminated.emit(types.SimpleNamespace(value=0), 0)  # tvarkinga pabaiga
        assert g._view_falls == 0
        v.renderProcessTerminated.emit(types.SimpleNamespace(value=2), 5)
        assert g._view_falls == 1
        end = time.monotonic() + 3
        while not v.reloads and time.monotonic() < end:
            qapp.processEvents()
            time.sleep(0.02)
        assert v.reloads == 1 and page.dropped == 0
        v.renderProcessTerminated.emit(types.SimpleNamespace(value=2), 5)
        qapp.processEvents()
        assert page.dropped == 1 and v.reloads == 1
        assert "graphics card" in oapp.notifications[-1][1]
        assert json.loads((tmp_path / "run.json").read_text())["soft_studio"] is True
    finally:
        oapp.control = None
        _detach(g, qapp)


def test_low_disk_stops_laps_and_logs(oapp, qapp, tmp_path, monkeypatch):
    g = _attached(oapp, tmp_path)
    try:
        free = [100]
        monkeypatch.setattr(G.shutil, "disk_usage", lambda p: types.SimpleNamespace(free=free[0] * 1048576))
        g._check_disk()
        g._check_disk()
        assert oapp.disk_low and G.LOG.disk_low
        assert sum("disk" in t for _, t in oapp.notifications) == 1
        free[0] = 600  # tarp ribų - dar nerašom
        g._check_disk()
        assert oapp.disk_low
        free[0] = 5000
        g._check_disk()
        assert not oapp.disk_low and not G.LOG.disk_low
    finally:
        _detach(g, qapp)


def test_screen_events_are_collected_into_one(oapp, qapp, monkeypatch):
    n = []
    monkeypatch.setattr(oapp, "_screens_changed", lambda: n.append(1))
    for _ in range(40):
        oapp._screens_soon()
    oapp._screens_timer.setInterval(10)
    oapp._screens_soon()
    end = time.monotonic() + 3
    while not n and time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.01)
    for _ in range(20):
        qapp.processEvents()
        time.sleep(0.005)
    assert n == [1]


# ---------------------------------------------------------------- užstrigusi UI gija
FROZEN = """
    import sys, time, types, threading
    from lth_overlays import guard as G
    folder, visible, mode = sys.argv[1], sys.argv[2] == "1", sys.argv[3]
    G.FREEZE_LOG_S, G.FREEZE_EXIT_S, G.FREEZE_EXIT_IDLE_S = 2.0, 4.0, 60.0
    g = G.Guard(folder)
    g.begin("0.9.3")
    g._visible = visible
    threading.Thread(target=g._watch, daemon=True).start()
    t0 = time.monotonic()
    while time.monotonic() - t0 < 12:  # UI gija
        if mode == "alive" or time.monotonic() - t0 < 2:
            g._beat += 1
        time.sleep(0.2)
    print("survived")
"""


def test_frozen_ui_with_overlays_ends_the_process(tmp_path):
    r = _script(FROZEN, tmp_path, 1, "frozen")
    assert "survived" not in r.stdout and r.returncode == 70, r.stderr
    crash = _text(tmp_path / "crash.log")
    assert "has not answered" in crash and "most recent call first" in crash
    m = G.RunMarker(str(tmp_path))
    assert not m.crashed and m.prev["closed"] == "frozen"


def test_frozen_ui_without_overlays_is_left_alone_and_a_live_one_too(tmp_path):
    r = _script(FROZEN, tmp_path / "..", 0, "frozen")
    assert "survived" in r.stdout, r.stderr
    r = _script(FROZEN, tmp_path, 1, "alive")
    assert "survived" in r.stdout and "has not answered" not in _text(tmp_path / "crash.log")


def test_sleep_and_debugger_pause_are_not_a_freeze(tmp_path, monkeypatch):
    """Po miego laikrodis peršoka - tai ne užstrigimas."""
    g = G.Guard(str(tmp_path))
    g._visible = True
    died = []
    monkeypatch.setattr(g, "_die", lambda c: died.append(c))
    monkeypatch.setattr(g, "_dump", lambda w: died.append(w))
    clock = [0.0]
    monkeypatch.setattr(G.time, "monotonic", lambda: clock[0])
    steps = iter([1.0, 1.0, 3600.0, 1.0, 1.0, 1.0, 90.0, 1.0, 1.0])

    def wait(_):
        try:
            clock[0] += next(steps)
            return False
        except StopIteration:
            return True
    g._stop = types.SimpleNamespace(wait=wait)
    g._watch()
    assert died == []


def test_exit_cannot_hang(tmp_path):
    r = _script("""
        import sys, time, types
        from lth_overlays import guard as G
        G.EXIT_DEADLINE_S = 1.0
        g = G.Guard(sys.argv[1])
        g.begin("0.9.3")
        g.ctx = types.SimpleNamespace(save_config=lambda: print("saved", flush=True))
        g.leaving()
        time.sleep(30)  # užstrigęs uždarymas
        print("hung")
    """, tmp_path, timeout=25)
    assert "saved" in r.stdout and "hung" not in r.stdout and r.returncode == 0, r.stderr
    assert not G.RunMarker(str(tmp_path)).crashed


def test_native_crash_leaves_a_trace_and_counts(tmp_path):
    r = _script("""
        import ctypes, sys
        from lth_overlays import guard as G
        g = G.Guard(sys.argv[1])
        g.begin("0.9.3")
        ctypes.string_at(0)
    """, tmp_path)
    assert r.returncode != 0
    assert "Segmentation fault" in _text(tmp_path / "crash.log") or "access violation" in _text(tmp_path / "crash.log")
    assert G.RunMarker(str(tmp_path)).points == 1


# ---------------------------------------------------------------- lth_boot: atnaujinimas, kuris nepasileidžia
def _install(tmp_path, monkeypatch):
    data, app = tmp_path / "data", tmp_path / "prog žąsis" / "app"
    (data / "updates").mkdir(parents=True)
    monkeypatch.setattr(lth_boot, "data_dir", lambda: str(data))
    for pkg, v in (("lth_overlays", "old"), ("lth_timing", "old")):
        (app / pkg).mkdir(parents=True)
        (app / pkg / "__init__.py").write_text(v)
    z = data / "updates" / "u.zip"
    with zipfile.ZipFile(z, "w") as f:
        for pkg in ("lth_overlays", "lth_timing"):
            f.writestr(f"app/{pkg}/__init__.py", "new")
        for bad in ("app/x.txt:evil", "app/C:/evil.txt", "app/../evil.txt"):
            f.writestr(bad, "evil")
    (data / "updates" / "pending.json").write_text(json.dumps(
        {"zip": str(z), "sha256": hashlib.sha256(z.read_bytes()).hexdigest(), "version": "9.9.9"}))
    return data, app


def _ver(app):
    return (app / "lth_overlays" / "__init__.py").read_text()


def test_update_that_keeps_crashing_is_rolled_back(tmp_path, monkeypatch):
    data, app = _install(tmp_path, monkeypatch)
    alive = []
    monkeypatch.setattr(lth_boot, "_alive", lambda pid: bool(alive))
    assert lth_boot.apply_pending(str(app)) == "9.9.9" and _ver(app) == "new"
    assert not [p for p in tmp_path.rglob("*") if "evil" in p.name or "x.txt" in p.name]
    alive.append(1)  # programa veikia, o žmogus dar kelis kartus paspaudžia ikoną
    for _ in range(5):
        assert lth_boot.apply_pending(str(app)) is None and _ver(app) == "new"
    alive.clear()
    assert lth_boot.apply_pending(str(app)) is None and _ver(app) == "new"  # 1 lūžis
    assert lth_boot.apply_pending(str(app)) is None and _ver(app) == "old"  # 2 lūžiai - grąžinta
    assert json.loads((data / "updates" / "rolled_back.json").read_text())["version"] == "9.9.9"
    assert lth_boot.apply_pending(str(app)) is None and _ver(app) == "old"


def test_good_update_stays(tmp_path, monkeypatch):
    data, app = _install(tmp_path, monkeypatch)
    monkeypatch.setattr(lth_boot, "_alive", lambda pid: False)
    lth_boot.apply_pending(str(app))
    m = G.RunMarker(str(data))
    m.begin("9.9.9")
    m.settled()
    assert not (data / "updates" / "trial.json").exists()
    for _ in range(4):
        lth_boot.apply_pending(str(app))
    assert _ver(app) == "new"


def test_pid_check():
    assert lth_boot._alive(os.getpid())
    p = subprocess.Popen([sys.executable, "-c", ""])
    p.wait()
    assert not lth_boot._alive(p.pid)


# ---------------------------------------------------------------- kūrimas
def test_every_package_is_pinned_with_a_hash():
    import re
    for f, n in (("requirements-app.txt", 4), ("requirements-web.txt", 2), ("requirements-test.txt", 11)):
        txt = open(os.path.join(ROOT, "packaging", f), encoding="utf-8").read()
        blocks = [b for b in re.split(r"\n(?=\S)", txt) if not b.startswith("#")]
        assert len(blocks) == n
        assert all(re.match(r"[\w-]+==[\d.]+", b) and "--hash=sha256:" in b for b in blocks)
    for f in os.listdir(os.path.join(ROOT, ".github", "workflows")):
        txt = open(os.path.join(ROOT, ".github", "workflows", f), encoding="utf-8").read()
        uses = re.findall(r"uses: (\S+)", txt)
        assert uses and all(u.startswith("./") or re.fullmatch(r"[\w/-]+@[0-9a-f]{40}", u) for u in uses), (f, uses)


# ---------------------------------------------------------------- tikras Windows
@windows
def test_real_resource_numbers():
    r = win32.resources()
    assert 20 < r["mem_mb"] < 4000 and r["handles"] > 20 and r["user"] >= 0
    assert win32.commit_free_mb() > 100
    assert abs(win32.boot_id() - win32.boot_id()) <= 1
    cpu, ram = win32.ProcStats().sample()
    assert abs(ram - r["mem_mb"]) < 200


@windows
def test_real_gdi_count_grows_and_falls(qapp):
    import ctypes
    gdi = ctypes.WinDLL("gdi32")
    gdi.CreateSolidBrush.restype = ctypes.c_void_p
    before = win32.resources()["gdi"]
    brushes = [gdi.CreateSolidBrush(i) for i in range(1, 201)]
    assert win32.resources()["gdi"] >= before + 190
    for b in brushes:
        gdi.DeleteObject(ctypes.c_void_p(b))
    assert win32.resources()["gdi"] <= before + 10


@windows
def test_real_priorities():
    r = _script("""
        import threading
        from lth_overlays import win32 as w
        assert w.set_low_priority(True) and w._kx.GetPriorityClass(w._kx.GetCurrentProcess()) == 0x4000
        out = []
        def run():
            out.append((w.raise_reader_thread(), w._kx.GetThreadPriority(w._kx.GetCurrentThread())))
        t = threading.Thread(target=run); t.start(); t.join()
        assert out == [(True, 2)], out
        assert w._kx.GetThreadPriority(w._kx.GetCurrentThread()) == 0  # kitos gijos nepakeistos
        assert w.set_low_priority(False) and w._kx.GetPriorityClass(w._kx.GetCurrentProcess()) == 0x20
        print("ok")
    """)
    assert r.stdout.strip() == "ok", r.stderr


@windows
def test_real_memory_limit_is_only_for_us():
    r = _script("""
        import subprocess, sys
        from lth_overlays import win32 as w
        assert w.limit_own_memory(600) and w.limit_own_memory(600)
        blocks = []
        try:
            for _ in range(40):
                blocks.append(bytearray(50 * 1048576))
            print("no limit")
        except MemoryError:
            print("limit", len(blocks) * 50, round(w.resources()["mem_mb"]))
        blocks.clear()
        code = "b = bytearray(900 * 1048576); print('child ok')"  # vaikas (OBS, WebEngine) - be mūsų ribos
        print(subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip())
        x = bytearray(100 * 1048576)  # atlaisvinus - vėl galima dirbti
        print("alive")
    """)
    out = r.stdout.split("\n")
    assert out[0].startswith("limit") and out[1:3] == ["child ok", "alive"], (r.stdout, r.stderr)
    assert 400 <= int(out[0].split()[1]) <= 600


@windows
def test_real_single_instance_mutex():
    name = f"Local\\LTHTest{os.getpid()}"
    h = win32.single_instance(name)
    assert h and win32.single_instance(name) is None
    win32._kx.CloseHandle(h)
    h2 = win32.single_instance(name)
    assert h2
    win32._kx.CloseHandle(h2)


@windows
def test_real_overlay_window_style(qapp):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QWidget
    if QGuiApplication.platformName() != "windows":
        pytest.skip("reikia tikros Windows Qt platformos")
    w = QWidget(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
    w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    w.resize(50, 50)
    w.show()
    win32.make_overlay(w)

    def style():
        return win32._GetLong(int(w.winId()), win32.GWL_EXSTYLE)
    need = win32.WS_EX_NOACTIVATE | win32.WS_EX_TOOLWINDOW | win32.WS_EX_TOPMOST | win32.WS_EX_LAYERED
    assert style() & need == need and style() & win32.WS_EX_TRANSPARENT
    win32.set_click_through(w, False)
    assert style() & need == need and not style() & win32.WS_EX_TRANSPARENT
    win32.set_click_through(w, True)
    assert style() & win32.WS_EX_TRANSPARENT  # pelė vėl eina kiaurai
    w.close()
