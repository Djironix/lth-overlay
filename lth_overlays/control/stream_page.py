"""Stream puslapis: viršuje jungiklis Studio | Settings.

Studio - /stream/studio tik programos viduje (Qt WebEngine; vaizdas kuriamas tik kai rodomas ir sunaikinamas išėjus;
naršyklėje neatsidaro - reikia rakto). Be WebEngine - vienkartinis atsisiuntimas.
Settings - scenos eteryje, temos, prekės ženklas, kamera, medija, info juosta, Streamlabs, OBS.
Visi pakeitimai eina per StreamPackage.set - OBS naršyklės šaltiniai atsinaujina iškart (long-poll).
"""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from .. import obslaunch
from ..obs import STREAM_SCENES, STREAM_TITLES
from ..registry import WIDGETS
from .. import webview
from ..streampkg import _LOGO_RE, BAR_ITEMS, LOGO_MAX, MEDIA_DEFAULTS, MEDIA_MAX, UploadError, default_logo, load_themes
from ..streampkg import thumb_path, widget_problem
from .components import (Card, ColorButton, Combo, FlowGrid, NumberField, Pill, Segmented, SettingRow, SliderField,
                         Toggle, button, clear_layout, divider, hbox, label)
from .pages import Page
from .stream_control import chat_source, obs_status
from .style import T, icon, icon_pixmap, qcolor, ui_font

SCENE_ICONS = {"intro": "play", "starting": "timer", "live": "broadcast", "brb": "clock", "outro": "flag"}
ITEM_NAMES = {"viewers": "Viewers", "last_donation": "Last donation", "top_donor": "Top donor",
              "last_follow": "Last follow", "last_sub": "Last sub"}
DEBOUNCE_MS = 400
_SKIP = object()


def vbox_(*widgets, spacing=4) -> QVBoxLayout:
    lay = QVBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(spacing)
    for w in widgets:
        lay.addWidget(w)
    return lay


def _wrap(layout) -> QWidget:
    w = QWidget()
    w.setLayout(layout)
    return w


# ---------------------------------------------------------------- scenos mygtukas
class SceneButton(QAbstractButton):
    def __init__(self, key: str, text: str):
        super().__init__()
        self.key = key
        self.setText(text)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(92)
        self.setMinimumWidth(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(160, 92)

    def enterEvent(self, e):
        self.update()

    def leaveEvent(self, e):
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        on = self.isChecked()
        if on:
            bg = QColor(qcolor("accent"))
            bg.setAlpha(30)
            p.setPen(QPen(qcolor("accent"), 2))
            p.setBrush(bg)
        else:
            p.setPen(QPen(qcolor("faint") if self.underMouse() else qcolor("border2"), 1))
            p.setBrush(qcolor("surface2"))
        p.drawRoundedRect(r, 14, 14)
        col = T["accent"] if on else (T["text"] if self.underMouse() else T["muted"])
        p.drawPixmap(int(r.x() + 16), int(r.y() + 16), icon_pixmap(SCENE_ICONS.get(self.key, "play"), col, 22))
        p.setPen(qcolor("text") if on else qcolor("muted"))
        p.setFont(ui_font(14, QFont.Weight.DemiBold if on else QFont.Weight.Medium))
        p.drawText(QRectF(r.x() + 16, r.bottom() - 36, r.width() - 24, 22), Qt.AlignmentFlag.AlignVCenter,
                   self.text())
        if on:  # „ON AIR“ žymė
            f = ui_font(10, QFont.Weight.Bold)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance("ON AIR") + 24
            tag = QRectF(r.right() - tw - 12, r.y() + 14, tw, 22)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(242, 85, 90, 40))
            p.drawRoundedRect(tag, 11, 11)
            p.setBrush(qcolor("bad"))
            p.drawEllipse(QRectF(tag.x() + 8, tag.center().y() - 3, 6, 6))
            p.setPen(qcolor("bad"))
            p.drawText(tag.adjusted(18, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter, "ON AIR")


# ---------------------------------------------------------------- temos plytelė
class ThemeTile(QWidget):
    clicked = Signal(str)
    THUMB_H = 96  # perskaičiuojama pagal plotį (16:9)

    def __init__(self, info: dict, selected: bool = False):
        super().__init__()
        self.info = info
        self.key = info["id"]
        self.selected = selected
        self._src = None
        self._loaded = False
        self._scaled = None
        self.thumb_h = self.THUMB_H
        self.setFixedHeight(self.thumb_h + 50)
        self.setMinimumWidth(160)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_selected(self, on: bool):
        if on != self.selected:
            self.selected = on
            self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        h = max(72, int(round((self.width() - 16) * 9 / 16)) + 8)
        if h != self.thumb_h:
            self.thumb_h = h
            self.setFixedHeight(h + 50)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.key)

    def enterEvent(self, e):
        self.update()

    def leaveEvent(self, e):
        self.update()

    def _pixmap(self, w, h):
        if not self._loaded:
            self._loaded = True
            path = thumb_path(self.key)
            pm = QPixmap(path) if os.path.isfile(path) else QPixmap()
            self._src = None if pm.isNull() else pm
        if self._src is None:
            return None
        dpr = self.devicePixelRatioF()
        size = QSize(int(w * dpr), int(h * dpr))
        if self._scaled is None or self._scaled.size() != size:
            pm = self._src.scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                  Qt.TransformationMode.SmoothTransformation)
            x, y = (pm.width() - size.width()) // 2, (pm.height() - size.height()) // 2
            pm = pm.copy(x, y, size.width(), size.height())
            pm.setDevicePixelRatio(dpr)
            self._scaled = pm
        return self._scaled

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        border = qcolor("accent") if self.selected else (qcolor("border2") if self.underMouse() else qcolor("border"))
        p.setPen(QPen(border, 2 if self.selected else 1))
        p.setBrush(qcolor("surface"))
        p.drawRoundedRect(r, 12, 12)
        stage = QRectF(r.x() + 8, r.y() + 8, r.width() - 16, self.thumb_h - 8)
        clip = QPainterPath()
        clip.addRoundedRect(stage, 8, 8)
        p.save()
        p.setClipPath(clip)
        pm = self._pixmap(int(stage.width()), int(stage.height()))
        if pm is not None:
            p.drawPixmap(stage.topLeft(), pm)
        else:  # be paveikslėlio: temos paletė
            c = self.info.get("colors") or {}
            g = QLinearGradient(stage.topLeft(), stage.bottomRight())
            g.setColorAt(0, QColor(c.get("bg2", T["surface3"])))
            g.setColorAt(1, QColor(c.get("bg", T["surface2"])))
            p.fillRect(stage, g)
            acc = QColor(c.get("accent", T["faint"]))
            p.fillRect(QRectF(stage.x(), stage.bottom() - 4, stage.width(), 4), acc)
            p.setPen(QColor(c.get("fg", T["muted"])))
            p.setFont(ui_font(15, QFont.Weight.Bold))
            p.drawText(stage.adjusted(14, 0, -14, -8), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
                       "STARTING SOON")
            p.setBrush(acc)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(stage.x() + 14, stage.y() + 14, 26, 6), 3, 3)
            if c.get("accent2"):
                p.setBrush(QColor(c["accent2"]))
                p.drawRoundedRect(QRectF(stage.x() + 44, stage.y() + 14, 10, 6), 3, 3)
        p.restore()
        p.setPen(qcolor("text"))
        p.setFont(ui_font(12.5, QFont.Weight.DemiBold))
        name_r = QRectF(r.x() + 12, stage.bottom() + 8, r.width() - (40 if self.selected else 22), 26)
        p.drawText(name_r, Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.info.get("name") or self.key, Qt.TextElideMode.ElideRight,
                                              int(name_r.width())))
        if self.selected:
            p.drawPixmap(int(r.right() - 28), int(name_r.center().y() - 8), icon_pixmap("check", T["accent"], 16))


