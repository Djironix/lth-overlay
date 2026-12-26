"""Komandos valdikliai: Team fuel (kas vairuoja ir kiek kuro) ir Stint plan (kas kitas ir kada)."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter

from ..team import demo_state
from .car import L_TO_GAL
from .panel import PanelWidget, fmt_clock, fmt_time


class _TeamPanel(PanelWidget):
    def _hub(self):
        return getattr(self.ctx, "team", None)

    def _preview(self) -> bool:
        """Pavyzdiniai duomenys: Control Center peržiūra arba OBS pavyzdys."""
        return (self.preview_mode and not self.obs_mode) or self.obs_demo

    def fit(self, p: QPainter, rect: QRectF, text: str, font: str = "base", align: str = "l"):
        self.draw_text(p, rect, self.elide(text, rect.width(), font), font, align)

    def pair(self, p: QPainter, y: float, label: str, value: str, color: str = "text") -> float:
        """Eilutė „pavadinimas ... reikšmė“: reikšmė svarbesnė - siaurame lange trumpinamas pavadinimas."""
        lh = self.lh()
        x0 = self.pad() * 1.4 + self.shape_inset()
        w = self.width() - 2 * x0
        if self.text_width(value) + self.text_width(label, "small") + self.pad() > w:  # siaura: be skliaustų
            value = value.partition("   (")[0]
        value = self.elide(value, w)
        vw = self.text_width(value)
        p.setPen(self.pal.dim)
        self.fit(p, QRectF(x0, y, max(0.0, w - vw - self.pad()), lh), label, "small")
        p.setPen(getattr(self.pal, color))
        self.draw_text(p, QRectF(x0, y, w, lh), value, "base", "r")
        return y + lh


# ---------------------------------------------------------------- Team fuel
class TeamFuelWidget(_TeamPanel):
    NAME = "team_fuel"
    TITLE = "Team fuel"
    MIN_WIDTH = 200

    def content_key(self, snap):
        hub = self._hub()
        demo = self._preview() or hub is None
        state = demo_state() if demo else hub.state
        me = None
        if not demo and hub.driving:
            me = hub._car(snap) if snap.player is not None else None
        drv = next((m for m in state.members if m.driving), None)
        if me is None and drv is None and self.editing:
            state = demo_state()
            drv = state.members[0]
        n = len(state.members)
        right, note, name, dim, car = f"{n} online" if n else "", "", "", False, None
        if me is not None:
            name, car = hub.name, me
        elif drv is not None:
            name, dim = drv.name, drv.stale
            if drv.same:
                car = drv.car
                right = "live" if drv.car_age < 6 else f"{int(drv.car_age)} s ago"
            else:
                note = "Other session" + (f": {drv.track}" if drv.track else "")
        elif not state.on:
            note = "Team link is off"
        elif not state.online:
            note = state.status
        else:
            note = "Not in car" if n else "No teammates online"
            name = ", ".join(m.name for m in state.members[:4])
        fuel = self._fuel(car) if car else None
        self._view = (name, note, right, dim, fuel, bool(car and car["pit"]))
        return (self._view, self.width())

    def _fuel(self, c):
        gal = self.cfg.get("unit", "l") == "gal"
        k, u = (L_TO_GAL, " gal") if gal else (1.0, " l")
        on = self.cfg.get("rows") or {}
        fuel, fpl, race = c["fuel"], c["fpl"], c["race"]
        rows = []
        if fpl:
            rows.append(("laps", "Laps of fuel", f"{fuel / fpl:.1f}", "text"))
            rows.append(("per_lap", "Per lap", f"{fpl * k:.2f}{u}", "text"))
            if race is not None:
                fin = race * fpl
                add = fin + float(self.cfg.get("margin", 0.5) or 0.0) * fpl - fuel
                rows.append(("finish", "To finish", f"{fin * k:.1f}{u}   ({race:.1f} laps)", "text"))
                rows.append(("add", "Add at stop", "Enough to finish", "good") if add <= 0 else
                            ("add", "Add at stop", f"+{add * k:.1f}{u}" + self._stops(add, c["tank"]), "yellow"))
        else:
            rows.append(("per_lap", "Per lap", "measuring", "dim"))
        if c["add"] is not None:
            tyres = bin(c["tyres"] or 0).count("1")
            rows.append(("pit_menu", "Pit menu", (f"+{c['add'] * k:.0f}{u}" if c["add"] else "no fuel")
                         + (f", {tyres} tyre{'s' if tyres > 1 else ''}" if tyres else ""), "text"))
        if c["last"]:
            rows.append(("last", "Last lap", fmt_time(c["last"]), "text"))
        if c["stint_s"] is not None:
            m = int(c["stint_s"]) // 60  # minutėmis: kas sekundę perpiešti nėra ko
            rows.append(("stint", "Stint", (f"{m // 60} h {m % 60:02d} min" if m >= 60 else f"{m} min")
                         + f"   ({c['stint_laps'] or 0} laps)", "text"))
        if c["inc"] is not None:
            rows.append(("inc", "Incidents", f"{c['inc']}x / {c['tinc'] or 0}x", "text"))
        pct = min(1.0, fuel / c["tank"]) if c["tank"] else None
        return f"{fuel * k:.1f}{u}", None if pct is None else round(pct, 3), \
            tuple(r[1:] for r in rows if on.get(r[0], True))

    @staticmethod
    def _stops(add, tank) -> str:
        return f"   ({math.ceil(add / tank)} stops)" if tank and add > tank else ""

    def desired_height(self) -> int:
        if self._view is None:
            return self.body_height(2)
        name, note, _, _, fuel, _ = self._view
        return self.body_height((1.15 if name else 0) + (1 if note else 0) + (1.4 + len(fuel[2]) if fuel else 0))

    def paint_content(self, p: QPainter):
        if self._view is None:
            return
        name, note, right, dim, fuel, pit = self._view
        y = self.card(p, "TEAM FUEL", right)
        x0 = self.pad() * 1.4 + self.shape_inset()
        w = self.width() - 2 * x0
        lh = self.lh()
        if name:
            nw = w
            if pit:
                cw = self.text_width("PIT", "tiny") + self.pad() * 1.4
                self.chip(p, QRectF(x0 + w - cw, y + lh * 0.16, cw, lh * 0.74), "PIT", self.pal.yellow, self.pal.ink)
                nw -= cw + self.pad()
            p.setPen(self.pal.dim if dim or not fuel else self.pal.text)
            self.fit(p, QRectF(x0, y, nw, lh), name, "bold")
            y += lh * 1.15
        if note:
            p.setPen(self.pal.dim)
            self.fit(p, QRectF(x0, y, w, lh), note, "small")
            y += lh
        if not fuel:
            return
        level, pct, rows = fuel
        p.setPen(self.pal.dim if dim else self.pal.text)
        self.draw_text(p, QRectF(x0, y, w * 0.5, lh * 1.2), level, "mid")
        if pct is not None:
            col = self.pal.dim if dim else self.pal.bad if pct < 0.1 else self.pal.yellow if pct < 0.25 else \
                self.pal.good
            self.bar(p, QRectF(x0 + w * 0.5, y + lh * 0.45, w * 0.5, lh * 0.3), pct, col)
        y += lh * 1.4
        for label, value, col in rows:
            y = self.pair(p, y, label, value, "dim" if dim else col)


# ---------------------------------------------------------------- Stint plan
def _demo_plan():
    """Peržiūra: vienas skaičiavimas visiems."""
    global _DEMO
    if _DEMO is None:
        from lth_timing.stintplan import demo_live, demo_plan
        p = demo_plan()
        _DEMO = (p, demo_live(p))
    return _DEMO


_DEMO = None


def countdown(live) -> tuple:
    """(tekstas, spalva) - kada keistis. Naudoja ir Team puslapis."""
    if live.swap_laps is None:
        return "To the finish", "good"
    word = "Stop" if live.same_driver or not live.next_name else "Swap"
    if live.in_pit:
        return "In the pits", "yellow"
    if live.swap_laps <= 1:
        return f"{word} this lap", "bad"
    laps = f"{live.swap_laps} laps"
    s = "" if live.swap_s is None else (fmt_clock(live.swap_s) if live.swap_s < 3600 else
                                        f"{int(live.swap_s // 3600)} h {int(live.swap_s % 3600 // 60):02d} min")
    return f"{word} in {s} / {laps}" if s else f"{word} in {laps}", "yellow" if live.swap_laps <= 3 else "text"


class StintPlanWidget(_TeamPanel):
    NAME = "stint_plan"
    TITLE = "Stint plan"
    MIN_WIDTH = 230

    def content_key(self, snap):
        hub = self._hub()
        demo = self._preview() or hub is None or (self.editing and not hub.plan.stints)
        if demo:
            plan, live = _demo_plan()
            epoch = 0.0
        else:
            plan, live, epoch = hub.plan, hub.live(), hub.start_epoch()
        after = int(self.cfg.get("after", 2) or 2)
        head = sub = None
        diff = ""
        if live is not None and live.index >= 0:
            rows, i = live.result.rows, live.index
            a = max(0, i - (1 if self.cfg.get("show_prev", True) else 0))
            rows, warns = rows[a:i + 1 + after], live.result.warnings
            head = countdown(live)
            if live.next_name:
                sub = (f"Next: {live.next_name}", f"add {live.fuel_in:.0f} l" if live.fuel_in else "")
            if live.diff_laps and not live.in_pit:  # ilgiau (+) ar trumpiau (-) nei plane
                diff = f"{live.diff_laps:+d} lap{'' if abs(live.diff_laps) == 1 else 's'}"
        else:
            if self._res_key != id(plan):
                from lth_timing.stintplan import compute
                self._res_key, self._res = id(plan), compute(plan)
            rows, warns = self._res.rows[:after + 2], self._res.warnings
        race = self.cfg.get("clock", "local") == "race" or not epoch
        out = []
        for r in rows:
            when = f"{int(r.start_t // 3600)}:{int(r.start_t % 3600 // 60):02d}" if race else \
                time.strftime("%H:%M", time.localtime(epoch + r.start_t))
            out.append((r.n, r.name, f"{r.laps} laps" if r.laps != 1 else "1 lap", when, r.state))
        warn = warns[0] if warns and self.cfg.get("show_warn", True) else ""
        self._view = (head, sub, tuple(out), warn, diff)
        return (self._view, self.width())

    _res_key = None
    _res = None

    def desired_height(self) -> int:
        if self._view is None:
            return self.body_height(2)
        head, sub, rows, warn, _ = self._view
        return self.body_height((1.35 if head else 0) + (1.15 if sub else 0) + max(1, len(rows)) * 1.1
                                + (1.1 if warn else 0))

    def paint_content(self, p: QPainter):
        if self._view is None:
            return
        head, sub, rows, warn, diff = self._view
        y = self.card(p, "STINT PLAN", diff)
        pal, lh, pad = self.pal, self.lh(), self.pad()
        x0 = pad * 1.4 + self.shape_inset()
        w = self.width() - 2 * x0
        if head:
            p.setPen(getattr(pal, head[1]))
            self.fit(p, QRectF(x0, y, w, lh * 1.2), head[0], "mid")
            y += lh * 1.35
        if sub:
            p.setPen(pal.dim)
            aw = self.text_width(sub[1], "small") + pad if sub[1] else 0
            self.fit(p, QRectF(x0, y, w - aw, lh), sub[0], "small")
            self.draw_text(p, QRectF(x0, y, w, lh), sub[1], "small", "r")
            y += lh * 1.15
        if not rows:
            self.empty_note(p, y, "No stints yet")
            y += lh * 1.1
        # stulpeliai pagal plačiausią tekstą: vardui - kas lieka
        nw = max((self.text_width(str(r[0]), "bold") for r in rows), default=0) + pad
        lw = max((self.text_width(r[2], "small") for r in rows), default=0)
        tw = max((self.text_width(r[3], "small") for r in rows), default=0)
        for n, name, laps, when, state in rows:
            rh = lh * 1.1
            now = state == "now"
            if now:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(pal.me_bg)
                p.drawRoundedRect(QRectF(x0 - pad * 0.7, y, w + pad * 1.4, rh), pal.radius * 0.5, pal.radius * 0.5)
            main = pal.dim if state == "done" else pal.text
            p.setPen(main if now else pal.dim)
            self.draw_text(p, QRectF(x0, y, nw, rh), str(n), "bold")
            p.setPen(main)
            self.fit(p, QRectF(x0 + nw, y, w - nw - lw - tw - pad * 2, rh), name, "bold" if now else "base")
            p.setPen(main if now else pal.dim)
            self.draw_text(p, QRectF(x0, y, w - tw - pad, rh), laps, "small", "r")
            self.draw_text(p, QRectF(x0, y, w, rh), when, "small", "r")
            y += rh
        if warn:
            p.setPen(pal.yellow)
            self.fit(p, QRectF(x0, y, w, lh * 1.1), warn, "small")
