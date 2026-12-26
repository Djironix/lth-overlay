"""Supakuotos programos bandymas tikrame Windows'e (CI: .github/workflows/ci.yml).

    python tools/smoke_windows.py <LTH-Overlays-x-win64.zip> <LTH-Overlays-x-update.zip> [--out smoke] [--seconds 60]

Išskleidžia paketą į kelią su tarpais ir ne ASCII raidėmis, paleidžia „LTH Overlays.exe --demo“ su visais valdikliais
ir OBS serveriu, matuoja atmintį / rankenas / GDI, atidaro Studio ir nulaužia jos procesą, tikrina tvarkingą
uždarymą, lūžių sargą, atnaujinimą ir jo atšaukimą. Rezultatai: <out>/report.json, žurnalai, ekrano nuotraukos.
Keičia tik savo laikinus aplankus (APPDATA nukreipiamas į juos).
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lth_overlays import win32  # noqa: E402  (be Qt)

PORT = 8399
SOFT_MEM_MB = 900.0  # guard.LIMITS["mem_mb"][0]
# paleidžiama su paketo python.exe: ta pati programa, tik po paleidimo atidaroma Studio
DRIVER = """
import sys
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QTimer
from lth_overlays import app as A
start = A.OverlayApp.start
def patched(self, *a, **k):
    start(self, *a, **k)
    def studio():
        self.open_control_center()
        self.control.go("stream")
        self.control._pages["stream"].set_mode("studio")
    QTimer.singleShot(4000, studio)
