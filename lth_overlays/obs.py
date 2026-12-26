"""OBS / naršyklės šaltinis: kiekvienas overlay kaip atskiras Browser Source.

Paprastas HTTP serveris tik 127.0.0.1 (niekas iš tinklo neprieina, Windows ugniasienė neklausia).
Kadrai piešiami UI gijoje atskiromis (niekada nerodomomis) valdiklių kopijomis - tik tų valdiklių,
kuriuos OBS tuo metu prašo, todėl išjungtas OBS nieko nekainuoja. PNG išlaiko permatomumą.

URL:
  /                      sąrašas su nuorodomis
  /w/<valdiklis>         vienas valdiklis (Browser Source dydis = valdiklio dydis); ?fit=1 - talpinamas į langą
  /layout?screen=0       visas išdėstymas pagal monitorių (Browser Source = monitoriaus rezoliucija)
  /f/<valdiklis>.png     paskutinis kadras (have=<seq>: 204, jei nepasikeitė)
  /layout.json           valdiklių padėtys
  /stream/<scene>        stream paketo scena (intro|starting|live|brb|outro), žr. data/stream/CONTRACT.md
  /stream/assets/<f>     scenų failai; /stream/fonts/<f> šriftai; /stream/logo logotipas
  /stream/state.json     būsena (long-poll ?v=<versija>); /stream/live.json žiūrovai, aukos...
  /stream/widgets.json   LTH overlay'ai (Relative, Standings...) stream scenoms: [{name, title, cat, w, h}]
  /stream/program        vienas puslapis, pats sekantis sceną (OBS); /stream/studio?k=<raktas> redaktorius - tik
                         programos Stream skirtuke (raktas kiekvienam paleidimui naujas; naršyklei - 403)
  /stream/media/<scena>  scenos paveikslėlis / vaizdo įrašas (Range užklausos)
  /stream/feed.json      Studio (Live): chat, įvykiai, skaičiai; /stream/preview - programos langelis (Stream Control)
GET: tik šio serverio puslapiams ir žmogaus / OBS atidarytiems adresams (_foreign); kitų svetainių užklausos - 403.
POST (Host / Origin - šis serveris, Content-Length, be CORS; X-LTH-Studio: šio paleidimo studijos raktas):
  /stream/state.json     būsenos pakeitimai (JSON merge patch) -> {ok, version, state}
  /stream/logo           logotipas (PNG / JPG / GIF / WEBP baitai)
  /stream/media?scene=s  scenos medija (baitai; &clear=1 - pašalina)
  /stream/devices        kamerų sąrašas iš puslapio {"cameras": [{id, name}]}; be rakto (siunčia ir OBS), tik JSON
"""
from __future__ import annotations

import json
import math
import os
import re
import secrets
import socket
import struct
import sys
import threading
import time
import traceback
import zlib
from concurrent.futures import TimeoutError as FutureTimeout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import numpy as np
from PySide6.QtCore import QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QImage, QRegion
from PySide6.QtWidgets import QWidget

from .config import app_dir
from .registry import BY_NAME, WIDGETS

try:
    from .log import log_once
except ImportError:  # bendro žurnalo modulio dar nėra
    _logged = set()

    def log_once(key: str, text: str):
        """Viena klaida - vieną kartą per paleidimą, į ui.log."""
        if key in _logged:
            return
        _logged.add(key)
        try:
            with open(os.path.join(app_dir(), "ui.log"), "a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
        except OSError:
            pass

DEFAULT_PORT = 8399
ZOOM_MAX = 2.0
DROP_S = 10.0  # tiek laiko laikomas nebenaudojamo pločio valdiklis (tempiant Studio jų atsiranda daug)
IDLE_S = 3.0  # tiek sekundžių be užklausų - valdiklio kadrai nebepiešiami
LW_MAX = 8  # tiek skirtingų pločių vienam valdikliui vienu metu; daugiau - išmetamas seniausiai prašytas
LW_BUSY_S = 0.25  # neseniau prašytas plotis dar rodomas - jo neišmetam (naujas palaukia)
NEW_PER_TICK = 2  # tiek naujų valdiklių sukuriama per vieną laikmačio žingsnį (kitaip UI trumpam sustotų)
TIMEOUT_S = 15.0  # tiek laukiama tylinčio kliento
MEDIA_TIMEOUT_S = 300.0  # naršyklė vaizdo įrašą skaito protarpiais: kol nereikia, sustoja
MAX_CONNS = 96  # ryšių (gijų) vienu metu; OBS, Studio ir peržiūra kartu naudoja iki ~20
BLANK_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360606060000000050001"
    "a5f645400000000049454e44ae426082")  # 1x1 permatomas

