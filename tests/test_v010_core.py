"""v0.10: kodo tvarka - Standings skaičiavimas, nustatymai, bendri formatai, klaidų pranešimai."""
import os
import sys

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from lth_timing.engine import TimingEngine  # noqa: E402
from lth_timing.sessioninfo import SessionDesc  # noqa: E402
from lth_timing.sim import SimRace  # noqa: E402


# ====================================================================== Standings: elgsena, kurios skaidymas nekeičia
def _drive(secs, stype="race", hook=None, setup=None, **kw):
    """Simuliatorius -> variklis 20 k./s; grąžina visas būsenas (4 k./s)."""
    sim = SimRace(record=False, dt=1 / 20, **kw)
    sim.model.sessions[0] = SessionDesc(num=0, type=stype, name=stype, laps="unlimited")
    if setup:
        setup(sim)
    eng = TimingEngine()
    eng.set_session(sim.model)
    out = []
    for i in range(int(secs * 20)):
        f = sim.step()
        if hook:
            hook(sim, f)
        eng.update(f)
        if i % 5 == 0:
            out.append(eng.snapshot())
    return sim, eng, out


def _check(snap):
    """Taisyklės, galiojančios kiekvienoje sesijoje."""
    cars = snap.cars
    assert [r.pos for r in cars] == list(range(1, len(cars) + 1))
    by_class = {}
    for r in cars:
        by_class.setdefault(r.class_id, []).append(r)
    for rows in by_class.values():
        assert [r.class_pos for r in rows] == list(range(1, len(rows) + 1))
        assert rows[0].interval is None and not rows[0].interval_laps
        best = min((r.best_lap for r in rows if r.best_lap > 0), default=0)
        for r in rows:
            assert r.best_is_fastest == (r.best_lap > 0 and abs(r.best_lap - best) < 1e-4)
            assert r.last_is_pb == (r.last_lap > 0 and abs(r.last_lap - r.best_lap) < 1e-4)
            assert r.last_is_fastest == (r.last_is_pb and r.best_is_fastest)
            assert r.gap is None or r.gap >= 0
            assert r.interval is None or r.interval >= 0
            assert not (r.gap is not None and r.gap_laps)
            assert r.status in ("track", "pit", "off", "garage", "out") and r.in_pit == (r.status == "pit")
    return by_class


def _grid(sim):
    order = sorted(range(sim.n), key=lambda c: -sim.prog[c])
    sim.model.grid = {c: i for i, c in enumerate(order, 1)}


def test_standings_timed_team_multiclass_race():
    """Komandinės laiko lenktynės kelioms klasėms: gridas, startas, boksai, finišas, iRacing rezultatas."""
    final = {}

    def hook(sim, f):
        t, v = sim.t, f.values
        v["SessionTimeRemain"] = max(0.0, 330.0 - t)
        v["SessionState"] = 3 if t < 10 else 4 if t < 330 else 5
        v["CarIdxSessionFlags"] = np.zeros(128, np.int32)
        v["CarIdxSessionFlags"][2] = 0x20
        v["CarIdxSessionFlags"][5] = 0x10000
        if t > 400:  # galutinės pozicijos iš iRacing, viena mašina - tik iš YAML
            pos = np.zeros(128, np.int32)
            pos[:sim.n] = np.arange(sim.n, 0, -1)
            pos[4] = 0
            v["CarIdxPosition"] = pos
            sim.model.sessions[0].results = [{"CarIdx": 4, "Position": sim.n - 4}, {"CarIdx": None}]
            final["on"] = True

    def setup(sim):
        _grid(sim)
        for i, d in sim.model.drivers.items():
            d.team = f"Team {i % 5}"

    sim, _, snaps = _drive(410, hook=hook, setup=setup, n_cars=20, multiclass=True, max_cars=12)
    grid = sim.model.grid
    pits = set()
    for s in snaps:
        cl = _check(s)
        assert len(cl) == 3 and all(r.team for r in s.cars)
        if s.session_state < 4:  # prieš startą - grido tvarka
            assert [r.idx for r in s.cars] == sorted(grid, key=grid.get)
            assert all(r.pos_change_start == 0 for r in s.cars)
        elif s.session_state == 4 and s.t < 320:
            prog = [r.progress for r in s.cars if r.progress >= 0]
            assert prog == sorted(prog, reverse=True)  # trasoje - pagal progresą
        for rows in cl.values():
            assert sum(r.pos_change_start for r in rows) == 0
            if 60 < s.t < 320:
                gaps = [r.gap for r in rows if r.gap is not None]
                assert gaps == sorted(gaps) or max(abs(a - b) for a, b in zip(gaps, sorted(gaps))) < 0.6
        pits |= {r.idx for r in s.cars if r.in_pit}
    early = {r.idx: r.flag_bits for r in snaps[20].cars}
    assert early[5] == 0x10000 and early[0] == early[2] == 0  # rikiuotėje mėlynos nėra
    mid = next(s for s in snaps if s.t > 200)
    assert next(r for r in mid.cars if r.idx == 2).flag_bits == 0x20
    assert pits == {sim.pit_car}
    stopped = next(r for r in snaps[-1].cars if r.idx == sim.pit_car)
    assert stopped.pit_stops == 1 and stopped.last_stop is not None and stopped.laps_since_pit is not None
    assert any(pit for _, pit in stopped.recent) and not any(pit for r in mid.cars if r.idx == 0 for _, pit in r.recent)
    assert final and [r.idx for r in snaps[-1].cars] == list(range(sim.n - 1, -1, -1))


