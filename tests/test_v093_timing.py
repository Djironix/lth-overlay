"""v0.9.3: laikų variklio klaidų regresijos testai."""
import io
import json
import math
import os
import sys
import zipfile

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from lth_timing.engine import Snapshot, TimingEngine  # noqa: E402
from lth_timing.engineer import Engineer  # noqa: E402
from lth_timing.frame import Frame  # noqa: E402
from lth_timing.player import PlayerTracker  # noqa: E402
from lth_timing.sessioninfo import build_model, parse_yaml  # noqa: E402
from lth_timing.sim import SimRace  # noqa: E402


# ---------------------------------------------------------------- 14: laikų formatas
def test_lap_time_rounds_before_splitting():
    from lth_timing.engineer import fmt_lap
    from lth_timing.fmt import lap_time
    from lth_timing.telemetry import fmt
    assert lap_time(119.9996) == fmt(119.9996) == fmt_lap(119.9996) == "2:00.000"
    assert lap_time(83.456) == "1:23.456" and lap_time(83.44, 1) == "1:23.4" and lap_time(83.6, 0) == "1:24"
    assert lap_time(59.96, 1) == "1:00.0" and lap_time(3725.5) == "1:02:05.500" and lap_time(3599.9999) == "1:00:00.000"
    assert lap_time(59.12) == "0:59.120" and lap_time(59.12, minutes=False) == fmt(59.12) == "59.120"
    for bad in (None, math.nan, math.inf, -1.0, 0, "x"):
        assert lap_time(bad) == "" and fmt(bad) == "–" and fmt_lap(bad) == "-"


# ---------------------------------------------------------------- pagalbiniai
ME_FLAG = 0x20


def new(n=6, **k):
    sim = SimRace(n_cars=n, events=False, **k)
    eng = TimingEngine()
    eng.set_session(sim.model)
    return sim, eng


def run(sim, eng, secs, mod=None, each=None):
    """Sukasi secs sekundžių; snapshot 10 kartų per sekundę (kaip programoje)."""
    snap = None
    for i in range(int(round(secs * 60))):
        f = sim.step()
        if mod:
            mod(f)
        eng.update(f)
        if i % 6 == 5:
            snap = eng.snapshot()
            if each:
                each(snap)
    return snap


def row(snap, idx):
    return next((r for r in snap.relative if r.idx == idx), None)


def car(snap, idx):
    return next(r for r in snap.cars if r.idx == idx)


def put(sim, c, behind_me):
    """Pastato mašiną c tiek rato už manęs (neigiama - priekyje)."""
    sim.prog[c] = sim.prog[sim.me] - behind_me
    sim.reported = sim.prog.copy()


def brake(sim, eng, c, each=None):
    """Mašina c per ~2 s sustoja stabdydama (kaip tikroje avarijoje), tada stovi."""
    noise = float(sim.lap_noise[c])
    for k in range(20):
        sim.lap_noise[c] = noise * (1 - k / 20)
        run(sim, eng, 0.1, each=each)
    sim.lap_noise[c] = noise
    sim.stop_until[c] = sim.t + 1e6


def travel_time(sim, c, a, b):
    """Per kiek c praėjusį ratą nuvažiavo nuo a iki b (tikra trajektorija)."""
    p = np.array([x[c] for x in sim.traj_p])
    return float(np.interp(b, p, sim.traj_t) - np.interp(a, p, sim.traj_t))


def frame(**v):
    return Frame(v)


# ---------------------------------------------------------------- 1: gap'as po sustojimo
@pytest.mark.parametrize("stop", [8, 30])
def test_relative_gap_after_my_stop_is_the_time_to_reach_me(stop):
    sim, eng = new()
    run(sim, eng, 250)
    me = sim.me
    put(sim, 0, stop / 95 + 0.06)
    run(sim, eng, 130)
    sim.stop_until[me], sim.on_pit[me] = sim.t + stop, True
    run(sim, eng, stop + 4)  # 4 s rieda boksų gatve
    sim.on_pit[me] = False
    seen = []

    def check(s):
        r = row(s, 0)
        true = travel_time(sim, 0, sim.prog[0] - 1, sim.prog[0] - 1 + (sim.prog[me] - sim.prog[0]) % 1.0)
        assert r.gap < 0 and r.distance < 0
        seen.append((-r.gap, true, r.eta))
    run(sim, eng, 12, each=check)
    for gap, true, eta in seen[5:]:
        assert abs(gap - true) < 1.5 + 0.1 * true, (gap, true)
        assert abs(eta - true) < 1.0 + 0.1 * true, (eta, true)
    assert max(abs(a[0] - b[0]) for a, b in zip(seen, seen[1:])) < 0.6  # nešokinėja


