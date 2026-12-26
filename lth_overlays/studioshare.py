"""Studio dalinimasis: .lthstudio failas (zip) su visa stream išvaizda.

  studio.json          tema, spalvos, tekstai, elementų vietos ir stiliai, kamera, juosta, tikslas
  logo.<ext>           savas logotipas
  media/<scena>.<ext>  savos nuotraukos ir video

Į failą niekada nepatenka: Streamlabs nuorodos ir žetonas, OBS slaptažodis ir kelias, kameros įrenginys, kas dabar eteryje,
surinkta suma. Gavėjas jų ir nekeičia; „Main screen“ (rodo visą monitorių) importu irgi neįjungiama.

Failas - iš svetimo žmogaus: imami tik žinomi laukai, tikrinami tipai ir ribos, o failų rūšis - pagal turinį."""
from __future__ import annotations

import copy
import json
import math
import os
import re
import shutil
import threading
import time
import zipfile
from dataclasses import dataclass, field

from lth_timing import VERSION

from .log import log_exc
from .streampkg import (BAR_ITEMS, CHUNK, LOGO_MAX, MEDIA_DEFAULTS, MEDIA_MAX, SCENES, UploadError, check_studio_state,
                        defaults, file_error, load_themes, sniff_image, sniff_media)

EXT = ".lthstudio"
FORMAT = 1
MAX_JSON = 1 << 20
MAX_ITEMS = 40  # laisvų tekstų ir overlay'ų vienoje scenoje
UNDO_FILE = "studio_undo" + EXT
SPARE = 200 * 1024 * 1024  # tiek vietos diske turi likti
NOT_OURS = "This is not an LTH Studio file"
DAMAGED = "The file is damaged. Ask for it again"
_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
_ID = re.compile(r"(?!__)[A-Za-z0-9_-]{1,40}")
_MEMBER = re.compile(rf"media/({'|'.join(SCENES)})\.[a-z0-9]{{2,5}}")
_PALETTE = ("bg", "bg2", "fg", "dim", "accent", "accent2", "x1", "x2", "x3")
_CORNERS, _SIZES = ("tl", "tr", "bl", "br"), ("s", "m", "l")


# ---------------------------------------------------------------- laukų valymas
def _text(v, n: int) -> str | None:
    if not isinstance(v, str):
        return None
    v = "".join(c for c in v if c >= " " and not "\ud800" <= c <= "\udfff" and c != "\x7f")
    return v[:n]


def _number(v, lo: float, hi: float):
    ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    return v if ok and lo <= v <= hi else None


def _colour(v) -> str | None:
    return v if isinstance(v, str) and (v == "" or _COLOUR.fullmatch(v)) else None


def _one_of(v, options):
    return v if isinstance(v, str) and v in options else None


def _bool(v):
    return v if isinstance(v, bool) else None


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _pick(d, **rules) -> dict:
    """Žinomi laukai, kurių reikšmė tinka (taisyklė grąžina None - laukas praleidžiamas)."""
    d = _dict(d)
    out = {k: rule(d[k]) for k, rule in rules.items() if k in d}
    return {k: v for k, v in out.items() if v is not None}


def _socials(v):
    return [t for t in (_text(x, 100) for x in v[:6]) if t is not None] if isinstance(v, list) else None


def _rect(v):
    if not (isinstance(v, list) and len(v) == 4):
        return None
    r = [_number(v[0], -10000, 10000), _number(v[1], -10000, 10000), _number(v[2], 1, 10000), _number(v[3], 1, 10000)]
    return None if None in r else r


def _place(v) -> dict:
    def pos(x):
        return _number(x, -10000, 10000)
    return _pick(v, x=pos, y=pos, s=lambda x: _number(x, 0.05, 20), hidden=_bool, rect=_rect)


def _look(v) -> dict:
    return _pick(v, color=_colour, accent=_colour, panel=_colour, panelA=lambda x: _number(x, 0, 1),
                 font=lambda x: x if isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9 ]{0,40}", x) else None,
                 opacity=lambda x: _number(x, 0, 1), dir=lambda x: _one_of(x, ("row", "col", "")))