@pytest.mark.parametrize("stype,multiclass", [("qualify", False), ("practice", True)])
def test_standings_by_best_lap(stype, multiclass):
    """Kvalifikacija ir treniruotė: tvarka ir skirtumai pagal geriausią ratą; grįžus į garažą laikai nedingsta."""
    def hook(sim, f):
        v = f.values
        if sim.t > 230:
            for k in ("CarIdxLastLapTime", "CarIdxBestLapTime", "CarIdxLapCompleted", "CarIdxTrackSurface",
                      "CarIdxLapDistPct"):
                v[k][2:5] = -1
        if sim.t > 240:
            sim.model.sessions[0].results = [{"CarIdx": 6, "Position": 1, "FastestTime": 50.5, "LapsComplete": 40}]

    _, _, snaps = _drive(250, stype, hook, n_cars=16, multiclass=multiclass)
    for s in snaps:
        for rows in _check(s).values():
            timed = [r for r in rows if r.best_lap > 0]
            assert rows[:len(timed)] == timed
            for prev, r in zip([None] + timed, timed):
                assert r.gap == (r.best_lap - timed[0].best_lap if r.best_lap != timed[0].best_lap else None)
                assert r.interval == (r.best_lap - prev.best_lap if prev else None)
        best = [r.best_lap or 1e9 for r in s.cars]
        assert best == sorted(best)
        assert all(r.pos_change_start == 0 and r.pos_change_lap == 0 for r in s.cars)
    before = {r.idx: r for r in next(s for s in snaps if s.t > 229).cars}
    after = {r.idx: r for r in snaps[-1].cars}
    for c in (2, 3, 4):
        assert after[c].status == "garage" and before[c].status == "track"
        assert after[c].best_lap == before[c].best_lap > 0 and after[c].laps == before[c].laps > 0
        assert after[c].recent == before[c].recent
    assert after[6].best_lap == 50.5 and after[6].laps == 40 and snaps[-1].cars[0].idx == 6


def test_standings_without_session_info_and_lap_times():
    """Dar be YAML ir be laikų kintamųjų: nieko nelūžta, rodomos matomos mašinos."""
    def hook(sim, f):
        for k in ("CarIdxLastLapTime", "CarIdxBestLapTime", "CarIdxLapCompleted", "CarIdxPosition",
                  "CarIdxTireCompound"):
            f.values.pop(k, None)
    _, _, snaps = _drive(40, hook=hook, n_cars=8)
    assert len(_check(snaps[-1])[3]) == 8 and all(r.best_lap == 0 and r.tire == 0 for r in snaps[-1].cars)
    sim, eng = SimRace(n_cars=8, record=False, dt=1 / 20), TimingEngine()
    assert eng.snapshot().cars == []
    for _ in range(100):
        eng.update(sim.step())
    s = eng.snapshot()
    _check(s)
    assert len(s.cars) == 8 and s.cars[0].name.startswith("#")


# ====================================================================== mano vardas komandinėse lenktynėse
def test_driver_name_is_me_not_the_teammate_in_the_car():
    sim, eng = SimRace(n_cars=6, record=False, dt=1 / 20), TimingEngine()
    m = sim.model
    own = m.drivers[m.driver_car_idx]
    mine, m.driver_user_id = own.name, own.user_id
    eng.set_session(m)
    eng.update(sim.step())
    assert eng.snapshot().driver_name == mine
    own.name, own.user_id = "Kitas Vairuotojas", own.user_id + 1  # draugas perėmė mašiną
    assert eng.snapshot().driver_name == ""  # rodomas anksčiau išsaugotas mano vardas
    m.driver_user_id = 0  # sena sesijos informacija be DriverUserID
    assert eng.snapshot().driver_name == own.name


def test_team_page_lap_time_rounds_before_splitting():
    from lth_timing.fmt import hour_minute, lap_time
    assert lap_time(107.5, 1, minutes=False) == "1:47.5" and lap_time(119.96, 1, minutes=False) == "2:00.0"
    assert hour_minute(14 * 3600 + 5 * 60 + 59) == "14:05" and hour_minute(86400 + 60) == "00:01"


