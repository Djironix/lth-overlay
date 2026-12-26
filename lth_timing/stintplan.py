"""Komandos stintų planas ilgoms lenktynėms: tik skaičiavimai (be Qt, be tinklo).

Planas (Plan) - ką žmogus suvedė: lenktynių ilgis, vairuotojai, stintai (vairuotojas, ratai, kuras).
compute() iš jo padaro lentelę su laikais. StintLog iš iRacing duomenų užrašo, kas kiek iš tikrųjų važiavo.
live() sudeda abu: kuris stintas dabar, kada keistis, ir likusią dalį perskaičiuoja nuo esamos vietos.

Visi skaičiai gali ateiti iš tinklo (komandos draugo programa) ar sugadinto failo, todėl į Plan
patenka tik per clean_plan(): tipai, ribos, tekstų ilgis.
"""
from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass, field

MAX_STINTS = 60
MAX_DRIVERS = 12
NAME_LEN = 32
MAX_LAPS = 5000
MAX_VER = 10 ** 9
MIN_STOP_S = 3.0  # trumpiau stovėjus boksuose - pravažiavimas, ne sustojimas
FAIR_SHARE = 0.25  # iRacing: kiekvienas bent ketvirtį lygios dalies ratų

BY = {"fuel": "Full tank", "laps": "Laps", "time": "Time"}


# ---------------------------------------------------------------- reikšmių tikrinimas
def clean_text(v, limit: int = NAME_LEN) -> str:
    """Tik paprastas vienos eilutės tekstas: be valdymo, nematomų ir teksto krypties simbolių."""
    if not isinstance(v, str):
        return ""
    out = []
    for ch in v[:limit * 8]:
        cat = unicodedata.category(ch)
        if cat[0] == "Z" or ch in "\t\r\n":
            ch = " "
        elif cat[0] == "C":  # valdymo, formato (krypties keitimas), surogatai, nepriskirti
            continue
        out.append(ch)
    # vienas raidės ženklas su daug „prilipusių“ akcentų uždengtų kaimynines eilutes
    s, marks = [], 0
    for ch in " ".join("".join(out).split()):
        marks = marks + 1 if unicodedata.category(ch) in ("Mn", "Me") else 0
        if marks <= 2:
            s.append(ch)
    return "".join(s)[:limit].strip()