def test_stopped_car_ahead_gap_and_engineer():
    sim, eng = new()
    run(sim, eng, 250)
    put(sim, 0, -0.45)
    run(sim, eng, 100)
    gaps, said, eng2 = [], [], Engineer()
    done = []

    def look(s):
        for m in eng2.update(s, None):
            if m.kind == "slow_car" and not any(x is m for x in said):
                said.append(m)
        r = row(s, 0)
        if r.distance < 0 and gaps:
            done.append(1)
        dist = r.distance * s.track_length_m
        if not done and 5 < dist < 350:
            gaps.append((r.gap, dist, s.player.speed))
            assert r.gap > 0
    brake(sim, eng, 0, look)  # stovi ant trasos (ne „off“)
    while not done and sim.t < 600:
        run(sim, eng, 1, each=look)
    assert len(gaps) > 20
    for gap, dist, v in gaps:  # 1,5-2 kartų ribose nuo atstumo mano greičiu, o ne +48 s
        assert gap < 2.2 * dist / v + 1.0 and gap > 0.3 * dist / v - 0.1, (gap, dist, v)
    assert max(b[0] - a[0] for a, b in zip(gaps, gaps[1:])) < 0.3  # artėjant tik mažėja
    assert said, "stovinti mašina priekyje: žinutės nebuvo"
    assert float(said[0].text.split(", ")[1].rstrip("s")) > 3.0  # laiku, ne prieš pat nosį


def test_clean_race_gaps_untouched():
    sim, eng = new(24, multiclass=True)
    wrong = []

    def check(s):
        for r in s.relative:
            if not r.is_me and r.distance and (r.gap > 0) != (r.distance > 0):
                wrong.append((s.t, r.idx, r.gap, r.distance))
            if not r.is_me and abs(r.distance) < 0.1 and abs(r.gap) > 30:
                wrong.append((s.t, r.idx, r.gap, r.distance))
    run(sim, eng, 420, each=check)
    assert not wrong, wrong[:3]
    assert not any(eng.lost)  # sugaišto laiko nėra -> gap'ai lygiai tokie patys kaip iki 0.9.3


def test_gap_side_never_flips_while_cars_are_side_by_side():
    sim, eng = new(40, multiclass=True, seed=11)
    bad = []

    def check(s):
        bad.extend((s.t, r.idx, r.gap) for r in s.relative if abs(r.distance) < 0.02 and abs(r.gap) > 20)
    run(sim, eng, 900, each=check)  # senas kodas čia parodydavo +93 s mašinai šalia
    assert not bad, bad


# ---------------------------------------------------------------- 3, 4: likę ratai
@pytest.mark.parametrize("multiclass", [False, True])
def test_timed_race_last_lap(multiclass):
    sim, eng = new(12, multiclass=multiclass)
    run(sim, eng, 500)
    me, lead = sim.me, int(np.argmax(sim.prog))
    line, end = math.floor(sim.prog[lead]) + 1, []
    my_line = []

    def mod(f):
        if not end and sim.prog[lead] % 1 > 0.95:
            end.append(sim.t + 0.5)
        f.values["SessionTimeRemain"] = max(0.0, end[0] - sim.t) if end else 60.0
        if sim.prog[lead] >= line:
            f.values["SessionState"] = 5
            f.values["SessionTimeRemain"] = 243.0  # iRacing po finišo skaičiuoja laiką iki uždarymo
            if not my_line:
                my_line.append(math.floor(sim.prog[me]) + 1)
    seen = []

    def each(s):
        if my_line:
            seen.append((sim.prog[me], s.player.race_laps_left, s.player.fuel_to_finish, s.player.fuel_per_lap))
    while not (my_line and sim.prog[me] > my_line[0] + 0.1):
        run(sim, eng, 1, mod, each)
    assert seen[0][1] < 1
    for prog, left, fuel, per_lap in seen:
        true = max(0.0, my_line[0] - prog)
        assert abs(left - true) < 0.01, (prog, left, true)
        assert abs(fuel - left * per_lap) < 1e-6


