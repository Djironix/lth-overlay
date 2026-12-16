"""Inputs vairas (stiliai - wheel_styles.py, arba savas PNG) ir stabilus pėdsakų mažinimas."""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPainter, QPixmap


# ---------------------------------------------------------------- pėdsakai
def decimate(vals: np.ndarray, seq: int, buckets: int):
    """Sumažina taškų skaičių nemirksint: grupės pririštos prie absoliutaus mėginio numerio (seq - paskutinio
    mėginio numeris), todėl kadras po kadro ta pati grupė turi tuos pačius mėginius ir tik pasislenka.
    Iš kiekvienos grupės paimamas min ir max (laiko tvarka), todėl trumpi pikai niekada nedingsta.

    Grąžina (indeksai vals masyve, reikšmės)."""
    n = len(vals)
    if n < 2:
        return np.arange(n), vals
    stride = max(1, int(math.ceil(n / max(1, buckets))))
    if stride == 1:
        return np.arange(n), vals
    a0 = int(seq) - n + 1  # vals[0] absoliutus numeris
    off = (-a0) % stride
    k = (n - off) // stride
    idx_parts, val_parts = [], []
    if off:  # seniausia (iš dalies išslinkusi) grupė
        idx_parts.append(np.array([0, off - 1]))
    if k > 0:
        block = vals[off:off + k * stride].reshape(k, stride)
        i_min = block.argmin(axis=1)
        i_max = block.argmax(axis=1)
        first = np.minimum(i_min, i_max)
        second = np.maximum(i_min, i_max)
        base = off + np.arange(k) * stride
        pair = np.empty(2 * k, dtype=np.int64)
        pair[0::2] = base + first
        pair[1::2] = base + second
        idx_parts.append(pair)
    tail = off + k * stride
    if tail < n:  # naujausia (dar pildoma) grupė - visi jos mėginiai
        idx_parts.append(np.arange(tail, n))
    idx = np.concatenate(idx_parts)
    idx = idx[np.concatenate(([True], np.diff(idx) != 0))]
    return idx, vals[idx]


def runs(mask: np.ndarray):
    """[(pradžia, pabaiga)] ištisinės True atkarpos (pabaiga imtinai)."""
    if mask is None or not len(mask):
        return []
    m = np.concatenate(([False], mask.astype(bool), [False]))
    d = np.diff(m.astype(np.int8))
    starts = np.nonzero(d == 1)[0]
    ends = np.nonzero(d == -1)[0] - 1
    return list(zip(starts.tolist(), ends.tolist()))


# ---------------------------------------------------------------- vairas
class GT3Wheel:
    """Paruoštas (nepasuktas) vairo paveikslėlis; kas kadrą tik pasukamas - pigu net 60 fps."""

    def __init__(self, style: str = "gt3"):
        self.style = style
        self._key = None
        self._pm = None

    def pixmap(self, size: float, dpr: float) -> QPixmap:
        key = (round(size, 1), dpr, self.style)
        if key == self._key and self._pm is not None:
            return self._pm
        from . import wheel_styles
        s = int(math.ceil(size * dpr)) + 2
        pm = QPixmap(s, s)
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        q = QPainter(pm)
        q.translate(s / dpr / 2, s / dpr / 2)
        wheel_styles.paint(q, self.style, size / 2 * 0.96)
        q.end()
        self._key, self._pm = key, pm
        return pm

    def draw(self, p: QPainter, center: QPointF, size: float, steer_rad: float, dpr: float):
        """steer_rad - iRacing SteeringWheelAngle: teigiamas = į kairę (prieš laikrodžio rodyklę)."""
        pm = self.pixmap(size, dpr)
        half = pm.width() / dpr / 2
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.translate(center)
        p.rotate(-math.degrees(steer_rad))  # Qt: teigiamas kampas = pagal laikrodžio rodyklę
        p.drawPixmap(QPointF(-half, -half), pm)
        p.restore()


class ImageWheel(GT3Wheel):
    """Žmogaus pasirinktas vairo paveikslėlis (PNG, vairas tiesiai į viršų). Jei neužsikrauna - GT3 vairas."""

    def __init__(self, path: str, style: str = "gt3"):
        super().__init__(style)
        self.path = path
        from PySide6.QtGui import QImage
        img = QImage(path)
        self._src = None if img.isNull() else img

    MAX_ASPECT = 1.6  # platūs (formula / GT) vairai gali būti iki 1.6 karto platesni už aukštį

    @property
    def aspect(self) -> float:
        if self._src is None or self._src.height() <= 0:
            return 1.0
        return max(1.0, min(self.MAX_ASPECT, self._src.width() / self._src.height()))

    def pixmap(self, size: float, dpr: float) -> QPixmap:
        if self._src is None:
            return super().pixmap(size, dpr)
        key = (round(size, 1), dpr, "img")
        if key == self._key and self._pm is not None:
            return self._pm
        h = int(math.ceil(size * dpr)) + 2
        w = int(math.ceil(size * self.aspect * dpr)) + 2
        img = self._src.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        img.setDevicePixelRatio(dpr)
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(dpr)
        self._key, self._pm = key, pm
        return pm

    def draw(self, p: QPainter, center: QPointF, size: float, steer_rad: float, dpr: float):
        if self._src is None:
            return super().draw(p, center, size, steer_rad, dpr)
        pm = self.pixmap(size, dpr)
        w, h = pm.width() / dpr, pm.height() / dpr
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.translate(center)
        p.rotate(-math.degrees(steer_rad))
        p.drawPixmap(QPointF(-w / 2, -h / 2), pm)
        p.restore()
