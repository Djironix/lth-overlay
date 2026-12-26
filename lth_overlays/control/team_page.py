"""Team puslapis: komandos ryšys (sukurti, nukopijuoti kodą, prisijungti) ir stintų planas."""
from __future__ import annotations

import re
import time

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLineEdit, QMessageBox, QStackedWidget, QVBoxLayout, QWidget

from lth_timing import stintplan as sp

from .components import (Card, Combo, NumberField, Pill, Segmented, SettingRow, Toggle, button, clear_layout, divider,
                         hbox, label)
from .pages import Page
from .style import T, icon

MASK = "LTH-" + "-".join(["••••"] * 6)


# ---------------------------------------------------------------- tekstas <-> skaičiai
def parse_hours(text: str) -> int | None:
    """„6“ = 6 h, „2:40“ = 2 h 40 min, „40 min“, „1.5“ -> sekundės. None - nesuprantama."""
    s = text.strip().lower().replace(",", ".")
    m = re.fullmatch(r"(\d{1,3}):(\d{1,2})", s)
    if m:
        return int(m[1]) * 3600 + int(m[2]) * 60
    m = re.fullmatch(r"(\d{1,4}(?:\.\d+)?)\s*(h|hours?|m|min|)", s)
    if not m:
        return None
    return int(float(m[1]) * (60 if m[2].startswith("m") else 3600))


def parse_minutes(text: str) -> int | None:
    """„58“ = 58 min, „1:05“ = 1 h 5 min -> sekundės."""
    s = text.strip().lower().replace(",", ".")
    m = re.fullmatch(r"(\d{1,2}):(\d{1,2})", s)
    if m:
        return int(m[1]) * 3600 + int(m[2]) * 60
    m = re.fullmatch(r"(\d{1,4}(?:\.\d+)?)\s*(min|m|)", s)
    return int(float(m[1]) * 60) if m else None


def parse_lap(text: str) -> float | None:
    """„1:47.4“ arba „107.4“ -> sekundės."""
    m = re.fullmatch(r"(?:(\d{1,2}):)?(\d{1,3}(?:\.\d+)?)", text.strip().replace(",", "."))
    return int(m[1] or 0) * 60 + float(m[2]) if m else None


def parse_clock(text: str, now: float) -> int | None:
    """„19:00“ -> artimiausias toks laikas (iki 6 h atgal - lenktynės jau prasidėjusios), epoch."""
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", text.strip())
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        return None
    lt = time.localtime(now)
    best = [time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + d, int(m[1]), int(m[2]), 0, 0, 0, -1)) for d in (-1, 0, 1)]
    return int(next(t for t in best if t >= now - 6 * 3600))


def fmt_hm(s: float) -> str:
    m = int(round(s / 60))
    return f"{m // 60}:{m % 60:02d}"


def fmt_lap(s: float) -> str:
    return f"{int(s // 60)}:{s % 60:04.1f}" if s >= 60 else f"{s:.1f}"


def fmt_num(v: float, k: int = 1) -> str:
    s = f"{v:.{k}f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


def set_role(lb, role: str):
    if lb.property("role") != role:
        lb.setProperty("role", role)
        lb.style().unpolish(lb)
        lb.style().polish(lb)


class Edit(QLineEdit):
    """Laukelis: pakeitimas perduodamas išėjus iš lauko ar paspaudus Enter. Tuščias - automatinė reikšmė
    (rodoma pilkai kaip placeholder)."""

    def __init__(self, on_done, width: int = 84, placeholder: str = "", tip: str = ""):
        super().__init__()
        self._done = on_done
        self.setMaxLength(64)
        if width:
            self.setFixedWidth(width)
        self.setPlaceholderText(placeholder)
        self.setToolTip(tip)
        self.editingFinished.connect(self._finish)

    def _finish(self):
        if self.isModified():
            self.setModified(False)
            self._done(self.text().strip())

    @property
    def busy(self) -> bool:
        return self.hasFocus() and self.isModified()

    def show_value(self, text: str, auto: str = ""):
        """Nekeičia, kol žmogus rašo."""
        if self.busy:
            return
        if self.text() != text:
            self.setText(text)
        if self.placeholderText() != auto:
            self.setPlaceholderText(auto)


def _field(title: str, w: QWidget) -> QVBoxLayout:
    w.setFixedHeight(34)  # vienodo aukščio, kad užrašai būtų vienoje eilutėje
    col = QVBoxLayout()
    col.setSpacing(4)
    col.addWidget(label(title, "faint"))
    col.addWidget(w)
    return col


