"""Phone view kortelė (General): įjungimas, valdikliai, QR kodas, adresas, prijungti įrenginiai."""
from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import QLabel, QWidget

from .. import phone as phone_mod
from ..qr import image
from .components import Card, Combo, FlowGrid, Pill, Segmented, SettingRow, Toggle, button, hbox, label, vbox


class PhoneCard(Card):
    def __init__(self, ctx):
        self.phone = ctx.phone
        self.ctx = ctx
        self.toggle = Toggle(bool(self.phone.cfg.get("enabled")))
        self.toggle.toggled.connect(self._enable)
        super().__init__("Phone view", "Overlays on a phone or tablet next to the wheel", right=self.toggle)
        self.panel = QWidget()
        self.lay = vbox(spacing=12)
        self.panel.setLayout(self.lay)
        self.add(self.panel)

        self.state = Pill()
        self.b_port = button("Use another port")
        self.b_port.clicked.connect(lambda: (self.phone.other_port(), self.refresh()))
        self.address = label("", "muted")
        self.b_copy = button("Copy link", None, "copy")
        self.b_copy.clicked.connect(self._copy)
        self.b_show = button("Show code", "primary", "eye")
        self.b_show.clicked.connect(lambda: self._show_code(not self.qr.isVisibleTo(self)))
        self.b_new = button("New code", "ghost", "reset", "Disconnects all devices")
        self.b_new.clicked.connect(self._new_code)
        self.lay.addLayout(hbox(self.state, self.address, self.b_port, None, self.b_new, self.b_copy, self.b_show))
        self.qr = QLabel()
        self.qr_text = label("Scan with the camera. Same Wi-Fi as this PC.", "muted")
        self.lay.addLayout(hbox(self.qr, self.qr_text, None, spacing=16))
        self.lay.addWidget(label("Windows may ask about the firewall: allow private networks.", "faint", wrap=True))
        self.lay.addWidget(label("Set the phone's auto-lock to Never while you drive.", "faint", wrap=True))

        self.net_row = QWidget()
        self.net_row.setLayout(vbox())
        self._nets = None
        self.lay.addWidget(self.net_row)
        fps = Segmented({str(f): f"{f} fps" for f in phone_mod.FPS}, str(self.phone.fps()))
        fps.changed.connect(lambda v: self._set("fps", int(v)))
        self.lay.addWidget(SettingRow("Update rate", fps, "Lower is lighter for the PC"))
        self.lay.addWidget(label("Widgets, in the order you turn them on. Narrow screens show fewer columns.", "muted",
                                 wrap=True))
        self.grid = FlowGrid(200, 10)
        self.lay.addWidget(self.grid)
        self.toggles = {}
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.refresh)
        self._show_code(False)
        self.on_show()

    # ---- būsena ----
    def on_show(self):
        """Nustatymai galėjo pasikeisti (kopijos, Reset all settings)."""
        self.toggle.set_silent(bool(self.phone.cfg.get("enabled")))
        specs = phone_mod.choices()
        if list(self.toggles) != [s.name for s in specs]:
            old, self.toggles, items = self.grid.items, {}, []
            for s in specs:
                t = Toggle()
                t.toggled.connect(lambda v, n=s.name: self._pick(n, v))
                w = QWidget()
                w.setLayout(hbox(t, label(s.title), None))
                self.toggles[s.name] = t
                items.append(w)
            self.grid.set_items(items)
            for w in old:
                w.deleteLater()
        on = self.phone.names()
        for n, t in self.toggles.items():
            t.set_silent(n in on)
        self.refresh()

    def refresh(self):
        ph = self.phone
        self.panel.setVisible(bool(ph.cfg.get("enabled")))
        base, err, n = ph.base_url(), ph.error(), ph.devices()
        if err:
            self.state.set(err, "bad")
        elif not base:
            self.state.set("No network" if ph.running() else "Starting", "warn")
        else:
            self.state.set(f"{n} device{'' if n == 1 else 's'} connected" if n else "No devices", "good" if n else "faint")
        self.b_port.setVisible(bool(err))
        self.address.setText(base)
        for b in (self.b_copy, self.b_show, self.b_new):
            b.setEnabled(bool(base))
        if not base:
            self._show_code(False)
        elif self.qr.isVisibleTo(self) and self._qr_url != ph.url():
            self._show_code(True)
        nets = {a.name: f"{a.name}  {a.ip}" for a in ph.adapters()}
        if nets != self._nets:
            self._nets = nets
            lay = self.net_row.layout()
            while lay.count():
                lay.takeAt(0).widget().deleteLater()
            if len(nets) > 1:
                cur = next((a.name for a in ph.adapters() if a.ip == ph.address()), None)
                c = Combo(nets, cur, 280)
                c.changed.connect(lambda v: self._set("adapter", v))
                lay.addWidget(SettingRow("Network", c, "The one your phone is on"))

    def _show_code(self, on: bool):
        url = self.phone.url() if on else ""
        self._qr_url = url
        if url:
            self.qr.setPixmap(QPixmap.fromImage(image(url, 260)))
        else:
            self.qr.clear()  # kodas nelieka ir paslėptame lange
        self.qr.setVisible(bool(url))
        self.qr_text.setVisible(bool(url))
        self.b_show.setText("Hide code" if url else "Show code")

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()
        self._timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._timer.stop()
        self._show_code(False)  # transliuotojams: atidarius puslapį kodas visada paslėptas

    # ---- veiksmai ----
    def _set(self, key, value):
        self.phone.cfg[key] = value
        self.phone.apply()
        self.ctx.save_config_soon()
        self.refresh()

    def _enable(self, on):
        self._show_code(False)
        self._set("enabled", bool(on))
        if on:
            QTimer.singleShot(400, self, self.refresh)

    def _pick(self, name, on):
        ws = [n for n in self.phone.names() if n != name]
        self._set("widgets", ws + [name] if on else ws)

    def _copy(self):
        QGuiApplication.clipboard().setText(self.phone.url())
        self.b_copy.setText("Copied")
        QTimer.singleShot(1500, self, lambda: self.b_copy.setText("Copy link"))

    def _new_code(self):
        self.phone.new_code()
        self.refresh()