def test_time_left_only_counts_while_racing_and_the_smaller_limit_wins():
    sim, eng = new(10)
    run(sim, eng, 400)

    def left(**v):
        return run(sim, eng, 1, lambda f: f.values.update(v)).player.race_laps_left
    both = left(SessionLapsRemainEx=30, SessionTimeRemain=300.0)
    assert 2.0 < both < 4.5
    pct = sim.prog[sim.me] % 1
    assert abs(left(SessionLapsRemainEx=2, SessionTimeRemain=2000.0) - (2 - pct)) < 0.05
    assert left(SessionLapsRemainEx=20, SessionTimeRemain=604800.0) > 18  # laiko ribos nėra
    assert left(SessionLapsRemainEx=20, SessionTimeRemain=-1.0) > 18
    assert left(SessionTimeRemain=604800.0) is None
    assert left(SessionTimeRemain=float("nan")) is None
    assert left(SessionState=3, SessionTimeRemain=-1.0) is None  # parade: laiko dar nežinom


def test_engineer_ignores_countdowns_outside_the_race():
    for state, said in ((1, False), (4, True), (5, False)):
        e = Engineer()
        s = Snapshot(t=10.0, session_type="race", session_state=state, time_remain=200.0)
        assert bool([m for m in e.update(s, None) if m.kind == "time"]) is said


# ---------------------------------------------------------------- 5: perjungimo lemputė
YAML = """---
WeekendInfo:
 TrackID: 1
 TrackLength: 4.10 km
 SubSessionID: %(sub)d
DriverInfo:
 DriverCarIdx: 0
 DriverCarRedLine: 8000.000
 DriverCarSLFirstRPM: 6000.000
 DriverCarSLShiftRPM: 7300.000
 DriverCarSLLastRPM: 7500.000
 DriverCarSLBlinkRPM: 7900.000
%(tires)s Drivers:
 - CarIdx: 0
   UserName: A
   CarPath: ferrari296gt3
   CarClassID: 1
 - CarIdx: 1
   UserName: B
   CarPath: ferrari296gt3
   CarClassID: 1
 - CarIdx: 2
   UserName: C
   CarPath: dallarap217
   CarClassID: 2
"""


def model(tires=(), sub=7):
    t = " DriverTires:\n" + "".join(f" - TireIndex: {i}\n   TireCompoundType: {n}\n" for i, n in enumerate(tires))
    return build_model(parse_yaml(YAML % {"sub": sub, "tires": t if tires else ""}))


def _dash(pct=0.94):
    from lth_overlays.widgets.car import DashWidget

    class Dash:
        cfg = {"shift_pct": pct}
        _view, _car, _rpm_max = None, None, 0.0
        fast_tick = DashWidget.fast_tick

        def __getattr__(self, name):
            v = getattr(DashWidget, name)
            return v.__get__(self) if callable(v) else v
    return Dash()


def _light(dash, m, rpm, **live):
    timing = TimingEngine()
    timing.set_session(m)
    timing.frame = frame(RPM=rpm, Speed=50.0, Gear=4, **live)
    dash.fast_tick(timing)
    return dash._view[4] == 2


def test_shift_light_uses_iracing_shift_rpm():
    d, m = _dash(), model()
    assert (m.shift_rpm, m.blink_rpm, m.redline_rpm) == (7300.0, 7900.0, 8000.0)
    assert not _light(d, m, 6500.0) and not _light(d, m, 7250.0) and _light(d, m, 7310.0)
    assert not _light(d, m, 7310.0, PlayerCarSLShiftRPM=7600.0) and _light(d, m, 7650.0, PlayerCarSLShiftRPM=7600.0)
    assert _light(_dash(0.85), m, 6700.0) and not _light(_dash(0.98), m, 7400.0)
    assert _light(_dash(1.0), m, 7900.0)  # kad ir kaip vėlinama - iki mirksėjimo / raudonos ribos
    m.shift_rpm = m.blink_rpm = 0.0  # tik raudona riba
    assert not _light(_dash(), m, 7400.0) and _light(_dash(), m, 7600.0)
    snap = TimingEngine()
    snap.set_session(model())
    snap.update(frame(SessionTime=1.0, SessionNum=0, PlayerCarIdx=0, CarIdxLapDistPct=np.full(128, -1.0)))
    s = snap.snapshot()
    assert (s.shift_rpm, s.blink_rpm, s.redline_rpm) == (7300.0, 7900.0, 8000.0)


