"""Komanda programoje: sujungia iRacing duomenis, ryšį (teamlink) ir stintų planą (stintplan).

Viskas UI gijoje, ~1 k./s (tick). Valdikliai ir Team puslapis čia tik skaito.
Nustatymai - config "team"; ryšys veikia tik kai žmogus įjungė ir turi komandos kodą.
"""
from __future__ import annotations

import math
import secrets
import time

from lth_timing import stintplan as sp

from .teamlink import BROKERS, Member, Mine, TeamLink, TeamState, new_code, own_broker, parse_code

DEFAULT = {"on": False, "code": "", "name": "", "iracing_name": "", "own": {"on": False}, "plan": {}, "log": {}}
RACING, CHECKERED = 4, 5  # irsdk_SessionState


class TeamHub:
    def __init__(self, ctx):
        self.ctx = ctx
        self.link = TeamLink()
        self.state = TeamState()
        self.plan = sp.Plan()
        self.log = sp.StintLog()
        self.now = None  # stintplan.Now lenktynių metu
        self.start_wall = 0.0  # kada startavo šios lenktynės (epoch); 0 - nežinoma
        self.driving = False  # aš mašinoje
        self._in_pit = False
        self._cfg_ref = None
        self._race_t0 = None  # (lenktynių raktas, SessionTime startavus)
        self._ticks = 0
        self._live = (None, None)
        self._err = None
        self._load()

    # ---------------------------------------------------------------- nustatymai
    @property
    def cfg(self) -> dict:
        c = self.ctx.config.data.get("team")
        if not isinstance(c, dict):
            c = self.ctx.config.data["team"] = {}
        for k, v in DEFAULT.items():
            if type(c.get(k)) is not type(v):
                c[k] = dict(v) if isinstance(v, dict) else v
        return c

    def _load(self):
        self._cfg_ref = c = self.cfg
        self.plan = sp.clean_plan(c["plan"])
        self.log.load(c["log"])
        self.link.set_plan(self.plan, share=False)

    def _save(self):
        save = getattr(self.ctx, "save_config_soon", None)
        if save is not None:
            save()

    @property
    def code(self) -> str:
        """Komandos kodas arba "", jei komandos nėra (ar failas sugadintas)."""
        try:
            return parse_code(self.cfg["code"])
        except ValueError:
            return ""

    @property
    def name(self) -> str:
        c = self.cfg
        return sp.clean_text(c["name"]) or sp.clean_text(c["iracing_name"]) or \
            sp.clean_text(self.ctx.config.data.get("driver_name")) or "Driver"

    def set_name(self, text: str):
        self.cfg["name"] = sp.clean_text(text)
        self._save()

    def set_on(self, on: bool):
        self.cfg["on"] = bool(on)
        self._save()
        self.apply()

    def create(self) -> str:
        self.cfg.update(code=new_code(), on=True)
        self._save()
        self.apply()
        return self.code

    def join(self, text: str):
        """ValueError - klaidingas kodas. Savo planas neperrašo komandos plano: galioja jų versija."""
        code = parse_code(text)
        if code != self.code:
            self.plan.ver = 0
            self._store_plan()
            self.link.set_plan(self.plan, share=False)
        self.cfg.update(code=code, on=True)
        self._save()
        self.apply()

    def leave(self):
        self.cfg.update(code="", on=False)
        self._save()
        self.apply()

    def set_own(self, **kw):
        self.cfg["own"].update(kw)
        self._save()

    def apply(self):
        """Ryšys pagal nustatymus (tas pats - nieko nedaro)."""
        c = self.cfg
        code = self.code if c["on"] else ""
        own = own_broker(c["own"]) if c["own"].get("on") else None
        if code and c["own"].get("on") and own is None:
            code = ""  # pasirinktas savo serveris, bet adresas neįrašytas - į viešus nesiunčiam
        self.link.configure(code, (own,) if own else BROKERS)
        self.state = self.link.state()

    def stop(self):
        self.link.stop()

    # ---------------------------------------------------------------- kas sekundę
    def tick(self, snap):
        try:
            self._tick(snap)
        except Exception:  # noqa: BLE001 - komandos klaida neturi paliesti overlay'ų
            import traceback
            tb = traceback.format_exc()
            if tb != self._err:
                self._err = tb
                from .app import _ui_log
                _ui_log("team\n" + tb)

    def _tick(self, snap):
        self._ticks += 1
        if self.cfg is not self._cfg_ref:  # „Reset all settings“
            self._load()
        self._observe(snap)
        self.apply()
        if not self.link.on:
            return
        self.link.set_mine(self._mine(snap))
        self.link.tick()
        got = self.state.plan
        if got is not None and got is not self.plan:  # planą pakeitė komandos draugas
            self.plan = got
            self._store_plan()

    def _model(self):
        return getattr(getattr(self.ctx.engine, "timing", None), "session", None)

    def _mine(self, snap) -> Mine:
        me = Mine(name=self.name)
        model = self._model()
        if not snap.connected or model is None or getattr(self.ctx, "live", True) is False:
            return me  # demo ir įrašų duomenų komandai nesiunčiam
        own = model.drivers.get(model.driver_car_idx)
        me.sub, me.car_idx = model.subsession_id, model.driver_car_idx
        me.track, me.car_name = snap.track_name, own.car_name if own is not None else ""
        if self.driving:
            me.car = self._car(snap)
        return me

    def _car(self, snap) -> dict:
        p = snap.player

        def num(v, k=2):
            return round(float(v), k) if v is not None and math.isfinite(v) else None
        fuel_on = bool(p.pit_flags & 0x10)
        return {"fuel": num(p.fuel_l), "fpl": num(p.fuel_per_lap, 3), "left": num(p.fuel_laps_left),
                "fin": num(p.fuel_to_finish), "race": num(p.race_laps_left), "tank": num(p.fuel_max_l) or None,
                "add": num(p.pit_fuel if fuel_on else 0.0, 1), "tyres": p.pit_flags & 15, "fast": p.fast_repairs,
                "stint_s": num(p.stint_time, 0), "stint_laps": p.stint_laps, "last": num(p.last_lap, 3) or None,
                "lap": p.lap_no, "pct": num(p.lap_pct), "inc": p.inc_my, "tinc": p.inc_team, "pit": p.on_pit_road}

    def _observe(self, snap):
        """Savo komandos mašina lenktynėse: kas vairuoja, kuris ratas, kiek laiko praėjo."""
        self.now, self.driving = None, False
        model = self._model()
        if not snap.connected or model is None:
            return
        p = snap.player
        self.driving = bool(snap.on_track and not snap.replay and p is not None and p.valid and math.isfinite(p.fuel_l))
        own = model.drivers.get(model.driver_car_idx)
        uid = model.driver_user_id
        if own is not None and own.name and (not uid or uid == own.user_id):  # komandoje vardas keičiasi su vairuotoju
            nm = sp.clean_text(own.name)
            if nm != self.cfg["iracing_name"] and getattr(self.ctx, "live", True) is not False:
                self.cfg["iracing_name"] = nm
                self._save()
        if snap.session_type != "race" or snap.replay or snap.session_state not in (RACING, CHECKERED):
            return
        row = next((r for r in snap.cars if r.idx == model.driver_car_idx), None)
        if row is None:
            return
        frame = getattr(self.ctx.engine.timing, "frame", None)
        num = int(frame.get("SessionNum", 0) or 0) if frame is not None else 0
        key = f"{model.subsession_id}:{num}:{model.driver_car_idx}"
        t = self._race_time(snap, model, num, key, row)
        pit = self._in_pit = row.in_pit or (row.status == "garage" and self._in_pit)  # keičiantis mašina gali dingti
        if snap.session_state == RACING:
            self.start_wall = time.time() - t
            stood = row.last_stop[2] if row.last_stop else None
            if self.log.feed(key, t, row.laps, own.name if own else "", pit, stood):
                self.cfg["log"] = self.log.to_dict()
                self._save()
        fuel = fpl = None
        if self.driving:
            fuel, fpl = p.fuel_l, p.fuel_per_lap
        else:
            m = self.driver()
            if m is not None and m.same and not m.stale:
                fuel, fpl = m.car["fuel"], m.car["fpl"]
        self.now = sp.Now(t, row.laps, row.progress % 1.0 if row.progress >= 0 else 0.0, own.name if own else "", pit,
                          fuel, fpl)

    def _race_time(self, snap, model, num, key, row) -> float:
        """Kiek sekundžių praėjo nuo starto."""
        total = model.sessions[num].time_s if num in model.sessions else 0.0
        if total and 0 <= snap.time_remain <= total + 1:
            return total - snap.time_remain
        if self._race_t0 is None or self._race_t0[0] != key:
            # ratų lenktynės: laikas nuo žalios vėliavos; paleidus programą vėliau - pagal ratus
            ahead = row.laps * (self.plan.lap_s or row.best_lap or 0.0) if row.laps > 1 else 0.0
            self._race_t0 = (key, snap.t - ahead)
        return max(0.0, snap.t - self._race_t0[1])

    # ---------------------------------------------------------------- valdikliams ir puslapiui
    def driver(self) -> Member | None:
        """Komandos draugas mašinoje (iš tos pačios sesijos - pirmas)."""
        m = self.state.members[0] if self.state.members else None
        return m if m is not None and m.driving else None

    def live(self) -> sp.Live | None:
        """Planas su dabartine padėtimi (skaičiuojama tik kai kas nors rodo, ne dažniau nei 1 k./s)."""
        if self.now is None or not self.plan.stints:
            return None
        key = (self._ticks, id(self.plan))
        if self._live[0] != key:
            self._live = (key, sp.live(self.plan, self.log, self.now))
        return self._live[1]

    def start_epoch(self) -> float:
        """Starto laikas laikrodžiui: tikras, jei lenktynės vyksta, kitaip - iš plano."""
        return self.start_wall if self.now is not None and self.start_wall else float(self.plan.start)

    # ---------------------------------------------------------------- planas
    def edit_plan(self, plan: sp.Plan):
        """Mano pakeitimas: nauja versija išsaugoma ir išsiunčiama komandai."""
        plan = sp.clean_plan(plan.to_dict())
        plan.ver = min(sp.MAX_VER, max(plan.ver, self.plan.ver) + 1)
        plan.uid, plan.by = secrets.token_hex(4), self.name
        self.plan = plan
        self._store_plan()
        self.link.set_plan(plan)

    def _store_plan(self):
        self.cfg["plan"] = self.plan.to_dict()
        self._save()

    def race_data(self, snap) -> dict:
        """Ką plano laukams jau žino iRacing ar komandos draugas."""
        out = {}
        model = self._model() if snap.connected else None
        car = self.driver().car if self.driver() is not None else {}
        p = snap.player if snap.connected else None
        if model is not None:
            race = [s for s in model.sessions.values() if s.type == "race"]
            if race:
                s = race[-1]
                laps = s.laps.strip()
                if laps.isdigit() and int(laps) > 0:
                    out.update(mode="laps", length_laps=int(laps))
                elif 0 < s.time_s < 6 * 86400:  # 604800 s - „be ribos“
                    out.update(mode="time", length_s=int(s.time_s))
            if model.fuel_max_l:
                out["tank"] = round(model.fuel_max_l, 1)
            own = model.drivers.get(model.driver_car_idx)
            if own is not None and own.class_est_lap > 5:
                out["lap_s"] = round(own.class_est_lap * 1.01, 1)
            loss = (snap.pit or {}).get("stop_loss")
            if loss:
                out["pit_s"] = int(round(loss))
            if self.now is not None:
                out["start"] = int(self.start_wall)
        if car.get("tank"):
            out.setdefault("tank", car["tank"])
        lap = (p.pace_lap if p is not None else None) or car.get("last")
        if lap:
            out["lap_s"] = round(lap, 1)
        fpl = (p.fuel_per_lap if p is not None else None) or car.get("fpl")
        if fpl:
            out["fpl"] = round(fpl, 2)
        return out

    def team_names(self) -> list:
        return [self.name] + [m.name for m in self.state.members]

    def fill_plan(self, snap) -> list:
        """„Fill from race data“. Grąžina, ko dar trūksta."""
        p = self.plan.copy()
        for k, v in self.race_data(snap).items():
            setattr(p, k, v)
        for n in self.team_names():
            if sp.find_driver(p.drivers, n) < 0 and len(p.drivers) < sp.MAX_DRIVERS:
                p.drivers.append(n)
        p = sp.clean_plan(p.to_dict())
        if not p.stints:
            sp.fill(p)
        self.edit_plan(p)
        return sp.needs(p)