# ====================================================================== nustatymai: bendri vienetai, Advanced
def _cfg(tmp_path, data):
    import json
    from lth_overlays.config import Config
    p = tmp_path / "config.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return Config(str(p))


def _old(**profiles):
    return {"version": 11, "profile": "race", "copies": [{"name": "dash__2", "base": "dash"}],
            "profiles": {k: {"name": k, "widgets": w} for k, w in profiles.items()}}


def test_old_units_stay_as_they_were(tmp_path):
    """v11: vienetai buvo kiekvieno valdiklio. Atnaujinus kiekvienas rodo tą patį."""
    from lth_overlays.config import CONFIG_VERSION, Config
    c = _cfg(tmp_path, _old(race={"dash": {"unit": "mph"}, "dash__2": {"unit": "kmh"}, "inputs": {"x": 5},
                                  "fuel": {"unit": "gal"}, "fuel_strategy": {"unit": "gal"}},
                            league={"fuel": {"unit": "gal"}}))
    assert c.data["version"] == CONFIG_VERSION == 12
    assert c.units() == {"speed": "kmh", "fuel": "gal"}  # greitis skirtingas - bendras lieka numatytas
    w = c.data["profiles"]["race"]["widgets"]
    assert (w["dash"]["unit"], w["dash__2"]["unit"], w["inputs"]["unit"]) == ("mph", "kmh", "kmh")
    assert w["fuel"]["unit"] == w["fuel_strategy"]["unit"] == "gal"
    assert w["team_fuel"]["unit"] == "gal"  # naujas valdiklis ima bendrą
    assert c.data["profiles"]["league"]["widgets"]["team_fuel"]["unit"] == "gal"
    c.save()
    again = Config(c.path)
    assert again.data == c.data
    c.set_unit("speed", "mph")
    assert w["dash__2"]["unit"] == w["inputs"]["unit"] == "mph"
    w["inputs"]["unit"] = "kmh"  # savas
    c.set_unit("fuel", "l")
    assert w["inputs"]["unit"] == "kmh" and w["fuel"]["unit"] == "l"
    c.reset_widget("inputs")
    assert c.widget("inputs")["unit"] == "mph"


@pytest.mark.parametrize("units", [None, 5, [], {"speed": "x", "fuel": None, "other": 1}])
def test_damaged_units_do_not_reset_settings(tmp_path, units):
    old = dict(_old(race={"dash": {"unit": ["?"], "x": 77}}), units=units)
    for version in (11, 12):
        c = _cfg(tmp_path, dict(old, version=version))
        assert c.units() == {"speed": "kmh", "fuel": "l"} and c.widget("dash")["x"] == 77


def test_update_keeps_every_changed_setting(tmp_path):
    """Kiekvienas pakeistas laukas po atnaujinimo toks pat."""
    import copy
    from lth_overlays.registry import WIDGETS, defaults_for, fields_for
    race = {}
    for sp in WIDGETS:
        w = defaults_for(sp)
        for f in fields_for(sp):
            if f.kind == "bool":
                w[f.key] = not f.default
            elif f.kind == "choice":
                w[f.key] = list(f.options)[-1]
            elif f.kind in ("int", "float", "percent"):
                w[f.key] = f.max
            elif f.kind == "columns":
                w["columns"], w["order"] = {k: not v[1] for k, v in f.spec.items()}, list(f.spec)[::-1]
            elif f.kind in ("checks", "items"):
                w[f.key] = {k: not v[1] for k, v in f.spec.items()}
        race[sp.name] = w
    want = copy.deepcopy(race)
    assert _cfg(tmp_path, _old(race=race)).data["profiles"]["race"]["widgets"] == {**want, "dash__2": _any()}


class _any:
    def __eq__(self, other):
        return True


def test_widget_settings_basic_and_advanced(oapp, qapp):
    """Forma: visi laukai pasiekiami, reti - „Advanced“, pakeisti ten matomi iš karto."""
    from lth_overlays.registry import WIDGETS, fields_for
    from lth_overlays.control.forms import WidgetForm
    basic = 0
    for sp in WIDGETS:
        form = WidgetForm(oapp, sp.name)
        keys = {f.key for f in fields_for(sp) if f.kind not in ("text", "image")}
        first = set(form._controls)
        assert {"scale", "opacity", "sessions"} <= first and (sp.name != "standings" or "columns" in first)
        basic += len(first)
        form.show_advanced()
        assert set(form._controls) == keys - {"visible"}  # „Show“ - puslapio antraštėje
        form.deleteLater()
    assert basic < 330

    form = WidgetForm(oapp, "standings")
    cfg = oapp.config.widget("standings")
    assert form.advanced is None and form.adv_note.text() == ""
    form.show_advanced()
    rows = {f.key: r for r, f in form._when}
    assert rows["outline_width"].isHidden() and rows["top_n"].isHidden()
    form._controls["outline_mode"].changed.emit("custom")
    form._controls["filter"].changed.emit("around")
    assert not rows["outline_width"].isHidden() and rows["top_n"].isHidden() and not rows["around_n"].isHidden()
    assert cfg["outline_mode"] == "custom" and form.adv_note.text() == "1 changed"
    form.show_advanced(False)
    assert form.advanced.isHidden()
    form.deleteLater()