def _icon_button(name: str, tip: str, fn) -> QWidget:
    b = button("", "ghost", None, tip)
    b.setIcon(icon(name, T["muted"], 16))
    b.setFixedSize(30, 30)
    b.setStyleSheet("padding: 0;")
    b.clicked.connect(lambda _=False: fn())
    return b


# ---------------------------------------------------------------- viena plano eilutė
class StintRow:
    """Lentelės eilutės laukai. Kuriami kartą ir naudojami iš naujo (24 h plane ~30 eilučių)."""

    def __init__(self, page, i: int, grid: QGridLayout):
        self.i = i
        self.n = label(str(i + 1), "h3")
        self.n.setFixedWidth(24)
        self.driver = Combo({}, width=210)
        self.driver.currentIndexChanged.connect(lambda k: page.edit(lambda p: page.set_stint(p, i, 0, k)) if k >= 0
                                                else None)
        self.laps = Edit(lambda t: page.stint_laps(i, t), 64, tip="Empty = automatic")
        self.time = Edit(lambda t: page.stint_time(i, t), 70, tip="Minutes or h:mm")
        self.fuel = Edit(lambda t: page.stint_fuel(i, t), 70, tip="Litres added before this stint")
        self.when = label("")
        self.range = label("", "muted")
        self.state = label("", "faint")
        self.down = _icon_button("chevron_down", "Move down", lambda: page.edit(lambda p: sp.move_stint(p, i, 1)))
        self.rm = _icon_button("trash", "Remove", lambda: page.edit(lambda p: page.drop_stint(p, i)))
        self.widgets = (self.n, self.driver, self.laps, self.time, self.fuel, self.when, self.range, self.state,
                        self.down, self.rm)
        for c, w in enumerate(self.widgets):
            grid.addWidget(w, i + 1, c)

    def show(self, on: bool):
        for w in self.widgets:
            w.setVisible(on)

    def fill(self, plan: sp.Plan, r: sp.Row | None, epoch: float):
        d, hand, fuel = plan.stints[self.i]
        if [self.driver.itemText(k) for k in range(self.driver.count())] != plan.drivers:
            self.driver.blockSignals(True)
            self.driver.clear()
            self.driver.addItems(plan.drivers)
            self.driver._keys = [str(k) for k in range(len(plan.drivers))]
            self.driver.blockSignals(False)
        d = r.driver if r is not None and r.state in ("done", "now") and r.driver >= 0 else d
        if self.driver.currentIndex() != d:
            self.driver.blockSignals(True)
            self.driver.setCurrentIndex(d)
            self.driver.blockSignals(False)
        laps, dur = (str(r.laps), fmt_hm(r.duration)) if r is not None else ("–", "–")
        self.laps.show_value(str(hand) if hand else "", laps)
        self.time.show_value(dur if hand and r is not None else "", dur)
        state = r.state if r is not None else ""
        past = state in ("done", "now")
        self.fuel.show_value(fmt_num(fuel) if fuel >= 0 else "",
                             fmt_num(r.fuel_in, 0) if r is not None and state != "done" else "–")
        for w in (self.driver, self.fuel):
            w.setEnabled(not past)
        for w in (self.down, self.rm):
            w.setVisible(not past)
        self.laps.setEnabled(state != "done")
        self.time.setEnabled(state != "done" and plan.lap_s > 0)
        if r is None:
            self.when.setText("–")
            self.range.setText("")
            self.state.setText("After the finish" if plan.stints and self.i else "")
        else:
            a, b = r.start_t, r.end_t
            if plan.lap_s <= 0 and not past:
                self.when.setText("–")
            elif epoch:
                self.when.setText(" - ".join(time.strftime("%H:%M", time.localtime(epoch + x)) for x in (a, b)))
            else:
                self.when.setText(f"{fmt_hm(a)} - {fmt_hm(b)}")
            self.range.setText(f"{r.start_lap + 1} - {r.end_lap}" if r.end_lap > r.start_lap else "–")
            self.state.setText({"done": "Done", "now": "Now", "next": "Next"}.get(state, ""))
        for w in (self.n, self.state):
            w.setStyleSheet(f"color: {T['accent']};" if state == "now" else "")
        set_role(self.when, "faint" if state == "done" or r is None else "")