def test_shift_light_without_data_resets_with_the_car():
    d = _dash()
    a, b = model(), model()
    for m in (a, b):
        m.shift_rpm = m.blink_rpm = m.redline_rpm = 0.0
    b.car_path = "legends"
    assert _light(d, a, 11000.0)
    assert not _light(d, a, 7500.0)
    assert _light(d, b, 7500.0)  # kita mašina: 11000 nebegalioja
    assert not _light(d, b, math.nan) and d._view[3] == 0


# ---------------------------------------------------------------- 6: padangos
def test_tyre_compounds_come_from_the_session():
    usual, indy, single = model(("Hard", "Wet")), model(("Primary", "Alternate", "Wet")), model(("AllPurpose",))
    assert usual.tire_wet(0, 1) is True and usual.tire_wet(1, 0) is False and usual.has_wets
    assert indy.tire_wet(0, 1) is False and indy.tire_wet(0, 2) is True and indy.tire_wet(0, 5) is None
    assert single.tire_wet(0, 0) is False and not single.has_wets
    # kitos klasės mašina ar nežinomos padangos: 1 = lietaus tik kai trasa paskelbta šlapia
    for m in (usual, indy, model()):
        assert m.tire_wet(2, 1, False) is None and m.tire_wet(2, 1, None) is None
        assert m.tire_wet(2, 1, True) is True and m.tire_wet(2, 0, True) is False and m.tire_wet(2, -1, True) is None
    assert model().tire_wet(0, 1, False) is None


@pytest.mark.parametrize("tires,compound,wetness,call", [
    (("Hard", "Wet"), 1, 1, "try_dries"), (("Hard", "Wet"), 0, 5, "wet_tyres"),
    (("Primary", "Alternate", "Wet"), 1, 1, None), (("Primary", "Alternate", "Wet"), 1, 5, "wet_tyres"),
    (("Primary", "Alternate", "Wet"), 2, 1, "try_dries"), ((), 1, 1, None), (("AllPurpose",), 0, 5, None)])
def test_rain_call_knows_the_tyres(tires, compound, wetness, call):
    eng = TimingEngine()
    eng.set_session(model(tires))
    for k in range(3):
        eng.update(frame(SessionTime=float(k), SessionNum=0, SessionState=4, PlayerCarIdx=0, IsOnTrack=True,
                         CarIdxLapDistPct=np.where(np.arange(128) < 3, 0.1 + k * 0.01, -1.0),
                         CarIdxTireCompound=np.full(128, compound), TrackWetness=wetness, TrackTempCrew=20.0,
                         WeatherDeclaredWet=False, LapDistPct=0.1))
    s = eng.snapshot()
    got = s.rain_call.key if s.rain_call is not None and s.rain_call.persistent else None
    assert got == call
    assert car(s, 0).tire_wet is s.player.tyre_wet and s.player.tyre_compound == compound


# ---------------------------------------------------------------- 7: telemetrijos trūkis
def test_hole_in_telemetry_keeps_the_counters():
    sim, eng = new(12)
    run(sim, eng, 250)
    sim.on_pit[3] = True
    run(sim, eng, 5)
    sim.on_pit[3] = False
    before = run(sim, eng, 100)
    sim.on_pit[5] = True  # įvažiavo į boksus, kol duomenų nebuvo
    for _ in range(60 * 9):
        sim.step()
    after = run(sim, eng, 20)
    a, b = before.player, after.player
    assert car(before, 3).pit_stops == car(after, 3).pit_stops == 1 and car(after, 5).pit_stops == 1
    assert b.fuel_per_lap == a.fuel_per_lap is not None and b.stint_time > a.stint_time + 28 and len(b.laps) >= len(a.laps)
    assert car(after, 3).recent[:2] == car(before, 3).recent[:2] and eng.stats["resets"] == 0
    r = min((r for r in after.relative if not r.is_me and not r.car.in_pit), key=lambda r: abs(r.distance))
    assert not r.approx  # gap'ų istorija po 20 s vėl veikia


def test_real_session_changes_still_reset():
    def played():
        sim, eng = new(8)
        run(sim, eng, 200)
        sim.on_pit[3] = True
        run(sim, eng, 3)
        sim.on_pit[3] = False
        run(sim, eng, 3)
        assert eng.pit_stops[3] == 1
        return sim, eng
    sim, eng = played()
    sim.t -= 60  # replay atgal
    run(sim, eng, 1)
    assert eng.pit_stops[3] == 0
    sim, eng = played()
    run(sim, eng, 1, lambda f: f.values.update(SessionNum=1))
    assert eng.pit_stops[3] == 0
    sim, eng = played()
    sim.t += 60  # replay pirmyn: praleistų sustojimų nematėm
    run(sim, eng, 1, lambda f: f.values.update(IsReplayPlaying=True))
    assert eng.pit_stops[3] == 0
    sim, eng = played()
    other = SimRace(n_cars=8, events=False).model
    other.subsession_id = 5  # kitas serveris toje pačioje trasoje
    eng.set_session(other)
    sim.t += 60
    run(sim, eng, 1)
    assert eng.pit_stops[3] == 0


