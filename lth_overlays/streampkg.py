"""Stream paketas: scenų (intro / starting / live / brb / outro) būsena, gyva info ir OBS automatika.

Sutartis su scenų puslapiais - data/stream/CONTRACT.md. Būsena gyvena config.data["stream_pkg"];
kiekvienas pakeitimas (set) didina versiją ir pažadina laukiančius /stream/state.json užklausimus.

Gyva info (/stream/live.json): Twitch žiūrovai per decapi.me (tik kol kas nors klausia), aukos / sekėjai /
prenumeratos per Streamlabs Socket API (socket.io v2 / Engine.IO v3 per websocket). Nieko neišgalvojam:
nežinoma = null. Viskas išjungta, kol žmogus pats neįjungia.
"""
from __future__ import annotations

import collections
import copy
import errno
import json
import math
import os
import re
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import Future

from PySide6.QtCore import QObject, Qt, Signal

from lth_timing import VERSION

from . import wsclient
from .log import log_exc
from .obs import STREAM_SCENES as SCENES
from .obsws import ObsWs

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "stream")
FONTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "fonts")
DEFAULT_LOGO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "brand", "lth-logo.png")
PLACEHOLDER_LOGO = os.path.join(DATA_DIR, "placeholder-logo.png")

OBS_KEYS = ("scene", "camera", "layout", "streamlabs", "game_frame")  # būsenos laukai, keičiantys OBS šaltinius
GAME_FRAMES = ("ui", "screen")
QUALITIES = ("full", "light", "still")  # stream puslapio fonas: 30 k/s, 15 k/s, nejudantis
BAR_ITEMS = ("viewers", "last_donation", "top_donor", "last_follow", "last_sub")
DEFAULT_THEME = "trackmap-gold"
LONGPOLL_S = 25.0
VIEWERS_EVERY_S = 30.0
VIEWERS_IDLE_S = 20.0  # tiek be /stream/live.json užklausų - žiūrovų nebetikrinam
VIEWERS_STALE_S = 120.0
SL_URL = "wss://sockets.streamlabs.com/socket.io/?token={token}&EIO=3&transport=websocket"
UA = "LTH-Overlays"
EVENTS_MAX = 200  # Stream Control įvykių sąrašas (atmintyje, nuo paleidimo)
LOGO_MAX = 4 * 1024 * 1024
MEDIA_MAX = 300 * 1024 * 1024
CHUNK = 1024 * 1024
MEDIA_DEFAULTS = {"fit": "cover", "loop": True, "sound": True, "volume": 1.0, "graphics": True}
MEDIA_TYPES = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp",
               "mp4": "video/mp4", "mov": "video/quicktime", "webm": "video/webm", "mkv": "video/webm"}
_LOGO_RE = re.compile(r"stream_logo(?:-\d+)?\.(?:png|jpg|gif|webp)")
_MEDIA_RE = re.compile(rf"stream_media_({'|'.join(SCENES)})(?:-\d+)?\.({'|'.join(MEDIA_TYPES)})")

DEFAULT_LAYOUT = {
    "canvas": [1920, 1080],
    "camera": {"s": [384, 216], "m": [480, 270], "l": [640, 360], "margin": 40},
    "scenes": {
        "starting": {"game": [560, 300, 800, 450]},
        "brb": {"game": [560, 300, 800, 450]},
        "live": {"game": None},
        "intro": {"game": None},
        "outro": {"game": None},
    },
}


def default_logo() -> str:
    """Logotipas, kol žmogus neįkėlė savo: neutralus pavyzdys (be LTH ženklo); jo nėra - senas paketo logotipas."""
    return PLACEHOLDER_LOGO if os.path.isfile(PLACEHOLDER_LOGO) else DEFAULT_LOGO


def defaults(driver_name: str = "") -> dict:
    """Naujo diegimo reikšmės - neutralūs pavyzdžiai (jokio LTH ženklo). Išsaugotos reikšmės nekeičiamos (_fill)."""
    return {
        "version": 1,
        "theme": DEFAULT_THEME,
        "scene": "starting",
        "brand": {"title": "Your Channel", "subtitle": "", "logo": "", "accent": "", "accent2": "",
                  "socials": ["twitch.tv/yourname", "youtube.com/@yourname", "discord.gg/yourserver"], "palette": {}},
        "texts": {"intro": "", "starting": "Starting soon", "brb": "Be right back", "outro": "Thanks for watching",
                  "live_tag": "LIVE"},
        "camera": {"show": True, "name": "", "corner": "br", "size": "m", "source": "lth", "device": "",
                   "device_name": "", "mirror": False},
        "countdown": {"end_ms": 0},
        "bar": {"show": True, "pos": "bottom", "items": ["viewers", "last_donation", "top_donor", "last_follow"]},
        "streamlabs": {"alert_url": "", "socket_token": "", "chat_url": ""},
        "layout": {}, "style": {}, "custom": {}, "media": {},
        "goal": {"title": "Donation goal", "target": 100, "raised": 0, "currency": "EUR", "raised_edit": 0},
        "quality": "full",
        "game_frame": "ui",  # Not in game / BRB rėme: ui - iRacing UI langas, screen - visas pagrindinis monitorius
        "obs_ws": {"host": "127.0.0.1", "port": 4455, "password": "", "auto": False},
        "obs_exe": "",
    }


def _fill(dst: dict, src: dict):
    """Trūkstami raktai iš numatytųjų (esamų reikšmių nekeičia)."""
    for k, v in src.items():
        if k not in dst:
            dst[k] = copy.deepcopy(v)
        elif isinstance(v, dict) and isinstance(dst[k], dict):
            _fill(dst[k], v)


PRIVATE = ("obs_ws", "obs_exe")  # į state.json neišeina
SL_LINKS = {"alert": "alert-box", "chat": "chat-box"}  # streamlabs.<raktas>_url -> valdiklio rūšis


def public_state(state: dict) -> dict:
    """Būsena puslapiams (bet kuri vietinė programa ją gali perskaityti). Streamlabs nuorodose ir žetone - slapti
    raktai, todėl vietoj jų tik požymiai: <alert|chat>_set - gera nuoroda yra, _bad - įrašyta, bet netinkama."""
    out = copy.deepcopy({k: v for k, v in state.items() if k not in PRIVATE and k != "streamlabs"})
    sl = state.get("streamlabs") if isinstance(state.get("streamlabs"), dict) else {}
    flags = out["streamlabs"] = {}
    for name, kind in SL_LINKS.items():
        url = str(sl.get(f"{name}_url") or "").strip()
        bad = bool(widget_problem(url, kind))
        flags[f"{name}_set"], flags[f"{name}_bad"] = bool(url) and not bad, bad
    return out


def merge_patch(target, patch: dict) -> dict:
    """JSON merge patch (RFC 7396; logic.js patch): null - raktas pašalinamas, sąrašai ir reikšmės keičiami visi.
    Grąžina naują, target nekeičia."""
    out = dict(target) if isinstance(target, dict) else {}
    for k, v in patch.items():
        if v is None:
            out.pop(k, None)
        else:
            out[k] = merge_patch(out.get(k), v) if isinstance(v, dict) else copy.deepcopy(v)
    return out


_SL_RE = {
    "alert-box": r"^https://(?:www\.|beta\.)?streamlabs\.com/(?:alert-box/v\d+|widgets/frame/alertbox)/[A-Za-z0-9_-]{8,512}/?(?:[?#].*)?$",
    "chat-box": r"^https://(?:www\.|beta\.)?streamlabs\.com/(?:widgets/)?chat-box(?:/v\d+)?/[A-Za-z0-9_-]{8,512}/?(?:[?#].*)?$",
}


