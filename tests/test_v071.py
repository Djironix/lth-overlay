"""v0.7.1 testai: lietuviškos raidės (UTF-8 sesijos info), Relative daugiau mašinų, delta kartą per ratą,
Rejoin laikas, pastovus Standings eilučių skaičius, komandos pavadinimas, track map be zigzagų,
minimalus režimas, temų kontrastas, tekstas nukirstų kampų temose."""
import math
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from lth_timing.engine import TimingEngine  # noqa: E402
from lth_timing.sim import SimRace  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def race():
    """6 min. lenktynės, momentinės nuotraukos kas 0,5 s (kaip programoje)."""
    sim = SimRace(n_cars=24, multiclass=False, max_cars=24, rain=False, events=False, record=False)
    eng = TimingEngine()
    eng.set_session(sim.model)
    snaps = []
    for i in range(60 * 360):
        eng.update(sim.step())
        if i % 30 == 0:
            s = eng.snapshot()
            if i > 60 * 200:
                snaps.append(s)
    return eng, snaps


@pytest.fixture()
def oapp(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from PySide6.QtCore import QRect
    from lth_overlays.app import OverlayApp
    from lth_overlays.config import Config
    from lth_overlays.sources import DemoSource
    cfg = Config(str(tmp_path / "config.json"))
    app = OverlayApp(qapp, DemoSource, cfg, virtual_screen=QRect(0, 0, 1920, 1080))
    yield app
    app.obs.stop()
    app.chat.stop()
    for w in app.widgets.values():
        w.close()


# ---------------------------------------------------------------- lietuviškos raidės
YAML = """---
WeekendInfo:
 TrackDisplayName: Spa
DriverInfo:
 DriverCarIdx: 0
 Drivers:
 - CarIdx: 0
   UserName: Ignas Žiūraitis
   AbbrevName: Žiūraitis, I
   TeamName: LTH Ąžuolai
   CarNumber: "7"
 - CarIdx: 1
   UserName: Šarūnas Ėglė
   AbbrevName: Ėglė, Š
   TeamName: Šarūnas Ėglė
   CarNumber: "8"
...
"""


def test_utf8_names_from_iracing():
    """Nuo 2026 S4 iRacing sesijos info rašo UTF-8: vardai turi išlikti su lietuviškomis raidėmis."""
    from lth_timing.irsdk import decode_session
    from lth_timing.sessioninfo import build_model, parse_yaml
    raw = YAML.encode("utf-8") + b"\0\0\0"
    m = build_model(parse_yaml(decode_session(raw)))
    assert m.drivers[0].name == "Ignas Žiūraitis"
    assert m.drivers[0].team == "LTH Ąžuolai"
    assert m.drivers[1].name == "Šarūnas Ėglė"


def test_old_cp1252_session_still_reads():
    """Senesni įrašai (Windows-1252) neturi sugriūti: Ž = 0x8E cp1252, tai ne UTF-8."""
    from lth_timing.irsdk import decode_session
    raw = "UserName: Žydrūnas".replace("ū", "u").encode("cp1252")
    assert decode_session(raw) == "UserName: Žydrunas"


def test_name_renders_with_lithuanian_glyphs(qapp):
    """Visi programos šriftai turi visas lietuviškas raides (be „kvadratėlių“)."""
    # QFontMetrics.inFont / QRawFont.supportsCharacter in PySide misread non-Latin-1 str, so glyph indexes are
    # checked instead (0 = missing glyph). Checked on the font Qt really picks, without system fallbacks.
    from PySide6.QtGui import QFontInfo, QRawFont
    from lth_overlays.theme import FONT_CHOICES, Fonts
    chars = "ąčęėįšųūžĄČĘĖĮŠŲŪŽ"
    for key, (family, _, _) in FONT_CHOICES.items():
        if key == "system":  # Bahnschrift comes with Windows, not with the app
            continue
        f = Fonts(1.0, key).base
        assert QFontInfo(f).family().startswith(family), (key, QFontInfo(f).family())
        idx = QRawFont.fromFont(f).glyphIndexesForString(chars)
        assert len(idx) == len(chars) and all(idx), f"{key} misses {[c for c, i in zip(chars, idx) if not i]}"


# ---------------------------------------------------------------- Relative
def test_relative_has_more_than_three_each_side(race):
    eng, snaps = race
    rel = snaps[-1].relative
    me = next(i for i, r in enumerate(rel) if r.is_me)
    assert me >= 8 and len(rel) - me - 1 >= 8  # anksčiau visada tik 3 + 3


def test_relative_widget_shows_requested_count(oapp, race):
    eng, snaps = race
    w = oapp.widgets["relative"]
    w.cfg["ahead"], w.cfg["behind"] = 7, 6
    w.cfg["height"] = None
    w.push(snaps[-1], force=True)
    assert len(w._rows) == 7 + 6 + 1


def test_delta_once_per_lap_is_held(race):
    """Delta „kartą per ratą“: tame pačiame mano rate ir toje pačioje pusėje reikšmė nesikeičia."""
    eng, snaps = race
    seen = {}
    changes_live = 0
    checked = 0
    for s in snaps:
        me = next(r for r in s.cars if r.is_me)
        for r in s.relative:
            if r.is_me or r.delta_lap is None:
                continue
            key = (r.idx, me.laps, r.gap >= 0)
            if key in seen:
                checked += 1
                assert seen[key][0] == r.delta_lap
                if seen[key][1] != r.delta:
                    changes_live += 1
            seen[key] = (r.delta_lap, r.delta)
    assert checked > 100
    assert changes_live > 0  # „live“ delta tuo metu keitėsi - todėl ir reikėjo per ratą


def test_rejoin_eta_matches_gap_when_driving(race):
    """Kai visi važiuoja, „po kiek s pasieks mano vietą“ ~ relative gap'as."""
    eng, snaps = race
    s = snaps[-1]
    errs = []
    for r in s.relative:
        if r.is_me or r.gap >= 0 or r.eta is None or r.approx or -r.gap > 20:
            continue
        errs.append(abs(r.eta - (-r.gap)) / max(1.0, -r.gap))
    assert len(errs) >= 3
    assert np.median(errs) < 0.15


def test_rejoin_eta_follows_distance_and_pace():
    """ETA = kiek jam liko iki mano vietos jo tempu (nepriklauso nuo mano laiko istorijos)."""
    sim = SimRace(n_cars=10, multiclass=False, max_cars=10, rain=False, events=False, record=False)
    eng = TimingEngine()
    eng.set_session(sim.model)
    for _ in range(60 * 240):
        eng.update(sim.step())
    s = eng.snapshot()
    me = next(r for r in s.cars if r.is_me)
    behind = [r for r in s.relative if not r.is_me and r.gap < 0 and r.eta is not None]
    assert behind
    lap = me.best_lap or me.last_lap
    for r in behind:
        dist = (me.progress - r.car.progress) % 1.0
        assert 0 < r.eta < lap * 1.2
        assert abs(r.eta - dist * lap) < max(3.0, 0.3 * dist * lap)


# ---------------------------------------------------------------- Standings
def test_standings_row_count_constant_wherever_i_am(oapp, race):
    """Top 3 + ±5 aplink mane: visada 14 eilučių (kai esi P1, paskutinis ar viduryje)."""
    from types import SimpleNamespace as NS
    eng, snaps = race
    w = oapp.widgets["standings"]
    w.cfg.update(filter="top_around", top_n=3, around_n=5)
    counts = set()
    for me_pos in range(30):
        rows = [NS(is_me=(i == me_pos)) for i in range(30)]
        sel, idx = w._select(snaps[-1], rows)
        counts.add(len(sel))
        assert any(r.is_me for r in sel)
        assert all(i in idx for i in range(3))  # top 3 visada
    assert counts == {14}
    w.cfg.update(filter="around")
    counts = {len(w._select(snaps[-1], [NS(is_me=(i == k)) for i in range(30)])[0]) for k in range(30)}
    assert counts == {11}


def test_standings_rows_dont_flicker_over_a_race(oapp, race):
    """Per visas lenktynių nuotraukas eilučių skaičius nekinta (anksčiau „dingdavo“ žmonės)."""
    eng, snaps = race
    w = oapp.widgets["standings"]
    w.cfg.update(filter="top_around", top_n=3, around_n=4, height=None, max_rows=26)
    n = set()
    for s in snaps:
        w.push(s, force=True)
        n.add(sum(1 for m in w._meta if m[0] == "car"))
    assert len(n) == 1, n


def test_team_name_column(oapp, race):
    from types import SimpleNamespace as NS
    w = oapp.widgets["standings"]
    assert w.team_cell("team", NS(team="LTH Ąžuolai", name="Ignas Žiūraitis"))[1] == "LTH Ąžuolai"
    # lenktynės be komandų: iRacing TeamName = vardas -> nerodom dvigubai
    assert w.team_cell("team", NS(team="Ignas Žiūraitis", name="Ignas Žiūraitis"))[1] == ""
    eng, snaps = race
    w.cfg["columns"] = dict(w.cfg.get("columns") or {}, team=True)
    w.push(snaps[-1], force=True)
    rel = oapp.widgets["relative"]
    rel.cfg["columns"] = dict(rel.cfg.get("columns") or {}, team=True)
    rel.push(snaps[-1], force=True)


# ---------------------------------------------------------------- skaitomumas
@pytest.mark.parametrize("opacity", [1.0, 0.6, 0.4])
def test_every_theme_text_is_readable(qapp, opacity):
    """Kiekvienos temos teksto spalvos su permatomu fonu ant tamsaus ir šviesaus žaidimo vaizdo
    turi bent 4.5:1 kontrastą (WCAG AA), tekstas - bent 7:1."""
    from lth_overlays.theme import THEMES, Palette, contrast_ratio, effective_bgs
    bad = []
    for key, t in THEMES.items():
        pal = Palette(key, opacity)
        bgs = effective_bgs(t["bg"], t["bg_alpha"] * opacity)
        for k in ("text", "dim", "good", "bad", "purple", "blue", "red", "pit", "yellow"):
            c = getattr(pal, k)
            worst = min(contrast_ratio((c.red(), c.green(), c.blue()), b) for b in bgs)
            need = 7.0 if k == "text" else 4.5
            if t["bg_alpha"] * opacity < 0.35:
                need = 3.0
            # fiziškai daugiau neįmanoma (permatomas fonas ant šviesaus vaizdo) - tada bent beveik maksimumas
            best = max(min(contrast_ratio(x, b) for b in bgs) for x in ((255, 255, 255), (0, 0, 0)))
            need = min(need, best - 0.6 if k == "text" else best * 0.55)
            if worst < need - 0.05:
                bad.append((key, k, round(worst, 2), round(best, 2)))
            if best < 7.0:
                assert pal.shadow  # tada tekstui padeda šešėlis
    assert not bad, bad


def test_high_contrast_is_brighter(qapp):
    from lth_overlays.theme import Palette
    n, h = Palette("lth", 1.0, None, "normal"), Palette("lth", 1.0, None, "high")
    assert h.dim.lightness() > n.dim.lightness()


def test_colours_keep_their_hue(qapp):
    """Pašviesinta žalia lieka žalia (ne balta) - spalvų prasmė išlieka."""
    from lth_overlays.theme import Palette
    pal = Palette("glass", 1.0)
    g = pal.good
    assert g.green() > g.red() and g.green() > g.blue()
    b = pal.bad
    assert b.red() > b.green()


def test_sharp_text_is_default(oapp):
    from PySide6.QtGui import QFont
    w = oapp.widgets["standings"]
    assert w.fonts.sharp
    assert w.fonts.base.hintingPreference() == QFont.HintingPreference.PreferFullHinting
    assert oapp.config.data.get("text_contrast", "high") == "high"


def test_minimal_look_hides_everything_around(oapp, race):
    eng, snaps = race
    for name in ("standings", "relative", "track_map", "weather", "fuel"):
        w = oapp.widgets.get(name)
        if w is None:
            continue
        w.cfg["minimal"] = True
        w.apply_settings()
        assert w.pal.bg.alpha() > 0  # 0.7.6: background stays (weather was unreadable without it)
        assert not w.show_header() and w.outline_style() is None
        w.push(snaps[-1], force=True)
        assert not w.grab().isNull()
        w.cfg["minimal"] = False
        w.apply_settings()
        assert w.show_header()


def test_shaped_themes_keep_text_inside(oapp, race):
    """Pasvirusių šonų / nukirstų kampų temose tekstas atitraukiamas nuo krašto (nenukerpamas)."""
    eng, snaps = race
    w = oapp.widgets["standings"]
    for theme, shape in (("velocity", "slant"), ("pitwall", "chamfer"), ("lth", "round")):
        oapp.config.data["theme"] = theme
        oapp.theme = theme
        w.apply_settings()
        assert w.pal.shape == shape
        w.push(snaps[-1], force=True)
        cols = w.layout(w._cols)
        first_x = min(x for x, _ in cols.values())
        if shape == "slant":
            assert first_x >= w.shape_cut()
        elif shape == "round":
            assert w.shape_inset() == 0
    oapp.config.data["theme"] = "lth"
    oapp.theme = "lth"


# ---------------------------------------------------------------- 0.7.2: names saved by 0.7.0
def test_saved_mojibake_names_are_repaired(tmp_path):
    """0.7.0 saved "Å½iÅ«raitis" (UTF-8 read as cp1252) in config / sessions; it must load as Žiūraitis."""
    import json
    from lth_timing.irsdk import repair, repair_text
    names = ["Žiūraitis", "Čepulis", "Ąžuolas Ęėįšųū", "Åsa Öberg", "Müller", "José", "Juozas"]
    for n in names:
        broken = n.encode("utf-8").decode("cp1252", errors="replace")
        assert repair_text(broken) == n, (broken, n)
        assert repair_text(n) == n  # real names never change
    # lost byte (č = C4 8D, Latvian ā = C4 81, Đ = C4 90 all became "Ä\ufffd"): left as is when unsure
    # (after a vowel it can only be č, see test_v092)
    for n in ("Jānis", "Đurić"):
        broken = n.encode("utf-8").decode("cp1252", errors="replace")
        assert repair_text(broken) == broken
    assert repair({"driver_name": "Ignas Å½iÅ«raitis", "x": [1, "Å½"]}) == {"driver_name": "Ignas Žiūraitis", "x": [1, "Ž"]}
    from lth_overlays.config import Config
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"version": 9, "driver_name": "Ignas Å½iÅ«raitis"}), encoding="utf-8")
    assert Config(str(p)).data["driver_name"] == "Ignas Žiūraitis"