def clean_num(v, lo: float, hi: float, default=None):
    """Baigtinis skaičius tarp lo ir hi, kitaip default. True / False - ne skaičiai."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return default
    if isinstance(v, float) and not math.isfinite(v):
        return default
    return v if lo <= v <= hi else default


def clean_int(v, lo: int, hi: int, default=None):
    v = clean_num(v, lo, hi)
    return default if v is None else int(v)


# ---------------------------------------------------------------- planas
@dataclass
class Plan:
    ver: int = 0  # didėja su kiekvienu pakeitimu; komandoje laimi didesnis
    uid: str = ""  # atsitiktinis pakeitimo ženklas (kai du žmonės pakeitė vienu metu)
    by: str = ""  # kas paskutinis keitė
    mode: str = "time"  # time - laiko lenktynės, laps - ratų
    length_s: int = 0
    length_laps: int = 0
    lap_s: float = 0.0  # vidutinis rato laikas
    fpl: float = 0.0  # kuras per ratą, l
    tank: float = 0.0  # bakas su mašinos riba, l
    margin: float = 0.5  # atsarga ratais
    pit_s: int = 60  # visas laikas, prarandamas sustojus
    start: int = 0  # starto laikas (epoch, s); 0 - nežinomas
    stint_by: str = "fuel"
    stint_laps: int = 0
    stint_min: int = 0
    min_drive: int = 0  # min. minučių vienam vairuotojui (0 - nėra)
    max_drive: int = 0
    fair: bool = True  # tikrinti iRacing „fair share“
    drivers: list = field(default_factory=list)
    stints: list = field(default_factory=list)  # [vairuotojo nr., ratai (0 - auto), kuras (-1 - auto)]

    def to_dict(self) -> dict:
        d = {k: getattr(self, k) for k in _KEYS}
        d["drivers"] = list(self.drivers)
        d["stints"] = [list(s) for s in self.stints]
        return d

    def copy(self) -> "Plan":
        return clean_plan(self.to_dict())

    @property
    def empty(self) -> bool:
        return not self.stints and not self.drivers and not self.length_s and not self.length_laps

    def newer_than(self, other: "Plan") -> bool:
        """Kuris pakeitimas galioja. Vienodai nusprendžia visi komandos nariai."""
        return (self.ver, self.uid) > (other.ver, other.uid)


_KEYS = ("ver", "uid", "by", "mode", "length_s", "length_laps", "lap_s", "fpl", "tank", "margin", "pit_s", "start",
         "stint_by", "stint_laps", "stint_min", "min_drive", "max_drive", "fair")


def clean_plan(obj) -> Plan:
    """Planas iš nepatikimų duomenų (tinklas, failas): blogi laukai lieka numatyti."""
    p = Plan()
    if not isinstance(obj, dict):
        return p
    g = obj.get
    p.ver = clean_int(g("ver"), 0, MAX_VER, 0)
    p.uid = clean_text(g("uid"), 16)
    p.by = clean_text(g("by"))
    p.mode = "laps" if g("mode") == "laps" else "time"
    p.length_s = clean_int(g("length_s"), 0, 7 * 86400, 0)
    p.length_laps = clean_int(g("length_laps"), 0, MAX_LAPS, 0)
    p.lap_s = round(float(clean_num(g("lap_s"), 5, 3600, 0.0)), 3)
    p.fpl = round(float(clean_num(g("fpl"), 0.01, 500, 0.0)), 3)
    p.tank = round(float(clean_num(g("tank"), 0.1, 2000, 0.0)), 2)
    p.margin = round(float(clean_num(g("margin"), 0, 10, 0.5)), 2)
    p.pit_s = clean_int(g("pit_s"), 0, 3600, 60)
    p.start = clean_int(g("start"), 0, 1 << 40, 0)
    p.stint_by = next((k for k in BY if k == g("stint_by")), "fuel")
    p.stint_laps = clean_int(g("stint_laps"), 0, MAX_LAPS, 0)
    p.stint_min = clean_int(g("stint_min"), 0, 1440, 0)
    p.min_drive = clean_int(g("min_drive"), 0, 10080, 0)
    p.max_drive = clean_int(g("max_drive"), 0, 10080, 0)
    p.fair = g("fair") if isinstance(g("fair"), bool) else True
    if isinstance(g("drivers"), list):
        names = [clean_text(x) for x in g("drivers")[:MAX_DRIVERS]]
        p.drivers = [n or f"Driver {i + 1}" for i, n in enumerate(names)]
    if isinstance(g("stints"), list):
        for s in g("stints")[:MAX_STINTS]:
            if not isinstance(s, (list, tuple)) or len(s) != 3:
                continue
            p.stints.append([clean_int(s[0], 0, MAX_DRIVERS - 1, 0), clean_int(s[1], 0, MAX_LAPS, 0),
                             round(float(clean_num(s[2], 0, 2000, -1.0)), 1)])
    return p


# ---------------------------------------------------------------- vardai
def _name_words(name: str) -> tuple:
    s = unicodedata.normalize("NFKD", clean_text(name, 64).casefold())
    s = "".join(c if c.isalpha() else " " for c in s if not unicodedata.combining(c))
    return tuple(s.split())


def same_name(a: str, b: str) -> bool:
    """„Jonas“ = „Jonas Petraitis2“, „J. Petraitis“ = „Jonas Petraitis“: plane rašoma laisvai, iRacing - pilnai."""
    x, y = _name_words(a), _name_words(b)
    if not x or not y:
        return False
    if x == y:
        return True
    if len(x) > len(y):
        x, y = y, x
    return all(any(w == v or (len(w) == 1 and v.startswith(w)) for v in y) for w in x)


def find_driver(names, name: str) -> int:
    """Vairuotojo numeris plane pagal vardą (-1 - nėra). Tikslus sutapimas svarbiau už dalinį."""
    words = _name_words(name)
    if not words:
        return -1
    for i, n in enumerate(names):
        if _name_words(n) == words:
            return i
    return next((i for i, n in enumerate(names) if same_name(n, name)), -1)


# ---------------------------------------------------------------- skaičiavimas
@dataclass
class Row:
    n: int  # stinto numeris (nuo 1)
    driver: int
    name: str
    start_lap: int  # ratų jau nuvažiuota
    end_lap: int
    start_t: float  # nuo starto, s
    end_t: float
    fuel_in: float  # kiek pilti prieš šį stintą (pirmam - starto kuras)
    auto_laps: bool = True
    auto_fuel: bool = True
    fuel_laps: float | None = None  # kiek ratų leidžia kuras (None - nežinoma)
    state: str = ""  # done, now, next, ""

    @property
    def laps(self) -> int:
        return self.end_lap - self.start_lap

    @property
    def duration(self) -> float:
        return self.end_t - self.start_t


@dataclass
class Result:
    rows: list = field(default_factory=list)
    end_lap: int = 0
    end_t: float = 0.0
    missing_laps: int = 0  # kiek ratų iki finišo planas neuždengia
    more_stops: int = 0
    unused: int = 0  # stintai po finišo
    totals: dict = field(default_factory=dict)  # vairuotojo nr. -> [ratai, sekundės]
    warnings: list = field(default_factory=list)


def full_tank_laps(p: Plan) -> int:
    """Kiek ratų užtenka pilno bako su atsarga (0 - nežinoma)."""
    if p.fpl <= 0 or p.tank <= 0:
        return 0
    return max(1, math.floor(p.tank / p.fpl - p.margin + 1e-6))


def auto_laps(p: Plan) -> int:
    """Stinto ilgis, kai ratai neįrašyti ranka (0 - trūksta duomenų)."""
    full = full_tank_laps(p)
    n = 0
    if p.stint_by == "laps":
        n = p.stint_laps
    elif p.stint_by == "time" and p.lap_s > 0:
        n = max(1, int(p.stint_min * 60 / p.lap_s + 1e-6)) if p.stint_min else 0
    n = n or full
    return min(n, full) if full else n


def laps_to_flag(p: Plan, t: float, lap: int, pct: float = 0.0) -> int | None:
    """Kiek dar kartų bus kirsta linija iki finišo (None - ilgis nežinomas)."""
    if p.mode == "laps":
        return max(0, p.length_laps - lap) if p.length_laps else None
    if not p.length_s or p.lap_s <= 0:
        return None
    if t >= p.length_s:
        return 0
    return min(MAX_LAPS, max(1, math.ceil((p.length_s - t) / p.lap_s + pct - 1e-6)))


def needs(p: Plan) -> list:
    """Ko trūksta, kad būtų galima skaičiuoti (tekstai laukams)."""
    out = []
    if (p.mode == "time" and not p.length_s) or (p.mode == "laps" and not p.length_laps):
        out.append("race length")
    if p.lap_s <= 0 and (p.mode == "time" or p.stint_by == "time"):
        out.append("lap time")
    if auto_laps(p) <= 0:
        if p.stint_by == "laps":
            out.append("stint laps")
        elif p.stint_by == "time":
            out.append("stint minutes")
        else:
            out += [n for n, v in (("fuel per lap", p.fpl), ("tank size", p.tank)) if v <= 0]
    if not p.drivers:
        out.append("drivers")
    return out


def _name(p: Plan, i: int) -> str:
    return p.drivers[i] if 0 <= i < len(p.drivers) else "?"


def compute(p: Plan, first: int = 0, lap0: int = 0, t0: float = 0.0, left0: float = 0.0) -> Result:
    """Plano lentelė nuo stinto first, kuris prasideda po lap0 ratų, praėjus t0 s, su left0 l kuro bake."""
    res = Result()
    base = auto_laps(p)
    lap, t, left = int(lap0), float(t0), max(0.0, left0)
    for i in range(first, len(p.stints)):
        d, hand, fuel = p.stints[i]
        togo = laps_to_flag(p, t, lap)
        if togo == 0:
            res.unused = len(p.stints) - i
            break
        n = hand or base
        if n <= 0:
            break
        if togo is not None:
            n = min(n, togo)
        fuel_in, fuel_laps = 0.0, None
        if p.fpl > 0:
            if fuel >= 0:
                fuel_in = fuel
            else:  # tiek, kiek reikia šiam stintui su atsarga
                want = (n + p.margin) * p.fpl
                fuel_in = max(0.0, (min(want, p.tank) if p.tank > 0 else want) - left)
            have = left + fuel_in
            if p.tank > 0:
                have = min(have, p.tank)
            fuel_laps = have / p.fpl
            left = max(0.0, have - n * p.fpl)
        res.rows.append(Row(i + 1, d, _name(p, d), lap, lap + n, t, t + n * p.lap_s, fuel_in, not hand, fuel < 0,
                            fuel_laps))
        lap += n
        t += n * p.lap_s
        res.end_lap, res.end_t = lap, t
        t += p.pit_s
    _finish(p, res, lap, t)
    return res


def _finish(p: Plan, res: Result, lap: int, t: float):
    """Suma pagal vairuotoją ir įspėjimai."""
    togo = laps_to_flag(p, t, lap) if not res.unused else 0
    if res.rows and togo:
        res.missing_laps = togo
        base = auto_laps(p)
        res.more_stops = _stops_for(p, lap, t, base) if base > 0 else 0
    for r in res.rows:
        tot = res.totals.setdefault(r.driver, [0, 0.0])
        tot[0] += r.laps
        tot[1] += r.duration
    res.warnings = _warnings(p, res)


def _stops_for(p: Plan, lap: int, t: float, base: int) -> int:
    n = 0
    while n < MAX_STINTS:
        togo = laps_to_flag(p, t, lap)
        if not togo:
            break
        k = min(base, togo)
        lap, t, n = lap + k, t + k * p.lap_s + p.pit_s, n + 1
    return n


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _mins(s: float) -> str:
    m = int(round(s / 60))
    return f"{m // 60} h {m % 60:02d} min" if m >= 60 else f"{m} min"


def _warnings(p: Plan, res: Result) -> list:
    out = []
    if res.missing_laps:
        more = f"Add {_plural(res.more_stops, 'more stint')}" if res.more_stops else "Add a stint"
        out.append(f"Plan ends {_plural(res.missing_laps, 'lap')} early. {more}")
    if res.unused:
        a, b = len(p.stints) - res.unused + 1, len(p.stints)
        out.append(f"Stint {a} is after the finish" if a == b else f"Stints {a}-{b} are after the finish")
    for r in res.rows:
        if r.state == "done" or r.fuel_laps is None:
            continue
        if r.fuel_laps + 1e-6 < r.laps:
            out.append(f"Stint {r.n}: fuel for {int(r.fuel_laps)} of {_plural(r.laps, 'lap')}")
    if res.missing_laps or not res.rows or len(p.drivers) < 1:
        return out  # vairuotojų laikus vertinam tik kai planas pilnas
    total = sum(v[0] for v in res.totals.values())
    fair = math.ceil(FAIR_SHARE * total / len(p.drivers) - 1e-9) if p.fair and len(p.drivers) > 1 else 0
    for i, name in enumerate(p.drivers):
        laps, secs = res.totals.get(i, (0, 0.0))
        if fair and laps < fair:
            out.append(f"{name}: {_plural(laps, 'lap')}, fair share is {fair}")
        if p.lap_s <= 0:
            continue
        if p.min_drive and secs < p.min_drive * 60 - 1:
            out.append(f"{name}: {_mins(secs)}, minimum is {_mins(p.min_drive * 60)}")
        if p.max_drive and secs > p.max_drive * 60 + 1:
            out.append(f"{name}: {_mins(secs)}, maximum is {_mins(p.max_drive * 60)}")
    return out


# ---------------------------------------------------------------- pildymas ir taisymas ranka
def fill(p: Plan) -> bool:
    """Sudeda stintus iki finišo: vairuotojai iš eilės. False - trūksta duomenų (žr. needs)."""
    base = auto_laps(p)
    if base <= 0 or not p.drivers or laps_to_flag(p, 0.0, 0) is None:
        return False
    n = min(MAX_STINTS, _stops_for(p, 0, 0.0, base))
    p.stints = [[i % len(p.drivers), 0, -1.0] for i in range(n)]
    return True


def add_stint(p: Plan):
    if len(p.stints) >= MAX_STINTS or not p.drivers:
        return
    last = p.stints[-1][0] if p.stints else -1
    p.stints.append([(last + 1) % len(p.drivers), 0, -1.0])


def move_stint(p: Plan, i: int, step: int):
    j = i + step
    if 0 <= i < len(p.stints) and 0 <= j < len(p.stints):
        p.stints[i], p.stints[j] = p.stints[j], p.stints[i]


def remove_driver(p: Plan, i: int):
    """Pašalina vairuotoją; jo stintus perima kiti iš eilės."""
    if not 0 <= i < len(p.drivers):
        return
    del p.drivers[i]
    n = len(p.drivers)
    k = 0
    for s in p.stints:
        if s[0] == i:
            s[0] = k % n if n else 0
            k += 1
        elif s[0] > i:
            s[0] -= 1


def move_driver(p: Plan, i: int, step: int):
    """Sukeičia vairuotojus vietomis kartu su jų stintais (kas pradeda pirmas)."""
    j = i + step
    if 0 <= i < len(p.drivers) and 0 <= j < len(p.drivers):
        p.drivers[i], p.drivers[j] = p.drivers[j], p.drivers[i]


# ---------------------------------------------------------------- kas iš tikrųjų važiavo
@dataclass
class Actual:
    name: str
    start_lap: int
    start_t: float
    end_lap: int | None = None
    end_t: float | None = None


class StintLog:
    """Tikri stintai iš iRacing: stintas baigiasi sustojus boksuose (arba pasikeitus vairuotojui)."""

    def __init__(self):
        self.key = None  # kurios lenktynės
        self.items = []
        self._pit = None  # (ratas, laikas) įvažiavus į boksus

    @property
    def current(self) -> Actual | None:
        return self.items[-1] if self.items and self.items[-1].end_lap is None else None

    @property
    def whole(self) -> bool:
        """Ar matėm lenktynes nuo pradžios (tada stinto numeris tikras)."""
        return bool(self.items) and self.items[0].start_lap <= 1

    def feed(self, key, t: float, lap: int, name: str, in_pit: bool, stopped_s: float | None) -> bool:
        """Kviečiama ~1 k./s tik lenktynių metu. stopped_s - kiek stovėjo per paskutinį sustojimą
        (None - nežinoma). Grąžina True, jei sąrašas pasikeitė."""
        if key != self.key:
            self.key, self.items, self._pit = key, [], None
        name = clean_text(name, 64)
        cur = self.current
        if cur is None:
            if len(self.items) >= MAX_STINTS * 2:
                return False
            self.items.append(Actual(name, 0 if lap <= 1 else lap, 0.0 if lap <= 1 else t))
            return True
        if in_pit:
            if self._pit is None:
                self._pit = (lap, t)
            return False
        pit, self._pit = self._pit, None
        changed = bool(name) and name != cur.name
        if pit is not None and lap > 0 and (changed or (stopped_s if stopped_s is not None else t - pit[1] - 25)
                                            >= MIN_STOP_S):
            return self._next(name or cur.name, pit[0], pit[1], lap, t)
        if changed:
            if not cur.name or lap - cur.start_lap <= 1:  # iRacing naują vardą kartais parodo jau išvažiavus
                cur.name = name
                return True
            return self._next(name, lap, t, lap, t)
        return False

    def _next(self, name, end_lap, end_t, lap, t) -> bool:
        cur = self.current
        cur.end_lap, cur.end_t = max(end_lap, cur.start_lap), max(end_t, cur.start_t)
        if len(self.items) < MAX_STINTS * 2:
            self.items.append(Actual(name, lap, t))
        return True

    def to_dict(self) -> dict:
        return {"key": self.key, "items": [[a.name, a.start_lap, round(a.start_t, 1), a.end_lap,
                                            None if a.end_t is None else round(a.end_t, 1)] for a in self.items]}

    def load(self, obj):
        """Programą paleidus iš naujo lenktynių viduryje sąrašas tęsiamas."""
        if not isinstance(obj, dict) or not isinstance(obj.get("key"), str) or not isinstance(obj.get("items"), list):
            return
        items = []
        for x in obj["items"][:MAX_STINTS * 2]:
            if not isinstance(x, list) or len(x) != 5:
                return
            a = Actual(clean_text(x[0], 64), clean_int(x[1], 0, MAX_LAPS), clean_num(x[2], 0, 1e7),
                       clean_int(x[3], 0, MAX_LAPS), clean_num(x[4], 0, 1e7))
            if a.start_lap is None or a.start_t is None or (a.end_lap is None and x is not obj["items"][-1]):
                return
            items.append(a)
        self.key, self.items, self._pit = obj["key"], items, None


@dataclass
class Now:
    t: float  # nuo starto, s
    lap: int  # užbaigti ratai
    pct: float = 0.0  # kur rate
    name: str = ""  # kas vairuoja
    in_pit: bool = False
    fuel: float | None = None
    fpl: float | None = None  # tikros sąnaudos (None - iš plano)


@dataclass
class Live:
    result: Result  # visa lentelė: buvę stintai - tikri, likę - perskaičiuoti
    index: int = -1  # dabartinis stintas (rows indeksas)
    swap_laps: int | None = None  # None - iki finišo nebestojama
    swap_s: float | None = None
    diff_laps: int = 0  # kiek ratų ilgesnis (+) / trumpesnis (-) nei plane
    in_pit: bool = False
    next_name: str = ""
    same_driver: bool = False  # kitas stintas - tas pats vairuotojas (tik sustojimas)
    fuel_in: float | None = None  # kiek pilti per kitą sustojimą


def _locate(p: Plan, rows: list, log: StintLog, now: Now) -> int:
    """Kuris plano stintas vyksta dabar."""
    done = sum(1 for a in log.items if a.end_lap is not None)
    if log.whole or not rows:
        return min(done, max(0, len(rows) - 1))
    # programa paleista lenktynių viduryje: pagal ratą, o jei šalia yra šio vairuotojo stintas - jis
    i = next((k for k, r in enumerate(rows) if now.lap < r.end_lap), len(rows) - 1)
    d = find_driver(p.drivers, now.name)
    if d >= 0 and rows[i].driver != d:
        near = [k for k in (i - 1, i + 1) if 0 <= k < len(rows) and rows[k].driver == d]
        if near:
            i = near[0]
    return i


def live(p: Plan, log: StintLog, now: Now) -> Live:
    """Planas šią akimirką: kas dabar, kada keistis, ir likęs planas nuo tikros vietos."""
    base = compute(p)
    if not base.rows:
        return Live(base)
    i = _locate(p, base.rows, log, now)
    plan_row = base.rows[i]
    cur = log.current
    start_lap = min(cur.start_lap, now.lap) if cur else plan_row.start_lap
    start_t = min(cur.start_t, now.t) if cur else plan_row.start_t
    if not log.whole and cur is not None and plan_row.start_lap < start_lap:  # stinto pradžios nematėm
        start_lap, start_t = plan_row.start_lap, min(plan_row.start_t, now.t)
    pct = min(1.0, max(0.0, now.pct))
    togo = laps_to_flag(p, now.t, now.lap, pct)
    d, hand, _ = p.stints[i]
    fpl = now.fpl if now.fpl and now.fpl > 0 else p.fpl
    by_fuel = None
    if now.fuel is not None and fpl > 0:
        by_fuel = now.lap + max(0, math.floor(now.fuel / fpl - p.margin + pct + 1e-6))
    want = start_lap + (hand or auto_laps(p))
    if by_fuel is not None:
        want = by_fuel if not hand and p.stint_by == "fuel" else min(want, by_fuel)
    end = max(want, now.lap if now.in_pit else now.lap + 1)
    last = togo is not None and end >= now.lap + togo
    if last:
        end = now.lap + togo
    to_go_s = max(0.0, end - now.lap - pct) * p.lap_s
    left = 0.0
    if now.fuel is not None and fpl > 0:
        left = max(0.0, now.fuel - max(0.0, end - now.lap - pct) * fpl)
    elif plan_row.fuel_laps is not None:
        left = max(0.0, (plan_row.fuel_laps - (end - start_lap)) * p.fpl)
    rest = compute(p, i + 1, end, now.t + to_go_s + p.pit_s, left) if not last else Result()

    rows = _done_rows(p, base, log, i, start_lap, start_t)
    ti = find_driver(p.drivers, now.name) if now.name else -1
    row = Row(i + 1, ti if ti >= 0 else d, now.name if now.name and ti < 0 else _name(p, ti if ti >= 0 else d),
              start_lap, end, start_t, now.t + to_go_s, plan_row.fuel_in, plan_row.auto_laps, plan_row.auto_fuel,
              None, "now")
    if now.fuel is not None and fpl > 0:
        row.fuel_laps = (now.lap + pct - start_lap) + now.fuel / fpl
    rows.append(row)
    if rest.rows:
        rest.rows[0].state = "next"
    res = Result(rows + rest.rows, rest.end_lap or end, rest.end_t or row.end_t, rest.missing_laps, rest.more_stops,
                 rest.unused if not last else len(p.stints) - i - 1)
    if not last and not rest.rows and togo is not None:  # tai paskutinis plano stintas, o finišas dar ne čia
        t_next = now.t + to_go_s + p.pit_s
        res.missing_laps = laps_to_flag(p, t_next, end) or 0
        res.more_stops = _stops_for(p, end, t_next, auto_laps(p)) if auto_laps(p) > 0 else 0
    for r in res.rows:
        tot = res.totals.setdefault(r.driver, [0, 0.0])
        tot[0] += r.laps
        tot[1] += r.duration
    res.warnings = _warnings(p, res)
    out = Live(res, len(rows) - 1, in_pit=now.in_pit)
    if not last:
        out.swap_laps = end - now.lap
        out.swap_s = to_go_s if p.lap_s > 0 else None
        if by_fuel is not None or hand:
            out.diff_laps = end - (start_lap + plan_row.laps)
    if rest.rows:
        nx = rest.rows[0]
        out.next_name, out.same_driver, out.fuel_in = nx.name, nx.driver == row.driver, nx.fuel_in
    return out


def _done_rows(p: Plan, base: Result, log: StintLog, i: int, start_lap: int, start_t: float) -> list:
    """Buvę stintai: tikri, jei matėm nuo pradžios, kitaip - kaip buvo plane."""
    if log.whole:
        out = []
        for k, a in enumerate(x for x in log.items if x.end_lap is not None):
            d = find_driver(p.drivers, a.name)
            if k >= i:  # daugiau sustojimų nei plane: perteklius priskiriamas paskutiniam
                break
            out.append(Row(k + 1, d if d >= 0 else -1, _name(p, d) if d >= 0 else (a.name or "?"), a.start_lap,
                           a.end_lap, a.start_t, a.end_t, 0.0, state="done"))
        return out
    out = []
    for r in base.rows[:i]:
        r.state = "done"
        r.end_lap = min(r.end_lap, start_lap)
        r.start_lap = min(r.start_lap, r.end_lap)
        r.end_t = min(r.end_t, start_t)
        r.start_t = min(r.start_t, r.end_t)
        out.append(r)
    return out


def demo_plan() -> Plan:
    """Peržiūroms be iRacing."""
    p = clean_plan({"mode": "time", "length_s": 6 * 3600, "lap_s": 107.4, "fpl": 3.12, "tank": 104.0, "pit_s": 62,
                    "drivers": ["Jonas Petraitis", "Mantas Kazlauskas", "Tomas Jankauskas"]})
    fill(p)
    return p


def demo_live(p: Plan) -> Live:
    log = StintLog()
    log.key = "demo"
    r = compute(p).rows
    log.items = [Actual(p.drivers[0], 0, 0.0, r[0].end_lap, r[0].end_t),
                 Actual(p.drivers[1], r[0].end_lap, r[1].start_t)]
    lap = r[1].end_lap - 6
    return live(p, log, Now(r[1].end_t - 6.4 * p.lap_s, lap - 1, 0.6, p.drivers[1], False, (6.4 + p.margin + 0.2)
                            * p.fpl, p.fpl))