def _by_id(v, clean, most: int) -> dict:
    out = {}
    for k, x in list(_dict(v).items())[:most]:
        if isinstance(k, str) and _ID.fullmatch(k):
            x = clean(x)
            if x:
                out[k] = x
    return out


def _item(v) -> dict | None:
    """Laisvas tekstas arba LTH overlay'us."""
    v = _dict(v)
    if not (isinstance(v.get("id"), str) and _ID.fullmatch(v["id"])):
        return None
    if "w" not in v:
        return {"id": v["id"], "text": _text(v.get("text", ""), 500) or ""}
    from .registry import BY_NAME
    w = v["w"] if isinstance(v["w"], str) else ""
    w = w if w in BY_NAME else w.split("__")[0]  # siuntėjo kopija (Duplicate), kurios čia nėra - pats overlay'us
    if w not in BY_NAME:
        return None

    def px(x):
        return _number(x, 1, 9999)
    return {"id": v["id"], "w": w, **_pick(v, name=lambda x: _text(x, 60), nw=px, nh=px, lw=px)}


def _items(v) -> list:
    out = {}
    for x in (v if isinstance(v, list) else [])[:MAX_ITEMS]:
        x = _item(x)
        if x is not None:
            out.setdefault(x["id"], x)
    return list(out.values())


def _per_scene(v, clean) -> dict:
    out = {sc: clean(x) for sc, x in _dict(v).items() if sc in SCENES}
    return {sc: x for sc, x in out.items() if x}


def clean(d) -> dict:
    """Studio skyriai iš svetimo failo: lieka tik žinomi laukai su tinkamomis reikšmėmis."""
    d = _dict(d)
    names = tuple(defaults()["texts"])
    out = {
        "brand": _pick(d.get("brand"), title=lambda x: _text(x, 80), subtitle=lambda x: _text(x, 120), accent=_colour,
                       accent2=_colour, socials=_socials,
                       palette=lambda x: {k: c for k, c in _pick(x, **dict.fromkeys(_PALETTE, _colour)).items() if c}),
        "texts": _pick(d.get("texts"), **dict.fromkeys(names, lambda x: _text(x, 300))),
        "camera": _pick(d.get("camera"), show=_bool, mirror=_bool, corner=lambda x: _one_of(x, _CORNERS),
                        size=lambda x: _one_of(x, _SIZES), name=lambda x: _text(x, 60)),
        "bar": _pick(d.get("bar"), show=_bool, socials=_bool, brand=_bool, pos=lambda x: _one_of(x, ("top", "bottom")),
                     items=lambda x: [i for i in BAR_ITEMS if i in x] if isinstance(x, list) else None),
        "goal": _pick(d.get("goal"), title=lambda x: _text(x, 80), currency=lambda x: _text(x, 8),
                      target=lambda x: _number(x, 0, 1e9)),
        "layout": _per_scene(d.get("layout"), lambda x: _by_id(x, _place, 100)),
        "style": _by_id(d.get("style"), _look, 300),
        "custom": _per_scene(d.get("custom"), _items),
        "media": _per_scene(d.get("media"), lambda x: _pick(
            x, fit=lambda f: _one_of(f, ("cover", "contain")), loop=_bool, sound=_bool, graphics=_bool,
            volume=lambda n: _number(n, 0, 1))),
    }
    if isinstance(d.get("theme"), str) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", d["theme"]):
        out["theme"] = d["theme"]
    return out


# ---------------------------------------------------------------- failas
def exported(state: dict) -> dict:
    """Studio būsenos dalis, kuria galima dalintis. Praeina tą patį valymą kaip gaunama iš svetimo failo."""
    return clean(copy.deepcopy(state))