# fit=w: LTH overlay'us stream scenoje. Vaizdas visada tiksliai lango pločio, aukštis - pagal turinį (puslapis jį
# praneša scenai: LTH_STREAM.overlaySize). Mastelis = lango plotis / valdiklio plotis (iframe data-lw), todėl jis
# nepriklauso nuo eilučių, klasių ar to, ką puslapis matė anksčiau - Studio ir OBS visada rodo tą patį.
# fit=1: valdiklis telpa į langą (chat langelis). Mastelis - pagal didžiausią matytą dydį (X-Rev - iš naujo).
# &z - kiek kartų smulkiau piešti, kad padidintas vaizdas būtų ryškus.
PAGE_ONE = """<!doctype html><html><head><meta charset="utf-8"><title>LTH %(title)s</title>
<style>html,body{margin:0;background:transparent;overflow:hidden}img{display:block;position:absolute;left:0;top:0}</style>
</head><body><img id="i" alt=""><script>
const name=%(name)s, iv=%(iv)d, fit=%(fit)s; let seq=-1, last=null, rev='', mw=0, mh=0, w=0, h=0, uw=0, um=0;
const img=document.getElementById('i');
const want=()=>{ if(fit!=='w') return 0; try{ return +frameElement.dataset.lw||0; }catch(e){ return 0; } };
let ask=0, askT=0;  // tempiant plotis keičiasi greičiau nei spėjam nupiešti: laukiam prašyto kadro ir tik tada kito
const lwNow=()=>{ const l=want(); if(l!==ask&&(!askT||performance.now()-askT>600)){ ask=l; askT=performance.now(); } return ask; };
const scale=()=>{
  if(fit==='w'){ if(!w) return 1; const l=want(); return innerWidth/(l&&uw?w*Math.max(l,um)/uw:w); }
  return fit&&mw?Math.min(innerWidth/mw,innerHeight/mh):1;
};
function place(){
  if(!w) return;
  const k=scale(); img.style.width=w*k+'px'; img.style.height=h*k+'px';
  if(fit===true){ img.style.left=(innerWidth-mw*k)/2+'px'; img.style.top=(innerHeight-mh*k)/2+'px'; }
}
addEventListener('resize',place);
async function loop(){
  try{
    const z=Math.min(2,Math.max(1,Math.ceil(scale()*(window.devicePixelRatio||1)*4)/4));
    const r=await fetch('/f/'+name+'.png?have='+seq+'&z='+z+'&lw='+lwNow()+'%(demo)s',{cache:'no-store'});
    if(r.status===200){
      seq=+(r.headers.get('X-Seq')||0); askT=0;
      const rz=+(r.headers.get('X-Zoom')||1), rr=r.headers.get('X-Rev')||'', u=URL.createObjectURL(await r.blob());
      await new Promise(ok=>{ img.onload=img.onerror=ok; img.src=u; });
      if(last) URL.revokeObjectURL(last); last=u;
      w=img.naturalWidth/rz; h=img.naturalHeight/rz;
      if(w>1&&h>1){ if(rr!==rev){ rev=rr; mw=mh=0; } mw=Math.max(mw,w); mh=Math.max(mh,h);
        uw=+(r.headers.get('X-W')||w); um=+(r.headers.get('X-Min')||0);
        if(fit==='w'){ try{ parent.LTH_STREAM.overlaySize(frameElement,{w,h,uw,um}); }catch(e){} } }
      place();
    }
  }catch(e){ await new Promise(s=>setTimeout(s,1500)); }
  setTimeout(loop, iv);
}
loop();
</script></body></html>"""

PAGE_LAYOUT = """<!doctype html><html><head><meta charset="utf-8"><title>LTH layout</title>
<style>html,body{margin:0;background:transparent;overflow:hidden;width:100vw;height:100vh}
img{position:absolute;display:block}</style></head><body><script>
const screen_i=%(screen)d, iv=%(iv)d, demo=%(demo)s; const els={};
function frameLoop(name){
  const st={seq:-1,last:null}; els[name].src_owner=st;
  async function loop(){
    const el=els[name]; if(!el||el.src_owner!==st) return;
    try{
      const r=await fetch('/f/'+name+'.png?have='+st.seq+(demo?'&demo=1':''),{cache:'no-store'});
      if(r.status===200){ st.seq=+(r.headers.get('X-Seq')||0); const z=+(r.headers.get('X-Zoom')||1);
        const u=URL.createObjectURL(await r.blob());
        el.onload=()=>{ if(st.last) URL.revokeObjectURL(st.last); st.last=u; el.style.width=el.naturalWidth/z+'px'; }; el.src=u; }
    }catch(e){ await new Promise(s=>setTimeout(s,1500)); }
    setTimeout(loop, iv);
  }
  loop();
}
async function layout(){
  try{
    const r=await fetch('/layout.json?screen='+screen_i,{cache:'no-store'}); const L=await r.json();
    const seen=new Set();
    for(const w of L.widgets){
      seen.add(w.name);
      let el=els[w.name];
      if(!el){ el=document.createElement('img'); document.body.appendChild(el); els[w.name]=el; frameLoop(w.name); }
      el.style.left=w.x+'px'; el.style.top=w.y+'px';
    }
    for(const n of Object.keys(els)){ if(!seen.has(n)){ els[n].remove(); delete els[n]; } }
  }catch(e){}
  setTimeout(layout, 1000);
}
layout();
</script></body></html>"""


# Stream Control peržiūra: 1920x1080 puslapis, sumažintas iki langelio
PAGE_PREVIEW = b"""<!doctype html><html><head><meta charset="utf-8"><title>LTH preview</title><style>
html,body{margin:0;background:#000;overflow:hidden;width:100%;height:100%}
iframe{position:absolute;left:0;top:0;width:1920px;height:1080px;border:0;transform-origin:0 0}
</style></head><body><iframe id="f" src="program?preview=1" allow="autoplay"></iframe><script>
function fit(){const k=Math.min(innerWidth/1920,innerHeight/1080),f=document.getElementById("f");
f.style.transform="scale("+k+")";f.style.left=((innerWidth-1920*k)/2)+"px";f.style.top=((innerHeight-1080*k)/2)+"px";}
addEventListener("resize",fit);fit();
</script></body></html>"""


CTYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
          ".json": "application/json", ".css": "text/css; charset=utf-8", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
          ".png": "image/png", ".svg": "image/svg+xml", ".webp": "image/webp", ".gif": "image/gif",
          ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".otf": "font/otf",
          ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8"}
STREAM_SCENES = ("intro", "starting", "live", "brb", "outro")
STREAM_PAGES = STREAM_SCENES + ("program", "studio")
POST_LIMITS = {"state.json": 512 * 1024, "logo": 4 * 1024 * 1024, "devices": 64 * 1024}
SEND_CHUNK = 64 * 1024
DRAIN_MAX = 8 * 1024 * 1024
_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")
STREAM_TITLES = {"intro": "Intro", "starting": "Not in game", "live": "Live", "brb": "BRB", "outro": "Outro"}


