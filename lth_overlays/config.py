"""Nustatymai ir profiliai (JSON vartotojo aplanke).

Profiliai: atskiras išdėstymas lenktynėms, kvalifikacijai ir praktikai.
Persijungia automatiškai pagal sesijos tipą. Temą galima priskirti iRacing lygos sesijai
ar serijai (iRacing lygos / serijos ID).
"""
from __future__ import annotations

import copy
import json
import os
import sys

from .files import read_retry, set_aside, write_atomic
from .log import log_exc, notice

APP_DIR_NAME = "LTH Overlays"

# Valdiklių aprašai ir numatyti nustatymai - registry.py (vienas tiesos šaltinis)
from .registry import DEFAULT_UNITS, DEFAULT_WIDGETS, UNITS, unit_fields  # noqa: E402

CONFIG_VERSION = 12

DEFAULT_CONFIG = {
    "version": CONFIG_VERSION,
    "autostart": True,  # paleisti su Windows; laukia, kol įsijungs iRacing
    "autostart_done": False,
    "theme": "lth",
    "theme_font": True,  # pasirinkus temą pritaikyti ir jos šriftą
    "font": "montserrat",
    "engine_hz": 20,
    "auto_profile": True,
    "profile": "race",
    "series_themes": {},
    "outline": {"width": 1.0, "color": "accent", "opacity": 0.5},  # kontūras visiems valdikliams
    "units": dict(DEFAULT_UNITS),  # matavimo vienetai visiems valdikliams (registry.UNITS)
    "friends": {},  # {"123456": {"name": "J. Smith", "color": "#ecbe58"}} - paryškinti Standings / Relative  # {"league:12345": "lth", "series:228": "minimal"}
    "custom_colors": {},  # vartotojo spalvų perrašymai temai: {"accent": "#e2b13c", ...}
    "class_colors": {},  # klasės spalvos perrašymas: {"GT3": "#ff5888"}
    "hotkeys": {"edit": "Ctrl+Shift+E", "toggle_all": "Ctrl+Shift+H", "rain_next": "Ctrl+Shift+R"},
    "open_control_center": True,
    "onboarding_done": False,  # pirmo paleidimo tutorialas  # atidaryti Control Center paleidus ranka
    "fps_cap": 0,  # Eco: visų „smooth“ valdiklių fps riba (0 = be ribos)
    "telemetry": {"record": True, "hz": 30, "auto_save_best": True, "save_sessions": True},  # savo ratų telemetrija
    "obs": {"enabled": False, "port": 8399, "fps": 30},  # OBS Browser Source serveris (tik 127.0.0.1)
    # telefonas / planšetė (phone.py): key - slaptas kodas iš QR, port 0 - parenkamas pirmą kartą įjungus
    "phone": {"enabled": False, "port": 0, "fps": 15, "widgets": ["relative", "standings", "fuel"], "key": "",
              "adapter": ""},
    "snap": True,  # prilipimas prie tinklelio ir kitų valdiklių
    "profiles": {
        "race": {"name": "Race", "widgets": copy.deepcopy(DEFAULT_WIDGETS)},
        "qualify": {"name": "Qualifying", "widgets": copy.deepcopy(DEFAULT_WIDGETS)},
        "practice": {"name": "Practice", "widgets": copy.deepcopy(DEFAULT_WIDGETS)},
    },
}


def app_dir() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    path = os.path.join(base, APP_DIR_NAME)
    os.makedirs(path, exist_ok=True)
    return path


def _merge(defaults, data):
    """Nauji numatyti laukai atsiranda ir seniems failams."""
    if not isinstance(defaults, dict) or not isinstance(data, dict):
        return data if data is not None else copy.deepcopy(defaults)
    out = copy.deepcopy(defaults)
    for k, v in data.items():
        out[k] = _merge(defaults[k], v) if k in defaults else v
    return out


