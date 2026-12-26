"""Timing variklis: gap'ai pagal laiką, kada mašinos kirto tą patį tašką.

Pagrindinė idėja
----------------
Kiekvienai mašinai saugome laiką, kada ji kirto kiekvieną timing tašką
(maždaug kas 50 m). Gap'as tarp A (priekyje) ir B (už jos) yra:

    gap = laikas, kai B buvo taške X  -  laikas, kai A buvo tame pačiame taške X

kur X yra paskutinė vieta, kurioje B tikrai matėme. Taip nėra jokio
„atstumas × greitis“ konvertavimo, todėl gap'as nekvėpuoja posūkiuose.

Neperduodamos mašinos
---------------------
Jei iRacing neperduoda mašinos (Max Cars), jos pozicija atsinaujina retai
arba sustingsta. Mes saugome tik tikrus pokyčius (laikas, pozicija) ir
interpoliuojame tarp jų, todėl sustingimas neiškraipo laikų. Kol mašina
„pasenusi“, gap'as skaičiuojamas paskutinėje patikimoje vietoje ir
pažymimas stale=True (overlay'uje „~“).

Sustojimai (Relative)
---------------------
Priekyje esančios mašinos sugaištas laikas (boksai, avarija) nėra atstumas iki jos:
po 30 s sustojimo 2,5 s už manęs esanti mašina yra 2,5, o ne 32,5 s. Kiekvienam
trasos ruožui žinom įprastą viso lauko laiką; tai, kas gerokai viršija jį, kaupiama
kaip „sugaišta“ (lost, hist_l) ir iš Relative gap'o atimama. Įprastame važiavime
sugaišta lygiai 0, todėl gap'ai nesikeičia. Standings - tikri lenktynių gap'ai su sustojimais.

Efektyvumas
-----------
Visi masyvai paruošti iš anksto (64 mašinos), kadro apdorojimas yra
keletas numpy operacijų; Python ciklas sukasi tik per tas mašinas, kurios
šiame kadre kirto timing tašką (dažniausiai 0-3).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .frame import (MAX_CARS, STATE_CHECKERED, STATE_INVALID, STATE_RACING, SURF_NOT_IN_WORLD,
                    SURF_OFF_TRACK, Frame)
from .laps import UNLIMITED_S, SectorTracker, laps_left_timed, project_irating
from .telemetry import LapRecorder
from .player import BLUE_GRACE_S, FLAG_BLUE, PlayerTracker
from .sessioninfo import SessionModel
from .rain_tips import RainCaller
from .trackmap import TrackMap

LAP_HIST = 10  # kiek paskutinių ratų laikom kiekvienai mašinai
from .weather import WeatherTracker

POINT_SPACING_M = 50.0
HISTORY_LAPS = 4
STALE_AFTER_S = 0.25
# Sugaištas laikas ruože (dt), kai įprastas laikas r: iki SLOW_FROM×r - nieko, nuo ~2,4×r - viskas virš r, tarp jų - tolygiai
SLOW_FROM = 1.8
SLOW_RAMP = 7 / 3
MAX_SPEED_MS = 90.0  # greičiau niekas nevažiuoja: mažiausias įmanomas gap'as šiam atstumui
STOPPED_S = 1.5  # tiek nejudanti mašina trasoje laikoma sustojusia
FLAG_LAG_S = 2.0  # lyderis liniją galėjo kirsti tiek anksčiau, nei pamatėm finišo vėliavą
OFF_MIN_S = 0.8  # tiek ilgai už trasos, kad lentelėse rodytume OFF
MAX_EXTRAPOLATE_S = 3.0
# Packet loss / lag: iRacing pozicija sustingsta, po to šoka pirmyn arba atgal („rubber band“). Rodoma pozicija
# nešokinėja: skirtumas tarp spėtos ir naujos pozicijos išlyginamas per ~SMOOTH_TAU_S. Didesni šuoliai
# (tow, resetas, boksai) - iš karto.
SMOOTH_MAX_M = 120.0
SMOOTH_TAU_S = 0.6
LAG_BACK_M = 60.0  # mažas šuolis atgal = vėlavimas, ne sustojimas: greičio nenuliname
SLEW_S_PER_S = 3.0  # rodomo gap'o greičiausias pokytis po „pasenusių“ duomenų
SLEW_HOLD_S = 2.0
SMOOTH_GAP_S = 1.5  # Standings eilutės perskaičiuojamos kas ~0,5 s - tarpas tarp reikšmių dar ne „nauja pradžia“


@dataclass
class CarRow:
    idx: int
    number: str
    name: str
    abbrev: str
    team: str
    class_id: int
    class_name: str
    class_color: int
    brand: dict
    irating: int
    license: str
    user_id: int = 0
    pos: int = 0
    class_pos: int = 0
    laps: int = 0  # užbaigti ratai
    progress: float = 0.0
    gap: float | None = None  # iki (klasės) lyderio, s
    gap_laps: int = 0
    interval: float | None = None  # iki priekyje esančio (tos pačios klasės)
    interval_laps: int = 0
    last_lap: float = 0.0
    best_lap: float = 0.0
    best_is_fastest: bool = False  # violetinis (klasėje)
    last_is_pb: bool = False
    last_is_fastest: bool = False
    in_pit: bool = False
    pit_stops: int = 0
    laps_since_pit: int | None = None
    status: str = "track"  # track, pit, off, garage, out
    stale: bool = False
    approx: bool = False  # gap'as apytikslis (dar nėra istorijos)
    tire: int = 0  # CarIdxTireCompound
    tire_wet: bool | None = None  # lietaus padangos (None = nežinoma)
    stopped: bool = False  # stovi trasoje (ne boksuose), kai vyksta lenktynės
    pos_change_start: int = 0
    pos_change_lap: int = 0
    is_me: bool = False
    country: str = ""  # ISO (vėliava)
    lic_color: int = -1
    car_short: str = ""
    flag_bits: int = 0  # CarIdxSessionFlags: mėlyna, juoda, meatball...
    recent: tuple = ()  # paskutiniai ratai ((laikas, boksai), ...) seniausias pirmas
    last_stop: tuple | None = None  # (ratas, boksų kelyje s, stovėjo s)
    pit_live: float = 0.0  # kiek s jau boksų kelyje (kol ten)


@dataclass
class RelRow:
    idx: int
    car: CarRow
    gap: float  # s; + priekyje, - už
    distance: float  # rato dalis; + priekyje
    lap_rel: int  # +1 = jis ratu priekyje lenktynėse, -1 = ratu atsilikęs
    delta: float | None = None  # gap'o pokytis per ratą; < 0 = artėjam
    delta_exact: bool = False
    # tas pats delta, bet paimtas kartą per ratą (kai kerti liniją) ir laikomas visą ratą - nešokinėja kas kampą
    delta_lap: float | None = None
    delta_lap_exact: bool = False
    eta: float | None = None  # už manęs: po kiek s ši mašina pasieks mano dabartinę vietą (jos pačios tempu)
    laps_to_catch: float | None = None
    catchable: bool | None = None
    stale: bool = False
    approx: bool = False
    is_me: bool = False


@dataclass
class Snapshot:
    t: float = 0.0
    connected: bool = False
    session_type: str = "practice"
    session_state: int = 0
    flags: int = 0
    time_remain: float = 0.0
    laps_remain: int = -1
    me: int = -1  # kurios mašinos duomenys rodomi (žiūrint / replay - kameros mašina)
    driver_name: str = ""  # pats vartotojas (ne kameros mašina ir ne komandos draugas; "" - nežinomas)
    on_track: bool = False
    replay: bool = False
    in_garage: bool = False  # ne savo mašinoje trasoje (garažo langas arba išlipus)
    garage_screen: bool = False  # atidarytas iRacing garažo langas (IsInGarage)
    watching: bool = False  # kamera ant kitos mašinos (garaže / žiūrėjimas)
    multiclass: bool = False
    classes: dict = field(default_factory=dict)
    cars: list = field(default_factory=list)  # CarRow, surikiuoti pagal poziciją
    relative: list = field(default_factory=list)  # RelRow
    weather: object = None
    messages: list = field(default_factory=list)
    track_length_m: float = 0.0
    league_id: int = 0
    series_id: int = 0
    stats: dict = field(default_factory=dict)
    track_name: str = ""
    sectors: list = field(default_factory=list)
    player: object = None  # PlayerState
    track_map: dict = field(default_factory=dict)  # points, recording, progress
    pit: dict = field(default_factory=dict)  # lane_loss, stop_loss, samples
    battle: list = field(default_factory=list)  # sektorių palyginimas su mašinomis šalia
    sof: dict = field(default_factory=dict)  # klasė -> SOF (0 = bendras)
    rain_call: object = None  # rain_tips.RainCall arba None
    incident_limit: int = 0  # iš sesijos (0 = neribota)
    track_usage: str = ""  # SessionTrackRubberState šios sesijos pradžioje
    track_key: str = ""
    car_key: str = ""
    my_sectors: object = None  # laps.SectorState
    ir_change: dict = field(default_factory=dict)  # idx -> prognozuojamas iRating pokytis (lenktynėse)
    # mano mašinos perjungimo sūkiai (0 = nežinoma): lemputė, mirksėjimas, raudona riba
    shift_rpm: float = 0.0
    blink_rpm: float = 0.0
    redline_rpm: float = 0.0
    car_pct: object = None  # np.ndarray: kiekvienos mašinos rato dalis šiame kadre (trasos žemėlapiui)


class TimingEngine:
    def __init__(self, point_spacing_m: float = POINT_SPACING_M, history_laps: int = HISTORY_LAPS,
                 rate_hz: float = 20.0, standings_hz: float = 2.0, maps_dir: str | None = None):
        self.player = PlayerTracker()
        self.my_sectors = SectorTracker()
        self.recorder = LapRecorder()
        self.rain = RainCaller()
        self.trackmap = TrackMap(maps_dir)
        self.pit_losses = []
        self._min_dt = 1.0 / rate_hz - 0.004 if rate_hz < 60 else 0.0
        self._standings_dt = 1.0 / standings_hz
        self._rows_cache = None  # (t, rows)
        self._derived = None  # (rows, sof, battle, pit)
        self.saved_fuel = None  # (trasa, mašina, kuras ratui, rato laikas) iš ankstesnių sesijų (fuelmem.py)
        self.spacing = point_spacing_m
        self.history_laps = history_laps
        self.session: SessionModel | None = None
        self.weather = WeatherTracker()
        self._init_track(4000.0)
        self._session_num = None
        self._last_t = None
        self._last_replay = False
        self.frame: Frame | None = None
        self.stats = {"frames": 0, "crossings": 0, "resets": 0}

    # ------------------------------------------------------------------
    # Būsena
    # ------------------------------------------------------------------
    def _init_track(self, length_m: float):
        self.track_m = max(length_m, 500.0)
        self.P = int(min(400, max(40, round(self.track_m / self.spacing))))
        self.R = self.P * self.history_laps
        self.ref_dt = [0.0] * self.P  # įprastas viso lauko laikas ruože iki timing taško (0 = dar nežinomas)
        self.ref_n = [0] * self.P
        self._ref_none = self.track_m / self.P / 20.0  # kol nežinomas: laikom, kad įprastai važiuojama 20 m/s
        self._reset_cars()

    def _reset_history(self):
        """Tik pozicijos ir gap'ų istorija; skaitikliai (sustojimai, ratai, kuras) lieka."""
        n = MAX_CARS
        self.hist_t = np.full((n, self.R), np.nan)
        self.hist_n = np.full((n, self.R), -1, dtype=np.int64)
        self.hist_l = np.zeros((n, self.R))  # kiek mašina iki to taško buvo sugaišusi (žr. „Sustojimai“)
        self.lost = [0.0] * n
        self.loss_n = [-1] * n  # paskutinis taškas, iki kurio mašina kažkiek sugaišo
        self.cross_n = [-1] * n  # paskutinis kirstas taškas ir jo laikas
        self.cross_t = [0.0] * n
        self.last_pct = np.full(n, -1.0)
        self.known = np.zeros(n, dtype=bool)
        self.obs_prog = np.full(n, np.nan)  # paskutinis tikras pokytis
        self.obs_t = np.full(n, np.nan)
        self.speed = np.zeros(n)  # ratai per sekundę (EMA)
        self.v_last = np.zeros(n)  # paskutinio žingsnio greitis: sustojo stabdydama ar dingo duomenys važiuojant
        self.ofs = np.zeros(n)  # rodomos pozicijos išlyginimas (ratais), nyksta per SMOOTH_TAU_S
        self.ofs_t = np.zeros(n)
        self.in_world = np.zeros(n, dtype=bool)
        self.surface = np.full(n, SURF_NOT_IN_WORLD, dtype=np.int64)
        # „OFF“ tik kai iRacing laiko mašiną už trasos ilgiau nei OFF_MIN_S (bordiūras / trumpas pervažiavimas - ne)
        self.off_since = np.full(n, np.nan)
        self._rel_hist = {}  # idx -> (pusė, {mano taškas: |gap|}, delta talpykla)
        self._lap_delta = {}  # idx -> (mano ratas, pusė, delta, tikslus) - delta kartą per ratą
        self._shown = {}  # (idx, ref) -> (value, t, was_stale, blend)
        self._rows_cache = None
        self._derived = None
        self._prev_proc_t = None

    def _resume(self):
        """Tos pačios sesijos duomenys grįžo po trūkio (kompiuteris užstrigo, programa buvo sustabdyta)."""
        self._reset_history()
        self._resumed = True
        self._pre_green = self._saw_racing = False
        self.recorder.reset()
        self.my_sectors.pause()

    def _reset_cars(self):
        n = MAX_CARS
        self._reset_history()
        self._resumed = False
        self.lap_ctr = np.zeros(n, dtype=np.int64)
        self.seen = np.zeros(n, dtype=bool)  # bent kartą matyta šioje sesijoje
        self.on_pit = np.zeros(n, dtype=bool)
        # Finišas: kiekviena mašina baigia, kai po vėliavos pirmą kartą kerta liniją
        self._pre_green = False  # matėm sesiją dar prieš žalią (starto tvarką žinom patys)
        self._saw_racing = False  # matėm lenktynes be trūkio iki finišo (finišo gap'ai tikslūs)
        self._flagged = False
        self._expire_lap = None  # laikui pasibaigus: lyderio ratas, po kurio finišas
        self.fin_lap = np.full(n, -1, dtype=np.int64)  # ties kokiu progresu mašina baigia (-1 = nevažiavo)
        self.fin_t = np.full(n, np.nan)
        self.fin_done = np.zeros(n, dtype=bool)
        self._fin_gap = {}  # (idx, "L" / "A", kitas idx) -> paskutinis žinomas finišo gap'as
        self.pit_stops = np.zeros(n, dtype=np.int64)
        self.pit_exit_lap = np.full(n, -1, dtype=np.int64)
        # iRacing nuresetina CarIdxBestLapTime / LastLapTime / LapCompleted, kai mašina grįžta į garažą
        # (practice / qualify) - laikom, ką jau matėm šioje sesijoje
        self.best_seen = np.zeros(n)
        self.last_seen = np.zeros(n)
        self.laps_seen = np.zeros(n, dtype=np.int64)
        self.lap_hist = {}  # idx -> [(ratas, laikas, boksai)] paskutiniai LAP_HIST ratų (Last 5 / 10 laps)
        self._lap_pit = set()  # mašinos, kurios šio rato metu buvo boksų gatvėje
        self.start_class_pos = {}
        self.lap_pos = {}  # idx -> (lap, pos) paskutinio rato pradžioje
        self.pos_change_lap = {}
        self._race_started = False
        self.pit_in = {}  # idx -> (progresas, laikas) įvažiuojant į boksus
        self.pit_lap = {}  # idx -> ratas, kurio metu įvažiavo į boksus
        self.last_stop = {}  # idx -> (ratas, laikas boksų kelyje s, stovėjo s) - paskutinis sustojimas
        self.pit_stationary = np.zeros(n)  # kiek s stovėjo boksuose šio sustojimo metu
        self.pit_losses = []  # (klasė, viso nuostolis, boksų tako nuostolis)
        if hasattr(self, "player"):
            self.player.reset()
        if hasattr(self, "my_sectors"):
            self.my_sectors.reset(())
        if hasattr(self, "recorder"):
            self.recorder.reset()

    def set_session(self, model: SessionModel | None):
        if model is None or model is self.session:
            return
        old = self.session
        old_len = old.track_length_m if old else None
        if old is not None and (old.track_key, old.subsession_id) != (model.track_key, model.subsession_id):
            self.weather = WeatherTracker()  # kita trasa / serveris: senas oras nebeturi tendencijos
            self._session_num = None  # ir skaitikliai - iš naujo (update)
        self.session = model
        if model.track_length_m and model.track_length_m != old_len:
            self._init_track(model.track_length_m)
        self.player.fuel_max_l = model.fuel_max_l
        if model.track_length_m:
            self.trackmap.set_track(model.track_key)
        me = model.drivers.get(model.driver_car_idx)
        self.recorder.set_session({"track": model.track_name, "track_key": model.track_key,
                                   "track_config": model.track_config, "car": model.car_path,
                                   "car_name": me.car_name if me else "", "driver": me.name if me else "",
                                   "track_m": model.track_length_m, "subsession": model.subsession_id,
                                   "irating": me.irating if me else 0, "license": me.license if me else "",
                                   "series_id": model.series_id},
                                  model.track_length_m)

    # ------------------------------------------------------------------
    # Kadro apdorojimas (60 Hz)
    # ------------------------------------------------------------------
    def update(self, f: Frame):
        """Apdoroja kadrą. Kviečiama kiekvienam iRacing kadrui (60 Hz), bet
        skaičiuojama tik rate_hz dažniu (20 Hz): kirtimų laikai interpoliuojami,
        todėl tikslumas toks pat kaip 60 Hz (patikrinta iki 15 Hz) už trečdalį kainos."""
        self.frame = f
        self.stats["frames"] += 1
        self.player.sample_inputs(f)
        pl = f.PlayerCarIdx
        m0 = self.session
        sn = f.SessionNum
        self.recorder.session = (m0.session_type(sn) if m0 else "", int(sn) if sn is not None else -1)
        self.recorder.sample(f, bool(f.IsOnTrack) and not bool(f.IsReplayPlaying) and pl is not None and pl >= 0)
        t = float(f.SessionTime)
        num = f.SessionNum
        # Nauja sesija arba šuolis laike (replay) -> pradedam iš naujo; trūkis važiuojant -> tik gap'ų istorija
        last_t, replay = self._last_t, bool(f.IsReplayPlaying)
        hole = last_t is not None and t > last_t + 5.0
        if num != self._session_num or (last_t is not None and t < last_t - 0.5) or \
                (hole and (replay or self._last_replay)):
            if self._session_num is not None:
                self.stats["resets"] += 1
            self._session_num = num
            self._reset_cars()
            self._last_t = None
        elif hole:
            self._resume()
            self._last_t = None
        self._last_replay = replay
        if self._last_t is not None and t - self._last_t < self._min_dt:
            return
        self._last_t = t
        self.stats["processed"] = self.stats.get("processed", 0) + 1
        self.weather.update(f)
        self.player.update(f, t)
        self.trackmap.update(f, t)
        m = self.session
        self.my_sectors.update(t, f.values.get("LapDistPct"), bool(f.values.get("OnPitRoad")),
                               m.sectors if m and m.sectors else (0.0, 1 / 3, 2 / 3))
        dt_proc = t - self._prev_proc_t if self._prev_proc_t is not None else 0.0
        self._prev_proc_t = t
        state = int(f.get("SessionState", 0) or 0)
        if state == STATE_RACING:
            self._saw_racing = True
        elif STATE_INVALID < state < STATE_RACING:
            self._pre_green = True

        pct = f.CarIdxLapDistPct.astype(np.float64)
        lap_started = f.CarIdxLap
        surface = f.CarIdxTrackSurface
        if surface is None:
            surface = np.where(pct >= 0, 3, -1)
        self.surface[:] = surface
        is_off = self.surface == SURF_OFF_TRACK
        self.off_since[~is_off] = np.nan
        self.off_since[is_off & np.isnan(self.off_since)] = t
        on_pit = f.CarIdxOnPitRoad
        if on_pit is not None:
            exited = self.on_pit & ~on_pit
            for c in np.nonzero(exited)[0]:
                self.pit_exit_lap[c] = self.lap_ctr[c]
                if self._resumed:  # išvažiavo, kol nebuvo duomenų - trukmės nežinom
                    self.pit_in.pop(int(c), None)
                    continue
                st = self.pit_in.get(int(c))
                if st is not None and math.isfinite(st[1]):
                    lane_s = float(t - st[1])
                    if 2.0 < lane_s < 1800.0:  # ne garažas / ne trūkis
                        self.last_stop[int(c)] = (int(self.pit_lap.get(int(c), self.lap_ctr[c])), lane_s,
                                                  float(self.pit_stationary[c]))
                self._pit_loss(int(c), t)
            entered = ~self.on_pit & on_pit & self.seen
            self.pit_stops[entered] += 1
            for c in np.nonzero(entered)[0]:
                self.pit_in[int(c)] = (self.obs_prog[c], self.obs_t[c])
                self.pit_lap[int(c)] = int(self.lap_ctr[c]) + 1  # ratas, kurio metu įvažiavo (1 = pirmas)
                self.pit_stationary[c] = 0.0
            # stovėjimas boksuose: pozicija nesikeičia > 0,5 s
            if dt_proc > 0:
                stopped = self.on_pit & self.known & (t - self.obs_t > 0.5)
                self.pit_stationary[stopped] += dt_proc
            self.on_pit[:] = on_pit
        self._resumed = False

        valid = pct >= 0.0
        self.in_world[:] = valid

        # Naujai pasirodžiusios mašinos
        new = valid & ~self.known
        if new.any():
            lap = np.maximum(lap_started[new], 0) if lap_started is not None else 0
            self.lap_ctr[new] = lap
            self.obs_prog[new] = lap + pct[new]
            self.obs_t[new] = t
            self.ofs[new] = 0.0
            self.last_pct[new] = pct[new]
            self.known[new] = True
            self.seen[new] = True

        changed = valid & self.known & (pct != self.last_pct) & ~new
        if not changed.any():
            return
        idx = np.nonzero(changed)[0]
        p_new = pct[idx]
        dp = p_new - self.last_pct[idx]
        lap = self.lap_ctr[idx] + (dp < -0.5) - (dp > 0.5)
        # Ratų skaičių sulyginam su iRacing tik toli nuo linijos
        if lap_started is not None:
            ls = lap_started[idx]
            mid = (p_new > 0.1) & (p_new < 0.9) & (ls >= 0)
            lap = np.where(mid, ls, lap)
        self.lap_ctr[idx] = lap
        prog = lap + p_new
        p0 = self.obs_prog[idx]
        t0 = self.obs_t[idx]
        dt = t - t0
        dprog = prog - p0
        # kur mašiną rodėm iki šio kadro -> kad naujas stebėjimas jos neperšoktų (packet loss)
        shown = p0 + np.where(self.on_pit[idx], 0.0, self.speed[idx] * np.clip(dt, 0, MAX_EXTRAPOLATE_S)) + \
            self.ofs[idx] * np.exp(-np.maximum(t - self.ofs_t[idx], 0) / SMOOTH_TAU_S)
        err = shown - prog
        smooth = np.isfinite(err) & (np.abs(err) * self.track_m < SMOOTH_MAX_M) & ~self.on_pit[idx]
        self.ofs[idx] = np.where(smooth, err, 0.0)
        self.ofs_t[idx] = t
        # Pagrįstas judėjimas pirmyn: ne greičiau nei ~120 m/s ir ne atgal
        max_jump = np.maximum(dt, 1 / 60) * (120.0 / self.track_m) + 0.002
        ok = (dprog > 0) & (dprog <= max_jump)
        # Greitis (EMA), tik iš pagrįstų žingsnių
        good = ok & (dt > 0)
        if good.any():
            v = dprog[good] / dt[good]
            a = np.clip(dt[good] / 0.5, 0.05, 1.0)
            self.speed[idx[good]] = self.speed[idx[good]] * (1 - a) + v * a
            self.v_last[idx[good]] = v
        lag = (dprog < 0) & (-dprog * self.track_m < LAG_BACK_M)  # rubber band dėl lag'o: mašina vis dar važiuoja
        bad = ~ok & (np.abs(dprog) > 0.002) & ~lag
        if bad.any():  # teleportas / atgal: istorijos nepildom
            self.speed[idx[bad]] = 0.0
            self.v_last[idx[bad]] = 0.0
        # Timing taškų kirtimai
        P, R = self.P, self.R
        n0 = np.floor(p0 * P).astype(np.int64)
        n1 = np.floor(prog * P).astype(np.int64)
        crossed = ok & (n1 > n0)
        cross_n, cross_t, lost = self.cross_n, self.cross_t, self.lost
        for k in np.nonzero(crossed)[0].tolist():
            c, j0, j1 = int(idx[k]), int(n0[k]), int(n1[k])
            a_p, a_t = float(p0[k]), float(t0[k])
            span_p, span_t = float(prog[k]) - a_p, t - a_t
            for j in range(j0 + 1, j1 + 1):
                tj = a_t + (j / P - a_p) / span_p * span_t
                if cross_n[c] == j - 1:
                    dt_j, b = tj - cross_t[c], j % P
                    slow = self._excess(dt_j, b)
                    if slow > 0:
                        lost[c] += slow
                        self.loss_n[c] = j
                    if not self.on_pit[c]:
                        self._learn_ref(b, dt_j)
                cross_n[c], cross_t[c] = j, tj
                s = j % R
                self.hist_t[c, s] = tj
                self.hist_n[c, s] = j
                self.hist_l[c, s] = lost[c]
            self.stats["crossings"] += j1 - j0
        self.obs_prog[idx] = prog
        self.obs_t[idx] = t
        self.last_pct[idx] = p_new

    def _excess(self, dt: float, b: int) -> float:
        """Kiek iš dt ruože iki taško b mašina sugaišo (stovėjo / šliaužė), palyginus su įprastu laiku."""
        r = self.ref_dt[b] or self._ref_none
        over = dt - SLOW_FROM * r
        return min(over * SLOW_RAMP, dt - r) if over > 0 else 0.0

    def _learn_ref(self, b: int, dt: float):
        """Įprastas ruožo laikas - viso lauko slenkantis vidurkis; labai lėti pravažiavimai beveik neturi svorio,
        bet kai lėtas visas laukas (pace car, liūtis), per ratą kitą prie jo prisitaikoma."""
        r = self.ref_dt[b]
        if dt <= 0:
            return
        if not r:
            self.ref_dt[b], self.ref_n[b] = min(dt, 4 * self._ref_none), 1
            return
        n = self.ref_n[b] = self.ref_n[b] + 1
        a = max(0.15, 1.0 / n) if dt <= SLOW_FROM * r else 0.05
        self.ref_dt[b] = r + a * (min(dt, 3 * r) - r)

    def _finish_update(self, t: float):
        """Po finišo vėliavos: kas ir kada baigė lenktynes. Baigiama pirmą kartą po jos kertant liniją."""
        if not self._flagged:
            self._flagged = True
            run = self.known & self.in_world & np.isfinite(self.obs_prog)
            self.fin_lap[run] = np.floor(self.obs_prog[run]).astype(np.int64) + 1
            moving = run & (t - self.obs_t < 5.0)
            if moving.any():  # vėliavą gavęs lyderis liniją jau galėjo kirsti ką tik
                c = int(np.argmax(np.where(moving, self.obs_prog, -np.inf)))
                line = int(self.fin_lap[c]) - 1
                if t - self.time_at(c, float(line)) < FLAG_LAG_S:
                    self.fin_lap[c] = line
        new = (self.fin_lap >= 0) & ~self.fin_done & (self.obs_prog >= self.fin_lap)
        if new.any():
            for c in np.nonzero(new)[0].tolist():
                self.fin_done[c] = True
                self.fin_t[c] = self.time_at(c, float(self.fin_lap[c]))

    # ------------------------------------------------------------------
    # Laiko paieška istorijoje
    # ------------------------------------------------------------------
    def time_at(self, c: int, prog: float) -> float:
        """Kada mašina c buvo progreso taške prog (absoliutus: ratai + dalis)."""
        if not math.isfinite(prog):
            return math.nan
        P = self.P
        x = prog * P
        n0 = math.floor(x)
        s0 = n0 % self.R
        if self.hist_n[c, s0] != n0:
            return math.nan
        t0 = float(self.hist_t[c, s0])
        n1 = n0 + 1
        s1 = n1 % self.R
        if self.hist_n[c, s1] == n1:
            return t0 + (x - n0) * (float(self.hist_t[c, s1]) - t0)
        # Tarp paskutinio taško ir paskutinio stebėjimo
        op, ot = float(self.obs_prog[c]), float(self.obs_t[c])
        if op >= prog and op * P > n0:
            return t0 + (x - n0) / (op * P - n0) * (ot - t0)
        return math.nan

    def _time_at_many(self, cars: np.ndarray, progs: np.ndarray) -> np.ndarray:
        """Vektorizuota time_at standings lentelei."""
        P, R = self.P, self.R
        x = progs * P
        n0 = np.floor(np.nan_to_num(x, nan=-10)).astype(np.int64)
        s0 = np.mod(n0, R)
        s1 = np.mod(n0 + 1, R)
        ok0 = self.hist_n[cars, s0] == n0
        ok1 = self.hist_n[cars, s1] == n0 + 1
        t0 = self.hist_t[cars, s0]
        t1 = self.hist_t[cars, s1]
        out = np.where(ok0 & ok1, t0 + (x - n0) * (t1 - t0), np.nan)
        # Atvejai be kito taško
        rest = ok0 & ~ok1 & np.isfinite(x)
        if rest.any():
            for i in np.nonzero(rest)[0]:
                out[i] = self.time_at(int(cars[i]), float(progs[i]))
        return out

    # ------------------------------------------------------------------
    # Momentinė būsena (UI kviečia ~10 Hz)
    # ------------------------------------------------------------------
    def est_progress(self, t: float) -> np.ndarray:
        age = np.clip(t - self.obs_t, 0, MAX_EXTRAPOLATE_S)
        smooth = self.ofs * np.exp(-np.maximum(t - self.ofs_t, 0) / SMOOTH_TAU_S)
        # sustojo stabdydama arba dingo už trasos (žr. base_time): toliau nespėliojam
        halted = (age > STALE_AFTER_S) & ((self.v_last * self.track_m <= 5.0) | (self.surface == SURF_OFF_TRACK))
        return self.obs_prog + np.where(self.on_pit, 0.0, np.where(halted, 0.0, self.speed * age) + smooth)

    def _was_moving(self) -> np.ndarray:
        """Ar mašina važiavo (> 5 m/s) prieš nustodama judėti. EMA vėluoja, todėl žiūrim ir paskutinį žingsnį:
        stabdžiusios iki sustojimo jis mažas, o dingus duomenims - pilnas greitis."""
        return np.minimum(self.speed, self.v_last) * self.track_m > 5.0

    def base_time(self, t: float) -> np.ndarray:
        """Laikas, kuriam galioja paskutinė žinoma pozicija.

        Važiuojanti mašina: paskutinio pokyčio laikas. Sustojusi (boksai,
        avarija) - „dabar“, nes ji vis dar ten stovi ir gap'as auga."""
        age = t - self.obs_t
        stopped = self.known & (age > STALE_AFTER_S) & ~self.is_stale(t)
        # Nuo trasos nuvažiavusi mašina, kurios iRacing neperduoda: greičiausiai
        # stovi arba lėtai grįžta - gap'as turi augti realiu laiku.
        stopped |= self.known & (age > STALE_AFTER_S) & (self.surface == SURF_OFF_TRACK)
        return np.where(stopped, t, self.obs_t)

    def is_stale(self, t: float) -> np.ndarray:
        age = t - self.obs_t
        parked = self.on_pit & (age > MAX_EXTRAPOLATE_S)  # boksuose tiek laiko nejuda - stovi, o ne dingo duomenys
        return self.known & self.in_world & (age > STALE_AFTER_S) & self._was_moving() & ~parked

    @staticmethod
    def is_watching(f: Frame, m) -> bool:
        """Žiūrime, o ne vairuojame: stebėtojas, kamera ant kitos mašinos arba
        mūsų mašinos sesijoje apskritai nėra. Garaže savo mašinoje - ne."""
        cam, pl = f.CamCarIdx, f.PlayerCarIdx
        if cam is not None and 0 <= cam < MAX_CARS and cam != pl:
            return True
        if pl is None or pl < 0 or pl >= MAX_CARS:
            return True
        if m is not None and m.drivers:
            d = m.drivers.get(int(pl))
            if d is None or d.is_spectator:
                return True
            if m.driver_car_idx >= 0 and m.driver_car_idx != pl:
                return True
        return False

    def ref_car(self, f: Frame) -> int:
        if f is None:
            return -1
        if f.IsReplayPlaying or not f.IsOnTrack:
            cam = f.CamCarIdx
            if cam is not None and 0 <= cam < MAX_CARS and self.known[cam]:
                return int(cam)
        p = f.PlayerCarIdx
        if p is not None and 0 <= p < MAX_CARS:
            return int(p)
        return -1

    def _smooth(self, key, value, t, stale):
        """Kai bent viena mašina neseniai buvo „pasenusi“ (neperduodama), rodoma
        reikšmė keičiasi ne greičiau nei SLEW_S_PER_S. Taip grįžus tikriems
        duomenims skaičius nuslenka, o ne peršoka. Šviežiems duomenims - be pokyčių."""
        if value is None or not math.isfinite(value):
            self._shown.pop(key, None)
            return value
        prev = self._shown.get(key)
        last_stale = t if stale else (prev[2] if prev else -1e9)
        if prev is None or t < prev[1] or t - prev[1] > SMOOTH_GAP_S:
            self._shown[key] = (value, t, last_stale)
            return value
        pv, pt, _ = prev
        if t - last_stale < SLEW_HOLD_S:
            step = SLEW_S_PER_S * max(t - pt, 1 / 30)
            value = pv + max(-step, min(step, value - pv))
        self._shown[key] = (value, t, last_stale)
        return value

    def snapshot(self) -> Snapshot:
        f = self.frame
        snap = Snapshot(stats=dict(self.stats))
        if f is None:
            return snap
        m = self.session
        t = float(f.SessionTime)
        snap.connected = True
        snap.t = t
        snap.session_state = int(f.get("SessionState", 0))
        snap.flags = int(f.get("SessionFlags", 0))
        snap.time_remain = float(f.get("SessionTimeRemain", 0.0))
        snap.laps_remain = int(f.get("SessionLapsRemainEx", -1))
        snap.on_track = bool(f.IsOnTrack)
        snap.replay = bool(f.IsReplayPlaying)
        snap.watching = self.is_watching(f, m)
        g = f.IsInGarage
        # „garaže“ = ne savo mašinoje trasoje: garažo langas ARBA išlipus iš mašinos (žiūrint transliaciją)
        snap.in_garage = bool(g) or (not snap.on_track and not snap.replay)
        snap.garage_screen = bool(g)
        snap.session_type = m.session_type(f.SessionNum) if m else "race"
        snap.multiclass = bool(m and m.multiclass)
        snap.classes = m.classes if m else {}
        snap.track_length_m = self.track_m
        snap.league_id = m.league_id if m else 0
        snap.series_id = m.series_id if m else 0
        snap.weather = self.weather.state()
        snap.shift_rpm, snap.blink_rpm, snap.redline_rpm = self.shift_rpms(f)
        me = self.ref_car(f)
        snap.me = me
        own = m.drivers.get(m.driver_car_idx) if m else None
        # komandos mašinoje - vardas to, kas dabar vairuoja: ne aš, tai nežinomas
        snap.driver_name = own.name if own is not None and m.driver_user_id in (0, own.user_id) else ""

        race = snap.session_type == "race"
        if race and snap.session_state >= STATE_CHECKERED:
            self._finish_update(t)
        time_left = self._race_time(snap)

        # Standings perskaičiuojami ~2 Hz, relative - kiekvieną kartą
        cache = self._rows_cache
        if cache is None or not (0 <= t - cache[0] < self._standings_dt) or cache[2] != me:
            rows = self._standings(f, m, t, me, snap.session_type, snap.session_state)
            self._rows_cache = (t, rows, me)
        else:
            rows = cache[1]
        snap.cars = rows
        snap.relative = self._relative(f, t, me, rows, snap)
        k = self.saved_fuel
        self.player.saved = k[2:] if k and m and k[:2] == (m.track_key, m.car_path) else None
        snap.player = self.player.state(f, t, snap.laps_remain, time_left, race)
        if snap.player.tyre_compound >= 0 and m is not None:
            snap.player.tyre_wet = m.tire_wet(int(f.PlayerCarIdx), snap.player.tyre_compound, f.WeatherDeclaredWet)
        if race:
            self._race_laps_left(snap, rows, f, time_left)
        tm = self.trackmap
        snap.track_map = {"points": tm.points, "recording": tm.recording, "progress": tm.progress,
                          "partial": tm.partial() if tm.points is None else None}
        snap.track_name = m.track_name if m else ""
        snap.sectors = list(m.sectors) if m and m.sectors else [0.0, 1 / 3, 2 / 3]
        # SOF, sektorių palyginimas, boksų nuostoliai keičiasi retai - kartu su standings (~2 Hz)
        dc = self._derived
        if dc is None or dc[0] is not rows:
            dc = self._derived = (rows, self._sof(rows), self._battle(me, snap.relative, snap.sectors),
                                  self._pit_summary())
            dc = dc + (project_irating(rows) if race else {},)
            self._derived = dc
        snap.sof, snap.battle, snap.pit, snap.ir_change = dc[1], dc[2], dc[3], dc[4]
        snap.incident_limit = m.incident_limit if m else 0
        sd = m.sessions.get(f.SessionNum) if m else None
        snap.track_usage = sd.rubber if sd is not None else ""
        snap.track_key = m.track_key if m else ""
        snap.car_key = m.car_path if m else ""
        snap.my_sectors = self.my_sectors.state()
        pct = f.CarIdxLapDistPct
        snap.car_pct = None if pct is None else np.array(pct, dtype=np.float32)
        w, pl = snap.weather, snap.player
        if w is not None and w.valid and pl is not None:
            close = any(0 < r.gap < 1.0 for r in snap.relative if not r.is_me)
            # nežinomos padangos arba mašina lietaus padangų neturi: apie padangas tylim
            tyres = -1 if pl.tyre_wet is None or not (pl.tyre_wet or m.has_wets) else int(pl.tyre_wet)
            snap.rain_call = self.rain.update(t, w.wetness, w.trend, w.precipitation, tyres, pl.on_pit_road, close)
        return snap

    def shift_rpms(self, f) -> tuple:
        """(perjungimo, mirksėjimo, raudonos ribos) sūkiai; 0 = nežinoma. Telemetrijoje - šiai pavarai, YAML - bendri."""
        m = self.session

        def pick(live, desc):
            v = live if live is not None and math.isfinite(live) and live > 0 else desc
            return float(v) if v and math.isfinite(v) and v > 0 else 0.0
        return (pick(f.PlayerCarSLShiftRPM, m.shift_rpm if m else 0.0),
                pick(f.PlayerCarSLBlinkRPM, m.blink_rpm if m else 0.0), pick(None, m.redline_rpm if m else 0.0))

    @staticmethod
    def _race_time(snap) -> float:
        """Kiek liko lenktynių laiko; inf - ribos nėra arba SessionTimeRemain dabar reiškia ką kita:
        prieš žalią tai laikas iki starto (per parade -1), po finišo - iki sesijos uždarymo."""
        tr = snap.time_remain
        if snap.session_state not in (STATE_INVALID, STATE_RACING) or not tr < UNLIMITED_S:
            return math.inf
        if tr < 0:
            return math.inf if 0 <= snap.laps_remain < 30000 else 0.0
        return tr

    def _race_laps_left(self, snap, rows, f, time_left: float):
        """Likę ratai (pirmesnė iš ratų ir laiko ribų; laikas - pagal bendro lyderio tempą, ne savo) ir kuras iki finišo."""
        p = snap.player
        if p is None or not p.valid:
            return
        if snap.session_state >= STATE_CHECKERED:
            pl = f.PlayerCarIdx
            line = int(self.fin_lap[pl]) if pl is not None and 0 <= pl < MAX_CARS else -1
            left = 1.0 - p.lap_pct % 1.0
            if line >= 0 and np.isfinite(self.obs_prog[pl]):  # kitą kartą kirtęs liniją - jau finišavau
                left = min(1.0, max(0.0, line - float(self.obs_prog[pl])))
        else:
            if snap.session_state < STATE_RACING and not time_left < UNLIMITED_S:
                # starto rikiuotė: laikrodis dar nerodo lenktynių, bet jų trukmė jau žinoma iš sesijos aprašo
                desc = self.session.sessions.get(f.SessionNum) if self.session else None
                total = desc.time_s if desc is not None and desc.time_s > 0 else math.inf
                left = laps_left_timed(total, 0.0, p.pace_lap or p.saved_lap)
            else:
                left = self._timed_laps_left(rows, p, time_left)
            if 0 <= snap.laps_remain < 30000:
                by_laps = max(0.0, snap.laps_remain - p.lap_pct)
                left = by_laps if left is None else min(left, by_laps)
        if left is None:
            return
        p.race_laps_left = left
        if p.fuel_per_lap:
            p.fuel_to_finish = left * p.fuel_per_lap

    def _timed_laps_left(self, rows, p, time_left: float) -> float | None:
        if not time_left < UNLIMITED_S:
            return None
        my_lap = p.pace_lap or p.saved_lap
        me = next((r for r in rows if r.is_me), None)
        leader = rows[0] if rows else None
        lp = ll = None
        if time_left > 0:
            self._expire_lap = None
        elif leader is not None and np.isfinite(self.obs_prog[leader.idx]):
            # laikas baigėsi: lenktynės baigsis, kai lyderis kirs liniją (vėliavos dar galim nematyti)
            lead = float(self.obs_prog[leader.idx])
            if self._expire_lap is None:
                self._expire_lap = math.floor(lead) + 1
            if lead >= self._expire_lap:
                return 1.0 - p.lap_pct % 1.0
        if leader is not None and me is not None and leader.idx != me.idx and leader.progress >= 0:
            ll = leader.last_lap if leader.last_lap > 0 else 0.0
            if leader.best_lap > 0 and (ll <= 0 or ll > leader.best_lap * 1.05):
                ll = leader.best_lap * 1.01  # paskutinis ratas su boksais / incidentu - netinka
            lp = leader.progress % 1.0
        return laps_left_timed(time_left, p.lap_pct, my_lap, lp, ll or None)

    # ------------------------------------------------------------------
    # Boksai, SOF, sektoriai
    # ------------------------------------------------------------------
    def _pit_loss(self, c: int, t: float):
        """Kiek laiko kainavo sustojimas: boksų kelias, palyginus su tuo pačiu
        trasos ruožu ankstesniame rate."""
        start = self.pit_in.pop(c, None)
        if start is None:
            return
        prog_in, t_in = start
        prog_out, t_out = self.obs_prog[c], self.obs_t[c]
        if not (np.isfinite(prog_in) and np.isfinite(prog_out) and np.isfinite(t_in)):
            return
        a = self.time_at(c, prog_in - 1.0)
        b = self.time_at(c, prog_out - 1.0)
        if not (math.isfinite(a) and math.isfinite(b)) or b <= a:
            return
        total = (t_out - t_in) - (b - a)
        lane = total - float(self.pit_stationary[c])
        if 3.0 < total < 300.0:
            m = self.session
            cid = m.drivers[c].class_id if m and c in m.drivers else 0
            self.pit_losses.append((cid, total, max(0.0, lane)))
            del self.pit_losses[:-40]

    def _pit_summary(self) -> dict:
        if not self.pit_losses:
            return {"samples": 0, "lane_loss": None, "stop_loss": None}
        totals = sorted(x[1] for x in self.pit_losses)
        lanes = sorted(x[2] for x in self.pit_losses)
        return {"samples": len(totals), "lane_loss": lanes[len(lanes) // 2], "stop_loss": totals[len(totals) // 2]}

    @staticmethod
    def _sof(rows) -> dict:
        """iRacing stiprumo formulė (Strength of Field) kiekvienai klasei ir bendrai."""
        out = {}
        groups = {0: [r.irating for r in rows if r.irating > 0]}
        for r in rows:
            if r.irating > 0:
                groups.setdefault(r.class_id, []).append(r.irating)
        k = 1600.0 / math.log(2)
        for cid, irs in groups.items():
            if irs:
                s = sum(math.exp(-ir / k) for ir in irs)
                out[cid] = int(round(k * math.log(len(irs) / s)))
        return out

    def _sector_times(self, c: int, lap_n: int, bounds) -> list:
        ts = [self.time_at(c, lap_n + b) for b in bounds]
        return [ts[i + 1] - ts[i] if math.isfinite(ts[i]) and math.isfinite(ts[i + 1]) else None
                for i in range(len(ts) - 1)]

    def _battle(self, me: int, relative, sectors) -> list:
        """Sektorių palyginimas su artimiausiomis tos pačios klasės mašinomis priekyje ir už."""
        if me < 0 or not self.known[me] or not np.isfinite(self.obs_prog[me]):
            return []
        bounds = list(sectors) + [1.0]
        me_row = next((r for r in relative if r.is_me), None)
        if me_row is None:
            return []
        out = []
        for side in (1, -1):
            cands = [r for r in relative if not r.is_me and r.lap_rel == 0 and (r.gap > 0) == (side > 0)
                     and r.car.class_id == me_row.car.class_id]
            if not cands:
                continue
            rr = min(cands, key=lambda r: abs(r.gap))
            c = rr.idx
            my_lap = int(math.floor(self.obs_prog[me])) - 1
            his_lap = int(math.floor(self.obs_prog[c])) - 1
            mine = self._sector_times(me, my_lap, bounds)
            his = self._sector_times(c, his_lap, bounds)
            diff = [(a - b) if a is not None and b is not None else None for a, b in zip(mine, his)]
            out.append({"side": "ahead" if side > 0 else "behind", "idx": c, "number": rr.car.number,
                        "name": rr.car.name, "abbrev": rr.car.abbrev, "gap": rr.gap, "mine": mine,
                        "his": his, "diff": diff})
        return out

    # ------------------------------------------------------------------
    def _drivers(self, m):
        out = []
        for c in range(MAX_CARS):
            d = m.drivers.get(c) if m else None
            if m and (d is None or d.is_pace_car or d.is_spectator):
                continue
            if not m and not self.known[c]:
                continue
            out.append(c)
        return out

    def _make_row(self, c, m, me):
        d = m.drivers.get(c) if m else None
        if d is None:
            return CarRow(idx=c, number=str(c), name=f"#{c}", abbrev=f"#{c}", team="", class_id=0,
                          class_name="", class_color=0xFFDA59, brand={"short": "?", "color": "#808080"},
                          irating=0, license="", is_me=(c == me))
        return CarRow(idx=c, number=d.number, name=d.name, abbrev=d.abbrev, team=d.team,
                      class_id=d.class_id, class_name=d.class_name, class_color=d.class_color,
                      brand=d.brand, irating=d.irating, license=d.license, user_id=d.user_id, is_me=(c == me),
                      country=d.country, lic_color=d.lic_color, car_short=d.car_short)

    def _standings(self, f, m, t, me, stype, state):
        cars = self._drivers(m)
        if not cars:
            return []
        rows = {c: self._make_row(c, m, me) for c in cars}
        results = self._results(f, m)
        self._fill_flags(rows, f, t)
        self._fill_laps(rows, f, results)
        self._fill_state(rows, f, m, t, state)
        race = stype == "race"
        if race:
            order = self._race_order(cars, rows, f, m, results, state)
        else:
            order = sorted(cars, key=lambda c: (rows[c].best_lap <= 0, rows[c].best_lap or 1e9, rows[c].number))
        class_count = {}  # pozicijos (bendra ir klasės)
        for i, c in enumerate(order, 1):
            r = rows[c]
            r.pos = i
            class_count[r.class_id] = r.class_pos = class_count.get(r.class_id, 0) + 1
        if race:
            self._fill_changes(order, rows, m, state)
        self._mark_fastest(order, rows)
        if race:
            self._race_gaps(order, rows, t)
        else:
            self._best_gaps(order, rows)
        return [rows[c] for c in order]

    @staticmethod
    def _results(f, m) -> dict:
        """Sesijos rezultatai iš YAML: idx -> eilutė."""
        out = {}
        if m and f.SessionNum in m.sessions:
            for res in m.sessions[f.SessionNum].results:
                try:
                    out[int(res.get("CarIdx"))] = res
                except (TypeError, ValueError):
                    pass
        return out

    def _fill_flags(self, rows, f, t):
        """Kiekvienos mašinos vėliavos (juoda, meatball, mėlyna)."""
        cflags = self.player.car_flags if self.player.car_flags is not None else f.CarIdxSessionFlags
        if cflags is None:
            return
        rs = self.player._racing_since  # mėlyna nerodoma per pace / rolling start ir pirmas sekundes
        no_blue = rs is None or t - rs < BLUE_GRACE_S
        for c, r in rows.items():
            if c < len(cflags):
                r.flag_bits = int(cflags[c]) & (~FLAG_BLUE if no_blue else -1)

    def _fill_laps(self, rows, f, results):
        """Paskutinis, geriausias ratas, ratų skaičius ir paskutinių ratų istorija."""
        last = f.CarIdxLastLapTime
        best = f.CarIdxBestLapTime
        lap_done = f.CarIdxLapCompleted
        for c, r in rows.items():
            lv = float(last[c]) if last is not None and last[c] > 0 else 0.0
            bv = float(best[c]) if best is not None and best[c] > 0 else 0.0
            lp = int(lap_done[c]) if lap_done is not None and lap_done[c] >= 0 else 0
            res = results.get(c)
            if res is not None:
                try:
                    ft = float(res.get("FastestTime") or 0)
                    if ft > 0 and (bv <= 0 or ft < bv - 1e-4):
                        bv = ft
                    lp = max(lp, int(res.get("LapsComplete") or 0))
                except (TypeError, ValueError):
                    pass
            if bv > 0 and (self.best_seen[c] <= 0 or bv < self.best_seen[c]):
                self.best_seen[c] = bv
            bv = self.best_seen[c] if self.best_seen[c] > 0 else bv
            if lv > 0:
                self.last_seen[c] = lv
            lv = lv or float(self.last_seen[c])
            self.laps_seen[c] = max(int(self.laps_seen[c]), lp)
            lp = int(self.laps_seen[c])
            r.last_lap, r.best_lap, r.laps = lv, bv, lp
            if self.on_pit[c]:
                self._lap_pit.add(c)
            hist = self.lap_hist.setdefault(c, [])
            # naujas ratas: ratų skaičius padidėjo IR atsinaujino paskutinio rato laikas
            # (iRacing laiką kartais atnaujina kiek vėliau nei ratų skaičių)
            if lv > 0 and lp > 0 and (not hist or (lp > hist[-1][0] and abs(lv - hist[-1][1]) > 1e-4)):
                hist.append((lp, lv, c in self._lap_pit))
                self._lap_pit.discard(c)
                if self.on_pit[c]:
                    self._lap_pit.add(c)
                del hist[:-LAP_HIST]
            r.recent = tuple((lap_t, pit) for _, lap_t, pit in hist)

    def _fill_state(self, rows, f, m, t, state):
        """Vieta trasoje, boksai, padangos ir būsena (garage / out / pit / off / track)."""
        prog_est = self.est_progress(t)
        stale = self.is_stale(t)
        tires = f.CarIdxTireCompound
        declared = f.WeatherDeclaredWet
        halted = self.known & self.in_world & ~self.on_pit & ~stale & (t - self.obs_t > STOPPED_S) & \
            (state == STATE_RACING)
        for c, r in rows.items():
            r.progress = float(prog_est[c]) if np.isfinite(prog_est[c]) else -1.0
            r.in_pit = bool(self.on_pit[c])
            r.pit_stops = int(self.pit_stops[c])
            r.last_stop = self.last_stop.get(c)
            st = self.pit_in.get(c) if self.on_pit[c] else None
            r.pit_live = float(max(0.0, self._prev_proc_t - st[1])) if st is not None and self._prev_proc_t and \
                math.isfinite(st[1]) else 0.0
            r.laps_since_pit = int(self.lap_ctr[c] - self.pit_exit_lap[c]) if self.pit_exit_lap[c] >= 0 else None
            r.stale = bool(stale[c])
            r.tire = int(tires[c]) if tires is not None else 0
            r.tire_wet = m.tire_wet(c, r.tire, declared) if m and tires is not None else None
            r.stopped = bool(halted[c])
            surf = self.surface[c]
            if not self.known[c] or not self.in_world[c]:
                r.status = "garage" if self.known[c] or surf == SURF_NOT_IN_WORLD else "out"
            elif self.on_pit[c]:
                r.status = "pit"
            elif surf == SURF_OFF_TRACK and np.isfinite(self.off_since[c]) and \
                    self._prev_proc_t - self.off_since[c] >= OFF_MIN_S:
                r.status = "off"
            else:
                r.status = "track"

    def _race_order(self, cars, rows, f, m, results, state) -> list:
        """Lenktynių tvarka: prieš startą - gridas, trasoje - pagal progresą, po finišo - iRacing pozicijos."""
        ipos = f.CarIdxPosition
        grid = m.grid if m else {}

        def key(c):
            r = rows[c]
            if state < STATE_RACING and grid:  # rikiuojantis į gridą iRacing pozicijos dar netikros
                p = grid.get(c, 0)
                return (0, p, 0.0) if p > 0 else (1, 999, float(r.number or 0) if str(r.number).isdigit() else 0.0)
            if state < STATE_RACING or state >= STATE_CHECKERED:
                p = int(ipos[c]) if ipos is not None and ipos[c] > 0 else 0
                if p == 0 and c in results:
                    p = int(results[c].get("Position") or 0)
                if p > 0:
                    return (0, p, 0.0)
            # be oficialios pozicijos - po tų, kurie ją turi (kitaip nebaigęs atsidurtų P1)
            if self.known[c] and r.progress >= 0:
                if self.fin_done[c]:
                    return (1, -float(self.fin_lap[c]), float(np.nan_to_num(self.fin_t[c], nan=1e9)))
                return (1, -r.progress, 0.0)
            p = int(results.get(c, {}).get("Position") or 999)
            return (2, p, 0.0)
        return sorted(cars, key=key)

    def _fill_changes(self, order, rows, m, state):
        """Pozicijų pokytis nuo starto ir per ratą."""
        if state >= STATE_RACING and not self._race_started and m:
            self._race_started = True
            self.start_class_pos = self._start_positions(order, rows, m.grid)
        for c in order:
            r = rows[c]
            if c in self.start_class_pos:
                r.pos_change_start = self.start_class_pos[c] - r.class_pos
            prev = self.lap_pos.get(c)
            if prev is None or prev[0] != r.laps:
                if prev is not None:
                    self.pos_change_lap[c] = prev[1] - r.class_pos
                self.lap_pos[c] = (r.laps, r.class_pos)
            r.pos_change_lap = self.pos_change_lap.get(c, 0)

    @staticmethod
    def _mark_fastest(order, rows):
        """Greičiausi ratai klasėse ir asmeniniai rekordai."""
        fastest = {}
        for c in order:
            r = rows[c]
            if r.best_lap > 0 and (r.class_id not in fastest or r.best_lap < fastest[r.class_id]):
                fastest[r.class_id] = r.best_lap
        for c in order:
            r = rows[c]
            fb = fastest.get(r.class_id)
            r.best_is_fastest = bool(fb and r.best_lap > 0 and abs(r.best_lap - fb) < 1e-4)
            r.last_is_pb = r.last_lap > 0 and abs(r.last_lap - r.best_lap) < 1e-4
            r.last_is_fastest = r.last_is_pb and r.best_is_fastest

    @staticmethod
    def _best_gaps(order, rows):
        """Ne lenktynės: skirtumas pagal geriausią ratą klasėje."""
        leader, prev = {}, {}
        for c in order:
            r = rows[c]
            if r.best_lap <= 0:
                continue
            lb = leader.setdefault(r.class_id, r.best_lap)
            r.gap = r.best_lap - lb if r.best_lap != lb else None
            pb = prev.get(r.class_id)
            r.interval = (r.best_lap - pb) if pb else None
            prev[r.class_id] = r.best_lap

    def _start_positions(self, order, rows, grid) -> dict:
        """Starto pozicijos klasėje: matėm startą - kaip rikiavosi; programa įjungta vėliau - pagal gridą."""
        if self._pre_green or not grid:
            return {c: rows[c].class_pos for c in order}
        out, count = {}, {}
        for c in sorted((c for c in order if grid.get(c, 0) > 0), key=grid.get):
            cid = rows[c].class_id
            out[c] = count[cid] = count.get(cid, 0) + 1
        return out

    def _race_gaps(self, order, rows, t):
        # Grupės pagal klasę: lyderis ir priekyje esantis tos pačios klasės
        leader = {}
        ahead = {}
        prev_in_class = {}
        for c in order:
            cid = rows[c].class_id
            leader.setdefault(cid, c)
            ahead[c] = prev_in_class.get(cid)
            prev_in_class[cid] = c
        valid = [c for c in order if self.known[c] and np.isfinite(self.obs_prog[c])]
        if not valid:
            return
        cars = np.array(valid, dtype=np.int64)
        my_prog = self.obs_prog[cars]
        my_t = self.base_time(t)[cars]
        stale = self.is_stale(t)
        prog_est = self.est_progress(t)
        done = self.fin_done if self._saw_racing else np.zeros(MAX_CARS, dtype=bool)
        if done.any():  # baigusios lenktynes mašinos: gap'as toks, koks buvo ant finišo linijos
            prog_est = np.where(done, self.fin_lap, prog_est)
            my_prog = np.where(done[cars], self.fin_lap[cars], my_prog)
            my_t = np.where(done[cars], self.fin_t[cars], my_t)
        lead = np.array([leader[rows[c].class_id] for c in valid], dtype=np.int64)
        ahd = np.array([ahead[c] if ahead[c] is not None else c for c in valid], dtype=np.int64)
        # laikas, kai lyderis / priekinis buvo mano paskutinėje patikimoje vietoje
        tl = self._time_at_many(lead, my_prog)
        ta = self._time_at_many(ahd, my_prog)
        for i, c in enumerate(valid):
            r = rows[c]
            fin = bool(done[c])
            L = int(lead[i])
            if L == c:
                r.gap = None
            else:
                laps = _whole_laps(prog_est[L] - prog_est[c])
                if done[L] and not fin and (not self.in_world[c] or t - self.obs_t[c] > 10.0):
                    laps = max(laps, int(self.fin_lap[L] - math.floor(prog_est[c])))  # nebaigė
                if laps >= 1:
                    r.gap, r.gap_laps = None, laps
                else:
                    r.gap = self._race_gap((c, "L", L), my_t[i] - tl[i], fin, r, prog_est, t, stale)
            A = ahead[c]
            if A is None:
                r.interval = None
            else:
                laps = _whole_laps(prog_est[A] - prog_est[c])
                if laps >= 1:
                    r.interval, r.interval_laps = None, laps
                else:
                    r.interval = self._race_gap((c, "A", A), my_t[i] - ta[i], fin, r, prog_est, t, stale)
            if r.gap is not None and r.gap < 0:
                r.gap = 0.0
            if r.interval is not None and r.interval < 0:
                r.interval = 0.0

    def _race_gap(self, key, g, fin: bool, r, prog_est, t, stale):
        c, _, other = key
        if fin and np.isfinite(g):
            self._fin_gap[key] = float(g)
        elif self._flagged and not np.isfinite(g) and key not in self._fin_gap and key in self._shown:
            self._fin_gap[key] = self._shown[key][0]  # pravažiavo jau sustojusį lyderį: paskutinis tikras gap'as
        if fin or (self._flagged and not np.isfinite(g) and key in self._fin_gap):
            return self._fin_gap.get(key)
        if not np.isfinite(g):
            g = self._fallback_gap(other, c, prog_est)
            r.approx = True
        return self._smooth(key, g, t, bool(stale[c] or stale[other]))

    def _fallback_gap(self, a, b, prog_est):
        """Kai istorijos dar nėra (startas, prisijungėm vėliau): atstumas ×
        rato laikas. Apytiksliai (UI rodo „~“), bet stabilu - nešokinėja,
        kai greitis keičiasi."""
        d = prog_est[a] - prog_est[b]
        if not np.isfinite(d):
            return None
        lap = self._typical_lap(b)
        return d * lap if lap else None

    def _typical_lap(self, c):
        f = self.frame
        if f is not None and f.CarIdxBestLapTime is not None and f.CarIdxBestLapTime[c] > 0:
            return float(f.CarIdxBestLapTime[c])
        m = self.session
        if m and c in m.drivers and m.drivers[c].class_est_lap:
            return m.drivers[c].class_est_lap
        if self.speed[c] * self.track_m > 20.0:
            return 1.0 / self.speed[c]
        return None

    # ------------------------------------------------------------------
    REL_N = 15  # kiek mašinų priekyje / už nugaros paruošiama Relative valdikliams

    def _relative(self, f, t, me, rows, snap, n_ahead=REL_N, n_behind=REL_N):
        if me < 0 or not self.known[me] or not np.isfinite(self.obs_prog[me]):
            return []
        by_idx = {r.idx: r for r in rows}
        # paprasti Python skaičiai: čia skaičiuojama po vieną mašiną, o numpy skaliarai kelis kartus lėtesni
        prog_est = self.est_progress(t).tolist()
        stale = self.is_stale(t).tolist()
        known, in_world = self.known.tolist(), self.in_world.tolist()
        self._base = self.base_time(t).tolist()
        self._obs = self.obs_prog.tolist()
        my_pct = prog_est[me] % 1.0
        cand = []
        for r in rows:
            c = r.idx
            if c == me or not known[c] or not in_world[c] or not math.isfinite(prog_est[c]):
                continue
            off = ((prog_est[c] % 1.0) - my_pct + 0.5) % 1.0 - 0.5
            cand.append((off, c))
        ahead = sorted([x for x in cand if x[0] > 0])[:n_ahead]
        behind = sorted([x for x in cand if x[0] <= 0], reverse=True)[:n_behind]
        out = []
        race = snap.session_type == "race"
        my_lap_time = self._lap_time(me)
        laps_left = self._laps_left(snap, my_lap_time)
        my_lap, my_point = math.floor(self._obs[me]), math.floor(self._obs[me] * self.P)
        for off, c in list(reversed(ahead)) + [(0.0, me)] + behind:
            r = by_idx.get(c)
            if r is None:
                continue
            if c == me:
                out.append(RelRow(idx=c, car=r, gap=0.0, distance=0.0, lap_rel=0, is_me=True))
                continue
            gap, gap_ago = self._pair_gap(me, c, off)
            approx = False
            if gap is None or not math.isfinite(gap):
                lap = self._typical_lap(me)
                gap = off * lap if lap else 0.0
                gap_ago = None
                approx = True
            shown = self._smooth((c, "R", me), gap, t, stale[c] or stale[me])
            if (shown > 0) != (off > 0):  # persikėlė į kitą pusę: ženklas visada pagal vietą
                self._shown.pop((c, "R", me), None)
                shown = gap
            lap_rel = 0
            if race:
                d = prog_est[c] - prog_est[me] - off
                lap_rel = round(d)
            row = RelRow(idx=c, car=r, gap=shown, distance=off, lap_rel=lap_rel, stale=stale[c], approx=approx)
            if gap_ago is not None and math.isfinite(gap_ago) and (gap_ago > 0) == (gap > 0):
                # Tikslus: gap'as dabar ir toje pačioje vietoje prieš vieną ratą
                row.delta = abs(gap) - abs(gap_ago)
                row.delta_exact = True
            self._delta(row, my_point, my_lap_time, laps_left)
            self._lap_sampled_delta(row, my_lap)
            if off <= 0:
                row.eta = self._eta_to(c, prog_est[c], my_pct)
            out.append(row)
        return out

    def _lap_sampled_delta(self, row: RelRow, my_lap: int):
        """Delta kartą per ratą: pirmoji žinoma reikšmė po to, kai kertu liniją, laikoma iki kito kirtimo.
        Jei mašina persikelia į kitą pusę (aplenkė / aplenkiau) - imama nauja reikšmė."""
        side = 1 if row.gap >= 0 else -1
        h = self._lap_delta.get(row.idx)
        if (h is None or h[0] != my_lap or h[1] != side) and row.delta is not None:
            h = (my_lap, side, row.delta, row.delta_exact)
            self._lap_delta[row.idx] = h
        if h is not None and h[1] == side:
            row.delta_lap, row.delta_lap_exact = h[2], h[3]

    def _eta_to(self, c: int, c_prog: float, target_pct: float) -> float | None:
        """Po kiek sekundžių mašina c pasieks trasos vietą target_pct: kiek tą pačią atkarpą
        ji važiavo praėjusį ratą (tikslu ir posūkiuose), o jei istorijos nėra - pagal jos greitį."""
        if not math.isfinite(c_prog):
            return None
        d = (target_pct - (c_prog % 1.0)) % 1.0
        lap = self._typical_lap(c)
        cap = d * lap * 1.15 if lap else math.inf  # praėjęs ratas su boksais, išvažiavimu ar geltona - netinka
        a = self.time_at(c, c_prog - 1.0)
        b = self.time_at(c, c_prog + d - 1.0)
        dt, ref = b - a, None
        if dt > cap:  # lėtas ruožas ar sustojimas? Atimam, kiek stovėjo, ir lyginam su įprastu viso lauko laiku
            dt -= self._lost_between(c, c_prog - 1.0, d)
            ref = self._ref_time(c_prog % 1.0, d)
            cap = max(cap, 1.3 * ref) if ref else cap
        if 0 < dt <= cap:
            return dt
        ref = ref or self._ref_time(c_prog % 1.0, d)
        if ref:
            return ref
        v = float(self.speed[c])
        if v * self.track_m > 5.0:
            return float(min(d / v, cap))
        return float(d * lap) if lap else None

    def _lost_between(self, c: int, prog: float, d: float) -> float:
        a, b = math.floor(prog * self.P), math.ceil((prog + d) * self.P)
        sa, sb = a % self.R, b % self.R
        ok = self.hist_n[c, sa] == a and self.hist_n[c, sb] == b
        return float(self.hist_l[c, sb] - self.hist_l[c, sa]) if ok else 0.0

    def _ref_time(self, pct: float, d: float) -> float | None:
        """Per kiek laukas įprastai nuvažiuoja rato dalį d nuo vietos pct (None - ruožai dar nepažįstami)."""
        P, ref = self.P, self.ref_dt
        x, y = pct * P, (pct + d) * P
        i, j = math.floor(x), math.floor(y)
        seg = [ref[(k + 1) % P] for k in range(i, j + 1)]
        if not all(seg):
            return None
        return sum(seg) - (x - i) * seg[0] - (j + 1 - y) * seg[-1]

    def _pair_gap(self, me, c, off):
        """Gap'as sekundėmis tarp manęs ir c toje pačioje vietoje trasoje.

        Grąžina (gap dabar, gap toje pačioje vietoje prieš ratą). + = c priekyje.
        """
        base, obs = self._base, self._obs
        my_prog, my_t = obs[me], base[me]
        c_prog, c_t = obs[c], base[c]
        d = ((c_prog % 1.0) - (my_prog % 1.0)) % 1.0 if off > 0 else ((my_prog % 1.0) - (c_prog % 1.0)) % 1.0
        if abs(d - abs(off)) > 0.5:  # beveik greta, o paskutinis stebėjimas dar kitoje pusėje: būtų viso rato gap'as
            return None, None
        if off > 0:  # c priekyje: kada c buvo mano paskutinėje patikimoje vietoje
            target = c_prog - d
            tc = self.time_at(c, target)
            if not math.isfinite(tc) or my_t <= tc:
                return None, None
            return self._moving_gap(c, target, my_t, my_t - tc, off), self._gap_ago(c, target, me, my_prog)
        # c už manęs: kada aš buvau c paskutinėje patikimoje vietoje
        target = my_prog - d
        tm = self.time_at(me, target)
        if not math.isfinite(tm) or c_t < tm:
            return None, None
        return -self._moving_gap(me, target, c_t, c_t - tm, off), -self._gap_ago(me, target, c, c_prog)

    def _lost_now(self, c: int) -> float:
        """Kiek mašina iki dabar sugaišo, įskaitant dar nebaigtą ruožą (jei joje stovi)."""
        n = self.cross_n[c]
        if n < 0 or n != math.floor(self._obs[c] * self.P):
            return self.lost[c]
        return self.lost[c] + self._excess(self._base[c] - self.cross_t[c], (n + 1) % self.P)

    def _moving_gap(self, front: int, target: float, t: float, raw: float, off: float) -> float:
        """Gap'as be priekinės mašinos sugaišto laiko tarp target (kur yra galinė) ir jos dabartinės vietos."""
        x = target * self.P
        n0 = math.floor(x)
        s0, now = n0 % self.R, self._lost_now(front)
        if self.loss_n[front] <= n0 and now == self.lost[front]:
            return raw  # nuo tada nestovėjo
        l0 = float(self.hist_l[front, s0])
        if now - l0 <= 1e-9:
            return raw
        # laikrodis, kuris priekinei mašinai stovint nestovi: laikas - sugaišta
        v0 = float(self.hist_t[front, s0]) - l0
        s1 = (n0 + 1) % self.R
        if self.hist_n[front, s1] == n0 + 1:
            v1, w = float(self.hist_t[front, s1] - self.hist_l[front, s1]), x - n0
        else:
            v1, w = self._base[front] - now, (x - n0) / max(self._obs[front] * self.P - n0, 1e-9)
        gap = (t - now) - (v0 + min(w, 1.0) * (v1 - v0))
        return min(raw, max(gap, abs(off) * self.track_m / MAX_SPEED_MS))

    def _gap_ago(self, front: int, target: float, rear: int, rear_prog: float) -> float:
        """Tas pats gap'as toje pačioje vietoje prieš ratą (vėl be priekinės sugaišto laiko)."""
        t_rear, t_front = self.time_at(rear, rear_prog - 1.0), self.time_at(front, target - 1.0)
        raw = t_rear - t_front
        n0 = math.floor((target - 1.0) * self.P)
        if self.loss_n[front] <= n0:
            return raw
        l0 = self.hist_l[front, n0 % self.R]
        if not raw > 0 or self.hist_l[front, (n0 + self.P) % self.R] - l0 <= 1e-9:
            return raw
        s = np.arange(n0, n0 + self.P + 1) % self.R  # stovėjo per tą ratą: kiek iki t_rear?
        k = int(np.count_nonzero(self.hist_t[front, s] <= t_rear))
        return max(0.0, raw - float(self.hist_l[front, s[max(k - 1, 0)]] - l0))

    def _delta(self, row: RelRow, my_point: int, lap_time: float | None, laps_left: float | None):
        """Atsarginis delta: kai istorijoje dar nėra viso rato, nuolydis iš
        paskutinių gap'o reikšmių. Tikslų delta nustato _relative."""
        if row.delta_exact:
            self._laps_to_catch(row, laps_left)
            return
        h = self._rel_hist.get(row.idx)
        side = 1 if row.gap >= 0 else -1
        if h is None or h[0] != side:
            h = [side, {}, None, None]  # pusė, {taškas: |gap|}, talpyklos taškas, (delta, tikslus)
            self._rel_hist[row.idx] = h
        q = h[1]
        g = abs(row.gap)
        if h[2] != my_point:  # skaičiuojam tik kai pasiekiam naują tašką
            h[2] = my_point
            q.setdefault(my_point, g)
            if len(q) > self.P * 2 + 4:
                for p in [p for p in q if p < my_point - self.P - 2]:
                    del q[p]
            target = my_point - self.P
            old = q.get(target)
            if old is None:
                old = q.get(target + 1, q.get(target - 1))
            if old is not None:
                h[3] = (q[my_point] - old, True)
            elif len(q) >= 8:
                h[3] = (_slope_per_lap(q, self.P), False)
            else:
                h[3] = None
        if h[3] is not None and h[3][0] is not None:
            row.delta, row.delta_exact = h[3]
        self._laps_to_catch(row, laps_left)

    @staticmethod
    def _laps_to_catch(row: RelRow, laps_left):
        if row.delta is not None and row.delta < -0.05:
            row.laps_to_catch = abs(row.gap) / -row.delta
            if laps_left is not None:
                row.catchable = row.laps_to_catch <= laps_left

    def _lap_time(self, c):
        f = self.frame
        if f is not None and f.CarIdxLastLapTime is not None and f.CarIdxLastLapTime[c] > 0:
            return float(f.CarIdxLastLapTime[c])
        if self.speed[c] > 0:
            return 1.0 / self.speed[c]
        m = self.session
        if m and c in m.drivers and m.drivers[c].class_est_lap:
            return m.drivers[c].class_est_lap
        return None

    def _laps_left(self, snap, lap_time):
        if snap.session_type != "race":
            return None
        left = [float(snap.laps_remain)] if 0 <= snap.laps_remain < 30000 else []
        time_left = self._race_time(snap)
        if lap_time and 0 < time_left < UNLIMITED_S:
            left.append(time_left / lap_time)
        return min(left, default=None)


def _whole_laps(d) -> int:
    """Kiek pilnų ratų skiria; nežinoma pozicija (NaN, mašina dar nematyta) = 0."""
    return int(math.floor(d + 1e-6)) if np.isfinite(d) else 0


def _slope_per_lap(q: dict, P: int):
    """Tiesinės regresijos nuolydis (s per ratą), be numpy - masyvai maži."""
    n = len(q)
    xs = list(q.keys())
    if max(xs) - min(xs) < P * 0.25:
        return None
    ys = list(q.values())
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx <= 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return sxy / sxx * P