# ---------------------------------------------------------------- 8: pozicijos nuo starto
def test_positions_since_start_when_app_starts_mid_race():
    sim, eng = new(12)
    order = sorted(range(12), key=lambda c: -sim.prog[c])
    sim.model.grid = {c: i + 1 for i, c in enumerate(order)}
    last = order[-1]
    sim.prog[last] = sim.prog[order[0]] + 0.05
    for _ in range(60 * 60):
        sim.step()
    s = run(sim, eng, 5)
    assert car(s, last).pos == 1 and car(s, last).pos_change_start == 11
    assert sum(r.pos_change_start for r in s.cars) == 0
    # matėm startą: skaičiuojama nuo tikros rikiuotės, ne nuo grido
    sim, eng = new(12)
    sim.model.grid = {c: 12 - i for i, c in enumerate(sorted(range(12), key=lambda c: -sim.prog[c]))}
    run(sim, eng, 1, lambda f: f.values.update(SessionState=3))
    s = run(sim, eng, 0.3)
    assert all(r.pos_change_start == 0 for r in s.cars)


# ---------------------------------------------------------------- 9: mėlyna vėliava
def test_blue_flag_when_pacemode_stays_on_after_the_green():
    sim, eng = new()
    flags = np.zeros(128, dtype=np.int32)
    flags[sim.me] = ME_FLAG

    def mod(f, **v):
        f.values.update({"PaceMode": 1, "CarIdxSessionFlags": flags}, **v)
    s = run(sim, eng, 5, mod)
    assert not s.player.flag_bits & ME_FLAG  # pirmos sekundės po žalios
    s = run(sim, eng, 10, mod)
    assert s.player.flags == (("blue", "BLUE FLAG"),) and car(s, sim.me).flag_bits & ME_FLAG
    s = run(sim, eng, 1, lambda f: mod(f, SessionFlags=0x4000))  # geltona su pace car
    assert not s.player.flag_bits & ME_FLAG
    sim, eng = new()
    s = run(sim, eng, 30, lambda f: mod(f, SessionState=3))
    assert not s.player.flag_bits & ME_FLAG


# ---------------------------------------------------------------- 10: po finišo
def _positions(order):
    pos = np.zeros(128, dtype=np.int32)
    for i, c in enumerate(order, 1):
        pos[c] = i
    return pos


def test_finishing_gaps_stay_when_the_winner_parks():
    sim, eng = new(8)
    slow = int(np.argmin(sim.prog))
    sim.prog[slow] -= 1.2  # ratu atsilikęs
    sim.reported = sim.prog.copy()
    run(sim, eng, 300)
    order = sorted(range(8), key=lambda c: -sim.prog[c])
    lead, line, pos = order[0], math.floor(max(sim.prog)) + 1, _positions(order)

    def mod(f):
        if sim.prog[lead] >= line:
            f.values.update(SessionState=5, CarIdxPosition=pos)
    while sim.prog[lead] < line:
        run(sim, eng, 0.5, mod)
    run(sim, eng, 2, mod)
    sim.stop_until[lead] = sim.t + 1e6
    run(sim, eng, 120, mod)
    s = run(sim, eng, 1, mod)
    p, t = np.array(sim.traj_p), np.array(sim.traj_t)

    def at(c, x):
        return float(np.interp(x, p[:, c], t))
    assert [r.idx for r in s.cars] == order
    assert s.cars[0].gap is None and s.cars[-1].gap_laps in (1, 2) and s.cars[-1].gap is None
    for prev, r in zip(s.cars, s.cars[1:-1]):
        assert abs(r.gap - (at(r.idx, line) - at(lead, line))) < 0.05 and r.gap > 0 and not r.approx
        assert abs(r.interval - (at(r.idx, line) - at(prev.idx, line))) < 0.05


