"""0.10.0 greitaveika: sesijos YAML, OBS kadrų PNG, Inputs kreivės, radaro fonas, stream sceną piešiantis ciklas.

Visi pagreitinimai turi duoti tą patį rezultatą kaip lėtasis kelias - čia lyginami abu."""
import json
import os
import random
import re
import shutil
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402
import pytest  # noqa: E402
import yaml  # noqa: E402

from lth_timing import sessioninfo as si  # noqa: E402

NODE = shutil.which("node")


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def oapp(qapp, tmp_path_factory):
    from PySide6.QtCore import QRect
    from lth_overlays.app import OverlayApp
    from lth_overlays.config import Config
    from lth_overlays.sources import DemoSource
    d = tmp_path_factory.mktemp("perf")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("XDG_CONFIG_HOME", str(d))
        mp.setenv("APPDATA", str(d))
        app = OverlayApp(qapp, DemoSource, Config(str(d / "config.json")), virtual_screen=QRect(0, 0, 1920, 1080))
        yield app
        for w in app.widgets.values():
            w.close()


# ---------------------------------------------------------------- 1. sesijos YAML
NAMES = ["Žiūraitis Kačinskas", "Jonas: Petras", "a # b", "#1 driver", '"Ace" Smith', 'Bob "Ace" Smith', "O'Neil", "'x'", "",
         "- dash", "-", "007", "12", "1.50", "yes", "No", "null", "~", "back\\slash", "[TAG] Name", "{x}", "@home", "*star",
         "&and", "!bang", "%pct", "| pipe", "> more", "`tick`", "?", "trail   ", "   lead", "name:", "名前", "😀 Fast", '"', '""',
         "1:30", "2024-05-12", "0x1F", "Å. Åsa", "a\\nb", "=", "<<", "---", "..."]


def full(text):
    """Lėtasis kelias (kaip iki 0.10.0)."""
    text = si._UNSAFE_KEYS.sub(si._quote, text.rstrip("\x00"))
    data = yaml.load(text, Loader=si._Loader)
    return data if isinstance(data, dict) else {}


def outcome(fn, text):
    """repr skiria ir tipus: 1, 1.0 ir True nėra tas pats."""
    try:
        return repr(fn(text))
    except Exception:  # noqa: BLE001 - sugadintą tekstą abu turi atmesti
        return "error"


