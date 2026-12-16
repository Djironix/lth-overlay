"""History: laikas trasoje, ratai, atstumas, iRating kreivė, dažniausios mašinos / trasos ir asmeniniai rekordai.

Visi skaičiavimai - grynos funkcijos modulio viršuje (testuojamos be Qt). Puslapis skaičiuoja tik on_show
arba pakeitus laikotarpį; rezultatai talpinami pagal sesijų sąrašo raktą - jokių greitų laikmačių.

Laikotarpiai slenkantys (baigiasi šiandien): Week - 7 dienos, Month - 30 dienų, Year - 12 kalendorinių
mėnesių (įskaitant šį), All - viskas, kas išsaugota.

iRating: iRacing praneša iRating tik sesijos pradžioje, todėl sesijos N „uždarbis“ = kitos sesijos su
irating > 0 reikšmė minus sesijos N reikšmė. Paskutinės sesijos pokytis dar nežinomas.
"""
from __future__ import annotations

import bisect
import datetime as dt
import math
import os

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QBoxLayout, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QSizePolicy, QVBoxLayout,
                               QWidget)

from lth_timing import telemetry as TL

from .components import Card, Segmented, label
from .pages import Page
from .style import T, icon_pixmap, qcolor, ui_font

PERIODS = {"week": "Week", "month": "Month", "year": "Year", "all": "All"}
NOTHING = {"week": "Nothing this week", "month": "Nothing this month", "year": "Nothing this year",
           "all": "No sessions yet"}
NO_SESSIONS = "No sessions yet"
NO_IRATING = "iRating shows up after your next races"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


# ====================================================================== grynos funkcijos (be Qt)
def _num(v, default: float = 0.0) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return x if math.isfinite(x) else default


def _to_dt(now) -> dt.datetime:
    if now is None:
        return dt.datetime.now()
    if isinstance(now, dt.datetime):
        return now
    if isinstance(now, dt.date):
        return dt.datetime(now.year, now.month, now.day, 12, 0)
    return dt.datetime.fromtimestamp(float(now))


def session_start(m: dict) -> dt.datetime | None:
    """Sesijos pradžia iš "started" ("YYYY-MM-DD HH:MM"), atsarginis - "updated"."""
    for key in ("started", "updated"):
        s = str(m.get(key) or "").strip().replace("T", " ")
        for fmt, n in (("%Y-%m-%d %H:%M", 16), ("%Y-%m-%d", 10)):
            try:
                return dt.datetime.strptime(s[:n], fmt)
            except ValueError:
                continue
    return None


def _lap_rows(m: dict) -> list:
    laps = m.get("laps")
    if not isinstance(laps, dict):
        return []
    return [v for v in laps.values() if isinstance(v, (list, tuple)) and v]


def session_laps(m: dict) -> int:
    return len(_lap_rows(m))


def session_seconds(m: dict) -> float:
    d = _num(m.get("driven_s"))
    if d > 0:
        return d
    return sum(max(0.0, _num(v[0])) for v in _lap_rows(m))


def session_irating(m: dict) -> int:
    return max(0, int(_num(m.get("irating"))))


def session_distance_m(m: dict) -> float | None:
    tm = _num(m.get("track_m"))
    return session_laps(m) * tm if tm > 0 else None


def _month_add(y: int, mo: int, k: int) -> tuple:
    i = y * 12 + (mo - 1) + k
    return i // 12, i % 12 + 1


def period_start(period: str, now=None) -> dt.datetime | None:
    """Laikotarpio pradžia (imtinai); "all" - None."""
    today = _to_dt(now).date()
    if period == "week":
        d = today - dt.timedelta(days=6)
    elif period == "month":
        d = today - dt.timedelta(days=29)
    elif period == "year":
        y, mo = _month_add(today.year, today.month, -11)
        d = dt.date(y, mo, 1)
    else:
        return None
    return dt.datetime(d.year, d.month, d.day)


def _day(d: dt.date) -> dt.datetime:
    return dt.datetime(d.year, d.month, d.day)


def make_buckets(period: str, now=None, first: dt.datetime | None = None) -> list:
    """Stulpelinės diagramos intervalai: [{start, end, label, tip, current, seconds}] seniausias pirmas.
    Week / Month - dienos; Year - mėnesiai; All - dienos / savaitės / mėnesiai / metai pagal apimtį."""
    now_d = _to_dt(now)
    today = now_d.date()
    out = []

    def days(d0: dt.date, n: int, lab):
        for i in range(n):
            d = d0 + dt.timedelta(days=i)
            out.append({"start": _day(d), "end": _day(d + dt.timedelta(days=1)), "label": lab(d),
                        "tip": f"{DAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1]}", "current": d == today})

    def months(y: int, mo: int, n: int):
        for i in range(n):
            a = _month_add(y, mo, i)
            b = _month_add(y, mo, i + 1)
            out.append({"start": dt.datetime(a[0], a[1], 1), "end": dt.datetime(b[0], b[1], 1),
                        "label": MONTHS[a[1] - 1], "tip": f"{MONTHS[a[1] - 1]} {a[0]}",
                        "current": (a[0], a[1]) == (today.year, today.month)})

    if period == "week":
        days(today - dt.timedelta(days=6), 7, lambda d: DAYS[d.weekday()])
    elif period == "month":
        days(today - dt.timedelta(days=29), 30, lambda d: str(d.day))
    elif period == "year":
        y, mo = _month_add(today.year, today.month, -11)
        months(y, mo, 12)
    else:
        if first is None:
            return out
        f = min(first.date(), today)
        span = (today - f).days
        if span < 14:
            n = max(7, span + 1)
            days(today - dt.timedelta(days=n - 1), n, lambda d: str(d.day))
        elif span <= 26 * 7:
            mon = f - dt.timedelta(days=f.weekday())
            cur = today - dt.timedelta(days=today.weekday())
            d = mon
            while d <= cur:
                out.append({"start": _day(d), "end": _day(d + dt.timedelta(days=7)),
                            "label": f"{d.day} {MONTHS[d.month - 1]}",
                            "tip": f"Week of {d.day} {MONTHS[d.month - 1]}", "current": d == cur})
                d += dt.timedelta(days=7)
        else:
            n = (today.year - f.year) * 12 + today.month - f.month + 1
            if n <= 36:
                months(f.year, f.month, n)
            else:
                for y in range(f.year, today.year + 1):
                    out.append({"start": dt.datetime(y, 1, 1), "end": dt.datetime(y + 1, 1, 1), "label": str(y),
                                "tip": str(y), "current": y == today.year})
    for b in out:
        b["seconds"] = 0.0
    return out


