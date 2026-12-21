"""OBS paleidimas su --enable-media-stream (Windows): be jo naršyklės šaltinis negauna kameros.

obs64.exe ieškom registre (HKLM\\SOFTWARE\\OBS Studio, taip pat WOW6432Node) ir įprastuose Program Files
keliuose; nerastą žmogus parenka pats (išsaugoma stream_pkg.obs_exe). Jei OBS jau veikia - pasiūlom jį perkrauti:
close_obs() tvarkingai uždaro (taskkill be /F - kaip lango uždarymas), tada paleidžiam su FLAG.
Jokio shell, jokios konsolės, procesas atskirtas nuo programos.
"""
from __future__ import annotations

import os
import subprocess
import sys

EXE = "obs64.exe"
REG_KEYS = (r"SOFTWARE\OBS Studio", r"SOFTWARE\WOW6432Node\OBS Studio")
FLAG = "--enable-media-stream"
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


def supported() -> bool:
    return sys.platform == "win32"


def _read_reg(subkey: str):
    """HKLM\\<subkey> numatytoji reikšmė (OBS diegimo katalogas) arba None."""
    try:
        import winreg
    except ImportError:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey) as k:
            v, _ = winreg.QueryValueEx(k, "")
            return str(v) if v else None
    except OSError:
        return None


def candidates(env=None, read_reg=_read_reg) -> list:
    """Galimi obs64.exe keliai pagal eilę (registras, tada Program Files)."""
    env = os.environ if env is None else env
    out = []
    for key in REG_KEYS:
        d = read_reg(key)
        if d:
            out.append(os.path.join(d, "bin", "64bit", EXE))
    for var in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        d = env.get(var)
        if d:
            out.append(os.path.join(d, "obs-studio", "bin", "64bit", EXE))
    out.append(os.path.join("C:\\Program Files", "obs-studio", "bin", "64bit", EXE))
    seen, uniq = set(), []
    for p in out:
        k = os.path.normcase(p)
        if k not in seen:
            seen.add(k)
            uniq.append(p)
    return uniq


def is_obs_exe(path: str) -> bool:
    return bool(path) and os.path.basename(path).lower() == EXE


def find_obs(saved: str = "", env=None, read_reg=_read_reg, isfile=os.path.isfile) -> str:
    """Išsaugotas kelias (jei dar yra), kitaip pirmas rastas. "" - nerasta."""
    if is_obs_exe(saved) and isfile(saved):
        return saved
    for p in candidates(env, read_reg):
        if isfile(p):
            return p
    return ""


def _tasklist() -> str:
    root = os.environ.get("SystemRoot") or "C:\\Windows"
    return os.path.join(root, "System32", "tasklist.exe")


def obs_running(run=subprocess.run) -> bool:
    """Ar veikia obs64.exe (tasklist be konsolės lango). Nepavyko patikrinti - False."""
    try:
        r = run([_tasklist(), "/FI", f"IMAGENAME eq {EXE}", "/NH", "/FO", "CSV"], capture_output=True, text=True,
                timeout=10, creationflags=CREATE_NO_WINDOW, stdin=subprocess.DEVNULL)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return EXE in (r.stdout or "").lower()


def launch_args(exe: str) -> tuple:
    """-> (argumentai, darbo katalogas). OBS turi startuoti iš savo katalogo (kitaip neranda failų)."""
    return [exe, FLAG], os.path.dirname(exe)


def start_obs(exe: str, popen=subprocess.Popen):
    args, cwd = launch_args(exe)
    return popen(args, cwd=cwd, close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                 stderr=subprocess.DEVNULL, creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP)


def close_obs(run=subprocess.run) -> bool:
    """Tvarkingai uždaro OBS (kaip paspaudus X; transliuojant OBS pats paklaus). True - komanda išsiųsta."""
    root = os.environ.get("SystemRoot") or "C:\\Windows"
    try:
        r = run([os.path.join(root, "System32", "taskkill.exe"), "/IM", EXE], capture_output=True, text=True,
                timeout=10, creationflags=CREATE_NO_WINDOW, stdin=subprocess.DEVNULL)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def restart_obs(exe: str, wait_s: float = 20.0, run=subprocess.run, popen=subprocess.Popen, sleep=None) -> str:
    """Uždaro OBS ir paleidžia su kameros leidimu. Grąžina "" arba klaidos tekstą (darbo gijai)."""
    import time
    sleep = sleep or time.sleep
    if obs_running(run) and not close_obs(run):
        return "Could not close OBS"
    t = 0.0
    while obs_running(run):
        if t >= wait_s:
            return "OBS didn't close. Close it yourself, then press Start OBS"
        sleep(0.5)
        t += 0.5
    sleep(1.0)  # OBS baigia rašyti nustatymus
    try:
        start_obs(exe, popen)
    except OSError as e:
        return f"Could not start OBS ({e.strerror or e})"
    return ""
