"""Savo mašinos būsena papildomiems valdikliams.

Kuras, ratų istorija, delta, incidentai, nustatymų (dc*) pokyčiai, stintas,
input'ai, G jėgos, padangos, boksai, įspėjimai, ryšys, vėliavos.

Kaina: update() kviečiamas variklio dažniu (20 Hz) ir daro tik paprastus
palyginimus; input'ų buferis pildomas tik kai input valdiklis įjungtas.
"""
from __future__ import annotations

import math
import re
import time
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from .frame import MAX_CARS, STATE_RACING
from .laps import UNLIMITED_S, clean_fuel_avg, laps_left_timed

INPUT_SECONDS = 6.0
G = 9.80665

# irsdk_EngineWarnings
WARN_BITS = {0x01: "Water temp", 0x02: "Fuel pressure", 0x04: "Oil pressure", 0x08: "Engine stalled",
             0x40: "Oil temp"}
WARN_LIMITER = 0x10

# irsdk_Flags (svarbumo tvarka)
FLAG_BITS = (
    (0x00020000, "disqualify", "DISQUALIFIED"), (0x00010000, "black", "BLACK FLAG"),
    (0x00100000, "repair", "MEATBALL - REPAIR"), (0x00000010, "red", "RED FLAG"),
    (0x00008000, "caution_waving", "CAUTION"), (0x00004000, "caution", "CAUTION"),
    (0x00000100, "yellow_waving", "YELLOW - WAVING"), (0x00000008, "yellow", "YELLOW"),
    (0x00000040, "debris", "DEBRIS"), (0x00000020, "blue", "BLUE FLAG"),
    (0x00000002, "white", "WHITE FLAG - LAST LAP"), (0x00000001, "checkered", "CHEQUERED FLAG"),
    (0x00000200, "one_to_green", "ONE LAP TO GREEN"), (0x00000004, "green", "GREEN"),
)

# Vairuotojo (ne sesijos) vėliavos: skaitomos iš CarIdxSessionFlags[aš]
DRIVER_FLAG_MASK = 0x00000020 | 0x00010000 | 0x00020000 | 0x00080000 | 0x00100000  # blue, black, DQ, furled, repair
FLAG_BLUE = 0x00000020
CAUTION_MASK = 0x00004000 | 0x00008000
BLUE_GRACE_S = 10.0  # po žalios vėliavos mėlyna dar nerodoma (rolling startas)

PENALTY_BITS = (0x00010000, 0x00020000, 0x00080000, 0x00100000)  # black, DQ, furled, repair
PENALTY_MASK = 0x00010000 | 0x00020000 | 0x00080000 | 0x00100000

# irsdk_PitSvFlags
PIT_SV = ((0x01, "LF"), (0x02, "RF"), (0x04, "LR"), (0x08, "RR"), (0x10, "Fuel"), (0x20, "Tear-off"),
          (0x40, "Fast repair"))

_DC_SKIP = re.compile(r"Toggle|Trigger|Flash|Starter|Dash|Wiper|Tearoff|LowFuel|PushToPass|Ignition|Headlight|"
                      r"Pit|Display|Map|Page|Reset|Enter|Exit", re.I)
_DC_NAMES = {"dcBrakeBias": "Brake bias", "dcBrakeBiasFine": "Brake bias fine", "dcTractionControl": "TC",
             "dcTractionControl2": "TC 2", "dcTractionControl3": "TC 3", "dcABS": "ABS",
             "dcAntiRollFront": "ARB front", "dcAntiRollRear": "ARB rear", "dcFuelMixture": "Fuel mix",
             "dcThrottleShape": "Throttle map", "dcEnginePower": "Engine power", "dcEngineBraking": "Engine braking",
             "dcPeakBrakeBias": "Peak brake bias", "dcWeightJackerRight": "Weight jacker",
             "dcDiffEntry": "Diff entry", "dcDiffMiddle": "Diff mid", "dcDiffExit": "Diff exit",
             "dcBrakeMigration": "Brake migration", "dcMGUKDeployMode": "MGU-K deploy", "dcMGUKRegenGain": "MGU-K regen"}


