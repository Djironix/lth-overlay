"""0.10.0: kuro sąnaudų atmintis pagal mašiną, trasą ir drėgmę."""
import json
import os
import sys
import types

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from lth_overlays.fuelmem import KEEP, FuelMemory, condition, estimate  # noqa: E402
from lth_timing.player import LapRec, PlayerState  # noqa: E402


def snap(laps=(), wetness=1, track="spa", car="gt3", **kw):
    p = PlayerState(valid=True, laps=tuple(laps))
    return types.SimpleNamespace(**{**dict(connected=True, replay=False, watching=False, player=p, track_key=track,
                                           car_key=car, weather=types.SimpleNamespace(wetness=wetness)), **kw})


def laps(n, fuel=2.8, time=138.0, start=1):
    return [LapRec(start + i, time + i * 0.1, False, fuel + i * 0.01) for i in range(n)]


def test_laps_are_remembered_per_car_track_and_wetness(tmp_path):
    path = str(tmp_path / "x" / "fuel.json")
    m = FuelMemory(path)
    assert m.observe(snap(laps(2))) is None  # dviejų ratų per mažai
    got = m.observe(snap(laps(4)))
    assert got[:2] == ("spa", "gt3") and got[2] == pytest.approx(2.815) and 138 <= got[3] <= 138.4
    m.observe(snap(laps(4)))  # tie patys ratai antrą kartą neskaičiuojami
    assert len(m.data["spa"]["gt3"]["dry"]) == 4
    assert m.observe(snap(laps(4, start=9), track="monza")) is not None and m.get("spa", "gt4") is None
    m.save()
    again = FuelMemory(path)
    assert again.get("spa", "gt3") == m.get("spa", "gt3") and not again._seen


def test_wet_falls_back_to_dry_but_never_the_other_way():
    m = FuelMemory(None)
    m.observe(snap(laps(3, fuel=2.4, time=155.0), wetness=6))
    assert [condition(w) for w in range(8)] == ["dry", "dry", "dry", "damp", "damp", "wet", "wet", "wet"]
    assert m.get("spa", "gt3", 6)[0] == pytest.approx(2.41)
    assert m.get("spa", "gt3", 1) is None and m.get("spa", "gt3", 3) is None  # šlapio skaičiaus sausoje neužtektų
    m.observe(snap(laps(3, start=10)))
    assert m.get("spa", "gt3", 3)[0] == pytest.approx(2.81)


def test_pit_slow_and_unknown_laps_do_not_count():
    good = laps(4)
    bad = [LapRec(20, 190.0, False, 1.6), LapRec(21, 139.0, True, 9.0), LapRec(22, 139.0, False, None),
           LapRec(23, 0.0, False, 2.8)]
    a, b = FuelMemory(None), FuelMemory(None)
    assert a.observe(snap(good)) == b.observe(snap(good + bad))
    assert estimate([[2.8, 138.0]] * 2) is None
    for kw in ({"replay": True}, {"watching": True}, {"connected": False}, {"car_key": ""}, {"player": None}):
        c = FuelMemory(None)
        assert c.observe(snap(good, **kw)) is None and not c.data


def test_only_the_last_laps_are_kept():
    m = FuelMemory(None)
    for i in range(30):  # programa mato paskutinius 15 ratų
        m.observe(snap([LapRec(i + 1, 138.0, False, 3.5 if i < 10 else 2.8)]))
    assert len(m.data["spa"]["gt3"]["dry"]) == KEEP and m.get("spa", "gt3")[0] == pytest.approx(2.8)


@pytest.mark.parametrize("text", ["", "[]", "{", '{"spa": 5}', '{"spa": {"gt3": {"dry": [[1], ["a", 2], [NaN, 5], [-1, 3], 7]}}}',
                                  '{"spa": {"gt3": {"snow": [[2.8, 138]]}}}'])
