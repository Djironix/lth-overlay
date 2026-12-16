"""Inputs vairai: originalūs (be gamintojų ženklų) vairų stiliai, piešiami kodu.

Kiekvienas stilius piešiamas vieną kartą į paveikslėlį (centras 0,0, vairas tiesiai, r - pusė dydžio),
po to tik pasukamas. Centre paliekama tamsi vieta pavarai.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient,
                           QTransform)

DEFAULT = "gt3"

RED = QColor(226, 38, 44)
BTN = [QColor(226, 38, 44), QColor(246, 190, 40), QColor(40, 120, 230), QColor(40, 190, 90), QColor(236, 236, 240)]


def _grip_brush(r, x0, x1):
    g = QLinearGradient(x0, 0, x1, 0)
    g.setColorAt(0.0, QColor(24, 25, 28))
    g.setColorAt(0.35, QColor(58, 60, 66))
    g.setColorAt(0.65, QColor(44, 45, 50))
    g.setColorAt(1.0, QColor(20, 21, 24))
    return QBrush(g)


def _carbon(r, top, bottom):
    g = QLinearGradient(0, top, 0, bottom)
    g.setColorAt(0, QColor(64, 66, 72))
    g.setColorAt(0.45, QColor(38, 39, 44))
    g.setColorAt(1, QColor(22, 23, 26))
    return QBrush(g)


def _edge(r):
    return QPen(QColor(0, 0, 0, 210), max(1.0, r * 0.018))


def _shadow(q: QPainter, path: QPainterPath, r: float):
    q.save()
    q.setPen(Qt.PenStyle.NoPen)
    for i, a in ((3, 40), (2, 55), (1, 70)):
        q.setBrush(QColor(0, 0, 0, a))
        q.drawPath(QTransform().translate(0, r * 0.012 * i).map(path))
    q.restore()


def _button(q, x, y, rad, col):
    g = QRadialGradient(QPointF(x - rad * 0.35, y - rad * 0.35), rad * 1.4)
    g.setColorAt(0, col.lighter(150))
    g.setColorAt(0.6, col)
    g.setColorAt(1, col.darker(170))
    q.setPen(QPen(QColor(0, 0, 0, 200), max(0.8, rad * 0.18)))
    q.setBrush(QBrush(g))
    q.drawEllipse(QPointF(x, y), rad, rad)


def _rotary(q, x, y, rad):
    g = QRadialGradient(QPointF(x - rad * 0.3, y - rad * 0.3), rad * 1.3)
    g.setColorAt(0, QColor(180, 182, 188))
    g.setColorAt(1, QColor(70, 72, 78))
    q.setPen(QPen(QColor(0, 0, 0, 210), max(0.8, rad * 0.15)))
    q.setBrush(QBrush(g))
    q.drawEllipse(QPointF(x, y), rad, rad)
    q.setPen(QPen(QColor(30, 30, 34), max(0.8, rad * 0.16)))
    q.drawLine(QPointF(x, y), QPointF(x, y - rad * 0.8))


def _leds(q, cx, y, width, n, rad):
    cols = [QColor(40, 200, 90)] * (n // 3) + [QColor(250, 190, 30)] * (n // 3)
    cols += [QColor(235, 40, 45)] * (n - len(cols))
    for i, c in enumerate(cols):
        x = cx - width / 2 + width * (i + 0.5) / n
        c2 = QColor(c)
        c2.setAlpha(150)
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(c2)
        q.drawEllipse(QPointF(x, y), rad, rad)


def _display(q, rect: QRectF, r):
    """Tamsus ekranėlis centre (ant jo piešiama pavara)."""
    q.setPen(QPen(QColor(0, 0, 0, 230), max(1.0, r * 0.02)))
    g = QLinearGradient(0, rect.top(), 0, rect.bottom())
    g.setColorAt(0, QColor(18, 20, 24))
    g.setColorAt(1, QColor(8, 9, 11))
    q.setBrush(QBrush(g))
    q.drawRoundedRect(rect, r * 0.05, r * 0.05)
    q.setPen(QPen(QColor(255, 255, 255, 22), max(0.6, r * 0.01)))
    q.drawLine(QPointF(rect.left() + r * 0.04, rect.top() + r * 0.03), QPointF(rect.right() - r * 0.04,
                                                                                rect.top() + r * 0.03))


def _marker(q, x, y, w, h):
    q.setPen(Qt.PenStyle.NoPen)
    q.setBrush(RED)
    q.drawRoundedRect(QRectF(x - w / 2, y, w, h), w * 0.3, w * 0.3)


def _rim(q, path: QPainterPath, width: float, r: float, colors=((96, 98, 104), (60, 62, 68), (36, 37, 41))):
    q.setBrush(Qt.BrushStyle.NoBrush)
    q.setPen(QPen(QColor(0, 0, 0, 200), width + max(2.0, r * 0.035), Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    q.drawPath(path)
    g = QLinearGradient(0, -r, 0, r)
    for k, c in zip((0, 0.5, 1), colors):
        g.setColorAt(k, QColor(*c))
    q.setPen(QPen(QBrush(g), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    q.drawPath(path)
    # šviesos atspindys viršuje
    q.setPen(QPen(QColor(255, 255, 255, 28), width * 0.25, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    q.drawPath(QTransform().translate(0, -width * 0.22).map(path))


def _circle(rad):
    p = QPainterPath()
    p.addEllipse(QPointF(0, 0), rad, rad)
    return p


def _d_shape(rad, flat=0.72):
    p = QPainterPath()
    a = math.degrees(math.asin(min(0.999, flat)))
    rect = QRectF(-rad, -rad, 2 * rad, 2 * rad)
    p.moveTo(-math.cos(math.radians(a)) * rad, rad * flat)
    p.arcTo(rect, 180 + a, -(180 + 2 * a))
    p.closeSubpath()
    return p


# ---------------------------------------------------------------- stiliai
def _gt3(q, r):
    """Stačiakampis GT3: dvi vertikalios rankenos, anglies plokštė, ekranėlis, LED juosta, mygtukai."""
    gw, gh = r * 0.30, r * 1.30  # rankena
    gx = r * 0.98 - gw
    body = QPainterPath()
    body.addRoundedRect(QRectF(-r * 0.98, -gh / 2, r * 1.96, gh), r * 0.22, r * 0.22)
    cut = QPainterPath()  # apačios išpjova kojoms
    cut.addRoundedRect(QRectF(-r * 0.30, gh / 2 - r * 0.20, r * 0.60, r * 0.40), r * 0.08, r * 0.08)
    body = body.subtracted(cut)
    _shadow(q, body, r)
    q.setPen(_edge(r))
    q.setBrush(_carbon(r, -gh / 2, gh / 2))
    q.drawPath(body)
    for sx in (-1, 1):  # gumuotos rankenos
        x0 = sx * gx if sx > 0 else -r * 0.98
        grip = QPainterPath()
        grip.addRoundedRect(QRectF(x0, -gh / 2, gw, gh), r * 0.20, r * 0.20)
        q.setPen(_edge(r))
        q.setBrush(_grip_brush(r, x0, x0 + gw))
        q.drawPath(grip)
        q.setPen(QPen(QColor(0, 0, 0, 90), max(0.6, r * 0.012)))
        for i in range(1, 9):
            y = -gh / 2 + gh * i / 9
            q.drawLine(QPointF(x0 + gw * 0.18, y), QPointF(x0 + gw * 0.82, y))
    _leds(q, 0, -gh / 2 + r * 0.10, r * 1.05, 11, r * 0.032)
    _display(q, QRectF(-r * 0.34, -r * 0.40, r * 0.68, r * 0.50), r)
    for i, (x, y) in enumerate(((-0.52, -0.32), (-0.52, -0.08), (-0.52, 0.16), (0.52, -0.32), (0.52, -0.08),
                                (0.52, 0.16))):
        _button(q, x * r, y * r, r * 0.065, BTN[i % len(BTN)])
    for x in (-0.36, 0.36):
        _rotary(q, x * r, r * 0.38, r * 0.085)
    _marker(q, 0, -gh / 2 - r * 0.02, r * 0.09, r * 0.10)


def _gt3_round(q, r):
    rim = _d_shape(r * 0.86, 0.70)
    _shadow(q, rim, r)
    _rim(q, rim, r * 0.16, r)
    pw, ph = r * 1.20, r * 0.82
    plate = QPainterPath()
    plate.addRoundedRect(QRectF(-pw / 2, -ph * 0.55, pw, ph), r * 0.16, r * 0.16)
    wing = QPainterPath()
    wing.addRoundedRect(QRectF(-r * 0.80, -ph * 0.22, r * 1.60, ph * 0.40), ph * 0.12, ph * 0.12)
    body = plate.united(wing)
    q.setPen(_edge(r))
    q.setBrush(_carbon(r, -ph / 2, ph / 2))
    q.drawPath(body)
    _display(q, QRectF(-r * 0.30, -r * 0.38, r * 0.60, r * 0.42), r)
    for i, (x, y) in enumerate(((-0.46, -0.28), (-0.46, -0.04), (0.46, -0.28), (0.46, -0.04))):
        _button(q, x * r, y * r, r * 0.06, BTN[i])
    for x in (-0.24, 0.24):
        _rotary(q, x * r, r * 0.20, r * 0.07)
    _marker(q, 0, -r * 0.94, r * 0.09, r * 0.16)


def _formula(q, r):
    """Platus ir žemas: kampuotos rankenos, didelis ekranas, daug mygtukų."""
    w, h = r * 1.96, r * 0.92
    body = QPainterPath()
    body.moveTo(-w * 0.32, -h / 2)
    body.lineTo(w * 0.32, -h / 2)
    body.quadTo(w * 0.42, -h / 2, w * 0.45, -h * 0.30)
    body.lineTo(w / 2, h * 0.30)
    body.quadTo(w / 2, h / 2, w * 0.40, h / 2)
    body.lineTo(w * 0.22, h / 2)
    body.lineTo(w * 0.14, h * 0.30)
    body.lineTo(-w * 0.14, h * 0.30)
    body.lineTo(-w * 0.22, h / 2)
    body.lineTo(-w * 0.40, h / 2)
    body.quadTo(-w / 2, h / 2, -w / 2, h * 0.30)
    body.lineTo(-w * 0.45, -h * 0.30)
    body.quadTo(-w * 0.42, -h / 2, -w * 0.32, -h / 2)
    body.closeSubpath()
    _shadow(q, body, r)
    q.setPen(_edge(r))
    q.setBrush(_carbon(r, -h / 2, h / 2))
    q.drawPath(body)
    for sx in (-1, 1):
        grip = QPainterPath()
        x0 = sx * w * 0.36
        grip.addRoundedRect(QRectF(min(x0, x0 + sx * w * 0.13), -h * 0.36, w * 0.13, h * 0.80), r * 0.08, r * 0.08)
        q.setBrush(_grip_brush(r, min(x0, x0 + sx * w * 0.13), max(x0, x0 + sx * w * 0.13)))
        q.drawPath(grip)
    _leds(q, 0, -h / 2 + r * 0.11, r * 1.0, 15, r * 0.026)
    _display(q, QRectF(-r * 0.40, -r * 0.30, r * 0.80, r * 0.40), r)
    for i, (x, y) in enumerate(((-0.56, -0.24), (-0.56, 0.0), (0.56, -0.24), (0.56, 0.0), (-0.24, 0.24),
                                (0.24, 0.24))):
        _button(q, x * r, y * r, r * 0.055, BTN[i % len(BTN)])
    for x in (-0.46, 0.46):
        _rotary(q, x * r, r * 0.26, r * 0.065)
    _marker(q, 0, -h / 2 - r * 0.01, r * 0.08, r * 0.06)


def _prototype(q, r):
    """Atviras viršus (yoke): dvi rankenos su skersiniu, platus centras."""
    path = QPainterPath()
    path.addRoundedRect(QRectF(-r * 0.62, -r * 0.42, r * 1.24, r * 0.78), r * 0.14, r * 0.14)
    for sx in (-1, 1):
        h = QPainterPath()
        h.addRoundedRect(QRectF(-r * 0.97 if sx < 0 else r * 0.62, -r * 0.62, r * 0.35, r * 1.18), r * 0.16, r * 0.16)
        path = path.united(h)
    _shadow(q, path, r)
    q.setPen(_edge(r))
    q.setBrush(_carbon(r, -r * 0.6, r * 0.6))
    q.drawPath(path)
    for sx in (-1, 1):
        x0 = -r * 0.95 if sx < 0 else r * 0.66
        grip = QPainterPath()
        grip.addRoundedRect(QRectF(x0, -r * 0.58, r * 0.29, r * 1.10), r * 0.13, r * 0.13)
        q.setBrush(_grip_brush(r, x0, x0 + r * 0.29))
        q.drawPath(grip)
    _leds(q, 0, -r * 0.335, r * 0.95, 13, r * 0.026)
    _display(q, QRectF(-r * 0.36, -r * 0.26, r * 0.72, r * 0.42), r)
    for i, (x, y) in enumerate(((-0.50, -0.18), (-0.50, 0.06), (0.50, -0.18), (0.50, 0.06))):
        _button(q, x * r, y * r, r * 0.055, BTN[i])
    for x in (-0.22, 0.22):
        _rotary(q, x * r, r * 0.26, r * 0.065)
    _marker(q, 0, -r * 0.44, r * 0.08, r * 0.07)


def _spokes(q, r, hub_r, width, angles, color=(52, 54, 60)):
    q.setPen(QPen(QColor(0, 0, 0, 200), width + max(1.5, r * 0.025), Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
    for a in angles:
        q.drawLine(QPointF(0, 0), QPointF(math.sin(math.radians(a)) * r * 0.80, -math.cos(math.radians(a)) * r * 0.80))
    q.setPen(QPen(QColor(*color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
    for a in angles:
        q.drawLine(QPointF(0, 0), QPointF(math.sin(math.radians(a)) * r * 0.80, -math.cos(math.radians(a)) * r * 0.80))
    g = QRadialGradient(QPointF(-hub_r * 0.3, -hub_r * 0.3), hub_r * 1.5)
    g.setColorAt(0, QColor(60, 62, 68))
    g.setColorAt(1, QColor(16, 17, 20))
    q.setPen(_edge(r))
    q.setBrush(QBrush(g))
    q.drawEllipse(QPointF(0, 0), hub_r, hub_r)


def _round(q, r):
    rim = _circle(r * 0.86)
    _shadow(q, rim, r)
    _spokes(q, r, r * 0.30, r * 0.20, (90, 270, 180))
    _rim(q, rim, r * 0.15, r)
    _marker(q, 0, -r * 0.94, r * 0.08, r * 0.16)


def _rally(q, r):
    rim = _circle(r * 0.86)
    _shadow(q, rim, r)
    _spokes(q, r, r * 0.30, r * 0.13, (100, 260, 180), color=(150, 152, 158))
    # „dish“: gilus - stipinai su skylutėmis
    for a in (100, 260):
        x, y = math.sin(math.radians(a)) * r * 0.55, -math.cos(math.radians(a)) * r * 0.55
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(QColor(20, 20, 24))
        q.drawEllipse(QPointF(x, y), r * 0.035, r * 0.035)
    _rim(q, rim, r * 0.17, r, colors=((70, 70, 76), (44, 44, 50), (28, 28, 32)))
    q.setPen(QPen(QColor(250, 200, 30), r * 0.17, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
    q.drawArc(QRectF(-r * 0.86, -r * 0.86, r * 1.72, r * 1.72), 84 * 16, 12 * 16)


def _drift(q, r):
    rim = _circle(r * 0.86)
    _shadow(q, rim, r)
    _spokes(q, r, r * 0.26, r * 0.15, (90, 270, 180), color=(120, 122, 128))
    _rim(q, rim, r * 0.19, r, colors=((52, 50, 52), (34, 32, 34), (22, 21, 23)))
    q.setPen(QPen(QColor(235, 40, 45, 200), max(0.8, r * 0.012), Qt.PenStyle.DashLine))
    q.drawEllipse(QPointF(0, 0), r * 0.86 + r * 0.06, r * 0.86 + r * 0.06)
    q.drawEllipse(QPointF(0, 0), r * 0.86 - r * 0.06, r * 0.86 - r * 0.06)
    _marker(q, 0, -r * 0.96, r * 0.10, r * 0.20)


def _classic(q, r):
    rim = _circle(r * 0.86)
    _shadow(q, rim, r)
    _spokes(q, r, r * 0.28, r * 0.07, (60, 300, 180, 120, 240, 0), color=(200, 202, 206))
    _rim(q, rim, r * 0.13, r, colors=((150, 96, 52), (112, 66, 34), (78, 44, 22)))
    q.setPen(QPen(QColor(255, 255, 255, 40), max(0.6, r * 0.01)))
    for k in (-0.03, 0.03):
        q.drawEllipse(QPointF(0, 0), r * (0.86 + k), r * (0.86 + k))


PAINTERS = {"gt3": _gt3, "gt3_round": _gt3_round, "formula": _formula, "prototype": _prototype, "round": _round,
            "rally": _rally, "drift": _drift, "classic": _classic}


def paint(q: QPainter, style: str, r: float):
    q.setRenderHint(QPainter.RenderHint.Antialiasing)
    PAINTERS.get(style, _gt3)(q, r)
