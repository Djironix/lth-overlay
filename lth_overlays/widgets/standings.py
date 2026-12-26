"""Standings: visas laukas pagal poziciją, su multiklase ir filtrais."""
from __future__ import annotations

from ..registry import STANDINGS_COLUMNS
from ..theme import fmt_gap
from .panel import SESSION_NAMES
from .table import RIGHT, Cell, TableWidget, irating_text


class StandingsWidget(TableWidget):
    NAME = "standings"
    TITLE = "Standings"
    COLUMNS = STANDINGS_COLUMNS
    WIDTHS = dict(TableWidget.WIDTHS, gap=3.4, last=4.0, best=4.0, pit=2.4)

    # ---------------- duomenys -> eilutės ----------------
    def title_text(self, snap) -> str:
        return SESSION_NAMES.get(snap.session_type, "")

    def _select(self, snap, rows):
        """Filtrai: visi / top N + aplink mane / tik aplink mane."""
        c = self.cfg
        mode = c.get("filter", "top_around")
        if mode == "all":
            return rows, set()
        me_i = next((i for i, r in enumerate(rows) if r.is_me), None)
        keep = set()
        n_top = int(c.get("top_n", 3))
        n_around = int(c.get("around_n", 5))
        if mode == "top_around":
            keep.update(range(min(n_top, len(rows))))
        if me_i is not None:
            keep.update(range(max(0, me_i - n_around), min(len(rows), me_i + n_around + 1)))
        elif mode != "top_around":
            keep.update(range(min(n_around * 2 + 1, len(rows))))
        # Pastovus eilučių skaičius: kai esi P1 / paskutinis ar langas susilieja su Top N, langas
        # pratęsiamas į kitą pusę - eilučių nemažėja ir nešokinėja keičiantis pozicijoms.
        if me_i is not None:
            want = min(len(rows), (n_top if mode == "top_around" else 0) + 2 * n_around + 1)
            lo, hi = max(0, me_i - n_around), min(len(rows) - 1, me_i + n_around)
            while len(keep) < want and (hi < len(rows) - 1 or lo > 0):
                if hi < len(rows) - 1:
                    hi += 1
                    keep.add(hi)
                if len(keep) < want and lo > 0:
                    lo -= 1
                    keep.add(lo)
        idx = sorted(keep)
        return [rows[i] for i in idx], idx

    def build_rows(self, snap, cols) -> list:
        c = self.cfg
        self._rel = {rr.idx: rr for rr in snap.relative}
        self._friends = self.ctx.config.friends()
        cars = list(snap.cars)
        me = next((r for r in cars if r.is_me), None)
        multiclass = snap.multiclass
        class_mode = c.get("class_mode", "grouped") if multiclass else "overall"
        out, meta = [], []  # meta: (rūšis, klasė, ar mano klasė, ar aš)
        if class_mode == "grouped":
            order = []
            for r in cars:
                if r.class_id not in order:
                    order.append(r.class_id)
            # mano klasė pirma
            if me and me.class_id in order:
                order.remove(me.class_id)
                order.insert(0, me.class_id)
            other_n = int(c.get("other_classes_n", 3))
            for cid in order:
                rows = [r for r in cars if r.class_id == cid]
                mine = me is not None and me.class_id == cid
                if mine:
                    sel, idx = self._select(snap, rows)  # mano klasė: pasirinktas filtras
                elif other_n <= 0:
                    continue  # kitos klasės paslėptos
                else:  # kitos klasės: tik top N
                    sel, idx = rows[:other_n], list(range(min(other_n, len(rows))))
                info = snap.classes.get(cid, {})
                sof = (snap.sof or {}).get(cid)
                count = f"{len(rows)} car{'s' if len(rows) != 1 else ''}"
                if sof:
                    count += f"  ·  SOF {irating_text(sof)}"
                out.append(("class", (info.get("name") or rows[0].class_name, ("rgb", info.get("color", 0xFFFFFF)),
                                      count), ()))
                meta.append(("class", cid, mine, False))
                self._append(out, sel, idx, cols, snap, meta, cid, mine)
        else:
            rows = [r for r in cars if me is None or class_mode == "overall" or r.class_id == me.class_id]
            sel, idx = self._select(snap, rows)
            self._append(out, sel, idx, cols, snap, meta, None, True)
        return self._fit(out, meta)

    @staticmethod
    def _cleanup(out, meta):
        """Pašalina tuščias klasių antraštes ir skirtukus kraštuose."""
        k = 0
        while k < len(meta):
            kind = meta[k][0]
            nxt = meta[k + 1][0] if k + 1 < len(meta) else None
            prv = meta[k - 1][0] if k > 0 else None
            if (kind == "class" and nxt in (None, "class")) or (kind == "sep" and (nxt in (None, "class", "sep") or prv in (None, "class"))):
                del out[k], meta[k]
                k = max(0, k - 1)
                continue
            k += 1

    def _row_units(self, kind) -> float:
        return 0.6 if kind == "sep" else 0.9 if kind == "class" else 1.0

    def _fit(self, out, meta):
        """Apriboja eilutes: pagal vartotojo nustatytą aukštį arba „Max rows“.
        Pirmiausia trumpinamos kitos klasės (nuo galo), mano eilutė lieka visada."""
        avail = self.avail_body_height()
        if avail is not None:
            budget = max(1.0, (avail - self.footer_h() - self.colhead_h()) / self.row_h())
        else:
            budget = int(self.cfg.get("max_rows", 26)) + sum(1 for m in meta if m[0] != "car") * 0.9
        out, meta = list(out), list(meta)

        def total():
            return sum(self._row_units(m[0]) for m in meta)

        # 1) kitų klasių eilutės nuo galo
        while total() > budget + 1e-6:
            k = next((k for k in range(len(meta) - 1, -1, -1) if not meta[k][2] and meta[k][0] != "class"), None)
            if k is None:
                break
            del out[k], meta[k]
            self._cleanup(out, meta)
        # 2) mano klasė: tolimiausios nuo manęs eilutės
        while total() > budget + 1e-6:
            me_i = next((k for k, m in enumerate(meta) if m[3]), None)
            cand = [k for k, m in enumerate(meta) if m[0] == "car" and not m[3]]
            if not cand:
                break
            k = max(cand, key=lambda k: (abs(k - me_i) if me_i is not None else k, k))
            del out[k], meta[k]
            self._cleanup(out, meta)
        self._meta = meta
        return out

    def _append(self, out, sel, idx, cols, snap, meta, cid, mine):
        prev = None
        for r, i in zip(sel, idx or range(len(sel))):
            if prev is not None and i != prev + 1:
                out.append(("sep", (), ()))
                meta.append(("sep", cid, mine, False))
            prev = i
            out.append(self._row(r, cols, snap))
            meta.append(("car", cid, mine, bool(r.is_me)))

    def _row(self, r, cols, snap):
        fg = "dim" if r.status in ("pit", "garage", "out") else "text"
        friend = self._friends.get(r.user_id) if r.user_id else None
        cells = self.car_cells(r, self._rel.get(r.idx), cols, snap, friend, fg, fg)
        return ("car", cells, self.row_flags(r, snap.session_type == "race", friend))

    def own_cell(self, key, r, rr, race, fg):  # gap: iki lyderio
        rough = r.stale or r.approx
        if r.gap is None and not r.gap_laps:
            t = "Leader" if race and r.class_pos == 1 else ""
        else:  # ne lenktynėse skirtumas pagal geriausią ratą - visada tikslus
            t = fmt_gap(r.gap, r.gap_laps, rough) if race else fmt_gap(r.gap)
        return Cell(key, t, fg="dim" if rough else fg, align=RIGHT)

    # ---------------- piešimas ----------------
    def desired_height(self) -> int:
        rh = self.row_h()
        h = sum(rh * self._row_units(kind) for kind, _, _ in self._rows)
        return int(self.header_h() + self.colhead_h() + h + self.footer_h() + 6)