def session(n=72, names=NAMES, cr=False):
    L = ["---", "WeekendInfo:", " TrackName: spa 2024 up", " TrackID: 523", " TrackLength: 6.93 km",
         " TrackDisplayName: Circuit de Spa: GP", " TrackConfigName: ", " TrackLatitude: 50.43 m", " TrackWindVel: 0.89 m/s",
         " LeagueID: 55", " SubSessionID: 777", " WeekendOptions:", "  Date: 2026-05-12", "  TimeOfDay: 2:00 pm",
         "  IncidentLimit: 17", "  QualifyScoring: best lap", " TelemetryOptions:", '  TelemetryDiskFile: ""', "",
         "SessionInfo:", " CurrentSessionNum: 2", " Sessions:"]
    for s, kind in enumerate(("Practice", "Lone Qualify", "Race")):
        L += [f" - SessionNum: {s}", "   SessionLaps: unlimited", "   SessionTime: 2400.0000 sec", f"   SessionType: {kind}",
              f"   SessionName: {kind.upper()}", "   SessionTrackRubberState: moderately low usage", "   ResultsPositions:"]
        for i in range(n if s else 0):
            L += [f"   - Position: {i + 1}", f"     CarIdx: {i}", f"     FastestTime: {137 + i * .11:.4f}", "     Time: -1.0000",
                  f"     LapsComplete: {i % 9}", "     LapsDriven: 12.310", "     ReasonOutStr: Running"]
        L += ["   ResultsFastestLap:", "   - CarIdx: 255", "     FastestTime: -1.0000"]
    L += ["", "QualifyResultsInfo:", " Results:"]
    for i in range(n):
        L += [f" - Position: {i}", f"   CarIdx: {i}", f"   FastestTime: {136 + i * .1:.4f}"]
    L += ["", "CameraInfo:", " Groups:", " - GroupNum: 1", "   GroupName: Nose", "   Cameras:", "   - CameraNum: 1",
          "     CameraName: CamNose", "", "RadioInfo:", " Radios:", " - RadioNum: 0", "   Frequencies:", "   - FrequencyNum: 0",
          '     FrequencyName: "@ALLTEAMS"', "", "DriverInfo:", " DriverCarIdx: 7", " DriverHeadPosX: -0.427",
          " DriverCarFuelMaxLtr: 104.000", " DriverCarMaxFuelPct: 1.000", " DriverCarVersion: 2026.05.03.02",
          " DriverSetupName: spa: race #2.sto", " DriverTires:", " - TireIndex: 0", '   TireCompoundType: "Hard"',
          " Drivers:"]
    for i in range(n):
        nm = names[i % len(names)]
        L += [f" - CarIdx: {i}", f"   UserName: {nm}", f"   AbbrevName: {nm}", "   Initials: ", f"   UserID: {100000 + i}",
              f"   TeamName: {nm}", f'   CarNumber: "{i:03d}"', f"   CarNumberRaw: {i}", "   CarPath: bmwm4gt3",
              "   CarClassID: 2708", "   CarIsPaceCar: 0", "   CarScreenName: BMW M4 GT3 EVO", "   CarCfgName: ",
              "   CarClassShortName: ", "   CarClassMaxFuelPct: 1.000 %", "   CarClassColor: 0xffda59",
              "   CarClassEstLapTime: 137.4513", f"   IRating: {1200 + i * 61}", "   LicString: B 3.12", "   LicColor: 0x00c702",
              "   IsSpectator: 0", "   CarDesignStr: 0,ffffff,ed2129,2a3795", "   FlairID: 125", "   FlairName: Lithuania"]
    L += ["", "SplitTimeInfo:", " Sectors:", " - SectorNum: 0", "   SectorStartPct: 0.000000", " - SectorNum: 1",
          "   SectorStartPct: 0.330000", "", "CarSetup:", " UpdateCount: 3", " TiresAero:", "  LeftFront:",
          "   StartingPressure: 138 kPa", "   LastTempsOMI: 40C, 41C, 42C", "   ToeIn: -0.5 mm", "", "..."]
    return ("\r\n" if cr else "\n").join(L) + "\n"


def test_fast_yaml_reads_a_whole_session():
    for cr in (False, True):
        text = session(cr=cr)
        assert repr(si._parse_fast(text)) == repr(full(text))  # greitasis kelias, be PyYAML
        assert repr(si.parse_yaml(text + "\x00" * 50)) == repr(full(text))
    m = si.build_model(si.parse_yaml(session()), 5)
    assert m == si.build_model(full(session()), 5)
    assert len(m.drivers) == 72 and m.drivers[1].name == "Jonas: Petras" and m.drivers[2].name == "a # b"
    assert [m.drivers[i].number for i in (0, 7, 71)] == ["000", "007", "071"]  # vedantys nuliai lieka
    assert m.drivers[0].name == "Žiūraitis Kačinskas" and m.drivers[11].name == "007"
    assert m.drivers[0].class_color == 0xFFDA59 and m.grid[3] == 4 and m.incident_limit == 17


@pytest.mark.parametrize("name", NAMES)
def test_fast_yaml_odd_names(name):
    text = session(3, [name])
    assert repr(si._parse_fast(text)) == repr(full(text))
    raw = f"DriverInfo:\n Drivers:\n - CarIdx: 1\n   CarPath: {name}\n   CarNumber: {name}\n   IRating: 5\n"  # laukai be kabučių
    assert outcome(si.parse_yaml, raw) == outcome(full, raw)


