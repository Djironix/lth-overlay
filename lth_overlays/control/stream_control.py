"""Stream Control: atskiras langas antram monitoriui - ekranų perjungimas, chat, įvykiai, (nebūtina) peržiūra.

Viskas per tą patį StreamPackage kaip Stream skirtukas (abu sinchronizuojasi per pkg.changed). Laikmačiai ir
peržiūra veikia tik kol langas atidarytas; uždarius langas tik paslepiamas. Klavišai 1..5 - tik šiame lange
(QShortcut), jokių globalių kabliukų.
"""
from __future__ import annotations

import base64
import time

from PySide6.QtCore import QByteArray, QKeyCombination, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QKeySequence, QPainter, QPen, QShortcut, QTextBlockFormat,
                           QTextCharFormat, QTextCursor)
from PySide6.QtWidgets import (QAbstractButton, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QScrollArea,
                               QSizePolicy, QSplitter, QStackedLayout, QTextBrowser, QVBoxLayout, QWidget)

from .. import obslaunch, webview
from ..obs import STREAM_SCENES, STREAM_TITLES
from .components import Badge, Pill, Segmented, Toggle, button, label
from .style import T, icon_pixmap, qcolor, qss, ui_font

SCENE_ICONS = {"intro": "play", "starting": "timer", "live": "broadcast", "brb": "clock", "outro": "flag"}
CHAT_MAX = 500
EVENTS_SHOWN = 200
FONT_PX = {"s": 12, "m": 14, "l": 17}
PLATFORM = {"t": ("#9146FF", "T"), "y": ("#FF0033", "Y")}
NARROW = 760  # siauresnis langas - chat ir įvykiai vienas po kito
OBS_POLL_MS = 2000
EVENT_STYLE = {  # tipas -> (ikona, spalva, pavadinimas)
    "donation": ("gift", "#3DD68C", "Donation"),
    "superchat": ("chat", "#FF4D6A", "Super Chat"),
    "follow": ("heart", "#5B9DFF", "Follow"),
    "subscription": ("star", "#B18CFF", "Sub"),
    "resub": ("star", "#B18CFF", "Resub"),
}
NOTE_PREVIEW = "Preview uses about 150 MB of memory and some GPU."
EMPTY_CHAT = "Set your Twitch or YouTube channel in Stream > Settings."
EMPTY_EVENTS = "Add your Streamlabs socket token in Stream > Settings to see donations and follows here."


# ---------------------------------------------------------------- grynos funkcijos
def rel_time(seconds: float) -> str:
    s = max(0, int(seconds))
    if s < 60:
        return "now"
    if s < 3600:
        return f"{s // 60} min"
    if s < 86400:
        return f"{s // 3600} h"
    return f"{s // 86400} d"


def clock(ms) -> str:
    """Trukmė ms -> 1:23:45 arba 12:34."""
    s = max(0, int((ms or 0) / 1000))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def event_title(ev: dict) -> str:
    typ = ev.get("type") or ""
    plat = ev.get("platform") or ""
    name = EVENT_STYLE.get(typ, ("", "", typ.title() or "Event"))[2]
    if typ == "follow" and plat == "youtube":
        name = "Subscribe"
    elif typ in ("subscription", "resub") and plat == "youtube":
        name = "Member"
    months = ev.get("months")
    if typ in ("subscription", "resub") and isinstance(months, int) and months > 1:
        name += f" · {months} months"
    return name


def readable(color: str) -> QColor:
    """Vardo spalva, matoma ant tamsaus fono."""
    c = QColor(color)
    if not c.isValid():
        c = QColor(T["text"])
    if 0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF() < 0.25:  # per tamsi
        h = c.hslHueF()
        c = QColor.fromHslF(h if h >= 0 else 0.0, c.hslSaturationF(), max(0.66, c.lightnessF()))
    return c


def _named(name: str, text: str) -> str:
    """„OBS“ + „Connecting“ -> „OBS: connecting“; tekstas jau su pavadinimu - kaip yra."""
    text = (text or "").strip()
    if not text or name.lower() in text.lower():
        return text or name
    return f"{name}: {text[:1].lower()}{text[1:]}"


def obs_status(ws) -> tuple:
    """OBS ryšio ženkliukas: (tekstas, spalva)."""
    if ws.connected:
        return "OBS connected", "good"
    return (_named("OBS", ws.state[0]), ws.state[1]) if ws.active() else ("OBS off", "faint")


def chat_source(config_data: dict) -> tuple:
    """(twitch, youtube) iš Stream chat valdiklio nustatymų - kaip valdiklis pats konfigūruoja chat centrą.
    Dabartinio profilio valdiklis (jei nustatytas kanalas arba jis rodomas); kitaip - pirmas profilis su kanalu."""
    profs = config_data.get("profiles") or {}
    cur = ((profs.get(config_data.get("profile", "race")) or {}).get("widgets") or {}).get("chat") or {}
    if cur.get("twitch") or cur.get("youtube") or cur.get("visible"):
        return str(cur.get("twitch") or ""), str(cur.get("youtube") or "")
    for p in profs.values():
        c = ((p or {}).get("widgets") or {}).get("chat") or {}
        if c.get("twitch") or c.get("youtube"):
            return str(c.get("twitch") or ""), str(c.get("youtube") or "")
    return "", ""


