"""Kelios LTH Overlays kopijos: senas aplankas paleidžiamas su Windows, naujas - ranka."""
import os

import pytest

from lth_overlays import app as A
from lth_overlays import win32


def _install(root, version):
    (root / "python").mkdir(parents=True)
    (root / "python" / "pythonw.exe").write_bytes(b"")
    (root / "LTH Overlays.exe").write_bytes(b"")
    (root / "app" / "lth_timing").mkdir(parents=True)
    (root / "app" / "run.py").write_text("")
    (root / "app" / "lth_timing" / "__init__.py").write_text(f'"""x"""\nVERSION = "{version}"\n')
    return root


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    os.makedirs(A.app_dir(), exist_ok=True)
    me = _install(tmp_path / "new" / "LTH Overlays", A.VERSION)
    old = _install(tmp_path / "LTH-Overlays-0.4.0-win64" / "LTH Overlays", "0.4.0")
    monkeypatch.setattr(A, "own_root", lambda: str(me))
    return me, old


def test_parse_run_value_and_install_root(env):
    me, old = env
    assert win32.parse_run_value('"C:\\a b\\LTH Overlays.exe" --autostart') == "C:\\a b\\LTH Overlays.exe"
    assert win32.parse_run_value("C:\\x\\LTH Overlays.exe --autostart") == "C:\\x\\LTH Overlays.exe"
    assert win32.install_root(str(old / "python" / "pythonw.exe")) == str(old)
    assert win32.install_root(str(old / "python" / "python.exe")) is None  # Diagnostics - ne programa
    assert win32.install_root(str(old.parent / "python" / "pythonw.exe")) is None
    assert A.install_version(str(old)) == "0.4.0" and A.install_version(str(old.parent / "nope")) is None


def test_autostart_moves_from_old_copy(env, monkeypatch):
    me, old = env
    exe = str(me / "LTH Overlays.exe")
    calls = []
    monkeypatch.setattr(win32, "set_autostart", lambda on, e: calls.append((on, e)) or True)
    monkeypatch.setattr(win32, "autostart_target", lambda: str(old / "LTH Overlays.exe"))
    assert A.fix_autostart(exe) and calls == [(True, exe)]
    calls.clear()
    monkeypatch.setattr(win32, "autostart_target", lambda: str(old.parent / "deleted" / "LTH Overlays.exe"))
    assert A.fix_autostart(exe) and calls == [(True, exe)]  # senas aplankas ištrintas
    calls.clear()
    for target in (exe, None):  # jau į šią / išjungta
        monkeypatch.setattr(win32, "autostart_target", lambda t=target: t)
        assert not A.fix_autostart(exe)
    newer = _install(old.parent.parent / "newer" / "LTH Overlays", "99.0.0")
    monkeypatch.setattr(win32, "autostart_target", lambda: str(newer / "LTH Overlays.exe"))
    assert not A.fix_autostart(exe) and calls == []


def test_older_copy_is_closed(env, monkeypatch):
    me, old = env
    procs = {4242: str(old)}
    monkeypatch.setattr(win32, "lth_processes", lambda: list(procs.items()))
    ended, asked = [], []
    monkeypatch.setattr(win32, "end_process", lambda pid: ended.append(pid) or procs.pop(pid, None) is not None)
    monkeypatch.setattr(win32, "request_quit", lambda pid: asked.append(pid))
    monkeypatch.setattr(A.time, "sleep", lambda s: None)
    lock, closed = A.take_over(lambda: None if procs else "LOCK")
    assert lock == "LOCK" and ended == [4242] and asked == []  # 0.4.0 nemoka tvarkingai - uždaroma
    assert closed == [(4242, str(old), "0.4.0", False)]
    assert "0.4.0" in A.closed_message(closed) and str(old) in A.closed_message(closed)


def test_new_copies_quit_politely_or_stay(env, monkeypatch):
    me, old = env
    monkeypatch.setattr(A.time, "sleep", lambda s: None)
    procs = {77: str(old)}
    monkeypatch.setattr(win32, "lth_processes", lambda: list(procs.items()))
    monkeypatch.setattr(win32, "end_process", lambda pid: pytest.fail("should quit by itself"))
    monkeypatch.setattr(win32, "request_quit", lambda pid: procs.pop(pid))
    import json
    with open(os.path.join(A.app_dir(), A.INSTANCE_FILE), "w") as fh:
        json.dump({"pid": 77, "root": str(old), "version": "0.8.3"}, fh)
    monkeypatch.setattr(A, "VERSION", "0.8.4")
    lock, closed = A.take_over(lambda: None if procs else "LOCK")
    assert lock == "LOCK" and closed[0][2] == "0.8.3" and closed[0][3]
    # tokia pati ar naujesnė - neliečiam, tik parodom ją
    procs[77] = str(old)
    monkeypatch.setattr(A, "VERSION", "0.8.3")
    assert A.take_over(lambda: None) == (None, [])
    assert 77 in procs


def test_same_folder_old_code(env, monkeypatch):
    """Atnaujinimas pritaikytas, bet veikia dar senas procesas iš to paties aplanko."""
    me, old = env
    monkeypatch.setattr(A.time, "sleep", lambda s: None)
    procs = {9: str(me)}
    monkeypatch.setattr(win32, "lth_processes", lambda: list(procs.items()))
    monkeypatch.setattr(win32, "end_process", lambda pid: procs.pop(pid) and True)
    monkeypatch.setattr(win32, "request_quit", lambda pid: None)
    lock, closed = A.take_over(lambda: None if procs else "LOCK")
    assert lock == "LOCK" and A.closed_message(closed) == "Closed the previous version that was still running"


def test_instance_file(env):
    A.write_instance()
    d = A.read_instance()
    assert d["pid"] == os.getpid() and d["version"] == A.VERSION