A.OverlayApp.start = patched
sys.exit(A.main(["--demo"]))
"""


class Smoke:
    def __init__(self, a):
        self.a = a
        self.out = os.path.abspath(a.out)
        os.makedirs(self.out, exist_ok=True)
        base = os.path.join(tempfile.mkdtemp(prefix="lth "), "Žąsis ir ąžuolas (naujas)")
        self.appdata = os.path.join(base, "App Data č")
        self.cfg = os.path.join(self.appdata, "LTH Overlays")
        os.makedirs(self.cfg)
        with zipfile.ZipFile(a.package) as z:
            z.extractall(base)
        self.dir = os.path.join(base, "LTH Overlays")
        self.app = os.path.join(self.dir, "app")
        self.exe = os.path.join(self.dir, "LTH Overlays.exe")
        self.py = os.path.join(self.dir, "python", "python.exe")
        self.env = dict(os.environ, APPDATA=self.appdata)
        self.report = {}
        self.failed = []

    def check(self, name, ok, info=""):
        print(("ok    " if ok else "FAIL  ") + name, info, flush=True)
        self.report[name] = {"ok": bool(ok), "info": str(info)}
        if not ok:
            self.failed.append(name)
        return ok

    # ---- procesai ----
    def pids(self) -> list:
        return [p for p, root in win32.lth_processes() if os.path.normcase(root) == os.path.normcase(self.dir)]

    def wait(self, cond, timeout, step=0.25):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            v = cond()
            if v:
                return v
            time.sleep(step)
        return cond()

    def launch(self, *args) -> int | None:
        subprocess.Popen([self.exe, *args], env=self.env, cwd=tempfile.gettempdir())
        got = self.wait(self.pids, 20)
        return got[0] if got else None

    def quit(self, pid, timeout=12.0) -> float | None:
        """Tvarkingas uždarymas (kaip daro naujesnė kopija). Sekundės arba None."""
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            win32.request_quit(pid)
            if self.wait(lambda: pid not in self.pids(), 1.0):
                return time.monotonic() - t0
        return None

    def kill(self, pid):
        win32.end_process(pid)
        self.wait(lambda: pid not in self.pids(), 5)

    def server(self) -> bool:
        try:
            return urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=2).status == 200
        except OSError:
            return False

    def json(self, name) -> dict:
        try:
            with open(os.path.join(self.cfg, name), encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def text(self, name) -> str:
        try:
            with open(os.path.join(self.cfg, name), encoding="utf-8", errors="replace") as fh:
                return fh.read()
        except OSError:
            return ""

    def usage(self, h) -> dict:
        n = ctypes.c_ulong(0)
        win32._kx.GetProcessHandleCount(h, ctypes.byref(n))
        t = [ctypes.c_ulonglong() for _ in range(4)]
        ctypes.windll.kernel32.GetProcessTimes(ctypes.c_void_p(h), *[ctypes.byref(x) for x in t])
        return {"mem_mb": round(win32._private_mb(h), 1), "handles": n.value,
                "gdi": win32._ux.GetGuiResources(h, 0), "user": win32._ux.GetGuiResources(h, 1),
                "cpu_s": round((t[2].value + t[3].value) / 1e7, 2)}

    def screenshot(self, name):
        path = os.path.join(self.out, name + ".png")
        ps = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
              "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen;"
              "$i=New-Object System.Drawing.Bitmap $b.Width,$b.Height;"
              "$g=[System.Drawing.Graphics]::FromImage($i);$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size);"
              f"$i.Save('{path}')")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], timeout=60, capture_output=True)

    # ---- bandymai ----
    def write_config(self):
        code = ("import sys, json; sys.path.insert(0, sys.argv[1]);"
                "from lth_overlays.registry import WIDGETS; print(json.dumps([w.name for w in WIDGETS]))")
        r = subprocess.run([self.py, "-E", "-s", "-c", code, self.app], capture_output=True, text=True, env=self.env)
        self.widgets = json.loads(r.stdout or "[]")
        self.check("packaged Python imports the app", len(self.widgets) > 15, r.stderr[-500:])
        on = {n: {"visible": True} for n in self.widgets}
        cfg = {"version": 10, "onboarding_done": True, "obs": {"enabled": True, "port": PORT, "fps": 30},
               "profiles": {k: {"name": k, "widgets": on} for k in ("race", "qualify", "practice")}}
        with open(os.path.join(self.cfg, "config.json"), "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)

    def load(self, stop):
        """Kaip OBS: visų valdiklių kadrai ~15 kartų per sekundę."""
        def one(name):
            seq = "-1"
            while not stop.is_set():
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/f/{name}.png?have={seq}&demo=1",
                                                timeout=5) as r:
                        seq = r.headers.get("X-Seq") or seq
                        self.frames += r.status == 200
                        r.read()
                except OSError:
                    time.sleep(0.5)
                stop.wait(0.06)
        self.frames = 0
        for n in self.widgets:
            threading.Thread(target=one, args=(n,), daemon=True).start()

    def screen_changed(self) -> float:
        """Kokia ekrano dalis pasikeitė nuo „before“ nuotraukos, % (overlay'ai tikrai nupiešti ekrane)."""
        code = ("import sys, numpy as np; from PySide6.QtGui import QImage\n"
                "def px(p):\n"
                "    i = QImage(p).convertToFormat(QImage.Format.Format_RGB32)\n"
                "    return np.frombuffer(i.constBits(), np.uint8).reshape(i.height(), i.bytesPerLine())\n"
                "a, b = px(sys.argv[1]), px(sys.argv[2])\n"
                "print((np.abs(a.astype(int) - b) > 24).reshape(a.shape[0], -1, 4).any(axis=2).mean() * 100)")
        r = subprocess.run([self.py, "-E", "-s", "-c", code, *[os.path.join(self.out, n + ".png")
                                                             for n in ("before", "overlays")]],
                           capture_output=True, text=True)
        try:
            return float(r.stdout)
        except ValueError:
            print(r.stderr[-800:])
            return -1.0

    def run_normal(self):
        self.screenshot("before")
        t0 = time.monotonic()
        pid = self.launch("--demo", "--autostart")  # be Control Center: ekrane tik overlay'ai
        if not self.check("starts from a path with spaces and non-ASCII letters", pid, pid):
            return
        self.check("OBS server answers", self.wait(self.server, 40), f"{time.monotonic() - t0:.1f} s after start")
        h = win32._kx.OpenProcess(0x0400, False, pid)
        stop, rows = threading.Event(), []
        self.load(stop)
        for i in range(self.a.seconds // 2):
            time.sleep(2)
            if pid not in self.pids():
                break
            rows.append(self.usage(h))
            if i == 6:
                self.screenshot("overlays")
        stop.set()
        win32._kx.CloseHandle(h)
        self.report["samples"] = rows
        self.check("keeps running", pid in self.pids() and len(self.pids()) == 1, self.pids())
        if len(rows) > 12:
            warm, last = rows[len(rows) // 2], rows[-1]
            peak = {k: max(r[k] for r in rows) for k in ("mem_mb", "handles", "gdi", "user")}
            cpu = (last["cpu_s"] - warm["cpu_s"]) / (2 * (len(rows) - 1 - len(rows) // 2)) * 100
            self.report["peak"] = dict(peak, cpu_percent_of_one_core=round(cpu, 1), obs_frames=self.frames)
            self.check("memory is far below the guard's soft limit", peak["mem_mb"] < SOFT_MEM_MB / 2, peak)
            self.check("memory does not grow", last["mem_mb"] - warm["mem_mb"] < 60, (warm, last))
            self.check("handles and GDI objects do not grow", last["handles"] - warm["handles"] < 150
                       and last["gdi"] - warm["gdi"] < 100 and last["user"] - warm["user"] < 100, (warm, last))
            self.check("OBS frames arrive", self.frames > 50, self.frames)
        self.wait(lambda: self.json("run.json").get("stable"), 30)
        self.check("the run is marked as stable after a minute", self.json("run.json").get("stable"))
        t = self.quit(pid)
        self.check("closes on request", t is not None and t < 8, t)
        self.check("the run is marked as closed", self.json("run.json").get("state") == "ended", self.json("run.json"))
        part = self.screen_changed()
        self.check("overlays are drawn on the screen", part > 5, f"{part:.0f}% of the screen changed")
        self.check("no errors in ui.log", not self.text("ui.log"), self.text("ui.log")[-1500:])
        self.check("engine works", "ERROR" not in self.text("engine.log"), self.text("engine.log")[-800:])

    def web_pids(self, renderer=False) -> list:
        q = "Get-CimInstance Win32_Process -Filter \"Name='QtWebEngineProcess.exe'\" | % { \"$($_.ProcessId) $($_.CommandLine)\" }"
        r = subprocess.run(["powershell", "-NoProfile", "-Command", q], capture_output=True, text=True, timeout=60)
        rows = [ln for ln in r.stdout.splitlines() if ln.strip()]
        return [int(ln.split()[0]) for ln in rows if not renderer or "--type=renderer" in ln]

    def crash_renderers(self):
        for pid in self.web_pids(True):  # taskkill /F baigia kodu 1 - kaip lūžis (kodas 0 būtų tvarkinga pabaiga)
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)

    def run_studio(self):
        drv = os.path.join(self.out, "driver.py")
        with open(drv, "w", encoding="utf-8") as fh:
            fh.write(DRIVER)
        log = open(os.path.join(self.out, "studio-output.txt"), "w", encoding="utf-8")
        p = subprocess.Popen([self.py, "-E", "-s", "-X", "utf8", drv, self.app], env=self.env, stdout=log, stderr=log)
        ren = self.wait(lambda: self.web_pids(True), 60, 2)
        if self.check("Studio opens", ren, ren):
            time.sleep(15)
            self.screenshot("studio")
            total = sum(win32._private_mb(h) for h in
                        [win32._kx.OpenProcess(0x1000, False, x) for x in self.web_pids()] if h)
            self.report["studio_processes_mb"] = round(total)
            self.check("Studio processes use a normal amount of memory", 20 < total < 1500, f"{total:.0f} MB")
            self.crash_renderers()
            again = self.wait(lambda: self.web_pids(True), 25, 2)
            self.check("Studio page comes back once after a crash", again and p.poll() is None, again)
            time.sleep(3)
            self.crash_renderers()
            time.sleep(8)
            self.check("after the second crash Studio stays closed, the app runs",
                       not self.web_pids(True) and p.poll() is None, self.web_pids(True))
            self.check("Studio starts without the graphics card next time", self.json("run.json").get("soft_studio"))
        win32.request_quit(p.pid)
        try:
            p.wait(15)
        except subprocess.TimeoutExpired:
            p.kill()
        self.check("closes with Studio used", p.returncode == 0, p.returncode)
        self.check("no Studio processes are left", self.wait(lambda: not self.web_pids(), 15, 2), self.web_pids())

    def run_crash_loop(self):
        for _ in range(3):
            pid = self.launch("--demo", "--autostart")
            self.wait(lambda: self.json("run.json").get("pid") == pid, 20)
            time.sleep(1)
            self.kill(pid)
        self.launch("--demo", "--autostart")
        gone = self.wait(lambda: not self.pids(), 20)
        self.check("after three crashes it does not start with Windows again", gone and
                   "not starting with Windows" in self.text("guard.log"), self.text("guard.log")[-600:])
        for pid in self.pids():
            self.kill(pid)
        os.remove(os.path.join(self.cfg, "run.json"))

    def make_update(self, version, app_code=None):
        upd = os.path.join(self.cfg, "updates")
        os.makedirs(upd, exist_ok=True)
        path = os.path.join(upd, f"LTH-Overlays-{version}-update.zip")
        with zipfile.ZipFile(self.a.update) as src, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as dst:
            for i in src.infolist():
                data = src.read(i)
                if i.filename == "app/lth_timing/__init__.py":
                    old = data.decode("utf-8")
                    ver = old.split('VERSION = "')[1].split('"')[0]
                    data = old.replace(f'"{ver}"', f'"{version}"').encode("utf-8")
                elif i.filename == "app/lth_overlays/app.py" and app_code:
                    data = app_code.encode("utf-8")
                dst.writestr(i.filename, data)
        with open(path, "rb") as fh:
            sha = hashlib.sha256(fh.read()).hexdigest()
        with open(os.path.join(upd, "pending.json"), "w", encoding="utf-8") as fh:
            json.dump({"zip": path, "sha256": sha, "version": version}, fh)

    def version(self) -> str:
        with open(os.path.join(self.app, "lth_timing", "__init__.py"), encoding="utf-8") as fh:
            return fh.read().split('VERSION = "')[1].split('"')[0]

    def run_update(self):
        first = self.version()
        self.make_update("9.9.1")
        pid = self.launch("--demo")
        ok = self.wait(lambda: self.json("instance.json").get("version") == "9.9.1", 40)
        self.check("update is applied and starts", ok and self.version() == "9.9.1", self.text("updates/update.log"))
        self.check("the previous version is kept", os.path.isdir(os.path.join(self.app, "_prev", "lth_overlays")), first)
        self.check("the updated app closes", pid and self.quit(pid) is not None)
        self.check("a good update is kept", not self.json("updates/trial.json") and self.version() == "9.9.1")
        # versija, kuri net neįsikelia: run.py iškart grąžina ankstesnę
        self.make_update("9.9.2", "raise RuntimeError('broken')\n")
        pid = self.launch("--demo")
        self.wait(self.server, 40)
        self.check("an update that cannot be loaded is rolled back at once", self.version() == "9.9.1" and self.pids(),
                   self.text("updates/update.log"))
        if pid:
            self.quit(pid)
        # versija, kuri įsikelia, bet lūžta: grąžinama trečią kartą
        self.make_update("9.9.3", "import os, time\ndef main(argv=None):\n    time.sleep(1)\n    os._exit(3)\n")
        for _ in range(2):
            self.launch("--demo")
            self.wait(lambda: not self.pids(), 20)
        self.check("a crashing update is tried twice", self.version() == "9.9.3", self.version())
        pid = self.launch("--demo")
        self.wait(self.server, 40)
        self.check("then the previous version is back and runs", self.version() == "9.9.1" and self.pids(),
                   self.text("updates/update.log"))
        if pid:
            self.check("the restored app closes", self.quit(pid) is not None)

    def main(self) -> int:
        steps = (self.write_config, self.run_normal, self.run_studio, self.run_crash_loop, self.run_update)
        for step in steps:
            print(f"== {step.__name__}", flush=True)
            try:
                step()
            except Exception as e:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                self.check(step.__name__, False, repr(e))
            finally:
                for pid in self.pids():
                    self.kill(pid)
        shutil.copytree(self.cfg, os.path.join(self.out, "appdata"), dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("*.zip"))
        with open(os.path.join(self.out, "report.json"), "w", encoding="utf-8") as fh:
            json.dump(self.report, fh, indent=1, ensure_ascii=False)
        print("== guard.log\n" + self.text("guard.log") + "== crash.log\n" + self.text("crash.log")[-3000:])
        print("peak:", self.report.get("peak"), "| studio MB:", self.report.get("studio_processes_mb"))
        print("FAILED: " + ", ".join(self.failed) if self.failed else "all good")
        return 1 if self.failed else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("package")
    ap.add_argument("update")
    ap.add_argument("--out", default="smoke")
    ap.add_argument("--seconds", type=int, default=60)
    sys.exit(Smoke(ap.parse_args()).main())