def test_fast_yaml_control_characters():
    for ch in ("\t", "\r", "\x85", "\u2028", "\ufeff", "\x01", "\x00", "\xa0"):
        for text in (session(2, [f"a{ch}b"]), session(2, [f"{ch}"]), f"A:\n B: x{ch}y\n C: 1\n"):
            assert outcome(si.parse_yaml, text) == outcome(full, text), repr(ch)


def test_fast_yaml_cut_text():
    """iRacing gali tekstą rašyti, kol mes jį skaitom: nukirptas bet kurioje vietoje turi duoti tą patį, ką ir PyYAML."""
    text = session(2)
    for i in range(0, len(text), 7):
        assert outcome(si.parse_yaml, text[:i]) == outcome(full, text[:i]), text[max(0, i - 60):i]


VALUES = NAMES + ["-1", "-0", "1.", "-.5", "1e5", "1.0e+5", "1_000", "08", "+1", "Off", "true", "y", "3 N/mm", "40C, 41C", "12 in",
                  "a: b", "a:b", "a #b", "a#b", '"a', '"a" b', '"a" # c', '"a\\"b"', "'a''b'", "[1]", "[a", "{a: 1}", ".inf",
                  ".nan", "00.5", "a\tb", "1:30 pm", "0b11", "  ", "- a", "%", ".", "2024-13-40", "5 #2"]
KEYS = ["UserName", "TeamName", "LicString", "CarNumber", "Foo", "A_1"] * 4 + ["Yes", "on", "1", "1st", "Null", "a b", "K-", '"q"', "Ą"]


def _tree(r, ind=0, depth=0):
    out = []
    for _ in range(r.randint(1, 4)):
        key, x = r.choice(KEYS), r.random()
        if depth < 3 and x < .2:
            out += [f"{' ' * ind}{key}:"] + _tree(r, ind + r.randint(1, 2), depth + 1)
        elif depth < 3 and x < .4:
            out.append(f"{' ' * ind}{key}:")
            at = ind + r.choice((0, 0, 1))
            for _ in range(r.randint(1, 3)):
                item = _tree(r, at + 2, depth + 1)
                out += [" " * at + "- " + item[0][at + 2:]] + item[1:]
        else:
            out.append(f"{' ' * ind}{key}:{r.choice((' ', ' ', ' ', '  ', ''))}{r.choice(VALUES if r.random() < .3 else VALUES[:1] + ['5', 'x y', ''])}")
    return out


def test_fast_yaml_same_as_pyyaml_on_random_text():
    r = random.Random(10)
    fast = 0
    for n in range(2500):
        lines = _tree(r)
        for _ in range(r.choice((0, 0, 1, 2))):  # sugadinta eilutė
            i, x = r.randrange(len(lines)), r.random()
            if x < .3 and len(lines) > 1:
                del lines[i]
            elif x < .6:
                lines[i] = " " * r.randint(0, 5) + lines[i].lstrip()
            else:
                lines.insert(i, r.choice(("", "   ", "# note", "- ", "text", "...", "---")))
        text = "\n".join(["---"] * r.randint(0, 1) + lines + ["...", ""] * r.randint(0, 1))
        want = outcome(full, text)
        assert outcome(si.parse_yaml, text) == want, text
        try:
            got = repr(si._parse_fast(text))
        except Exception:  # noqa: BLE001 - perduota PyYAML
            continue
        assert got == want, text
        fast += 1
    assert fast > 300


def test_repair_text_shortcut():
    from lth_timing.irsdk import repair, repair_text
    assert repair_text("Å½iÅ«raitis") == "Žiūraitis" and repair_text("plain") == "plain" and repair_text(5) == 5
    assert repair({"Å½": ["Å½", 1, None]}) == {"Ž": ["Ž", 1, None]}


# ---------------------------------------------------------------- 2. OBS kadrų PNG
def _qt_png(img):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    assert img.save(buf, "PNG", 85)
    return bytes(ba.data())


def _decode(png):
    from PySide6.QtGui import QImage
    img = QImage.fromData(png, "PNG")
    assert not img.isNull()
    return img.convertToFormat(QImage.Format.Format_RGBA8888)