def clean_widget_url(url: str) -> str:
    """Įklijuota nuoroda: be tarpų / kabučių, http -> https, twitchalerts.com -> streamlabs.com. Žetono raidžių nekeičiam."""
    u = (url or "").strip().strip("\"'").strip()
    u = re.sub(r"^http://", "https://", u, flags=re.I)
    return re.sub(r"^https://(www\.)?twitchalerts\.com/", "https://streamlabs.com/", u, flags=re.I)


def file_error(e: OSError) -> str:
    return "The disk is full" if e.errno == errno.ENOSPC else f"Can't read the file ({e.strerror or e})"


def widget_problem(url: str, kind: str) -> str:
    """Streamlabs valdiklio nuoroda (kaip logic.js linkOk). "" - tinka arba tuščia; kitaip - ką pasakyti."""
    url = clean_widget_url(url)
    if not url or re.match(_SL_RE[kind], url, re.I):
        return ""
    what = "Alert Box" if kind == "alert-box" else "Chat Box"
    return f"That's not the {what} link. In Streamlabs open {what} and press Click to copy Widget URL."


def chat_source(config_data: dict) -> tuple:
    """(twitch, youtube) iš Stream chat valdiklio nustatymų - kaip valdiklis pats konfigūruoja chat centrą.
    Dabartinio profilio valdiklis (jei nustatytas kanalas arba jis rodomas); kitaip - pirmas profilis su kanalu."""
    profs = config_data.get("profiles") or {}
    cur = ((profs.get(config_data.get("profile", "race")) or {}).get("widgets") or {}).get("chat") or {}
    if cur.get("twitch") or cur.get("youtube") or cur.get("visible"):
        return str(cur.get("twitch") or ""), str(cur.get("youtube") or "")
    for p in profs.values():
        c = ((p or {}).get("widgets") or {}).get("chat") or {}
        if c.get("twitch") or c.get("youtube"):
            return str(c.get("twitch") or ""), str(c.get("youtube") or "")
    return "", ""


# ---------------------------------------------------------------- failai
def load_layout(path: str | None = None) -> dict:
    path = path or os.path.join(DATA_DIR, "layout.json")
    lay = copy.deepcopy(DEFAULT_LAYOUT)
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        log_exc("stream_layout", "stream layout.json could not be read")
        return lay
    if isinstance(raw, dict):
        for k in ("canvas", "camera"):
            if raw.get(k):
                lay[k] = raw[k] if k == "canvas" else {**lay[k], **raw[k]}
        if isinstance(raw.get("scenes"), dict):
            for s, v in raw["scenes"].items():
                if isinstance(v, dict):
                    lay["scenes"][s] = v
    return lay


_ID_RE = re.compile(r"""(?<![\w-])["']?id["']?\s*:\s*["']([A-Za-z0-9_-]+)["']""")
_FIELD_RE = r"""(?<![\w-])["']?{k}["']?\s*:\s*(["'])((?:\\.|(?!\1).)*)\1"""


# [idea, label, palette A, palette B or null, font, frame, category]
_IDEA_ROW = re.compile(r"""\[\s*["']([a-z0-9_]+)["']\s*,\s*["']([^"']+)["']\s*,\s*["']([a-z0-9_]+)["']\s*,"""
                       r"""\s*(?:["']([a-z0-9_]+)["']|null)\s*,\s*["'][^"']*["']\s*,\s*["'][^"']*["']"""
                       r"""(?:\s*,\s*["']([^"']*)["'])?""")


def parse_themes(text: str) -> list:
    """themes.js -> [{id, name, idea}] be JS vykdymo.
    1) aiškūs įrašai {id: "...", name: "..."}; 2) jei jų nėra - IDEAS eilutės [idea, pavadinimas, paletė A, paletė B,
    ...] -> id „<idea>-<paletė>“, pavadinimas „<Pavadinimas> · <Paletė>“ (taip themes.js pats sudaro sąrašą)."""
    out = _parse_theme_literals(text)
    if out:
        return out
    m = re.search(r"\bIDEAS\s*=\s*\[", text or "")
    if not m:
        return []
    pals = {}  # paletė -> spalvos (plytelei, kol nėra paveikslėlio)
    for pm in re.finditer(r"""\b([a-z0-9_]+)\s*:\s*\{([^{}]*)\}""", text[:m.start()]):
        cols = dict(re.findall(r"""\b(bg2?|fg|accent2?)\s*:\s*["'](#[0-9a-fA-F]{6})["']""", pm.group(2)))
        if "bg" in cols and "accent" in cols:
            pals[pm.group(1)] = cols
    seen = set()
    for row in _IDEA_ROW.finditer(text, m.end()):
        idea, name, two = row.group(1), row.group(2), row.group(4)
        for pal in (row.group(3), two) if two else (row.group(3),):
            tid = f"{idea}-{pal}"
            if tid not in seen:
                seen.add(tid)
                out.append({"id": tid, "name": f"{name} · {pal[:1].upper()}{pal[1:]}" if two else name, "idea": idea,
                            "colors": pals.get(pal, {}), "cat": row.group(5) or "Other"})
    return out


def _parse_theme_literals(text: str) -> list:
    out, seen = [], set()
    ids = list(_ID_RE.finditer(text or ""))
    for n, m in enumerate(ids):
        tid = m.group(1)
        end = ids[n + 1].start() if n + 1 < len(ids) else len(text)
        chunk = text[m.end():end]
        info = {"id": tid, "name": tid, "idea": ""}
        for key in ("name", "idea"):
            f = re.search(_FIELD_RE.format(k=key), chunk)
            if f:
                info[key] = f.group(2).replace("\\'", "'").replace('\\"', '"')
        if tid not in seen:
            seen.add(tid)
            out.append(info)
    return out


def load_themes(path: str | None = None) -> list:
    path = path or os.path.join(DATA_DIR, "themes.js")
    try:
        with open(path, encoding="utf-8") as fh:
            return parse_themes(fh.read())
    except (OSError, ValueError):
        log_exc("stream_themes", "stream themes could not be read")
        return []


def thumb_path(theme_id: str) -> str:
    return os.path.join(DATA_DIR, "thumbs", f"{theme_id}.jpg")


def safe_file(base: str, rel: str) -> str | None:
    """Failas bazės kataloge arba None (jokio išėjimo už jo ribų)."""
    if not rel or "\x00" in rel or "\\" in rel or rel.startswith("/") or ":" in rel:
        return None
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None
    root = os.path.realpath(base)
    full = os.path.realpath(os.path.join(root, *parts))
    if not full.startswith(root + os.sep) or not os.path.isfile(full):
        return None
    return full


# ---------------------------------------------------------------- įkeliami failai (logotipas, medija)
class UploadError(Exception):
    """Netinkamas įkėlimas. code - HTTP atsakymo kodas."""

    def __init__(self, text: str, code: int = 400):
        super().__init__(text)
        self.code = code