def test_stats_saved_with_recording_off(tmp_path):
    """"Record my laps" off: no telemetry files, but laps and time still reach Overview stats."""
    from lth_overlays.sessions import SessionStore, stats
    from lth_timing.engine import TimingEngine
    from lth_timing.sim import SimRace
    sim = SimRace(n_cars=6, events=False, record=False)
    eng = TimingEngine()
    eng.recorder.enabled = False
    eng.set_session(sim.model)
    for _ in range(60 * 400):
        eng.update(sim.step())
    rec = eng.recorder
    assert len(rec.laps) >= 3 and not any(x.has_trace for x in rec.laps)
    assert rec.best() is None  # nothing to compare in Telemetry
    store = SessionStore(str(tmp_path))
    assert store.observe(rec, None, files=True) >= 3
    items = store.list()
    assert len(items) == 1 and items[0][1]["traces"] is False and len(items[0][1]["laps"]) >= 3
    import os
    assert not [n for n in os.listdir(items[0][0]) if n.endswith(".lthlap")]
    st = stats(items)
    assert st, st


def test_recording_toggled_mid_lap_does_not_break():
    from lth_timing.engine import TimingEngine
    from lth_timing.sim import SimRace
    sim = SimRace(n_cars=4, events=False, record=False)
    eng = TimingEngine()
    eng.set_session(sim.model)
    for i in range(60 * 300):
        if i % 1500 == 700:
            eng.recorder.enabled = not eng.recorder.enabled
        eng.update(sim.step())
    assert len(eng.recorder.laps) >= 2


