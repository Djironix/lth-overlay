"""Phone view: pasirinkti overlay'ai telefone ar planšetėje tame pačiame tinkle.

Atskiras mažas HTTP serveris (OBS serveris lieka tik 127.0.0.1). Klausosi tik kol žmogus įjungęs „Phone view“.
  /          puslapis (phone_page.py; jokių duomenų jame nėra)
  /icon.png  ikona pradžios ekranui
  /frames    ilga užklausa: laukia, kol pasikeičia būsena ar vaizdas, ir grąžina tik pasikeitusias dalis
Tik GET. Kodas (128 bitai) - QR nuorodos dalyje po #: ji į serverį nesiunčiama, o „Add to Home Screen“ ją išsaugo
(slapukas ten pasimestų: iOS pradžios ekrano programa jų iš Safari nepaveldi). Puslapis kodą siunčia X-LTH-Key
antraštėje, todėl kita svetainė už telefoną paprašyti negali. „New code“ - seni telefonai atjungiami iškart.

Kadrai: savas ObsServer egzempliorius be HTTP dalies (paslėptos valdiklių kopijos, UI gija). UI gijoje tik
nupiešiama; palyginama ir suspaudžiama telefono užklausos gijoje.
"""
from __future__ import annotations

import copy
import ipaddress
import json
import secrets
import socket
import struct
import sys
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler
from socketserver import TCPServer, ThreadingMixIn
from urllib.parse import parse_qs, urlsplit

import numpy as np
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter

from . import lan
from .log import log_exc
from .obs import ObsServer
from .phone_page import BG, CSP, PAGE
from .registry import BY_NAME
from .widgets.table import TableWidget

FIRST_PORT, PORTS = 8398, 20
FPS = (5, 10, 15, 30)
MAX_CONNS = 24
MAX_CONNS_IP = 8  # vienas įrenginys negali užimti visų
WAIT_S = 20.0  # tiek ryšys gali tylėti (tarp užklausų arba nebaigęs antraščių)
SEND_S = 10.0
HOLD_S = 4.0  # tiek laikoma užklausa, kai niekas nesikeičia
SEEN_S = 6.0  # telefonas laikomas prijungtu
WRONG_MAX, WRONG_S = 10, 60.0  # neteisingų kodų iš vieno adreso
MAX_PATH = 4096
MAX_WIDGETS = 32
MAX_PX = 2_600_000  # vieno kadro taškų riba
MAX_PX_FAST = 450_000  # sklandiems valdikliams (žemėlapis, Inputs): perpiešiami 15 kartų per s.
ZOOM_MAX = 4.0
SKIP = ("garage_cover",)
TILE_W, TILE_H = 32, 16


def choices() -> list:
    """Valdikliai, kuriuos galima rodyti telefone (be pelės valdiklių)."""
    from .registry import ordered_specs
    return [s for s in ordered_specs() if s.name not in SKIP and s.base not in SKIP
            and not getattr(s.load(), "INTERACTIVE", False)]


# ---------------------------------------------------------------- vaizdas
def png(px: np.ndarray) -> bytes:
    """uint32 0xffRRGGBB -> PNG (RGB, „Up“ filtras, greitas zlib): ~5 kartus greičiau nei QImage.save."""
    h, w = px.shape
    rgb = np.ascontiguousarray(px).view(np.uint8).reshape(h, w, 4)[:, :, 2::-1].reshape(h, w * 3)
    rows = np.empty((h, w * 3 + 1), np.uint8)
    rows[:, 0] = 2
    rows[0, 1:] = rgb[0]
    np.subtract(rgb[1:], rgb[:-1], out=rows[1:, 1:])

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(data, zlib.crc32(kind)))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 1)) + chunk(b"IEND", b""))