@dataclass
class StudioFile:
    path: str
    state: dict
    logo: str = ""  # zip nario vardas
    media: dict = field(default_factory=dict)  # scena -> zip nario vardas
    size: int = 0  # logotipas ir medija, baitais
    left_out: tuple = ()  # scenos, kurių medija siuntėjas į failą neįdėjo
    exact: bool = False  # „Undo“ kopija: ko joje nėra, to ir neturėjo būti


def media_files(pkg) -> dict:
    """{scena: kelias} - savos nuotraukos ir video."""
    found = {sc: pkg.media_file(sc) for sc in SCENES}
    return {sc: f[0] for sc, f in found.items() if f}


def media_size(pkg) -> int:
    total = 0
    for p in media_files(pkg).values():
        try:
            total += os.path.getsize(p)
        except OSError:
            pass
    return total


def own_logo(pkg) -> str:
    """Savo logotipo kelias; "" - rodomas pavyzdys."""
    p = pkg.logo_file() if pkg.get("brand.logo") else ""
    return p if p and sniff_file(p) else ""


def sniff_file(path: str) -> str:
    try:
        with open(path, "rb") as fh:
            return sniff_image(fh.read(16)) or ""
    except OSError:
        return ""


def snapshot(pkg, media: bool = True, exact: bool = False) -> dict:
    """Viskas, ko reikia rašyti failą (UI gija; pats rašymas - fone)."""
    files = media_files(pkg)
    return {"state": copy.deepcopy(pkg.state), "logo": own_logo(pkg), "media": files if media else {},
            "left_out": [] if media else sorted(files), "exact": exact}


def write(path: str, snap: dict):
    """Įrašo .lthstudio. Pusiau įrašyto failo nelieka. Klaida - UploadError."""
    tmp = path + ".part"
    try:
        need = sum(os.path.getsize(p) for p in (*snap["media"].values(), *([snap["logo"]] if snap["logo"] else [])))
        if need + SPARE > shutil.disk_usage(os.path.dirname(os.path.abspath(path))).free:
            raise UploadError("Not enough disk space")
        doc = {"lth_studio": FORMAT, "app": VERSION, "left_out": snap["left_out"], "exact": snap["exact"],
               "state": exported(snap["state"])}
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
            z.writestr("studio.json", json.dumps(doc, ensure_ascii=False, indent=1), zipfile.ZIP_DEFLATED)
            if snap["logo"]:
                z.write(snap["logo"], f"logo.{sniff_file(snap['logo'])}")
            for sc, p in snap["media"].items():
                z.write(p, f"media/{sc}{os.path.splitext(p)[1].lower()}")
        os.replace(tmp, path)
    except OSError as e:
        raise UploadError(file_error(e)) from None
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def read(path: str) -> StudioFile:
    """Failo turinys (medija dar neskaitoma). Netinkamas - UploadError su tekstu žmogui."""
    try:
        if os.path.getsize(path) > MEDIA_MAX * len(SCENES) + LOGO_MAX + MAX_JSON:
            raise UploadError("The file is too big")
        with zipfile.ZipFile(path) as z:
            infos = {i.filename: i for i in z.infolist()[:64]}
            if "studio.json" not in infos:
                raise UploadError(NOT_OURS)
            with z.open("studio.json") as fh:
                raw = fh.read(MAX_JSON + 1)
            doc = json.loads(raw.decode("utf-8")) if len(raw) <= MAX_JSON else None
    except UploadError:
        raise
    except OSError as e:
        raise UploadError(file_error(e)) from None
    except Exception as e:  # noqa: BLE001 - sugadintam failui zipfile ir zlib meta daug įvairių klaidų
        raise UploadError(NOT_OURS if isinstance(e, zipfile.BadZipFile) else DAMAGED) from None
    if not isinstance(doc, dict) or not isinstance(doc.get("lth_studio"), int) or not isinstance(doc.get("state"), dict):
        raise UploadError(NOT_OURS)
    if doc["lth_studio"] > FORMAT:
        raise UploadError("This file is from a newer version. Update LTH Overlays first")
    out = StudioFile(path, clean(doc["state"]), exact=doc.get("exact") is True)
    left = doc.get("left_out")
    out.left_out = tuple(sc for sc in SCENES if isinstance(left, list) and sc in left)
    for name, info in infos.items():
        m = _MEMBER.fullmatch(name)
        if m:
            out.media[m.group(1)] = name
        elif re.fullmatch(r"logo\.(png|jpg|gif|webp)", name):
            out.logo = name
        else:
            continue
        out.size += info.file_size
    return out


