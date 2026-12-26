"""iRacing sesijos informacijos (YAML) skaitymas.

YAML gali būti 100+ KB, todėl jis parsinamas tik kai pasikeičia
(SessionInfoUpdate) ir atskirame gije, kad nestabdytų telemetrijos.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

from .countries import iso_for

import yaml

try:  # C parseris yra ~10x greitesnis
    _Loader = yaml.CSafeLoader
except AttributeError:  # pragma: no cover
    _Loader = yaml.SafeLoader

# Laukai, kuriuose iRacing neįkabina reikšmių į kabutes (vardai su ':' ir pan.)
_UNSAFE_KEYS = re.compile(
    r"^(\s*(?:DriverSetupName|UserName|TeamName|AbbrevName|Initials|CarScreenName|"
    r"CarScreenNameShort|CarClassShortName|CarDesignStr|HelmetDesignStr|SuitDesignStr|"
    r"CarNumberDesignStr|ClubName|DivisionName|TrackDisplayName|TrackDisplayShortName|"
    r"TrackConfigName|TrackCity|TrackCountry|SeriesName|SessionName|ReasonOutStr|LicString)): (.*)$",
    re.MULTILINE,
)

_DATA_DIR = os.path.join(os.path.dirname(__file__), "data")


def _quote(m: re.Match) -> str:
    value = m.group(2).rstrip()
    if value.startswith('"') and value.endswith('"') and len(value) > 1:
        return m.group(0)
    return '%s: "%s"' % (m.group(1), value.replace("\\", "\\\\").replace('"', '\\"'))


# ---- greitas skaitymas ----
# iRacing tekstas - tik „raktas: reikšmė“ ir „- “ sąrašai, tad pakanka paprasto skaitytuvo (~6x greičiau; kol
# skaitoma, langų gija dėl GIL piešia protarpiais). Rezultatas turi būti toks pat kaip PyYAML: viskas, kas bent
# kiek neįprasta, meta _Odd, ir tekstą skaito PyYAML.
class _Odd(ValueError):
    pass


_QUOTED_KEYS = frozenset(re.findall(r"\w+", _UNSAFE_KEYS.pattern.split("(?:", 1)[1].split(")", 1)[0]))
# Simboliai, kuriuos YAML laiko eilutės pabaiga ar klaida (tabuliacija, NEL, BOM...)
_ODD_CHARS = re.compile("[^\n\x20-\x7e\xa0-\u2027\u202a-\ud7ff\ue000-\ufefe\uff00-\ufffd\U00010000-\U0010ffff]")
_BLANK = re.compile(r"\n(?: *\n)+")
_LINE = re.compile(r"^( *+)(- )?+([A-Za-z0-9_][\w ()/.%+-]{0,200}+)(?<! ):( .*+)?+$", re.MULTILINE | re.ASCII)
_INT = re.compile(r"-?(?:0|[1-9][0-9]*)")
_FLOAT = re.compile(r"-?[0-9]+\.[0-9]*")
_UNIT = re.compile(r"[^0-9A-Fa-fxinINFTtZz_:+. -]")  # yra ženklas, kurio neturi joks YAML skaičius ar data („6.93 km“)
_WORDS = frozenset(("yes", "no", "true", "false", "on", "off", "null", "y", "n"))  # YAML jas paverčia bool / None


def _scalar(v: str):
    """Reikšmė be kabučių ar su jomis (viena eilutė) - kaip ją supranta PyYAML."""
    c = v[0]
    if c == '"':
        if v[-1] == '"' and len(v) > 1 and "\\" not in v and '"' not in v[1:-1]:
            return v[1:-1]
    elif _INT.fullmatch(v):
        return int(v)
    elif _FLOAT.fullmatch(v):
        return float(v)
    elif ": " in v or " #" in v or v[-1] == ":":
        raise _Odd(v)
    elif c > "\x7f" or c == "_" or ("a" <= c.lower() <= "z" and v.lower() not in _WORDS):
        return v
    elif c not in "'+-.~" and not c.isalnum() or v[:2] == "- " or v == "-":
        raise _Odd(v)
    elif c in "+-.0123456789" and _UNIT.search(v):
        return v
    return yaml.load("k: " + v, Loader=_Loader)["k"]  # datos, 0x..., 1:30, kabutės viduje ir pan.


def _parse_fast(text: str) -> dict:
    """Kaip yaml.load(_UNSAFE_KEYS.sub(_quote, text)), bet tik įprastam iRacing tekstui. _Odd - neįprastas."""
    if "\r" in text:
        text = text.replace("\r\n", "\n")
    if _ODD_CHARS.search(text):
        raise _Odd("chars")
    text = _BLANK.sub("\n", text).strip("\n")
    if text.startswith("---\n"):
        text = text[4:]
    if text.endswith("\n..."):
        text = text[:-4]
    rows = _LINE.findall(text)
    if not rows or len(rows) != text.count("\n") + 1:
        raise _Odd("line")  # bent viena eilutė ne „raktas: reikšmė“
    root: dict = {}
    stack = [(0, root, False)]  # (įtrauka, dict arba list, ar sąrašas)
    top_ind, top, _ = stack[0]
    pend = None  # raktas be reikšmės žodyne top: jam priklausys gilesnis blokas arba sąrašas
    memo, keys = {}, {}  # dauguma reikšmių kartojasi
    for ind_s, dash, key, val in rows:
        ind = len(ind_s)
        if dash:
            if pend is not None and ind >= top_ind:
                lst = top[pend] = []
                stack.append((ind, lst, True))
            else:
                while len(stack) > 1 and (stack[-1][0] > ind or not stack[-1][2]):
                    stack.pop()
                if stack[-1][0] != ind or not stack[-1][2]:
                    raise _Odd("indent")
                lst = stack[-1][1]
            top_ind, top = ind + 2, {}
            lst.append(top)
            stack.append((top_ind, top, False))
        elif ind != top_ind:
            if ind > top_ind:
                if pend is None:
                    raise _Odd("indent")
                d = top[pend] = {}
                top_ind, top = ind, d
                stack.append((ind, d, False))
            else:
                while len(stack) > 1 and (stack[-1][0] > ind or stack[-1][2]):
                    stack.pop()
                top_ind, top, _ = stack[-1]
                if top_ind != ind:
                    raise _Odd("indent")
        pend = None
        if key not in keys:
            if not isinstance(_scalar(key), str):
                raise _Odd(key)
            keys[key] = key in _QUOTED_KEYS
        if val and keys[key] and not dash:  # žr. _quote
            v = val[1:].rstrip()
            top[key] = _scalar(v) if len(v) > 1 and v[0] == v[-1] == '"' else v
        elif val in memo:
            top[key] = memo[val]
        else:
            v = val.strip(" ")
            if v:
                top[key] = memo[val] = _scalar(v)
            else:
                top[key], pend = None, key
    return root


def parse_yaml(text: str) -> dict:
    text = text.rstrip("\x00")
    try:
        return _parse_fast(text)
    except Exception:  # noqa: BLE001 - neįprastas (ar sugadintas) tekstas: tegul sprendžia PyYAML
        pass
    text = _UNSAFE_KEYS.sub(_quote, text)
    data = yaml.load(text, Loader=_Loader)
    return data if isinstance(data, dict) else {}


def _num(v, default=0.0) -> float:
    if v is None:
        return default
    if isinstance(v, (int, float)):
        return float(v)
    m = re.match(r"\s*(-?[\d.]+)", str(v))
    return float(m.group(1)) if m else default


def _color(v) -> int:
    if isinstance(v, int):
        return v & 0xFFFFFF
    try:
        return int(str(v), 16) & 0xFFFFFF
    except ValueError:
        return 0


# Gamintojų žemėlapis: iRacing mašinos kodo (CarPath) dalis -> gamintojas.
# Pildomas faile data/brands.json be programos keitimo.
def _load_brands():
    try:
        with open(os.path.join(_DATA_DIR, "brands.json"), encoding="utf-8") as f:
            data = json.load(f)
        return [(k.lower(), v) for k, v in data["match"].items()]
    except (OSError, ValueError, KeyError):
        return []


_BRANDS = _load_brands()


def brand_for(car_path: str, screen_name: str = "", full_name: str = "") -> dict:
    """full_name (CarScreenName) - tik jei iš kodo ir trumpo vardo neaišku (pvz. amvalkyriegtp, „AMR-LMH“)."""
    for key in ((car_path or "").lower() + " " + (screen_name or "").lower(), (full_name or "").lower()):
        for needle, brand in _BRANDS:
            if needle in key:
                return brand
    short = (screen_name or car_path or "?")[:3].upper()
    return {"name": screen_name or car_path or "", "short": short, "color": "#808080"}


@dataclass
class Driver:
    idx: int
    name: str
    abbrev: str
    team: str
    number: str
    user_id: int
    class_id: int
    class_name: str
    class_color: int
    class_est_lap: float
    car_path: str
    car_name: str
    brand: dict
    irating: int
    license: str
    is_pace_car: bool
    is_spectator: bool
    country: str = ""  # ISO kodas (iš iRacing Flair)
    lic_color: int = -1  # iRacing licencijos spalva (RGB)
    car_short: str = ""  # CarScreenNameShort


@dataclass
class SessionDesc:
    num: int
    type: str  # "race", "qualify", "practice", "warmup"
    name: str
    laps: str
    results: list = field(default_factory=list)  # [{CarIdx, Position, ClassPosition, ...}]
    rubber: str = ""  # SessionTrackRubberState: trasos guma sesijos pradžioje („moderate usage“...)
    time_s: float = 0.0  # sesijos trukmė (0 - neribota / nežinoma)


@dataclass
class SessionModel:
    track_name: str = ""
    track_id: int = 0
    track_config: str = ""
    track_length_m: float = 0.0
    sectors: list = field(default_factory=list)  # sektorių pradžios (0..1), iš SplitTimeInfo
    fuel_max_l: float = 0.0  # bako talpa × DriverCarMaxFuelPct (0 = nežinoma)
    league_id: int = 0
    series_id: int = 0
    driver_car_idx: int = -1
    driver_user_id: int = 0  # pats vartotojas (komandoje mašinos vairuotojas gali būti kitas)
    drivers: dict = field(default_factory=dict)  # idx -> Driver
    classes: dict = field(default_factory=dict)  # class_id -> {name, color, est_lap}
    sessions: dict = field(default_factory=dict)  # num -> SessionDesc
    update: int = -1
    incident_limit: int = 0  # 0 = neribota / nežinoma
    subsession_id: int = 0
    car_path: str = ""  # mano mašina (asmeniniam rekordui)
    grid: dict = field(default_factory=dict)  # CarIdx -> starto pozicija (1..), iš QualifyResultsInfo
    # mano mašinos sūkiai (DriverInfo; 0 = nežinoma)
    shift_rpm: float = 0.0  # DriverCarSLShiftRPM
    blink_rpm: float = 0.0  # DriverCarSLBlinkRPM
    redline_rpm: float = 0.0  # DriverCarRedLine
    tire_types: dict = field(default_factory=dict)  # mano mašinos padangos: TireIndex -> „Hard“, „Wet“... (DriverTires)

    @property
    def multiclass(self) -> bool:
        return len(self.classes) > 1

    def tire_wet(self, idx: int, compound: int, declared_wet=None) -> bool | None:
        """Ar mašina idx su padangomis compound (CarIdxTireCompound) važiuoja lietaus padangomis. None = nežinoma.

        DriverTires aprašo tik mano mašiną: kai kurios turi kelis sausus mišinius (IndyCar: Primary, Alternate, Wet),
        todėl kitoms mašinoms 1 laikoma lietaus tik kai trasa paskelbta šlapia (kitaip lietaus padangų dėti negalima)."""
        if compound < 0:
            return None
        d = self.drivers.get(idx)
        if self.tire_types and (idx == self.driver_car_idx or (d is not None and d.car_path and d.car_path == self.car_path)):
            kind = self.tire_types.get(compound, "").lower()
            return None if not kind else "wet" in kind or "rain" in kind
        if compound == 0:
            return False
        return True if compound == 1 and declared_wet else None

    @property
    def has_wets(self) -> bool:
        """Ar mano mašina turi lietaus padangas (nežinoma = taip)."""
        return not self.tire_types or any("wet" in v.lower() or "rain" in v.lower() for v in self.tire_types.values())

    @property
    def track_key(self) -> str:
        """Unikalus trasos + konfigūracijos raktas (trasos žemėlapio failui)."""
        cfg = re.sub(r"[^A-Za-z0-9]+", "_", self.track_config or "").strip("_")
        name = re.sub(r"[^A-Za-z0-9]+", "_", self.track_name or "track").strip("_")
        return f"{self.track_id or name}_{cfg}" if cfg else f"{self.track_id or name}"

    def session_type(self, num: int) -> str:
        s = self.sessions.get(num)
        return s.type if s else "practice"


def _session_type(raw: str) -> str:
    r = (raw or "").lower()
    if "race" in r:
        return "race"
    if "qual" in r:
        return "qualify"
    if "warm" in r:
        return "warmup"
    return "practice"


# Numatytos klasių spalvos, kai iRacing jų neduoda (vienos klasės serijose 0)
_DEFAULT_CLASS_COLORS = (0xFFDA59, 0x33CEFF, 0xFF5888, 0xAE6BFF, 0x53FF77, 0xFF9C3A)


def build_model(data: dict, update: int = -1) -> SessionModel:
    m = SessionModel(update=update)
    wi = data.get("WeekendInfo") or {}
    m.track_name = str(wi.get("TrackDisplayName") or wi.get("TrackName") or "")
    length = str(wi.get("TrackLength") or "0 km")
    m.track_length_m = _num(length) * (1609.344 if "mi" in length else 1000.0)
    m.track_id = int(_num(wi.get("TrackID"), 0))
    m.track_config = str(wi.get("TrackConfigName") or "")
    m.league_id = int(_num(wi.get("LeagueID"), 0))
    m.series_id = int(_num(wi.get("SeriesID"), 0))
    m.subsession_id = int(_num(wi.get("SubSessionID"), 0))
    lim = str((wi.get("WeekendOptions") or {}).get("IncidentLimit") or "")
    m.incident_limit = int(_num(lim, 0)) if lim.strip().isdigit() else 0

    sti = data.get("SplitTimeInfo") or {}
    starts = sorted({float(_num(x.get("SectorStartPct"), -1)) for x in (sti.get("Sectors") or [])
                     if isinstance(x, dict)})
    m.sectors = [v for v in starts if 0.0 <= v < 1.0] or [0.0, 1 / 3, 2 / 3]
    if m.sectors[0] != 0.0:
        m.sectors.insert(0, 0.0)

    di = data.get("DriverInfo") or {}
    m.driver_car_idx = int(_num(di.get("DriverCarIdx"), -1))
    m.driver_user_id = int(_num(di.get("DriverUserID"), 0))
    tank = _num(di.get("DriverCarFuelMaxLtr"), 0.0)
    m.fuel_max_l = tank * (_num(di.get("DriverCarMaxFuelPct"), 1.0) or 1.0)
    m.shift_rpm = max(0.0, _num(di.get("DriverCarSLShiftRPM"), 0.0))
    m.blink_rpm = max(0.0, _num(di.get("DriverCarSLBlinkRPM"), 0.0))
    m.redline_rpm = max(0.0, _num(di.get("DriverCarRedLine"), 0.0))
    for x in di.get("DriverTires") or []:
        if isinstance(x, dict) and x.get("TireCompoundType"):
            m.tire_types[int(_num(x.get("TireIndex"), -1))] = str(x["TireCompoundType"]).strip()
    for d in di.get("Drivers") or []:
        try:
            idx = int(d.get("CarIdx"))
        except (TypeError, ValueError):
            continue
        class_id = int(_num(d.get("CarClassID"), 0))
        car_path = str(d.get("CarPath") or "")
        car_name = str(d.get("CarScreenNameShort") or d.get("CarScreenName") or "")
        drv = Driver(
            idx=idx,
            name=str(d.get("UserName") or ""),
            abbrev=str(d.get("AbbrevName") or ""),
            team=str(d.get("TeamName") or ""),
            number=str(d.get("CarNumber") or ""),
            user_id=int(_num(d.get("UserID"), 0)),
            class_id=class_id,
            class_name=str(d.get("CarClassShortName") or ""),
            class_color=_color(d.get("CarClassColor")),
            class_est_lap=_num(d.get("CarClassEstLapTime"), 0.0),
            car_path=car_path,
            car_name=car_name,
            brand=brand_for(car_path, car_name, str(d.get("CarScreenName") or "")),
            irating=int(_num(d.get("IRating"), 0)),
            license=str(d.get("LicString") or ""),
            is_pace_car=bool(int(_num(d.get("CarIsPaceCar"), 0))),
            is_spectator=bool(int(_num(d.get("IsSpectator"), 0))),
            country=iso_for(d.get("FlairID"), d.get("FlairName") or ""),
            lic_color=_color(d.get("LicColor")) if d.get("LicColor") not in (None, "") else -1,
            car_short=str(d.get("CarScreenNameShort") or car_name or ""),
        )
        m.drivers[idx] = drv
        if not drv.is_pace_car and not drv.is_spectator and class_id not in m.classes:
            m.classes[class_id] = {
                "name": drv.class_name or car_name,
                "color": drv.class_color,
                "est_lap": drv.class_est_lap,
            }
    # Spalvos, kai iRacing jų neduoda
    for i, (cid, c) in enumerate(sorted(m.classes.items(), key=lambda kv: kv[1]["est_lap"] or 1e9)):
        if not c["color"]:
            c["color"] = _DEFAULT_CLASS_COLORS[i % len(_DEFAULT_CLASS_COLORS)]
    for drv in m.drivers.values():
        if drv.class_id in m.classes:
            drv.class_color = m.classes[drv.class_id]["color"]

    si = data.get("SessionInfo") or {}
    for s in si.get("Sessions") or []:
        num = int(_num(s.get("SessionNum"), 0))
        m.sessions[num] = SessionDesc(
            num=num,
            type=_session_type(str(s.get("SessionType") or "")),
            name=str(s.get("SessionName") or ""),
            laps=str(s.get("SessionLaps") or ""),
            results=list(s.get("ResultsPositions") or []),
            rubber=str(s.get("SessionTrackRubberState") or "").strip(),
            time_s=_num(s.get("SessionTime"), 0.0),
        )
    # Starto tvarka: QualifyResultsInfo (iRacing Position čia nuo 0); jei nėra - paskutinės kvalifikacijos rezultatai
    for res in ((data.get("QualifyResultsInfo") or {}).get("Results") or []):
        try:
            m.grid[int(res.get("CarIdx"))] = int(res.get("Position")) + 1
        except (TypeError, ValueError):
            pass
    if not m.grid:
        for desc in sorted(m.sessions.values(), key=lambda d: d.num, reverse=True):
            if desc.type == "qualify" and desc.results:
                for res in desc.results:
                    try:
                        m.grid[int(res.get("CarIdx"))] = int(res.get("Position"))
                    except (TypeError, ValueError):
                        pass
                break
    me = m.drivers.get(m.driver_car_idx)
    m.car_path = me.car_path if me else ""
    return m