def dc_label(name: str) -> str:
    if name in _DC_NAMES:
        return _DC_NAMES[name]
    core = name[2:] if name.startswith("dc") else name
    return re.sub(r"(?<!^)(?=[A-Z])", " ", core).strip()


def fmt_dc(name: str, v: float) -> str:
    if "BrakeBias" in name or "Bias" in name:
        return f"{v:.1f}"
    return f"{v:.0f}" if abs(v - round(v)) < 1e-3 else f"{v:.2f}"


@dataclass
class LapRec:
    lap: int
    time: float
    pit: bool
    fuel: float | None  # sunaudota per ratą, l


@dataclass
class PlayerState:
    valid: bool = False
    t: float = 0.0
    # kuras
    fuel_l: float = math.nan
    fuel_pct: float = math.nan
    fuel_max_l: float = 0.0
    fuel_per_lap: float | None = None
    fuel_last_lap: float | None = None
    fuel_laps_left: float | None = None
    race_laps_left: float | None = None  # su dalimi; 0 = jau finišavau
    fuel_to_finish: float | None = None
    fuel_saved: bool = False  # fuel_per_lap - iš ankstesnių sesijų (šioje dar nė vieno švaraus rato)
    saved_lap: float | None = None  # ankstesnių sesijų tempas; tik kol pace_lap nežinomas
    # ratai
    lap_no: int = 0
    lap_pct: float = 0.0  # kur rate esu (0..1)
    pace_lap: float | None = None  # mano tempas likusiems ratams (s)
    laps: tuple = ()
    last_lap: float = 0.0
    best_lap: float = 0.0
    current_lap_time: float = 0.0
    stint_avg: float | None = None
    consistency: float | None = None
    # delta
    deltas: dict = field(default_factory=dict)
    # incidentai
    inc_my: int = 0
    inc_team: int = 0
    inc_last_add: int = 0
    inc_age: float = 1e9
    # nustatymų pokyčiai
    dc_events: tuple = ()
    # stintas
    stint_time: float = 0.0
    stint_laps: int = 0
    drivers_so_far: int = 0
    # input'ai
    inputs: dict = field(default_factory=dict)
    throttle: float = 0.0
    brake: float = 0.0
    clutch: float = 0.0
    steer: float = 0.0
    abs_active: bool = False
    gear: int = 0
    speed: float = 0.0
    surface: int = -1  # iRacing irsdk_TrkSurf po mano mašina (-1 nežinoma)
    rpm: float = 0.0
    lat_g: float = 0.0
    long_g: float = 0.0
    g_trail: tuple = ()
    # padangos
    tyres: dict = field(default_factory=dict)
    # boksai
    pit_flags: int = 0
    pit_fuel: float = 0.0
    repair_left: float = 0.0
    opt_repair_left: float = 0.0
    fast_repairs: int = 0
    limiter: bool = False
    on_pit_road: bool = False
    in_stall: bool = False
    tow_time: float = 0.0
    # įspėjimai
    warnings: tuple = ()
    water_temp: float = math.nan
    oil_temp: float = math.nan
    oil_press: float = math.nan
    # ryšys
    chan_quality: float | None = None
    chan_partner: float | None = None
    latency: float | None = None
    # vėliavos
    flag_bits: int = 0
    flags: tuple = ()  # (key, text) svarbumo tvarka
    # kita
    radio_idx: int = -1
    car_left_right: int = 0
    pace_mode: int = -1
    pace_row: int = -1
    pace_line: int = -1
    tyre_compound: int = -1  # iRacing CarIdxTireCompound (-1 = nežinoma); kas tai per padangos - tyre_wet
    tyre_wet: bool | None = None  # ar uždėtos lietaus padangos (None = nežinoma)
    brake_bias: float | None = None  # dcBrakeBias (jei mašina turi)