def test_png_every_premultiplied_pixel(qapp):
    """Visos leistinos (permatomumas, spalva) poros: iškoduota tiksliai tai, ką duoda ir Qt."""
    from PySide6.QtGui import QImage
    from lth_overlays.obs import png_bytes
    a = np.arange(256, dtype=np.uint32)[:, None]
    c = np.minimum(np.arange(256, dtype=np.uint32)[None, :], a)
    px = np.ascontiguousarray(a << 24 | c << 16 | (a - c) << 8 | (c // 2))
    img = QImage(px.tobytes(), 256, 256, 1024, QImage.Format.Format_ARGB32_Premultiplied).copy()
    out = _decode(png_bytes(img))
    assert (out.width(), out.height()) == (256, 256) and out == _decode(_qt_png(img))
    assert out == img.convertToFormat(QImage.Format.Format_RGBA8888)


def test_png_sizes(qapp):
    from PySide6.QtGui import QImage
    from lth_overlays.obs import png_bytes
    r = np.random.default_rng(1)
    for w, h in ((1, 1), (1, 9), (3, 2), (257, 5), (640, 1)):
        px = r.integers(0, 2 ** 32, (h, w), dtype=np.uint32) | 0xFF000000
        img = QImage(px.tobytes(), w, h, w * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()
        img.setDevicePixelRatio(1.5)
        out = _decode(png_bytes(img))
        assert (out.width(), out.height()) == (w, h) and out == _decode(_qt_png(img))


def test_png_of_real_overlays(oapp, monkeypatch):
    from PySide6.QtGui import QImage
    from lth_overlays.obs import ObsServer, png_bytes
    seen = []
    monkeypatch.setattr(oapp.obs, "_encode", lambda img: seen.append(QImage(img)) or ObsServer._encode(oapp.obs, img))
    snap = oapp.preview_snapshot(wait=True)
    for name in ("standings", "inputs", "weather"):
        oapp.obs._render(name, True, snap)
        png = oapp.obs.frame(name, True)[1]
        old = _qt_png(seen[-1])
        assert png == png_bytes(seen[-1]) and _decode(png) == _decode(old)
        assert len(png) < len(old) * 1.5 + 2048, name  # dydis išlieka panašus


# ---------------------------------------------------------------- 3. Inputs
def test_polyline_has_the_same_numbers(qapp):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPolygonF
    from lth_overlays.widgets.car import polyline
    r = np.random.default_rng(2)
    for n in (0, 1, 2, 170):
        for dt in (np.float64, np.float32):
            xs, ys = r.normal(0, 1e3, n), r.normal(0, 1e3, n).astype(dt)
            q = polyline(xs, ys)
            assert [(p.x(), p.y()) for p in q] == list(zip(xs.tolist(), ys.tolist()))
            assert q == QPolygonF(list(map(QPointF, xs.tolist(), ys.tolist())))


def _shot(w, width, height, z=1.0):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QImage, QRegion
    from PySide6.QtWidgets import QWidget
    w.resize(width, height)
    w.obs_dpr = z
    img = QImage(round(width * z), round(height * z), QImage.Format.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(z)
    img.fill(0)
    w.render(img, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
    return img


@pytest.fixture()
def widget(oapp, monkeypatch):
    """widget(vardas) - atskira valdiklio kopija, nustatymai po testo grąžinami."""
    import copy
    from lth_overlays.registry import BY_NAME
    cfg = copy.deepcopy(oapp.config.data)
    theme, made = oapp.theme, []

    def make(name):
        w = BY_NAME[name].load()(oapp)
        w.preview_mode = True
        made.append(w)
        return w
    yield make
    for w in made:
        w.deleteLater()
    oapp.config.data.clear()
    oapp.config.data.update(cfg)
    oapp.theme = theme


def test_inputs_pixels_are_the_same(widget, monkeypatch):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPolygonF
    from lth_overlays.widgets import car
    w = widget("inputs")
    w.cfg["show_clutch"] = True
    w.apply_settings()
    t = np.arange(240) / 60
    tr = {"throttle": np.clip(np.sin(t * 3), 0, 1), "brake": np.clip(-np.sin(t * 3), 0, 1), "clutch": (t % 1 > .9) * 1.0,
          "steer": np.sin(t * 2) * 2, "abs": (np.sin(t * 40) > .5) * 1.0}
    old = lambda xs, ys: QPolygonF(list(map(QPointF, xs.tolist(), ys.tolist())))  # noqa: E731
    for z in (1.0, 1.25, 2.0):
        for seq, head in ((1000, 998.37), (1003, 1001.0), (1007, None)):
            w._view = ({k: v.astype(np.float32) for k, v in tr.items()}, .4, .7, .1, True, 51.2, 4, .6, seq, head, 240)
            new = _shot(w, 420, 110, z)
            with monkeypatch.context() as mp:
                mp.setattr(car, "polyline", old)
                assert _shot(w, 420, 110, z) == new, (z, seq)


# ---------------------------------------------------------------- 4. radaras
def _base_as_before(w, p, r, rng):
    """Fonas ir linijos tiesiai į valdiklį - kaip iki 0.10.0."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QPen
    pal = w.pal
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(pal.bg)
    p.drawRoundedRect(r, pal.radius * 2, pal.radius * 2)
    k = (r.height() / 2 - 6) / (rng + 4.8 / 2)
    p.setPen(QPen(pal.row_alt, 1, Qt.PenStyle.DotLine))
    for m in (5, 10, 20, 40):
        if m <= rng:
            for s in (-1, 1):
                y = r.center().y() - s * m * k
                p.drawLine(QPointF(r.left() + 6, y), QPointF(r.right() - 6, y))


def test_radar_pixels_are_the_same_after_any_change(oapp, widget, monkeypatch):
    from lth_overlays.widgets.race import RadarWidget
    w = widget("radar")
    views = (((-6.0, 12.0), 1, 0, 20.0), ((), 0, 0, 20.0), ((3.1,), 2, 1, 45.0))
    shots = set()
    # ta pati valdiklio kopija: po kiekvieno pakeitimo fonas turi būti naujas
    for theme in ("lth", "velocity", "pitwall", "light", "lth"):  # apvali, pasvirusi, nukirsta forma
        oapp.theme = theme
        for opacity, scale in ((1.0, 1.0), (.55, 1.4)):
            w.cfg.update(opacity=opacity, scale=scale)
            w.apply_settings()
            for z in (1.0, 1.25, 2.0):
                for size in ((170, 221), (171, 203)):
                    for view in views:
                        w._view = view
                        new = _shot(w, *size, z)
                        with monkeypatch.context() as mp:
                            mp.setattr(RadarWidget, "_draw_base", _base_as_before)
                            assert _shot(w, *size, z) == new, (theme, opacity, scale, z, size, view)
                        shots.add(bytes(new.constBits()))
    assert len(shots) > 100


def test_radar_background_is_drawn_once(widget, monkeypatch):
    w = widget("radar")
    w._view = ((8.0,), 0, 0, 20.0)
    _shot(w, 170, 221)
    kept = w._base[1]
    w._view = ((7.5,), 1, 0, 20.0)
    _shot(w, 170, 221)
    assert w._base[1] is kept
    for change in (lambda: w.apply_settings(), lambda: setattr(w, "_view", ((7.5,), 1, 0, 30.0))):
        change()
        w._view = w._view or ((7.5,), 1, 0, 20.0)
        _shot(w, 170, 221)
        assert w._base[1] is not kept
        kept = w._base[1]


# ---------------------------------------------------------------- 5. stream scenos ciklas
LOOP_TEST = r"""
const assert = require("node:assert/strict");
let clock = 0, queue = new Map(), nid = 1, ran = 0, drawn = 0, cleared = 0, every = [];
const requestAnimationFrame = (f) => { queue.set(nid, f); return nid++; };
const cancelAnimationFrame = (i) => queue.delete(i);
const performance = {now: () => clock}, setInterval = (f, ms) => every.push([f, ms, clock]);
const document = {visibilityState: "visible", addEventListener: (n, f) => { document.fire = f; }};
const ctx = new Proxy({}, {get: (o, k) => k === "clearRect" ? () => cleared++ : () => {}, set: () => true});
const W = 1920, H = 1080, basePal = {bg: "#000"}, makeBase = () => ({});
let state = {quality: "full"}, scene = "live", holes = [], holeRound = 0, editing = false, wakeAt = 0, base = null;
let idea = () => { drawn++; };
const wake = () => { wakeAt = performance.now(); run(); };  // as in engine.js
/*LOOP*/
const go = (ms) => {  // plays ms of time at 60 Hz; answers [frames, pictures]
  const a = ran, b = drawn;
  for (const end = clock + ms; clock < end;) {
    clock += 1000 / 60;
    for (const e of every) if (clock - e[2] >= e[1]) { e[2] = clock; e[0](); }
    assert(queue.size <= 1, "two loops");
    const q = [...queue.values()]; queue.clear();
    for (const f of q) { ran++; f(clock); }
  }
  return [ran - a, drawn - b];
};
const stops = (what) => { go(400); const c = cleared; assert.deepEqual(go(2000), [0, 0], what); assert.equal(cleared, c); };
const runs = (what, ms) => { const [f, d] = go(ms || 1000); assert(f > 50 * (ms || 1000) / 1000 - 20 && d > 10, what + " " + f + " " + d); };
loop();
stops("live without a camera");
assert(cleared >= 1);
holes = [[1, 2, 3, 4]]; run(); runs("camera on");
holes = []; run(); go(50); assert(cleared > 1); stops("camera off");
for (const s of ["intro", "starting", "brb", "outro"]) { scene = s; run(); runs(s); scene = "live"; run(); stops("back to live"); }
holes = [[1, 2, 3, 4]]; runs("changed without run()"); holes = []; stops("again");
scene = "starting"; run(); runs("scene"); idea = null; stops("own media"); idea = () => { drawn++; }; run(); runs("media removed");
state.quality = "still"; wake(); runs("still moves after a change"); go(2500); stops("still picture");
wake(); runs("changed"); go(2500); stops("still picture 2");
editing = true; run(); go(3000); runs("edit mode"); editing = false; go(100); stops("edit off");
let ok = false; idea = () => { drawn++; }; idea.ready = () => ok; wake(); go(6000); runs("3D still loading"); ok = true; runs("3D loaded"); go(2500); stops("3D still");
state.quality = "light"; run(); runs("quality");
paused = true; loop(); stops("paused"); wake(); run(); stops("paused, state changed"); paused = false; loop(); runs("pause off");
document.visibilityState = "hidden"; document.fire(); stops("hidden"); wake(); stops("hidden, changed");
document.visibilityState = "visible"; document.fire(); runs("visible");
"""


@pytest.mark.skipif(NODE is None, reason="no Node.js")
def test_scene_loop_stops_and_always_resumes(tmp_path):
    with open(os.path.join(ROOT, "lth_overlays", "data", "stream", "engine.js"), encoding="utf-8") as fh:
        src = fh.read()
    code = re.search(r"-- loop\n(.*?)\n  // -{10,} editor:", src, re.S).group(1)
    assert "function wake() { wakeAt = performance.now(); run(); }" in src
    build = re.search(r"\n  function build\(\) \{\n(.*?)\n  \}\n", src, re.S).group(1)
    assert build.rstrip().splitlines()[-1].strip().startswith("run();") and "return" not in build  # visada pasiekiama
    p = tmp_path / "loop.js"
    p.write_text('"use strict";\n' + LOOP_TEST.replace("/*LOOP*/", code), encoding="utf-8")
    r = subprocess.run([NODE, str(p)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, json.dumps(r.stderr[-1500:])