def _upgrade(text: bytes) -> dict:
    """Failo turinys -> dabartinės versijos nustatymai. Sugadintas turinys - klaida."""
    from lth_timing.irsdk import repair
    raw = repair(json.loads(text.decode("utf-8")))  # 0.7.0 išsaugoti vardai su sugadintomis LT raidėmis
    if not isinstance(raw, dict):
        raise ValueError("not a settings file")
    ver = int(raw.get("version", 1))
    if ver < 2:  # 0.1.x išdėstymai slėpė kitus automobilius
        raw = {k: v for k, v in raw.items() if k in ("theme", "font", "series_themes")}
    if ver < 3:  # naujas numatytasis stilius (Montserrat + modernus); išdėstymas paliekamas
        raw.pop("theme", None)
        raw.pop("font", None)
    if ver < 4:  # "width" dabar saugomas be mastelio (plotis = width × scale): matomas plotis nesikeičia
        for prof in (raw.get("profiles") or {}).values():
            for wc in ((prof or {}).get("widgets") or {}).values():
                try:
                    s = float(wc.get("scale", 1.0) or 1.0)
                    if "width" in wc and s > 0:
                        wc["width"] = int(round(float(wc["width"]) / s))
                except (TypeError, ValueError, AttributeError):
                    pass
    # v6: pašalinti lygos narių filtrai (programa skirta visai LTH bendruomenei)
    raw.pop("lth_member_ids", None)
    raw.pop("hotkey", None)  # senas laukas, klavišai dabar - "hotkeys"
    for prof in (raw.get("profiles") or {}).values():
        for wc in ((prof or {}).get("widgets") or {}).values():
            if isinstance(wc, dict):
                wc.pop("lth_only", None)
                if wc.pop("race_only", False) and "sessions" not in wc:  # v7: matomumas pagal sesiją
                    wc["sessions"] = {"practice": False, "qualify": False, "warmup": False, "race": True}
    for prof in (raw.get("profiles") or {}).values():
        ws = (prof or {}).get("widgets") or {}
        if ver < 8:  # v0.6.1: mažiau CPU - nauji numatyti greito kelio dažniai (jei vartotojas nekeitė)
            for name, old_hz, new_hz in (("lap_timer", 30, 10), ("track_map", 60, 30), ("flat_map", 60, 30)):
                wc = ws.get(name)
                if isinstance(wc, dict) and wc.get("smooth_hz") == old_hz:
                    wc["smooth_hz"] = new_hz
            for name in ("standings", "relative"):  # stulpelių pavadinimai dabar įjungti numatytai
                wc = ws.get(name)
                if isinstance(wc, dict) and wc.get("column_header") is False:
                    wc["column_header"] = True
        if ver < 9:  # v0.6.2: drėgmė rodoma numatytai
            wf = (ws.get("weather") or {}).get("fields")
            if isinstance(wf, dict) and wf.get("humidity") is False:
                wf["humidity"] = True
    if ver < 10:  # v0.7: Inputs dalys (tvarka + įjungimas) vietoj atskirų jungiklių
        for prof in (raw.get("profiles") or {}).values():
            wi = (prof.get("widgets") or {}).get("inputs")
            if isinstance(wi, dict) and any(k in wi for k in ("show_bars", "show_wheel", "show_abs")):
                parts = dict(wi.get("parts") or {})
                parts.setdefault("bars", bool(wi.get("show_bars", True)))
                parts.setdefault("wheel", bool(wi.get("show_wheel", True)))
                parts.setdefault("abs", bool(wi.get("show_abs", False)))
                wi["parts"] = parts
    if ver < 11:  # v0.9.3: tamsesnis fonas visiems (kaip iRacing); norint permatomumo - vėl Background opacity
        changed = False
        for prof in (raw.get("profiles") or {}).values():
            for wc in ((prof or {}).get("widgets") or {}).values():
                op = wc.get("opacity") if isinstance(wc, dict) else None
                if isinstance(op, (int, float)) and 0.3 < op < 1:  # beveik be fono - sąmoningas pasirinkimas
                    wc["opacity"], changed = 1.0, True
        if changed:
            notice("opacity", "Overlay backgrounds are darker now, so text is easier to read. "
                              "To change it: Widgets > Look > Background opacity.")
    _drop_gone(raw)
    _upgrade_units(raw, ver)
    # v5: nauji valdikliai ir laukai ateina iš numatytų reikšmių (_merge)
    raw["version"] = CONFIG_VERSION
    data = _merge(DEFAULT_CONFIG, raw)
    if not all(isinstance(p, dict) for p in data["profiles"].values()):
        raise ValueError("bad profiles")
    return data


# v0.10.2: Team skirtukas ir jo valdikliai išimti
GONE_WIDGETS = ("team_fuel", "stint_plan")


def _drop_gone(raw: dict):
    """Išimtų dalių likučiai: komandos kodas, valdiklių nustatymai, kopijos ir jų vietos Studio scenose."""
    def gone(name) -> bool:
        return isinstance(name, str) and name.split("__")[0] in GONE_WIDGETS
    raw.pop("team", None)
    raw.pop("seen_team", None)
    if isinstance(raw.get("copies"), list):
        raw["copies"] = [c for c in raw["copies"] if not (isinstance(c, dict) and gone(c.get("base")))]
    else:
        raw.pop("copies", None)  # netinkamas laukas neturi išmesti visų nustatymų
    profiles = raw.get("profiles")
    for prof in (profiles.values() if isinstance(profiles, dict) else ()):
        ws = prof.get("widgets") if isinstance(prof, dict) else None
        if isinstance(ws, dict):
            for name in [n for n in ws if gone(n)]:
                del ws[name]
            if isinstance(ws.get("fuel"), dict):
                ws["fuel"].pop("teammate", None)
    pkg = raw.get("stream_pkg")
    custom = pkg.get("custom") if isinstance(pkg, dict) else None
    for scene, items in (list(custom.items()) if isinstance(custom, dict) else ()):
        if isinstance(items, list):
            custom[scene] = [i for i in items if not (isinstance(i, dict) and gone(i.get("w")))]