def teammate_player(ctx, snap):
    """Fuel valdikliui: (duomenys kaip PlayerState, vardas), kai vairuoju ne aš, o komandos draugas."""
    hub = getattr(ctx, "team", None)
    m = hub.driver() if hub is not None and not hub.driving else None
    if m is None or not m.same or m.stale:
        return None
    from lth_timing.player import PlayerState
    c = m.car
    s = PlayerState(valid=True, fuel_l=c["fuel"], fuel_max_l=c["tank"] or 0.0, fuel_per_lap=c["fpl"],
                    fuel_laps_left=c["left"], race_laps_left=c["race"], fuel_to_finish=c["fin"])
    if s.fuel_per_lap and s.fuel_laps_left is None:
        s.fuel_laps_left = s.fuel_l / s.fuel_per_lap
    if s.race_laps_left is None:
        s.fuel_to_finish = None
    return s, m.name


def demo_state() -> TeamState:
    """Peržiūroms be komandos."""
    car = {"fuel": 43.2, "fpl": 3.12, "left": 13.8, "fin": 131.0, "race": 42.0, "tank": 104.0, "add": 88.0,
           "tyres": 15, "fast": 1, "stint_s": 2292.0, "stint_laps": 21, "last": 107.412, "lap": 54, "pct": 0.4,
           "inc": 2, "tinc": 7, "pit": False}
    return TeamState(True, 2, "Connected", [Member("Mantas Kazlauskas", 1.0, car=car, car_age=1.0, track="Spa"),
                                            Member("Tomas Jankauskas", 9.0)])
