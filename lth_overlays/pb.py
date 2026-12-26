"""Asmeniniai rekordai (geriausias ratas) kiekvienai trasai + mašinai. Saugoma pb.json."""
from __future__ import annotations

import json
import os
import time

from .config import app_dir
from .files import read_retry, set_aside, write_atomic
from .log import log_exc, log_once, notice


class PersonalBests:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(app_dir(), "pb.json")
        self.data = {}
        self.new_pb_t = 0.0  # kada pagerintas (Lap timer parodo „NEW PB“)
        self.dirty = False  # rekordas dar neįrašytas į diską - bandoma vėl
        self._fails = 0
        self._unread = False  # failas yra, bet užrakintas: prieš rašant būtina jį perskaityti
        try:
            text = read_retry(self.path, (0.05, 0.1, 0.2))
        except FileNotFoundError:
            return
        except OSError:
            self._unread = True
            log_exc("pb_read", "personal bests could not be read")
            return
        d = self._parse(text)
        if d is not None:
            self.data = d
            try:
                write_atomic(self.path + ".bak", text, sync=False)
            except OSError:
                log_exc("pb_backup", "personal bests backup not written")
            return
        set_aside(self.path)
        try:
            d = self._parse(read_retry(self.path + ".bak", (0.1,)))
        except OSError:
            d = None
        if d is None:
            notice("pb", "Personal bests file was damaged. The old file is pb.json.bad.")
            return
        self.data = d
        self.save()
        notice("pb", "Personal bests file was damaged. The last backup was restored.")

    @staticmethod
    def _parse(text: bytes) -> dict | None:
        try:
            from lth_timing.irsdk import repair
            d = repair(json.loads(text.decode("utf-8")))
            if isinstance(d, dict):
                return {k: v for k, v in d.items() if isinstance(v, dict)}
        except (ValueError, RecursionError):
            pass
        log_once("pb_parse", "personal bests file is damaged")
        return None

    def get(self, track_key: str, car_key: str) -> float | None:
        v = (self.data.get(track_key) or {}).get(car_key)
        return float(v["lap"]) if isinstance(v, dict) and v.get("lap") else None

    def observe(self, snap) -> bool:
        """Kviečiama ~1 Hz. Grąžina True, jei ką tik pagerintas rekordas."""
        if self.dirty:
            self.save()
        p = snap.player
        if (not snap.connected or snap.replay or p is None or not p.valid or not snap.track_key
                or not snap.car_key or not (p.best_lap and p.best_lap > 0)):
            return False
        old = self.get(snap.track_key, snap.car_key)
        if old is not None and p.best_lap >= old - 1e-4:
            return False
        me = next((r for r in snap.cars if r.is_me), None)
        self.data.setdefault(snap.track_key, {})[snap.car_key] = {
            "lap": round(float(p.best_lap), 4), "track": snap.track_name, "date": time.strftime("%Y-%m-%d"),
            "car": (me.car_short if me else "") or snap.car_key}
        self.new_pb_t = time.monotonic() if old is not None else 0.0
        self.save()
        return True

    def records(self) -> list:
        """[(trasos raktas, mašinos raktas, įrašas)] - visi asmeniniai rekordai."""
        out = []
        for tk, cars in self.data.items():
            if isinstance(cars, dict):
                for ck, v in cars.items():
                    if isinstance(v, dict) and v.get("lap"):
                        out.append((tk, ck, v))
        out.sort(key=lambda x: x[2].get("date", ""), reverse=True)
        return out

    def save(self) -> bool:
        self.dirty = True
        try:
            if self._unread:  # įrašai iš failo, kuris paleidžiant buvo užrakintas: lieka geresnis laikas
                self._add_from_file()
                self._unread = False
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            write_atomic(self.path, json.dumps(self.data, indent=1), sync=False)
        except OSError:
            log_exc("pb_save", "personal bests not saved")
            self._fails += 1
            if self._fails >= 4:  # trumpas užraktas (antivirusas) praeina savaime
                notice("pb_save", "Personal best could not be saved. Check disk space.")
            return False
        self.dirty, self._fails = False, 0
        return True

    def _add_from_file(self):
        try:
            other = self._parse(read_retry(self.path, ()))
        except FileNotFoundError:
            return
        if other is None:
            set_aside(self.path)
            return
        for track, cars in other.items():
            mine = self.data.setdefault(track, {})
            for car, v in cars.items():
                try:
                    if car not in mine or float(v["lap"]) < float(mine[car]["lap"]):
                        mine[car] = v
                except (KeyError, TypeError, ValueError):
                    pass