def irating_changes(items) -> list:
    """Sesijos su irating > 0 seniausia pirma: [(pradžia, irating, uždirbta arba None, santrauka)].
    Uždirbta = kitos tokios sesijos irating - šios; paskutinės - None (dar nežinoma)."""
    pts = []
    for _, m in items:
        ir = session_irating(m)
        start = session_start(m)
        if ir > 0 and start is not None:
            pts.append((start, ir, m))
    pts.sort(key=lambda x: x[0])
    out = []
    for i, (start, ir, m) in enumerate(pts):
        earned = pts[i + 1][1] - ir if i + 1 < len(pts) else None
        out.append((start, ir, earned, m))
    return out


def top_shares(rows, n: int = 3) -> list:
    """rows - [(pavadinimas, sekundės)] -> [(pavadinimas, sekundės, dalis 0..1)] didžiausi pirma."""
    acc = {}
    for name, secs in rows:
        if secs > 0:
            acc[name] = acc.get(name, 0.0) + secs
    total = sum(acc.values())
    top = sorted(acc.items(), key=lambda kv: (-kv[1], kv[0]))[:n]
    return [(k, v, v / total if total else 0.0) for k, v in top]


def history_stats(items, period: str = "month", now=None) -> dict:
    """Visa History puslapio statistika pasirinktam laikotarpiui.

    items - SessionStore.list() rezultatas [(aplankas, santrauka)] (tvarka nesvarbi)."""
    if period not in PERIODS:
        period = "month"
    now_d = _to_dt(now)
    start = period_start(period, now_d)
    dated = []
    undated = []
    for _, m in items:
        if not isinstance(m, dict):
            continue
        s = session_start(m)
        (dated if s is not None else undated).append((s, m))
    dated.sort(key=lambda x: x[0])
    if start is None:
        sel = dated + [(None, m) for _, m in undated]
    else:
        sel = [(s, m) for s, m in dated if s >= start]
    time_s = sum(session_seconds(m) for _, m in sel)
    laps = sum(session_laps(m) for _, m in sel)
    dists = [session_distance_m(m) for _, m in sel]
    known = [d for d in dists if d is not None]
    # iRating
    ch = irating_changes(items)
    in_p = [c for c in ch if start is None or c[0] >= start]
    earned = [c[2] for c in in_p if c[2] is not None]
    lic = next((str(m.get("license")) for _, m in reversed(dated) if m.get("license")), "")
    # stulpeliai
    buckets = make_buckets(period, now_d, dated[0][0] if dated else None)
    starts = [b["start"] for b in buckets]
    for s, m in sel:
        if s is None or not buckets:
            continue
        i = bisect.bisect_right(starts, s) - 1
        if 0 <= i < len(buckets) and s < buckets[i]["end"]:
            buckets[i]["seconds"] += session_seconds(m)
    cars = top_shares([(m.get("car_name") or m.get("car") or "Unknown car", session_seconds(m)) for _, m in sel])
    tracks = top_shares([(m.get("track") or m.get("track_key") or "Unknown track", session_seconds(m))
                         for _, m in sel])
    return {
        "period": period, "start": start, "now": now_d,
        "has_any": bool(dated or undated), "sessions": len(sel),
        "time_s": time_s, "laps": laps, "distance_m": sum(known) if known else None,
        "irating": ch[-1][1] if ch else None,
        "irating_delta": sum(earned) if earned else None,
        "irating_series": [(c[0], c[1]) for c in in_p],
        "license": lic,
        "buckets": buckets, "top_cars": cars, "top_tracks": tracks,
    }


def items_key(items) -> tuple:
    """Talpyklos raktas: pasikeičia, kai atsiranda / dingsta sesija arba atnaujinama santrauka."""
    return tuple((f, m.get("updated"), m.get("started"), m.get("irating")) for f, m in items if isinstance(m, dict))


def monotone_tangents(xs, ys) -> list:
    """Fritsch-Butland liestinės monotoninei kubinei kreivei: be „perlėkimų“ virš / po taškų."""
    n = len(xs)
    if n < 2:
        return [0.0] * n
    h = [max(1e-9, xs[i + 1] - xs[i]) for i in range(n - 1)]
    d = [(ys[i + 1] - ys[i]) / h[i] for i in range(n - 1)]
    m = [0.0] * n
    m[0], m[-1] = d[0], d[-1]
    for i in range(1, n - 1):
        if d[i - 1] * d[i] <= 0:
            m[i] = 0.0
        else:
            h0, h1 = h[i - 1], h[i]
            m[i] = 3 * (h0 + h1) / ((2 * h1 + h0) / d[i - 1] + (h1 + 2 * h0) / d[i])
    for i in (0, n - 1):  # galuose - ne staigiau nei 3x atkarpos nuolydis, ta pačia kryptimi
        j = 0 if i == 0 else n - 2
        if d[j] == 0 or m[i] * d[j] < 0:
            m[i] = 0.0
        elif abs(m[i]) > 3 * abs(d[j]):
            m[i] = 3 * d[j]
    return m


