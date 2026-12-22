"""Country flag atlas (tools/build_flags.py -> data/flags): coverage, cell size, crisp drawing."""
import json
import os

import pytest

from lth_timing import countries
from lth_timing.countries import GLOBAL

DATA = os.path.join(os.path.dirname(__file__), "..", "lth_overlays", "data", "flags")


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _index():
    with open(os.path.join(DATA, "flags.json"), encoding="utf-8") as fh:
        return json.load(fh)


def test_atlas_index_and_licence():
    idx = _index()
    w, h, cols = idx["w"], idx["h"], idx["cols"]
    assert w * 3 == h * 4 and h >= 96  # 4:3, sharp at HiDPI
    from PySide6.QtGui import QImage  # the app has no Pillow at runtime / in CI
    im = QImage(os.path.join(DATA, "flags.png"))
    rows = (len(idx["codes"]) + cols - 1) // cols
    assert (im.width(), im.height()) == (cols * w, rows * h) and im.hasAlphaChannel()
    assert sorted(idx["codes"].values()) == list(range(len(idx["codes"])))
    assert os.path.getsize(os.path.join(DATA, "flags.png")) < 4_000_000
    assert os.path.exists(os.path.join(DATA, "LICENSE-country-flags.txt"))


def test_every_iracing_country_has_a_flag(qapp):
    from lth_overlays.flags import cell_size, flag_pixmap
    codes = set(countries.FLAIR_TO_ISO.values()) | set(countries.NAME_TO_ISO.values()) | {GLOBAL}
    assert {"gb-eng", "gb-sct", "gb-wls", "lt"} <= codes
    missing = sorted(c for c in codes if flag_pixmap(c) is None)
    assert not missing
    cw, ch = cell_size()
    for c in codes:
        pm = flag_pixmap(c)
        assert (pm.width(), pm.height()) == (cw, ch), c
    assert flag_pixmap("") is None and flag_pixmap("zz-nope") is None


def test_cells_look_right(qapp):
    from lth_overlays.flags import flag_pixmap
    lt = flag_pixmap("lt").toImage()
    w, h = lt.width(), lt.height()
    top, mid, bot = (lt.pixelColor(w // 2, int(h * f)) for f in (1 / 6, 1 / 2, 5 / 6))
    assert top.red() > 200 and top.green() > 150 and top.blue() < 80  # yellow
    assert mid.green() > 80 and mid.red() < 40  # green
    assert bot.red() > 150 and bot.green() < 80  # red
    np_ = flag_pixmap("np").toImage()  # Nepal is not rectangular: whole flag, transparent around it
    assert np_.pixelColor(1, 1).alpha() == 0 and np_.pixelColor(w - 2, h - 2).alpha() == 0
    for code in ("ch", "va", "qa", "us", "gb", "ky"):  # square / very wide ones still fill the 4:3 cell
        img = flag_pixmap(code).toImage()
        assert all(img.pixelColor(x, y).alpha() == 255 for x in (0, w - 1) for y in (0, h - 1)), code
    us = flag_pixmap("us").toImage()  # canton kept at the hoist
    c = us.pixelColor(2, 2)
    assert c.blue() > c.red() and c.blue() > 60


def test_scaled_flag_device_pixels(qapp):
    from lth_overlays.flags import scaled_flag
    pm = scaled_flag("de", 24, 18, 2.0)
    assert (pm.width(), pm.height()) == (48, 36)
    img = pm.toImage()
    assert img.pixelColor(24, 5).red() < 40  # black band stays pure, not smeared
    assert scaled_flag("de", 24, 18, 2.0) is pm  # cached
    assert scaled_flag("zz-nope", 24, 18) is None


@pytest.mark.parametrize("dpr", [1.0, 2.0])
@pytest.mark.parametrize("style,frame", [("flat", "none"), ("flat", "dark"), ("3d", "none"), ("3d", "white"),
                                         ("3d", "accent")])
def test_draw_styles(qapp, style, frame, dpr):
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter
    from lth_overlays.flags import draw_flag_styled
    for code in ("lt", "np", GLOBAL):
        img = QImage(int(60 * dpr), int(30 * dpr), QImage.Format.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        img.fill(0)
        p = QPainter(img)
        assert draw_flag_styled(p, QRectF(10, 4, 40, 22), code, style, frame, QColor(236, 190, 88), 1.5, dpr)
        p.end()
        assert img.pixelColor(int(30 * dpr), int(15 * dpr)).alpha() > 0, (code, style, frame)
        assert img.pixelColor(1, 1).alpha() == 0
    img = QImage(10, 10, QImage.Format.Format_ARGB32)
    p = QPainter(img)
    assert not draw_flag_styled(p, QRectF(0, 0, 10, 10), "zz-nope", style, frame)
    p.end()