def test_car_without_a_position_is_last_not_first():
    sim, eng = new(6)
    run(sim, eng, 300)
    order = sorted(range(6), key=lambda c: -sim.prog[c])
    lost = order.pop(2)
    s = run(sim, eng, 2, lambda f: f.values.update(SessionState=5, CarIdxPosition=_positions(order)))
    assert [r.idx for r in s.cars] == order + [lost]


# ---------------------------------------------------------------- 11-13: smulkmenos
def test_slow_refuelling_is_noticed():
    pt, t, fuel, lap = PlayerTracker(), 0.0, 30.0, 5
    for i in range(4 * 2000):
        t += 0.05
        k = i % 2000
        lap += k == 0 and i > 0
        fuel -= 3.0 / 2000
        pit = i // 2000 == 2 and 1000 < k < 1100
        if pit and k < 1016:
            fuel += 2.5 * 0.05  # 2,5 l/s
        pt.update(frame(SessionTime=t, LapCompleted=lap, FuelLevel=fuel, IsOnTrack=True, OnPitRoad=pit,
                        LapLastLapTime=100.0 + lap, PlayerCarIdx=0), t)
    assert [(x.lap, x.fuel and round(x.fuel, 1), x.pit) for x in pt._laps] == [(6, 3.0, False), (7, 3.0, False),
                                                                               (8, None, True)]


def test_penalty_flicker_is_filtered_for_every_car():
    pt = PlayerTracker()
    raw = np.zeros(128, dtype=np.int32)
    for i in range(3):
        raw[[10, 70, 127]] = 0x10000 if i == 1 else 0
        pt.update(frame(CarIdxSessionFlags=raw), i * 0.05)
        assert not pt.car_flags.any()


def test_unknown_wetness_is_not_a_trend():
    from lth_timing.weather import WeatherTracker

    def trend(levels):
        w = WeatherTracker()
        for i, lv in enumerate(levels):
            w.update(frame(SessionTime=i * 10.0, TrackWetness=lv, TrackTempCrew=30.0, Precipitation=0.0))
        return w.state().trend
    assert trend([0, 1, 1]) == trend([1, 1, 0]) == trend([0, 0]) == "stable"
    assert trend([0, 1, 2]) == "wetter" and trend([0, 4, 3]) == "drying"


def test_nan_telemetry_never_reaches_the_widgets():
    from lth_timing.weather import WeatherTracker
    names = ("Precipitation", "WindVel", "WindDir", "RelativeHumidity", "FogLevel", "SessionTimeOfDay", "YawNorth")
    w = WeatherTracker()
    w.update(frame(SessionTime=1.0, TrackTempCrew=20.0, **dict.fromkeys(names, math.nan)))
    s = w.state()
    assert s.heading is None and s.wind_rel is None
    assert not any(math.isnan(v) for v in (s.precipitation, s.wind_speed, s.wind_dir, s.humidity, s.fog, s.time_of_day))
    p = PlayerTracker().state(frame(Speed=math.nan, RPM=math.nan, Brake=math.nan), 1.0, 32767, 100.0, True)
    assert p.speed == p.rpm == p.brake == 0.0 and math.isnan(p.fuel_l)


# ---------------------------------------------------------------- 15: sugadintas .lthlap
def _lthlap(path, members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, raw in members.items():
            z.writestr(name + ".npy", raw)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("meta.json", json.dumps({"number": 1, "lap_time": 90.0}))
        z.writestr("data.npz", buf.getvalue())


def _npy(arr=None, **header):
    out = io.BytesIO()
    if arr is not None:
        np.save(out, arr)
    else:
        np.lib.format.write_array_header_1_0(out, dict({"descr": "<f4", "fortran_order": False}, **header))
        out.write(b"\0" * 64)
    return out.getvalue()


def test_crafted_lap_file_is_just_a_bad_file(tmp_path):
    from lth_timing.telemetry import load_lap
    path = str(tmp_path / "x.lthlap")
    good = _npy(np.linspace(0, 1, 50, dtype=np.float32))
    _lthlap(path, {"grid": good, "time": good})
    assert len(load_lap(path).grid) == 50
    for bad in (_npy(shape=(2 ** 45,)), _npy(shape=(2 ** 31, 2 ** 31)), _npy(shape=(1000,)),
                _npy(shape=(4,), descr="|O"), b"junk", b""):
        for where in ({"grid": bad, "time": good}, {"grid": good, "time": bad}, {"grid": good, "time": good, "map": bad}):
            _lthlap(path, where)
            with pytest.raises(ValueError):
                load_lap(path)
