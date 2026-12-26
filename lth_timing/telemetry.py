"""Savo ratų telemetrija: įrašymas, perskaičiavimas pagal atstumą, eksportas / importas (.lthlap).

Įrašoma tik sava mašina (ne stebima), tik kai vairuoji. Kiekvienas užbaigtas ratas
perskaičiuojamas į vienodą atstumo tinklelį (kas ~2 m), todėl du ratai (ir draugo ratas)
lyginami tiesiogiai: greitis, pedalai, vairas, pavara ir laiko skirtumas bet kurioje vietoje.

.lthlap = suspaustas NumPy archyvas (be pickle) su JSON metaduomenimis - saugu atidaryti.
"""
from __future__ import annotations

import io
import json
import math
import os
import time
import zipfile
import zlib
from dataclasses import dataclass, field

import numpy as np

from .fmt import lap_time

CHANNELS = ("time", "speed", "throttle", "brake", "clutch", "steer", "gear", "rpm", "abs")
FORMAT = 1
MAX_LAPS = 80


@dataclass
class Lap:
    number: int
    lap_time: float
    valid: bool
    pit: bool = False
    meta: dict = field(default_factory=dict)  # track, track_key, car, driver, date, position, fuel_used...
    grid: np.ndarray | None = None  # rato dalis 0..1 (N)
    data: dict = field(default_factory=dict)  # kanalas -> np.ndarray (N)
    track_map: np.ndarray | None = None  # (400, 2) trasos kontūras (jei buvo), kad draugas matytų žemėlapį
    saved: bool = False  # jau įrašytas į sesijos aplanką (sessions.SessionStore)
    counted: bool = False  # jau įtrauktas į session.json

    @property
    def has_trace(self) -> bool:
        return self.grid is not None and len(self.grid) > 10

    def label(self) -> str:
        from_ = self.meta.get("driver") or ""
        return f"Lap {self.number}  {fmt(self.lap_time)}" + (f"  ({from_})" if self.meta.get("imported") else "")


def fmt(t) -> str:
    return lap_time(t, minutes=False) or "–"