class PenaltyFilter:
    """Baudos vėliavos (juoda, DQ, meatball) be atsitiktinių blyksnių, visoms mašinoms.

    iRacing CarIdxSessionFlags bitą kartais įjungia vos keliems kadrams. Vėliava rodoma, kai bitas išbuvo ON_S,
    ir nuimama, kai jo nėra ~2 s; mirksinti (pusę laiko įjungta) tikra vėliava lieka rodoma. DQ - iškart ON_S."""
    ON_S, FULL_S, OFF_S, DECAY = 0.8, 1.2, 0.2, 0.5

    def __init__(self, n: int):
        self.n = n
        self.reset()

    def reset(self):
        self._acc = np.zeros((len(PENALTY_BITS), self.n))
        self._on = np.zeros((len(PENALTY_BITS), self.n), dtype=bool)
        self._t = None
        self._busy = False

    def update(self, raw, t: float):
        """raw - CarIdxSessionFlags; grąžina tokio pat ilgio masyvą su išvalytais baudų bitais."""
        if self._t is not None and (t < self._t or t > self._t + 5.0):
            self.reset()
        dt = 0.0 if self._t is None else t - self._t
        self._t = t
        out = np.asarray(raw).astype(np.int64)
        k = min(self.n, len(out))
        pen = out[:k] & PENALTY_MASK
        if not self._busy and not pen.any():  # įprastas atvejis - nieko neskaičiuojam
            return out
        for i, bit in enumerate(PENALTY_BITS):
            has = (pen & bit) != 0
            acc = self._acc[i, :k]
            acc += np.where(has, dt, -dt * self.DECAY)
            np.clip(acc, 0.0, self.FULL_S, out=acc)
            on = self._on[i, :k]
            on[acc >= self.ON_S] = True
            on[acc <= self.OFF_S] = False
        self._busy = bool(self._acc.any())
        out[:k] &= ~PENALTY_MASK
        for i, bit in enumerate(PENALTY_BITS):
            out[:k][self._on[i, :k]] |= bit
        return out