# ---------------------------------------------------------------- review fixes (0.7.3)
def test_light_theme_minimal_has_dark_shadow(qapp):
    from lth_overlays.theme import Palette, _lum
    for th in ("light", "ice"):
        pal = Palette(th, 0.0, None, "high")
        txt = (pal.text.red(), pal.text.green(), pal.text.blue())
        light_text = _lum(txt) > 0.4
        assert (pal.shadow_color.red() == 0) == light_text, th


def test_saved_better_map_is_not_downgraded(tmp_path):
    import json
    from tests.test_trackmap_refine import _drive, _lap_frames
    from lth_timing.trackmap import TrackMap
    tm = TrackMap(str(tmp_path))
    tm.set_track("indy")
    _drive(tm, [_lap_frames() for _ in range(4)] + [_lap_frames()[:5]])
    assert tm.laps_used == 4
    tm2 = TrackMap(str(tmp_path))
    tm2.set_track("indy")
    before = tm2.points.copy()
    _drive(tm2, [_lap_frames(weave_m=6), _lap_frames(weave_m=6), _lap_frames()[:5]])
    assert tm2.laps_used == 4 and (tm2.points == before).all()
    assert json.load(open(tmp_path / "indy.json"))["laps"] == 4


def test_session_files_written_after_saving_turned_on(tmp_path):
    import os
    from lth_overlays.sessions import SessionStore
    from lth_timing.engine import TimingEngine
    from lth_timing.sim import SimRace
    sim = SimRace(n_cars=4, events=False, record=False)
    eng = TimingEngine()
    eng.set_session(sim.model)
    for _ in range(60 * 250):
        eng.update(sim.step())
    st = SessionStore(str(tmp_path))
    n = st.observe(eng.recorder, None, files=False)
    assert n >= 2
    folder = st.list()[0][0]
    assert not [f for f in os.listdir(folder) if f.endswith(".lthlap")]
    eng.recorder.version += 1
    st.observe(eng.recorder, None, files=True)
    assert len([f for f in os.listdir(folder) if f.endswith(".lthlap")]) >= 2
    assert len(st.list()[0][1]["laps"]) == len([x for x in eng.recorder.laps if x.lap_time > 0])