class LapRecorder:
    """Kviečiama kiekvienam apdorotam kadrui (engine gijoje)."""

    TELEPORT = 0.03

    def __init__(self):
        self.enabled = True
        self.session = ("", -1)  # (tipas, SessionNum) - nustato variklis
        self.laps: list[Lap] = []
        self.version = 0  # didėja, kai pridedamas ratas (UI žino, ar perpiešti)
        self.track_m = 4000.0
        self.meta = {}
        self._reset_lap()
        self._prev_pct = None
        self._pending = None  # (Lap, iki kada laukti oficialaus laiko, ankstesnis LapLastLapTime)
        self._last_official = None

    def _reset_lap(self, t0=None):
        self._buf = []
        self._t0 = t0
        self._valid = t0 is not None
        self._pit = False
        self._fuel0 = None

    def set_session(self, meta: dict, track_m: float):
        """Kviečiama su kiekvienu sesijos YAML atnaujinimu (iRacing jį atnaujina dažnai, pvz. po kiekvieno
        rato) - einamasis ratas nutraukiamas tik pasikeitus trasai ar mašinai."""
        changed = meta.get("track_key") != self.meta.get("track_key") or meta.get("car") != self.meta.get("car")
        self.meta = dict(meta)
        self.track_m = max(500.0, float(track_m or 4000.0))
        if changed:
            self.laps = []
            self.version += 1
            self._reset_lap()
            self._prev_pct = None

    def reset(self):
        self._reset_lap()
        self._prev_pct = None
        self._pending = None

    def sample(self, f, driving: bool):
        # enabled = False ("Record telemetry" off): laps are still timed (session stats, Overview page),
        # only the speed / pedal traces are not kept
        v = f.values
        t = float(v.get("SessionTime", 0.0) or 0.0)
        self._check_pending(v, t)
        pct = v.get("LapDistPct")
        if not driving or pct is None or not math.isfinite(float(pct)) or pct < 0:
            self._prev_pct = None
            self._reset_lap()
            return
        pct = float(pct)
        prev = self._prev_pct
        self._prev_pct = pct
        on_pit = bool(v.get("OnPitRoad"))
        if prev is not None:
            d = pct - prev
            if prev > 0.9 and pct < 0.1:  # linija
                d += 1.0
                if self._t0 is not None and self._buf:
                    # interpoliuotas kirtimo laikas
                    tp = self._buf[-1][0]
                    frac = (1.0 - prev) / d if d > 0 else 0.0
                    tc = tp + frac * (t - tp)
                    self._buf.append((tc, 1.0) + self._buf[-1][2:])
                    self._finish(tc, v)
                    self._reset_lap(tc)
                    self._buf.append((tc, 0.0) + self._chan(v))
                else:
                    tp = t
                    self._reset_lap(t)
                if self._fuel0 is None:
                    self._fuel0 = _num(v.get("FuelLevel"))
            elif d < -0.001 or d > self.TELEPORT:  # atgal / teleportas: ratas negalioja
                self._valid = False
        if self._t0 is None:
            return
        if on_pit:
            self._pit = True
        row = (t, pct) + self._chan(v) if self.enabled else (t, pct)
        buf = self._buf
        if len(buf) > 1 and abs(buf[-1][1] - pct) < 1e-6 and abs(buf[-2][1] - pct) < 1e-6:
            buf[-1] = row  # stovi vietoje (boksai, garažas): anksčiau ~65 MB per valandą
        else:
            buf.append(row)

    @staticmethod
    def _chan(v) -> tuple:
        return (_num(v.get("Speed")), _num(v.get("Throttle")), _num(v.get("Brake")),
                1.0 - _num(v.get("Clutch"), 1.0), _num(v.get("SteeringWheelAngle")), _num(v.get("Gear")),
                _num(v.get("RPM")), 1.0 if v.get("BrakeABSactive") else 0.0)

    def _finish(self, tc, v):
        buf = self._buf
        if len(buf) < 20:
            return
        if len({len(x) for x in buf}) > 1:  # "Record telemetry" toggled mid-lap: only time + position are whole
            buf = [x[:2] for x in buf]
        arr = np.array(buf, dtype=np.float64)
        ps = arr[:, 1]
        lap_time = float(tc - self._t0)
        covered = ps.min() < 0.02 and ps.max() > 0.98
        if not self.enabled or arr.shape[1] < 2 + len(CHANNELS) - 1:
            grid, data = None, {}
        else:
            grid, data = self._trace(arr, ps)
        pl = int(_num(v.get("PlayerCarIdx"), -1))
        cpos = v.get("CarIdxClassPosition")
        pos = int(cpos[pl]) if cpos is not None and 0 <= pl < len(cpos) else 0
        fuel1 = _num(v.get("FuelLevel"))
        meta = dict(self.meta, date=time.strftime("%Y-%m-%d %H:%M"), position=pos,
                    session_type=self.session[0], session_num=self.session[1],
                    fuel_used=(self._fuel0 - fuel1) if self._fuel0 is not None and math.isfinite(fuel1)
                    and self._fuel0 > fuel1 else None)
        lap_no = int(_num(v.get("LapCompleted"), 0))
        lap = Lap(number=lap_no, lap_time=lap_time, valid=self._valid and covered and not self._pit,
                  pit=self._pit, meta=meta, grid=grid, data=data)
        self.laps.append(lap)
        del self.laps[:-MAX_LAPS]
        self.version += 1
        self._pending = (lap, tc + 4.0, self._last_official)

    def _trace(self, arr, ps):
        n = int(min(4000, max(500, self.track_m / 2.0)))
        grid = np.linspace(0.0, 1.0, n, dtype=np.float64)
        ps_m = np.maximum.accumulate(ps)
        keep = np.concatenate(([True], np.diff(ps_m) > 1e-7))
        ps_m, sel = ps_m[keep], arr[keep]
        data = {"time": np.interp(grid, ps_m, sel[:, 0] - self._t0).astype(np.float32)}
        for i, ch in enumerate(CHANNELS[1:]):
            data[ch] = np.interp(grid, ps_m, sel[:, 2 + i]).astype(np.float32)
        data["gear"] = np.round(data["gear"])
        # ABS: bet koks veikimas tarp tinklelio taškų paliekamas matomas (ne „išvidurkinamas“)
        data["abs"] = (data["abs"] > 0.01).astype(np.float32)
        return grid.astype(np.float32), data

    def _check_pending(self, v, t):
        last = v.get("LapLastLapTime")
        last = float(last) if last is not None else None
        pend = self._pending
        if pend is not None:
            lap, until, before = pend
            if last is not None and last > 0 and last != before and abs(last - lap.lap_time) < 0.25:
                lap.lap_time = last  # oficialus laikas
                self.version += 1
                self._pending = None
            elif t > until:
                self._pending = None
        self._last_official = last

    # ---- UI ----
    def best(self, valid_only=True) -> Lap | None:
        laps = [x for x in self.laps if x.has_trace and (x.valid or not valid_only)]
        return min(laps, key=lambda x: x.lap_time) if laps else None


