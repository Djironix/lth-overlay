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
import http.client
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lth_overlays import win32  # noqa: E402  (be Qt)

PORT = 8399
SOFT_MEM_MB = 900.0  # guard.LIMITS["mem_mb"][0]
# paleidžiama su paketo python.exe: ta pati programa, tik po paleidimo atidaroma Studio
DRIVER = """
import http.server, json, os, sys
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QTimer
from lth_overlays import app as A
start = A.OverlayApp.start
respond = http.server.BaseHTTPRequestHandler.send_response
def logged(self, code, message=None):
    if code >= 400:
        print("HTTP", code, self.command, self.path.split("k=")[0], {k: v for k, v in self.headers.items()
              if k.startswith("Sec-") or k in ("Host", "Origin")}, flush=True)
    respond(self, code, message)
http.server.BaseHTTPRequestHandler.send_response = logged
def look(view):  # kas dabar Studio puslapyje
    def save(text):
        with open(sys.argv[2] + ".tmp", "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"url": view.url().toString().split("k=")[0], "title": view.title(), "page": text}))
        os.replace(sys.argv[2] + ".tmp", sys.argv[2])
    view.page().runJavaScript("JSON.stringify([document.readyState, document.querySelectorAll('*').length, "
                              "!!document.getElementById('pv'), (document.body||{}).innerText||''])", 0, save)
def patched(self, *a, **k):
    start(self, *a, **k)
    def studio():
        self.open_control_center()
        self.control.go("stream")
        self.control._pages["stream"].set_mode("studio")
    QTimer.singleShot(4000, studio)
    def tick():
        view = self.control and self.control._pages["stream"].view
        print("view", bool(view), "server", self.obs.running(), self.obs.error, flush=True)
        if view:
            look(view)
    self._look = QTimer(self)
    self._look.timeout.connect(tick)
    self._look.start(3000)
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

    def windows(self, pid) -> list:
        """Matomi proceso langai: [(plotis, aukštis, išplėstinis stilius)]."""
        u32, out = ctypes.WinDLL("user32"), []
        kind = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

        def one(h, _):
            owner, r = ctypes.c_ulong(0), (ctypes.c_long * 4)()
            u32.GetWindowThreadProcessId(ctypes.c_void_p(h), ctypes.byref(owner))
            if owner.value == pid and u32.IsWindowVisible(ctypes.c_void_p(h)):
                u32.GetWindowRect(ctypes.c_void_p(h), r)
                out.append((r[2] - r[0], r[3] - r[1], win32._GetLong(h, win32.GWL_EXSTYLE)))
            return 1
        u32.EnumWindows(kind(one), None)
        return out

    def screenshot(self, name) -> bytes:
        """Ekranas kartu su permatomais langais (CAPTUREBLT) -> <name>.png ir BGRX baitai."""
        u32, gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        P = ctypes.c_void_p
        for f in (u32.GetDC, gdi.CreateCompatibleDC, gdi.CreateCompatibleBitmap, gdi.SelectObject):
            f.restype = P
        w, h = u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)
        scr = u32.GetDC(None)
        mem = gdi.CreateCompatibleDC(P(scr))
        bmp = gdi.CreateCompatibleBitmap(P(scr), w, h)
        old = gdi.SelectObject(P(mem), P(bmp))
        ok = gdi.BitBlt(P(mem), 0, 0, w, h, P(scr), 0, 0, 0x00CC0020 | 0x40000000)  # SRCCOPY | CAPTUREBLT
        gdi.SelectObject(P(mem), P(old))
        head = struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        info, buf = ctypes.create_string_buffer(head + b"\0" * 16), ctypes.create_string_buffer(w * h * 4)
        gdi.GetDIBits(P(scr), P(bmp), 0, h, buf, info, 0)
        gdi.DeleteObject(P(bmp))
        gdi.DeleteDC(P(mem))
        u32.ReleaseDC(None, P(scr))
        raw = buf.raw
        px = list(zip(raw[2::4 * 97], raw[1::4 * 97], raw[0::4 * 97]))
        from collections import Counter
        print(f"SHOT {name}: {w}x{h} ok={ok} colours={len(set(px))} top={Counter(px).most_common(4)}", flush=True)
        rgb = bytearray(w * h * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = raw[2::4], raw[1::4], raw[0::4]

        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        rows = b"".join(b"\0" + rgb[y * w * 3:(y + 1) * w * 3] for y in range(h))
        with open(os.path.join(self.out, name + ".png"), "wb") as fh:
            fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
        return raw

    def control(self, name):
        import tkinter
        for alpha in (1.0, 0.9):
            r = tkinter.Tk()
            r.overrideredirect(True)
            r.geometry("300x300+100+100")
            r.configure(bg="#ff00ff")
            r.attributes("-topmost", True)
            if alpha < 1:
                r.attributes("-alpha", alpha)
            r.update()
            time.sleep(0.7)
            r.update()
            raw = self.screenshot(f"{name}-control-{alpha}")
            w = ctypes.windll.user32.GetSystemMetrics(0)
            i = (250 * w + 250) * 4
            print("CONTROL", name, alpha, list(raw[i:i + 3]), flush=True)
            r.destroy()
        cs = subprocess.run(["powershell", "-NoProfile", "-Command",
                             "Get-Process | ? {$_.MainWindowHandle -ne 0} | % { \"$($_.Name) [$($_.MainWindowTitle)]\" }"],
                            capture_output=True, text=True, errors="replace").stdout.split("\n")
        print("WINDOWS", name, cs, "foreground", ctypes.windll.user32.GetForegroundWindow(), flush=True)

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
        def one(name):  # kaip naršyklė: vienas ryšys daugeliui užklausų
            seq, con = "-1", http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
            while not stop.is_set():
                try:
                    con.request("GET", f"/f/{name}.png?have={seq}&demo=1")
                    r = con.getresponse()
                    r.read()
                    seq = r.headers.get("X-Seq") or seq
                    self.frames += r.status == 200
                except (OSError, http.client.HTTPException):
                    con.close()
                    time.sleep(0.5)
                stop.wait(0.06)
            con.close()
        self.frames = 0
        for n in self.widgets:
            threading.Thread(target=one, args=(n,), daemon=True).start()

    def run_normal(self):
        self.control("start")
        before = self.screenshot("before")
        t0 = time.monotonic()
        pid = self.launch("--demo", "--autostart")  # be Control Center: ekrane tik overlay'ai
        if not self.check("starts from a path with spaces and non-ASCII letters", pid, pid):
            return
        self.check("OBS server answers", self.wait(self.server, 40), f"{time.monotonic() - t0:.1f} s after start")
        h = win32._kx.OpenProcess(0x0400, False, pid)
        stop, rows, shot = threading.Event(), [], False
        self.load(stop)
        for i in range(self.a.seconds // 2):
            time.sleep(2)
            if pid not in self.pids():
                break
            rows.append(self.usage(h))
            if i >= 4 and not shot and (i > 25 or len(self.windows(pid)) > 10):
                shot = True
                time.sleep(3)  # langai jau rodomi - spėja nusipiešti
                now = self.screenshot("overlays")
                part = sum(abs(a - b) > 24 for a, b in zip(before[1::16], now[1::16])) / len(now[1::16]) * 100
                self.check("overlays are drawn on the screen", part > 5, f"{part:.2f}% of the screen changed")
                for k in range(3):
                    time.sleep(4)
                    now = self.screenshot(f"again{k}")
                    print("AGAIN", k, sum(abs(a - b) > 24 for a, b in zip(before[1::16], now[1::16])) / len(now[1::16]) * 100)
                self.control("later")
                wins = [w for w in self.windows(pid) if w[0] > 20 and w[1] > 10]
                need = win32.WS_EX_TOPMOST | win32.WS_EX_LAYERED | win32.WS_EX_NOACTIVATE
                blocking = [w for w in wins if not w[2] & win32.WS_EX_TRANSPARENT]
                self.check("overlay windows are shown on top", len(wins) > 10 and all(w[2] & need == need
                                                                                     for w in wins), len(wins))
                # tik vaizdas: pelė eina kiaurai (išskyrus valdiklius su mygtukais - INTERACTIVE)
                self.check("the mouse goes through the overlays", len(blocking) <= 2, blocking)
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
            # uždaryti ryšiai Windows'e dar ~2 min. laiko prievadus: jų iš viso ~16 000 visam kompiuteriui
            busy = subprocess.run(["netstat", "-n", "-p", "tcp"], capture_output=True, text=True, errors="replace")
            old = sum(f":{PORT}" in ln and "TIME_WAIT" in ln for ln in busy.stdout.splitlines())
            self.report["time_wait"] = old
            self.check("OBS frames don't use up the PC's network ports", old < 300, old)
        self.wait(lambda: self.json("run.json").get("stable"), 30)
        self.check("the run is marked as stable after a minute", self.json("run.json").get("stable"))
        t = self.quit(pid)
        self.check("closes on request", t is not None and t < 8, t)
        self.check("the run is marked as closed", self.json("run.json").get("state") == "ended", self.json("run.json"))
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
        seen = os.path.join(self.out, "studio-page.json")
        p = subprocess.Popen([self.py, "-E", "-s", "-X", "utf8", drv, self.app, seen], env=self.env, stdout=log,
                             stderr=log)
        ren = self.wait(lambda: self.web_pids(True), 60, 2)
        if self.check("Studio opens", ren, ren):
            time.sleep(15)
            self.screenshot("studio")
            total = sum(win32._private_mb(h) for h in
                        [win32._kx.OpenProcess(0x1000, False, x) for x in self.web_pids()] if h)
            self.report["studio_processes_mb"] = round(total)
            self.check("Studio processes use a normal amount of memory", total < 1500, f"{total:.0f} MB")
            try:
                with open(seen, encoding="utf-8") as fh:
                    page = json.load(fh)
                state, nodes, pv, text = json.loads(page["page"])
            except (OSError, ValueError, KeyError, TypeError) as e:
                page, state, nodes, pv, text = repr(e), "", 0, False, ""
            with open(log.name, encoding="utf-8", errors="replace") as fh:
                out = fh.read()[-3000:]
            self.check("the Studio page is loaded", state == "complete" and nodes > 200 and pv and "BRB" in text,
                       (page, out))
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
        steps = (self.write_config, self.run_normal)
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
