"""0.10.0: spalvos daltonikams - reikšminės spalvos turi skirtis ir taip matančiam."""
import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from lth_overlays.theme import THEMES, VISION, Palette  # noqa: E402

# Machado, Oliveira, Fernandes 2009: visiškas daltonizmas, linijinėje RGB erdvėje
SEES = {
    "protan": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
    "deutan": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
    "tritan": ((1.255528, -0.076749, -0.178779), (-0.078411, 0.930809, 0.147602), (0.004733, 0.691367, 0.303900)),
}


def lab(c, kind):
    r = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in (c.redF(), c.greenF(), c.blueF())]
    r = [min(1.0, max(0.0, sum(a * b for a, b in zip(row, r)))) for row in SEES[kind]]
    xyz = ((0.4124 * r[0] + 0.3576 * r[1] + 0.1805 * r[2]) / 0.95047, 0.2126 * r[0] + 0.7152 * r[1] + 0.0722 * r[2],
           (0.0193 * r[0] + 0.1192 * r[1] + 0.9505 * r[2]) / 1.08883)
    x, y, z = (t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116 for t in xyz)
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def apart(a, b, kind):
    return sum((p - q) ** 2 for p, q in zip(lab(a, kind), lab(b, kind))) ** 0.5


@pytest.mark.parametrize("vision,kinds", [("red_green", ("protan", "deutan")), ("blue_yellow", ("tritan",))])
def test_good_and_bad_stay_apart_in_every_theme(vision, kinds):
    for theme in THEMES:
        for contrast in ("high", "normal"):
            p = Palette(theme, 1.0, None, contrast, vision)
            for k in kinds:
                assert apart(p.good, p.bad, k) > 35, (theme, contrast, k)
                assert apart(p.good, p.purple, k) > 15, (theme, contrast, k)
    p = Palette("lth", 1.0, None, "high")
    assert vision != "red_green" or apart(p.good, p.bad, "deutan") < 35  # įprastos spalvos jam beveik vienodos


def test_normal_vision_changes_nothing_and_own_colours_win():
    assert Palette("lth").good == Palette("lth", vision="normal").good == Palette("lth", vision="???").good
    assert set().union(*VISION.values()) <= set(THEMES["lth"])
    mine = Palette("lth", 1.0, {"good": "#ffffff"}, "normal", "red_green")
    assert mine.good.name() == "#ffffff" and mine.bad != Palette("lth").bad