def _num(x, default=math.nan) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- failai
def save_lap(path: str, lap: Lap, track_map=None):
    meta = dict(lap.meta, number=lap.number, lap_time=lap.lap_time, valid=lap.valid, pit=lap.pit, format=FORMAT,
                app="LTH Overlays")
    buf = io.BytesIO()
    arrays = {"grid": lap.grid.astype(np.float32)}
    arrays.update({k: np.asarray(v, dtype=np.float32) for k, v in lap.data.items() if k in CHANNELS})
    tmap = track_map if track_map is not None else lap.track_map
    if tmap is not None and np.asarray(tmap).ndim == 2 and np.asarray(tmap).shape[1] == 2:
        arrays["map"] = np.asarray(tmap, dtype=np.float32)
    np.savez_compressed(buf, **arrays)
    tmp = path + ".tmp"
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
            z.writestr("meta.json", json.dumps(meta, ensure_ascii=False, indent=1))
            z.writestr("data.npz", buf.getvalue())
        os.replace(tmp, path)  # pusiau įrašyto failo nelieka (užsidarė programa, pilnas diskas)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _check_size(z: zipfile.ZipFile, limit: int):
    """Išskleistas dydis - iš antraščių, dar prieš skaitant (draugo atsiųstas failas gali būti „zip bomba“)."""
    if sum(i.file_size for i in z.infolist()) > limit:
        raise ValueError("file too large")


def _check_arrays(z: zipfile.ZipFile):
    """Masyvų matmenys - iš npy antraščių, dar prieš np.load: kelių baitų failas gali deklaruoti terabaitinį masyvą."""
    for info in z.infolist():
        with z.open(info) as f:
            version = np.lib.format.read_magic(f)
            read = {(1, 0): np.lib.format.read_array_header_1_0, (2, 0): np.lib.format.read_array_header_2_0}.get(version)
            if read is None:
                raise ValueError("unknown array format")
            shape, _, dtype = read(f)
        if dtype.kind not in "fiub" or len(shape) > 2 or any(n < 0 for n in shape) \
                or math.prod(shape) * dtype.itemsize > info.file_size:
            raise ValueError("bad array")


def load_lap(path: str) -> Lap:
    """Sugadintas ar ne mūsų failas - ValueError / KeyError / OSError."""
    try:
        return _load_lap(path)
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, TypeError,
            AttributeError, MemoryError, OverflowError) as e:
        raise ValueError(f"not an LTH lap file ({e})") from e


def _load_lap(path: str) -> Lap:
    with zipfile.ZipFile(path) as z:
        from .irsdk import repair
        _check_size(z, 50_000_000)
        meta = repair(json.loads(z.read("meta.json").decode("utf-8")))
        raw = z.read("data.npz")
    with zipfile.ZipFile(io.BytesIO(raw)) as inner:
        _check_size(inner, 100_000_000)
        _check_arrays(inner)
    with np.load(io.BytesIO(raw), allow_pickle=False) as npz:
        grid = np.asarray(npz["grid"], dtype=np.float32)
        data = {k: np.asarray(npz[k], dtype=np.float32) for k in CHANNELS if k in npz.files}
        tmap = np.asarray(npz["map"], dtype=np.float32) if "map" in npz.files else None
    if tmap is not None and (tmap.ndim != 2 or tmap.shape[1] != 2 or not (10 <= len(tmap) <= 5000)):
        tmap = None
    if grid.ndim != 1 or len(grid) < 10 or any(len(v) != len(grid) for v in data.values()) or "time" not in data:
        raise ValueError("not an LTH lap file")
    meta["imported"] = True
    return Lap(number=int(meta.get("number", 0) or 0), lap_time=float(meta.get("lap_time", 0) or 0),
               valid=bool(meta.get("valid", True)), pit=bool(meta.get("pit", False)), meta=meta, grid=grid, data=data,
               track_map=tmap)


def save_csv(path: str, lap: Lap, track_m: float | None = None):
    tm = float(track_m or lap.meta.get("track_m") or 0)
    cols = ["distance_m" if tm else "lap_pct"] + list(CHANNELS)
    with open(path, "w", encoding="utf-8") as f:
        f.write(",".join(cols) + "\n")
        for i in range(len(lap.grid)):
            x = lap.grid[i] * tm if tm else lap.grid[i]
            f.write(",".join([f"{x:.2f}"] + [f"{float(lap.data[c][i]):.4f}" if c in lap.data else ""
                                             for c in CHANNELS]) + "\n")


def delta_trace(a: Lap, b: Lap) -> np.ndarray:
    """b laikas - a laikas kiekviename a tinklelio taške (+ = b lėtesnis)."""
    tb = np.interp(a.grid, b.grid, b.data["time"])
    return (tb - a.data["time"]).astype(np.float32)


def channel_on(lap: Lap, grid: np.ndarray, ch: str) -> np.ndarray | None:
    if ch not in lap.data:
        return None
    if lap.grid is grid or (len(lap.grid) == len(grid) and np.allclose(lap.grid, grid)):
        return lap.data[ch]
    return np.interp(grid, lap.grid, lap.data[ch]).astype(np.float32)
