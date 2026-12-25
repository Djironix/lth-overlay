"""0.9.2: Inputs kreivė slenka tolygiai, LT raidės su vienu blogu baitu sesijos tekste, nauji logotipai."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- lietuviškos raidės
YAML = ("DriverInfo:\n Drivers:\n - CarIdx: 0\n   UserName: Miroslav Petkevič\n - CarIdx: 1\n"
        "   UserName: Žygimantas Šimkus\n - CarIdx: 2\n   UserName: Jānis Bērziņš\n").encode("utf-8")


def _names(raw):
    from lth_timing.irsdk import clean_yaml, decode_session, repair
    from lth_timing.sessioninfo import parse_yaml
    return [d["UserName"] for d in repair(parse_yaml(clean_yaml(decode_session(raw))))["DriverInfo"]["Drivers"]]


def test_one_bad_byte_does_not_break_other_names():
    good = ["Miroslav Petkevič", "Žygimantas Šimkus", "Jānis Bērziņš"]
    assert _names(YAML) == good
    assert _names(YAML + b" - CarIdx: 3\n   UserName: Jos\xe9 M\xfcller\n") == good + ["José Müller"]
    # vardas, nukirptas per vidurį raidės: pusė raidės nerodoma, kiti nenukenčia
    assert _names(YAML + "   ".encode() + b"\n - CarIdx: 3\n   UserName: Jonas Petkevi\xc4\n") == good + ["Jonas Petkevi"]


def test_double_encoded_names():
    from lth_timing.irsdk import repair_text
    for name in ("Miroslav Petkevič", "Ąžuolas Čepas", "Šarūnas Įvadas"):
        for enc in ("latin-1",):
            assert repair_text(name.encode("utf-8").decode(enc)) == name
        assert _names(YAML.replace("Miroslav Petkevič".encode(), name.encode().decode("latin-1").encode()))[0] == name


def test_names_saved_with_a_lost_byte():
    from lth_timing.irsdk import repair_text
    assert repair_text("Miroslav PetkeviÄ\ufffd") == "Miroslav Petkevič"
    assert repair_text("Å½ydrÅ«nas KaÄ\ufffdinskas") == "Žydrūnas Kačinskas"
    for unsure in ("JÄ\ufffdnis", "Ä\ufffduriÄ‡"):  # ā ar č, Đ ar č - nespėjam
        assert "\ufffd" in repair_text(unsure)
    assert repair_text("Åsa Ärlig") == "Åsa Ärlig"


# ---------------------------------------------------------------- Inputs
class _F:
    BrakeABSactive = False

    def __init__(self, t, thr=0.0):
        self.v = {"SessionTime": t, "Throttle": thr, "Brake": 0.0, "Clutch": 1.0, "SteeringWheelAngle": 0.0}

    def get(self, k, d=None):
        return self.v.get(k, d)


def _tracker():
    from lth_timing.player import PlayerTracker
    p = PlayerTracker()
    p.inputs_enabled = True
    return p


def test_skipped_frames_are_filled_in():
    p = _tracker()
    p.sample_inputs(_F(10.0, 0.0))
    p.sample_inputs(_F(10.0 + 1 / 60, 0.0))
    assert p.inp_seq == 2
    p.sample_inputs(_F(10.0 + 5 / 60, 0.8))  # trys kadrai praleisti
    assert p.inp_seq == 6
    assert np.allclose(p.input_trace(5)[0], [0.0, 0.2, 0.4, 0.6, 0.8])
    p.sample_inputs(_F(10.0 + 5 / 60, 0.8))  # pauzė: tas pats kadras
    assert p.inp_seq == 6
    p.sample_inputs(_F(50.0, 0.1))  # šuolis laike - be užpildymo
    assert p.inp_seq == 7


def test_filling_wraps_around_the_buffer():
    p = _tracker()
    n = p._inp.shape[1]
    for i in range(n - 2):
        p.sample_inputs(_F(i / 60, 0.0))
    p.sample_inputs(_F((n + 2) / 60, 1.0))
    assert p.inp_seq == n + 3 and p._inp_n == n
    tail = p.input_trace(6)[0]
    assert tail[-1] == 1.0 and (np.diff(tail) > 0).all()


def test_trace_scrolls_by_the_clock_not_by_frames(qapp):
    from lth_overlays.widgets.car import InputsWidget
    w = InputsWidget.__new__(InputsWidget)
    w._head, w._head_t = None, 0.0
    rng = np.random.default_rng(1)
    pos, times = [], []
    for i in range(400):
        now = i * 0.016
        seq = int((now - rng.uniform(0, 0.006)) * 60) + 100  # kadrai ateina netolygiai
        InputsWidget._advance(w, seq, (seq - 100) / 60 + 0.003, now)
        assert w._head <= seq
        pos.append(w._head)
        times.append(now)
    step = np.diff(pos[60:])
    assert step.min() > 0.85 and step.max() < 1.07  # kiekvienas kadras pasislenka vienodai (0.96 mėginio)
    for _ in range(20):  # pauzė: sustoja ties paskutiniu mėginiu
        now += 0.016
        moved = InputsWidget._advance(w, seq, 0.0, now)
    assert not moved and w._head <= seq


# ---------------------------------------------------------------- valdiklių eilė
def test_other_widgets_are_drawn_one_by_one(qapp, tmp_path, monkeypatch):
    import time
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from PySide6.QtCore import QRect
    from lth_overlays.app import OverlayApp
    from lth_overlays.config import Config
    from lth_overlays.sources import DemoSource
    a = OverlayApp(qapp, DemoSource, Config(str(tmp_path / "config.json")), virtual_screen=QRect(0, 0, 1920, 1080))
    names = list(a.widgets)[:3]
    got = []
    for n in names:
        monkeypatch.setattr(a.widgets[n], "isVisible", lambda: True)
        monkeypatch.setattr(a.widgets[n], "push", lambda snap, n=n: got.append(n))
    a._push_due(list(names), None, 0)
    assert got == names
    got.clear()
    a._push_due(list(names), None, 4)
    assert got == names[:1]
    end = time.monotonic() + 2
    while len(got) < 3 and time.monotonic() < end:
        qapp.processEvents()
    assert got == names


# ---------------------------------------------------------------- logotipai
def test_logos_are_clean_and_readable_on_dark(qapp):
    from PySide6.QtGui import QImage
    from lth_overlays.logos import brands, bundled_folder
    have = {os.path.splitext(f)[0] for f in os.listdir(bundled_folder())}
    for _, short, slug in brands():
        assert slug in have or short in ("ORE", "SKP", "SKB", "SBR") or slug in ("oreca", "skip-barber"), slug
    for slug in ("caterham", "honda", "hyundai", "aston-martin", "porsche", "nissan"):
        img = QImage(os.path.join(bundled_folder(), slug + ".png"))
        assert img.height() >= 140 and img.width() <= 640, slug
        assert img.pixelColor(0, 0).alpha() == 0 or slug in ("caterham",), slug  # permatomas fonas
        lum = [img.pixelColor(x, y).lightnessF() for x in range(0, img.width(), 7) for y in range(0, img.height(), 7)
               if img.pixelColor(x, y).alpha() > 200]
        assert max(lum) > 0.6, slug