class PlayerTracker:
    def __init__(self):
        self.inputs_enabled = False
        self.fuel_max_l = 0.0  # iš sesijos aprašo - nauja sesija (praktika -> lenktynės) jo nekeičia
        self.saved = None  # (kuras ratui, rato laikas) iš ankstesnių sesijų - nustato variklis
        self.car_flags = None  # CarIdxSessionFlags su išvalytomis baudų vėliavomis (PenaltyFilter)
        self._penalty = PenaltyFilter(MAX_CARS)
        self.reset()

    def reset(self):
        self._lap_completed = None
        self._lap_fuel_start = None
        self._lap_had_pit = False
        self._lap_refuel = False
        self._pending_lap = None
        self._last_lap_value = None
        self._laps = deque(maxlen=60)
        self._fuel_hist = deque(maxlen=7)
        self._stint_start = None
        self._racing_since = None
        self._stint_lap0 = 0
        self._was_on_pit = None
        self._inc_prev = None
        self._inc_last = (0, -1e9)
        self._dc_prev = {}
        self._dc_events = deque(maxlen=6)
        n = int(INPUT_SECONDS * 60) + 24  # atsarga: Inputs kreivė slenka truputį vėliau nei duomenys
        self._inp = np.zeros((5, n), dtype=np.float32)
        self._inp_i = 0
        self._inp_n = 0
        self.inp_seq = 0  # didėja su kiekvienu nauju mėginiu (Inputs valdiklis žino, ar perpiešti)
        self.inp_wall = 0.0  # kada (perf_counter) atėjo paskutinis mėginys
        self._inp_t = None  # jo SessionTime
        self._g = deque(maxlen=20)
        self._last_t = None
        self._prev_fuel = None
        self._pit_fuel_low = None  # mažiausias kuras šio rato boksuose (nuo jo matuojam, ar pilta)
        self.car_flags = None
        self._penalty.reset()

    # ---- kiekvienam kadrui (60 Hz, tik jei įjungtas input valdiklis) ----
    def sample_inputs(self, f):
        if not self.inputs_enabled:
            return
        i = self._inp_i
        buf = self._inp
        size = buf.shape[1]
        new = np.array((f.get("Throttle", 0.0) or 0.0, f.get("Brake", 0.0) or 0.0,
                        1.0 - float(f.get("Clutch", 1.0)),  # iRacing: 1 = sankaba atleista
                        f.get("SteeringWheelAngle", 0.0) or 0.0, 1.0 if f.BrakeABSactive else 0.0), dtype=np.float32)
        t = f.get("SessionTime", None)
        gap = 1.0 / 60 if t is None or self._inp_t is None else float(t) - self._inp_t
        self._inp_t = None if t is None else float(t)
        old = buf[:, i - 1]
        if self._inp_n and abs(gap) < 0.004 and np.array_equal(old, new):
            return  # tas pats kadras (pauzė)
        # kompiuteriui užstrigus dalis kadrų praleidžiama: tarpą užpildom, kad kreivė slinktų laiko, o ne kadrų greičiu
        k = int(round(gap * 60)) if self._inp_n and 0 < gap <= 0.25 else 1
        if k > 1:
            w = (np.arange(1, k + 1, dtype=np.float32) / k)[None, :]
            seg = old[:, None] * (1 - w) + new[:, None] * w
            seg[4] = new[4]
            buf[:, (i + np.arange(k)) % size] = seg
        else:
            k = 1
            buf[:, i] = new
        self._inp_i = (i + k) % size
        self._inp_n = min(self._inp_n + k, size)
        self.inp_wall = time.perf_counter()
        self.inp_seq += k

    def input_trace(self, n: int):
        """Paskutiniai n mėginių (5, n) - kopija; saugu skaityti iš UI gijos."""
        buf, i, have = self._inp, self._inp_i, self._inp_n
        n = min(n, have)
        if n <= 1:
            return None
        idx = (np.arange(i - n, i)) % buf.shape[1]
        return buf[:, idx]

    # ---- variklio dažniu (20 Hz) ----
    def update(self, f, t: float):
        if self._last_t is not None and t < self._last_t - 0.5:
            self.reset()
        self._last_t = t
        self.car_flags = self._penalty.update(f.CarIdxSessionFlags, t) if f.CarIdxSessionFlags is not None else None
        on_pit = bool(f.OnPitRoad)
        on_track = bool(f.IsOnTrack)
        fuel = f.FuelLevel

        # stintas: nuo išvažiavimo iš boksų
        if self._was_on_pit is None or (self._was_on_pit and not on_pit and on_track):
            self._stint_start = t
            self._stint_lap0 = int(f.get("LapCompleted", 0) or 0)
            self._fuel_hist.clear() if self._was_on_pit is None else None
        self._was_on_pit = on_pit

        # ratai ir kuras
        lc = f.LapCompleted
        if lc is not None:
            lc = int(lc)
            if on_pit:
                self._lap_had_pit = True
            if fuel is not None and self._prev_fuel is not None and fuel > self._prev_fuel + 0.3:
                self._lap_refuel = True
            # boksuose pilama po truputį (2,5 l/s = 0,13 l per kadrą), todėl žiūrim visą prieaugį
            if not on_pit or fuel is None:
                self._pit_fuel_low = None
            else:
                low = self._pit_fuel_low
                self._pit_fuel_low = fuel if low is None else min(low, fuel)
                if fuel > self._pit_fuel_low + 0.1:
                    self._lap_refuel = True
            if self._lap_completed is None:
                self._lap_completed = lc
                self._lap_fuel_start = fuel
            elif lc > self._lap_completed:
                used = None
                if fuel is not None and self._lap_fuel_start is not None and not self._lap_refuel:
                    used = float(self._lap_fuel_start) - float(fuel)
                    if used <= 0.01 or lc != self._lap_completed + 1:  # keli ratai iš karto (trūko duomenų)
                        used = None
                clean = not self._lap_had_pit and lc == self._lap_completed + 1
                if used is not None and clean and on_track:
                    self._fuel_hist.append(used)
                self._pending_lap = (lc, self._lap_had_pit, used, t)
                self._lap_completed = lc
                self._lap_fuel_start = fuel
                self._lap_had_pit = on_pit
                self._lap_refuel = False
                self._pit_fuel_low = fuel if on_pit else None
            elif lc < self._lap_completed:  # nauja sesija / reset
                self._lap_completed = lc
                self._lap_fuel_start = fuel
        self._prev_fuel = fuel
        last = f.LapLastLapTime
        if self._pending_lap is not None and last is not None:
            lap, pit, used, t0 = self._pending_lap
            if last > 0 and (last != self._last_lap_value or t - t0 > 2.0):
                self._laps.append(LapRec(lap, float(last), pit, used))
                self._last_lap_value = last
                self._pending_lap = None
            elif t - t0 > 3.0:
                self._pending_lap = None

        # incidentai
        inc = f.PlayerCarMyIncidentCount
        if inc is not None:
            if self._inc_prev is not None and inc > self._inc_prev:
                self._inc_last = (int(inc - self._inc_prev), t)
            self._inc_prev = inc

        # dc* nustatymai
        for name in f.values.get("_dc", ()) or ():
            v = f.values.get(name)
            if v is None or isinstance(v, bool) or _DC_SKIP.search(name):
                continue
            v = float(v)
            old = self._dc_prev.get(name)
            if old is not None and abs(v - old) > 1e-4 and on_track:
                self._dc_events.append((dc_label(name), fmt_dc(name, old), fmt_dc(name, v), t))
            self._dc_prev[name] = v

        lat, lon = f.LatAccel, f.LongAccel
        if lat is not None and lon is not None:
            self._g.append((float(lat) / G, float(lon) / G))

    def _flag_bits(self, f, t: float) -> int:
        """Sesijos vėliavos iš SessionFlags, vairuotojo - iš CarIdxSessionFlags[aš].
        Mėlyna nerodoma prieš lenktynes, per parade / pace laps, geltoną su pace car ir pirmas BLUE_GRACE_S po
        žalios. PaceMode vien nepakanka: iRacing jį dažnai palieka 1 („double file start“) visoms lenktynėms."""
        session = int(f.get("SessionFlags", 0) or 0)
        bits = session & ~DRIVER_FLAG_MASK
        pl = f.PlayerCarIdx
        per_car = self.car_flags if self.car_flags is not None else f.CarIdxSessionFlags
        if per_car is not None and pl is not None and 0 <= pl < len(per_car):
            bits |= int(per_car[pl]) & DRIVER_FLAG_MASK
        else:  # senas iRacing / įrašas be kintamojo
            bits |= session & DRIVER_FLAG_MASK
        state = int(f.get("SessionState", 0) or 0)
        pace = f.PaceMode
        pacing = pace is not None and 0 <= int(pace) <= 3 and bool(session & CAUTION_MASK)
        if state >= STATE_RACING and not pacing:
            if self._racing_since is None:
                self._racing_since = t
        else:
            self._racing_since = None
        if self._racing_since is None or t - self._racing_since < BLUE_GRACE_S:
            bits &= ~FLAG_BLUE
        return bits

    # ---- būsena valdikliams ----
    def state(self, f, t: float, laps_remain: int, time_remain: float, race: bool) -> PlayerState:
        s = PlayerState(valid=f is not None, t=t)
        if f is None:
            return s
        s.fuel_l = _f(f.FuelLevel)
        s.fuel_pct = _f(f.FuelLevelPct)
        s.fuel_max_l = self.fuel_max_l
        hist = list(self._fuel_hist)
        if hist:
            s.fuel_per_lap = clean_fuel_avg(hist) or sum(hist) / len(hist)
            s.fuel_last_lap = hist[-1]
        elif self.saved is not None:
            s.fuel_per_lap, s.fuel_saved = self.saved[0], True
        if s.fuel_per_lap and s.fuel_per_lap > 0 and math.isfinite(s.fuel_l):
            s.fuel_laps_left = s.fuel_l / s.fuel_per_lap
        laps = list(self._laps)
        s.laps = tuple(laps[-15:])
        s.last_lap = _f(f.LapLastLapTime, 0.0)
        s.best_lap = _f(f.LapBestLapTime, 0.0)
        s.current_lap_time = _f(f.LapCurrentLapTime, 0.0)
        s.lap_no = int(f.get("Lap", 0) or 0)
        stint_laps = [x.time for x in laps if not x.pit and x.lap > self._stint_lap0 and x.time > 0]
        if stint_laps:
            s.stint_avg = sum(stint_laps) / len(stint_laps)
        clean = [x.time for x in laps[-10:] if not x.pit and x.time > 0]
        if len(clean) >= 3:
            best = min(clean)
            clean = [x for x in clean if x < best * 1.07]  # be avarijų / lėtų ratų
            if len(clean) >= 3:
                s.consistency = float(np.std(clean))
        # likęs atstumas iki finišo (ratais)
        pct = _f(f.LapDistPct, 0.0)
        s.lap_pct = pct if math.isfinite(pct) and pct >= 0 else 0.0
        # tempas likusiems ratams: paskutinių švarių ratų mediana (be boksų / geltonų ratų)
        recent = sorted(x.time for x in laps[-5:] if not x.pit and x.time > 0)
        s.pace_lap = recent[len(recent) // 2] if recent else (s.last_lap if s.last_lap > 0 else None)
        if s.pace_lap is None and self.saved is not None:
            s.saved_lap = self.saved[1]
        avg_lap = s.pace_lap or s.saved_lap
        if race:
            by_laps = max(0.0, laps_remain - s.lap_pct) if 0 <= laps_remain < 30000 else None
            by_time = laps_left_timed(time_remain, s.lap_pct, avg_lap) if 0 <= time_remain < UNLIMITED_S else None
            # lenktynės gali turėti abi ribas - baigiasi ta, kuri pirmesnė
            s.race_laps_left = min((x for x in (by_laps, by_time) if x is not None), default=None)
            if s.race_laps_left is not None and s.fuel_per_lap:
                s.fuel_to_finish = s.race_laps_left * s.fuel_per_lap
        # delta
        for key, name in (("best", "LapDeltaToBestLap"), ("optimal", "LapDeltaToOptimalLap"),
                          ("session_best", "LapDeltaToSessionBestLap"), ("session_last", "LapDeltaToSessionLastlLap")):
            v = f.values.get(name)
            ok = f.values.get(name + "_OK")
            s.deltas[key] = float(v) if v is not None and ok else None
        # incidentai
        s.inc_my = int(f.get("PlayerCarMyIncidentCount", 0) or 0)
        s.inc_team = int(f.get("PlayerCarTeamIncidentCount", 0) or 0)
        s.inc_last_add, inc_t = self._inc_last
        s.inc_age = t - inc_t
        s.dc_events = tuple((a, b, c, t - tt) for a, b, c, tt in self._dc_events if t - tt < 6.0)
        # stintas
        if self._stint_start is not None:
            s.stint_time = max(0.0, t - self._stint_start)
        s.stint_laps = max(0, int(f.get("LapCompleted", 0) or 0) - self._stint_lap0)
        s.drivers_so_far = int(f.get("DCDriversSoFar", 0) or 0)
        # input'ai
        s.throttle = _f(f.Throttle, 0.0)
        s.brake = _f(f.Brake, 0.0)
        s.clutch = 1.0 - _f(f.Clutch, 1.0)
        s.steer = _f(f.SteeringWheelAngle, 0.0)
        s.abs_active = bool(f.BrakeABSactive)
        s.gear = int(f.get("Gear", 0) or 0)
        s.speed = _f(f.Speed, 0.0)
        mat, pl = f.CarIdxTrackSurfaceMaterial, f.PlayerCarIdx
        s.surface = int(mat[pl]) if mat is not None and pl is not None and 0 <= pl < len(mat) else -1
        s.rpm = _f(f.RPM, 0.0)
        if self.inputs_enabled and self._inp_n:
            n = self._inp_n
            idx = (np.arange(self._inp_i - n, self._inp_i)) % self._inp.shape[1]
            seg = self._inp[:, idx]
            s.inputs = {"throttle": seg[0].copy(), "brake": seg[1].copy(), "clutch": seg[2].copy(),
                        "steer": seg[3].copy(), "abs": seg[4].copy()}
        if self._g:
            s.lat_g, s.long_g = self._g[-1]
            s.g_trail = tuple(self._g)
        # padangos
        for w in ("LF", "RF", "LR", "RR"):
            temps = tuple(_f(f.values.get(f"{w}temp{z}")) for z in ("CL", "CM", "CR"))
            wear = tuple(_f(f.values.get(f"{w}wear{z}")) for z in ("L", "M", "R"))
            s.tyres[w] = (temps, wear, _f(f.values.get(f"{w}coldPressure")))
        # boksai
        s.pit_flags = int(f.get("PitSvFlags", 0) or 0)
        s.pit_fuel = _f(f.PitSvFuel, 0.0)
        s.repair_left = _f(f.PitRepairLeft, 0.0)
        s.opt_repair_left = _f(f.PitOptRepairLeft, 0.0)
        s.fast_repairs = int(f.get("FastRepairAvailable", 0) or 0)
        warn = int(f.get("EngineWarnings", 0) or 0)
        s.limiter = bool(warn & WARN_LIMITER)
        s.on_pit_road = bool(f.OnPitRoad)
        s.in_stall = bool(f.PlayerCarInPitStall)
        s.tow_time = _f(f.PlayerCarTowTime, 0.0)
        s.warnings = tuple(txt for bit, txt in WARN_BITS.items() if warn & bit)
        s.water_temp = _f(f.WaterTemp)
        s.oil_temp = _f(f.OilTemp)
        s.oil_press = _f(f.OilPress)
        # ryšys
        for attr, name in (("chan_quality", "ChanQuality"), ("chan_partner", "ChanPartnerQuality"),
                           ("latency", "ChanLatency")):
            v = f.values.get(name)
            setattr(s, attr, float(v) if v is not None else None)
        # vėliavos
        bits = self._flag_bits(f, t)
        s.flag_bits = bits
        s.flags = tuple((key, text) for bit, key, text in FLAG_BITS if bits & bit)
        # kita
        bb = f.values.get("dcBrakeBias")
        s.brake_bias = float(bb) if bb is not None else None
        tc = f.CarIdxTireCompound
        if tc is not None and pl_ok(f, tc):
            s.tyre_compound = int(tc[f.PlayerCarIdx])
        s.radio_idx = int(f.get("RadioTransmitCarIdx", -1) if f.RadioTransmitCarIdx is not None else -1)
        s.car_left_right = int(f.get("CarLeftRight", 0) or 0)
        s.pace_mode = int(f.get("PaceMode", -1) if f.PaceMode is not None else -1)
        pl = f.PlayerCarIdx
        rows, lines = f.CarIdxPaceRow, f.CarIdxPaceLine
        if pl is not None and rows is not None and 0 <= pl < len(rows):
            s.pace_row = int(rows[pl])
            s.pace_line = int(lines[pl]) if lines is not None else -1
        return s


def pl_ok(f, arr) -> bool:
    pl = f.PlayerCarIdx
    return pl is not None and 0 <= pl < len(arr)


def _f(v, default=math.nan) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default