def fmt_duration(s: float) -> str:
    mins = int(round(max(0.0, s) / 60))
    return f"{mins // 60}h {mins % 60:02d}m"


def fmt_short_duration(s: float) -> str:
    mins = int(round(max(0.0, s) / 60))
    if mins < 60:
        return f"{mins}m"
    return f"{mins // 60}h {mins % 60:02d}m" if mins % 60 else f"{mins // 60}h"


def fmt_km(m: float | None) -> str:
    if m is None:
        return "–"
    km = m / 1000.0
    return f"{km:,.0f} km" if km >= 100 else f"{km:.1f} km"


def fmt_delta(d: int | None) -> str:
    if d is None:
        return ""
    return f"+{d}" if d > 0 else (f"−{-d}" if d < 0 else "±0")


def fmt_date(s: str, today: dt.date | None = None) -> str:
    """"2026-12-14" -> "14 Dec" (šiais metais) arba "14 Dec 2025"."""
    try:
        d = dt.datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
    except ValueError:
        return str(s or "")
    today = today or dt.date.today()
    return f"{d.day} {MONTHS[d.month - 1]}" + ("" if d.year == today.year else f" {d.year}")


def license_color(lic: str) -> str:
    c = (lic or " ")[0].upper()
    return {"R": "bad", "D": "#F08A3C", "C": "warn", "B": "good", "A": "info", "P": "text"}.get(c, "muted")


# ====================================================================== piešimo pagalbininkai
def _font(px, weight=QFont.Weight.Normal, tabular=False) -> QFont:
    f = ui_font(px, weight)
    if tabular:
        try:
            f.setFeature(QFont.Tag("tnum"), 1)
        except (AttributeError, TypeError):
            pass
    return f


def _alpha(token: str, a: int) -> QColor:
    c = QColor(qcolor(token))
    c.setAlpha(a)
    return c


def _empty_text(p: QPainter, rect: QRectF, text: str):
    p.setPen(qcolor("faint"))
    p.setFont(_font(13))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)