# ---------------------------------------------------------------- spalva su „Theme“ būsena
class AccentButton(ColorButton):
    """Tuščia reikšmė = temos spalva."""

    def __init__(self, value: str = ""):
        super().__init__(value or "")
        self.setFixedSize(110, 32)

    def _pick(self):
        from PySide6.QtWidgets import QColorDialog
        c = QColorDialog.getColor(QColor(self.value or T["accent"]), self, "Pick a colour")
        if c.isValid():
            self.value = c.name()
            self.update()
            self.changed.emit(self.value)

    def paintEvent(self, e):
        if self.value:
            return super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(qcolor("border2") if not self.underMouse() else qcolor("faint"), 1))
        p.setBrush(qcolor("bg"))
        p.drawRoundedRect(r, 8, 8)
        sw = QRectF(6, 6, r.height() - 12, r.height() - 12)
        p.setPen(QPen(qcolor("faint"), 1, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(sw, 5, 5)
        p.setPen(qcolor("muted"))
        p.setFont(ui_font(12))
        p.drawText(QRectF(sw.right() + 8, 0, r.width() - sw.right() - 10, r.height()),
                   Qt.AlignmentFlag.AlignVCenter, "Theme")


class _Chip(QPushButton):
    def __init__(self, text):
        super().__init__(text)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("QPushButton { padding: 6px 12px; border-radius: 10px; }")


# ---------------------------------------------------------------- puslapis
class StreamSettings(Page):
    """Stream > Settings (kortelės)."""

    TITLE = "Stream"
    SUBTITLE = ""

    def __init__(self, center):
        super().__init__(center)
        self.pkg = self.ctx.stream
        self._timers = {}
        self._tiles = {}
        self._themes_loaded = False
        self._media_busy = set()
        self._media_sig = None
        self._cams_sig = None

        # ---- eteryje ----
        b_prev = button("Preview", None, "eye")
        b_prev.clicked.connect(self._preview)
        self.on_air = Card("On air", right=b_prev)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.scene_btns = {}
        for sc in STREAM_SCENES:
            b = SceneButton(sc, STREAM_TITLES[sc])
            b.clicked.connect(lambda _=False, k=sc: self._set_scene(k))
            row.addWidget(b, 1)
            self.scene_btns[sc] = b
        self.on_air.add(row)
        self.on_air.add(divider())
        cd = QHBoxLayout()
        cd.setSpacing(8)
        cd.addWidget(label("Countdown", "h3"))
        cd.addSpacing(8)
        for m in (2, 5, 10, 15):
            b = button(f"{m} min")
            b.clicked.connect(lambda _=False, mm=m: self._countdown(mm))
            cd.addWidget(b)
        b_clear = button("Clear", "ghost", "x")
        b_clear.clicked.connect(lambda: self.pkg.set("countdown.end_ms", 0))
        cd.addWidget(b_clear)
        cd.addStretch(1)
        self.cd_state = label("", "muted")
        cd.addWidget(self.cd_state)
        self.on_air.add(cd)
        self.content.addWidget(self.on_air)
        self._cd_timer = QTimer(self)
        self._cd_timer.setInterval(1000)
        self._cd_timer.timeout.connect(self._sync_countdown)

        # ---- temos ----
        self.theme_name = label("", "muted")
        self.theme_card = Card("Theme", right=self.theme_name)
        self.theme_grid = FlowGrid(168, 12)
        self.theme_card.add(self.theme_grid)
        self.theme_empty = label("No themes found", "faint")
        self.theme_card.add(self.theme_empty)

        # ---- prekės ženklas | kamera + juosta ----
        cols = QHBoxLayout()
        cols.setSpacing(16)
        left, right = QVBoxLayout(), QVBoxLayout()
        left.setSpacing(16)
        right.setSpacing(16)
        cols.addLayout(left, 1)
        cols.addLayout(right, 1)
        self.content.addLayout(cols)

        brand = Card("Brand")
        self.e_title = self._line("brand.title", "Your Channel")
        brand.add(SettingRow("Title", self.e_title))
        self.e_sub = self._line("brand.subtitle", "iRacing")
        brand.add(SettingRow("Subtitle", self.e_sub))
        self.logo_img = QLabel()
        self.logo_img.setFixedSize(36, 28)
        self.logo_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.logo_name = label("", "muted")
        b_logo = button("Choose…", None, "image")
        b_logo.clicked.connect(self._pick_logo)
        self.b_logo_reset = button("Reset", "ghost", "reset", "Back to the sample logo")
        self.b_logo_reset.clicked.connect(self.pkg.clear_logo)
        brand.add(SettingRow("Logo", _wrap(hbox(self.logo_img, self.logo_name, b_logo, self.b_logo_reset))))
        self.c_acc = AccentButton(self.pkg.get("brand.accent", ""))
        self.c_acc.setToolTip("Accent")
        self.c_acc.changed.connect(lambda v: self.pkg.set("brand.accent", v))
        self.c_acc2 = AccentButton(self.pkg.get("brand.accent2", ""))
        self.c_acc2.setToolTip("Accent 2")
        self.c_acc2.changed.connect(lambda v: self.pkg.set("brand.accent2", v))
        self.b_cols = button("", "ghost", "reset", "Theme colours")
        self.b_cols.setFixedWidth(40)
        self.b_cols.clicked.connect(self._theme_colours)
        brand.add(SettingRow("Colours", _wrap(hbox(self.b_cols, self.c_acc, self.c_acc2))))
        self.e_socials = []
        soc = QVBoxLayout()
        soc.setContentsMargins(0, 0, 0, 0)
        soc.setSpacing(8)
        for i, ph in enumerate(("twitch.tv/yourname", "youtube.com/@yourname", "discord.gg/yourserver")):
            e = QLineEdit()
            e.setPlaceholderText(ph)
            e.setFixedWidth(260)
            e.textEdited.connect(lambda _t: self._debounce("brand.socials", self._socials))
            e.editingFinished.connect(lambda: self._flush("brand.socials"))
            self.e_socials.append(e)
            soc.addWidget(e)
        srow = SettingRow("Socials", _wrap(soc))
        tcol = srow.layout().itemAt(0).layout()  # pavadinimas viršuje, ties pirmu laukeliu
        tcol.setContentsMargins(0, 7, 0, 0)
        tcol.addStretch(1)
        brand.add(srow)
        brand.body.addStretch(1)
        left.addWidget(brand)

        cam = Card("Camera")
        self.t_cam = Toggle(True)
        self.t_cam.toggled.connect(lambda v: self.pkg.set("camera.show", bool(v)))
        cam.add(SettingRow("Show", self.t_cam))
        self.s_frame = Segmented({"ui": "iRacing UI", "screen": "Main screen"}, "ui")
        self.s_frame.changed.connect(lambda v: self.pkg.set("game_frame", v))
        self.on_air.add(SettingRow("Frame on Not in game and BRB", self.s_frame,
                                   "Main screen shows viewers your whole monitor, never on Live"))
        self.s_src = Segmented({"lth": "App shows the camera", "obs": "OBS camera source"}, "lth")
        self.s_src.changed.connect(lambda v: self.pkg.set("camera.source", v))
        cam.add(SettingRow("Source", self.s_src))
        self.c_dev = Combo({"": "Default camera"}, "", 240)
        self.c_dev.changed.connect(self._camera_device)
        self.cam_note = label("Open the graphics source in OBS once to list cameras", "faint", wrap=True)
        devcol = QVBoxLayout()
        devcol.setContentsMargins(0, 0, 0, 0)
        devcol.setSpacing(4)
        devcol.addWidget(self.c_dev, 0, Qt.AlignmentFlag.AlignRight)
        devcol.addWidget(self.cam_note, 0, Qt.AlignmentFlag.AlignRight)
        self.row_dev = SettingRow("Camera", _wrap(devcol))
        cam.add(self.row_dev)
        self.t_mirror = Toggle(False)
        self.t_mirror.toggled.connect(lambda v: self.pkg.set("camera.mirror", bool(v)))
        self.row_mirror = SettingRow("Mirror", self.t_mirror)
        cam.add(self.row_mirror)
        self.e_cam = self._line("camera.name", "Name")
        cam.add(SettingRow("Name", self.e_cam))
        self.s_corner = Segmented({"tl": "TL", "tr": "TR", "bl": "BL", "br": "BR"}, "br")
        self.s_corner.changed.connect(lambda v: self.pkg.set("camera.corner", v))
        cam.add(SettingRow("Corner", self.s_corner))
        self.s_size = Segmented({"s": "S", "m": "M", "l": "L"}, "m")
        self.s_size.changed.connect(lambda v: self.pkg.set("camera.size", v))
        cam.add(SettingRow("Size", self.s_size))
        cam.body.addStretch(1)
        right.addWidget(cam)

        bar = Card("Info bar")
        self.t_bar = Toggle(True)
        self.t_bar.toggled.connect(lambda v: self.pkg.set("bar.show", bool(v)))
        bar.add(SettingRow("Show", self.t_bar))
        self.s_pos = Segmented({"top": "Top", "bottom": "Bottom"}, "bottom")
        self.s_pos.changed.connect(lambda v: self.pkg.set("bar.pos", v))
        bar.add(SettingRow("Position", self.s_pos))
        chips = QGridLayout()
        chips.setHorizontalSpacing(8)
        chips.setVerticalSpacing(8)
        self.chips = {}
        for i, k in enumerate(BAR_ITEMS):
            c = _Chip(ITEM_NAMES[k])
            c.toggled.connect(lambda _v: self._items())
            chips.addWidget(c, i // 3, i % 3)
            self.chips[k] = c
        bar.add(chips)
        self.e_tw = QLineEdit()
        self.e_tw.setPlaceholderText("yourname")
        self.e_yt = QLineEdit()
        self.e_yt.setPlaceholderText("@yourname or the stream link")
        for title, e in (("Twitch", self.e_tw), ("YouTube", self.e_yt)):
            e.setFixedWidth(260)
            e.editingFinished.connect(self._channels)
            bar.add(SettingRow(title, e, "Viewers and chat" if e is self.e_tw else ""))
        self.b_forget = button("Start over", "ghost", "reset")
        self.b_forget.clicked.connect(self._forget)
        bar.add(SettingRow("Donations and follows", self.b_forget, "Kept for the next stream"))
        right.addWidget(bar)

        load = Card("Performance")
        self.s_quality = Segmented({"full": "Full", "light": "Light", "still": "Still"}, "full")
        self.s_quality.changed.connect(lambda v: self.pkg.set("quality", v))
        load.add(SettingRow("Animated background", self.s_quality, "In OBS and the Studio. Light halves the frame rate, "
                                                                   "Still stops it"))
        self.s_gpu = Segmented({"gpu": "GPU", "cpu": "CPU"}, "gpu")
        self.s_gpu.changed.connect(self._studio_gpu)
        load.add(SettingRow("Studio runs on", self.s_gpu, "After a restart. OBS has its own setting: "
                                                          "Settings > Advanced > Browser Source Hardware Acceleration"))
        right.addWidget(load)
        right.addStretch(1)

        # ---- medija (savas intro / outro paveikslėlis ar vaizdo įrašas) ----
        self.b_media_all = button("All screens", "ghost", "chevron_down")
        self.b_media_all.setCheckable(True)
        self.b_media_all.setStyleSheet("QPushButton:checked { background: transparent; border-color: transparent; }")
        self.b_media_all.toggled.connect(lambda _v: self._sync_media(force=True))
        self.media_card = Card("Media", right=self.b_media_all)
        self.media_rows = QVBoxLayout()
        self.media_rows.setSpacing(10)
        self.media_card.add(self.media_rows)
        self.content.addWidget(self.media_card)

        # ---- Streamlabs | OBS ----
        cols2 = QHBoxLayout()
        cols2.setSpacing(16)
        self.content.insertLayout(self.content.indexOf(self.on_air) + 1, cols2)  # iškart po eterio: reikia dažniausiai
        self.sl_pill = Pill("Off", "faint")
        sl = Card("Streamlabs", right=self.sl_pill)
        self.e_alert = self._line("streamlabs.alert_url", "https://streamlabs.com/alert-box/v3/...", secret=True,
                                  width=None)
        self.e_token = self._line("streamlabs.socket_token", "Settings > API Settings > API Tokens", secret=True,
                                  width=None)
        self.alert_err = label("", None, wrap=True)
        self.alert_err.setStyleSheet("color: #ff8a7a;")
        self.alert_err.setVisible(False)
        for title, e in (("Alert Box URL", self.e_alert), ("Socket API token", self.e_token)):
            col = QVBoxLayout()
            col.setSpacing(6)
            col.addWidget(label(title))
            col.addWidget(self._with_eye(e))
            if e is self.e_alert:
                col.addWidget(self.alert_err)
                col.addWidget(label('Shows in OBS as its own source "LTH Alerts", on top. Press Set up in OBS once.',
                                    "faint", wrap=True))
            sl.add(col)
        self.e_chat = self._line("streamlabs.chat_url", "https://streamlabs.com/widgets/chat-box/...", secret=True,
                                 width=None)
        col = QVBoxLayout()
        col.setSpacing(6)
        col.addWidget(label("Chat box URL"))
        col.addWidget(self._with_eye(self.e_chat))
        self.chat_err = label("", None, wrap=True)
        self.chat_err.setStyleSheet("color: #ff8a7a;")
        self.chat_err.setVisible(False)
        col.addWidget(self.chat_err)
        col.addWidget(label("Empty: uses the Stream chat widget", "faint"))
        for e, lab, kind in ((self.e_alert, self.alert_err, "alert-box"), (self.e_chat, self.chat_err, "chat-box")):
            e.textChanged.connect(lambda t, lab=lab, kind=kind: self._widget_hint(lab, t, kind))
        sl.add(col)
        b_sl = button("Open Streamlabs API settings", "ghost", "chevron_right")
        b_sl.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl("https://streamlabs.com/dashboard#/settings/api-settings")))
        sl.add(hbox(None, b_sl))
        sl.body.addStretch(1)
        cols2.addWidget(sl, 1)

        self.obs_pill = Pill("Off", "faint")
        ob = Card("OBS", right=self.obs_pill)
        self.e_host = self._line("obs_ws.host", "127.0.0.1", width=200)
        ob.add(SettingRow("Host", self.e_host))
        self.n_port = QLineEdit()
        self.n_port.setFixedWidth(200)
        self.n_port.setPlaceholderText("4455")
        from PySide6.QtGui import QIntValidator
        self.n_port.setValidator(QIntValidator(1, 65535, self.n_port))
        self.n_port.editingFinished.connect(lambda: self.pkg.set("obs_ws.port", self._obs_port()))
        ob.add(SettingRow("Port", self.n_port))
        self.e_pass = self._line("obs_ws.password", "", secret=True, width=None)
        self.e_pass.setFixedWidth(160)
        ob.add(SettingRow("Password", self._with_eye(self.e_pass)))
        self.b_connect = button("Connect", "primary", "power")
        self.b_connect.clicked.connect(self._connect)
        self.b_disconnect = button("Disconnect", None, "x")
        self.b_disconnect.clicked.connect(self._disconnect)
        self.b_setup = button("Set up in OBS", None, "layers")
        self.b_setup.clicked.connect(self._setup)
        self.b_start = button("Start OBS", None, "play", "Opens OBS so it can use your camera")  # puslapio antraštėje
        self.b_start.clicked.connect(self._start_obs)
        self.b_start.setEnabled(obslaunch.supported())
        ob.add(hbox(self.b_connect, self.b_disconnect, None, self.b_setup))
        self.start_note = label("", "faint", wrap=True)
        self.start_note.setVisible(False)
        ob.add(self.start_note)
        self.setup_msg = label("", "faint", wrap=True)
        ob.add(self.setup_msg)
        ob.body.addStretch(1)
        cols2.addWidget(ob, 1)

        # ---- naršyklės šaltiniai (vietinis serveris) ----
        obs = self.ctx.obs
        self.srv_pill = Pill("Off", "faint")
        self.t_srv = Toggle(bool(obs.cfg.get("enabled")))
        self.t_srv.toggled.connect(self._enable_server)
        self.urls = Card("Browser sources", right=_wrap(hbox(self.srv_pill, self.t_srv, spacing=12)))
        self.port = NumberField(obs.port(), 1024, 65535, 0, "", 90)
        self.port.editingFinished.connect(self._server_port)
        fps = Segmented({"15": "15", "30": "30", "60": "60"}, str(obs.fps()))
        fps.changed.connect(self._fps)
        self.urls.add(_wrap(hbox(label("Port", None), self.port, None, label("Widget FPS", None), fps, spacing=12)))
        self.urls.add(divider())
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(6)
        self.urls.add(self.grid)
        self.b_more = button("", "ghost", "chevron_down")
        self.b_more.setCheckable(True)
        self.b_more.setStyleSheet("QPushButton:checked { background: transparent; border-color: transparent; }")
        self.b_more.toggled.connect(self._toggle_widget_urls)
        self.b_screens = button("Show per-screen URLs", "ghost", "chevron_down")
        self.b_screens.setCheckable(True)
        self.b_screens.setStyleSheet("QPushButton:checked { background: transparent; border-color: transparent; }")
        self.b_screens.toggled.connect(self._toggle_screen_urls)
        b_open = button("Open list in browser", "ghost", "eye")
        b_open.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(obs.base_url())))
        self.urls.add(hbox(self.b_screens, self.b_more, None, b_open))
        self.content.addWidget(self.urls)
        self.content.addWidget(self.theme_card)  # 100+ temų - pačioje apačioje, kad nereikėtų pro jas slinkti
        self.content.addStretch(1)

        self.pkg.changed.connect(self._pkg_changed)
        self.pkg.status_changed.connect(self._sync_status)
        self.pkg.obs.setup_done.connect(self._setup_done)
        self.pkg.media_saved.connect(self._media_saved)
        self._fill_urls()
        self._sync_all()

    # ---- pagalbininkai ----
    def _line(self, path, placeholder="", secret=False, width=260):
        e = QLineEdit()
        e.setPlaceholderText(placeholder)
        if secret:
            e.setEchoMode(QLineEdit.EchoMode.Password)
        if width:
            e.setFixedWidth(width)
        e.textEdited.connect(lambda t, p=path: self._debounce(p, lambda: t))
        e.editingFinished.connect(lambda p=path: self._flush(p))
        e._path = path
        return e

    @staticmethod
    def _widget_hint(lab, text, kind):
        msg = widget_problem(text, kind)
        lab.setText(msg)
        lab.setVisible(bool(msg))

    def _with_eye(self, edit):
        b = QPushButton()
        b.setObjectName("IconBtn")
        b.setCheckable(True)
        b.setFixedSize(34, 34)
        b.setIcon(icon("eye", T["muted"]))
        b.setIconSize(QSize(16, 16))
        b.setToolTip("Show")
        b.setCursor(Qt.CursorShape.PointingHandCursor)

        def flip(on):
            edit.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)
            b.setIcon(icon("eye_off" if on else "eye", T["muted"]))
            b.setToolTip("Hide" if on else "Show")
        b.toggled.connect(flip)
        edit._eye = b
        lay = hbox(edit, b, spacing=6)
        if edit.maximumWidth() > 10000:
            lay.setStretch(0, 1)
        return _wrap(lay)

    def _debounce(self, path, value_fn):
        t = self._timers.get(path)
        if t is None:
            t = QTimer(self)
            t.setSingleShot(True)
            t.setInterval(DEBOUNCE_MS)
            t.timeout.connect(lambda p=path: self._flush(p))
            self._timers[path] = t
        t._value_fn = value_fn
        t.start()

    def _flush(self, path):
        t = self._timers.get(path)
        if t is None or getattr(t, "_value_fn", None) is None:
            return
        t.stop()
        fn, t._value_fn = t._value_fn, None
        v = fn()
        if v is not _SKIP:
            self.pkg.set(path, v)

    def _socials(self):
        return [e.text().strip() for e in self.e_socials]

    def _items(self):
        if getattr(self, "_syncing", False):
            return
        self.pkg.set("bar.items", [k for k in BAR_ITEMS if self.chips[k].isChecked()])

    def _ensure_server(self) -> bool:
        obs = self.ctx.obs
        if not obs.running():
            obs.cfg["enabled"] = True
            obs.apply()
            self.ctx.save_config_soon()
            self.t_srv.set_silent(True)
            self._sync_status()
        return obs.running()

    # ---- veiksmai ----
    def _set_scene(self, sc):
        self.pkg.set("scene", sc)
        self._sync_scene()

    def _countdown(self, minutes):
        self.pkg.set("countdown.end_ms", int(time.time() * 1000 + minutes * 60_000))

    def _theme_colours(self):
        self.pkg.set("brand.accent", "")
        self.pkg.set("brand.accent2", "")

    def _pick_logo(self):
        path, _ = QFileDialog.getOpenFileName(self, "Logo", os.path.expanduser("~"),
                                              "Images (*.png *.jpg *.jpeg *.gif *.webp)")
        if not path:
            return
        try:
            if os.path.getsize(path) > LOGO_MAX:
                raise UploadError("Logo is too big (4 MB max)")
            with open(path, "rb") as fh:
                self.pkg.set_logo_bytes(fh.read())
        except UploadError as e:
            self.center.toast(str(e))
        except OSError as e:
            self.center.toast(f"Can't read the file ({e.strerror or e})")

    def _camera_device(self, dev):
        if not getattr(self, "_syncing", False):
            name = next((c.get("name", "") for c in self.pkg.cameras or [] if c.get("id") == dev), "") if dev else ""
            self.pkg.set("camera.device", dev)
            self.pkg.set("camera.device_name", name)

    def _channels(self):
        if not getattr(self, "_syncing", False):
            self.pkg.set_channels(self.e_tw.text(), self.e_yt.text())

    def _forget(self):
        from PySide6.QtWidgets import QMessageBox
        q = QMessageBox.question(self, "Start over", "Clear the last donation, top donor, last follow, last sub and "
                                                     "the amount raised for the goal?")
        if q == QMessageBox.StandardButton.Yes:
            self.pkg.clear_live()
            self.center.toast("Cleared")

    def _studio_gpu(self, v):
        c = self.ctx.config.data.setdefault("stream_ui", {})
        c["gpu"] = v != "cpu"
        self.ctx.save_config_soon()
        self.center.toast("Restart LTH Overlays to use it")

    def _start_obs(self):
        if not obslaunch.supported():
            return
        saved = str(self.pkg.get("obs_exe", "") or "")
        exe = obslaunch.find_obs(saved)
        if not exe:
            path, _ = QFileDialog.getOpenFileName(self, "Find obs64.exe", os.environ.get("ProgramFiles", ""),
                                                  "OBS (obs64.exe)")
            if not path:
                return
            if not obslaunch.is_obs_exe(path):
                self.center.toast("Pick obs64.exe")
                return
            exe = path
        if exe != saved:
            self.pkg.set("obs_exe", exe)
        if obslaunch.obs_running():
            from PySide6.QtWidgets import QMessageBox
            q = QMessageBox.question(self, "Start OBS", "OBS is running. Restart it so it can use the camera?\n"
                                     "If you're streaming or recording, OBS asks first.")
            if q != QMessageBox.StandardButton.Yes:
                return
            self._restart_obs(exe)
            return
        try:
            obslaunch.start_obs(exe)
        except OSError as e:
            self.center.toast(f"Could not start OBS ({e.strerror or e})")
            return
        self.pkg.obs_camera_error = ""  # naujas OBS praneš pats
        self._sync_status()
        self.center.toast("Starting OBS")

    def _restart_obs(self, exe):
        if getattr(self, "_restarting", None) is not None:
            return
        import threading
        box = {"done": False, "err": ""}

        def work():
            box["err"] = obslaunch.restart_obs(exe)
            box["done"] = True
        self._restarting = box
        self.b_start.setEnabled(False)
        self.b_start.setText("Restarting OBS…")
        threading.Thread(target=work, daemon=True, name="lth-obs-restart").start()
        t = QTimer(self)

        def check():
            if not box["done"]:
                return
            t.stop()
            t.deleteLater()
            self._restarting = None
            self.b_start.setEnabled(True)
            self.b_start.setText("Start OBS")
            if not box["err"]:
                self.pkg.obs_camera_error = ""
                self._sync_status()
            self.center.toast(box["err"] or "OBS restarted")
        t.timeout.connect(check)
        t.start(300)

    # ---- medija ----
    def _media_scenes(self):
        media = self.pkg.get("media") or {}
        if self.b_media_all.isChecked():
            return list(STREAM_SCENES)
        return [sc for sc in STREAM_SCENES if sc in ("intro", "outro") or sc in media or sc in self._media_busy]

    def _sync_media(self, force=False):
        media = self.pkg.get("media") or {}
        scenes = self._media_scenes()
        sig = (tuple(scenes), tuple((sc, str((media.get(sc) or {}).get("file", "")),
                                     str((media.get(sc) or {}).get("kind", ""))) for sc in scenes),
               tuple(sorted(self._media_busy)))
        self.b_media_all.setText("Fewer screens" if self.b_media_all.isChecked() else "All screens")
        if force or sig != self._media_sig:
            self._media_sig = sig
            clear_layout(self.media_rows)
            self._media_w = {}
            for sc in scenes:
                self.media_rows.addWidget(self._media_row(sc, media.get(sc)))
        for sc, w in self._media_w.items():  # parinktys be perkūrimo (slankiklis neužstringa)
            m = media.get(sc) if isinstance(media.get(sc), dict) else {}
            for key, chip in w["chips"].items():
                chip.blockSignals(True)
                chip.setChecked(bool(m.get(key, MEDIA_DEFAULTS[key])))
                chip.blockSignals(False)
            if not w["vol"].slider.isSliderDown():
                w["vol"].set_value(float(m.get("volume", 1.0)))

    def _media_row(self, sc, m):
        m = m if isinstance(m, dict) else None
        busy = sc in self._media_busy
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        t = label(STREAM_TITLES[sc], "h3")
        t.setFixedWidth(110)
        lay.addWidget(t)
        if busy:
            text = "Saving…"
        elif m:
            text = ("Video" if m.get("kind") == "video" else "Image")
        else:
            text = "None"
        st = label(text, "muted" if m or busy else "faint")
        st.setMinimumWidth(60)
        lay.addWidget(st)
        lay.addStretch(1)
        chips = {}
        vol = SliderField(1.0, 0.0, 1.0, 0.05, percent=True, width=200)
        vol.changed.connect(lambda v, s=sc: self._debounce(
            f"media.{s}.volume", lambda: v if s in (self.pkg.get("media") or {}) else _SKIP))
        if m:
            video = m.get("kind") == "video"
            for key, title in (("loop", "Loop"), ("sound", "Sound")):
                c = _Chip(title)
                c.toggled.connect(lambda on, s=sc, k=key: self._media_opt(s, k, bool(on)))
                c.setVisible(video)
                chips[key] = c
                lay.addWidget(c)
            vol.setVisible(video)
            vol.setToolTip("Volume")
            lay.addWidget(vol)
            c = _Chip("Graphics on top")
            c.toggled.connect(lambda on, s=sc: self._media_opt(s, "graphics", bool(on)))
            chips["graphics"] = c
            lay.addWidget(c)
        else:
            vol.setVisible(False)
        b = button("Choose…", None, "image")
        b.setEnabled(not busy)
        b.clicked.connect(lambda _=False, s=sc: self._pick_media(s))
        lay.addWidget(b)
        if m:
            bc = button("Clear", "ghost", "x")
            bc.setEnabled(not busy)
            bc.clicked.connect(lambda _=False, s=sc: self.pkg.clear_media(s))
            lay.addWidget(bc)
        self._media_w[sc] = {"row": row, "chips": chips, "vol": vol, "choose": b}
        return row

    def _media_opt(self, sc, key, value):
        if sc in (self.pkg.get("media") or {}):
            self.pkg.set(f"media.{sc}.{key}", value)

    def _pick_media(self, sc):
        path, _ = QFileDialog.getOpenFileName(self, f"{STREAM_TITLES[sc]} media", os.path.expanduser("~"),
                                              "Images and videos (*.png *.jpg *.jpeg *.gif *.webp *.mp4 *.mov *.webm)")
        if not path:
            return
        try:
            too_big = os.path.getsize(path) > MEDIA_MAX
        except OSError:
            too_big = False
        if too_big:
            self.center.toast("File is too big (300 MB max)")
            return
        self._media_busy.add(sc)
        self._sync_media()
        self.pkg.set_media_file_async(sc, path)

    def _media_saved(self, sc, err):
        self._media_busy.discard(sc)
        self._sync_media(force=True)
        if err:
            self.center.toast(err)

    def _preview(self):
        if not self._ensure_server():
            self.center.toast(self.ctx.obs.error or "Local server is off")
            return
        sc = self.pkg.get("scene", "starting")
        QDesktopServices.openUrl(QUrl(f"{self.ctx.obs.base_url()}/stream/{sc}?demo=1"))

    def _connect(self):
        for p in list(self._timers):
            self._flush(p)
        self.pkg.set("obs_ws.port", self._obs_port())
        self.pkg.connect_obs()
        self._sync_status()

    def _obs_port(self) -> int:
        try:
            v = int(self.n_port.text())
        except ValueError:
            return 4455
        return v if 0 < v < 65536 else 4455

    def _disconnect(self):
        self.pkg.disconnect_obs()
        self._sync_status()

    def _setup(self):
        if not self._ensure_server():
            self.center.toast(self.ctx.obs.error or "Local server is off")
            return
        self.setup_msg.setText("Working…")
        self._setup_busy = True
        self.b_setup.setEnabled(False)
        fut = self.pkg.setup_obs(self.ctx.obs.base_url())
        if fut.done() and fut.exception() is not None:
            self._setup_done(False, str(fut.exception()))

    def _setup_done(self, ok, text):
        self._setup_busy = False
        self.setup_msg.setText(text)
        self.b_setup.setEnabled(self.pkg.obs.connected)
        if ok:
            obs_cam = self.pkg.get("camera.source", "lth") == "obs"
            self.center.toast("OBS is ready. Pick your camera in \"LTH Camera\"." if obs_cam else "OBS is ready.")

    # ---- vietinis serveris ----
    def _save_apply(self):
        self.ctx.obs.apply()
        self.ctx.save_config_soon()
        self._sync_status()

    def _enable_server(self, on):
        self.ctx.obs.cfg["enabled"] = bool(on)
        self._save_apply()

    def _server_port(self):
        v = int(self.port.value())
        if v != self.ctx.obs.port():
            self.ctx.obs.cfg["port"] = v
            self._save_apply()
            self._fill_urls()

    def _fps(self, v):
        self.ctx.obs.cfg["fps"] = int(v)
        self._save_apply()

    def _fill_urls(self):
        clear_layout(self.grid)
        obs = self.ctx.obs
        base = obs.base_url()
        rows = [("Stream", f"{base}/stream/program", "main")]
        rows += [(f"{STREAM_TITLES[sc]} only", f"{base}/stream/{sc}", "screen") for sc in STREAM_SCENES]
        rows += [(f"Whole layout · {n} · {r.width()}x{r.height()}", f"{base}/layout?screen={i}", "main")
                 for i, (n, r) in enumerate(self.ctx.screens())]
        rows += [(s.title, f"{base}/w/{s.name}", "widget") for s in WIDGETS]
        self._widget_rows = []
        self._screen_rows = []
        show_w = self.b_more.isChecked()
        show_s = self.b_screens.isChecked()
        self.b_more.setText(f"{'Hide' if show_w else 'Show'} single widgets ({len(WIDGETS)})")
        self.b_more.setIcon(icon("chevron_down" if not show_w else "chevron_right", T["muted"], 16))
        r = 0
        for title, url, kind in rows:
            e = QLineEdit(url)
            e.setReadOnly(True)
            b = button("Copy", "ghost", "copy")
            b.clicked.connect(lambda _=False, u=url, btn=b: self._copy(u, btn))
            t = label(title, "h3" if kind == "main" else None)
            self.grid.addWidget(t, r, 0)
            self.grid.addWidget(e, r, 1)
            self.grid.addWidget(b, r, 2)
            r += 1
            if url.endswith("/stream/program"):
                self.program_url = e
                self.grid.addWidget(label("Add this as one browser source, 1920x1080", "faint"), r, 1, 1, 2)
                r += 1
            if kind == "widget":
                self._widget_rows.append((t, e, b))
                for w in (t, e, b):
                    w.setVisible(show_w)
            elif kind == "screen":
                self._screen_rows.append((t, e, b))
                for w in (t, e, b):
                    w.setVisible(show_s)
        self.grid.setColumnStretch(1, 1)

    def _toggle_widget_urls(self, on):
        self.b_more.setText(f"{'Hide' if on else 'Show'} single widgets ({len(WIDGETS)})")
        self.b_more.setIcon(icon("chevron_down" if not on else "chevron_right", T["muted"], 16))
        for row in self._widget_rows:
            for w in row:
                w.setVisible(on)

    def _toggle_screen_urls(self, on):
        self.b_screens.setText(f"{'Hide' if on else 'Show'} per-screen URLs")
        self.b_screens.setIcon(icon("chevron_down" if not on else "chevron_right", T["muted"], 16))
        for row in self._screen_rows:
            for w in row:
                w.setVisible(on)

    def _copy(self, url, btn):
        QGuiApplication.clipboard().setText(url)
        btn.setText("Copied")
        QTimer.singleShot(1200, lambda: btn.setText("Copy"))

    # ---- sinchronizavimas ----
    def _pkg_changed(self, path):
        top = path.split(".")[0]
        if path == "scene":
            self._sync_scene()
        elif top == "countdown":
            self._sync_countdown()
        elif path == "theme":
            self._sync_theme()
        elif path.startswith("brand.logo") or path.startswith("brand.accent"):
            self._sync_brand_visuals()
        elif top == "media":
            self._sync_media()
        elif top == "camera":
            self._sync_camera()
        elif top == "game_frame":
            self.s_frame.set_value(self.pkg.get("game_frame", "ui"))
        elif top == "quality":
            self.s_quality.set_value(self.pkg.get("quality", "full"))
        elif top in ("brand", "bar", "streamlabs", "obs_ws") and path != "obs_ws.game_fit":  # kiti laukeliai
            self._sync_fields()
            if path == "brand":
                self._sync_brand_visuals()

    def _sync_scene(self):
        cur = self.pkg.get("scene", "starting")
        for k, b in self.scene_btns.items():
            b.setChecked(k == cur)

    def _sync_countdown(self):
        end = int(self.pkg.get("countdown.end_ms", 0) or 0)
        left = end / 1000.0 - time.time()
        if end <= 0:
            self.cd_state.setText("Off")
            self._cd_timer.stop()
        elif left <= 0:
            self.cd_state.setText("Done")
            self._cd_timer.stop()
        else:
            m, s = divmod(int(left + 0.999), 60)
            self.cd_state.setText(f"{m}:{s:02d} left · ends {time.strftime('%H:%M', time.localtime(end / 1000))}")
            if self.isVisible() and not self._cd_timer.isActive():
                self._cd_timer.start()

    def _fill_themes(self):
        themes = load_themes()
        self._themes_loaded = True
        self._themes = {t["id"]: t for t in themes}
        cur = self.pkg.get("theme")
        tiles = []
        self._tiles = {}
        for t in themes:
            tile = ThemeTile(t, t["id"] == cur)
            tile.clicked.connect(lambda k: self.pkg.set("theme", k))
            self._tiles[t["id"]] = tile
            tiles.append(tile)
        self.theme_grid.set_items(tiles)
        self.theme_grid.setVisible(bool(tiles))
        self.theme_empty.setVisible(not tiles)
        self._sync_theme()

    def _sync_theme(self):
        cur = self.pkg.get("theme")
        for k, t in self._tiles.items():
            t.set_selected(k == cur)
        info = getattr(self, "_themes", {}).get(cur)
        self.theme_name.setText(info["name"] if info else (cur or ""))

    def _sync_brand_visuals(self):
        path = self.pkg.logo_file()
        pm = QPixmap(path)
        if not pm.isNull():
            dpr = self.devicePixelRatioF()
            pm = pm.scaled(int(36 * dpr), int(28 * dpr), Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
            pm.setDevicePixelRatio(dpr)
        self.logo_img.setPixmap(pm)
        val = str(self.pkg.get("brand.logo") or "")
        sample = path == default_logo()
        if sample:
            name = "Sample logo"
        else:
            name = "Your logo" if _LOGO_RE.fullmatch(val.split("?", 1)[0]) else os.path.basename(val)
        self.logo_name.setText(self.logo_name.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, 120))
        self.logo_name.setToolTip("" if sample else path)
        self.b_logo_reset.setVisible(bool(val))
        self.c_acc.set_value(self.pkg.get("brand.accent", "") or "")
        self.c_acc2.set_value(self.pkg.get("brand.accent2", "") or "")
        self.b_cols.setVisible(bool(self.c_acc.value or self.c_acc2.value))

    def _sync_fields(self):
        """Laukeliai ir jungikliai pagal būseną (rašomas laukelis neliečiamas)."""
        self._syncing = True
        try:
            g = self.pkg.get
            for e in (self.e_title, self.e_sub, self.e_alert, self.e_token, self.e_chat, self.e_host,
                      self.e_pass):
                if not e.hasFocus():
                    e.setText(str(g(e._path, "") or ""))
            soc = list(g("brand.socials", []) or [])
            for i, e in enumerate(self.e_socials):
                if not e.hasFocus():
                    e.setText(str(soc[i]) if i < len(soc) else "")
            if not self.n_port.hasFocus():
                self.n_port.setText(str(int(g("obs_ws.port", 4455) or 4455)))
            if self.t_bar.isChecked() != bool(g("bar.show", True)):  # ką tik paspaustas - neliečiam (animacija)
                self.t_bar.set_silent(not self.t_bar.isChecked())
            self.s_pos.set_value(g("bar.pos", "bottom"))
            items = set(g("bar.items", []) or [])
            for k, c in self.chips.items():
                c.setChecked(k in items)
            for e, v in zip((self.e_tw, self.e_yt), chat_source(self.ctx.config.data), strict=True):
                if not e.hasFocus():
                    e.setText(v)
            self.s_frame.set_value(g("game_frame", "ui"))
            self.s_quality.set_value(g("quality", "full"))
            self.s_gpu.set_value("cpu" if (self.ctx.config.data.get("stream_ui") or {}).get("gpu") is False else "gpu")
        finally:
            self._syncing = False

    def _sync_all(self):
        self._sync_fields()
        self._sync_scene()
        self._sync_countdown()
        self._sync_theme()
        self._sync_brand_visuals()
        self._sync_camera()
        self._sync_media()
        self._sync_status()

    def _sync_camera(self):
        g = self.pkg.get
        src = g("camera.source", "lth") or "lth"
        self.s_src.set_value(src)
        self.t_cam.set_silent(bool(g("camera.show", True)))
        self.t_mirror.set_silent(bool(g("camera.mirror", False)))
        self.s_corner.set_value(g("camera.corner", "br"))
        self.s_size.set_value(g("camera.size", "m"))
        if not self.e_cam.hasFocus():
            self.e_cam.setText(str(g("camera.name", "") or ""))
        self._fill_cameras(force=True)
        own = src == "lth"
        self.row_dev.setVisible(own)
        self.row_mirror.setVisible(own)

    def _fill_cameras(self, force=False):
        cams = [c for c in (self.pkg.cameras or []) if c.get("id")]
        cur = str(self.pkg.get("camera.device", "") or "")
        cname = str(self.pkg.get("camera.device_name", "") or "")
        if cur and cname and not any(c["id"] == cur for c in cams):  # išsaugota kitoje naršyklėje - pagal vardą
            cur = next((c["id"] for c in cams if c["name"] == cname), cur)
        sig = (tuple((c["id"], c["name"]) for c in cams), cur)
        if sig == self._cams_sig and not force:
            return
        self._cams_sig = sig
        opts = {"": "Default camera"}
        for i, c in enumerate(cams):
            opts.setdefault(c["id"], c["name"] or f"Camera {i + 1}")
        if cur and cur not in opts:
            opts[cur] = cname or "Saved camera"
        self.c_dev.blockSignals(True)
        self.c_dev.clear()
        self.c_dev._keys = list(opts)
        for k, t in opts.items():
            self.c_dev.addItem(t, k)
        self.c_dev.setCurrentIndex(self.c_dev._keys.index(cur) if cur in opts else 0)
        self.c_dev.blockSignals(False)
        self.cam_note.setVisible(not cams)

    def _sync_status(self):
        obs = self.ctx.obs
        if obs.running():
            self.srv_pill.set(f"Port {obs.port()}", "good")
        elif obs.error and obs.cfg.get("enabled"):
            self.srv_pill.set("Port busy", "bad")
            self.srv_pill.setToolTip(obs.error)
        else:
            self.srv_pill.set("Off", "faint")
        self.sl_pill.set(*self.pkg.sl_status)
        ws = self.pkg.obs
        self.obs_pill.set(*ws.state)
        active = ws.active()
        self.b_connect.setVisible(not active)
        self.b_disconnect.setVisible(active)
        self.b_setup.setEnabled(ws.connected and not getattr(self, "_setup_busy", False))
        self._fill_cameras()
        err = self.pkg.obs_camera_error if self.pkg.get("camera.source", "lth") == "lth" else ""
        if obslaunch.supported():
            self.start_note.setText(f"OBS can't show the camera: {err.replace(' in LTH Overlays', '')}." if err else "")
            self.start_note.setVisible(bool(err))

    def showEvent(self, e):
        super().showEvent(e)
        self._sync_countdown()

    def on_show(self):
        if not self._themes_loaded:
            self._fill_themes()
        self._fill_urls()  # galėjo atsirasti valdiklių kopijų
        self._sync_all()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._cd_timer.stop()
        for p in list(self._timers):
            self._flush(p)