def _upgrade_units(raw: dict, ver: int):
    """v12 (v0.10): bendri matavimo vienetai. Valdikliai rodo tą patį kaip iki tol: jei visi rodė vienodai, tai ir yra
    bendras vienetas, kitaip bendras lieka numatytas, o valdikliai - su savais. Nauji valdikliai ima bendrą."""
    units = raw.get("units")
    units = raw["units"] = {k: v for k, v in units.items() if k in UNITS and v in UNITS[k][1]} \
        if isinstance(units, dict) else {}
    widgets = [ws for p in (raw.get("profiles") or {}).values() for ws in [(p or {}).get("widgets")]
               if ws is not None]
    if ver < 12:
        seen = {}
        for ws in widgets:
            for name, wc in ws.items():
                for key, kind in unit_fields(name) if isinstance(wc, dict) else ():
                    seen.setdefault(kind, set()).add(str(wc.setdefault(key, DEFAULT_UNITS[kind])))
        for kind, vals in seen.items():
            v = vals.pop() if len(vals) == 1 else None
            if v in UNITS[kind][1]:
                units[kind] = v
    for kind, v in DEFAULT_UNITS.items():
        units.setdefault(kind, v)
    for ws in widgets:
        _fill_units(ws, units)


def _fill_units(widgets: dict, units: dict):
    """Valdikliams, kurie dar neturi vieneto, - bendras."""
    for name in DEFAULT_WIDGETS:
        for key, kind in unit_fields(name):
            wc = widgets.setdefault(name, {})
            if isinstance(wc, dict):
                wc.setdefault(key, units[kind])


def _register(data: dict):
    """Užregistruoja valdiklių kopijas ir užpildo trūkstamus valdiklių laukus (data keičiamas vietoje)."""
    from .registry import BY_NAME, add_copy
    good = []
    for c in data.get("copies") or []:  # valdiklių kopijos (Duplicate)
        if isinstance(c, dict) and c.get("base") in BY_NAME and c.get("name"):
            add_copy(c["base"], c["name"])
            good.append({"name": c["name"], "base": c["base"]})
    data["copies"] = good
    for p in data["profiles"].values():
        p["widgets"] = _merge(DEFAULT_WIDGETS, p.get("widgets", {}))
        if not isinstance(p["widgets"], dict):
            raise ValueError("bad widgets")
    if data.get("profile") not in data["profiles"]:
        data["profile"] = "race"


def _with_changes(base, cur, orig):
    """orig + tai, kas cur pakeista, palyginti su base."""
    if not (isinstance(base, dict) and isinstance(cur, dict) and isinstance(orig, dict)):
        return orig if cur == base else cur
    out = dict(orig)
    for k in base:
        if k not in cur:
            out.pop(k, None)
    for k, v in cur.items():
        if k not in base or k not in orig:
            if k not in base or v != base[k]:
                out[k] = v
        elif v != base[k]:
            out[k] = _with_changes(base[k], v, orig[k])
    return out


