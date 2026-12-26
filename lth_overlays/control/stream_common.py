"""Bendra Stream skirtukui ir Stream Control langui: ekranų mygtukai, laikmatis, vietinis serveris, OBS būsena."""
from __future__ import annotations

import time

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QSizePolicy

from .components import button
from .style import T, icon_pixmap, qcolor, ui_font

SCENE_ICONS = {"intro": "play", "starting": "timer", "live": "broadcast", "brb": "clock", "outro": "flag"}
FRAME_NAMES = {"ui": "iRacing UI", "screen": "Main screen"}  # game_frame
COUNTDOWN_MIN = (2, 5, 10, 15)


# ---------------------------------------------------------------- ekrano mygtukas
class SceneButtonBase(QAbstractButton):
    """Ekrano mygtukas: rėmas, ikona ir „ON AIR“ žymė; išdėstymą piešia paveldėtojai."""

    SIZE = (160, 92)  # numatytas plotis, pastovus aukštis
    MIN_W = 120
    RADIUS = 14
    ON_ALPHA = 30  # pasirinkto fono ryškumas
    HOVER_BG = "surface2"
    ICON = 22

    def __init__(self, key: str, text: str):
        super().__init__()
        self.key = key
        self.setText(text)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(self.SIZE[1])
        self.setMinimumWidth(self.MIN_W)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):  # noqa: N802
        return QSize(*self.SIZE)

    def enterEvent(self, e):  # noqa: N802
        self.update()

    def leaveEvent(self, e):  # noqa: N802
        self.update()

    def paint_frame(self, p: QPainter) -> QRectF:
        """Fonas ir kraštas. -> mygtuko stačiakampis"""
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        hover = self.underMouse()
        if self.isChecked():
            bg = QColor(qcolor("accent"))
            bg.setAlpha(self.ON_ALPHA)
            p.setPen(QPen(qcolor("accent"), 2))
            p.setBrush(bg)
        else:
            p.setPen(QPen(qcolor("faint") if hover else qcolor("border2"), 1))
            p.setBrush(qcolor(self.HOVER_BG) if hover else qcolor("surface2"))
        p.drawRoundedRect(r, self.RADIUS, self.RADIUS)
        return r

    def paint_icon(self, p: QPainter, x: float, y: float):
        col = T["accent"] if self.isChecked() else (T["text"] if self.underMouse() else T["muted"])
        p.drawPixmap(int(x), int(y), icon_pixmap(SCENE_ICONS.get(self.key, "play"), col, self.ICON))

    def text_font(self) -> QFont:
        return ui_font(14, QFont.Weight.DemiBold if self.isChecked() else QFont.Weight.Medium)


def tag_font() -> QFont:
    return ui_font(10, QFont.Weight.Bold)


def tag_width(metrics) -> int:
    """„ON AIR“ žymės plotis; metrics - tag_font() matmenys."""
    return metrics.horizontalAdvance("ON AIR") + 24


def paint_on_air(p: QPainter, tag: QRectF):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(242, 85, 90, 40))
    p.drawRoundedRect(tag, 11, 11)
    p.setBrush(qcolor("bad"))
    p.drawEllipse(QRectF(tag.x() + 8, tag.center().y() - 3, 6, 6))
    p.setPen(qcolor("bad"))
    p.setFont(tag_font())
    p.drawText(tag.adjusted(18, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter, "ON AIR")


# ---------------------------------------------------------------- laikmatis
def countdown_buttons(pkg) -> tuple:
    """({minutės: mygtukas}, „Clear“) - į išdėstymą deda kviečiantis."""
    btns = {}
    for m in COUNTDOWN_MIN:
        btns[m] = b = button(f"{m} min")
        b.clicked.connect(lambda _=False, mm=m: start_countdown(pkg, mm))
    clear = button("Clear", "ghost", "x")
    clear.clicked.connect(lambda: pkg.set("countdown.end_ms", 0))
    return btns, clear


def start_countdown(pkg, minutes):
    pkg.set("countdown.end_ms", int(time.time() * 1000 + minutes * 60_000))


def countdown_text(pkg) -> tuple:
    """(tekstas, ar dar eina)"""
    end = int(pkg.get("countdown.end_ms", 0) or 0)
    left = end / 1000.0 - time.time()
    if end <= 0:
        return "Off", False
    if left <= 0:
        return "Done", False
    m, s = divmod(int(left + 0.999), 60)
    return f"{m}:{s:02d} left · ends {time.strftime('%H:%M', time.localtime(end / 1000))}", True


# ---------------------------------------------------------------- serveris ir OBS
def ensure_server(ctx) -> bool:
    """Studio, peržiūrai ir OBS reikia vietinio serverio: neveikia - įjungiamas."""
    obs = ctx.obs
    if not obs.running():
        obs.cfg["enabled"] = True
        obs.apply()
        ctx.save_config_soon()
    return obs.running()


def named(name: str, text: str) -> str:
    """„OBS“ + „Connecting“ -> „OBS: connecting“; tekstas jau su pavadinimu - kaip yra."""
    text = (text or "").strip()
    if not text or name.lower() in text.lower():
        return text or name
    return f"{name}: {text[:1].lower()}{text[1:]}"


def obs_status(ws) -> tuple:
    """OBS ryšio ženkliukas: (tekstas, spalva)."""
    if ws.connected:
        return "OBS connected", "good"
    return (named("OBS", ws.state[0]), ws.state[1]) if ws.active() else ("OBS off", "faint")
