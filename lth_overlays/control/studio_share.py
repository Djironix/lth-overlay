"""Studio eksportas ir importas (.lthstudio): langai ir „Share“ mygtukas Stream puslapio viršuje."""
from __future__ import annotations

import os
import re

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFileDialog, QMenu

from .. import studioshare as ss
from ..streampkg import UploadError
from .components import SettingRow, Toggle, button, label
from .dialogs import _buttons, _Dialog
from .style import T, icon

FILTER = f"LTH Studio (*{ss.EXT})"


class _WorkDialog(_Dialog):
    """Langas, kurio darbas vyksta fone: kol dirba, jo uždaryti negalima."""

    _finished = Signal(str)

    def __init__(self, center, title: str):
        super().__init__(center, title, 520)
        self.center = center
        self.pkg = center.ctx.stream
        self.busy = False
        self._then = None
        self._finished.connect(self._end)

    def work(self, fn, then, text: str):
        self.busy, self._then = True, then
        self.say(text)
        self.ok.setEnabled(False)
        self.cancel.setEnabled(False)
        self.thread_ = ss.in_background(fn, self._finished.emit)

    def say(self, text: str):
        self.state.setText(text)
        self.state.setVisible(bool(text))

    def _end(self, err: str):
        self.busy = False
        self.ok.setEnabled(True)
        self.cancel.setEnabled(True)
        self.say(err)
        if not err:
            self._then()

    def reject(self):
        if not self.busy:
            super().reject()


class StudioExportDialog(_WorkDialog):
    def __init__(self, center):
        super().__init__(center, "Export Studio")
        self.lay.addWidget(label("Theme, colours, texts, positions, overlays and logo in one file. "
                                 "Streamlabs links and OBS password stay out.", "muted", wrap=True))
        size = ss.media_size(self.pkg)
        self.t_media = Toggle(True)
        if size:
            self.lay.addWidget(SettingRow("Images and videos", self.t_media, ss.size_text(size)))
        self.state = label("", "muted", wrap=True)
        self.state.hide()
        self.lay.addWidget(self.state)
        self.cancel = button("Cancel", "ghost")
        self.cancel.clicked.connect(self.reject)
        self.ok = button("Save file", "primary", "download")
        self.ok.clicked.connect(self._save)
        self.lay.addLayout(_buttons(self.cancel, self.ok))

    def _save(self):
        title = re.sub(r"[^\w -]", "", str(self.pkg.get("brand.title") or "")).strip().replace(" ", "_") or "Studio"
        path, _ = QFileDialog.getSaveFileName(self, "Export Studio", title + ss.EXT, FILTER)
        if not path:
            return
        path = path if path.lower().endswith(ss.EXT) else path + ss.EXT
        snap = ss.snapshot(self.pkg, media=self.t_media.isChecked())

        def saved():
            self.center.toast(f"Saved {os.path.basename(path)} ({ss.size_text(os.path.getsize(path))})")
            self.accept()
        self.work(lambda: ss.write(path, snap), saved, "Saving…")


class StudioImportDialog(_WorkDialog):
    def __init__(self, center, path: str = ""):
        super().__init__(center, "Import Studio")
        self.file = None
        self.info = label("Choose a .lthstudio file", "muted", wrap=True)
        self.lay.addWidget(self.info)
        b_open = button("Open file…", None, "folder")
        b_open.clicked.connect(self._open)
        self.lay.addLayout(_buttons(b_open, None))
        self.t_me = Toggle(True)
        self.r_me = SettingRow("Channel name, logo, links and goal", self.t_me, "Off keeps yours")
        self.lay.addWidget(self.r_me)
        self.note = label("Replaces your Studio on all screens. Streamlabs, OBS and your camera stay as they are.",
                          "muted", wrap=True)
        self.lay.addWidget(self.note)
        self.state = label("", "muted", wrap=True)
        self.state.hide()
        self.lay.addWidget(self.state)
        self.cancel = button("Cancel", "ghost")
        self.cancel.clicked.connect(self.reject)
        self.ok = button("Import", "primary", "upload")
        self.ok.clicked.connect(self._import)
        self.lay.addLayout(_buttons(self.cancel, self.ok))
        self._show()
        if path:
            self.open(path)

    def _open(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import Studio", "", FILTER)
        if path:
            self.open(path)

    def open(self, path: str):
        self.file, err = None, ""
        try:
            self.file = ss.read(path)
        except UploadError as e:
            err = str(e)
        self.say(err)
        self._show()

    def _show(self):
        f = self.file
        self.ok.setEnabled(f is not None)
        for w in (self.r_me, self.note):
            w.setVisible(f is not None)
        if f is None:
            self.info.setText("Choose a .lthstudio file")
            return
        text = f"{os.path.basename(f.path)}\n{ss.summary(f)}"
        if f.left_out:
            text += "\nMade without its images and videos"
        self.info.setText(text)

    def _import(self):
        f, me = self.file, self.t_me.isChecked()

        def loaded():
            self.center.toast("Studio imported. Share > Undo last import brings yours back")
            self.accept()
        self.work(lambda: ss.load(self.pkg, f, me), loaded, "Importing…")


class ShareMenu(QMenu):
    """Export / Import / Undo last import."""

    _undone = Signal(str)

    def __init__(self, center, parent):
        super().__init__(parent)
        self.center = center
        self.pkg = center.ctx.stream
        self.a_export = self.addAction(icon("download", T["muted"]), "Export Studio…")
        self.a_export.triggered.connect(lambda: StudioExportDialog(center).exec())
        self.a_import = self.addAction(icon("upload", T["muted"]), "Import Studio…")
        self.a_import.triggered.connect(lambda: StudioImportDialog(center).exec())
        self.a_undo = self.addAction(icon("reset", T["muted"]), "Undo last import")
        self.a_undo.triggered.connect(self.undo)
        self.aboutToShow.connect(self._sync)
        self._undone.connect(self._end)
        self.busy = False

    def _sync(self):
        self.a_undo.setVisible(ss.can_undo(self.pkg))
        self.a_undo.setEnabled(not self.busy)

    def undo(self):
        if self.busy:
            return
        self.busy, pkg = True, self.pkg
        self.thread_ = ss.in_background(lambda: ss.load(pkg, ss.read(ss.undo_path(pkg)), undo=True), self._undone.emit)

    def _end(self, err: str):
        self.busy = False
        self.center.toast(err or "Your Studio is back")