# ====================================================================== valdikliai
class StatTile(QWidget):
    """Kaip Overview: apskritimo ikona, pavadinimas, didelė reikšmė (+ spalvotas pokytis)."""

    def __init__(self, title: str, icon_name: str):
        super().__init__()
        self.setObjectName("HistTile")
        self.setStyleSheet(f"QWidget#HistTile {{ background: {T['surface']}; border: 1px solid {T['border']};"
                           f" border-radius: 18px; }}")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.icon_name = icon_name
        h = QHBoxLayout(self)
        h.setContentsMargins(18, 16, 18, 16)
        h.setSpacing(14)
        ic = QWidget()
        ic.setFixedSize(46, 46)
        ic.paintEvent = lambda e, w=ic: self._paint_icon(w)
        h.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(label(title, "faint"))
        row = QHBoxLayout()
        row.setSpacing(10)
        self.value = label("–", "kpi")
        row.addWidget(self.value)
        self.delta = QLabel("")
        self.delta.hide()
        row.addWidget(self.delta, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(1)
        col.addLayout(row)
        h.addLayout(col, 1)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def _paint_icon(self, w):
        p = QPainter(w)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(_alpha("accent", 40))
        p.setPen(QPen(_alpha("accent", 110), 1))
        p.drawEllipse(QRectF(1, 1, 44, 44))
        p.drawPixmap(13, 13, icon_pixmap(self.icon_name, T["accent"], 20))

    def set(self, value: str, delta: int | None = None):
        self.value.setText(value)
        if delta is None:
            self.delta.hide()
            return
        tok = "good" if delta > 0 else ("bad" if delta < 0 else "muted")
        c = qcolor(tok)
        self.delta.setText(fmt_delta(delta))
        self.delta.setStyleSheet(f"QLabel {{ color: {c.name()}; background: rgba({c.red()},{c.green()},{c.blue()},0.13);"
                                 f" border-radius: 8px; padding: 2px 8px; font-size: 13px; font-weight: 700; }}")
        self.delta.show()


class TileRow(QWidget):
    """Plytelės vienoje eilutėje; siaurai - 2 stulpeliais. Paslėptos plytelės vietos neužima."""

    def __init__(self, tiles, spacing: int = 16, narrow: int = 760):
        super().__init__()
        self.tiles = list(tiles)
        self.shown = {id(t): True for t in self.tiles}
        self.narrow = narrow
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(spacing)
        self._cols = None
        self._vis = None
        self.relayout()

    def set_shown(self, tile, on: bool):
        if self.shown.get(id(tile)) != bool(on):
            self.shown[id(tile)] = bool(on)
            self.relayout()

    def relayout(self):
        vis = [t for t in self.tiles if self.shown[id(t)]]
        cols = len(vis) if self.width() >= self.narrow or len(vis) <= 2 else 2
        cols = max(1, cols)
        if cols == self._cols and vis == self._vis:
            return
        self._cols, self._vis = cols, vis
        for t in self.tiles:
            self.grid.removeWidget(t)
            t.setVisible(self.shown[id(t)])
        for i, t in enumerate(vis):
            self.grid.addWidget(t, i // cols, i % cols)
        for c in range(4):
            self.grid.setColumnStretch(c, 1 if c < cols else 0)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()


class Split(QWidget):
    """Dvi kortelės greta (pločių santykis a:b); siaurame lange - viena po kita."""

    def __init__(self, a: QWidget, b: QWidget, sa: int, sb: int, narrow: int = 900, spacing: int = 16):
        super().__init__()
        self.narrow = narrow
        self.lay = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(spacing)
        for w, s in ((a, sa), (b, sb)):
            pol = w.sizePolicy()
            pol.setHorizontalPolicy(QSizePolicy.Policy.Ignored)  # plotis tik pagal santykį, ne pagal turinį
            pol.setHorizontalStretch(s)
            w.setSizePolicy(pol)
            self.lay.addWidget(w, s)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        d = QBoxLayout.Direction.TopToBottom if self.width() < self.narrow else QBoxLayout.Direction.LeftToRight
        if d != self.lay.direction():
            self.lay.setDirection(d)


class IRatingChart(QWidget):
    """Sklandi iRating kreivė (kiekviena sesija - taškas, vienodais tarpais) su gradientu, min / max žymomis
    ir taško informacija užvedus pelę."""

    def __init__(self):
        super().__init__()
        self.series = []
        self.msg = NO_SESSIONS
        self._hover = -1
        self._geom = None
        self.setMouseTracking(True)
        self.setMinimumHeight(210)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self):
        return QSize(400, 230)

    def set(self, series, msg: str = ""):
        self.series = list(series)
        self.msg = msg if (msg or len(self.series) < 2) else ""
        if not self.msg and len(self.series) < 2:
            self.msg = NO_IRATING
        self._hover = -1
        self._geom = None
        self.update()

    def _layout(self):
        key = (self.width(), self.height(), len(self.series))
        if self._geom is not None and self._geom[0] == key:
            return self._geom[1]
        plot = QRectF(10, 28, self.width() - 20, self.height() - 28 - 30)
        vals = [v for _, v in self.series]
        lo, hi = min(vals), max(vals)
        span = max(hi - lo, 40)
        pad = span * 0.2
        y0, y1 = lo - pad, hi + pad
        n = len(vals)
        xs = [plot.left() + plot.width() * i / (n - 1) for i in range(n)]
        ys = [plot.bottom() - (v - y0) / (y1 - y0) * plot.height() for v in vals]
        m = monotone_tangents(xs, ys)
        path = QPainterPath(QPointF(xs[0], ys[0]))
        for i in range(n - 1):
            h = xs[i + 1] - xs[i]
            path.cubicTo(QPointF(xs[i] + h / 3, ys[i] + m[i] * h / 3),
                         QPointF(xs[i + 1] - h / 3, ys[i + 1] - m[i + 1] * h / 3), QPointF(xs[i + 1], ys[i + 1]))
        geom = (plot, xs, ys, path)
        self._geom = (key, geom)
        return geom

    def mouseMoveEvent(self, e):
        if self.msg or len(self.series) < 2:
            return
        plot, xs, _, _ = self._layout()
        x = e.position().x()
        i = min(range(len(xs)), key=lambda k: abs(xs[k] - x))
        if i != self._hover:
            self._hover = i
            self.update()

    def leaveEvent(self, e):
        if self._hover != -1:
            self._hover = -1
            self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._geom = None

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.msg:
            _empty_text(p, QRectF(self.rect()), self.msg)
            return
        plot, xs, ys, path = self._layout()
        acc = qcolor("accent")
        # plotas po kreive
        fill = QPainterPath(path)
        fill.lineTo(xs[-1], plot.bottom())
        fill.lineTo(xs[0], plot.bottom())
        fill.closeSubpath()
        g = QLinearGradient(0, min(ys), 0, plot.bottom())
        g.setColorAt(0.0, _alpha("accent", 72))
        g.setColorAt(0.6, _alpha("accent", 18))
        g.setColorAt(1.0, _alpha("accent", 0))
        p.fillPath(fill, g)
        p.setPen(QPen(qcolor("border2"), 1))
        p.drawLine(QPointF(plot.left(), plot.bottom() + 0.5), QPointF(plot.right(), plot.bottom() + 0.5))
        # kreivė su švytėjimu
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_alpha("accent", 40), 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.drawPath(path)
        p.setPen(QPen(acc, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(path)
        vals = [v for _, v in self.series]
        n = len(vals)
        # min / max
        f = _font(11.5, QFont.Weight.DemiBold, tabular=True)
        p.setFont(f)
        fm = QFontMetrics(f)
        i_max = max(range(n), key=lambda k: (vals[k], k))
        i_min = min(range(n), key=lambda k: (vals[k], -k))
        for i, above in ((i_max, True), (i_min, False)):
            if i == i_min and vals[i_min] == vals[i_max]:
                continue
            t = str(vals[i])
            w = fm.horizontalAdvance(t) + 4
            x = min(max(xs[i] - w / 2, 0), self.width() - w)
            y = ys[i] - 22 if above else ys[i] + 6
            p.setPen(qcolor("muted"))
            p.drawText(QRectF(x, y, w, 16), Qt.AlignmentFlag.AlignCenter, t)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcolor("surface"))
            p.drawEllipse(QPointF(xs[i], ys[i]), 4.5, 4.5)
            p.setBrush(_alpha("accent", 220))
            p.drawEllipse(QPointF(xs[i], ys[i]), 2.6, 2.6)
        # paskutinis taškas
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_alpha("accent", 60))
        p.drawEllipse(QPointF(xs[-1], ys[-1]), 9, 9)
        p.setBrush(QColor("#FFF4D6"))
        p.drawEllipse(QPointF(xs[-1], ys[-1]), 4, 4)
        # datos apačioje
        p.setFont(_font(11))
        p.setPen(qcolor("faint"))
        today = dt.date.today()
        d0 = self.series[0][0]
        d1 = self.series[-1][0]
        p.drawText(QRectF(plot.left(), plot.bottom() + 8, plot.width() / 2, 16), Qt.AlignmentFlag.AlignLeft,
                   fmt_date(d0.strftime("%Y-%m-%d"), today))
        p.drawText(QRectF(plot.center().x(), plot.bottom() + 8, plot.width() / 2, 16), Qt.AlignmentFlag.AlignRight,
                   fmt_date(d1.strftime("%Y-%m-%d"), today))
        # užvedus pelę
        i = self._hover
        if 0 <= i < n:
            p.setPen(QPen(_alpha("text", 50), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(xs[i], plot.top() - 6), QPointF(xs[i], plot.bottom()))
            p.setPen(QPen(qcolor("surface"), 2))
            p.setBrush(acc)
            p.drawEllipse(QPointF(xs[i], ys[i]), 5, 5)
            when, v = self.series[i]
            ch = vals[i + 1] - v if i + 1 < n else None
            t1 = str(v)
            t2 = fmt_date(when.strftime("%Y-%m-%d"), today) + when.strftime("  %H:%M")
            fb = _font(13, QFont.Weight.Bold, tabular=True)
            fs = _font(11)
            fd = _font(11.5, QFont.Weight.DemiBold, tabular=True)
            wd = QFontMetrics(fd).horizontalAdvance(fmt_delta(ch)) + 8 if ch is not None else 0
            w = max(QFontMetrics(fb).horizontalAdvance(t1) + wd, QFontMetrics(fs).horizontalAdvance(t2)) + 22
            h = 46
            x = xs[i] + 12 if xs[i] + 12 + w < self.width() else xs[i] - 12 - w
            y = min(max(ys[i] - h / 2, 0), self.height() - h)
            box = QRectF(x, y, w, h)
            p.setPen(QPen(qcolor("border2"), 1))
            p.setBrush(qcolor("surface3"))
            p.drawRoundedRect(box, 9, 9)
            p.setFont(fb)
            p.setPen(qcolor("text"))
            p.drawText(QRectF(x + 11, y + 6, w, 18), Qt.AlignmentFlag.AlignVCenter, t1)
            if ch is not None:
                p.setFont(fd)
                p.setPen(qcolor("good" if ch > 0 else ("bad" if ch < 0 else "muted")))
                p.drawText(QRectF(x + 11 + QFontMetrics(fb).horizontalAdvance(t1) + 8, y + 6, wd, 18),
                           Qt.AlignmentFlag.AlignVCenter, fmt_delta(ch))
            p.setFont(fs)
            p.setPen(qcolor("faint"))
            p.drawText(QRectF(x + 11, y + 25, w, 16), Qt.AlignmentFlag.AlignVCenter, t2)


class TimeBars(QWidget):
    """Laikas trasoje pagal dieną / savaitę / mėnesį; dabartinis intervalas - auksinis."""

    def __init__(self):
        super().__init__()
        self.buckets = []
        self.msg = NO_SESSIONS
        self._hover = -1
        self.setMouseTracking(True)
        self.setMinimumHeight(210)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self):
        return QSize(300, 230)

    def set(self, buckets, msg: str = ""):
        self.buckets = list(buckets)
        self.msg = msg
        self._hover = -1
        self.update()

    def _slot(self):
        n = len(self.buckets)
        return self.width() / n if n else 0

    def mouseMoveEvent(self, e):
        if self.msg or not self.buckets:
            return
        i = int(e.position().x() // max(1e-6, self._slot()))
        i = i if 0 <= i < len(self.buckets) else -1
        if i != self._hover:
            self._hover = i
            self.update()

    def leaveEvent(self, e):
        if self._hover != -1:
            self._hover = -1
            self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.msg or not self.buckets:
            _empty_text(p, QRectF(self.rect()), self.msg or NO_SESSIONS)
            return
        n = len(self.buckets)
        slot = self._slot()
        top, bot = 28.0, self.height() - 26.0
        bw = max(3.0, min(slot * 0.62, 34.0))
        rad = min(6.0, bw / 2)
        vals = [b["seconds"] for b in self.buckets]
        mx = max(vals) or 1.0
        rects = []
        for i, v in enumerate(vals):
            x = i * slot + (slot - bw) / 2
            h = max(bw if v else 4.0, (bot - top) * v / mx) if v else 4.0
            h = min(h, bot - top)
            r = QRectF(x, bot - h, bw, h)
            rects.append(r)
            cur = self.buckets[i]["current"]
            p.setPen(Qt.PenStyle.NoPen)
            if not v:
                p.setBrush(QColor(255, 255, 255, 34 if cur else 16))
                p.drawRoundedRect(r, 2, 2)
                continue
            if cur:
                g = QLinearGradient(0, r.top(), 0, r.bottom())
                g.setColorAt(0, QColor("#F6DB94"))
                g.setColorAt(1, qcolor("accent"))
                p.setBrush(g)
            else:
                p.setBrush(_alpha("accent", 120 if i == self._hover else 78))
            p.drawRoundedRect(r, rad, rad)
        # etiketės: kas k-tą, pradedant nuo dabartinio (paskutinio)
        f = _font(11)
        p.setFont(f)
        fm = QFontMetrics(f)
        lw = max(fm.horizontalAdvance(b["label"]) for b in self.buckets) + 10
        step = max(1, math.ceil(lw / max(1.0, slot)))
        for i, b in enumerate(self.buckets):
            if (n - 1 - i) % step and i != self._hover:
                continue
            if i != self._hover and self._hover >= 0 and abs(i - self._hover) < step:
                continue
            p.setPen(qcolor("text") if (b["current"] or i == self._hover) else qcolor("faint"))
            cx = i * slot + slot / 2
            tw = fm.horizontalAdvance(b["label"]) + 2
            x = min(max(cx - tw / 2, 0.0), self.width() - tw)
            p.drawText(QRectF(x, bot + 8, tw, 16), Qt.AlignmentFlag.AlignCenter, b["label"])
        # reikšmė virš stulpelio: užvesto, kitaip - didžiausio
        i = self._hover if self._hover >= 0 else max(range(n), key=lambda k: (vals[k], k))
        if vals[i] > 0 or self._hover >= 0:
            t = fmt_short_duration(vals[i])
            if self._hover >= 0:
                t = f"{self.buckets[i]['tip']}  ·  {t}"
            fb = _font(11.5, QFont.Weight.DemiBold, tabular=True)
            p.setFont(fb)
            w = QFontMetrics(fb).horizontalAdvance(t) + 16
            x = min(max(rects[i].center().x() - w / 2, 0), self.width() - w)
            y = max(0.0, rects[i].top() - 26)
            if self._hover >= 0:
                p.setPen(QPen(qcolor("border2"), 1))
                p.setBrush(qcolor("surface3"))
                p.drawRoundedRect(QRectF(x, y, w, 21), 7, 7)
            p.setPen(qcolor("text") if self._hover >= 0 else qcolor("muted"))
            p.drawText(QRectF(x, y, w, 21), Qt.AlignmentFlag.AlignCenter, t)


class ShareList(QWidget):
    """Top 3 mašinos ir trasos su plonomis juostomis (laiko dalis)."""

    ROW = 40
    HEAD = 26
    HEIGHT = 2 * (HEAD + 3 * ROW) + 18

    def __init__(self):
        super().__init__()
        self.sections = []
        self.msg = NO_SESSIONS
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(self.HEIGHT)

    def sizeHint(self):
        return QSize(360, self.minimumHeight())

    def set(self, cars, tracks, msg: str = ""):
        self.sections = [("CARS", cars), ("TRACKS", tracks)]
        self.msg = msg
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.msg:
            _empty_text(p, QRectF(self.rect()), self.msg)
            return
        W = self.width()
        side = W >= 600
        col_w = (W - 28) / 2 if side else W
        fe = _font(11, QFont.Weight.DemiBold)
        fe.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
        fn = _font(13, QFont.Weight.Medium)
        fv = _font(12, QFont.Weight.DemiBold, tabular=True)
        fmn = QFontMetrics(fn)
        for si, (title, rows) in enumerate(self.sections):
            x0 = (col_w + 28) * si if side else 0.0
            y = 0.0 if side else si * (self.HEAD + 3 * self.ROW + 18)
            p.setFont(fe)
            p.setPen(qcolor("faint"))
            p.drawText(QRectF(x0, y, col_w, 16), Qt.AlignmentFlag.AlignVCenter, title)
            y += self.HEAD
            for k, (name, secs, share) in enumerate(rows):
                pct = f"{share * 100:.0f}%"
                p.setFont(fv)
                vw = QFontMetrics(fv).horizontalAdvance(pct)
                p.setPen(qcolor("muted"))
                p.drawText(QRectF(x0 + col_w - vw - 2, y, vw + 2, 18), Qt.AlignmentFlag.AlignVCenter
                           | Qt.AlignmentFlag.AlignRight, pct)
                p.setFont(fn)
                p.setPen(qcolor("text"))
                p.drawText(QRectF(x0, y, col_w - vw - 14, 18), Qt.AlignmentFlag.AlignVCenter,
                           fmn.elidedText(str(name), Qt.TextElideMode.ElideRight, int(col_w - vw - 14)))
                by = y + 24
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 16))
                p.drawRoundedRect(QRectF(x0, by, col_w, 4), 2, 2)
                p.setBrush(qcolor("accent") if k == 0 else _alpha("accent", 120))
                p.drawRoundedRect(QRectF(x0, by, max(4.0, col_w * share), 4), 2, 2)
                y += self.ROW