def _extract(z, name: str, limit: int, fd: int, sniff):
    """Zip narys -> laikinas failas, ne daugiau kaip limit baitų (antraštėje nurodytu dydžiu netikima)."""
    got, found = 0, None
    with os.fdopen(fd, "wb") as out, z.open(name) as fh:
        while True:
            chunk = fh.read(CHUNK)
            if not chunk:
                break
            if not got:
                found = sniff(chunk)
                if not found:
                    raise UploadError("The file has a picture or video that can't be used")
            got += len(chunk)
            if got > limit:
                raise UploadError("A picture or video in the file is too big")
            out.write(chunk)
    if not found:
        raise UploadError(DAMAGED)
    return found


class Staged:
    """Iš failo išimti logotipas ir medija (laikini failai programos aplanke), dar neįdiegti."""

    def __init__(self):
        self.logo = None  # (laikinas failas, plėtinys)
        self.media = {}  # scena -> (laikinas failas, rūšis, plėtinys)

    def drop(self):
        for t in (*([self.logo] if self.logo else ()), *self.media.values()):
            try:
                os.remove(t[0])
            except OSError:
                pass  # jau įdiegtas arba dar užrakintas


def stage(pkg, f: StudioFile, me: bool) -> Staged:
    out = Staged()
    try:
        if f.size * 2 + media_size(pkg) + SPARE > shutil.disk_usage(pkg.dir).free:
            raise UploadError("Not enough disk space")
        with zipfile.ZipFile(f.path) as z:
            if f.logo and me:
                fd, tmp = pkg._tmp(".stream_logo_")
                out.logo = (tmp, "")
                out.logo = (tmp, _extract(z, f.logo, LOGO_MAX, fd, sniff_image))
            for sc, name in f.media.items():
                fd, tmp = pkg._tmp(".stream_media_")
                out.media[sc] = (tmp, "", "")
                out.media[sc] = (tmp, *_extract(z, name, MEDIA_MAX, fd, sniff_media))
        return out
    except UploadError:
        out.drop()
        raise
    except OSError as e:
        out.drop()
        raise UploadError(file_error(e)) from None
    except Exception:  # noqa: BLE001 - sugadintas zip
        out.drop()
        raise UploadError(DAMAGED) from None


def merged(pkg, f: StudioFile, me: bool) -> dict:
    """Nauja būsena: išvaizda iš failo, o ryšiai, kamera, eteris ir surinkta suma - kaip buvo. me - ir kanalo dalys."""
    old, new = pkg.state, f.state
    base = defaults()
    out = {}
    if new.get("theme") in {t["id"] for t in load_themes()}:
        out["theme"] = new["theme"]
    brand = dict(old.get("brand") or {})
    brand.update({k: new["brand"].get(k, base["brand"][k]) for k in ("accent", "accent2", "palette")})
    camera = {**(old.get("camera") or {}), **{k: v for k, v in new["camera"].items() if k != "name"}}
    if me:
        brand.update({k: new["brand"][k] for k in ("title", "subtitle", "socials") if k in new["brand"]})
        camera["name"] = new["camera"].get("name", camera.get("name", ""))
        out["goal"] = {**(old.get("goal") or {}), **new["goal"]}
    out.update(brand=brand, camera=camera, texts={**base["texts"], **new["texts"]}, bar={**base["bar"], **new["bar"]},
               layout=new["layout"], style=new["style"], custom=new["custom"])
    return out


