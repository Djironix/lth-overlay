"""Atnaujinimai per GitHub Releases.

- Tikrina https://api.github.com/repos/<repo>/releases/latest paleidus programą ir kas 6 val.
  (tik kai nevažiuoji - trasoje nieko netikrina ir nesiunčia).
- Radus naujesnę versiją - pranešimas Control Center'yje. Parsiunčiama tik paspaudus „Update & restart“:
  LTH-Overlays-<v>-update.zip + .sha256, patikrinama SHA-256, o pritaikoma kitą kartą paleidžiant (lth_boot.py).
- Microsoft Store versija atsinaujina per Store - ten tikrinimas išjungtas.
Tinklo darbas - atskiroje gijoje; UI gauna rezultatą per QTimer (be Qt objektų kitose gijose).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

from lth_timing import VERSION

from .config import app_dir

CHECK_EVERY_S = 2 * 3600
FIRST_CHECK_S = 25
OFFLINE_TICKS = 5  # tiek sekundžių iš eilės be iRacing, kad atidėtas atnaujinimas būtų įdiegtas


def parse_version(v: str) -> tuple:
    nums = re.findall(r"\d+", v or "")
    return tuple(int(x) for x in nums[:3]) + (0,) * (3 - len(nums[:3]))


def repo() -> str:
    try:
        with open(os.path.join(os.path.dirname(__file__), "data", "update.json"), encoding="utf-8") as fh:
            r = str(json.load(fh).get("repo") or "").strip().strip("/")
        return r if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", r) else ""
    except (OSError, ValueError):
        return ""


def runtime_id() -> str:
    """Python + Qt rinkinio žymė iš runtime.txt (šalia LTH Overlays.exe). Kūrimo aplinkoje - tuščia."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        with open(os.path.join(root, "runtime.txt"), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def _get(url: str, timeout: float = 15.0):
    req = urllib.request.Request(url, headers={"User-Agent": f"LTH-Overlays/{VERSION}",
                                               "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 - tik https://api.github.com / github.com


def check_release(rep: str) -> dict | None:
    """Naujausias išleidimas: {version, notes, page, zip_url, sha_url, runtime, full_url} arba None."""
    with _get(f"https://api.github.com/repos/{rep}/releases/latest") as r:
        data = json.loads(r.read().decode("utf-8"))
    ver = str(data.get("tag_name") or "").lstrip("vV")
    assets = {a.get("name", ""): a.get("browser_download_url", "") for a in data.get("assets") or []}
    zip_name = f"LTH-Overlays-{ver}-update.zip"
    body = str(data.get("body") or "")
    # runtime-base: nuo 0.8.2 (WebEngine - atskiras priedas); runtime: - senesni išleidimai
    m = re.search(r"runtime-base:[ \t]*([A-Za-z0-9_.-]+)", body) or re.search(r"runtime:[ \t]*([A-Za-z0-9_.-]+)", body)
    web = f"LTH-Overlays-webengine-{base_runtime(runtime_id())}.zip"
    return {"version": ver, "notes": body.strip(), "page": data.get("html_url") or f"https://github.com/{rep}/releases",
            "zip_url": assets.get(zip_name), "sha_url": assets.get(zip_name + ".sha256"),
            "full_url": assets.get(f"LTH-Overlays-{ver}-win64.zip"), "runtime": m.group(1) if m else "",
            "web_url": assets.get(web), "web_sha_url": assets.get(web + ".sha256"),
            "web_size": next((int(a.get("size") or 0) for a in data.get("assets") or [] if a.get("name") == web), 0)}


def base_runtime(rid: str) -> str:
    """0.8.1 pilni paketai turėjo -web žymę; Qt WebEngine dabar - atskiras priedas, todėl ji nesvarbi."""
    return rid[:-4] if rid.endswith("-web") else rid


def _fetch_verified(url: str, sha_url: str, path: str, progress) -> str:
    """Parsiunčia failą ir patikrina SHA-256 (iš .sha256 failo). Grąžina sha."""
    with _get(sha_url) as r:
        sha = r.read().decode("utf-8", "replace").split()[0].strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ValueError("bad checksum file")
    h = hashlib.sha256()
    with _get(url, timeout=60) as r, open(path + ".part", "wb") as out:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            out.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if total:
                progress(done / total)
    if h.hexdigest() != sha:
        os.remove(path + ".part")
        raise ValueError("the download is damaged (checksum mismatch)")
    os.replace(path + ".part", path)
    return sha


def _write_pending(folder: str, extra: dict):
    """pending.json papildomas (programos atnaujinimas ir Studio variklis gali laukti kartu)."""
    path = os.path.join(folder, "pending.json")
    data = {}
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    data.update(extra)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)


class Updater:
    """Valdo tikrinimą / parsiuntimą. Būsena: idle, checking, available, downloading, ready, error."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.repo = repo()
        self._announced = None  # versija, apie kurią jau pranešta
        self.state = "idle"
        self.info = None
        self.error = ""
        self.progress = 0.0
        self.last_check = 0.0
        self._result = None  # iš gijos: ("check"|"download", ok, duomenys)
        self._thread = None
        self._started = time.monotonic()
        self.engine_state = "idle"  # Studio variklis: idle, downloading, ready, error
        self.engine_progress = 0.0
        self.engine_error = ""
        self._eresult = None
        self.waiting = False  # parsiųsta, bet vartotojas važiuoja - paleidžiama iš naujo vėliau
        self._offline_n = 0

    # ---- ar galima ----
    def enabled(self) -> bool:
        from . import win32
        if not self.repo or win32.is_packaged():
            return False
        return bool((self.ctx.config.data.get("updates") or {}).get("auto", True))

    def _driving(self) -> bool:
        snap = self.ctx.engine.latest
        return bool(snap.connected and snap.on_track and not snap.replay)

    # ---- kviečiama iš UI laikmačio (~1 s) ----
    def tick(self):
        if self._eresult is not None:
            kind, ok, data = self._eresult
            self._eresult = None
            self._finish(kind, ok, data)
        if self._result is not None:
            kind, ok, data = self._result
            self._result = None
            self._finish(kind, ok, data)
        if self.waiting:  # tarp sesijų nestabdom: dingtų stint, boksų ir tarpų istorija
            self._offline_n = 0 if self.ctx.engine.latest.connected else self._offline_n + 1
            if self._offline_n >= OFFLINE_TICKS:
                self.restart()
                return
        if self._thread is not None and self._thread.is_alive():
            return
        if not self.enabled() or self.state in ("downloading", "ready"):
            return
        now = time.monotonic()
        due = (now - self._started > FIRST_CHECK_S and not self.last_check) or \
              (self.last_check and now - self.last_check > CHECK_EVERY_S)
        if due and not self._driving():
            self.check()

    def check(self, manual: bool = False):
        if not self.repo or (self._thread is not None and self._thread.is_alive()):
            return
        self.last_check = time.monotonic()
        self.state = "checking"
        self._manual = manual

        def work():
            try:
                self._result = ("check", True, check_release(self.repo))
            except urllib.error.HTTPError as e:
                # 404 = repo dar neturi nė vieno išleidimo - tai ne klaida
                self._result = ("check", True, None) if e.code == 404 else ("check", False, f"HTTP {e.code}")
            except Exception as e:  # noqa: BLE001
                self._result = ("check", False, str(e))
        self._thread = threading.Thread(target=work, daemon=True, name="lth-update-check")
        self._thread.start()

    def newer(self) -> bool:
        return bool(self.info and parse_version(self.info["version"]) > parse_version(VERSION))

    def needs_full(self) -> bool:
        """Naujai versijai reikia kito Python / Qt rinkinio - tada tik pilnas zip iš GitHub."""
        if not self.info:
            return False
        rt, mine = base_runtime(self.info.get("runtime") or ""), base_runtime(runtime_id())
        return bool(rt and mine and rt != mine) or not self.info.get("zip_url") or not self.info.get("sha_url")

    def download(self):
        if not self.newer() or self.needs_full() or (self._thread is not None and self._thread.is_alive()):
            return
        self.state = "downloading"
        self.progress = 0.0
        info = dict(self.info)
        folder = os.path.join(app_dir(), "updates")

        def work():
            try:
                os.makedirs(folder, exist_ok=True)
                path = os.path.join(folder, f"LTH-Overlays-{info['version']}-update.zip")
                sha = _fetch_verified(info["zip_url"], info["sha_url"], path, lambda f: setattr(self, "progress", f))
                _write_pending(folder, {"zip": path, "sha256": sha, "version": info["version"]})
                self._result = ("download", True, path)
            except Exception as e:  # noqa: BLE001
                self._result = ("download", False, str(e))
        self._thread = threading.Thread(target=work, daemon=True, name="lth-update-download")
        self._thread.start()

    # ---- Qt WebEngine priedas (Studio programos viduje) ----
    def engine_missing(self) -> bool:
        """Supakuotas diegimas be Qt WebEngine (0.8.0 ir mažu atnaujinimu atnaujinti diegimai)."""
        from . import webview, win32
        return bool(runtime_id()) and not win32.is_packaged() and not webview.available()

    def download_engine(self):
        """Parsiunčia Studio variklį (~100 MB) iš naujausio išleidimo ir paleidžia programą iš naujo."""
        if self.engine_state in ("downloading", "ready") or not self.repo:
            return
        self.engine_state, self.engine_progress, self.engine_error = "downloading", 0.0, ""
        folder = os.path.join(app_dir(), "updates")

        def work():
            try:
                info = check_release(self.repo)
                if not info or not info.get("web_url") or not info.get("web_sha_url"):
                    raise ValueError("no Studio engine in the latest release")
                os.makedirs(folder, exist_ok=True)
                path = os.path.join(folder, info["web_url"].rsplit("/", 1)[-1])
                sha = _fetch_verified(info["web_url"], info["web_sha_url"], path,
                                      lambda f: setattr(self, "engine_progress", f))
                _write_pending(folder, {"addon": path, "addon_sha256": sha})
                self._eresult = ("engine", True, path)
            except Exception as e:  # noqa: BLE001
                self._eresult = ("engine", False, str(e))
        threading.Thread(target=work, daemon=True, name="lth-engine-download").start()

    def _finish(self, kind, ok, data):
        if kind == "engine":
            if ok:
                self.engine_state = "ready"
                self._restart_or_wait("Studio engine")
            else:
                self.engine_state, self.engine_error = "error", data
                self.ctx.notify(f"Studio engine: {data}")
            return
        if kind == "check":
            if not ok:
                self.state, self.error = "error", data
                if getattr(self, "_manual", False):
                    self.ctx.notify("Could not check for updates")
                return
            self.info = data
            if data is None:
                self.state = "idle"
                if getattr(self, "_manual", False):
                    self.ctx.notify(f"LTH Overlays {VERSION} is up to date")
                return
            if self.newer():
                announce = self._announced != data["version"]  # apie tą pačią versiją - tik kartą
                self._announced = data["version"]
                self.state = "available"
                if announce:
                    self.ctx.notify(f"LTH Overlays {data['version']} is out")
                    tray = getattr(self.ctx, "tray", None)
                    if tray is not None:
                        from PySide6.QtWidgets import QSystemTrayIcon
                        tray.showMessage("LTH Overlays update", f"Version {data['version']} is ready to install.",
                                         QSystemTrayIcon.MessageIcon.Information, 5000)
            else:
                self.state = "idle"
                if getattr(self, "_manual", False):
                    self.ctx.notify(f"LTH Overlays {VERSION} is up to date")
        else:
            if ok:
                self.state = "ready"
                self._restart_or_wait(f"Update {self.info['version']}")
            else:
                self.state, self.error = "available", data
                self.ctx.notify(f"Update failed: {data}")

    def _restart_or_wait(self, what: str):
        """Parsisiuntė. Važiuojant programa iš naujo nepaleidžiama - tik kai iRacing bus uždarytas."""
        if self._driving():
            self.waiting, self._offline_n = True, 0
            self.ctx.notify(f"{what} is ready. It installs when you close iRacing.")
        else:
            self.ctx.notify(f"{what} downloaded - restarting")
            self.restart()

    def ready_text(self) -> str:
        return "Ready. Installs when you close iRacing" if self.waiting else "Restarting…"

    def restart(self):
        """Paleidžia programą iš naujo (naujas procesas palaukia, kol šis užsidarys)."""
        self.waiting = False
        exe = self.ctx._launcher_exe()
        if not exe:
            self.ctx.notify("Update ready, restart to install")
            return
        from PySide6.QtCore import QProcess
        QProcess.startDetached(exe, ["--restarted", "--control"])
        self.ctx.quit()
