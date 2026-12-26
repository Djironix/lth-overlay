"""Relative: arčiausios mašinos trasoje su delta (artėjam / tolstam)."""
from __future__ import annotations

from ..registry import RELATIVE_COLUMNS
from ..theme import fmt_gap, fmt_rel
from .table import RIGHT, Cell, TableWidget


class RelativeWidget(TableWidget):
    NAME = "relative"
    TITLE = "Relative"
    COLUMNS = RELATIVE_COLUMNS
    WIDTHS = dict(TableWidget.WIDTHS, status=2.4, last=3.9, best=3.9, catch=3.0, gap=3.0, leadergap=3.4)

    def build_rows(self, snap, cols) -> list:
        c = self.cfg
        rel = snap.relative
        me_i = next((i for i, r in enumerate(rel) if r.is_me), None)
        if me_i is not None:
            a, b = int(c.get("ahead", 3)), int(c.get("behind", 3))
            avail = self.avail_body_height()
            if avail is not None:  # aukštis nustatytas tempiant: tiek eilučių, kiek telpa
                n = max(1, int((avail - self.footer_h() - self.colhead_h()) // self.row_h()))
                a = (n - 1) // 2
                b = n - 1 - a
            rel = rel[max(0, me_i - a): me_i + b + 1]
        friends = self.ctx.config.friends()
        return [self._row(rr, cols, snap, friends) for rr in rel]

    def _row(self, rr, cols, snap, friends):
        r = rr.car
        race = snap.session_type == "race"
        if rr.is_me:
            fg = "text"
        elif r.status in ("pit", "garage", "out"):
            fg = "pit"
        elif r.status == "off":
            fg = "yellow"
        elif race and rr.lap_rel > 0:
            fg = "red"  # ratu priekyje (lenkia tave)
        elif race and rr.lap_rel < 0:
            fg = "blue"  # ratu atsilikęs (tu jį lenki)
        else:
            fg = "text"
        friend = friends.get(r.user_id) if r.user_id else None
        return ("car", self.car_cells(r, rr, cols, snap, friend, fg, "dim", "small"), self.row_flags(r, race, friend))

    def own_cell(self, key, r, rr, race, fg):
        if key == "gap":
            rough = rr.stale or rr.approx
            return Cell(key, "" if rr.is_me else fmt_rel(rr.gap, rough), fg="dim" if rough else fg, align=RIGHT,
                        font="bold")
        t = ""
        if key == "leadergap":
            if r.gap is None and not r.gap_laps:
                t = "Leader" if race and r.class_pos == 1 else ""
            else:
                t = fmt_gap(r.gap, r.gap_laps if race else 0, r.stale or r.approx)
        elif not rr.is_me and rr.gap > 0 and rr.laps_to_catch is not None and rr.lap_rel == 0 and rr.laps_to_catch < 99:
            t = f"{rr.laps_to_catch:.0f} laps" if rr.catchable is not False else "no catch"  # catch
        return Cell(key, t, fg="dim", align=RIGHT, font="small")

    def desired_height(self) -> int:
        n = max(1, len(self._rows))
        return int(self.header_h() + self.colhead_h() + self.row_h() * n + self.footer_h() + 6)