def install(pkg, f: StudioFile, staged: Staged, me: bool):
    """Įdiegia (UI gija): failai į vietas, tada visa būsena vienu pakeitimu."""
    new = check_studio_state(merged(pkg, f, me))
    old_media = {sc: m for sc, m in (pkg.get("media") or {}).items() if isinstance(m, dict)}
    keep = set(f.left_out)
    media = {sc: m for sc, m in old_media.items() if sc in keep}
    gone = []
    for sc in SCENES:
        if sc in staged.media:
            tmp, kind, ext = staged.media[sc]
            name = pkg._install(tmp, f"stream_media_{sc}", ext)
            media[sc] = {**MEDIA_DEFAULTS, **f.state["media"].get(sc, {}), "file": f"{name}?{pkg._stamp()}", "kind": kind}
        elif sc in old_media and sc not in keep:
            gone.append(f"stream_media_{sc}")
    if staged.logo:
        name = pkg._install(staged.logo[0], "stream_logo", staged.logo[1])
        new["brand"]["logo"] = f"{name}?{pkg._stamp()}"
    elif me and f.exact and new["brand"].get("logo"):
        new["brand"]["logo"] = ""
        gone.append("stream_logo")
    new["media"] = media
    pkg.replace(new)
    for stem in gone:
        pkg._remove_files(stem)


# ---------------------------------------------------------------- eiga
def undo_path(pkg) -> str:
    return os.path.join(pkg.dir, UNDO_FILE)


def can_undo(pkg) -> bool:
    return os.path.isfile(undo_path(pkg))


def load(pkg, f: StudioFile, me: bool = True, undo: bool = False):
    """Visas importas (ne UI gijoje). Prieš keičiant dabartinė Studio išsaugoma; nepavykus - niekas nepakeista."""
    staged = stage(pkg, f, me)
    path = undo_path(pkg)
    try:
        if not undo:
            write(path, pkg.call_in_gui(lambda: snapshot(pkg, exact=True)))
        pkg.call_in_gui(lambda: install(pkg, f, staged, me), 60.0)
        if undo:
            _remove(path)
    except OSError as e:
        raise UploadError(file_error(e)) from None
    finally:
        staged.drop()


def _remove(path: str):
    for wait in (0.1, 0.3, 1.0, None):  # Windows: ką tik perskaitytą failą dar gali laikyti antivirusas
        try:
            return os.remove(path)
        except FileNotFoundError:
            return None
        except OSError:
            if wait is None:
                log_exc("studio_undo", "Studio undo file not removed")
                return None
            time.sleep(wait)


def in_background(fn, done):
    """fn() fone; done(klaida) - tekstas žmogui, "" - pavyko. done kviečiama iš tos pačios gijos (siųsk Signal)."""
    def run():
        err = ""
        try:
            fn()
        except UploadError as e:
            err = str(e)
        except Exception:  # noqa: BLE001
            log_exc("studio_share", "Studio file failed")
            err = "Something went wrong. Try again"
        try:
            done(err)
        except RuntimeError:
            pass  # langas jau uždarytas
    t = threading.Thread(target=run, name="lth-studio-file", daemon=True)
    t.start()
    return t


def summary(f: StudioFile) -> str:
    """„Trackmap Gold · 5 overlays, 2 texts · 1 video · logo“"""
    st = f.state
    items = [x for xs in st["custom"].values() for x in xs]
    n_w = sum("w" in x for x in items)
    names = {t["id"]: t["name"] for t in load_themes()}
    parts = [names.get(st.get("theme"), "Your current theme")]
    for n, one, many in ((n_w, "overlay", "overlays"), (len(items) - n_w, "text", "texts"),
                         (len(f.media), "image or video", "images and videos")):
        if n:
            parts.append(f"{n} {one if n == 1 else many}")
    if f.logo:
        parts.append("logo")
    return "  ·  ".join(parts)


def size_text(n: int) -> str:
    return f"{n / 1048576:.0f} MB" if n >= 10 * 1048576 else f"{max(n / 1048576, 0.1):.1f} MB"