class _Tiles:
    """Kada (seq) kuri vaizdo dalis keitėsi paskutinį kartą: kiekvienam telefonui siunčiama tik tai, ko jis neturi."""

    def __init__(self, px, seq):
        self.px, self.seq = px, seq
        h, w = px.shape
        self.when = np.full((-(-h // TILE_H), -(-w // TILE_W)), seq, np.int64)

    def update(self, px, seq):
        diff = px != self.px
        rows = np.logical_or.reduceat(diff.any(axis=1), np.arange(0, px.shape[0], TILE_H))
        cols = np.arange(0, px.shape[1], TILE_W)
        for b in np.flatnonzero(rows):
            band = diff[b * TILE_H:(b + 1) * TILE_H].any(axis=0)
            self.when[b, np.logical_or.reduceat(band, cols)] = seq
        self.px, self.seq = px, seq

    def rects(self, have: int) -> list:
        """[(x, y, w, h)]: gretimos juostos sujungiamos."""
        h, w = self.px.shape
        new = self.when > have
        out = []
        for b in np.flatnonzero(new.any(axis=1)):
            c = np.flatnonzero(new[b])
            x0, x1 = int(c[0]), int(c[-1]) + 1
            if out and out[-1][3] == b:
                p = out[-1]
                out[-1] = (min(p[0], x0), p[1], max(p[2], x1), int(b) + 1)
            else:
                out.append((x0, int(b), x1, int(b) + 1))
        if sum((r[2] - r[0]) * (r[3] - r[1]) for r in out) > 0.7 * new.size:
            return [(0, 0, w, h)]
        return [(a * TILE_W, t * TILE_H, min(w, c * TILE_W) - a * TILE_W, min(h, d * TILE_H) - t * TILE_H)
                for a, t, c, d in out]


def pack(lw: int, cap: int = 0) -> int:
    """Plotis ir aukščio riba (lentelėms, 0 - be ribos) viename kadro rakto skaičiuje."""
    return lw | cap << 12


class _Pixels:
    __slots__ = ("px",)

    def __init__(self, px):
        self.px = px


# Siauram ekranui: stulpeliai, kurių atsisakoma, kol lentelė telpa (nuo mažiausiai svarbių)
_DROP = ("license", "flag", "tire", "irchange", "carname", "team", "pitstops", "lapsdone", "start", "change", "irating",
         "leadergap", "laps", "brand", "best", "last", "catch", "interval", "delta", "status", "pit")


class _Settings:
    """config vienai telefono valdiklio kopijai: tie patys nustatymai, tik plotis ir dydis pagal telefoną."""

    def __init__(self, config, name, lw, cap):
        self._config, self._name, self._lw, self._cap = config, name, lw, cap
        self.refresh()

    def __getattr__(self, k):
        return getattr(self._config, k)

    def refresh(self):
        c = copy.deepcopy(self._config.widget(self._name))
        k = self._lw / max(1.0, float(c.get("width") or 300) or 300)
        mode = BY_NAME[self._name].load().HEIGHT_MODE
        if mode == "free" and c.get("height"):
            c["height"] = round(float(c["height"]) * k)  # grafikos proporcijos išlieka
        elif mode == "rows" and self._cap:
            c["height"] = min(float(c.get("height") or 1e4), self._cap)  # tiek eilučių, kiek telpa ekrane
        c.update(width=self._lw, scale=1.0, opacity=1.0, visible=True)
        self._own = c
        self.fitted = False

    def widget(self, name):
        return self._own if name == self._name else self._config.widget(name)


class _Ctx:
    def __init__(self, app, name, lw, cap):
        self._app = app
        self.config = _Settings(app.config, name, lw, cap)

    def __getattr__(self, k):
        return getattr(self._app, k)


class Frames(ObsServer):
    """Valdiklių piešimas telefonui: ObsServer be HTTP dalies, su savu laikmačiu. Kol niekas nežiūri - stovi."""

    zoom_max = ZOOM_MAX
    _wake = Signal()

    def __init__(self, ctx):
        super().__init__(ctx)
        self._awake = False
        self._tiles = {}
        self._enc = threading.Lock()
        self._last = {}  # raktas -> kada piešta
        self.fps_now = 15
        self.gen = 0  # didėja, kai atsiranda naujų kadrų
        self.news = threading.Condition()
        self._wake.connect(self._start_timer, Qt.ConnectionType.QueuedConnection)

    @property
    def cfg(self) -> dict:
        return {"enabled": False, "fps": self.fps_now}

    def _refresh_layout(self):
        pass

    def _start_timer(self):
        if self._awake:
            self.timer.start(self.interval_ms())

    def set_fps(self, fps: int):
        self.fps_now = fps
        if self.timer.isActive():
            self.timer.setInterval(self.interval_ms())

    def stop(self):
        with self._lock:
            self._awake = False
        super().stop()
        self._tiles.clear()
        self._last.clear()

    def tell(self):
        with self.news:
            self.gen += 1
            self.news.notify_all()

    def wait(self, gen: int, timeout: float):
        with self.news:
            self.news.wait_for(lambda: self.gen != gen, timeout)

    # ---- UI gija ----
    def _tick(self):
        seq = self._seq
        super()._tick()
        if self._seq != seq:
            self.tell()
        with self._lock:
            if self._wanted or self._inst:
                return
            self._awake = False
        self.timer.stop()

    def _forget(self):
        super()._forget()
        for d in (self._tiles, self._last):
            for k in [k for k in list(d) if k not in self._wanted]:
                d.pop(k, None)

    def _widget(self, key):
        fresh = key not in self._inst
        w = super()._widget(key)
        if fresh:
            w.obs_width = key[2] & 0xfff
            w.ctx = _Ctx(self.ctx, key[0], w.obs_width, key[2] >> 12)
            w.apply_settings()
        return w

    def _changed(self, name=None):
        for key, w in self._inst.items():
            if name in (None, key[0]):
                w.ctx.config.refresh()

    def widget_changed(self, name: str):
        self._changed(name)
        super().widget_changed(name)

    def all_widgets_changed(self):
        self._changed()
        super().all_widgets_changed()

    @staticmethod
    def _fit(w, snap):
        """Lentelė platesnė už telefoną - atsisakoma mažiau svarbių stulpelių (tekstas nemažinamas)."""
        s = w.ctx.config
        if s.fitted or not isinstance(w, TableWidget):
            return
        w.content_key(snap)
        for col in _DROP:
            if w.content_min_width() <= w.obs_width:
                break
            if col in w._all_cols:
                s._own["columns"] = {**(s._own.get("columns") or {}), col: False}
                w.content_key(snap)
        s.fitted = True

    def _render(self, name, demo, snap, lw=0):
        key = (name, demo, lw)
        w = self._widget(key)
        if snap.connected and not w.FAST_CAPABLE:  # lentelės - tiek pat kartų per s., kiek ir ekrane
            now = time.monotonic()
            if now - self._last.get(key, -9.0) < BY_NAME[name].rate * 0.1 - 0.05:
                return
            self._last[key] = now
        self._fit(w, snap)
        super()._render(name, demo, snap, lw)

    def _zoom_for(self, key, now):
        z = super()._zoom_for(key, now)
        w = self._inst.get(key)
        if w is not None and z > 1.0:
            px = max(1, w.target_width()) * max(1, w.height())
            top = MAX_PX_FAST if w.FAST_CAPABLE else MAX_PX
            while z > 1.0 and px * z * z > top:
                z -= 0.25
        return z

    def _encode(self, img: QImage):
        img.setDevicePixelRatio(1.0)
        flat = QImage(img.size(), QImage.Format.Format_RGB32)
        flat.fill(QColor(BG))
        p = QPainter(flat)
        p.drawImage(0, 0, img)
        p.end()
        px = np.frombuffer(flat.constBits(), np.uint32).reshape(flat.height(), flat.bytesPerLine() // 4)
        return _Pixels(px[:, :flat.width()].copy())

    # ---- užklausų gijos ----
    def want(self, name, demo, zoom, lw):
        out = self.frame(name, demo, zoom, lw)
        with self._lock:
            sleeping, self._awake = not self._awake, True
        if sleeping:
            try:
                self._wake.emit()
            except RuntimeError:
                pass  # programa jau užsidaro
        return out

    def patches(self, key, have: int, zoom):
        """None - nieko naujo; kitaip (seq, plotis, aukštis, zoom, [(x, y, png)]). key - (name, demo, pack())."""
        name, demo, size = key
        seq, img, z = self.want(name, demo, zoom, size)
        if not isinstance(img, _Pixels):
            return None
        with self._enc:
            t = self._tiles.get(key)
            if t is None or t.px.shape != img.px.shape:
                t = self._tiles[key] = _Tiles(img.px, seq)
            elif seq > t.seq:
                t.update(img.px, seq)
            seq, px, rects = t.seq, t.px, t.rects(have)
        if not rects:
            return None
        h, w = px.shape
        return seq, w, h, z, [(x, y, png(px[y:y + b, x:x + a])) for x, y, a, b in rects]


# ---------------------------------------------------------------- HTTP
class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # vienas ryšys visoms užklausoms
    server_version, sys_version = "LTH", ""
    timeout = SEND_S * 2
    disable_nagle_algorithm = True
    phone = None

    def log_message(self, *a):
        pass

    def end_headers(self):
        for k, v in (("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                     ("Content-Security-Policy", CSP), ("Referrer-Policy", "no-referrer"),
                     ("Cross-Origin-Resource-Policy", "same-origin"), ("Cross-Origin-Opener-Policy", "same-origin"),
                     ("X-Frame-Options", "DENY")):
            self.send_header(k, v)
        super().end_headers()

    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", close=False):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if close:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def send_error(self, code, message=None, explain=None):  # bazinė klasė savo tekste kartotų užklausą
        self._send(int(code), b"", close=True)

    def parse_request(self):
        ok = super().parse_request()
        self.server.busy(self.connection, True)
        return ok

    def handle_one_request(self):
        super().handle_one_request()
        self.server.busy(self.connection, False)

    def _host_ok(self) -> bool:
        """IP adresas arba šio kompiuterio vardas: svetimas domenas, nukreiptas į šį adresą (DNS rebinding), netinka."""
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1:
            return False
        host = hosts[0].strip().lower()
        if host.startswith("["):
            host = host[1:].split("]", 1)[0]
        elif host.count(":") == 1:
            host = host.split(":", 1)[0]
        try:
            ipaddress.ip_address(host)
            return True
        except ValueError:
            own = socket.gethostname().lower()
            return bool(host) and host in ("localhost", own, own + ".local")

    def do_GET(self):  # noqa: N802
        if not self._host_ok():
            return self._send(403, b"Wrong Host", close=True)
        if len(self.path) > MAX_PATH:
            return self._send(414, close=True)
        if self.headers.get("Transfer-Encoding") or (self.headers.get("Content-Length") or "0").strip() != "0":
            return self._send(400, close=True)
        try:
            u = urlsplit(self.path)
        except ValueError:
            return self._send(400, close=True)
        if u.path == "/":
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if u.path == "/icon.png":
            return self._send(200, self.phone.icon, "image/png")
        if u.path != "/frames":
            return self._send(404)
        ip = self.client_address[0]
        key = self.headers.get("X-LTH-Key") or ""
        code = self.phone.check(ip, key)
        if code == 200:
            try:
                q = parse_qs(u.query, max_num_fields=8)
            except ValueError:
                return self._send(400, close=True)
            code, body = self.phone.poll(self.server, ip, key, q, self._alive)
            if code == 200:
                return self._send(200, body, "application/octet-stream")
            if not code:  # telefonas nebelaukia
                self.close_connection = True
                return None
        return self._send(code, close=True)

    def _alive(self) -> bool:
        """Ar telefonas dar laukia atsakymo."""
        s = self.connection
        try:
            s.settimeout(0)
            return s.recv(1, socket.MSG_PEEK) != b""
        except (BlockingIOError, InterruptedError):
            return True
        except OSError:
            return False
        finally:
            try:
                s.settimeout(self.timeout)
            except OSError:
                pass


class _Server(ThreadingMixIn, TCPServer):
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"
    request_queue_size = 32

    def __init__(self, addr, phone):
        self.phone = phone
        self.closing = False
        self._conns = {}  # ryšys -> [adresas, nuo kada laukiama užklausos | None]
        self._lock = threading.Lock()
        super().__init__(addr, type("Handler", (_Handler,), {"phone": phone}))

    def server_bind(self):
        if sys.platform == "win32":  # kitaip dvi programos klausytųsi to paties prievado
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def verify_request(self, request, client_address):
        ip = client_address[0]
        return lan.is_private(ip) and (ip.startswith("127.") or self.phone.is_own(request.getsockname()[0]))

    def process_request(self, request, client_address):
        ip = client_address[0]
        old = None
        with self._lock:
            mine = [c for c, v in self._conns.items() if v[0] == ip]
            pool = mine if len(mine) >= MAX_CONNS_IP else self._conns if len(self._conns) >= MAX_CONNS else None
            if pool is not None:  # vieta - iš seniausiai tylinčio
                idle = [c for c in pool if self._conns[c][1] is not None]
                old = min(idle, key=lambda c: self._conns[c][1], default=None)
                if old is not None:
                    del self._conns[old]
            full = pool is not None and old is None
            if not full:
                self._conns[request] = [ip, time.monotonic()]
        if old is not None:
            self._cut(old)
        if full:
            return self.shutdown_request(request)
        return super().process_request(request, client_address)

    @staticmethod
    def _cut(conn):
        try:
            conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def busy(self, request, on: bool):
        with self._lock:
            if request in self._conns:
                self._conns[request][1] = None if on else time.monotonic()

    def service_actions(self):
        now = time.monotonic()
        with self._lock:
            late = [c for c, v in self._conns.items() if v[1] is not None and now - v[1] > WAIT_S]
        for c in late:
            self._cut(c)

    def count(self) -> int:
        with self._lock:
            return len(self._conns)

    def shutdown_request(self, request):
        with self._lock:
            self._conns.pop(request, None)
        super().shutdown_request(request)

    def close_all(self):
        self.closing = True
        self.phone.frames.tell()
        self.shutdown()
        self.server_close()
        with self._lock:
            conns = list(self._conns)
        for c in conns:
            self._cut(c)

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], OSError):
            log_exc("phone-http", "Phone view request failed")


class _Run:
    """Vienas serverio įjungimas: sava gija, kuri laukia prievado ir seka tinklo adresus."""

    def __init__(self, port: int):
        self.port = port  # 0 - pirmas laisvas
        self.stop = threading.Event()
        self.httpd = None
        self.adapters = []
        self.error = ""
        self.thread = None


class PhoneServer(QObject):
    _bound = Signal(int)

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.frames = Frames(ctx)
        self.icon = b""
        self._run = None
        self._epoch = secrets.token_hex(4)
        self._rev = 0
        self._key = ""
        self._names = ()  # ((name, title), ...)
        self._seen = {}  # adresas -> kada paskutinį kartą klausta
        self._wrong = {}  # adresas -> [kiek, kada]
        self._lock = threading.Lock()
        self._bound.connect(self._save_port, Qt.ConnectionType.QueuedConnection)

    # ---- nustatymai (UI gija) ----
    @property
    def cfg(self) -> dict:
        c = self.ctx.config.data.get("phone")
        if not isinstance(c, dict):
            from .config import DEFAULT_CONFIG
            c = self.ctx.config.data["phone"] = copy.deepcopy(DEFAULT_CONFIG["phone"])
        return c

    def fps(self) -> int:
        return self.cfg.get("fps") if self.cfg.get("fps") in FPS else 15

    def names(self) -> list:
        ws = self.cfg.get("widgets")
        ok = {s.name for s in choices()}
        return [n for n in dict.fromkeys(ws if isinstance(ws, list) else ()) if isinstance(n, str) and n in ok]

    def _port(self) -> int:
        p = self.cfg.get("port")
        return p if isinstance(p, int) and 1024 <= p <= 65535 else 0

    def apply(self):
        """Įjungia / išjungia ir pritaiko nustatymus. Klaida čia overlay'ų neliečia."""
        try:
            self._apply()
        except Exception:  # noqa: BLE001
            log_exc("phone", "Phone view failed")

    def _apply(self):
        c = self.cfg
        if not c.get("enabled"):
            return self.stop()
        if not isinstance(c.get("key"), str) or len(c["key"]) < 22:
            c["key"] = secrets.token_urlsafe(16)
            self.ctx.save_config_soon()
        self._key = c["key"]
        self._names = tuple((n, BY_NAME[n].title) for n in self.names())
        self.frames.set_fps(self.fps())
        if not self.icon:
            self.icon = _icon()
        r = self._run
        if r is not None and self._port() not in (0, r.port):
            self.stop()
            r = None
        if r is None:
            r = self._run = _Run(self._port())
            r.thread = threading.Thread(target=self._serve, args=(r,), name="lth-phone", daemon=True)
            r.thread.start()
        self._news()

    def _news(self):
        self._rev += 1
        self.frames.tell()

    def stop(self, wait_s: float = 0.0):
        r, self._run = self._run, None
        if r is not None:
            r.stop.set()
            if r.httpd is not None:
                r.httpd.closing = True
            self.frames.tell()
            self.frames.stop()
            self._seen.clear()
            if wait_s and r.thread is not None:
                r.thread.join(wait_s)

    def new_code(self):
        """Seni telefonai atjungiami iškart."""
        self.cfg["key"] = self._key = secrets.token_urlsafe(16)
        with self._lock:
            self._seen.clear()
            self._wrong.clear()
        self.ctx.save_config_soon()
        self._news()

    def other_port(self):
        """Prievadas užimtas kitos programos: imamas kitas laisvas (telefoną reikės nuskaityti iš naujo)."""
        self.stop()
        self.cfg["port"] = 0
        self.apply()

    def _save_port(self, port: int):
        if self._run is not None and self._run.port == port and self.cfg.get("port") != port:
            self.cfg["port"] = port
            self.ctx.save_config_soon()

    # ---- valdiklių pakeitimai ----
    def widget_changed(self, name: str):
        self.frames.widget_changed(name)

    def all_widgets_changed(self):
        self.frames.all_widgets_changed()

    def drop(self, name: str):
        self.frames.drop(name)
        ws = self.cfg.get("widgets")
        if isinstance(ws, list) and name in ws:
            ws.remove(name)
        if self._run is not None:
            self._names = tuple(x for x in self._names if x[0] != name)
            self._news()

    def active_names(self) -> set:
        return self.frames.active_names()

    # ---- būsena ----
    def running(self) -> bool:
        r = self._run
        return r is not None and r.httpd is not None

    def error(self) -> str:
        return self._run.error if self._run is not None else ""

    def adapters(self) -> list:
        r = self._run
        return r.adapters if r is not None else []

    def address(self) -> str:
        """Kompiuterio adresas telefonui: žmogaus pasirinktas adapteris arba tinkamiausias."""
        found = self.adapters()
        name = self.cfg.get("adapter")
        return next((a.ip for a in found if name and a.name == name), found[0].ip if found else "")

    def is_own(self, ip: str) -> bool:
        return self.address() in ("", ip)

    def base_url(self) -> str:
        ip = self.address()
        return f"http://{ip}:{self._run.port}/" if ip and self.running() else ""

    def url(self) -> str:
        """Pilna nuoroda su kodu (QR)."""
        base = self.base_url()
        return f"{base}#k={self._key}" if base else ""

    def devices(self) -> int:
        now = time.monotonic()
        with self._lock:
            return sum(now - t < SEEN_S for t in self._seen.values())

    # ---- serverio gija ----
    def _serve(self, r: _Run):
        try:
            t0 = time.monotonic()
            while not r.stop.is_set():
                r.adapters = lan.adapters()
                if r.httpd is None:
                    self._bind(r)
                quick = r.httpd is None and time.monotonic() - t0 < 3.0  # ankstesnis serveris dar užsidaro
                r.stop.wait(0.3 if quick else 5.0)
        except Exception:  # noqa: BLE001
            r.error = "Phone view could not start"
            log_exc("phone-serve", "Phone view failed")
        finally:
            httpd, r.httpd = r.httpd, None
            if httpd is not None:
                httpd.close_all()

    def _bind(self, r: _Run):
        for port in [r.port] if r.port else range(FIRST_PORT, FIRST_PORT + PORTS):
            if not r.port and port == self.ctx.obs.port():
                continue
            try:
                httpd = _Server(("0.0.0.0", port), self)
            except OSError:
                continue
            r.port, r.error = port, ""
            threading.Thread(target=httpd.serve_forever, args=(0.25,), name="lth-phone-http", daemon=True).start()
            r.httpd = httpd
            try:
                self._bound.emit(port)
            except RuntimeError:
                pass  # programa jau užsidaro
            return
        r.error = f"Port {r.port} is busy" if r.port else "No free port"

    # ---- užklausų gijos ----
    def check(self, ip: str, key: str) -> int:
        """200 / 401 / 429 (per daug neteisingų kodų iš to paties adreso)."""
        now = time.monotonic()
        with self._lock:
            w = self._wrong.get(ip)
            if w is not None and now - w[1] > WRONG_S:
                del self._wrong[ip]
                w = None
            if w is not None and w[0] >= WRONG_MAX:
                return 429
            if self._key and secrets.compare_digest(key[:128].encode("utf-8", "replace"), self._key.encode()):
                self._seen[ip] = now
                for k in [k for k, t in self._seen.items() if now - t > 60]:
                    del self._seen[k]
                return 200
            if key:
                if w is None:
                    if len(self._wrong) >= 256:
                        del self._wrong[min(self._wrong, key=lambda k: self._wrong[k][1])]
                    w = self._wrong[ip] = [0, now]
                w[0] += 1
                w[1] = now
        return 401

    def poll(self, server, ip: str, key: str, q: dict, alive):
        """(kodas, kūnas). Laukia iki HOLD_S, kol kas nors pasikeičia. Kūnas: 4 baitai JSON ilgis, JSON, PNG dalys."""
        ver = (q.get("v") or [""])[0]
        demo = (q.get("d") or [""])[0] == "1"
        same_run = ver.startswith(self._epoch + ".")  # kitas paleidimas - kiti kadrų numeriai
        want = []
        for part in (q.get("w") or [""])[0].split(";")[:MAX_WIDGETS]:
            f = part.split(",")
            if len(f) == 5 and all(x.isascii() and x.isdecimal() and len(x) < 18 for x in f[1:4]):
                have, lw, cap = map(int, f[1:4])
                size = pack(max(120, min(2000, lw)), max(100, min(4000, cap)) if cap else 0)
                want.append((f[0], have if same_run else 0, size, f[4][:6]))
        end = time.monotonic() + HOLD_S
        while True:
            gen = self.frames.gen
            if server.closing or not secrets.compare_digest(key[:128].encode("utf-8", "replace"), self._key.encode()):
                return (0, b"") if server.closing else (401, b"")
            names, on = self._names, bool(self.ctx.engine.latest.connected)
            now_ver = f"{self._epoch}.{self._rev}.{int(on)}"
            allowed = {n for n, _ in names}
            head, blobs = [], []
            for name, have, size, zoom in want:
                got = self.frames.patches((name, demo, size), have, zoom) if name in allowed else None
                if got is not None:
                    seq, w, h, z, parts = got
                    head.append({"n": name, "s": seq, "w": w, "h": h, "z": z, "l": size & 0xfff, "c": size >> 12,
                                 "t": int(BY_NAME[name].load().HEIGHT_MODE == "rows"),
                                 "p": [[x, y, len(b)] for x, y, b in parts]})
                    blobs += [b for _, _, b in parts]
            now = time.monotonic()
            if head or now_ver != ver or now >= end:
                info = {"v": now_ver, "on": on, "f": head}
                if now_ver != ver:
                    info["w"] = names
                js = json.dumps(info, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                return 200, b"".join([struct.pack(">I", len(js)), js, *blobs])
            with self._lock:
                self._seen[ip] = now
            self.frames.wait(gen, min(0.5, end - now))
            if not alive():
                return 0, b""


def _icon() -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from .brand import app_icon
    pm = app_icon().pixmap(148, 148)
    img = QImage(180, 180, QImage.Format.Format_RGB32)
    img.fill(QColor(BG))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawPixmap(16, 16, 148, 148, pm)
    p.end()
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba.data())