def ctype_for(path: str) -> str:
    return CTYPES.get(os.path.splitext(path)[1].lower(), "application/octet-stream")


def _index_html(server) -> str:
    rows = []
    for spec in WIDGETS:
        url = f"{server.base_url()}/w/{spec.name}"
        rows.append(f'<tr><td>{spec.title}</td><td><a href="/w/{spec.name}?demo=1">{url}</a></td></tr>')
    screens = "".join(f'<li><a href="/layout?screen={i}&demo=1">{server.base_url()}/layout?screen={i}</a> '
                      f'({n}, {r[2]}x{r[3]})</li>' for i, (n, r) in enumerate(server.screens_info()))
    scenes = (f'<tr><td><b>Program</b> (follows the app)</td><td><a href="/stream/program?demo=1">'
              f'{server.base_url()}/stream/program</a></td></tr>')
    scenes += "".join(f'<tr><td>{STREAM_TITLES[sc]}</td><td><a href="/stream/{sc}?demo=1">'
                      f'{server.base_url()}/stream/{sc}</a></td></tr>' for sc in STREAM_SCENES)
    return ("<!doctype html><html><head><meta charset='utf-8'><title>LTH Overlays for OBS</title><style>"
            "body{font-family:system-ui,sans-serif;background:#15171c;color:#e7e7ea;margin:32px}"
            "a{color:#ecbe58}td{padding:4px 14px 4px 0}h1{font-size:20px}</style></head><body>"
            "<h1>LTH Overlays - OBS browser sources</h1>"
            "<p>In OBS add a <b>Browser</b> source and paste a URL. Add <code>?demo=1</code> to see sample data "
            "while iRacing is not running.</p><h2>Whole layout (one source per monitor)</h2><ul>"
            f"{screens}</ul><h2>Stream scenes (1920x1080)</h2><table>{scenes}</table>"
            f"<h2>Single widgets</h2><table>{''.join(rows)}</table></body></html>")


def png_bytes(img: QImage) -> bytes:
    """PNG be eilučių filtrų ir su greičiausiu zlib: ~4x greičiau nei QImage.save, dydis panašus, pikseliai tie patys."""
    img = img.convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = img.width(), img.height()
    rows = np.zeros((h, w * 4 + 1), np.uint8)  # pirmas eilutės baitas - filtras (0 - nėra)
    rows[:, 1:] = np.frombuffer(img.constBits(), np.uint8).reshape(h, img.bytesPerLine())[:, :w * 4]
    out = [b"\x89PNG\r\n\x1a\n"]
    for kind, data in ((b"IHDR", struct.pack(">2I5B", w, h, 8, 6, 0, 0, 0)), (b"IDAT", zlib.compress(rows, 1)),
                       (b"IEND", b"")):
        out += (struct.pack(">I", len(data)), kind, data, struct.pack(">I", zlib.crc32(data, zlib.crc32(kind))))
    return b"".join(out)


