"""0.8.6: Šymka's feedback - OFF / rejoin false alarms, Global flag, flags clipped to their column."""
import pytest

from lth_timing.countries import GLOBAL, iso_for


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_global_flag_for_flair_without_country():
    assert iso_for(None, "Lithuania") == "lt"
    assert iso_for(9999, "Global") == GLOBAL  # iRacing's Global flair (e.g. Russian drivers)
    assert iso_for(9999, "") == GLOBAL
    assert iso_for(0, "") == "" and iso_for(None, None) == ""  # no flair: nothing
    assert iso_for(0, "None") == ""


def test_global_flag_pixmap(qapp):
    from PySide6.QtGui import QImage, QPainter, QColor
    from PySide6.QtCore import QRectF
    from lth_overlays.flags import draw_flag_styled, flag_pixmap
    pm = flag_pixmap("global")
    lt = flag_pixmap("lt")
    assert pm is not None and (pm.width(), pm.height()) == (lt.width(), lt.height())  # same cell as the atlas
    assert pm.width() * 3 == pm.height() * 4
    img = QImage(60, 20, QImage.Format.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    p.setClipRect(QRectF(20, 0, 20, 20))
    assert draw_flag_styled(p, QRectF(18, 2, 24, 16), "global", "3d", "none", None, 1.5, 1.0)
    p.end()
    assert img.pixelColor(30, 10).alpha() > 0  # drawn in the column
    assert img.pixelColor(19, 10).alpha() == 0 and img.pixelColor(41, 10).alpha() == 0  # clipped outside
