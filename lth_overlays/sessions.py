"""Automatinis sesijų išsaugojimas: kiekvienas practice / qualify / race ratas su telemetrija.

%APPDATA%\\LTH Overlays\\sessions\\<data>_<trasa>_<tipas>_<id>\\
    session.json        - santrauka (trasa, mašina, vairuotojas, ratų laikai)
    lap_007.lthlap      - kiekvienas ratas (tas pats formatas kaip Export)

Laikoma paskutinės KEEP sesijų (senesnės ištrinamos). Rašoma foninėje gijoje ~1 kartą per ratą.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time

from lth_timing import telemetry as T
from lth_timing.irsdk import repair

from .files import read_retry, retry, write_atomic
from .log import log_exc, notice

KEEP = 50
WAITS = (0.1, 0.4)  # rašoma foninėje gijoje, todėl galima palaukti, kol antivirusas atrakins failą


def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(s or "x")).strip("_")[:40] or "x"


class SessionStore:
    def __init__(self, root: str):
        self.root = root
        self._folders = {}  # sesijos raktas -> aplankas
        self._ver = None

    # ---- įrašymas ----
    def _key(self, lap) -> tuple:
        m = lap.meta
        return (m.get("track_key"), m.get("car"), m.get("subsession") or 0, m.get("session_num", -1),
                m.get("session_type") or "session")

    def _folder(self, lap) -> str:
        key = self._key(lap)
        f = self._folders.get(key)
        if f is None:
            m = lap.meta
            stamp = time.strftime("%Y-%m-%d_%H%M")
            name = f"{stamp}_{_safe(m.get('track') or m.get('track_key'))}_{_safe(m.get('session_type') or 'session')}"
            if m.get("subsession"):
                name += f"_{m['subsession']}"
            f = os.path.join(self.root, name)
            n = 2
            while os.path.exists(f) and f not in self._folders.values():
                f = os.path.join(self.root, f"{name}_{n}")
                n += 1
            self._folders[key] = f
            self._prune()
        return f

    def observe(self, recorder, track_map=None, files: bool = True) -> int:
        """Įrašo naujus ratus. Grąžina, kiek įrašyta. files=False ("Save every session" išjungta) arba ratas be
        telemetrijos ("Record my laps" išjungta): saugoma tik session.json santrauka (Overview statistikai)."""
        if recorder is None or recorder.version == self._ver:
            return 0
        self._ver = recorder.version
        n = 0
        touched = set()
        for lap in list(recorder.laps):
            if lap.saved or lap.lap_time <= 0:
                continue
            want_file = files and lap.has_trace  # be telemetrijos - tik laikas į session.json (statistikai)
            if not want_file and lap.counted:
                continue
            folder = self._folder(lap)
            try:
                os.makedirs(folder, exist_ok=True)
                if want_file:
                    path = os.path.join(folder, f"lap_{lap.number:03d}.lthlap")
                    retry(lambda p=path, x=lap: T.save_lap(p, x, track_map), WAITS)
            except OSError:
                self._failed("lap not saved")
                continue
            if want_file or not lap.has_trace:  # ratas su telemetrija dar gali būti įrašytas, jei įjungs
                lap.saved = True
            lap.counted = True
            touched.add(folder)
            n += 1
        for folder in touched:
            self._write_summary(folder, [x for x in recorder.laps if self._folders.get(self._key(x)) == folder])
        return n

    def _write_summary(self, folder, laps):
        if not laps:
            return
        m = laps[0].meta
        path = os.path.join(folder, "session.json")
        old = {}
        try:
            old = repair(json.loads(read_retry(path, WAITS).decode("utf-8")))
        except FileNotFoundError:
            pass
        except OSError:  # užrakintas: neperrašom, šie ratai bus įrašyti su kitu ratu
            log_exc("session_read", "session summary could not be read")
            return
        except ValueError:
            log_exc("session_parse", "session summary is damaged")
        if not isinstance(old, dict):
            old = {}
        times = {str(x.number): [round(x.lap_time, 4), bool(x.valid), bool(x.pit)] for x in laps}
        times = dict(old.get("laps", {}), **times)
        valid = [v[0] for v in times.values() if v[1]]
        data = {"track": m.get("track"), "track_key": m.get("track_key"), "car": m.get("car"),
                "car_name": m.get("car_name"), "driver": m.get("driver"), "type": m.get("session_type"),
                "subsession": m.get("subsession"), "started": old.get("started") or m.get("date"),
                "updated": time.strftime("%Y-%m-%d %H:%M"), "laps": times, "best": min(valid) if valid else None,
                "position": laps[-1].meta.get("position") or old.get("position"),
                "driven_s": round(sum(v[0] for v in times.values()), 1),
                # History page: iRating / licence at the start of the session (iRacing gives the new value
                # only in the next session), track length for distance
                "irating": old.get("irating") or m.get("irating") or 0, "license": old.get("license") or m.get("license") or "",
                "track_m": m.get("track_m") or old.get("track_m") or 0, "series_id": m.get("series_id") or 0}
        try:  # ar yra telemetrijos failų (Telemetry puslapis rodo tik tokias sesijas)
            data["traces"] = any(n.endswith(".lthlap") for n in os.listdir(folder))
        except OSError:
            data["traces"] = False
        try:
            text = json.dumps(data, ensure_ascii=False, indent=1)
            retry(lambda: write_atomic(path, text, sync=False), WAITS)
        except OSError:
            self._failed("session summary not saved")

    @staticmethod
    def _failed(what: str):
        log_exc("session:" + what, what)
        notice("session_save", "Session laps could not be saved. Check disk space.")

    def _prune(self):
        try:
            dirs = [os.path.join(self.root, d) for d in os.listdir(self.root)]
        except OSError:
            return
        dirs = [d for d in dirs if os.path.isdir(d)]
        dirs.sort(key=lambda d: os.path.getmtime(d), reverse=True)
        keep = set(self._folders.values())
        for d in dirs[KEEP:]:
            if d not in keep:
                shutil.rmtree(d, ignore_errors=True)

    # ---- skaitymas ----
    def list(self) -> list:
        """[(aplankas, santrauka)] naujausios pirma."""
        out = []
        try:
            names = os.listdir(self.root)
        except OSError:
            return out
        for d in names:
            path = os.path.join(self.root, d, "session.json")
            try:
                with open(path, encoding="utf-8") as fh:
                    meta = repair(json.load(fh))
                out.append((os.path.join(self.root, d), meta, os.path.getmtime(path)))
            except (OSError, ValueError):
                continue
        out.sort(key=lambda x: x[2], reverse=True)
        return [(f, m) for f, m, _ in out]

    @staticmethod
    def load(folder: str) -> list:
        laps = []
        try:
            names = sorted(n for n in os.listdir(folder) if n.endswith(".lthlap"))
        except OSError:
            return laps
        for n in names:
            try:
                lap = T.load_lap(os.path.join(folder, n))
                lap.meta["imported"] = False
                lap.meta["from_session"] = os.path.basename(folder)
                laps.append(lap)
            except (OSError, ValueError, KeyError):
                continue
        return laps


def stats(items, now: float | None = None) -> dict:
    """Statistika Dashboard'ui iš sesijų santraukų: ratai ir laikas šį mėnesį, paskutinė sesija,
    dažniausia mašina, šios savaitės ratai pagal dienas (pirmadienis pirmas)."""
    import datetime as dt
    now_d = dt.datetime.fromtimestamp(now) if now else dt.datetime.now()
    month = now_d.strftime("%Y-%m")
    monday = (now_d - dt.timedelta(days=now_d.weekday())).date()
    laps_m, time_m = 0, 0.0
    cars = {}
    week = [0] * 7
    for _, m in items:
        started = str(m.get("started") or "")
        n = len(m.get("laps") or {})
        secs = float(m.get("driven_s") or sum(v[0] for v in (m.get("laps") or {}).values()))
        if started.startswith(month):
            laps_m += n
            time_m += secs
        name = m.get("car_name") or m.get("car") or "?"
        cars[name] = cars.get(name, 0) + n
        try:
            d = dt.datetime.strptime(started[:10], "%Y-%m-%d").date()
            if monday <= d < monday + dt.timedelta(days=7):
                week[(d - monday).days] += n
        except ValueError:
            pass
    total = sum(cars.values())
    top = max(cars.items(), key=lambda kv: kv[1]) if cars else None
    return {"laps_month": laps_m, "time_month_s": time_m, "latest": items[0][1] if items else None,
            "top_car": (top[0], top[1], top[1] / total if total else 0.0) if top else None, "week": week}