# ---------------------------------------------------------------- persidengiantis išdėstymas
class FlowLayout(QLayout):
    """Elementai eilute; netelpa - keliami į kitą eilutę."""

    def __init__(self, spacing=8):
        super().__init__()
        self._items = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):  # noqa: N802
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self):  # noqa: N802
        return True

    def heightForWidth(self, w):  # noqa: N802
        return self._do(QRect(0, 0, w, 0), True)

    def setGeometry(self, r):  # noqa: N802
        super().setGeometry(r)
        self._do(r, False)

    def sizeHint(self):  # noqa: N802
        return self.minimumSize()

    def minimumSize(self):  # noqa: N802
        s = QSize()
        for it in self._items:
            s = s.expandedTo(it.minimumSize())
        return s

    def _do(self, r, test):
        x, y, line_h = r.x(), r.y(), 0
        sp = self.spacing()
        for it in self._items:
            if it.widget() is not None and not it.widget().isVisibleTo(it.widget().parentWidget()):
                continue
            hint = it.sizeHint()
            if x + hint.width() > r.right() + 1 and x > r.x():
                x = r.x()
                y += line_h + sp
                line_h = 0
            if not test:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + sp
            line_h = max(line_h, hint.height())
        return y + line_h - r.y()


class ElidedLabel(QLabel):
    """Viena eilutė; netelpa - „…“ gale (pilnas tekstas patarimėlyje)."""

    def __init__(self, text="", role=None):
        super().__init__()
        if role:
            self.setProperty("role", role)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(10)
        self.set_text(text)

    def set_text(self, text):
        self._full = text or ""
        self.setToolTip(self._full)
        self._elide()

    def full_text(self) -> str:
        return self._full

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()

    def _elide(self):
        t = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, max(10, self.width()))
        if t != self.text():
            self.setText(t)