class PBTable(QWidget):
    """Asmeniniai rekordai: kompaktiška lentelė, ~8 eilutės matomos, ratukas slenka.
    Eilutė su išsaugotu ratu atidaroma Telemetry puslapyje."""

    opened = Signal(str)
    ROW = 36
    HEAD = 30
    VISIBLE = 8

    def __init__(self):
        super().__init__()
        self.rows = []
        self.off = 0.0
        self._hover = -1
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._fit()

    def _fit(self):
        if not self.rows:  # tuščia - tokio pat aukščio kaip „Most driven“, kad užrašai būtų vienoje linijoje
            self.setFixedHeight(ShareList.HEIGHT)
            return
        n = min(len(self.rows), self.VISIBLE)
        self.setFixedHeight(self.HEAD + n * self.ROW + (self.ROW // 2 if len(self.rows) > self.VISIBLE else 0))

    def sizeHint(self):
        return QSize(420, self.height())

    def set(self, rows):
        self.rows = list(rows)
        self.off = 0.0
        self._hover = -1
        self._fit()
        self.update()

    def _max_off(self):
        return max(0.0, len(self.rows) * self.ROW - (self.height() - self.HEAD))

    def _cols(self):
        W = self.width() - (12 if self._max_off() > 0 else 0)  # vieta slinkties indikatoriui
        has_open = any(r.get("path") for r in self.rows)
        w_open = 30 if has_open else 0
        w_date = 84
        w_lap = 86
        rest = max(60.0, W - w_open - w_date - w_lap - 3 * 14)
        w_track = rest * 0.56
        w_car = rest - w_track
        x = 0.0
        cols = {}
        for k, w in (("track", w_track), ("car", w_car), ("lap", w_lap), ("date", w_date), ("open", w_open)):
            cols[k] = (x, w)
            x += w + (14 if k != "date" else 0)
        return cols

    def wheelEvent(self, e):
        mo = self._max_off()
        if mo <= 0:
            e.ignore()
            return
        new = min(mo, max(0.0, self.off - e.angleDelta().y() / 120 * self.ROW * 1.5))
        if new == self.off:
            e.ignore()
            return
        self.off = new
        self._update_hover(e.position())
        self.update()
        e.accept()

    def _row_at(self, pos) -> int:
        y = pos.y() - self.HEAD
        if y < 0:
            return -1
        i = int((y + self.off) // self.ROW)
        return i if 0 <= i < len(self.rows) else -1

    def _update_hover(self, pos):
        i = self._row_at(pos)
        if i != self._hover:
            self._hover = i
            has = 0 <= i < len(self.rows) and self.rows[i].get("path")
            self.setCursor(Qt.CursorShape.PointingHandCursor if has else Qt.CursorShape.ArrowCursor)
            self.setToolTip("Open in Telemetry" if has else "")
            self.update()

    def mouseMoveEvent(self, e):
        self._update_hover(e.position())

    def leaveEvent(self, e):
        if self._hover != -1:
            self._hover = -1
            self.update()

    def mousePressEvent(self, e):
        i = self._row_at(e.position())
        if e.button() == Qt.MouseButton.LeftButton and 0 <= i < len(self.rows) and self.rows[i].get("path"):
            self.opened.emit(self.rows[i]["path"])

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.rows:
            _empty_text(p, QRectF(self.rect()), "No records yet")
            return
        cols = self._cols()
        fe = _font(11, QFont.Weight.DemiBold)
        fe.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
        p.setFont(fe)
        p.setPen(qcolor("faint"))
        al = Qt.AlignmentFlag
        for k, t, a in (("track", "TRACK", al.AlignLeft), ("car", "CAR", al.AlignLeft),
                        ("lap", "BEST LAP", al.AlignRight), ("date", "DATE", al.AlignRight)):
            x, w = cols[k]
            p.drawText(QRectF(x + (8 if k == "track" else 0), 0, w, self.HEAD - 10), a | al.AlignVCenter, t)
        p.setPen(QPen(qcolor("border"), 1))
        p.drawLine(QPointF(0, self.HEAD - 4.5), QPointF(self.width(), self.HEAD - 4.5))
        p.setClipRect(QRectF(0, self.HEAD - 3, self.width(), self.height() - self.HEAD + 3))
        fn = _font(13, QFont.Weight.DemiBold)
        fc = _font(13)
        fl = _font(13, QFont.Weight.DemiBold, tabular=True)
        fd = _font(12, tabular=True)
        first = int(self.off // self.ROW)
        last = min(len(self.rows), first + self.VISIBLE + 2)
        for i in range(first, last):
            r = self.rows[i]
            y = self.HEAD + i * self.ROW - self.off
            if i == self._hover:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(qcolor("surface2"))
                p.drawRoundedRect(QRectF(0, y + 2, self.width(), self.ROW - 4), 9, 9)
            for k, font, tok, a in (("track", fn, "text", al.AlignLeft), ("car", fc, "muted", al.AlignLeft),
                                    ("lap", fl, "text", al.AlignRight), ("date", fd, "faint", al.AlignRight)):
                x, w = cols[k]
                if k == "track":
                    x, w = x + 8, w - 8
                p.setFont(font)
                p.setPen(qcolor(tok))
                txt = QFontMetrics(font).elidedText(str(r.get(k) or ""), Qt.TextElideMode.ElideRight, int(w))
                p.drawText(QRectF(x, y, w, self.ROW), a | al.AlignVCenter, txt)
            if r.get("path"):
                x, w = cols["open"]
                col = T["accent"] if i == self._hover else T["faint"]
                p.drawPixmap(int(x + (w - 16) / 2), int(y + (self.ROW - 16) / 2), icon_pixmap("delta", col, 16))
        p.setClipping(False)
        mo = self._max_off()
        if mo > 0:  # plonas slinkties indikatorius
            track_h = self.height() - self.HEAD - 4
            h = max(24.0, track_h * (self.height() - self.HEAD) / (len(self.rows) * self.ROW))
            y = self.HEAD + (track_h - h) * self.off / mo
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcolor("surface3"))
            p.drawRoundedRect(QRectF(self.width() - 3, y, 3, h), 1.5, 1.5)
            if self.off < mo:  # apačioje nublankimas - matosi, kad yra daugiau
                g = QLinearGradient(0, self.height() - 22, 0, self.height())
                bg = qcolor("surface")
                c0 = QColor(bg)
                c0.setAlpha(0)
                g.setColorAt(0, c0)
                g.setColorAt(1, bg)
                p.fillRect(QRectF(0, self.height() - 22, self.width() - 6, 22), g)


# ====================================================================== puslapis
class HistoryPage(Page):
    TITLE = "History"
    SUBTITLE = ""
    MAX_W = 1500
    OWN_HEAD = True  # antraštė su laikotarpio jungikliu - sava

    def __init__(self, center):
        super().__init__(center)
        cfg = getattr(getattr(self.ctx, "config", None), "data", None)
        period = cfg.get("history_period") if isinstance(cfg, dict) else None
        self.period = period if period in PERIODS else "month"
        # antraštė
        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(2, 0, 0, 6)
        hl.setSpacing(12)
        t = QLabel(self.TITLE)
        t.setObjectName("PageTitle")
        hl.addWidget(t, 0, Qt.AlignmentFlag.AlignVCenter)
        hl.addStretch(1)
        self.seg = Segmented(PERIODS, self.period)
        self.seg.changed.connect(self._set_period)
        hl.addWidget(self.seg, 0, Qt.AlignmentFlag.AlignVCenter)
        self.content.addWidget(head)
        # plytelės
        self.t_time = StatTile("Time on track", "clock")
        self.t_laps = StatTile("Laps", "flag")
        self.t_dist = StatTile("Distance", "route")
        self.t_ir = StatTile("iRating", "activity")
        self.tiles = TileRow([self.t_time, self.t_laps, self.t_dist, self.t_ir])
        self.content.addWidget(self.tiles)
        # iRating + laikas trasoje
        self.lic = QLabel("")
        self.lic.hide()
        self.c_ir = Card("iRating", right=self.lic)
        self.ir_chart = IRatingChart()
        self.c_ir.add(self.ir_chart)
        self.c_bars = Card("Time on track")
        self.bars = TimeBars()
        self.c_bars.add(self.bars)
        self.content.addWidget(Split(self.c_ir, self.c_bars, 3, 2))
        # dažniausios + rekordai
        self.c_most = Card("Most driven")
        self.shares = ShareList()
        self.c_most.add(self.shares)
        self.c_most.body.addStretch(1)
        self.c_pb = Card("Personal bests")
        self.pb = PBTable()
        self.pb.opened.connect(self._open)
        self.c_pb.add(self.pb)
        self.c_pb.body.addStretch(1)
        self.content.addWidget(Split(self.c_most, self.c_pb, 2, 3))
        self.content.addStretch(1)
        self._items = []
        self._key = None
        self._pb_key = None
        self._cache = {}
        self._shown = None

    # ---- duomenys ----
    def _load_items(self) -> list:
        st = getattr(self.ctx, "sessions", None)
        try:
            return st.list() if st is not None else []
        except OSError:
            return []

    def stats(self, period: str | None = None) -> dict:
        """Talpinama pagal (sesijų raktas, laikotarpis); perskaičiuojama tik pasikeitus duomenims."""
        period = period or self.period
        s = self._cache.get(period)
        if s is None:
            s = self._cache[period] = history_stats(self._items, period)
        return s

    def on_show(self):
        items = self._load_items()
        key = (items_key(items), dt.date.today().isoformat())
        if key != self._key:
            self._key = key
            self._items = items
            self._cache.clear()
            self._shown = None
        self._render()
        self._fill_pbs()

    def _set_period(self, v):
        if v not in PERIODS or v == self.period:
            return
        self.period = v
        cfg = getattr(getattr(self.ctx, "config", None), "data", None)
        if isinstance(cfg, dict):
            cfg["history_period"] = v
            save = getattr(self.ctx, "save_config_soon", None)
            if callable(save):
                save()
        self._render()

    def _render(self):
        sig = (self._key, self.period)
        if sig == self._shown:
            return
        self._shown = sig
        s = self.stats()
        empty = None if s["sessions"] else (NOTHING[self.period] if s["has_any"] else NO_SESSIONS)
        self.t_time.set(fmt_duration(s["time_s"]))
        self.t_laps.set(f"{s['laps']:,}")
        self.tiles.set_shown(self.t_dist, s["distance_m"] is not None)
        if s["distance_m"] is not None:
            self.t_dist.set(fmt_km(s["distance_m"]))
        self.t_ir.set(str(s["irating"]) if s["irating"] else "–", s["irating_delta"])
        lic = s["license"]
        self.lic.setVisible(bool(lic))
        if lic:
            c = qcolor(license_color(lic))
            self.lic.setText(lic)
            self.lic.setStyleSheet(f"QLabel {{ background: rgba({c.red()},{c.green()},{c.blue()},0.14);"
                                   f" color: {c.name()}; border-radius: 7px; padding: 3px 9px; font-size: 12px;"
                                   f" font-weight: 700; }}")
        if not s["has_any"]:
            self.ir_chart.set([], NO_SESSIONS)
        elif len(s["irating_series"]) < 2:
            self.ir_chart.set([], empty or NO_IRATING)
        else:
            self.ir_chart.set(s["irating_series"])
        self.bars.set(s["buckets"], "" if s["sessions"] else (empty or NO_SESSIONS))
        self.shares.set(s["top_cars"], s["top_tracks"], empty or "")

    def _fill_pbs(self):
        pbs = getattr(self.ctx, "pbs", None)
        try:
            recs = pbs.records() if pbs is not None else []
        except (AttributeError, TypeError, ValueError):
            recs = []
        key = tuple((a, b, v.get("lap"), v.get("date")) for a, b, v in recs)
        if key == self._pb_key:
            return
        self._pb_key = key
        try:
            from .telemetry_page import best_path
        except ImportError:  # pragma: no cover
            best_path = None
        today = dt.date.today()
        rows = []
        for tk, ck, v in recs:
            lap = _num(v.get("lap"))
            if lap <= 0:
                continue
            path = best_path(tk, ck) if best_path else ""
            rows.append({"track": v.get("track") or tk, "car": v.get("car") or ck, "lap": TL.fmt(lap),
                         "date": fmt_date(v.get("date", ""), today),
                         "path": path if path and os.path.isfile(path) else ""})
        self.pb.set(rows)

    def _open(self, path):
        try:
            lap = TL.load_lap(path)
        except (OSError, ValueError, KeyError) as e:
            QMessageBox.warning(self, "History", str(e))
            return
        lap.meta["imported"] = True
        lap.meta.setdefault("driver", "My record")
        self.center.go("telemetry")
        tp = self.center._pages.get("telemetry")
        if tp is not None:
            tp.imported.append(lap)
            tp._refresh(force=True)
            key = f"i{len(tp.imported) - 1}"
            if key in tp.c_a._keys:
                tp.c_a.setCurrentIndex(tp.c_a._keys.index(key))