def test_bundled_wheels_and_gear_box(qapp):
    from PySide6.QtGui import QImage
    from lth_overlays.registry import WHEEL_OPTIONS, wheel_files
    files = wheel_files()
    assert len(files) >= 39 and "Fanatec CSL GT3" in files
    assert "file:Fanatec CSL GT3" in WHEEL_OPTIONS and WHEEL_OPTIONS["auto"] == "Auto"
    for path in files.values():
        img = QImage(path)
        assert not img.isNull() and img.hasAlphaChannel(), path
        assert img.pixelColor(0, 0).alpha() == 0, path  # no white background left in the corner


def test_double_encoded_names_from_iracing():
    """0.7.4 on a real PC still showed "Ignas Å½iÅ«raitis": the YAML itself carried the broken text."""
    from lth_timing.irsdk import LiveSource, decode_session, repair
    from lth_timing.sessioninfo import build_model, parse_yaml
    broken = YAML.replace("Ignas Žiūraitis", "Ignas Žiūraitis".encode("utf-8").decode("cp1252"))
    raw = broken.encode("utf-8") + b"\0"
    m = build_model(repair(parse_yaml(decode_session(raw))))
    assert m.drivers[0].name == "Ignas Žiūraitis" and m.drivers[1].name == "Šarūnas Ėglė"
    # the live reader uses the same path
    sdk = LiveSource.__new__(LiveSource)
    import threading
    sdk._lock = threading.Lock()
    sdk.session = None
    sdk._session_update = 0
    sdk._parse_session(raw, 1)
    assert sdk.session.drivers[0].name == "Ignas Žiūraitis"