def _card() -> tuple:
    f = QFrame()
    f.setObjectName("Card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(14, 12, 14, 14)
    lay.setSpacing(10)
    return f, lay


# ---------------------------------------------------------------- ekrano mygtukas
class ScreenButton(QAbstractButton):
    def __init__(self, key: str, text: str, num: int):
        super().__init__()
        self.key, self.num = key, num
        self.setText(text)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(56)
        self.setMinimumWidth(96)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(f"{text} ({num})")

    def sizeHint(self):
        return QSize(170, 56)

    def enterEvent(self, e):
        self.update()

    def leaveEvent(self, e):
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        on, hover = self.isChecked(), self.underMouse()
        if on:
            bg = QColor(qcolor("accent"))
            bg.setAlpha(34)
            p.setPen(QPen(qcolor("accent"), 2))
            p.setBrush(bg)
        else:
            p.setPen(QPen(qcolor("faint") if hover else qcolor("border2"), 1))
            p.setBrush(qcolor("surface3") if hover else qcolor("surface2"))
        p.drawRoundedRect(r, 12, 12)
        col = T["accent"] if on else (T["text"] if hover else T["muted"])
        p.drawPixmap(int(r.x() + 14), int(r.center().y() - 10), icon_pixmap(SCENE_ICONS.get(self.key, "play"), col, 20))
        font = ui_font(14, QFont.Weight.DemiBold if on else QFont.Weight.Medium)
        p.setFont(font)
        fm = p.fontMetrics()
        x0 = r.x() + 44
        right = r.right() - 12
        if on:  # ON AIR žymė (siaurame mygtuke - tik taškas)
            tf = ui_font(10, QFont.Weight.Bold)
            tw = QFontMetrics(tf).horizontalAdvance("ON AIR") + 24
            room = right - x0 - fm.horizontalAdvance(self.text()) - 8
            p.setPen(Qt.PenStyle.NoPen)
            if room >= tw:
                tag = QRectF(right - tw, r.center().y() - 11, tw, 22)
                p.setBrush(QColor(242, 85, 90, 40))
                p.drawRoundedRect(tag, 11, 11)
                p.setBrush(qcolor("bad"))
                p.drawEllipse(QRectF(tag.x() + 8, tag.center().y() - 3, 6, 6))
                p.setPen(qcolor("bad"))
                p.setFont(tf)
                p.drawText(tag.adjusted(18, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter, "ON AIR")
                right = tag.x() - 6
            else:
                p.setBrush(qcolor("bad"))
                p.drawEllipse(QRectF(right - 8, r.center().y() - 4, 8, 8))
                right -= 14
        else:  # klavišas
            kf = ui_font(11, QFont.Weight.DemiBold)
            p.setFont(kf)
            kr = QRectF(right - 20, r.center().y() - 10, 20, 20)
            p.setPen(QPen(qcolor("border2"), 1))
            p.setBrush(qcolor("bg"))
            p.drawRoundedRect(kr, 5, 5)
            p.setPen(qcolor("faint"))
            p.drawText(kr, Qt.AlignmentFlag.AlignCenter, str(self.num))
            right = kr.x() - 6
        p.setFont(font)
        p.setPen(qcolor("text") if on or hover else qcolor("muted"))
        tr = QRectF(x0, r.y(), max(10.0, right - x0), r.height())
        p.drawText(tr, Qt.AlignmentFlag.AlignVCenter,
                   fm.elidedText(self.text(), Qt.TextElideMode.ElideRight, int(tr.width())))


# ---------------------------------------------------------------- chat
class ChatPanel(QFrame):
    font_changed = Signal(str)

    def __init__(self, font_key="m"):
        super().__init__()
        self.setObjectName("Card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(label("Chat", "h2"))
        self.status = ElidedLabel("", "faint")
        head.addWidget(self.status, 1)
        self.size_seg = Segmented({"s": "S", "m": "M", "l": "L"}, font_key, compact=True)
        self.size_seg.setToolTip("Text size")
        self.size_seg.changed.connect(self._font)
        head.addWidget(self.size_seg)
        lay.addLayout(head)
        self.stack = QStackedLayout()
        self.empty = label(EMPTY_CHAT, "muted", wrap=True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setContentsMargins(16, 16, 16, 16)
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.setOpenExternalLinks(False)
        self.view.setUndoRedoEnabled(False)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                          | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.view.document().setDocumentMargin(2)
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.view)
        holder = QWidget()
        holder.setLayout(self.stack)
        lay.addWidget(holder, 1)
        self.b_new = button("New messages", "primary", "chevron_down")
        self.b_new.setParent(self)
        self.b_new.hide()
        self.b_new.clicked.connect(self.jump_latest)
        self._stick = True  # prie apačios - naujos žinutės slenka pačios
        sb = self.view.verticalScrollBar()
        sb.valueChanged.connect(self._scrolled)
        sb.rangeChanged.connect(self._range_changed)
        self.font_key = font_key if font_key in FONT_PX else "m"
        self._mids = []
        self._seq = None
        self._apply_font()

    # ---- šriftas ----
    def _apply_font(self):
        # dydis ir stiliuje: vien setDefaultFont lango stilius rodant langą perrašo (po perkrovimo būdavo vėl 13 px)
        px = FONT_PX[self.font_key]
        self.view.setStyleSheet(f"QTextBrowser {{ background: {T['surface']}; border: none; font-size: {px}px; }}")
        self.view.document().setDefaultFont(ui_font(px))

    def _font(self, key):
        self.font_key = key
        self._apply_font()
        msgs = getattr(self, "_last_msgs", [])
        self._rebuild(msgs)
        self.font_changed.emit(key)

    # ---- slinktis ----
    def at_bottom(self) -> bool:
        sb = self.view.verticalScrollBar()
        return sb.value() >= sb.maximum() - 6

    def _scrolled(self, _v):
        if getattr(self, "_moving", False):
            return
        self._stick = self.at_bottom()
        if self._stick:
            self.b_new.hide()

    def _range_changed(self, _lo, hi):
        if self._stick:
            self._moving = True
            self.view.verticalScrollBar().setValue(hi)
            self._moving = False

    def jump_latest(self):
        self._stick = True
        sb = self.view.verticalScrollBar()
        sb.setValue(sb.maximum())
        self.b_new.hide()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_new()

    def _place_new(self):
        self.b_new.adjustSize()
        self.b_new.move((self.width() - self.b_new.width()) // 2, self.height() - self.b_new.height() - 22)
        self.b_new.raise_()

    # ---- turinys ----
    def set_state(self, configured: bool, msgs: list, status: dict, seq):
        """msgs - chat centro žinutės (seniausia pirma). Perpiešia tik pasikeitus seq."""
        self.status.set_text(self._status_text(configured, status))
        if not configured:
            self.empty.setText(EMPTY_CHAT)
        elif not msgs:
            self.empty.setText("No messages yet")
        self.stack.setCurrentIndex(1 if (configured and msgs) else 0)
        if seq == self._seq:
            return
        self._seq = seq
        msgs = list(msgs)[-CHAT_MAX:]
        self._last_msgs = msgs
        new = [m.mid for m in msgs]
        old = self._mids
        k = 0  # kiek seniausių nebėra
        while k < len(old) and (not new or old[k] != new[0]):
            k += 1
        if old and k < len(old) and new[:len(old) - k] == old[k:]:
            self._update(k, msgs[len(old) - k:])
        else:
            self._rebuild(msgs)

    @staticmethod
    def _status_text(configured, status):
        if not configured:
            return ""
        parts = []
        for key, name in (("t", "Twitch"), ("y", "YouTube")):
            v = (status or {}).get(key) or ""
            if not v:
                continue
            if v == "live":
                v = "connected" if key == "t" else "live"
            parts.append(f"{name}: {v}")
        return "  ·  ".join(parts)

    def _rebuild(self, msgs):
        self.view.clear()
        self._mids = []
        self._append(msgs)
        self.jump_latest()

    def _update(self, drop, add):
        sb = self.view.verticalScrollBar()
        bottom = self._stick
        doc = self.view.document()
        if drop:
            h0 = doc.size().height()
            cur = QTextCursor(doc)
            cur.movePosition(QTextCursor.MoveOperation.Start)
            keep_fmt = doc.findBlockByNumber(drop).blockFormat() if drop < doc.blockCount() else None
            cur.movePosition(QTextCursor.MoveOperation.NextBlock, QTextCursor.MoveMode.KeepAnchor, drop)
            if drop >= doc.blockCount():
                cur.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
            cur.removeSelectedText()
            if keep_fmt is not None:
                cur.setBlockFormat(keep_fmt)
            del self._mids[:drop]
            if not bottom:
                self._moving = True
                sb.setValue(max(0, sb.value() - int(h0 - doc.size().height())))
                self._moving = False
        if add:
            self._append(add)
            if bottom:
                self.jump_latest()
            else:
                self.b_new.show()
                self._place_new()

    def _append(self, msgs):
        from ..widgets.chat import name_color
        doc = self.view.document()
        cur = QTextCursor(doc)
        cur.movePosition(QTextCursor.MoveOperation.End)
        px = FONT_PX[self.font_key]
        f_time = QTextCharFormat()
        f_time.setForeground(qcolor("faint"))
        f_text = QTextCharFormat()
        f_text.setForeground(qcolor("text"))
        for m in msgs:
            bf = QTextBlockFormat()
            bf.setTopMargin(2)
            bf.setBottomMargin(4)
            if m.kind in ("paid", "member"):
                hl = QColor(T["accent"])
                hl.setAlpha(38)
                bf.setBackground(hl)
            if self._mids:
                cur.insertBlock(bf)
            else:
                cur.setBlockFormat(bf)
            cur.insertText(time.strftime("%H:%M", time.localtime(m.ts)) + "  ", self._fmt(f_time, px - 2))
            col, letter = PLATFORM.get(m.platform, ("#888888", "?"))
            fb = QTextCharFormat()
            fb.setBackground(QColor(col))
            fb.setForeground(QColor("#ffffff"))
            fb.setFontWeight(QFont.Weight.Bold)
            cur.insertText(f" {letter} ", self._fmt(fb, px - 3))
            cur.insertText("  ", f_text)
            fa = QTextCharFormat()
            ncol = readable(name_color(m))
            fa.setForeground(ncol)
            fa.setFontWeight(QFont.Weight.Bold)
            cur.insertText(m.author + (" " if m.kind == "action" else ": "), fa)
            ft = QTextCharFormat(f_text)
            if m.kind == "action":
                ft.setForeground(ncol)
            cur.insertText(m.text, ft)
            self._mids.append(m.mid)

    @staticmethod
    def _fmt(base, px):
        f = QTextCharFormat(base)
        font = ui_font(max(9, px), QFont.Weight(base.fontWeight()) if base.fontWeight() else QFont.Weight.Normal)
        f.setFont(font, QTextCharFormat.FontPropertiesInheritanceBehavior.FontPropertiesSpecifiedOnly)
        return f


# ---------------------------------------------------------------- įvykiai
class EventRow(QWidget):
    def __init__(self, ev: dict):
        super().__init__()
        self.ev = ev
        typ = ev.get("type") or ""
        ic, col, _ = EVENT_STYLE.get(typ, ("bell", T["muted"], ""))
        test = bool(ev.get("test"))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 8, 4, 8)
        lay.setSpacing(12)
        tile = QLabel()
        tile.setFixedSize(34, 34)
        tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        c = QColor(T["faint"] if test else col)
        tile.setStyleSheet(f"QLabel {{ background: rgba({c.red()},{c.green()},{c.blue()},0.14); border-radius: 10px; }}")
        tile.setPixmap(icon_pixmap(ic, c.name(), 18))
        lay.addWidget(tile, 0, Qt.AlignmentFlag.AlignTop)
        col_l = QVBoxLayout()
        col_l.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(8)
        name = QLabel(ev.get("name") or "")
        name.setTextFormat(Qt.TextFormat.PlainText)
        name.setStyleSheet(f"font-weight: 700; color: {T['faint'] if test else T['text']};")
        name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        name.setMinimumWidth(40)
        top.addWidget(name, 1)
        if ev.get("amount"):
            amt = QLabel(str(ev["amount"]))
            amt.setTextFormat(Qt.TextFormat.PlainText)
            amt.setStyleSheet(f"font-weight: 700; color: {T['faint'] if test else T['accent']};")
            top.addWidget(amt)
        self.when = label("", "faint")
        top.addWidget(self.when)
        col_l.addLayout(top)
        sub = QHBoxLayout()
        sub.setSpacing(6)
        sub.addWidget(label(event_title(ev), "faint"))
        if test:
            sub.addWidget(Badge("test", "faint"))
        sub.addStretch(1)
        col_l.addLayout(sub)
        if ev.get("message"):
            msg = QLabel(str(ev["message"]))
            msg.setTextFormat(Qt.TextFormat.PlainText)
            msg.setWordWrap(True)
            msg.setStyleSheet(f"color: {T['faint'] if test else T['muted']};")
            col_l.addWidget(msg)
        lay.addLayout(col_l, 1)
        self.refresh_time()

    def refresh_time(self, now=None):
        self.when.setText(rel_time((now or time.time()) - float(self.ev.get("time") or 0)))


class EventsPanel(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("Card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(label("Events", "h2"))
        head.addStretch(1)
        self.count = label("", "faint")
        head.addWidget(self.count)
        lay.addLayout(head)
        self.stack = QStackedLayout()
        self.empty = label(EMPTY_EVENTS, "muted", wrap=True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setContentsMargins(16, 16, 16, 16)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        self.rows = QVBoxLayout(inner)
        self.rows.setContentsMargins(0, 0, 6, 0)
        self.rows.setSpacing(0)
        self.rows.addStretch(1)
        self.scroll.setWidget(inner)
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.scroll)
        holder = QWidget()
        holder.setLayout(self.stack)
        lay.addWidget(holder, 1)
        self._rows = []  # EventRow, naujausias pirmas

    @staticmethod
    def _key(ev):
        return (ev.get("id") or "", ev.get("time"), ev.get("name"), ev.get("type"))

    def set_events(self, events: list, has_token: bool):
        events = events[:EVENTS_SHOWN]
        if not events:
            self.empty.setText(EMPTY_EVENTS if not has_token else "No events yet")
        self.stack.setCurrentIndex(1 if events else 0)
        self.count.setText(str(len(events)) if events else "")
        keys = [self._key(e) for e in events]
        have = {self._key(r.ev): r for r in self._rows}
        # nebereikalingos eilutės
        keep = set(keys)
        for r in list(self._rows):
            if self._key(r.ev) not in keep:
                self._rows.remove(r)
                self.rows.removeWidget(r)
                r.hide()
                r.deleteLater()
        # naujos - į viršų, tvarka kaip sąraše
        out = []
        for k, ev in zip(keys, events):
            r = have.get(k)
            if r is None:
                r = EventRow(ev)
            out.append(r)
        for i, r in enumerate(out):
            if self.rows.indexOf(r) != i:
                self.rows.removeWidget(r)
                self.rows.insertWidget(i, r)
        self._rows = out

    def refresh_times(self):
        now = time.time()
        for r in self._rows:
            r.refresh_time(now)


# ---------------------------------------------------------------- peržiūra
class AspectBox(QWidget):
    """Laiko vaizdą 16:9 per visą plotį."""

    def __init__(self):
        super().__init__()
        self.child = None
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(90)

    def set_child(self, w):
        self.child = w
        if w is not None:
            w.setParent(self)
            w.show()
            self._fit()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        h = max(60, int(round(self.width() * 9 / 16)))
        if h != self.height():
            self.setFixedHeight(h)
        self._fit()

    def _fit(self):
        if self.child is not None:
            self.child.setGeometry(0, 0, self.width(), self.height())

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#000000"))


class PreviewPanel(QFrame):
    toggled = Signal(bool)

    def __init__(self, on=False):
        super().__init__()
        self.setObjectName("Card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(label("Preview", "h2"))
        head.addStretch(1)
        head.addWidget(label("Show preview", "muted"))
        self.t_show = Toggle(on)
        self.t_show.toggled.connect(lambda v: self.toggled.emit(bool(v)))
        head.addWidget(self.t_show)
        lay.addLayout(head)
        self.note = label(NOTE_PREVIEW, "faint", wrap=True)
        lay.addWidget(self.note)
        self.box = AspectBox()
        self.box.setVisible(False)
        lay.addWidget(self.box)


# ---------------------------------------------------------------- langas
class StreamControl(QWidget):
    def __init__(self, ctx):
        super().__init__(None, Qt.WindowType.Window)
        self.ctx = ctx
        self.pkg = ctx.stream
        self.setWindowTitle("Stream Control")
        try:
            from ..app import make_icon
            self.setWindowIcon(make_icon())
        except Exception:  # noqa: BLE001
            pass
        self.setStyleSheet(qss())
        self.setObjectName("Root")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumSize(420, 520)
        cfg = self.cfg
        self._view = None
        self._obs_jobs = None
        self._obs_info = {}  # {"stream": (aktyvus, ms, laikas), "record": (...)}
        self._narrow = None
        self._cols = None

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        # ---- ekranai + laikmatis ----
        head, hl = _card()
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(8)
        self.screen_btns = {}
        for i, sc in enumerate(STREAM_SCENES):
            b = ScreenButton(sc, STREAM_TITLES[sc], i + 1)
            b.clicked.connect(lambda _=False, k=sc: self.set_scene(k))
            self.screen_btns[sc] = b
        hl.addLayout(self.grid)
        cd_w = QWidget()
        cd = FlowLayout(8)
        cd_w.setLayout(cd)
        fr_lbl = label("Game frame", "h3")
        fr_lbl.setFixedHeight(34)
        cd.addWidget(fr_lbl)
        self.s_frame = Segmented({"ui": "iRacing UI", "screen": "Main screen"}, "ui")
        self.s_frame.setToolTip("What viewers see in the frame on Not in game and BRB")
        self.s_frame.changed.connect(lambda v: self.pkg.set("game_frame", v))
        cd.addWidget(self.s_frame)
        gap = QWidget()
        gap.setFixedSize(12, 34)
        cd.addWidget(gap)
        cd_lbl = label("Countdown", "h3")
        cd_lbl.setFixedHeight(34)
        cd.addWidget(cd_lbl)
        self.cd_btns = {}
        for m in (2, 5, 10, 15):
            b = button(f"{m} min")
            b.clicked.connect(lambda _=False, mm=m: self.countdown(mm))
            cd.addWidget(b)
            self.cd_btns[m] = b
        self.b_cd_clear = button("Clear", "ghost", "x")
        self.b_cd_clear.clicked.connect(lambda: self.pkg.set("countdown.end_ms", 0))
        cd.addWidget(self.b_cd_clear)
        self.cd_state = label("Off", "muted")
        self.cd_state.setFixedHeight(34)
        cd.addWidget(self.cd_state)
        hl.addWidget(cd_w)
        root.addWidget(head)

        # ---- būsenos ----
        st_w = QWidget()
        st = FlowLayout(8)
        st_w.setLayout(st)
        self.p_obs = Pill("OBS off", "faint")
        self.p_live = Pill("", "bad")
        self.p_rec = Pill("", "bad")
        self.p_sl = Pill("Streamlabs off", "faint")
        self.p_view = Pill("Viewers -", "faint")
        for p in (self.p_obs, self.p_live, self.p_rec, self.p_sl, self.p_view):
            st.addWidget(p)
        self.b_obs = button("Start OBS", None, "play")
        self.b_obs.clicked.connect(self._start_obs)
        self.b_obs.setFixedHeight(28)
        self.b_obs.setStyleSheet("padding: 0px 12px;")
        st.addWidget(self.b_obs)
        self.p_live.hide()
        self.p_rec.hide()
        top_w = QWidget()
        top_w.setFixedHeight(26)
        top_l = QHBoxLayout(top_w)
        top_l.setContentsMargins(10, 0, 0, 0)
        top_l.setSpacing(8)
        top_l.addWidget(label("Stay on top", "muted"))
        self.t_top = Toggle(bool(cfg.get("on_top")))
        self.t_top.toggled.connect(self.set_on_top)
        top_l.addWidget(self.t_top)
        st.addWidget(top_w)
        root.addWidget(st_w)

        # ---- chat | peržiūra + įvykiai ----
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(10)
        self.split.setStyleSheet("QSplitter::handle { background: transparent; }")
        self.chat = ChatPanel(cfg.get("font", "m"))
        self.chat.font_changed.connect(lambda k: self._save("font", k))
        self.chat.setMinimumSize(240, 160)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(10)
        self.preview = PreviewPanel(bool(cfg.get("preview")) and webview.available())
        self.preview.toggled.connect(self.show_preview)
        self.preview.setVisible(webview.available())
        rl.addWidget(self.preview)
        self.events = EventsPanel()
        self.events.setMinimumHeight(140)
        rl.addWidget(self.events, 1)
        right.setMinimumSize(240, 160)
        self.split.addWidget(self.chat)
        self.split.addWidget(right)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)
        self.split.splitterMoved.connect(lambda *_: self._save_split())
        root.addWidget(self.split, 1)

        # ---- klavišai (tik šiame lange) ----
        self._shortcuts = []
        for i, sc in enumerate(STREAM_SCENES):
            key = Qt.Key(int(Qt.Key.Key_1.value) + i)
            for seq in (QKeySequence(key), QKeySequence(QKeyCombination(Qt.KeyboardModifier.KeypadModifier, key))):
                s = QShortcut(seq, self)
                s.setContext(Qt.ShortcutContext.WindowShortcut)
                s.activated.connect(lambda k=sc: self.set_scene(k))
                self._shortcuts.append(s)

        # ---- laikmačiai (tik kol langas atidarytas) ----
        self.t_fast = QTimer(self)
        self.t_fast.setInterval(500)
        self.t_fast.timeout.connect(self._tick)
        self.t_obs = QTimer(self)
        self.t_obs.setInterval(OBS_POLL_MS)
        self.t_obs.timeout.connect(self._poll_obs)
        self._slow_n = 0
        self._geo_timer = QTimer(self)
        self._geo_timer.setSingleShot(True)
        self._geo_timer.setInterval(800)
        self._geo_timer.timeout.connect(self._save_geometry)

        self.pkg.changed.connect(self._pkg_changed)
        self.pkg.status_changed.connect(self._sync_status)
        self.pkg.event_added.connect(self._sync_events)
        if cfg.get("on_top"):
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self._restore_geometry()
        self._relayout(force=True)
        self._sync_all()

    # ---- nustatymai ----
    @property
    def cfg(self) -> dict:
        c = self.ctx.config.data.get("stream_control")
        if not isinstance(c, dict):
            c = self.ctx.config.data["stream_control"] = {}
        return c

    def _save(self, key, value):
        if self.cfg.get(key) != value:
            self.cfg[key] = value
            self.ctx.save_config_soon()

    def _save_split(self):
        self._save("split_v" if self._narrow else "split_h", list(self.split.sizes()))

    def _save_geometry(self, force=False):
        if (force or self.isVisible()) and not self.isMinimized():
            self._save("geometry", base64.b64encode(bytes(self.saveGeometry().data())).decode("ascii"))

    def _restore_geometry(self):
        g = self.cfg.get("geometry")
        ok = False
        if isinstance(g, str) and g:
            try:
                ok = self.restoreGeometry(QByteArray(base64.b64decode(g)))
            except (ValueError, TypeError):
                ok = False
        if not ok:
            self._default_geometry()

    def _default_geometry(self):
        """Pirmą kartą: antrame monitoriuje (jei yra), kitaip - pagrindinio viduryje."""
        from PySide6.QtGui import QGuiApplication
        screens = QGuiApplication.screens()
        prim = QGuiApplication.primaryScreen()
        scr = next((s for s in screens if s is not prim), prim)
        if scr is None:
            self.resize(1280, 820)
            return
        av = scr.availableGeometry()
        w, h = min(1400, av.width() - 60), min(900, av.height() - 60)
        w, h = max(self.minimumWidth(), w), max(self.minimumHeight(), h)
        self.setGeometry(av.x() + (av.width() - w) // 2, av.y() + (av.height() - h) // 2, w, h)

    # ---- veiksmai ----
    def set_scene(self, sc):
        if sc in STREAM_SCENES:
            self.pkg.set("scene", sc)
            self._sync_scene()

    def countdown(self, minutes):
        self.pkg.set("countdown.end_ms", int(time.time() * 1000 + minutes * 60_000))

    def set_on_top(self, on):
        on = bool(on)
        self._save("on_top", on)
        vis = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, on)
        if vis:
            self.show()

    def show_preview(self, on):
        on = bool(on) and webview.available()
        self._save("preview", on)
        if on and self.isVisible():
            self._make_view()
        elif not on:
            self._drop_view()

    def _ensure_server(self) -> bool:
        obs = getattr(self.ctx, "obs", None)
        if obs is None:
            return False
        if not obs.running():
            obs.cfg["enabled"] = True
            obs.apply()
            self.ctx.save_config_soon()
        return obs.running()

    def _make_view(self):
        if self._view is not None:
            return
        if not self._ensure_server():
            self.preview.note.setText(getattr(self.ctx.obs, "error", "") or "Local server is off")
            return
        self._view = webview.make_view(self.preview.box, f"{self.ctx.obs.base_url()}/stream/program?preview=1", muted=True,
                                      fit=True)
        if self._view is None:
            self.preview.note.setText("Preview is not available in this build.")
            return
        self.preview.note.setText(NOTE_PREVIEW)
        self.preview.box.set_child(self._view)
        self.preview.box.setVisible(True)

    def _drop_view(self, now=False):
        v, self._view = self._view, None
        self.preview.box.child = None
        self.preview.box.setVisible(False)
        if v is not None:
            webview.destroy_view(v, now=now)

    def release(self):
        """Programa baigia darbą: peržiūra sunaikinama iškart (WebEngine negali likti po QApplication)."""
        self.t_fast.stop()
        self.t_obs.stop()
        self._drop_view(now=True)

    # ---- išdėstymas ----
    def _relayout(self, force=False):
        w = self.width()
        narrow = w < NARROW
        avail = w - 28 - 28
        cols = 5 if avail >= 5 * 150 else (3 if avail >= 3 * 150 else 2)
        if force or cols != self._cols:
            self._cols = cols
            for b in self.screen_btns.values():
                self.grid.removeWidget(b)
            for i, sc in enumerate(STREAM_SCENES):
                self.grid.addWidget(self.screen_btns[sc], i // cols, i % cols)
            for c in range(5):
                self.grid.setColumnStretch(c, 1 if c < cols else 0)
        if force or narrow != self._narrow:
            self._narrow = narrow
            self.split.setOrientation(Qt.Orientation.Vertical if narrow else Qt.Orientation.Horizontal)
            sizes = self.cfg.get("split_v" if narrow else "split_h")
            if isinstance(sizes, list) and len(sizes) == 2 and all(isinstance(x, int) and x > 0 for x in sizes):
                self.split.setSizes(sizes)
            else:
                total = (self.split.height() if narrow else self.split.width()) or 800
                self.split.setSizes([int(total * 0.58), int(total * 0.42)])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout()
        self._geo_timer.start()

    def moveEvent(self, e):
        super().moveEvent(e)
        self._geo_timer.start()

    # ---- rodymas ----
    def showEvent(self, e):
        super().showEvent(e)
        if not self.t_fast.isActive():
            self.t_fast.start()
            self.t_obs.start()
        self._sync_all()
        self._poll_obs()
        if self.preview.t_show.isChecked() and webview.available():
            self._make_view()

    def hideEvent(self, e):
        super().hideEvent(e)
        if e.spontaneous():  # sumažintas - viskas toliau veikia
            return
        self._geo_timer.stop()
        self._save_geometry(force=True)
        self.t_fast.stop()
        self.t_obs.stop()
        self._obs_jobs = None
        self._drop_view()

    def closeEvent(self, e):
        if getattr(self.ctx, "quitting", False):
            self.release()
            e.accept()
            return
        e.ignore()
        self.hide()

    def _start_obs(self):
        """OBS su kameros leidimu; kai exe nerandamas ar OBS jau veikia - klausia Stream puslapis."""
        exe = obslaunch.find_obs(str(self.pkg.get("obs_exe", "") or ""))
        try:
            if exe and not obslaunch.obs_running():
                obslaunch.start_obs(exe)
                self.pkg.obs_camera_error = ""
                return
        except OSError:
            pass
        opener = getattr(self.ctx, "open_control_center", None)
        if opener is not None:
            opener("stream")

    # ---- sinchronizavimas ----
    def _pkg_changed(self, path):
        top = path.split(".")[0]
        if path == "scene":
            self._sync_scene()
        elif top == "countdown":
            self._sync_countdown()
        elif top == "game_frame":
            self._sync_frame()
        elif top == "streamlabs":
            self._sync_events()

    def _sync_all(self):
        self._sync_scene()
        self._sync_frame()
        self._sync_countdown()
        self._sync_status()
        self._sync_viewers()
        self._sync_events()
        self._sync_chat()

    def _sync_scene(self):
        cur = self.pkg.get("scene", "starting")
        for k, b in self.screen_btns.items():
            b.setChecked(k == cur)

    def _sync_frame(self):
        self.s_frame.set_value(self.pkg.get("game_frame", "ui"))

    def _sync_countdown(self):
        end = int(self.pkg.get("countdown.end_ms", 0) or 0)
        left = end / 1000.0 - time.time()
        if end <= 0:
            text = "Off"
        elif left <= 0:
            text = "Done"
        else:
            m, s = divmod(int(left + 0.999), 60)
            text = f"{m}:{s:02d} left · ends {time.strftime('%H:%M', time.localtime(end / 1000))}"
        if self.cd_state.text() != text:
            self.cd_state.setText(text)

    def _sync_status(self):
        self.p_obs.set(*obs_status(self.pkg.obs))
        self.b_obs.setVisible(obslaunch.supported() and not self.pkg.obs.connected)
        text, color = self.pkg.sl_status
        self.p_sl.set("Streamlabs off" if text == "Off" else _named("Streamlabs", text), color)
        self._sync_obs_pills()

    def _sync_obs_pills(self):
        now = time.monotonic()
        changed = False
        for key, pill, word in (("stream", self.p_live, "LIVE"), ("record", self.p_rec, "REC")):
            info = self._obs_info.get(key) if self.pkg.obs.connected else None
            on = bool(info and info[0])
            if on:
                active, ms, at, paused = info
                if paused:
                    pill.set(f"{word} paused", "warn")
                else:
                    pill.set(f"{word} {clock(ms + (now - at) * 1000)}", "bad")
            if pill.isVisible() != on:
                pill.setVisible(on)
                changed = True
        if changed:
            self.p_obs.parentWidget().layout().invalidate()

    def _sync_events(self, *_):
        token = bool(str(self.pkg.get("streamlabs.socket_token") or "").strip())
        self.events.set_events(self.pkg.recent_events(), token)

    def _sync_chat(self):
        hub = getattr(self.ctx, "chat", None)
        tw, yt = chat_source(self.ctx.config.data)
        configured = bool(tw.strip() or yt.strip())
        if hub is None:
            self.chat.set_state(False, [], {}, None)
            return
        if configured:
            hub.configure(tw, yt)  # tas pats nustatymas - nieko nedaro (antro ryšio nėra)
            hub.touch()
            seq, msgs, status = hub.snapshot(CHAT_MAX)
        else:
            seq, msgs, status = ("none", [], {})
        self.chat.set_state(configured, msgs, status, seq)

    def _tick(self):
        self._collect_obs()
        self._sync_chat()
        self._sync_countdown()
        self._sync_obs_pills()
        self._slow_n += 1
        if self._slow_n % 2 == 0:  # kas sekundę
            self._sync_viewers()
        if self._slow_n % 40 == 0:  # kas 20 s
            self.events.refresh_times()

    def _sync_viewers(self):
        try:
            self.pkg.touch_live()  # žiūrovų skaičius tikrinamas tik kol kas nors klausia
            v = self.pkg.live_info().get("viewers")
        except Exception:  # noqa: BLE001
            v = None
        self.p_view.set(f"Viewers {v}" if v is not None else "Viewers -", "info" if v is not None else "faint")

    # ---- OBS transliacijos / įrašo būsena (ne dažniau kaip kas 2 s, tik kol langas atidarytas) ----
    def _collect_obs(self):
        jobs = self._obs_jobs
        if jobs is None or not all(f.done() for f in jobs.values()):
            return
        self._obs_jobs = None
        for key, fut in jobs.items():
            if fut.exception() is not None:
                self._obs_info.pop(key, None)
                continue
            d = fut.result() or {}
            self._obs_info[key] = (bool(d.get("outputActive")), float(d.get("outputDuration") or 0),
                                   time.monotonic(), bool(d.get("outputPaused")))
        self._sync_obs_pills()

    def _poll_obs(self):
        ws = self.pkg.obs
        self._collect_obs()
        if self._obs_jobs is not None:
            return  # ankstesnis klausimas dar be atsakymo
        if not ws.connected:
            self._obs_info.clear()
            self._sync_obs_pills()
            return
        self._obs_jobs = {"stream": ws.request("GetStreamStatus"), "record": ws.request("GetRecordStatus")}