def sniff_image(head: bytes):
    """Paveikslėlio plėtinys pagal pirmus baitus (be SVG) arba None."""
    head = bytes(head[:16])
    if head[:4] == b"\x89PNG":
        return "png"
    if head[:3] == b"\xff\xd8\xff":
        return "jpg"
    if head[:4] == b"GIF8":
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def sniff_media(head: bytes):
    """(rūšis, plėtinys) pagal pirmus baitus: image png|jpg|gif|webp, video mp4|mov|webm|mkv. Kitaip None."""
    ext = sniff_image(head)
    if ext:
        return ("image", ext)
    head = bytes(head[:64])
    if head[4:8] == b"ftyp":
        return ("video", "mov" if head[8:12] == b"qt  " else "mp4")
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return ("video", "webm" if b"webm" in head else "mkv")
    return None


def _num_ok(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _scalar_ok(v) -> bool:
    return v is None or isinstance(v, (str, bool)) or _num_ok(v)


def _need(cond, what):
    if not cond:
        raise ValueError(f"Bad {what}")


def _check_rect(v, what):
    _need(isinstance(v, list) and len(v) == 4 and all(_num_ok(x) for x in v) and v[2] > 0 and v[3] > 0, what)


_STR_FIELDS = {"brand": ("title", "subtitle", "logo", "accent", "accent2"),
               "camera": ("name", "corner", "size", "source", "device", "device_name"), "bar": ("pos",)}
_BOOL_FIELDS = {"camera": ("show", "mirror"), "bar": ("show",)}


def _strings(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


# Skyrių tikrinimai: blogas - ValueError, grąžina tai, kas įrašoma (perteklius išmetamas).
def _check_brand(v: dict) -> dict:
    _need(_strings(v.get("socials", [])), "brand.socials")
    pal = v.get("palette", {})
    _need(isinstance(pal, dict) and all(isinstance(x, str) for x in pal.values()), "brand.palette")
    return v


def _check_camera(v: dict) -> dict:
    _need(v.get("source", "lth") in ("lth", "obs"), "camera.source")
    return v


def _check_goal(v: dict) -> dict:
    for f, n in (("title", 80), ("currency", 8)):
        _need(isinstance(v.get(f, ""), str) and len(v.get(f, "")) <= n, "goal")
    for f in ("target", "raised", "raised_edit"):
        _need(_num_ok(v.get(f, 0)) and 0 <= v.get(f, 0) <= 1e13, "goal")
    return {f: v[f] for f in ("title", "currency", "target", "raised", "raised_edit") if f in v}


def _check_texts(v: dict) -> dict:
    _need(all(isinstance(x, str) for x in v.values()), "texts")
    return v


def _check_countdown(v: dict) -> dict:
    _need(_num_ok(v.get("end_ms", 0)), "countdown.end_ms")
    return v


def _check_bar(v: dict) -> dict:
    _need(_strings(v.get("items", [])), "bar.items")
    return dict(v, items=[x for x in v["items"] if x in BAR_ITEMS]) if "items" in v else v


def _check_streamlabs(v: dict) -> dict:
    v = {f: v[f] for f in ("alert_url", "chat_url") if f in v}
    _need(all(isinstance(x, str) and len(x) <= 2000 for x in v.values()), "streamlabs")
    return v


def _check_layout(v: dict) -> dict:
    for els in v.values():
        _need(isinstance(els, dict), "layout")
        for el in els.values():
            _need(isinstance(el, dict), "layout")
            _need(all(el.get(f) is None or _num_ok(el[f]) for f in ("x", "y", "s")), "layout")
            _need(el.get("hidden") is None or isinstance(el["hidden"], bool), "layout")
            if el.get("rect") is not None:
                _check_rect(el["rect"], "layout rect")
    return v


def _check_style(v: dict) -> dict:
    for el in v.values():
        _need(isinstance(el, dict) and all(_scalar_ok(x) for x in el.values()), "style")
    return v


def _check_custom(v: dict) -> dict:
    """Laisvi tekstai {id, text} ir LTH overlay'ai {id, w, name, nw, nh, lw}."""
    for items in v.values():
        _need(isinstance(items, list), "custom")
        for it in items:
            _need(isinstance(it, dict) and isinstance(it.get("id"), str) and it["id"]
                  and isinstance(it.get("text", ""), str), "custom")
            if "w" in it:  # LTH overlay'us (Relative, Standings...); ištrinta kopija - tiesiog tuščias langelis
                _need(isinstance(it["w"], str) and re.fullmatch(r"[A-Za-z0-9_-]{1,40}", it["w"]) is not None
                      and isinstance(it.get("name", ""), str)
                      and all(_num_ok(it.get(f, 1)) and 0 < it.get(f, 1) < 10000 for f in ("nw", "nh", "lw")), "custom")
    return v


def _check_media(v: dict) -> dict:
    for sc, m in v.items():
        _need(sc in SCENES and isinstance(m, dict), "media")
        _need(m.get("fit", "cover") in ("cover", "contain"), "media.fit")
        for f in ("loop", "sound", "graphics"):
            _need(isinstance(m.get(f, True), bool), f"media.{f}")
        _need(_num_ok(m.get("volume", 1.0)) and 0 <= m.get("volume", 1.0) <= 1, "media.volume")
    return v


_WORDS = {"theme": None, "scene": SCENES, "game_frame": GAME_FRAMES, "quality": QUALITIES}  # None - bet koks
_SECTIONS = {"goal": _check_goal, "brand": _check_brand, "texts": _check_texts, "camera": _check_camera,
             "countdown": _check_countdown, "bar": _check_bar, "layout": _check_layout, "style": _check_style,
             "custom": _check_custom, "media": _check_media, "streamlabs": _check_streamlabs}
STUDIO_KEYS = (*_WORDS, *_SECTIONS)


def check_studio_state(data) -> dict:
    """Studijos skyriai (jau sulieti su esama būsena) -> tik leidžiami raktai, tipai patikrinti. Blogas - ValueError."""
    _need(isinstance(data, dict), "state")
    out = {}
    for k in STUDIO_KEYS:
        if k not in data:
            continue
        v = data[k]
        if k in _WORDS:
            _need(isinstance(v, str) and len(v) <= 100 and (_WORDS[k] is None or v in _WORDS[k]), k)
            out[k] = v
            continue
        _need(isinstance(v, dict), k)
        for f in _STR_FIELDS.get(k, ()):
            _need(isinstance(v.get(f, ""), str), f"{k}.{f}")
        for f in _BOOL_FIELDS.get(k, ()):
            _need(isinstance(v.get(f, False), bool), f"{k}.{f}")
        out[k] = _SECTIONS[k](v)
    return out


def _unlink(path):
    try:
        os.remove(path)
    except OSError:
        pass


# ---------------------------------------------------------------- Streamlabs socket.io (gryni)
def parse_socketio(frame) -> tuple:
    """Engine.IO v3 / socket.io v2 kadras -> (rūšis, duomenys).
    open {sid, pingInterval, pingTimeout} | connect | disconnect | ping | pong | close | event [vardas, data]
    | error tekstas | noop | unknown"""
    if isinstance(frame, (bytes, bytearray)):
        return ("unknown", None)
    s = frame or ""
    if not s:
        return ("unknown", None)
    t, rest = s[0], s[1:]
    if t == "0":
        try:
            return ("open", json.loads(rest) if rest else {})
        except ValueError:
            return ("open", {})
    if t == "1":
        return ("close", None)
    if t == "2":
        return ("ping", rest)
    if t == "3":
        return ("pong", rest)
    if t == "6":
        return ("noop", None)
    if t != "4" or not rest:
        return ("unknown", None)
    st, body = rest[0], rest[1:]
    if body.startswith("/"):  # vardų erdvė: "/ns,"
        body = body.split(",", 1)[1] if "," in body else ""
    m = re.match(r"\d+", body)  # ack id
    if m:
        body = body[m.end():]
    if st == "0":
        return ("connect", None)
    if st == "1":
        return ("disconnect", None)
    if st == "4":
        try:
            v = json.loads(body) if body else ""
        except ValueError:
            v = body
        return ("error", v if isinstance(v, str) else (v.get("message") if isinstance(v, dict) else str(v)))
    if st == "2":
        try:
            arr = json.loads(body)
        except ValueError:
            return ("unknown", None)
        if isinstance(arr, list) and arr:
            return ("event", arr)
    return ("unknown", None)


def _num(v):
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _platform(data: dict, typ: str) -> str:
    """Streamlabs „for“ -> twitch | youtube | streamlabs | ... ("" - nežinoma)."""
    if typ == "superchat":
        return "youtube"
    f = str(data.get("for") or "").lower()
    return f[:-len("_account")] if f.endswith("_account") else f


def _int(v):
    try:
        return int(float(str(v).strip()))
    except (TypeError, ValueError):
        return None


def streamlabs_events(data) -> list:
    """Streamlabs „event“ duomenys -> [{kind: donation|follow|sub, type, name, amount?, value?, currency?, message?,
    months?, platform, test, id}]. type - Streamlabs rūšis: donation | superchat | follow | subscription | resub."""
    if not isinstance(data, dict):
        return []
    typ = str(data.get("type") or "")
    plat = _platform(data, typ)
    msgs = data.get("message")
    if isinstance(msgs, dict):
        msgs = [msgs]
    if not isinstance(msgs, list):
        return []
    out = []
    for m in msgs:
        if not isinstance(m, dict):
            continue
        name = str(m.get("name") or m.get("from") or m.get("display_name") or "").strip()
        if not name:
            continue
        ev = {"name": name[:60], "test": bool(m.get("isTest") or data.get("isTest") or m.get("repeat")),
              "id": str(m.get("_id") or m.get("id") or m.get("event_id") or data.get("event_id") or "")}
        extra = {"type": typ, "platform": plat}
        cur = str(m.get("currency") or "").strip()[:8]
        if typ == "donation":
            value = _num(m.get("amount"))
            amt = str(m.get("formatted_amount") or "").strip()
            if not amt:
                amt = (f"{value:.2f} {cur}".strip() if value is not None else "")
            if not amt:
                continue
            ev.update(kind="donation", amount=amt, value=value)
            extra.update(currency=cur, message=m.get("message"))
        elif typ == "superchat":
            micros = _num(m.get("amount"))
            amt = str(m.get("displayString") or "").strip()
            if not amt:
                continue
            ev.update(kind="donation", amount=amt, value=(micros / 1e6) if micros is not None else None)
            extra.update(currency=cur, message=m.get("comment") or m.get("message"))
        elif typ == "follow":
            ev.update(kind="follow")
        elif typ in ("subscription", "resub"):
            ev.update(kind="sub")
            extra.update(months=_int(m.get("months")), message=m.get("message"))
        else:
            continue
        msg = extra.get("message")
        extra["message"] = str(msg).strip()[:500] if isinstance(msg, (str, int, float)) and str(msg).strip() else ""
        ev.update(extra)
        out.append(ev)
    return out


def parse_viewers(text: str):
    """decapi.me/twitch/viewercount atsakymas -> skaičius arba None (offline / klaida)."""
    s = (text or "").strip().replace(",", "").replace(" ", "")
    return int(s) if re.fullmatch(r"\d{1,9}", s) else None


class LiveInfo:
    """Paskutinė auka, didžiausias aukotojas, sekėjas, prenumeratorius ir žiūrovai. Gijoms saugu."""

    def saved(self) -> dict:
        """Kas įsimenama nustatymuose (tarp stream'ų ir programos paleidimų)."""
        with self._lock:
            return {"last_donation": self.last_donation, "top_donor": self.top_donor, "top_value": self._top_value,
                    "last_follow": self.last_follow, "last_sub": self.last_sub}

    def restore(self, d):
        """Iš nustatymų; blogi laukai praleidžiami."""
        d = d if isinstance(d, dict) else {}

        def donor(v):
            ok = isinstance(v, dict) and isinstance(v.get("name"), str) and isinstance(v.get("amount"), str)
            return {"name": v["name"], "amount": v["amount"]} if ok else None

        def name(v):
            return v if isinstance(v, str) and v else None
        with self._lock:
            self.last_donation, self.top_donor = donor(d.get("last_donation")), donor(d.get("top_donor"))
            self._top_value = float(d["top_value"]) if self.top_donor and _num_ok(d.get("top_value")) else None
            self.last_follow, self.last_sub = name(d.get("last_follow")), name(d.get("last_sub"))

    def __init__(self):
        self._lock = threading.Lock()
        self.last_donation = None
        self.top_donor = None
        self._top_value = None
        self.last_follow = None
        self.last_sub = None
        self.viewers = None
        self.viewers_t = 0.0
        self._ids = collections.deque(maxlen=300)

    def apply(self, ev: dict) -> bool:
        with self._lock:
            if ev.get("id"):
                if ev["id"] in self._ids:
                    return False
                self._ids.append(ev["id"])
            if ev.get("test"):
                return False
            k = ev.get("kind")
            if k == "donation":
                d = {"name": ev["name"], "amount": ev["amount"]}
                self.last_donation = d
                v = ev.get("value")
                if self.top_donor is None or (v is not None and (self._top_value is None or v > self._top_value)):
                    self.top_donor, self._top_value = d, v
            elif k == "follow":
                self.last_follow = ev["name"]
            elif k == "sub":
                self.last_sub = ev["name"]
            else:
                return False
            return True

    def set_viewers(self, v):
        with self._lock:
            self.viewers = v
            self.viewers_t = time.monotonic()

    def snapshot(self) -> dict:
        with self._lock:
            fresh = self.viewers is not None and time.monotonic() - self.viewers_t < VIEWERS_STALE_S
            return {"viewers": self.viewers if fresh else None,
                    "last_donation": dict(self.last_donation) if self.last_donation else None,
                    "top_donor": dict(self.top_donor) if self.top_donor else None,
                    "last_follow": self.last_follow, "last_sub": self.last_sub}


# ---------------------------------------------------------------- paketas
class StreamPackage(QObject):
    """Stream skirtuko būsena + HTTP gijų aptarnavimas + Streamlabs + OBS websocket."""

    changed = Signal(str)  # pakeisto lauko kelias
    status_changed = Signal()  # Streamlabs / OBS būsena, kamerų sąrašas
    media_saved = Signal(str, str)  # scena, klaida ("" - pavyko); fono įkėlimui iš Stream skirtuko
    event_added = Signal()  # naujas Streamlabs įvykis (gali būti išsiųstas iš Streamlabs gijos)
    live_event = Signal(object)  # tikras (ne bandomasis) Streamlabs įvykis - įsiminti, pridėti prie tikslo
    _yt_poke = Signal()  # HTTP gija klausia žiūrovų: YouTube skaičių žino chat centras (konfigūruojamas UI gijoje)
    _call = Signal(object)  # (fn, Future) - darbas UI gijai iš HTTP gijų

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self._gui_ident = threading.get_ident()
        self._call.connect(self._do_call, Qt.ConnectionType.QueuedConnection)
        self.files_dir = None  # None - programos nustatymų katalogas
        self.cameras = []  # [{id, name}] iš naršyklės šaltinio (POST /stream/devices)
        self.obs_camera_error = ""  # OBS naršyklės šaltinis negavo kameros (pvz. OBS paleistas be leidimo)
        self._stamp_last = 0
        self._cond = threading.Condition()
        self._cache = (0, b"{}")
        self._stopping = False
        self.live = LiveInfo()
        self.live.restore(self.ctx.config.data.get("stream_live"))
        self.live_event.connect(self._live_event, Qt.ConnectionType.QueuedConnection)
        self._yt_poke.connect(self._poke_youtube, Qt.ConnectionType.QueuedConnection)
        self._ev_lock = threading.Lock()
        self._events = collections.deque(maxlen=EVENTS_MAX)
        self._ev_ids = collections.deque(maxlen=500)
        self.sl_status = ("Off", "faint")
        self._sl_thread = None
        self._sl_stop = threading.Event()
        self._sl_token = ""
        self._live_touch = 0.0
        self._viewers_thread = None
        self._viewers_stop = threading.Event()
        self.obs = ObsWs(self)
        self.obs.status.connect(self._obs_status)
        self.obs.game_fitted.connect(self._game_fitted)
        self.obs.old_page = (self.ctx.config.data.get("stream_ui") or {}).get("page") != VERSION
        self.obs.pages_refreshed.connect(self._page_refreshed)
        self.layout = load_layout()
        st = self.ctx.config.data.setdefault("stream_pkg", {})
        _fill(st, defaults(self.ctx.config.data.get("driver_name", "")))
        self._migrate_overlays(st)
        self._rebuild()

    def _migrate_overlays(self, st: dict):
        """Iki 0.9.1 overlay'us buvo talpinamas į laisvos formos langelį. Dabar langelis = overlay'aus plotis („lw“),
        o aukštis pagal turinį: langelis sumažinamas iki to, kas jame matėsi, kad vaizdas nepasikeistų."""
        for sc, items in (st.get("custom") or {}).items():
            for it in items if isinstance(items, list) else []:
                if not isinstance(it, dict) or not it.get("w") or it.get("lw"):
                    continue
                try:
                    width = int(self.ctx.config.widget(it["w"]).get("width") or 0)
                except (AttributeError, KeyError, TypeError, ValueError):
                    width = 0
                nw, nh = it.get("nw"), it.get("nh")
                it["lw"] = width if width > 0 else round(nw) if _num_ok(nw) and nw >= 1 else 400
                el = ((st.get("layout") or {}).get(sc) or {}).get(it.get("id")) or {}
                r = el.get("rect")
                if isinstance(r, list) and len(r) >= 4 and all(_num_ok(x) for x in r) and _num_ok(nw) and _num_ok(nh) \
                        and nw > 0 and nh > 0:
                    k = min(r[2] / nw, r[3] / nh)
                    w, h = nw * k, nh * k
                    el["rect"] = [round(r[0] + (r[2] - w) / 2), round(r[1] + (r[3] - h) / 2), round(w), round(h)]

    # ---- būsena ----
    @property
    def state(self) -> dict:
        st = self.ctx.config.data.get("stream_pkg")
        if not isinstance(st, dict):  # config perkrautas / importuotas
            st = self.ctx.config.data["stream_pkg"] = {}
        if "version" not in st:
            _fill(st, defaults(self.ctx.config.data.get("driver_name", "")))
        return st

    @property
    def version(self) -> int:
        return int(self.state.get("version", 0))

    def get(self, path: str, default=None):
        d = self.state
        for k in path.split("."):
            if not isinstance(d, dict) or k not in d:
                return default
            d = d[k]
        return d

    def set(self, path: str, value) -> bool:
        """Vienas laukas (taškais atskirtas kelias). Nepasikeitė - nieko nedaro."""
        if path in ("streamlabs.alert_url", "streamlabs.chat_url") and isinstance(value, str):
            value = clean_widget_url(value)
        keys = path.split(".")
        d = self.state
        for k in keys[:-1]:
            if not isinstance(d.get(k), dict):
                d[k] = {}
            d = d[k]
        if d.get(keys[-1]) == value and keys[-1] in d:
            return False
        d[keys[-1]] = copy.deepcopy(value)
        self._commit()
        self._side_effects(path, value)
        self.changed.emit(path)
        return True

    def _save(self):
        save = getattr(self.ctx, "save_config_soon", None)
        if save is not None:
            save()

    def _commit(self):
        """Būsena pakeista: nauja versija puslapiams ir įrašas į diską."""
        self.state["version"] = self.version + 1
        self._rebuild()
        self._save()

    def reset(self):
        """„Reset all settings“: nustatymai jau numatytieji - puslapiai, OBS ir Streamlabs turi tai pamatyti."""
        old = self._cache[0]
        self.obs.disconnect()
        self.state["version"] = max(self.version, old) + 1
        self.live.restore({})
        self._apply_streamlabs()
        self._rebuild()
        for k in list(self.state):
            self.changed.emit(k)
        self.status_changed.emit()

    def _rebuild(self):
        st = self.state
        body = json.dumps(public_state(st), ensure_ascii=False).encode("utf-8")
        with self._cond:
            self._cache = (int(st.get("version", 0)), body)
            self._cond.notify_all()

    def _side_effects(self, path, value):
        if path.startswith("streamlabs.socket_token") or path == "streamlabs":
            self._apply_streamlabs()
        if path.split(".")[0] in OBS_KEYS:  # scena, rėmai, kamera, Alert Box / Chat Box nuorodos
            self.sync_obs()

    # ---- darbai UI gijai ----
    def call_in_gui(self, fn, timeout: float = 15.0):
        """fn() UI gijoje; iš kitos gijos - laukia rezultato (išimtis perduodama)."""
        if threading.get_ident() == self._gui_ident:
            return fn()
        fut = Future()
        self._call.emit((fn, fut))
        return fut.result(timeout)

    def _do_call(self, job):
        fn, fut = job
        if not fut.set_running_or_notify_cancel():
            return
        try:
            fut.set_result(fn())
        except Exception as e:  # noqa: BLE001
            fut.set_exception(e)

    # ---- studija (POST /stream/state.json) ----
    def save_studio(self, data) -> dict:
        """apply_studio + kas dabar įrašyta: Studio iškart mato, ką serveris pakeitė ar atmetė."""
        v = self.apply_studio(data)
        return {"version": v, "state": public_state(self.state)}

    def apply_studio(self, data) -> int:
        """Studijos pakeitimai (merge_patch: tik tai, kas pakeista) - visi iš karto, viena versija. Blogas kūnas -
        ValueError. Slapti laukai nekeičiami; brand.logo ir media failai - tik serverio (įkėlimai)."""
        _need(isinstance(data, dict), "state")
        st = self.state
        new = check_studio_state({k: merge_patch(st.get(k), v) if isinstance(v, dict) and k != "streamlabs" else v
                                  for k, v in data.items() if k in STUDIO_KEYS})
        base = defaults(self.ctx.config.data.get("driver_name", ""))
        changed = []
        for k, v in new.items():
            v = copy.deepcopy(v)
            if k == "streamlabs":
                v = {f: clean_widget_url(x) if f in ("alert_url", "chat_url") else x for f, x in v.items()}
                v = {**(st.get("streamlabs") or {}), **v}
            elif k == "brand":
                cur = str((st.get("brand") or {}).get("logo") or "")
                if v.get("logo", cur) not in ("", cur):
                    v["logo"] = cur
                v.setdefault("logo", cur)
            elif k == "media":
                v = self._merge_media(v)
            elif k == "goal":  # surinkta suma: Studio kopija gali būti senesnė už ką tik gautą auką
                cur = st.get("goal") or {}
                if "raised" not in v or v.get("raised_edit", 0) == cur.get("raised_edit", 0):
                    v["raised"] = cur.get("raised", 0)
            if isinstance(v, dict) and isinstance(base.get(k), dict):
                _fill(v, base[k])  # trūkstami raktai - numatytieji (kaip ir paleidžiant)
            if st.get(k) != v:
                st[k] = v
                changed.append(k)
        if not changed:
            return self.version
        self._commit()
        if any(k in changed for k in OBS_KEYS):
            self.sync_obs()
        for k in changed:
            self.changed.emit(k)
        return self.version

    def replace(self, sections: dict):
        """Keli skyriai iškart, vienu pakeitimu (importuota Studio). Tikrina kviečiantysis."""
        for k, v in sections.items():
            self.state[k] = copy.deepcopy(v)
        self._commit()
        self.sync_obs()
        for k in sections:
            self.changed.emit(k)

    def _merge_media(self, posted: dict) -> dict:
        """Failai (file, kind) - tik iš serverio; iš studijos - tik parinktys."""
        out = {}
        for sc, entry in (self.get("media") or {}).items():
            if not isinstance(entry, dict) or not entry.get("file"):
                continue
            e = dict(entry)
            p = posted.get(sc)
            if isinstance(p, dict):
                e.update({k: p[k] for k in MEDIA_DEFAULTS if k in p})
            out[sc] = e
        return out

    # ---- įkelti failai ----
    @property
    def dir(self) -> str:
        if self.files_dir:
            return self.files_dir
        path = getattr(self.ctx.config, "path", None)
        if path:
            return os.path.dirname(os.path.abspath(path))
        from .config import app_dir
        return app_dir()

    def _stamp(self) -> int:
        """Kas kartą kitas skaičius (?<n> - kad puslapiai iš naujo parsisiųstų)."""
        self._stamp_last = max(int(time.time() * 1000), self._stamp_last + 1)
        return self._stamp_last

    def _install(self, tmp: str, stem: str, ext: str) -> str:
        """Laikinas failas -> <stem>.<ext>; senas dar atidarytas (Windows) - <stem>-<n>.<ext>. Kiti <stem>.* šalinami."""
        name = f"{stem}.{ext}"
        try:
            os.replace(tmp, os.path.join(self.dir, name))
        except PermissionError:
            name = f"{stem}-{self._stamp()}.{ext}"
            os.replace(tmp, os.path.join(self.dir, name))
        self._remove_files(stem, keep=name)
        return name

    def _remove_files(self, stem: str, keep: str | None = None):
        pat = re.compile(re.escape(stem) + r"(?:-\d+)?\.[a-z0-9]{2,5}")
        try:
            names = os.listdir(self.dir)
        except OSError:
            return
        for f in names:
            if f != keep and pat.fullmatch(f):
                try:
                    os.remove(os.path.join(self.dir, f))
                except OSError:
                    pass  # dar naudojamas - liks iki kito karto

    def _tmp(self, prefix: str) -> tuple:
        os.makedirs(self.dir, exist_ok=True)
        return tempfile.mkstemp(prefix=prefix, suffix=".part", dir=self.dir)

    def set_logo_bytes(self, data: bytes) -> str:
        """Logotipas (PNG / JPG / GIF / WEBP iki 4 MB) -> config kataloge stream_logo.<ext>; brand.logo reikšmė."""
        if len(data) > LOGO_MAX:
            raise UploadError("Logo is too big (4 MB max)", 413)
        ext = sniff_image(data)
        if not ext:
            raise UploadError("Use a PNG, JPG, GIF or WEBP image", 415)
        fd, tmp = self._tmp(".stream_logo_")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            name = self._install(tmp, "stream_logo", ext)
        except BaseException:
            _unlink(tmp)
            raise
        value = f"{name}?{self._stamp()}"
        self.set("brand.logo", value)
        return value

    def clear_logo(self):
        self.set("brand.logo", "")
        self._remove_files("stream_logo")

    def logo_file(self) -> str:
        v = str(self.get("brand.logo") or "")
        name = v.split("?", 1)[0]
        if _LOGO_RE.fullmatch(name):
            p = os.path.join(self.dir, name)
            return p if os.path.isfile(p) else default_logo()
        # senesnės versijos: absoliutus kelias į paveikslėlį (be SVG)
        if (v and os.path.isabs(v) and os.path.isfile(v)
                and os.path.splitext(v)[1].lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif")):
            return v
        return default_logo()

    def store_media(self, scene: str, read, length: int) -> dict:
        """Medija scenai iš srauto (read(n) -> baitai), dalimis į diską. Bet kuri gija; būsena keičiama UI gijoje.
        -> media[scene]. Blogas failas - UploadError."""
        if scene not in SCENES:
            raise UploadError("Unknown screen", 400)
        if length > MEDIA_MAX:
            raise UploadError("File is too big (300 MB max)", 413)
        first = read(min(length, CHUNK)) if length > 0 else b""
        found = sniff_media(first) if len(first) >= 12 else None
        if not found:
            raise UploadError("Use a PNG, JPG, GIF, WEBP, MP4, MOV or WEBM file", 415)
        kind, ext = found
        fd, tmp = self._tmp(".stream_media_")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(first)
                got = len(first)
                while got < length:
                    chunk = read(min(CHUNK, length - got))
                    if not chunk:
                        raise UploadError("Upload was cut off", 400)
                    fh.write(chunk)
                    got += len(chunk)
            return self.call_in_gui(lambda: self._finish_media(scene, tmp, kind, ext))
        finally:
            _unlink(tmp)

    def _finish_media(self, scene, tmp, kind, ext) -> dict:
        name = self._install(tmp, f"stream_media_{scene}", ext)
        old = (self.get("media") or {}).get(scene)
        entry = dict(MEDIA_DEFAULTS)
        if isinstance(old, dict):
            entry.update({k: old[k] for k in MEDIA_DEFAULTS if k in old})
        entry.update(file=f"{name}?{self._stamp()}", kind=kind)
        media = dict(self.get("media") or {})
        media[scene] = entry
        self.set("media", media)
        return entry

    def set_media_file(self, scene: str, path: str) -> dict:
        """Medija iš failo diske (Stream skirtukas; kviesti ne UI gijoje, jei failas didelis)."""
        try:
            size = os.path.getsize(path)
            with open(path, "rb") as fh:
                return self.store_media(scene, fh.read, size)
        except OSError as e:
            raise UploadError(file_error(e), 400) from None

    def set_media_file_async(self, scene: str, path: str):
        """Failo kopijavimas fone; pabaiga - media_saved(scene, klaida)."""
        def run():
            try:
                self.set_media_file(scene, path)
                err = ""
            except UploadError as e:
                err = str(e)
            except Exception as e:  # noqa: BLE001
                log_exc("stream_media", "stream media not saved")
                err = str(e) or "Could not save the file"
            self.media_saved.emit(scene, err)
        threading.Thread(target=run, name="lth-stream-media", daemon=True).start()

    def clear_media(self, scene: str) -> bool:
        if scene not in SCENES:
            return False
        media = dict(self.get("media") or {})
        had = media.pop(scene, None) is not None
        if had:
            self.set("media", media)
        self._remove_files(f"stream_media_{scene}")
        return had

    def media_file(self, scene: str):
        """(kelias, Content-Type) arba None."""
        entry = (self.get("media") or {}).get(scene)
        if not isinstance(entry, dict):
            return None
        name = str(entry.get("file") or "").split("?", 1)[0]
        m = _MEDIA_RE.fullmatch(name)
        if not m or m.group(1) != scene:
            return None
        p = os.path.join(self.dir, name)
        return (p, MEDIA_TYPES[m.group(2)]) if os.path.isfile(p) else None

    # ---- kameros iš naršyklės ----
    def set_cameras(self, data) -> int:
        cams = data.get("cameras") if isinstance(data, dict) else None
        if not isinstance(cams, list):
            raise ValueError("Bad cameras")
        out = []
        for c in cams[:32]:
            if isinstance(c, dict) and isinstance(c.get("id"), str) and isinstance(c.get("name", ""), str):
                out.append({"id": c["id"][:300], "name": (c.get("name") or "")[:120]})  # "" - naršyklė dar nežino vardo
        err = data.get("error") if isinstance(data.get("error"), str) else ""
        changed = False
        if data.get("obs") is True:  # tik OBS puslapis praneša, ar kamera eina eteryje
            err = err[:200]
            if err != self.obs_camera_error:
                self.obs_camera_error = err
                changed = True
        if out != self.cameras and (out or data.get("obs") is True):
            self.cameras = out
            changed = True
        if changed:
            self.status_changed.emit()
        return len(out)

    # ---- OBS šaltinių sinchronizavimas ----
    def _obs_state(self) -> dict:
        """Būsenos dalis, kurios reikia OBS šaltiniams išdėstyti (kopija - keliauja į OBS giją)."""
        st = self.state
        sl = st.get("streamlabs") or {}
        out = {k: copy.deepcopy(st.get(k)) for k in OBS_KEYS if k != "streamlabs"}
        out["streamlabs"] = {k: str(sl.get(k) or "") for k in ("alert_url", "chat_url")}
        return out

    def sync_obs(self):
        if self.obs.active():
            self.obs.sync_sources(self.layout, self._obs_state())

    def _page_refreshed(self):
        self.ctx.config.data.setdefault("stream_ui", {})["page"] = VERSION
        self._save()

    def _game_fitted(self, fit):
        """Žaidimo vaizdas OBS'e pritaikytas šiam dydžiui - kitą kartą (ir kitą dieną) nebeliečiam."""
        self.set("obs_ws.game_fit", list(fit) if fit else None)

    def _obs_status(self, *_):
        if self.obs.connected:
            self.sync_obs()
        self.status_changed.emit()

    # ---- HTTP gijoms ----
    def wait_state(self, have: int, timeout: float | None = None) -> tuple:
        """Long-poll: grąžina (versija, json) iškart, jei versija kita; kitaip laukia. (versija, None) - nieko naujo."""
        if timeout is None:
            timeout = LONGPOLL_S
        with self._cond:
            self._cond.wait_for(lambda: self._cache[0] != have or self._stopping, timeout)
            v, body = self._cache
            return (v, body) if v != have else (v, None)

    # ---- kas lieka tarp stream'ų ----
    def _live_event(self, ev: dict):
        """UI gija: aukos, sekėjai ir prenumeratos įsimenami; auka tikslo valiuta pridedama prie tikslo."""
        self._keep_live()
        value = ev.get("value")
        if ev.get("kind") != "donation" or not _num_ok(value) or value <= 0:
            return
        cur, want = str(ev.get("currency") or "").upper(), str(self.get("goal.currency", "") or "").strip().upper()
        if cur and want and cur != want:
            return  # kursų nežinom - kitos valiutos nepridedam (Studio galima pridėti ranka)
        have = self.get("goal.raised", 0)
        self.set("goal.raised", round((have if _num_ok(have) else 0) + value, 2))

    def _keep_live(self):
        self.ctx.config.data["stream_live"] = self.live.saved()
        self._save()

    def clear_live(self):
        """Naujas startas: paskutinė auka, top, sekėjas, prenumerata ir surinkta tikslo suma - iš naujo."""
        self.live.restore({})
        self._keep_live()
        self.set("goal.raised", 0)
        self.status_changed.emit()

    def set_channels(self, twitch: str, youtube: str):
        """Twitch / YouTube kanalas visiems profiliams (tas pats, kurį naudoja Stream chat valdiklis)."""
        for key, prof in (self.ctx.config.data.get("profiles") or {}).items():
            c = ((prof or {}).get("widgets") or {}).get("chat")
            if isinstance(c, dict):
                c["twitch"], c["youtube"] = twitch.strip(), youtube.strip()
        self._save()
        self.status_changed.emit()

    def chat_hub(self):
        """Chat centras, nustatytas pagal Stream chat valdiklį (UI gija); None - kanalo nėra."""
        hub = getattr(self.ctx, "chat", None)
        tw, yt = chat_source(self.ctx.config.data)
        if hub is None or not (tw.strip() or yt.strip()):
            return None
        hub.configure(tw, yt)  # tas pats nustatymas - nieko nedaro (antro ryšio nėra)
        hub.touch()
        return hub

    def _poke_youtube(self):
        if chat_source(self.ctx.config.data)[1].strip():
            self.chat_hub()

    def touch_live(self):
        now = time.monotonic()
        if now - self._live_touch > 2.0:
            self._yt_poke.emit()
        self._live_touch = now
        ch = self.twitch_channel()
        th = self._viewers_thread
        if ch and not self._stopping and (th is None or not th.is_alive()):
            self._viewers_stop = threading.Event()
            self._viewers_thread = threading.Thread(target=self._viewers_loop, args=(ch, self._viewers_stop),
                                                    name="lth-stream-viewers", daemon=True)
            self._viewers_thread.start()

    def live_info(self) -> dict:
        out = self.live.snapshot()
        chat = getattr(self.ctx, "chat", None)
        yt = None
        try:
            chat_live = bool(chat.stream_live()) if chat is not None else False
            yt = chat.yt_viewers() if chat is not None else None
        except Exception:  # noqa: BLE001
            log_exc("stream_live", "YouTube viewers not known")
            chat_live = False
        tw = out["viewers"]
        out["viewers_by"] = {"twitch": tw, "youtube": yt}
        if yt is not None:
            out["viewers"] = yt + (tw or 0)
        out["live"] = out["viewers"] is not None or chat_live
        out["obs_camera_error"] = self.obs_camera_error
        return out

    def twitch_channel(self) -> str:
        from .chat import twitch_channel
        try:
            data = self.ctx.config.data
            w = data["profiles"][data.get("profile", "race")]["widgets"].get("chat") or {}
        except (KeyError, TypeError, AttributeError):
            w = {}
        if not w.get("twitch"):
            for p in (self.ctx.config.data.get("profiles") or {}).values():
                c = ((p or {}).get("widgets") or {}).get("chat") or {}
                if c.get("twitch"):
                    w = c
                    break
        name = twitch_channel(str(w.get("twitch") or ""))
        if name:
            return name
        for s in self.get("brand.socials") or []:  # kanalo chat valdiklyje nėra - bet jis parašytas prie socials
            if isinstance(s, str) and "twitch.tv/" in s.lower() and "yourname" not in s.lower():
                return twitch_channel(s)
        return ""

    # ---- įvykių sąrašas (Stream Control) ----
    def record_event(self, ev: dict, when: float | None = None) -> bool:
        """Streamlabs įvykis į sąrašą (bet kuri gija). Dublikatai (tas pats id) - ne. -> ar įrašyta."""
        kind = ev.get("kind")
        if kind not in ("donation", "follow", "sub") or not ev.get("name"):
            return False
        typ = ev.get("type") or {"donation": "donation", "follow": "follow", "sub": "subscription"}[kind]
        entry = {"type": typ, "name": str(ev["name"]), "amount": ev.get("amount") or "",
                 "currency": ev.get("currency") or "", "message": ev.get("message") or "",
                 "months": ev.get("months"), "platform": ev.get("platform") or "",
                 "time": time.time() if when is None else float(when), "test": bool(ev.get("test")),
                 "id": str(ev.get("id") or "")}
        with self._ev_lock:
            if entry["id"]:
                if entry["id"] in self._ev_ids:
                    return False
                self._ev_ids.append(entry["id"])
            self._events.append(entry)
        self.event_added.emit()
        return True

    def feed(self) -> dict:
        """Studio (Live): chat, įvykiai, skaičiai. UI gijoje (chat centro konfigūravimas)."""
        out = self.live_info()
        hub = self.chat_hub()
        _seq, msgs, status = hub.snapshot(150) if hub is not None else (None, [], {})
        out["chat"] = {"configured": hub is not None, "status": {k: str(v) for k, v in (status or {}).items()},
                       "messages": [{"id": str(m.mid), "t": m.ts, "p": m.platform, "a": m.author, "c": m.color,
                                     "x": m.text, "k": m.kind} for m in msgs]}
        out["events"] = self.recent_events()[:40]
        out["has_token"] = bool((self.get("streamlabs.socket_token", "") or "").strip())
        return out

    def recent_events(self) -> list:
        """Įvykiai, naujausi pirmi (kopijos)."""
        with self._ev_lock:
            return [dict(e) for e in reversed(self._events)]

    # ---- paleidimas ----
    def start(self):
        self._stopping = False
        self._apply_streamlabs()
        o = self.get("obs_ws") or {}
        if o.get("auto"):
            self.connect_obs()

    def stop(self):
        self._stopping = True
        with self._cond:
            self._cond.notify_all()
        self._sl_stop.set()
        self._viewers_stop.set()
        self.obs.disconnect()

    # ---- OBS ----
    def connect_obs(self):
        o = self.get("obs_ws") or {}
        self.set("obs_ws.auto", True)
        fit = o.get("game_fit")
        self.obs.game_fit = tuple(fit) if isinstance(fit, list) and len(fit) == 4 and all(
            _num_ok(x) and x > 0 for x in fit) else None
        self.obs.connect(str(o.get("host") or "127.0.0.1"), int(o.get("port") or 4455), str(o.get("password") or ""))

    def disconnect_obs(self):
        self.set("obs_ws.auto", False)
        self.obs.disconnect()

    def setup_obs(self, base_url: str):
        return self.obs.setup_stream(base_url, self.layout, self._obs_state())

    # ---- žiūrovai ----
    def _viewers_loop(self, channel, stop):
        while not stop.is_set() and not self._stopping:
            if time.monotonic() - self._live_touch > VIEWERS_IDLE_S or channel != self.twitch_channel():
                break
            try:
                req = urllib.request.Request(f"https://decapi.me/twitch/viewercount/{channel}",
                                             headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=10) as r:
                    self.live.set_viewers(parse_viewers(r.read(200).decode("utf-8", "replace")))
            except OSError:  # nėra tinklo ar decapi.me neatsako: senstanti reikšmė pati taps null
                pass
            except Exception:  # noqa: BLE001
                log_exc("stream_viewers", "Twitch viewers not read")
            stop.wait(VIEWERS_EVERY_S)

    # ---- Streamlabs ----
    def _set_sl(self, text, color, stop=None):
        if stop is not None and stop.is_set():
            return
        if (text, color) != self.sl_status:
            self.sl_status = (text, color)
            self.status_changed.emit()

    def _apply_streamlabs(self):
        token = str(self.get("streamlabs.socket_token") or "").strip()
        if token == self._sl_token and (not token or (self._sl_thread and self._sl_thread.is_alive())):
            return
        self._sl_stop.set()
        self._sl_thread = None
        self._sl_token = token
        if not token or self._stopping:
            self._set_sl("Off", "faint")
            return
        self._sl_stop = threading.Event()
        self._set_sl("Connecting", "warn")
        self._sl_thread = threading.Thread(target=self._sl_run, args=(token, self._sl_stop),
                                           name="lth-streamlabs", daemon=True)
        self._sl_thread.start()

    def _sl_run(self, token, stop, url=None):
        delay = 2.0
        while not stop.is_set():
            if self.sl_status[1] != "bad":  # klaida matoma, kol tikrai prisijungiam
                self._set_sl("Connecting", "warn", stop)
            try:
                ws = wsclient.connect(url or SL_URL.format(token=token), timeout=10)
            except wsclient.WsHandshakeError as e:
                self._set_sl("Token rejected" if e.status in (401, 403) else f"Streamlabs error {e.status}", "bad",
                             stop)
            except (OSError, wsclient.WsError):
                self._set_sl("Can't reach Streamlabs", "bad", stop)
            else:
                try:
                    if self._sl_session(ws, stop):
                        delay = 2.0
                except (OSError, wsclient.WsError):
                    pass  # ryšys nutrūko - jungiamės iš naujo
                except Exception:
                    log_exc("streamlabs", "Streamlabs connection stopped")
                    raise
                finally:
                    ws.close()
                if self.sl_status[1] != "bad":
                    self._set_sl("Reconnecting", "warn", stop)
            stop.wait(delay)
            delay = min(60.0, delay * 2)

    def _sl_session(self, ws, stop) -> bool:
        """Vienas ryšys. True - buvo prisijungta (kitą kartą bandom greitai)."""
        ping_iv, ping_to = 25.0, 60.0
        now = time.monotonic()
        last_rx, next_ping = now, now + ping_iv
        ok = False
        while not stop.is_set():
            try:
                msg = ws.recv(1.0)
            except TimeoutError:
                msg = None
            now = time.monotonic()
            if msg is not None:
                last_rx = now
                kind, data = parse_socketio(msg)
                if kind == "open":
                    ping_iv = max(5.0, float(data.get("pingInterval", 25000)) / 1000.0)
                    ping_to = max(5.0, float(data.get("pingTimeout", 60000)) / 1000.0)
                    next_ping = now + ping_iv
                elif kind == "connect":
                    ok = True
                    self._set_sl("Connected", "good", stop)
                elif kind == "event" and data[0] == "event":
                    for ev in streamlabs_events(data[1] if len(data) > 1 else None):
                        if self.live.apply(ev):
                            self.live_event.emit(ev)
                        self.record_event(ev)
                        if ev.get("test"):
                            self._set_sl("Connected, test alert seen", "good", stop)
                elif kind == "ping":
                    ws.send_text("3" + (data or ""))
                elif kind == "error":
                    self._set_sl("Token rejected" if "auth" in str(data).lower() or "token" in str(data).lower()
                                 else f"Streamlabs: {str(data)[:40]}", "bad", stop)
                    return ok
                elif kind in ("close", "disconnect"):
                    return ok
            if now >= next_ping:
                ws.send_text("2")
                next_ping = now + ping_iv
            if now - last_rx > ping_iv + ping_to:
                return ok
        return ok