def test_units_in_general_change_every_widget(oapp, qapp):
    oapp.open_control_center()
    cc = oapp.control
    cc.open_widget("dash")
    cc.go("general")
    oapp.config.widget("fuel")["unit"] = "gal"
    cc._pages["general"].units["speed"].changed.emit("mph")
    assert oapp.config.widget("dash")["unit"] == oapp.config.widget("inputs")["unit"] == "mph"
    assert oapp.config.widget("fuel")["unit"] == "gal" and oapp.config.units() == {"speed": "mph", "fuel": "l"}
    cc.open_widget("dash")
    form = cc._widget_pages["dash"].form
    form.show_advanced()
    assert form.adv_note.text() == "" and form._controls["unit"].value == "mph"
    from lth_overlays.share import import_layout
    key = import_layout(oapp, {"lth_layout": 1, "widgets": {"dash": {"visible": True}}})
    assert oapp.config.data["profiles"][key]["widgets"]["dash"]["unit"] == "mph"  # svetimas išdėstymas - mano vienetai


# ====================================================================== neišsaugoti duomenys: žurnalas ir pranešimas
def test_track_map_that_cannot_be_saved_is_reported(cfg_dir, monkeypatch):
    from lth_overlays import app as A, log
    from lth_timing import trackmap as M
    monkeypatch.setattr(M, "on_error", A._map_error)
    monkeypatch.setattr(log, "_told", set())
    monkeypatch.setattr(log, "_seen", {})
    monkeypatch.setattr(log, "_notices", [])
    th = np.linspace(0, 2 * np.pi, M.BINS, endpoint=False)
    lap = np.column_stack([np.cos(th), np.sin(th)]) * 500

    def record(folder):
        tm = M.TrackMap(str(folder))
        tm.set_track("77")
        tm._laps = [lap]
        tm._rebuild()
        return tm
    ok = cfg_dir / "maps"
    record(ok)
    assert [p.name for p in ok.iterdir()] == ["77.json"] and log.take_notices() == []
    again = M.TrackMap(str(ok))
    again.set_track("77")
    assert again.points is not None

    (cfg_dir / "file").write_text("x")
    assert record(cfg_dir / "file").points is not None  # aplanko sukurti negalima - žemėlapis vis tiek rodomas
    assert log.take_notices() == ["Track map could not be saved. Check disk space."]
    assert "track map 77 not saved" in (cfg_dir / "LTH Overlays" / "ui.log").read_text(encoding="utf-8")

    for bad in ("{", "[1, 2]", '{"pts": 5}', '{"pts": null}'):  # sugadintas žemėlapis - įrašomas iš naujo
        (ok / "77.json").write_text(bad)
        tm = M.TrackMap(str(ok))
        tm.set_track("77")
        assert tm.points is None
    assert "track map 77 could not be read" in (cfg_dir / "LTH Overlays" / "ui.log").read_text(encoding="utf-8")


def test_own_image_that_cannot_be_copied_is_reported(oapp, monkeypatch, cfg_dir):
    from PySide6.QtWidgets import QFileDialog, QMessageBox, QPushButton
    from lth_overlays.control.forms import WidgetForm
    from lth_overlays.registry import BY_NAME
    told = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: told.append(a[2]))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(cfg_dir / "gone.png"), ""))
    form = WidgetForm(oapp, "inputs")
    f = next(f for f in BY_NAME["inputs"].fields if f.kind == "image")
    row = form._image_control(f, "")
    next(b for b in row.findChildren(QPushButton) if b.text()).click()
    assert told == ["Could not copy the image."] and not oapp.config.widget("inputs")["wheel_image"]
    (cfg_dir / "gone.png").write_bytes(b"png")
    next(b for b in row.findChildren(QPushButton) if b.text()).click()
    dst = oapp.config.widget("inputs")["wheel_image"]
    assert len(told) == 1 and open(dst, "rb").read() == b"png"
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (dst, ""))
    next(b for b in row.findChildren(QPushButton) if b.text()).click()  # tas pats, jau nukopijuotas failas
    assert len(told) == 1 and open(dst, "rb").read() == b"png"