def test_damaged_file_is_ignored(tmp_path, text):
    path = tmp_path / "fuel.json"
    path.write_text(text, encoding="utf-8")
    m = FuelMemory(str(path))
    assert m.get("spa", "gt3") is None
    assert m.observe(snap(laps(3))) is not None and m.save()
    assert len(json.loads(path.read_text(encoding="utf-8"))["spa"]["gt3"]["dry"]) == 3


def test_locked_file_is_not_overwritten(tmp_path, monkeypatch):
    import lth_overlays.fuelmem as fm
    path = tmp_path / "fuel.json"
    path.write_text('{"spa": {"gt3": {"dry": [[2.8, 138], [2.8, 138], [2.8, 138]]}}}', encoding="utf-8")
    real, locked = fm.read_retry, [True]

    def read(p, waits):
        if locked[0]:
            raise PermissionError("locked")
        return real(p, waits)
    monkeypatch.setattr(fm, "read_retry", read)
    m = FuelMemory(str(path))
    m.observe(snap(laps(3), track="monza"))
    assert not m.save() and m.dirty and "monza" not in path.read_text(encoding="utf-8")
    locked[0] = False
    assert m.save() and set(json.loads(path.read_text(encoding="utf-8"))) == {"spa", "monza"}


# ---------------------------------------------------------------- variklis ir valdikliai
def grid(saved, time_s=2400.0, own_key=True, **values):
    """Starto rikiuotė: dar nė vieno rato, laikrodis rodo laiką iki starto."""
    from lth_timing.engine import TimingEngine
    from lth_timing.sim import SimRace
    sim = SimRace(n_cars=8, events=False)
    eng = TimingEngine()
    sim.model.sessions[0].time_s = time_s
    eng.set_session(sim.model)
    if saved:
        eng.saved_fuel = (sim.model.track_key, sim.model.car_path if own_key else "another car", *saved)
    f = sim.step()
    f.values.update({"SessionState": 3, "SessionTimeRemain": -1.0, "SessionLapsRemainEx": 32767, "FuelLevel": 60.0,
                     **values})
    eng.update(f)
    return sim, eng, eng.snapshot()


def test_fuel_to_finish_is_known_on_the_grid():
    _, _, s = grid((2.8, 118.0))
    p = s.player
    assert p.fuel_saved and p.fuel_per_lap == 2.8 and p.fuel_laps_left == pytest.approx(60 / 2.8)
    assert p.race_laps_left == 21  # 2400 s / 118 s = 20,3 - paskutinis pradėtas ratas baigiamas
    assert p.fuel_to_finish == pytest.approx(21 * 2.8)
    assert p.pace_lap is None  # lentelės „mano tempo“ iš seno įrašo neima
    p = grid((2.8, 118.0), time_s=0.0, SessionLapsRemainEx=15)[2].player
    assert 14 < p.race_laps_left <= 15


def test_nothing_is_guessed_without_a_match():
    for k in ({"saved": None}, {"saved": (2.8, 118.0), "own_key": False}):
        p = grid(**k)[2].player
        assert p.fuel_per_lap is None and not p.fuel_saved and p.race_laps_left is None and p.fuel_to_finish is None


def test_own_lap_replaces_the_saved_number():
    sim, eng, s = grid((9.9, 118.0))
    for i in range(60 * 420):
        eng.update(sim.step())
        if i % 60 == 0:
            s = eng.snapshot()
            if s.player.fuel_last_lap:
                break
    p = s.player
    assert not p.fuel_saved and p.fuel_per_lap == p.fuel_last_lap < 9


def test_widgets_say_the_number_is_saved(qapp):
    from lth_overlays.widgets.car import FuelStrategyWidget, FuelWidget
    snap_ = grid((2.8, 118.0))[2]
    for cls, name in ((FuelWidget, "fuel"), (FuelStrategyWidget, "fuel_strategy")):
        w = types.SimpleNamespace(cfg={"unit": "l", "margin": 0.5}, width=lambda: 260, ctx=None)
        cls.content_key(w, snap_)
        assert "saved" in str(w._view), name
        assert "measuring" not in str(w._view).lower()


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])