class _Handler(BaseHTTPRequestHandler):
    # Vienas ryšys visoms puslapio užklausoms. HTTP/1.0 kiekvienam kadrui atidarydavo naują: keli overlay'ai po 30
    # kadrų per s. per porą minučių išnaudodavo visus Windows TCP prievadus (uždarytas laikomas dar ~2 min.), tada
    # nebeprisijungia ne tik mūsų Studio, bet ir kitos programos.
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    server_version = "LTH"
    timeout = TIMEOUT_S
    obs = None  # ObsServer

    def log_message(self, *a):  # tylus
        pass

    def _send(self, code, body: bytes = b"", ctype="text/html; charset=utf-8", extra=None, cache="no-store"):
        self.send_response(code)
        if code != 204:
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        if self.close_connection:
            self.send_header("Connection", "close")
        if code == 204 or len(body) > SEND_CHUNK:
            self.end_headers()
            if body:
                self.wfile.write(body)
        else:  # antraštės ir turinys - vienu siuntimu
            self._tail = body
            try:
                self.end_headers()
            finally:
                self._tail = b""

    _tail = b""

    def flush_headers(self):
        if getattr(self, "_headers_buffer", None):
            self.wfile.write(b"".join(self._headers_buffer) + self._tail)
            self._headers_buffer = []

    def handle_one_request(self):
        super().handle_one_request()
        if not self.close_connection:
            self.server.answered(self.connection)

    def end_headers(self):
        """Visiems atsakymams: kiti tinklalapiai mūsų failų neįsideda ir puslapių į rėmus nededa."""
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "script-src-attr 'none'; frame-ancestors 'self'")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "same-origin")  # Studio adrese - raktas
        super().end_headers()

    def parse_request(self):
        ok = super().parse_request()
        self.server.got_request(self.connection)
        return ok

    def _own_origins(self) -> tuple:
        port = self.server.server_address[1]
        return f"http://127.0.0.1:{port}", f"http://localhost:{port}"

    def _foreign(self, page: bool = False) -> bool:
        """Ar užklausą siunčia kitas tinklalapis (ir kito prievado tame pačiame kompe). OBS, programos langas ir žmogaus
        įvestas adresas - „none“, mūsų puslapiai - „same-origin“; senesnės naršyklės antraštės nesiunčia.
        page - puslapis: jį atidaryti skirtuke (nuoroda, ne rėmas) galima iš bet kur."""
        site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if site in ("", "none", "same-origin"):
            origin = self.headers.get("Origin")
            return origin is not None and origin.strip().lower() not in self._own_origins()
        return not (page and (self.headers.get("Sec-Fetch-Mode") or "").strip().lower() == "navigate"
                    and (self.headers.get("Sec-Fetch-Dest") or "").strip().lower() == "document")

    def do_GET(self):  # noqa: N802
        obs = self.obs
        if self.headers.get("Content-Length", "0") != "0" or self.headers.get("Transfer-Encoding"):
            self.close_connection = True  # neskaitomas kūnas nevirs kita užklausa
        host = (self.headers.get("Host") or "").strip().lower().rsplit(":", 1)[0]
        if host not in ("127.0.0.1", "localhost"):
            return self._send(403, b"Wrong Host", "text/plain")
        u = urlparse(self.path)
        q = parse_qs(u.query)
        demo = q.get("demo", ["0"])[0] == "1"
        path = u.path.rstrip("/") or "/"
        page = (path in ("/", "/layout") or path.startswith("/w/")
                or path.startswith("/stream/") and path[len("/stream/"):] in STREAM_PAGES)
        if self._foreign(page):
            return self._send(403, b"Blocked: asked by another web page", "text/plain")
        try:
            if u.path.endswith("/") and path.startswith("/stream/") and path[len("/stream/"):] in STREAM_PAGES:
                # santykiniai adresai (assets/..., ./state.json) turi skaičiuotis nuo /stream/, ne /stream/<scena>/
                loc = path + (f"?{u.query}" if u.query else "")
                return self._send(301, b"", "text/plain", {"Location": loc})
            if path == "/stream" or path.startswith("/stream/"):
                return self._stream(path, q)
            if path == "/":
                return self._send(200, _index_html(obs).encode())
            if path.startswith("/f/") and path.endswith(".png"):
                name = path[3:-4]
                if name not in BY_NAME:
                    return self._send(404, b"unknown widget", "text/plain")
                have = int(q.get("have", ["-1"])[0] or -1)
                lw = q.get("lw", ["0"])[0]
                lw = min(4000, int(lw)) if lw.isdecimal() else 0
                seq, png, zoom = obs.frame(name, demo, q.get("z", [""])[0], lw)
                uw, um = obs.frame_width(name, demo, lw)
                if png is None or seq == have:
                    return self._send(204)
                return self._send(200, png, "image/png", {"X-Seq": str(seq), "X-Zoom": f"{zoom:g}",
                                                          "X-W": str(uw), "X-Min": str(um),
                                                          "X-Rev": str(obs.rev)})
            if path.startswith("/w/"):
                name = path[3:]
                if name not in BY_NAME:
                    return self._send(404, b"unknown widget", "text/plain")
                html = PAGE_ONE % {"title": BY_NAME[name].title, "name": json.dumps(name),
                                   "iv": obs.interval_ms(), "demo": "&demo=1" if demo else "",
                                   "fit": {"1": "true", "w": "'w'"}.get(q.get("fit", ["0"])[0], "false")}
                return self._send(200, html.encode())
            if path == "/layout":
                scr = int(q.get("screen", ["0"])[0] or 0)
                html = PAGE_LAYOUT % {"screen": scr, "iv": obs.interval_ms(), "demo": "true" if demo else "false"}
                return self._send(200, html.encode())
            if path == "/layout.json":
                scr = int(q.get("screen", ["0"])[0] or 0)
                return self._send(200, json.dumps(obs.layout(scr)).encode(), "application/json")
            return self._send(404, b"not found", "text/plain")
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except Exception as e:  # noqa: BLE001
            self.close_connection = True
            try:
                self._send(500, str(e).encode(), "text/plain")
            except OSError:
                pass


    # ---- stream paketas (be CORS: kiti tinklalapiai būsenos neperskaitys) ----
    def _file(self, full, cache="no-cache"):
        try:
            with open(full, "rb") as fh:
                data = fh.read()
        except OSError:
            return self._send(404, b"not found", "text/plain")
        return self._send(200, data, ctype_for(full), cache=cache)

    def _key_ok(self, key: str) -> bool:
        return secrets.compare_digest(key.encode("utf-8", "replace"), self.obs.studio_key.encode())

    def _stream(self, path, q):
        from .streampkg import DATA_DIR, FONTS_DIR, safe_file
        pkg = getattr(self.obs.ctx, "stream", None)
        rest = path[len("/stream/"):] if path.startswith("/stream/") else ""
        if rest in STREAM_SCENES or rest == "program":
            full = os.path.join(DATA_DIR, "scene.html")
            if not os.path.isfile(full):
                return self._send(503, b"stream scene files missing", "text/plain")
            return self._file(full)
        if rest == "preview":
            return self._send(200, PAGE_PREVIEW)
        if rest == "studio":
            if not self._key_ok((q.get("k") or [""])[0]):
                return self._send(403, STUDIO_ONLY_IN_APP, "text/html; charset=utf-8")
            full = os.path.join(DATA_DIR, "studio.html")
            if not os.path.isfile(full):
                return self._send(404, b"not found", "text/plain")
            return self._file(full)
        if rest.startswith("assets/") or rest.startswith("fonts/"):
            base = DATA_DIR if rest.startswith("assets/") else FONTS_DIR
            full = safe_file(base, unquote(rest.split("/", 1)[1]))
            if full is None:
                return self._send(404, b"not found", "text/plain")
            return self._file(full, "max-age=86400" if base == FONTS_DIR else "no-cache")
        if pkg is None:
            return self._send(404, b"not found", "text/plain")
        if rest == "logo":
            return self._file(pkg.logo_file())
        if rest.startswith("media/") and rest[len("media/"):] in STREAM_SCENES:
            found = pkg.media_file(rest[len("media/"):])
            if found is None:
                return self._send(404, b"not found", "text/plain")
            return self._ranged(*found)
        if rest == "state.json":
            try:
                have = int(q.get("v", ["-1"])[0] or -1)
            except ValueError:
                have = -1
            v, body = pkg.wait_state(have)
            hdr = {"X-Version": str(v)}
            if body is None:
                return self._send(204, extra=hdr)
            return self._send(200, body, "application/json", hdr)
        if rest == "widgets.json":  # LTH overlay'ai, kuriuos galima įdėti į stream sceną
            out = []
            for w in WIDGETS:
                g = w.geometry or {}
                wd = int(g.get("width") or 400)
                ht = int(g.get("height") or round(wd * 0.6))
                out.append({"name": w.name, "title": w.title, "cat": w.category, "w": wd, "h": ht})
            return self._send(200, json.dumps(out, ensure_ascii=False).encode("utf-8"), "application/json")
        if rest == "feed.json":  # Studio (Live): chat + įvykiai + skaičiai
            pkg.touch_live()
            try:
                data = pkg.call_in_gui(pkg.feed, timeout=5.0)
            except FutureTimeout:
                return self._send(503, b"busy", "text/plain")
            return self._send(200, json.dumps(data, ensure_ascii=False, default=str).encode("utf-8"),
                              "application/json")
        if rest == "live.json":
            pkg.touch_live()
            return self._send(200, json.dumps(pkg.live_info(), ensure_ascii=False).encode("utf-8"),
                              "application/json")
        return self._send(404, b"not found", "text/plain")


    def _ranged(self, full, ctype):
        """Failas dalimis, su Range palaikymu (vaizdo įrašams: Chromium prašo dalimis ir sukasi ratu)."""
        try:
            fh = open(full, "rb")
        except OSError:
            return self._send(404, b"not found", "text/plain")
        with fh:
            size = os.fstat(fh.fileno()).st_size
            start, end, code = 0, size - 1, 200
            rng = (self.headers.get("Range") or "").strip()
            if rng:
                m = _RANGE_RE.fullmatch(rng)
                a, b = (m.group(1), m.group(2)) if m else ("", "")
                if a:
                    start = int(a)
                    if b and int(b) < start:
                        return self._range_bad(size)
                    end = min(int(b), size - 1) if b else size - 1
                elif b and int(b) > 0:  # bytes=-N: paskutiniai N
                    start = max(0, size - int(b))
                else:
                    return self._range_bad(size)
                if start >= size:
                    return self._range_bad(size)
                code = 206
            length = end - start + 1 if size else 0
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-cache")
            if code == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            fh.seek(start)
            self.connection.settimeout(MEDIA_TIMEOUT_S)
            left = length
            while left > 0:
                chunk = fh.read(min(SEND_CHUNK, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)
            self.connection.settimeout(self.timeout)
            if left > 0:  # failas sutrumpėjo: naršyklė likusios dalies nebelauktų
                self.close_connection = True
        return None

    def _range_bad(self, size):
        return self._send(416, b"", "text/plain", {"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"})

    # ---- POST: tik studijai (serveris 127.0.0.1, bet bet kuris tinklalapis gali bandyti siųsti) ----
    def _json(self, code, obj):
        self.close_connection = True
        if code >= 400:
            self._drain()
        return self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json")

    def _guard(self, limit: int, allow_json_ct: bool = False):
        """None - galima skaityti kūną, kitaip (kodas, klaida). Kūno ilgis - self._len."""
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if not self._key_ok(self.headers.get("X-LTH-Studio") or "") and not (allow_json_ct
                                                                             and ctype == "application/json"):
            return 403, "Open the Studio in LTH Overlays"
        host = (self.headers.get("Host") or "").strip().lower()
        if f"http://{host}" not in self._own_origins():
            return 403, "Wrong Host"
        if self._foreign():
            return 403, "Wrong Origin"
        if self.headers.get("Transfer-Encoding"):
            return 411, "Content-Length required"
        raw = self.headers.get("Content-Length")
        try:
            n = int(raw)
        except (TypeError, ValueError):
            return 411, "Content-Length required"
        if n < 0:
            return 400, "Bad Content-Length"
        if n > limit:
            return 413, "Too big"
        self._len = n
        return None

    def _read(self, n: int) -> bytes:
        n = min(n, self._unread)
        data = self.rfile.read(n) if n > 0 else b""
        self._unread -= len(data)
        return data

    def _body(self) -> bytes:
        data = self._read(self._len)
        if len(data) != self._len:
            raise ConnectionResetError("short body")
        return data

    def _drain(self):
        """Atmestas nedidelis kūnas perskaitomas, kad klientas spėtų gauti atsakymą (be TCP RST)."""
        left = getattr(self, "_unread", 0)
        if not 0 < left <= DRAIN_MAX:
            return
        try:
            self.connection.settimeout(3)
            while left > 0:
                chunk = self.rfile.read(min(SEND_CHUNK, left))
                if not chunk:
                    break
                left -= len(chunk)
        except OSError:
            pass
        self._unread = 0

    def do_OPTIONS(self):  # noqa: N802 - jokio CORS leidimo
        self.close_connection = True
        self._send(405, b"", "text/plain", {"Allow": "GET, POST"})

    def do_POST(self):  # noqa: N802
        u = urlparse(self.path)
        q = parse_qs(u.query)
        path = u.path.rstrip("/")
        rest = path[len("/stream/"):] if path.startswith("/stream/") else None
        pkg = getattr(self.obs.ctx, "stream", None)
        try:
            self._unread = max(0, int(self.headers.get("Content-Length") or 0))
        except ValueError:
            self._unread = 0
        try:
            if pkg is None or rest not in ("state.json", "logo", "devices", "media"):
                return self._json(404, {"ok": False, "error": "Not found"})
            limit = POST_LIMITS.get(rest)
            if rest == "media":
                from .streampkg import MEDIA_MAX
                limit = MEDIA_MAX
            bad = self._guard(limit, allow_json_ct=rest == "devices")
            if bad:
                return self._json(bad[0], {"ok": False, "error": bad[1]})
            if rest == "media":
                return self._post_media(pkg, q)
            body = self._body()
            if rest == "logo":
                from .streampkg import UploadError
                try:
                    value = pkg.call_in_gui(lambda: pkg.set_logo_bytes(body))
                except UploadError as e:
                    return self._json(e.code, {"ok": False, "error": str(e)})
                return self._json(200, {"ok": True, "logo": value})
            try:
                data = json.loads(body.decode("utf-8"), parse_constant=_no_constant)
            except (UnicodeDecodeError, ValueError):
                return self._json(400, {"ok": False, "error": "Bad JSON"})
            try:
                if rest == "devices":
                    n = pkg.call_in_gui(lambda: pkg.set_cameras(data))
                    return self._json(200, {"ok": True, "cameras": n})
                saved = pkg.call_in_gui(lambda: pkg.save_studio(data))
            except ValueError as e:
                return self._json(400, {"ok": False, "error": str(e)})
            return self._json(200, {"ok": True, **saved})
        except FutureTimeout:
            return self._json(503, {"ok": False, "error": "App is busy"})
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as e:  # noqa: BLE001
            try:
                self._json(500, {"ok": False, "error": str(e)})
            except OSError:
                pass

    def _post_media(self, pkg, q):
        from .streampkg import UploadError
        scene = q.get("scene", [""])[0]
        if scene not in STREAM_SCENES:
            return self._json(400, {"ok": False, "error": "Unknown screen"})
        if q.get("clear", ["0"])[0] == "1":
            self._body()
            pkg.call_in_gui(lambda: pkg.clear_media(scene))
            return self._json(200, {"ok": True, "media": None})
        try:
            entry = pkg.store_media(scene, self._read, self._len)
        except UploadError as e:
            return self._json(e.code, {"ok": False, "error": str(e)})
        return self._json(200, {"ok": True, "media": entry})


def _no_constant(name):
    raise ValueError(f"{name} is not allowed")


STUDIO_ONLY_IN_APP = ("<!doctype html><meta charset=utf-8><title>LTH Overlays</title><body style=\"background:#0b0c0f;"
                      "color:#eef0f3;font:16px system-ui,sans-serif;display:grid;place-items:center;height:90vh\">"
                      "<p>The Studio opens in LTH Overlays: Stream &gt; Studio.</p>").encode("utf-8")


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # Windows'e SO_REUSEADDR leistų dviem programoms klausytis to paties prievado - „Port busy“ nesimatytų
    allow_reuse_address = sys.platform != "win32"
    request_queue_size = 64

    def __init__(self, *a, **k):
        self._conns = {}  # ryšys -> ar dar laukiama jo užklausos; seniausi pirmi
        self._conns_lock = threading.Lock()
        super().__init__(*a, **k)

    def process_request(self, request, client_address):
        """Kiekvienas ryšys - gija, todėl jų skaičius ribotas. Pilna - atjungiamas ryšys, seniausiai nieko neprašantis:
        tylintys ryšiai negali užimti vietos OBS ir Studio užklausoms."""
        with self._conns_lock:
            silent = None
            if len(self._conns) >= MAX_CONNS:
                silent = next((c for c, waiting in self._conns.items() if waiting), None)
                if silent is not None:
                    del self._conns[silent]
            full = len(self._conns) >= MAX_CONNS
            if not full:
                self._conns[request] = True
        if silent is not None:
            try:
                silent.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # ką tik užsidarė pats
        if full:
            return self.shutdown_request(request)
        return super().process_request(request, client_address)

    def got_request(self, request):
        with self._conns_lock:
            if request in self._conns:
                self._conns[request] = False

    def answered(self, request):
        """Atsakyta, ryšys lieka kitai užklausai: vėl tylintis, bet naujausias."""
        with self._conns_lock:
            if self._conns.pop(request, None) is not None:
                self._conns[request] = True

    def close_all(self):
        """Išjungus serverį puslapiai per senus ryšius nebeaptarnaujami."""
        with self._conns_lock:
            conns, self._conns = list(self._conns), {}
        for c in conns:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def shutdown_request(self, request):
        with self._conns_lock:
            self._conns.pop(request, None)
        super().shutdown_request(request)

    def handle_error(self, request, client_address):  # nutrūkęs ryšys - ne klaida; kitos - į žurnalą
        e = sys.exc_info()[1]
        if not isinstance(e, OSError):
            log_once(f"obs-http:{type(e).__name__}", "OBS server\n" + traceback.format_exc())


class ObsServer(QObject):
    """HTTP gija + UI laikmatis, piešiantis prašomus valdiklius."""

    zoom_max = ZOOM_MAX  # telefonui (phone.py) - savas

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self._lock = threading.Lock()
        # raktas - (name, demo, lw): lw - stream scenos overlay'aus plotis (be mastelio), 0 - kaip ekrane.
        # Kiekvienam raktui - savas nematomas valdiklis: kitaip Studio (demo) ir OBS vaizdai vienas kitą perpieštų.
        self._frames = {}  # raktas -> (seq, png, zoom)
        self._widths = {}  # raktas -> (plotis, mažiausias plotis) be mastelio
        self._zoom = {}  # raktas -> {zoom: paskutinės užklausos laikas}
        self.rev = 0  # didėja pakeitus valdiklių nustatymus - puslapis mastelį skaičiuoja iš naujo
        self._wanted = {}  # raktas -> paskutinės užklausos laikas
        self._inst = {}  # raktas -> nematomas valdiklis
        self._idle = {}  # raktas -> kada paskutinį kartą prašyta (ilgai nereikalingi valdikliai ištrinami)
        self._done = {}  # raktas -> (momentinė būsena, rev, tema, zoom), kuriai jau nupiešta
        self._state = {}  # raktas -> paskutinis turinio raktas
        self._seq = 0
        self.studio_key = secrets.token_urlsafe(18)  # Studio tik programoje: naršyklė rakto nežino
        self._layout = {}  # screen -> dict
        self._httpd = None
        self._stopped_at = -1e9
        self._thread = None
        self.error = ""
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)

    # ---- nustatymai ----
    @property
    def cfg(self) -> dict:
        return self.ctx.config.data.setdefault("obs", {"enabled": False, "port": DEFAULT_PORT, "fps": 30})

    def port(self) -> int:
        return int(self.cfg.get("port", DEFAULT_PORT) or DEFAULT_PORT)

    def fps(self) -> int:
        return max(5, min(60, int(self.cfg.get("fps", 30) or 30)))

    def interval_ms(self) -> int:
        return int(1000 / self.fps())

    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port()}"

    def studio_url(self) -> str:
        return f"{self.base_url()}/stream/studio?k={self.studio_key}"

    def running(self) -> bool:
        return self._httpd is not None

    # ---- paleidimas ----
    def apply(self):
        """Įjungia / išjungia pagal nustatymus (port pakeitus - perkrauna)."""
        want = bool(self.cfg.get("enabled"))
        if self.running() and (not want or self._httpd.server_address[1] != self.port()):
            self.stop()
        if want and not self.running():
            self.start()
        if self.running():
            self.timer.setInterval(self.interval_ms())

    def start(self) -> bool:
        handler = type("Handler", (_Handler,), {"obs": self})
        try:
            try:
                self._httpd = _Server(("127.0.0.1", self.port()), handler)
            except OSError:
                if time.monotonic() - self._stopped_at > 2.0:
                    raise
                time.sleep(0.7)  # ką tik išjungtas mūsų pačių serveris dar užsidaro (kitoje gijoje)
                self._httpd = _Server(("127.0.0.1", self.port()), handler)
        except OSError as e:
            self._httpd = None
            self.error = f"Port {self.port()} is busy ({e.strerror or e}). Pick another port."
            return False
        self.error = ""
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="lth-obs", daemon=True)
        self._thread.start()
        self._refresh_layout()
        self.timer.start(self.interval_ms())
        return True

    def stop(self):
        self.timer.stop()
        if self._httpd is not None:
            httpd, self._httpd = self._httpd, None
            self._stopped_at = time.monotonic()
            threading.Thread(target=lambda: (httpd.shutdown(), httpd.server_close(), httpd.close_all()), daemon=True).start()
        for w in self._inst.values():
            w.deleteLater()
        self._inst.clear()
        self._idle.clear()
        with self._lock:
            self._frames.clear()
            self._widths.clear()
            self._zoom.clear()
            self._wanted.clear()
        self._state.clear()
        self._done.clear()

    # ---- HTTP gijai (tik su užraktu) ----
    def frame_width(self, name: str, demo: bool, lw: int = 0):
        """(plotis, mažiausias plotis) be valdiklio mastelio - Studio pločio keitimui."""
        with self._lock:
            return self._widths.get((name, demo, lw), (0, 0))

    def active_names(self) -> set:
        """Valdikliai, kurių vaizdo OBS ar Studio prašė per paskutines sekundes. Bet kuri gija."""
        now = time.monotonic()
        with self._lock:
            return {k[0] for k, t in self._wanted.items() if now - t < IDLE_S}

    def _room_for(self, key, now: float) -> bool:
        """Ar galima pradėti piešti dar vieną variantą (su užraktu). Pločių - iki LW_MAX (tempiant Studio kas akimirką
        naujas): išmetamas seniausiai prašytas, bet ne tas, kuris dar rodomas."""
        name, demo, lw = key
        if name not in BY_NAME:
            return False
        if not lw or key in self._wanted:
            return True
        same = [k for k in self._wanted if k[:2] == (name, demo) and k[2]]
        if len(same) < LW_MAX:
            return True
        old = min(same, key=self._wanted.get)
        if now - self._wanted[old] < LW_BUSY_S:
            return False
        for d in (self._wanted, self._frames, self._widths, self._zoom):
            d.pop(old, None)
        return True

    def frame(self, name: str, demo: bool, zoom="", lw: int = 0):
        """(seq, png, zoom). zoom - kiek kartų smulkiau piešti (1..ZOOM_MAX); klausiant keliems - didžiausias."""
        key = (name, demo, lw)
        now = time.monotonic()
        try:
            z = float(zoom) if zoom else 0.0
        except ValueError:
            z = 0.0
        with self._lock:
            if not self._room_for(key, now):
                return 0, None, 1.0
            self._wanted[key] = now
            if 1.0 <= z <= self.zoom_max:
                self._zoom.setdefault(key, {})[round(z * 4) / 4] = now
            return self._frames.get(key, (0, None, 1.0))

    def _zoom_for(self, key, now: float) -> float:
        with self._lock:
            have = self._zoom.get(key)
            if not have:
                return 1.0
            for z in [z for z, t in have.items() if now - t >= IDLE_S]:
                del have[z]
            return max(have, default=1.0)

    def layout(self, screen: int) -> dict:
        with self._lock:
            return self._layout.get(screen) or {"widgets": [], "width": 1920, "height": 1080}

    def screens_info(self):
        with self._lock:
            return list(self._screens) if hasattr(self, "_screens") else []

    # ---- UI gija ----
    def _refresh_layout(self):
        screens = self.ctx.screens()
        out = {}
        for i, (name, rect) in enumerate(screens):
            items = []
            for spec in WIDGETS:
                c = self.ctx.config.widget(spec.name)
                if not c.get("visible"):
                    continue
                live = self.ctx.widgets.get(spec.name)
                if live is None:
                    continue
                g = live.geometry()
                sr = self.ctx.screen_for_rect(g) if hasattr(self.ctx, "screen_for_rect") else None
                if sr is None or sr != rect:
                    continue
                items.append({"name": spec.name, "x": g.x() - rect.x(), "y": g.y() - rect.y()})
            out[i] = {"widgets": items, "width": rect.width(), "height": rect.height()}
        with self._lock:
            self._layout = out
            self._screens = [(n, (r.x(), r.y(), r.width(), r.height())) for n, r in screens]

    def _widget(self, key):
        w = self._inst.get(key)
        if w is None:
            name, demo, lw = key
            same = [k for k in self._inst if k[:2] == (name, demo) and k[2]]
            if lw and len(same) >= LW_MAX:
                self._drop_key(min(same, key=lambda k: self._idle.get(k, 0.0)))
            w = BY_NAME[name].load()(self.ctx)
            w.preview_mode = True  # be greito laikmačio ir redagavimo rėmelio - kadrus piešiam patys
            w.obs_mode = True
            w.obs_demo = demo
            w.obs_width = lw
            self._inst[key] = w
        return w

    def widget_changed(self, name: str):
        """Pakeisti vieno valdiklio nustatymai."""
        self.rev += 1  # chat langelis dydį matuoja iš naujo
        for key, w in self._inst.items():
            if key[0] == name:
                w.apply_settings()

    def _drop_key(self, key):
        self._idle.pop(key, None)
        w = self._inst.pop(key, None)
        if w is not None:
            w.deleteLater()

    def drop(self, name: str):
        """Valdiklio kopija ištrinta."""
        for key in [k for k in self._inst if k[0] == name]:
            self._drop_key(key)
        with self._lock:
            for key in [k for k in self._wanted if k[0] == name]:
                del self._wanted[key]
            self._forget()

    def _forget(self):
        """Su užraktu: lieka tik tai, ko dar prašoma."""
        for d in (self._frames, self._widths, self._zoom, self._done, self._state):
            for k in [k for k in d if k not in self._wanted]:
                del d[k]

    def _tick(self):
        now = time.monotonic()
        with self._lock:
            for k in [k for k, t in self._wanted.items() if now - t >= IDLE_S]:
                del self._wanted[k]
            self._forget()
            wanted = list(self._wanted)
        for k in wanted:
            self._idle[k] = now
        for k in [k for k, t in self._idle.items() if now - t > (DROP_S if k[2] else 600.0)]:
            self._drop_key(k)
        self._ticks = getattr(self, "_ticks", 0) + 1
        if self._ticks % max(1, self.fps()) == 0:
            self._refresh_layout()
        if not wanted:
            return
        live = self.ctx.engine.latest
        new = 0
        for key in wanted:
            name, demo, _ = key
            if name not in BY_NAME:
                continue
            snap = live
            if not snap.connected and not getattr(BY_NAME[name].load(), "OBS_ALWAYS", False):
                if not demo:
                    self._state.pop(key, None)  # vėl prisijungus - perpiešti, net jei turinys tas pats
                    self._done.pop(key, None)
                    self._store(key, None)
                    continue
                snap = self.ctx.preview_snapshot()
            w = self._inst.get(key)
            if w is None:  # kiti nauji - kitą žingsnį
                new += 1
                if new > NEW_PER_TICK:
                    continue
            if w is not None and not w.FAST_CAPABLE and not getattr(w, "OBS_ALWAYS", False):
                # laikmatis tankesnis (30/s) nei duomenys (10/s): to paties momento antrą kartą neskaičiuojam
                done = (snap, self.rev, self.ctx.theme, self._zoom_for(key, now))
                old = self._done.get(key)
                if old is not None and old[0] is snap and old[1:] == done[1:]:
                    continue
                self._done[key] = done
            try:
                self._render(*key[:2], snap, key[2])
            except Exception:  # noqa: BLE001 - vienas valdiklis neturi sustabdyti kitų
                log_once(f"obs-draw:{name}", f"{name} can't be drawn for OBS\n{traceback.format_exc()}")

    def _render(self, name, demo, snap, lw=0):
        fkey = (name, demo, lw)
        w = self._widget(fkey)
        w.push(snap)
        changed = False
        if w.FAST_CAPABLE and snap.connected and w.cfg.get("smooth", True):
            timing = w.fast_source()
            if timing is not None:
                changed = bool(w.fast_tick(timing))
        width = w.target_width()
        h = w.final_height()
        if w.width() != width or w.height() != h:
            w.resize(width, h)
        zoom = self._zoom_for(fkey, time.monotonic())
        key = (w._key, width, h, self.ctx.theme, zoom)
        if not changed and self._state.get(fkey) == key:
            return
        self._state[fkey] = key
        sc = w._scale()
        with self._lock:
            self._widths[fkey] = (round(width / sc), math.ceil(w.min_width() / sc))
        # visada loginis dydis × zoom (ne Windows ekrano mastelis: 125-150 % vaizdas OBS'e būdavo per didelis)
        img = QImage(max(1, round(width * zoom)), max(1, round(h * zoom)), QImage.Format.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(zoom)
        img.fill(Qt.GlobalColor.transparent)
        w.obs_dpr = zoom
        w.render(img, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
        self._store(fkey, self._encode(img), zoom)

    def _encode(self, img: QImage):
        return png_bytes(img)

    def _store(self, key, png, zoom=1.0):
        with self._lock:
            old = self._frames.get(key)
            if png is None:
                if old is not None and old[1] == BLANK_PNG:
                    return
                png = BLANK_PNG
            self._seq += 1
            self._frames[key] = (self._seq, png, zoom)

    def all_widgets_changed(self):
        self.rev += 1
        for w in self._inst.values():
            w.apply_settings()
        self._state.clear()