# ---------------------------------------------------------------- Stream skirtukas: Studio | Settings
NOTE_STUDIO = "Studio uses about 200 MB of memory while open."
NOTE_ENGINE = "Studio needs a one-time download."


class StreamPage(QWidget):
    """Stream skirtukas. Studio vaizdas kuriamas tik rodant ir sunaikinamas išėjus iš skirtuko / į Settings."""

    TITLE = "Stream"
    SUBTITLE = ""
    OWN_HEAD = True

    def __init__(self, center):
        super().__init__()
        self.center = center
        self.ctx = center.ctx
        self.view = None
        self._making = False
        self.settings = StreamSettings(center)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        head_row = self.head_row = QHBoxLayout()  # kaip Page: Settings režime stulpelis iki MAX_W, centre
        head_row.setContentsMargins(32, 24, 32, 12)
        head = self.head = QWidget()
        head_row.addWidget(head, 1)
        hv = QVBoxLayout(head)
        hv.setContentsMargins(2, 0, 0, 0)
        hv.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(16)
        t = QLabel(self.TITLE)
        t.setObjectName("PageTitle")
        row.addWidget(t)
        self.mode = Segmented({"studio": "Studio", "settings": "Settings"}, self._saved_mode())
        self.mode.setFixedWidth(220)
        self.mode.changed.connect(self.set_mode)
        row.addWidget(self.mode, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(1)
        self.obs_pill = Pill("OBS off", "faint")
        row.addWidget(self.obs_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.settings.b_start, 0, Qt.AlignmentFlag.AlignVCenter)
        self.ctx.stream.status_changed.connect(self._sync_obs)
        self._sync_obs()
        self.b_control = button("Stream Control", "primary", "broadcast", "Chat, events and screens in their own window")
        self.b_control.clicked.connect(self._open_control)
        row.addWidget(self.b_control, 0, Qt.AlignmentFlag.AlignVCenter)
        hv.addLayout(row)
        self.note = label(NOTE_STUDIO if webview.available() else NOTE_ENGINE, "faint")
        hv.addWidget(self.note)
        outer.addLayout(head_row)

        from PySide6.QtWidgets import QStackedWidget
        self.stack = QStackedWidget()
        self.studio = QWidget()
        sl = QVBoxLayout(self.studio)
        sl.setContentsMargins(32, 4, 32, 16)
        sl.setSpacing(0)
        self.fallback = Card()
        self.fallback_msg = label("", "faint", wrap=True)
        self.fallback_msg.setVisible(False)
        self.fallback.add(self.fallback_msg)
        # 0.8.0 diegimai po mažo atnaujinimo: Studio variklio (Qt WebEngine) dar nėra
        self.engine_row = QWidget()
        self.b_engine = button("Download", "primary", "download")
        self.b_engine.clicked.connect(self._get_engine)
        self.engine_msg = label("", "faint", wrap=True)
        el = QHBoxLayout(self.engine_row)
        el.setContentsMargins(0, 8, 0, 0)
        el.setSpacing(16)
        el.addWidget(_wrap(vbox_(label("Studio", "h2"), self.engine_msg)), 1)
        el.addWidget(self.b_engine, 0, Qt.AlignmentFlag.AlignVCenter)
        self.fallback.add(self.engine_row)
        self._engine_refresh()
        self.fallback.setVisible(not webview.available())
        sl.addWidget(self.fallback)
        sl.addStretch(1)
        self.stack.addWidget(self.studio)
        self.stack.addWidget(self.settings)
        outer.addWidget(self.stack, 1)
        # Settings be savo antraštės (ji čia viršuje)
        self.settings.widget().layout().setContentsMargins(32, 6, 32, 40)
        self._apply_mode(self.mode.value, show=False)

    # ---- režimas ----
    def _ui_cfg(self) -> dict:
        c = self.ctx.config.data.get("stream_ui")
        if not isinstance(c, dict):
            c = self.ctx.config.data["stream_ui"] = {}
        return c

    def _saved_mode(self) -> str:
        m = self._ui_cfg().get("view")
        if m in ("studio", "settings"):
            return m
        return "studio"

    def set_mode(self, m):
        if m not in ("studio", "settings"):
            return
        self.mode.set_value(m)
        if self._ui_cfg().get("view") != m:
            self._ui_cfg()["view"] = m
            self.ctx.save_config_soon()
        self._apply_mode(m, show=True)

    def _apply_mode(self, m, show=True):
        self.head.setMaximumWidth(16777215 if m == "studio" else self.settings.MAX_W)
        # Settings: dešinėje - slinkties juostos plotis, kad antraštė stovėtų virš kortelių
        sb = 0 if m == "studio" else self.settings.verticalScrollBar().sizeHint().width()
        self.head_row.setContentsMargins(32, 24, 32 + sb, 12)
        if m == "studio":
            self.stack.setCurrentWidget(self.studio)
            if show and self.isVisible():
                self._ensure_view()
        else:
            self._drop_view()
            self.stack.setCurrentWidget(self.settings)
            if show:
                self.settings.on_show()

    # ---- studijos vaizdas ----
    def _ensure_view(self):
        if self._making:  # kuriant pirmą WebEngine vaizdą Qt perkuria langą (hide/show) - antro nekuriam
            return
        if self.view is not None or not webview.available():
            self.fallback.setVisible(self.view is None)
            if self.view is None and not webview.available() and not self.engine_row.isVisible():
                self.fallback_msg.setText("Studio isn't available in this build.")
                self.fallback_msg.setVisible(True)
            return
        self._making = True
        try:
            self._make_view()
        finally:
            self._making = False

    def _make_view(self):
        if not self.settings._ensure_server():
            self.fallback_msg.setText(self.ctx.obs.error or "Local server is off")
            self.fallback_msg.setVisible(True)
            self.fallback.setVisible(True)
            return
        view = webview.make_view(self.studio, self.ctx.obs.studio_url(), camera=True)
        if view is None:  # WebEngine neįsikėlė
            self.fallback_msg.setText("Studio could not start. Restart LTH Overlays; if it keeps happening, "
                                      "download the full package again.")
            self.fallback_msg.setVisible(True)
            self.fallback.setVisible(True)
            return
        self.view = view
        self.fallback.setVisible(False)
        self.fallback_msg.setVisible(False)
        lay = self.studio.layout()
        lay.insertWidget(0, view, 1)
        lay.setStretch(lay.count() - 1, 0)

    def _drop_view(self, now=False):
        if self._making and not now:
            return
        v, self.view = self.view, None
        if v is not None:
            self.studio.layout().removeWidget(v)
            webview.destroy_view(v, now=now)
            self.studio.layout().setStretch(self.studio.layout().count() - 1, 1)
        self.fallback.setVisible(not webview.available())

    def release(self):
        """Programos pabaiga: WebEngine vaizdas sunaikinamas iškart."""
        self._drop_view(now=True)

    def _sync_obs(self):
        self.obs_pill.set(*obs_status(self.ctx.stream.obs))

    def _open_control(self):
        opener = getattr(self.ctx, "open_stream_control", None)
        if opener is not None:
            opener()

    # ---- Control Center ----
    def on_show(self):
        if self.mode.value == "studio":
            if self.isVisible():
                self._ensure_view()
        else:
            self.settings.on_show()

    def tick(self, snap):
        if self.mode.value == "settings":
            self.settings.tick(snap)
        elif self.engine_row.isVisible():
            self._engine_refresh()

    # ---- Studio variklis ----
    def _updater(self):
        u = getattr(self.ctx, "updater", None)
        return u if u is not None and hasattr(u, "engine_missing") else None

    def _engine_refresh(self):
        u = self._updater()
        show = u is not None and u.engine_missing()
        self.engine_row.setVisible(show)
        if not show:
            return
        st = u.engine_state
        if st == "downloading":
            self.engine_msg.setText(f"Downloading… {int(u.engine_progress * 100)}%")
        elif st == "ready":
            self.engine_msg.setText(u.ready_text())
        elif st == "error":
            self.engine_msg.setText(f"Didn't work: {u.engine_error}")
        else:
            self.engine_msg.setText("One-time download, about 100 MB. The app restarts when it's done.")
        self.b_engine.setEnabled(st not in ("downloading", "ready"))
        self.b_engine.setText("Retry" if st == "error" else "Download")

    def _get_engine(self):
        u = self._updater()
        if u is not None:
            u.download_engine()
            self._engine_refresh()

    def showEvent(self, e):
        super().showEvent(e)
        if self.mode.value == "studio":
            self._ensure_view()

    def hideEvent(self, e):
        super().hideEvent(e)
        if not e.spontaneous():  # kitas skirtukas / langas paslėptas (ne sumažintas)
            self._drop_view()