# ---------------------------------------------------------------- 0.7.8 Rejoin triggers
def test_rejoin_triggers_on_grass_not_in_slow_corners(oapp, race):
    """Grass under the car shows it (iRacing's off-track needs 4 wheels out); a slow hairpin does not."""
    import copy
    from dataclasses import replace
    eng, snaps = race
    w = oapp.widgets["rejoin"]
    s0 = snaps[-1]
    me = next(r for r in s0.cars if r.is_me)

    def snap_with(speed, surface, pct):
        s = copy.copy(s0)
        s.on_track, s.watching, s.session_state, s.track_key = True, False, 4, "t"
        s.player = replace(s0.player, speed=speed, surface=surface, lap_pct=pct, valid=True, on_pit_road=False)
        s.cars = [replace(r, status="track") if r.is_me else r for r in s0.cars]
        return s

    w._until = 0.0
    for i in range(400):  # learn a lap: a 10 m/s hairpin around 0.5, 50 m/s elsewhere
        pct = i / 400
        v = 10.0 if 0.48 < pct < 0.52 else 50.0
        w.content_key(snap_with(v, 3, pct))
    w._until = 0.0
    assert w.content_key(snap_with(10.0, 3, 0.50)) is None  # slow hairpin at its normal speed: nothing
    # two wheels on grass at full speed, or a moment on the astroturf behind a kerb: nothing (Šymka: false "rejoin")
    assert w.content_key(snap_with(48.0, 17, 0.30)) is None
    assert w.content_key(snap_with(30.0, 27, 0.30)) is None
    import lth_overlays.widgets.alerts as al
    clock = [1000.0]
    real = al.time.monotonic
    al.time.monotonic = lambda: clock[0]
    try:
        w._until, w._mat_since = 0.0, None
        assert w.content_key(snap_with(25.0, 17, 0.30)) is None  # just went onto the grass and slowing
        clock[0] += 0.6
        assert w.content_key(snap_with(25.0, 17, 0.30)) is not None  # still on grass, much slower than usual: show
        clock[0] += 5.0
        w._until, w._mat_since = 0.0, None
    finally:
        al.time.monotonic = real
    w._until = 0.0
    assert w.content_key(snap_with(8.0, 3, 0.30)) is not None  # stopped where I'm usually fast: show
