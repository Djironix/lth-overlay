"""Kuro sąnaudų atmintis: kiek ši mašina šioje trasoje degina per ratą sausoje, drėgnoje ir šlapioje trasoje.

Naudojama tik kol dar nenuvažiuotas nė vienas ratas (starto rikiuotė, ką tik paleista programa). Saugoma fuel.json."""
from __future__ import annotations

import json
import math
import os
import time

from lth_timing.laps import clean_fuel_avg

from .files import read_retry, set_aside, write_atomic
from .log import log_exc, log_once

KEEP = 20  # paskutinių švarių ratų kiekvienai mašinai, trasai ir drėgmei
NEED = 3  # tiek ratų reikia, kad skaičiumi būtų galima tikėti
SAVE_EVERY_S = 30.0
# Šlapioje važiuojama lėčiau ir deginama mažiau, todėl trūkstamą skaičių galima imti tik iš sausesnės trasos:
# geriau truputį per daug kuro nei per mažai.
FALLBACK = {"dry": ("dry",), "damp": ("damp", "dry"), "wet": ("wet", "damp", "dry")}


def condition(wetness: int) -> str:
    """iRacing TrackWetness: 1-2 sausa, 3-4 drėgna, 5-7 šlapia (0 = nežinoma, laikom sausa)."""
    return "wet" if wetness >= 5 else "damp" if wetness >= 3 else "dry"


def estimate(laps) -> tuple | None:
    """[[kuras, rato laikas], ...] -> (kuras ratui, rato laikas) be lėtų ratų; None - per mažai duomenų."""
    times = sorted(t for _, t in laps)
    if len(times) < NEED:
        return None
    mid = times[len(times) // 2]
    good = [(u, t) for u, t in laps if t <= mid * 1.07]
    avg = clean_fuel_avg([u for u, _ in good])
    if len(good) < NEED or not avg:
        return None
    times = sorted(t for _, t in good)
    return round(avg, 4), times[len(times) // 2]


class FuelMemory:
    def __init__(self, path: str | None):
        self.path = path
        self.data = {}  # {trasa: {mašina: {"dry": [[kuras, laikas], ...], ...}}}
        self.dirty = False
        self._loaded = path is None
        self._saved_t = -1e9
        self._seen = ()
        self._load()

    # ---- failas ----
    def _load(self) -> bool:
        if self._loaded:
            return True
        try:
            text = read_retry(self.path, (0.05, 0.1))
        except FileNotFoundError:
            self._loaded = True
            return True
        except OSError:
            log_exc("fuel_read", "saved fuel use could not be read")
            return False
        self._loaded = True
        try:
            old = self._clean(json.loads(text.decode("utf-8")))
        except (ValueError, RecursionError):
            log_once("fuel_parse", "saved fuel use file is damaged")
            set_aside(self.path)
            return True
        for track, cars in self.data.items():  # ratai, nuvažiuoti, kol failas buvo užrakintas
            for car, conds in cars.items():
                for cond, laps in conds.items():
                    have = old.setdefault(track, {}).setdefault(car, {}).setdefault(cond, [])
                    have[:] = (have + laps)[-KEEP:]
        self.data = old
        return True

    @staticmethod
    def _clean(d) -> dict:
        """Tik tai, kas tinkamos formos: sugadintas įrašas neturi sulaužyti skaičiavimo."""
        out = {}
        for track, cars in (d.items() if isinstance(d, dict) else ()):
            for car, conds in (cars.items() if isinstance(cars, dict) else ()):
                for cond, laps in (conds.items() if isinstance(conds, dict) else ()):
                    if cond not in FALLBACK or not isinstance(laps, list):
                        continue
                    good = [[float(x[0]), float(x[1])] for x in laps if isinstance(x, list) and len(x) == 2
                            and all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in x)]
                    if good:
                        out.setdefault(track, {}).setdefault(car, {})[cond] = good[-KEEP:]
        return out

    def save(self) -> bool:
        self._saved_t = time.monotonic()
        if self.path is None or not self._load():
            return False
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            write_atomic(self.path, json.dumps(self.data, separators=(",", ":")), sync=False)
        except OSError:
            log_exc("fuel_save", "fuel use not saved")
            return False
        self.dirty = False
        return True

    # ---- naudojimas ----
    def get(self, track: str, car: str, wetness: int = 0) -> tuple | None:
        conds = (self.data.get(track) or {}).get(car) or {}
        for cond in FALLBACK[condition(wetness)]:
            est = estimate(conds.get(cond) or ())
            if est is not None:
                return est
        return None

    def observe(self, snap) -> tuple | None:
        """Kviečiama ~1 Hz. Įsimena naujus švarius ratus; grąžina (trasa, mašina, kuras ratui, rato laikas) arba None."""
        p = snap.player
        if (not snap.connected or snap.replay or snap.watching or p is None or not p.valid
                or not snap.track_key or not snap.car_key):
            return None
        wet = snap.weather.wetness if snap.weather is not None else 0
        seen, self._seen = self._seen, p.laps
        new = [[round(r.fuel, 4), round(r.time, 3)] for r in p.laps
               if r not in seen and not r.pit and r.fuel and r.fuel > 0 and r.time > 0]
        if new:
            laps = self.data.setdefault(snap.track_key, {}).setdefault(snap.car_key, {}).setdefault(condition(wet), [])
            laps[:] = (laps + new)[-KEEP:]
            self.dirty = True
        if self.dirty and time.monotonic() - self._saved_t > SAVE_EVERY_S:
            self.save()
        est = self.get(snap.track_key, snap.car_key, wet)
        return (snap.track_key, snap.car_key, *est) if est else None