class Config:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(app_dir(), "config.json")
        self.data = copy.deepcopy(DEFAULT_CONFIG)
        self.load()

    def load(self):
        """config.json -> data. Sugadintas arba neperskaitomas failas - imama paskutinė gera kopija (config.json.bak).
        Neperskaitytas (užrakintas) failas neperrašomas: žr. save()."""
        self.fresh = False  # pirmas paleidimas (tutorialui)
        self.locked = False  # failas yra, bet neperskaitytas
        self._base = self._orig = None
        data, damaged = None, False
        try:
            text = read_retry(self.path)
        except FileNotFoundError:
            self.fresh = True
        except OSError:
            self.locked = True
            log_exc("config_read", "settings file could not be read")
        else:
            data = self._parse(text, "settings file is damaged")
            damaged = data is None
            if damaged:
                set_aside(self.path)
            else:
                self._write_backup(text)
        restored = False
        if data is None and not self.fresh:
            try:
                data = self._parse(read_retry(self.path + ".bak", (0.1, 0.2)), "settings backup is damaged")
            except OSError:
                pass
            restored = data is not None
        if data is None:
            data = copy.deepcopy(DEFAULT_CONFIG)
            _register(data)
        self.data = data
        if self.locked:
            if restored:
                self._base = copy.deepcopy(data)
                notice("config", "Settings file is in use by another program. Using the last backup.")
            else:
                notice("config", "Settings file is in use by another program. Changes won't be saved. Restart the app.")
        elif restored:
            notice("config", "Settings file was damaged. The last backup was restored.")
            try:
                self.save()  # kitaip kitas paleidimas būtų „pirmas"
            except OSError:
                log_exc("config_restore", "restored settings not saved")
        elif damaged:
            notice("config", "Settings file was damaged. Settings were reset, the old file is config.json.bad.")

    def save(self) -> bool:
        """Rašo atomiškai. Jei paleidžiant failas buvo užrakintas, jo turinys neprarandamas: į jį įrašomi tik šios
        sesijos pakeitimai (kai buvo atsarginė kopija), arba nerašoma nieko (kai jos nebuvo) - tada False."""
        data = self.data
        if self.locked:
            if self._base is None:
                return False
            if self._orig is None:
                try:
                    text = read_retry(self.path, ())  # OSError - vis dar užrakintas
                except FileNotFoundError:
                    self._orig = self._base
                else:
                    try:
                        self._orig = _upgrade(text)
                    except Exception:  # noqa: BLE001 - perskaitytas, bet sugadintas
                        log_exc("config_parse", "settings file is damaged")
                        set_aside(self.path)
                        self._orig = self._base
            data = _with_changes(self._base, self.data, self._orig)
        write_atomic(self.path, json.dumps(data, ensure_ascii=False, indent=1))
        return True

    @staticmethod
    def _parse(text: bytes, what: str) -> dict | None:
        try:
            data = _upgrade(text)
            _register(data)
            return data
        except Exception:  # noqa: BLE001 - bet koks sugadintas turinys
            log_exc("config_parse:" + what, what)
            return None

    def _write_backup(self, text: bytes):
        """Paskutinė gera kopija: kartą per paleidimą, dar prieš atnaujinant failo versiją."""
        if b'"profiles"' not in text:
            return
        try:
            write_atomic(self.path + ".bak", text)
        except OSError:
            log_exc("config_backup", "settings backup not written")

    # ---- profiliai ----
    @property
    def profile_key(self) -> str:
        return self.data.get("profile", "race")

    def set_profile(self, key: str):
        if key in self.data["profiles"]:
            self.data["profile"] = key

    def widget(self, name: str) -> dict:
        widgets = self.data["profiles"][self.profile_key]["widgets"]
        if name not in widgets:  # naujas valdiklis profilyje, kuris jo dar neturėjo
            widgets[name] = self.new_widget(name)
        return widgets[name]

    # ---- bendri matavimo vienetai ----
    def new_widget(self, name: str) -> dict:
        """Numatyti valdiklio nustatymai su bendrais vienetais."""
        w = copy.deepcopy(DEFAULT_WIDGETS[name])
        for key, kind in unit_fields(name):
            w[key] = self.units()[kind]
        return w

    def new_widgets(self) -> dict:
        return {name: self.new_widget(name) for name in DEFAULT_WIDGETS}

    def units(self) -> dict:
        return {**DEFAULT_UNITS, **(self.data.get("units") or {})}

    def set_unit(self, kind: str, value: str):
        """Keičia visus valdiklius, kurie rodė bendru vienetu; atskirai pasirinkti lieka."""
        old = self.units()[kind]
        for prof in self.data["profiles"].values():
            for name, w in prof["widgets"].items():
                for key, k in unit_fields(name):
                    if k == kind and w.get(key, DEFAULT_UNITS[k]) == old:
                        w[key] = value
        self.data["units"] = {**self.units(), kind: value}

    def add_profile(self, key: str, name: str, copy_from: str | None = None):
        src = self.data["profiles"].get(copy_from or self.profile_key)
        widgets = copy.deepcopy(src["widgets"]) if src else self.new_widgets()
        self.data["profiles"][key] = {"name": name, "widgets": widgets}

    def delete_profile(self, key: str):
        if key in ("race", "qualify", "practice"):
            raise ValueError("Built-in profiles cannot be deleted")
        self.data["profiles"].pop(key, None)
        if self.profile_key == key:
            self.data["profile"] = "race"

    def reset_widget(self, name: str):
        self.data["profiles"][self.profile_key]["widgets"][name] = self.new_widget(name)

    def friends(self) -> dict:
        """Draugų / žymų spalvos: {iRacing ID: "#rrggbb"}."""
        out = {}
        for k, v in (self.data.get("friends") or {}).items():
            try:
                out[int(k)] = v.get("color", "#ecbe58") if isinstance(v, dict) else str(v)
            except (TypeError, ValueError):
                pass
        return out

    def theme_for(self, league_id: int, series_id: int) -> str:
        st = self.data.get("series_themes", {})
        return st.get(f"league:{league_id}") or st.get(f"series:{series_id}") or self.data.get("theme", "lth")