class DriverRow(QWidget):
    def __init__(self, page, i: int):
        super().__init__()
        self.i = i
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.num = label(f"{i + 1}", "h3")
        self.num.setFixedWidth(20)
        self.name = Edit(lambda t: page.edit(lambda p: page.rename_driver(p, i, t)), 190)
        self.name.setMaxLength(sp.NAME_LEN)
        self.down = _icon_button("chevron_down", "Move down", lambda: page.edit(lambda p: sp.move_driver(p, i, 1)))
        self.rm = _icon_button("x", "Remove", lambda: page.edit(lambda p: sp.remove_driver(p, i)))
        self.total = label("", "muted")
        for w in (self.num, self.name, self.down, self.rm):
            lay.addWidget(w)
        lay.addSpacing(8)
        lay.addWidget(self.total)
        lay.addStretch(1)


# ---------------------------------------------------------------- puslapis
class TeamPage(Page):
    TITLE = "Team"
    SUBTITLE = ""

    def __init__(self, center):
        super().__init__(center)
        self.hub = self.ctx.team
        self._rows, self._drivers = [], []
        self._shown = None  # kuris planas parodytas laukeliuose
        self._members_key = None
        self._loading = False
        self._show_code = False
        self._link_card()
        self._plan_card()
        self.content.addStretch(1)
        self.reload()

    # ------------------------------------------------------------ ryšys
    def _link_card(self):
        self.pill = Pill("Off", "faint")
        self.t_on = Toggle(False)
        self.t_on.toggled.connect(self._toggled)
        card = Card("Team link", right=hbox(self.pill, self.t_on, spacing=12))
        self.stack = QStackedWidget()
        # be komandos: sukurti arba prisijungti
        new = QWidget()
        h = QHBoxLayout(new)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        self.b_create = button("Create team", "primary", "plus")
        self.b_create.clicked.connect(self._create)
        self.e_join = QLineEdit()
        self.e_join.setPlaceholderText("Team code")
        self.e_join.setMaxLength(200)
        self.e_join.setMinimumWidth(320)
        self.e_join.returnPressed.connect(self._join)
        self.b_join = button("Join team")
        self.b_join.clicked.connect(self._join)
        self.join_err = label("")
        self.join_err.setStyleSheet(f"color: {T['bad']};")
        for w in (self.b_create, label("or", "faint"), self.e_join, self.b_join, self.join_err):
            h.addWidget(w)
        h.addStretch(1)
        # komandoje: kodas (paslėptas - per transliaciją jo neturi matyti žiūrovai)
        have = QWidget()
        h = QHBoxLayout(have)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        self.l_code = label(MASK, "mono")
        self.b_copy = button("Copy code", "primary", "copy")
        self.b_copy.clicked.connect(self._copy)
        self.b_show = button("Show", "ghost", "eye")
        self.b_show.clicked.connect(self._toggle_code)
        self.b_leave = button("Leave team", "danger")
        self.b_leave.clicked.connect(self._leave)
        for w in (self.l_code, self.b_copy, self.b_show):
            h.addWidget(w)
        h.addStretch(1)
        h.addWidget(self.b_leave)
        self.stack.addWidget(new)
        self.stack.addWidget(have)
        self.stack.setFixedHeight(40)
        card.add(self.stack)
        self.members = QGridLayout()
        self.members.setHorizontalSpacing(18)
        self.members.setVerticalSpacing(6)
        card.add(self.members)
        card.add(divider())
        self.e_name = Edit(self._name, 220)
        self.e_name.setMaxLength(sp.NAME_LEN)
        card.add(SettingRow("Your name", self.e_name))
        self.t_fuel = self._widget_toggle("team_fuel")
        self.t_plan = self._widget_toggle("stint_plan")
        card.add(SettingRow("Team fuel widget", self.t_fuel))
        card.add(SettingRow("Stint plan widget", self.t_plan))
        self.b_adv = button("Advanced", "ghost", "chevron_down")
        self.b_adv.setCheckable(True)
        self.b_adv.toggled.connect(lambda on: self.adv.setVisible(on))
        card.add(hbox(label("Fuel data goes through a public relay, encrypted. Only people with the code can read it.",
                            "faint"), None, self.b_adv))
        self.adv = QWidget()
        v = QVBoxLayout(self.adv)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        own = self.hub.cfg["own"]
        self.t_own = Toggle(bool(own.get("on")))
        self.t_own.toggled.connect(lambda on: self._own(on=bool(on)))
        v.addWidget(SettingRow("Own MQTT broker", self.t_own, "Secure WebSocket (wss). Everyone in the team needs the "
                                                             "same broker"))
        self.own_fields = {}
        row = QHBoxLayout()
        row.setSpacing(12)
        for key, title, width, ph in (("host", "Host", 240, "mqtt.example.com"), ("port", "Port", 80, "8884"),
                                      ("path", "Path", 110, "/mqtt"), ("user", "User", 150, ""),
                                      ("password", "Password", 150, "")):
            e = Edit(lambda t, k=key: self._own(**{k: t}), width, ph)
            e.setMaxLength(200)
            if key == "password":
                e.setEchoMode(QLineEdit.EchoMode.Password)
            e.setText(str(own.get(key) or ""))
            self.own_fields[key] = e
            row.addLayout(_field(title, e))
        row.addStretch(1)
        v.addLayout(row)
        self.adv.setVisible(False)
        card.add(self.adv)
        self.content.addWidget(card)

    def _widget_toggle(self, name):
        t = Toggle(False)
        t.toggled.connect(lambda on, n=name: self.ctx.set_widget_visible(n, bool(on)))
        return t

    def _toggled(self, on):
        if on and not self.hub.code:
            self.t_on.set_silent(False)
            self.e_join.setFocus()
            return
        self.hub.set_on(on)
        self._refresh_link()

    def _create(self):
        self.hub.create()
        self._copy()
        self._refresh_link()

    def _join(self):
        try:
            self.hub.join(self.e_join.text())
        except ValueError as e:
            self.join_err.setText(str(e))
            return
        self.e_join.clear()
        self.join_err.setText("")
        self._refresh_link()

    def _copy(self):
        QGuiApplication.clipboard().setText(self.hub.code)
        self.center.toast("Team code copied")

    def _toggle_code(self):
        self._show_code = not self._show_code
        self._refresh_link()

    def _leave(self):
        if QMessageBox.question(self, "Leave team", "Leave this team? You need the code to join again.") \
                != QMessageBox.StandardButton.Yes:
            return
        self._show_code = False
        self.hub.leave()
        self._refresh_link()

    def _name(self, text):
        self.hub.set_name(text)
        self._refresh_link()

    def _own(self, **kw):
        self.hub.set_own(**kw)
        self._refresh_link()

    def _refresh_link(self):
        hub, st = self.hub, self.hub.state
        code = hub.code
        self.stack.setCurrentIndex(1 if code else 0)
        self.l_code.setText(code if self._show_code and code else MASK)
        self.b_show.setText("Hide" if self._show_code else "Show")
        on = bool(hub.cfg["on"] and code)
        self.t_on.set_silent(on)
        if on and not st.on:
            self.pill.set("Broker address missing", "warn")
        elif not on:
            self.pill.set("Off", "faint")
        else:
            self.pill.set(st.status, "good" if st.online else "warn")
        self.e_name.show_value(hub.cfg["name"], hub.name)
        for name, t in (("team_fuel", self.t_fuel), ("stint_plan", self.t_plan)):
            v = bool(self.ctx.config.widget(name).get("visible"))
            if t.isChecked() != v:
                t.set_silent(v)
        rows = self._member_rows(st) if on and st.on else ()
        if rows != self._members_key:
            self._members_key = rows
            clear_layout(self.members)
            for r, (name, what, seen, fresh) in enumerate(rows):
                self.members.addWidget(label(name, "h3" if fresh else "faint"), r, 0)
                self.members.addWidget(label(what, "muted" if fresh else "faint"), r, 1)
                self.members.addWidget(label(seen, "faint"), r, 2)
            self.members.setColumnStretch(1, 1)

    def _member_rows(self, st) -> tuple:
        hub = self.hub
        out = [(f"{hub.name} (you)", "In the car" if hub.driving else "Not in car", "", True)]
        for m in st.members:
            if not m.same:
                what = "Other session" + (f": {m.track}" if m.track else "")
            elif m.driving:
                what = f"In the car, {m.car['fuel']:.1f} l" + (f", {m.car['left']:.1f} laps left" if m.car["left"]
                                                               else "")
            else:
                what = "Not in car"
            age = m.car_age if m.driving else m.age
            out.append((m.name, what, f"{int(age) // 10 * 10} s ago" if m.stale else "Online", not m.stale))
        if len(out) == 1:
            out.append(("", "No teammates online yet. Send them the code", "", False))
        return tuple(out)

    # ------------------------------------------------------------ planas
    def _plan_card(self):
        self.l_by = label("", "faint")
        card = Card("Stint plan", right=self.l_by)
        self.s_mode = Segmented({"time": "Time", "laps": "Laps"}, compact=True)
        self.s_mode.changed.connect(lambda v: self.edit(lambda p: setattr(p, "mode", v)))
        self.e_len = Edit(self._set_len, 80)
        self.e_start = Edit(self._set_start, 80, "19:00", "Race start, your clock")
        self.e_lap = Edit(self._parsed("lap_s", parse_lap), 80, "1:47.5")
        self.n_pit = NumberField(60, 0, 3600, 0, " s", 80)
        self.n_pit.setToolTip("Time lost per stop, with the pit lane")
        self.n_fpl = NumberField(0, 0, 500, 2, " l", 80)
        self.n_tank = NumberField(0, 0, 2000, 1, " l", 80)
        self.n_tank.setToolTip("Most fuel you can have in this race")
        self.n_margin = NumberField(0.5, 0, 10, 1, " laps", 80)
        self.s_by = Segmented(sp.BY, compact=True)
        self.s_by.changed.connect(lambda v: self.edit(lambda p: setattr(p, "stint_by", v)))
        self.n_stint = NumberField(0, 0, sp.MAX_LAPS, 0, "", 80)
        self.n_stint.valueChanged.connect(self._set_stint_len)
        self.n_min = NumberField(0, 0, 10080, 0, " min", 90)
        self.n_max = NumberField(0, 0, 10080, 0, " min", 90)
        for w, key, kind in ((self.n_pit, "pit_s", int), (self.n_fpl, "fpl", float), (self.n_tank, "tank", float),
                             (self.n_margin, "margin", float), (self.n_min, "min_drive", int),
                             (self.n_max, "max_drive", int)):
            w.valueChanged.connect(lambda v, k=key, f=kind: self.edit(lambda p: setattr(p, k, f(v))))
        for w in (self.n_fpl, self.n_tank, self.n_min, self.n_max):
            w.setSpecialValueText("–")
        self.t_fair = Toggle(True)
        self.t_fair.toggled.connect(lambda v: self.edit(lambda p: setattr(p, "fair", bool(v))))
        self.f_stint = QWidget()
        h = QHBoxLayout(self.f_stint)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        self.s_by.setFixedHeight(34)
        self.n_stint.setFixedHeight(34)
        h.addWidget(self.s_by)
        h.addWidget(self.n_stint)
        fair = QWidget()
        fh = QHBoxLayout(fair)
        fh.setContentsMargins(0, 0, 0, 0)
        fh.addWidget(self.t_fair)
        fh.addStretch(1)
        fair.setToolTip("iRacing rule: every driver does at least a quarter of an equal share of the laps")
        r1, r2 = QHBoxLayout(), QHBoxLayout()
        for lay, items in ((r1, (("Race", self.s_mode), ("Length", self.e_len), ("Start", self.e_start),
                                 ("Lap time", self.e_lap), ("Fuel per lap", self.n_fpl), ("Tank", self.n_tank),
                                 ("Safety margin", self.n_margin), ("Pit stop", self.n_pit))),
                           (r2, (("Stint length", self.f_stint), ("Min per driver", self.n_min),
                                 ("Max per driver", self.n_max), ("Fair share", fair)))):
            lay.setSpacing(16)
            for title, w in items:
                lay.addLayout(_field(title, w))
            lay.addStretch(1)
            card.add(lay)
        card.add(divider())
        card.add(label("Drivers", "h3"))
        self.drivers_box = QVBoxLayout()
        self.drivers_box.setSpacing(6)
        card.add(self.drivers_box)
        self.b_driver = button("Add driver", None, "plus")
        self.b_driver.clicked.connect(lambda: self.edit(self._add_driver))
        card.add(hbox(self.b_driver, None))
        card.add(divider())
        self.b_fill = button("Fill from race data", "primary", "download")
        self.b_fill.setToolTip("Race length, lap time, fuel and drivers")
        self.b_fill.clicked.connect(self._fill)
        self.b_make = button("Make stints", None, "reset")
        self.b_make.setToolTip("Plan the whole race again, drivers in order")
        self.b_make.clicked.connect(self._make)
        self.b_add = button("Add stint", None, "plus")
        self.b_add.clicked.connect(lambda: self.edit(sp.add_stint))
        self.b_clear = button("Clear", "danger")
        self.b_clear.clicked.connect(self._clear)
        card.add(hbox(self.b_fill, self.b_make, self.b_add, None, self.b_clear))
        self.l_now = label("", "h2")
        card.add(self.l_now)
        self.l_sum = label("", "muted", wrap=True)
        card.add(self.l_sum)
        self.l_warn = label("", wrap=True)
        self.l_warn.setStyleSheet(f"color: {T['warn']};")
        card.add(self.l_warn)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(6)
        self.heads = [label(t, "faint") for t in ("#", "Driver", "Laps", "Time", "Fuel in", "Start - end", "Race laps",
                                                  "", "", "")]
        for c, w in enumerate(self.heads):
            self.grid.addWidget(w, 0, c)
        self.grid.setColumnStretch(7, 1)
        card.add(self.grid)
        self.content.addWidget(card)

    # ---- pakeitimai ----
    def edit(self, fn):
        """Bet koks plano pakeitimas: kopija -> fn -> nauja versija komandai."""
        if self._loading:
            return
        p = self.hub.plan.copy()
        fn(p)
        p = sp.clean_plan(p.to_dict())
        if p.to_dict() != self.hub.plan.to_dict():
            self.hub.edit_plan(p)
        self.reload()

    def _parsed(self, key, parse):
        def done(text):
            v = parse(text) if text else 0
            if v is not None:
                self.edit(lambda p: setattr(p, key, v))
            else:
                self.reload()
        return done

    def _set_len(self, text):
        if self.hub.plan.mode == "laps":
            self.edit(lambda p: setattr(p, "length_laps", int(text) if text.isdecimal() else 0 if not text
                                        else p.length_laps))
        else:
            self._parsed("length_s", parse_hours)(text)

    def _set_start(self, text):
        self._parsed("start", lambda t: parse_clock(t, time.time()))(text)

    def _set_stint_len(self, v):
        key = "stint_min" if self.hub.plan.stint_by == "time" else "stint_laps"
        self.edit(lambda p: setattr(p, key, int(v)))

    @staticmethod
    def set_stint(p, i, k, v):
        if i < len(p.stints):
            p.stints[i][k] = v

    @staticmethod
    def drop_stint(p, i):
        if i < len(p.stints):
            del p.stints[i]

    @staticmethod
    def rename_driver(p, i, text):
        name = sp.clean_text(text)
        if name and i < len(p.drivers):
            p.drivers[i] = name

    def stint_laps(self, i, text):
        v = 0 if not text else int(text) if text.isdecimal() else None
        self.edit(lambda p: self.set_stint(p, i, 1, v) if v is not None else None)

    def stint_time(self, i, text):
        s = 0 if not text else parse_minutes(text)
        lap = self.hub.plan.lap_s
        self.edit(lambda p: self.set_stint(p, i, 1, max(1, round(s / lap)) if s else 0)
                  if s is not None and lap > 0 else None)

    def stint_fuel(self, i, text):
        try:
            v = float(text.replace(",", ".")) if text else -1.0
        except ValueError:
            return self.reload()
        self.edit(lambda p: self.set_stint(p, i, 2, v))

    def _add_driver(self, p):
        free = next((n for n in self.hub.team_names() if sp.find_driver(p.drivers, n) < 0), None)
        p.drivers.append(free or f"Driver {len(p.drivers) + 1}")

    def _fill(self):
        need = self.hub.fill_plan(self.ctx.engine.latest)
        if need:
            self.center.toast("Still missing: " + ", ".join(need))
        self.reload()

    def _make(self):
        self.edit(sp.fill)

    def _clear(self):
        if QMessageBox.question(self, "Clear plan", "Clear the stint plan for the whole team?") \
                == QMessageBox.StandardButton.Yes:
            self.edit(self._empty)

    @staticmethod
    def _empty(p):
        for k, v in sp.Plan().to_dict().items():
            if k not in ("ver", "uid", "by"):
                setattr(p, k, v)

    # ---- rodymas ----
    def reload(self):
        """Laukeliai iš plano (savo ar komandos draugo pakeisto)."""
        p = self._shown = self.hub.plan
        self._loading = True
        try:
            self.s_mode.set_value(p.mode)
            if p.mode == "laps":
                self.e_len.show_value(str(p.length_laps or ""), "laps")
            else:
                self.e_len.show_value(fmt_hm(p.length_s) if p.length_s else "", "6:00")
            self.e_start.show_value(time.strftime("%H:%M", time.localtime(p.start)) if p.start else "", "19:00")
            self.e_lap.show_value(fmt_lap(p.lap_s) if p.lap_s else "", "1:47.5")
            self.s_by.set_value(p.stint_by)
            self.n_stint.setVisible(p.stint_by != "fuel")
            self.n_stint.setSuffix(" min" if p.stint_by == "time" else " laps")
            for w, v in ((self.n_pit, p.pit_s), (self.n_fpl, p.fpl), (self.n_tank, p.tank), (self.n_margin, p.margin),
                         (self.n_stint, p.stint_min if p.stint_by == "time" else p.stint_laps),
                         (self.n_min, p.min_drive), (self.n_max, p.max_drive)):
                if not (w.hasFocus() and w.lineEdit().isModified()):
                    w.set_silent(v)
            self.t_fair.set_silent(p.fair)
            while len(self._drivers) < len(p.drivers):
                d = DriverRow(self, len(self._drivers))
                self._drivers.append(d)
                self.drivers_box.addWidget(d)
            for d in self._drivers:
                d.setVisible(d.i < len(p.drivers))
                if d.i < len(p.drivers):
                    d.name.show_value(p.drivers[d.i])
                    d.down.setEnabled(d.i < len(p.drivers) - 1)
            self.b_driver.setEnabled(len(p.drivers) < sp.MAX_DRIVERS)
            self.b_add.setEnabled(bool(p.drivers) and len(p.stints) < sp.MAX_STINTS)
            self.b_make.setEnabled(not sp.needs(p))
            self.l_by.setText(f"Last change: {p.by}" if p.by and not p.empty else "")
        finally:
            self._loading = False
        self._refresh_plan()

    def _refresh_plan(self):
        """Lentelė, suvestinė ir „kada keistis“ (lenktynėse - kas sekundę)."""
        hub, p = self.hub, self.hub.plan
        lv = hub.live()
        res = lv.result if lv is not None else sp.compute(p)
        epoch = hub.start_epoch()
        by_n = {r.n - 1: r for r in res.rows}
        self._loading = True
        try:
            while len(self._rows) < len(p.stints):
                self._rows.append(StintRow(self, len(self._rows), self.grid))
            for r in self._rows:
                on = r.i < len(p.stints)
                if r.n.isHidden() == on:
                    r.show(on)
                if on:
                    r.fill(p, by_n.get(r.i), epoch)
        finally:
            self._loading = False
        for w in self.heads:
            w.setVisible(bool(p.stints))
        from ..widgets.team import countdown
        self.l_now.setText(countdown(lv)[0] + (f"  ·  Next: {lv.next_name}" if lv.next_name else "")
                           if lv is not None and lv.index >= 0 else "")
        self.l_now.setVisible(bool(self.l_now.text()))
        for d in self._drivers[:len(p.drivers)]:
            laps, secs = res.totals.get(d.i, (0, 0.0))
            d.total.setText(f"{laps} laps" + (f", {sp._mins(secs)}" if secs else "") if laps else "")
        need = sp.needs(p)
        if res.rows:
            stops = len(res.rows) - 1
            txt = f"{res.end_lap} laps, {sp._plural(stops, 'stop')}" + (f", {sp._mins(res.end_t)}" if p.lap_s else "")
        else:
            txt = "Missing: " + ", ".join(need) if need and not p.empty else "" if p.stints or need == [] else \
                "Fill from race data or type it in"
        self.l_sum.setText(txt)
        self.l_warn.setText("\n".join(res.warnings[:6]))
        self.l_warn.setVisible(bool(res.warnings))

    def on_show(self):
        self._show_code = False
        own = self.hub.cfg["own"]
        self.t_own.set_silent(bool(own.get("on")))
        for k, e in self.own_fields.items():
            e.show_value(str(own.get(k) or ""), e.placeholderText())
        self._refresh_link()
        self.reload()

    def tick(self, snap):
        if not self.isVisible():
            return
        self._refresh_link()
        if self.hub.plan is not self._shown:
            self.reload()
        elif self.hub.now is not None:
            self._refresh_plan()


__all__ = ["TeamPage"]
