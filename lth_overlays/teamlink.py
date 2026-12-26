"""Komandos ryšys: kuro duomenys ir stintų planas tarp komandos draugų, be savo serverio.

Žinutės eina per viešus MQTT brokerius (MQTT 3.1.1, QoS 0, saugus WebSocket). Tokį brokerį gali skaityti
bet kas, todėl kiekviena žinutė užšifruota ir pasirašyta raktais, išvestais iš komandos kodo (Discord'e
pasidalintas LTH-XXXX-...). Brokeris mato tik atsitiktinį temos vardą ir nesuprantamus baitus.

Sluoksniai (iš apačios į viršų):
- MQTT kadrai: mqtt_* funkcijos ir MqttParser;
- kodas ir raktai: new_code / parse_code / TeamKeys (šifravimas + HMAC);
- žinutės: clean_message - griežta schema viskam, kas gauta;
- TeamLink: po vieną foninę giją brokeriui, būsena UI gijai per state(). Qt čia nenaudojamas.

Ryšio klaidos lieka čia: gijos bando iš naujo (2-60 s), overlay'ai apie jas nežino.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import random
import secrets
import ssl
import struct
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from urllib.parse import quote

from lth_timing.stintplan import Plan, clean_int, clean_num, clean_plan, clean_text

from . import wsclient

BROKERS = ("wss://broker.emqx.io:8084/mqtt", "wss://broker.hivemq.com:8884/mqtt")

MAX_PACKET = 4096  # viena žinutė su šifru ir parašu
WS_LIMIT = 256 * 1024  # didesnio WebSocket kadro iš brokerio nepriimam
CAR_EVERY_S = 3.0  # kas tiek siunčia tas, kas vairuoja
HELLO_EVERY_S = 20.0  # kiti - tik „esu čia“
MIN_GAP_S = 1.0
STALE_S = 20.0  # po tiek laiko draugo duomenys rodomi pilkai
GONE_S = 75.0  # nebegirdim - nebe sąraše (3 praleisti „esu čia“)
MAX_AGE_S = 60.0  # senesnės žinutės atmetamos
KEEPALIVE_S = 60
PING_WAIT_S = 20.0
BACKOFF_S = (2.0, 60.0)
MAX_MEMBERS = 16
MAX_PEERS = 64  # kiek programos paleisčių prisimenam (24 h lenktynėse narys gali perkrauti kelis kartus)
RX_PER_S = 40.0  # daugiau žinučių per sekundę iš vieno brokerio neapdorojam (komandai tereikia kelių)


# ====================================================================== MQTT 3.1.1
CONNECT, CONNACK, PUBLISH, SUBSCRIBE, SUBACK, PINGREQ, PINGRESP, DISCONNECT = 1, 2, 3, 8, 9, 12, 13, 14


class MqttError(Exception):
    pass


def _varlen(n: int) -> bytes:
    out = bytearray()
    while True:
        n, b = n >> 7, n & 0x7F
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _str(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack("!H", len(b)) + b


def _packet(ptype: int, flags: int, body: bytes) -> bytes:
    return bytes([ptype << 4 | flags]) + _varlen(len(body)) + body


def mqtt_connect(client_id: str, user: str = "", password: str = "") -> bytes:
    flags = 0x02 | (0x80 if user else 0) | (0x40 if user and password else 0)  # švari sesija
    body = _str("MQTT") + bytes([4, flags]) + struct.pack("!H", KEEPALIVE_S) + _str(client_id)
    if user:
        body += _str(user)
        if password:
            body += _str(password)
    return _packet(CONNECT, 0, body)


def mqtt_subscribe(topic: str, pid: int = 1) -> bytes:
    return _packet(SUBSCRIBE, 2, struct.pack("!H", pid) + _str(topic) + b"\0")


def mqtt_publish(topic: str, payload: bytes) -> bytes:
    return _packet(PUBLISH, 0, _str(topic) + payload)  # QoS 0, be „retain“: brokeryje nieko nelieka


def mqtt_simple(ptype: int) -> bytes:
    return _packet(ptype, 0, b"")


def publish_parts(flags: int, body: bytes):
    """PUBLISH turinys -> (tema, duomenys)."""
    if len(body) < 2:
        raise MqttError("short publish")
    n = struct.unpack("!H", body[:2])[0]
    i = 2 + n + (2 if flags >> 1 & 3 else 0)  # QoS > 0 turi paketo numerį
    if len(body) < i:
        raise MqttError("short publish")
    return body[2:2 + n].decode("utf-8", "replace"), body[i:]


class MqttParser:
    """Baitai -> MQTT paketai. Paketas gali ateiti dalimis arba keli viename kadre.
    Per didelis paketas praleidžiamas nekaupiant jo atmintyje."""

    LIMIT = MAX_PACKET + 512

    def __init__(self):
        self._buf = bytearray()
        self._skip = 0

    def feed(self, data: bytes) -> list:
        out = []
        self._buf += data
        while True:
            if self._skip:
                k = min(self._skip, len(self._buf))
                del self._buf[:k]
                self._skip -= k
                if self._skip:
                    return out
            n, shift, i = 0, 0, 1
            while True:
                if len(self._buf) <= i:
                    return out
                b = self._buf[i]
                n |= (b & 0x7F) << shift
                shift += 7
                i += 1
                if not b & 0x80:
                    break
                if shift > 21:
                    raise MqttError("bad length")
            if n > self.LIMIT:
                self._skip = i + n
                continue
            if len(self._buf) < i + n:
                return out
            head = self._buf[0]
            out.append((head >> 4, head & 0x0F, bytes(self._buf[i:i + n])))
            del self._buf[:i + n]


# ====================================================================== komandos kodas ir raktai
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # be I, L, O, U - lengva perskaityti balsu
_FIX = str.maketrans({"O": "0", "I": "1", "L": "1"})
SECRET_CHARS, CHECK_CHARS = 21, 3  # 105 bitai atsitiktinumo + 15 bitų patikra


def _check(secret: str) -> str:
    n = int.from_bytes(hashlib.sha256(b"LTH team code 1|" + secret.encode()).digest()[:2], "big") >> 1
    return "".join(ALPHABET[n >> s & 31] for s in (10, 5, 0))


def new_code() -> str:
    s = "".join(secrets.choice(ALPHABET) for _ in range(SECRET_CHARS))
    s += _check(s)
    return "LTH-" + "-".join(s[i:i + 4] for i in range(0, len(s), 4))


def parse_code(text: str) -> str:
    """Kodas iš to, ką žmogus įklijavo (tarpai, mažosios raidės, O vietoj 0). ValueError - klaidingas."""
    s = "".join(ch for ch in str(text or "")[:200].upper() if ch.isalnum())
    if s.startswith("LTH"):
        s = s[3:]
    s = s.translate(_FIX)
    if len(s) != SECRET_CHARS + CHECK_CHARS:
        raise ValueError("The code has 24 characters after LTH")
    if any(c not in ALPHABET for c in s) or not hmac.compare_digest(_check(s[:SECRET_CHARS]), s[SECRET_CHARS:]):
        raise ValueError("Wrong code. Check for a typo")
    return "LTH-" + "-".join(s[i:i + 4] for i in range(0, len(s), 4))


def _hkdf(secret: bytes, info: bytes) -> bytes:
    """HKDF-SHA256 (RFC 5869), 32 baitai. Kodas turi 105 bitus, todėl lėtas scrypt nieko nepridėtų."""
    prk = hmac.digest(b"LTH Overlays team link 1", secret, "sha256")
    return hmac.digest(prk, info + b"\x01", "sha256")


class TeamKeys:
    """Raktai iš kodo. Žinutė: versija (1) | nonce (16) | šifras | HMAC (32).
    Stdlib neturi AES: srautas - HMAC-SHA256 skaitiklio režimu, po to parašas (encrypt-then-MAC)."""

    VERSION = b"\x01"
    OVERHEAD = 1 + 16 + 32

    def __init__(self, code: str):
        raw = parse_code(code)[4:].replace("-", "")[:SECRET_CHARS].encode()
        self.topic = "lth/" + _hkdf(raw, b"topic").hex()[:40]
        self._enc = _hkdf(raw, b"encrypt")
        self._mac = _hkdf(raw, b"authenticate")

    def _stream(self, nonce: bytes, data: bytes) -> bytes:
        if not data:
            return b""
        n = len(data)
        ks = b"".join(hmac.digest(self._enc, nonce + struct.pack("!I", i), "sha256") for i in range((n + 31) // 32))
        return (int.from_bytes(data, "big") ^ int.from_bytes(ks[:n], "big")).to_bytes(n, "big")

    def seal(self, data: bytes) -> bytes:
        nonce = os.urandom(16)
        body = self.VERSION + nonce + self._stream(nonce, data)
        return body + hmac.digest(self._mac, body, "sha256")

    def open(self, blob: bytes) -> bytes | None:
        """None - ne mūsų komandos žinutė arba pakeista."""
        if not self.OVERHEAD <= len(blob) <= MAX_PACKET or blob[:1] != self.VERSION:
            return None
        body, tag = blob[:-32], blob[-32:]
        if not hmac.compare_digest(hmac.digest(self._mac, body, "sha256"), tag):
            return None
        return self._stream(body[1:17], body[17:])


# ====================================================================== žinutės
def _no_const(_):
    raise ValueError("NaN")


# laukas -> (nuo, iki); viskas, kas nesutampa, tampa None
_CAR_NUM = {"fuel": (0, 2000), "fpl": (0.01, 500), "left": (0, 5000), "fin": (0, 100000), "race": (0, 5000),
            "tank": (0.1, 2000), "add": (0, 2000), "stint_s": (0, 1e6), "last": (0.1, 3600), "pct": (0, 1)}
_CAR_INT = {"lap": (0, 5000), "stint_laps": (0, 5000), "inc": (0, 100000), "tinc": (0, 100000), "tyres": (0, 15),
            "fast": (0, 1000)}


def clean_car(obj) -> dict | None:
    """Mašinos duomenys iš tinklo: tik žinomi laukai, tik skaičiai savo ribose."""
    if not isinstance(obj, dict):
        return None
    out = {}
    for k, (lo, hi) in _CAR_NUM.items():
        v = clean_num(obj.get(k), lo, hi)
        out[k] = None if v is None else float(v)
    for k, (lo, hi) in _CAR_INT.items():
        out[k] = clean_int(obj.get(k), lo, hi)
    out["pit"] = obj.get("pit") is True
    return out if out["fuel"] is not None else None


def clean_message(raw: bytes) -> dict | None:
    """Iššifruota žinutė -> patikrintas dict. Net komandos draugo programa gali atsiųsti šiukšlių."""
    try:
        o = json.loads(raw.decode("utf-8"), parse_constant=_no_const)
    except (ValueError, RecursionError):
        return None
    if not isinstance(o, dict):
        return None
    sid, seq, up, wall = o.get("s"), clean_int(o.get("q"), 1, 1 << 40), clean_num(o.get("u"), 0, 1e9), \
        clean_num(o.get("t"), 0, 1e11)
    if not _is_sid(sid) or seq is None or up is None or wall is None:
        return None
    heard = o.get("h")
    m = {"sid": sid, "seq": seq, "up": float(up), "wall": float(wall),
         "heard": [x for x in heard[:MAX_MEMBERS] if _is_sid(x)] if isinstance(heard, list) else [],
         "bye": o.get("bye") is True, "name": clean_text(o.get("n")) or "Teammate",
         "sub": clean_int(o.get("ss"), 0, 1 << 40, 0), "car_idx": clean_int(o.get("ci"), -1, 255, -1),
         "track": clean_text(o.get("tr"), 48), "car_name": clean_text(o.get("cn"), 48),
         "ver": clean_int(o.get("pv"), 0, 10 ** 9, 0), "uid": clean_text(o.get("pu"), 16),
         "car": clean_car(o.get("car")), "plan": None}
    if isinstance(o.get("plan"), dict):
        m["plan"] = clean_plan(o["plan"])
    return m


def _is_sid(v) -> bool:
    return isinstance(v, str) and len(v) == 12 and all(c in "0123456789abcdef" for c in v)


# ====================================================================== būsena
@dataclass
class Mine:
    """Ką apie save siunčiam. car None - nevairuoju (siunčiamas tik „esu čia“)."""
    name: str = ""
    sub: int = 0
    car_idx: int = -1
    track: str = ""
    car_name: str = ""
    car: dict | None = None


@dataclass
class Member:
    name: str
    age: float  # kiek s negirdėtas
    sub: int = 0
    car_idx: int = -1
    track: str = ""
    car_name: str = ""
    car: dict | None = None
    car_age: float = 0.0
    same: bool = True  # ta pati sesija ir mašina kaip mano (arba aš ne sesijoje)
    sid: str = ""

    @property
    def driving(self) -> bool:
        return self.car is not None

    @property
    def stale(self) -> bool:
        return self.age > HELLO_EVERY_S * 2.25 if self.car is None else self.car_age > STALE_S


@dataclass
class TeamState:
    on: bool = False
    online: int = 0  # prie kiek brokerių prisijungta
    status: str = "Off"
    members: list = field(default_factory=list)  # be manęs, vairuojantis pirmas
    plan: Plan | None = None
    rev: int = 0


class _Peer:
    """Vieno nario viena programos paleistis (sesija)."""
    __slots__ = ("sid", "top", "mask", "offset", "msg", "seen", "msg_seq", "car", "car_t")

    def __init__(self, sid):
        self.sid = sid
        self.top = 0  # didžiausias gautas numeris
        self.mask = 0  # paskutiniai 64 numeriai (kaip IPsec): kartojama ar vėluojanti
        self.offset = None  # mažiausias (mano laikas - siuntėjo laikas)
        self.msg = None
        self.msg_seq = 0
        self.seen = 0.0
        self.car = None
        self.car_t = 0.0

    def new_seq(self, seq: int) -> bool:
        if seq > self.top:
            shift = seq - self.top
            self.mask = (self.mask << shift | 1) & (1 << 64) - 1 if shift < 64 else 1
            self.top = seq
            return True
        back = self.top - seq
        if back >= 64 or self.mask >> back & 1:
            return False
        self.mask |= 1 << back
        return True


class TeamLink:
    def __init__(self, clock=time.monotonic, wall=time.time):
        self._clock, self._wall = clock, wall
        self._lock = threading.Lock()
        self._keys = None
        self._cfg = None
        self._links = []
        self._peers = {}
        self._retired = deque(maxlen=64)  # atsisveikinę ar pamiršti: jų senos žinutės nebepriimamos
        self._pending = deque(maxlen=MAX_MEMBERS)  # tikri nariai su blogu laikrodžiu, dar nepatvirtinti (žr. _accept)
        self._mine = Mine()
        self._plan = Plan()
        self._sent_t = self._plan_t = -1e9
        self._sent = None
        self._dirty = self._plan_dirty = False
        self._plan_due = None
        self.rev = 0
        self.dropped = 0  # atmestos žinutės (diagnostikai)
        self._new_session()

    # ---------------------------------------------------------------- UI gija
    def configure(self, code: str = "", brokers=None):
        """Įjungia, perjungia arba (code="") išjungia ryšį. Pakartotas tas pats - nieko nedaro."""
        cfg = (code, tuple(BROKERS if brokers is None else brokers)) if code else None
        if cfg == self._cfg:
            return
        self._say_bye()
        for ln in self._links:
            ln.stop()
        keys = TeamKeys(code) if code else None
        with self._lock:
            self._cfg, self._keys, self._links = cfg, keys, []
            self._peers.clear()
            self._pending.clear()
            self.rev += 1
        self._new_session()
        self._sent_t = self._plan_t = -1e9
        self._sent, self._plan_due, self._plan_dirty = None, None, False
        if keys is None:
            return
        self._links = [_BrokerLink(self, b, keys) for b in cfg[1]]
        for ln in self._links:
            ln.start()

    @property
    def on(self) -> bool:
        return self._cfg is not None

    def set_mine(self, mine: Mine):
        """Mano būsena (~1 k./s). Svarbus pasikeitimas (boksai, kuras, vairuotojas) išsiunčiamas iškart."""
        old, self._mine = self._mine, mine
        a, b = old.car, mine.car
        if (a is None) != (b is None) or (old.sub, old.car_idx, old.name) != (mine.sub, mine.car_idx, mine.name):
            self._dirty = True
        elif a is not None and (a.get("pit") != b.get("pit") or a.get("add") != b.get("add")
                                or (b.get("fuel") or 0) > (a.get("fuel") or 0) + 0.3):
            self._dirty = True

    def set_plan(self, plan: Plan, share: bool = True):
        """Mano plano versija. share - mano pakeitimas: iškart išsiųsti komandai."""
        with self._lock:
            self._plan = plan
        if share and plan.ver:
            self._plan_dirty = True

    def tick(self):
        """Kviečiama ~1 k./s iš UI gijos: ar jau laikas siųsti. Pati nieko nelaukia."""
        if self._keys is None:
            return
        now = self._clock()
        if abs(self._wall() - now - self._base) > 20:  # kompiuteris miegojo ar pakeistas laikrodis
            self._say_bye()
            self._new_session()
        if now - self._sent_t < MIN_GAP_S - 0.05 or not any(ln.online for ln in self._links):
            return
        fresh = {id(ln) for ln in self._links if ln.take_fresh()}  # ką tik prisijungė - prisistatom
        every = CAR_EVERY_S if self._mine.car is not None else HELLO_EVERY_S
        plan = self._plan_wanted(now)
        if plan or fresh or self._dirty or now - self._sent_t >= every - 0.05:
            self._send(now, plan)

    def state(self) -> TeamState:
        """Kopija UI: nariai su paskutiniais duomenimis ir jų amžiumi."""
        now = self._clock()
        with self._lock:
            if self._cfg is None:
                return TeamState(plan=self._plan, rev=self.rev)
            peers = [p for p in self._peers.values() if p.msg is not None and now - p.seen <= GONE_S]
            out = TeamState(True, plan=self._plan, rev=self.rev)
            mine = self._mine
            for p in peers:
                m = p.msg
                same = not mine.sub or not m["sub"] or (m["sub"], m["car_idx"]) == (mine.sub, mine.car_idx)
                out.members.append(Member(m["name"], max(0.0, now - p.seen), m["sub"], m["car_idx"], m["track"],
                                          m["car_name"], p.car, max(0.0, now - p.car_t), same, p.sid))
        # programą perkrovus trumpam lieka dvi to paties žmogaus sesijos - rodom naujesnę
        best = {}
        for m in out.members:
            k = m.name.casefold()
            if k not in best or m.age < best[k].age:
                best[k] = m
        out.members = sorted((m for m in out.members if m is best[m.name.casefold()]
                              or m.age < HELLO_EVERY_S * 1.5),
                             key=lambda m: (not m.driving, not m.same, m.name.casefold()))
        links = self._links
        out.online = sum(1 for ln in links if ln.online)
        if out.online:
            out.status = "Connected"
        else:
            errs = [ln.error for ln in links if ln.error]
            out.status = errs[0] if errs else "Connecting"
        return out

    def stop(self, wait: float = 1.5):
        """Programa užsidaro: atsisveikinam ir sustojam ne ilgiau nei per wait s (gijos - daemon)."""
        self._say_bye()
        links, self._links = self._links, []
        self._cfg = self._keys = None
        for ln in links:
            ln.stop()
        end = time.monotonic() + wait
        for ln in links:
            ln.thread.join(max(0.0, end - time.monotonic()))

    # ---------------------------------------------------------------- siuntimas
    def _new_session(self):
        self._sid = secrets.token_hex(6)
        self._seq = 0
        self._t0 = self._clock()
        self._base = self._wall() - self._clock()
        self._dirty = True

    def _say_bye(self):
        if self._keys is not None and self._seq:
            self._send(self._clock(), False, bye=True)

    def _plan_wanted(self, now) -> bool:
        """Ar kartu siųsti planą: mano pakeitimas, arba kažkas turi senesnį (naujas narys, praleista žinutė)."""
        if not self._plan.ver or now - self._plan_t < 2.0:
            return False
        if self._plan_dirty:
            return True
        with self._lock:
            mine = (self._plan.ver, self._plan.uid)
            old = any(p.msg is not None and now - p.seen < STALE_S + 5 and (p.msg["ver"], p.msg["uid"]) < mine
                      for p in self._peers.values())
        if not old:
            self._plan_due = None
            return False
        if self._plan_due is None:  # keli nariai turi tą patį planą: atsako tas, kurio laukimas trumpesnis
            self._plan_due = now + random.uniform(0.0, 4.0)
        return now >= self._plan_due and now - self._plan_t >= 10.0

    def _send(self, now: float, plan: bool, bye: bool = False):
        m = self._mine
        self._seq += 1
        o = {"s": self._sid, "q": self._seq, "u": round(now - self._t0, 1), "t": int(self._wall()), "n": m.name,
             "ss": m.sub, "ci": m.car_idx, "tr": m.track, "cn": m.car_name, "pv": self._plan.ver,
             "pu": self._plan.uid}
        with self._lock:
            o["h"] = ([s for s, p in self._peers.items() if now - p.seen < GONE_S] + list(self._pending))[-MAX_MEMBERS:]
        if bye:
            o["bye"] = True
        elif m.car is not None:
            o["car"] = m.car
        if plan:
            o["plan"] = self._plan.to_dict()
        data = json.dumps(o, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(data) + TeamKeys.OVERHEAD > MAX_PACKET:
            if not plan:
                return
            self._plan_dirty = False  # toks planas netilps niekada (ribos to neleidžia) - siunčiam be jo
            return self._send(now, False, bye)
        pkt = mqtt_publish(self._keys.topic, self._keys.seal(data))
        for ln in self._links:
            ln.push(pkt)
        self._sent_t, self._dirty = now, False
        if plan:
            self._plan_t, self._plan_dirty, self._plan_due = now, False, None

    # ---------------------------------------------------------------- gavimas (brokerių gijos)
    def receive(self, keys: TeamKeys, blob: bytes):
        """Viena PUBLISH žinutė iš bet kurio brokerio."""
        raw = keys.open(blob)
        m = clean_message(raw) if raw is not None else None
        if m is None:
            self.dropped += 1
            return
        with self._lock:
            if keys is self._keys and m["sid"] != self._sid and not self._accept(m, self._clock()):
                self.dropped += 1

    def _accept(self, m: dict, now: float) -> bool:
        sid = m["sid"]
        if sid in self._retired:
            return False
        p = self._peers.get(sid)
        off = now - m["up"]
        if p is None:
            # Nauja sesija. Kad niekas nepakištų vakar įrašytos žinutės: siuntėjo laikas turi sutapti su mano,
            # o jei kieno nors laikrodis blogas - žinutėje turi būti mano šios sesijos numeris (vadinasi, ji
            # parašyta ką tik). Tokį narį įrašom į savo „girdžiu“ sąrašą, kad ir jis mane patvirtintų.
            if abs(self._wall() - m["wall"]) > MAX_AGE_S and self._sid not in m["heard"]:
                if sid not in self._pending:
                    self._pending.append(sid)
                    self._dirty = True
                return False
            if len(self._peers) >= MAX_PEERS:
                oldest = min(self._peers.values(), key=lambda x: x.seen)
                if now - oldest.seen < GONE_S:
                    return False
                self._forget(oldest.sid)
            if sid in self._pending:
                self._pending.remove(sid)
            p = self._peers[sid] = _Peer(sid)
            self._dirty = True  # naujas narys: ir aš prisistatau iškart
        p.offset = off if p.offset is None else min(p.offset, off)
        if off - p.offset > MAX_AGE_S:
            return False
        if not p.new_seq(m["seq"]):
            return True  # ta pati žinutė iš antro brokerio
        if m["bye"]:
            self._forget(sid)
            return True
        p.seen = now
        if m["seq"] > p.msg_seq:
            p.msg, p.msg_seq, p.car = m, m["seq"], m["car"]
            if p.car is not None:
                p.car_t = now
        plan = m["plan"]
        if plan is not None and plan.ver >= self._plan.ver:
            self._plan_due = None  # kažkas jau išsiuntė naujausią - man nebereikia
            if plan.ver and plan.newer_than(self._plan):
                self._plan = plan
                self._plan_dirty = False
                self._dirty = True  # pranešam, kad jau turim
        self.rev += 1
        return True

    def _forget(self, sid: str):
        self._peers.pop(sid, None)
        self._retired.append(sid)
        self.rev += 1


# ====================================================================== viena gija - vienas brokeris
class _BrokerLink:
    def __init__(self, link: TeamLink, broker, keys: TeamKeys):
        """broker - adresas arba (adresas, vartotojas, slaptažodis)."""
        self.link, self.keys = link, keys
        self.url, self.user, self.password = broker if isinstance(broker, tuple) else (broker, "", "")
        self.online = False
        self.error = ""
        self._fresh = False
        self._out = deque(maxlen=8)  # (laikas, paketas); pilna - dingsta seniausias, ne naujausias
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="lth-team", daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self._stop.set()

    def push(self, pkt: bytes):
        if self.online:
            self._out.append((time.monotonic(), pkt))

    def take_fresh(self) -> bool:
        f, self._fresh = self._fresh, False
        return f

    def _run(self):
        lo, hi = BACKOFF_S
        delay = lo
        while not self._stop.is_set():
            t0 = time.monotonic()
            try:
                self._session()
            except MqttError as e:
                self.error = str(e)
            except wsclient.WsHandshakeError as e:
                self.error = f"Server refused ({e.status})"
            except ssl.SSLCertVerificationError:
                self.error = "Server certificate is not valid"
            except (OSError, wsclient.WsError):
                self.error = "No connection, retrying"
            except Exception as e:  # noqa: BLE001 - blogas serverio atsakymas neturi užmušti gijos
                self.error = f"Error ({type(e).__name__}), retrying"
            self.online = False
            self._out.clear()
            if time.monotonic() - t0 > 120:  # ilgai veikė - vėl bandom greitai
                delay = lo
            self._stop.wait(delay * random.uniform(0.7, 1.3))
            delay = min(hi, delay * 2)

    def _session(self):
        ws = wsclient.connect(self.url, timeout=10.0, headers={"Sec-WebSocket-Protocol": "mqtt"})
        try:
            ws.max_message = WS_LIMIT
            ws.settimeout(5.0)
            ws.send_binary(mqtt_connect("lth" + secrets.token_hex(8), self.user, self.password))
            self._loop(ws)
            for _, pkt in list(self._out):  # atsisveikinimas
                self._write(ws, pkt)
            self._write(ws, mqtt_simple(DISCONNECT))
            ws.close(linger=0.7)  # atsisveikinimas turi pasiekti serverį
        finally:
            self.online = False
            ws.close()

    @staticmethod
    def _write(ws, data: bytes):
        ws.settimeout(3.0)  # recv palieka trumpą limitą; pusiau išsiųstas kadras sugadintų ryšį
        ws.send_binary(data)

    def _loop(self, ws):
        parser = MqttParser()
        now = time.monotonic()
        started = last_rx = last_tx = now
        tokens, tok_t = RX_PER_S, now
        ping_t = None
        subscribed = False
        while not self._stop.is_set():
            try:
                data = ws.recv(0.5)
            except TimeoutError:
                data = None
            now = time.monotonic()
            for ptype, flags, body in (parser.feed(data) if isinstance(data, bytes) else ()):
                last_rx = now
                if ptype == PUBLISH:
                    tokens = min(RX_PER_S, tokens + (now - tok_t) * RX_PER_S)
                    tok_t = now
                    if tokens < 1:
                        self.link.dropped += 1  # kažkas užverčia temą - perteklių metam nešifruodami
                        continue
                    tokens -= 1
                    topic, blob = publish_parts(flags, body)
                    if topic == self.keys.topic:
                        self.link.receive(self.keys, blob)
                elif ptype == CONNACK:
                    self._connack(body)
                    self._write(ws, mqtt_subscribe(self.keys.topic))
                    last_tx = now
                elif ptype == SUBACK:
                    if len(body) < 3 or body[2] & 0x80:
                        raise MqttError("Server refused the team channel")
                    subscribed = self.online = self._fresh = True
                    self.error = ""
                elif ptype == PINGRESP:
                    ping_t = None
            if not subscribed:
                if now - started > 15:
                    raise MqttError("Server does not answer")
                continue
            while self._out:
                t, pkt = self._out.popleft()
                if now - t < 5.0:
                    self._write(ws, pkt)
                    last_tx = now
            if ping_t is not None and now - ping_t > PING_WAIT_S:
                raise MqttError("No connection, retrying")
            if ping_t is None and (now - last_tx > KEEPALIVE_S / 2 or now - last_rx > KEEPALIVE_S / 2):
                self._write(ws, mqtt_simple(PINGREQ))
                ping_t = last_tx = now
            if tokens < 1:
                self._stop.wait(0.05)

    @staticmethod
    def _connack(body: bytes):
        rc = body[1] if len(body) >= 2 else 255
        if rc in (4, 5):
            raise MqttError("Wrong broker user or password")
        if rc:
            raise MqttError(f"Server refused ({rc})")


def own_broker(o) -> tuple | None:
    """Savo brokeris iš nustatymų -> (adresas, vartotojas, slaptažodis); None - neįrašytas."""
    if not isinstance(o, dict):
        return None
    host = str(o.get("host") or "").strip()
    for pre in ("wss://", "https://", "mqtts://"):
        host = host.removeprefix(pre)
    host = host.split("/")[0]
    if not host or any(c.isspace() for c in host):
        return None
    if ":" in host:  # „host:8084“ viename laukelyje
        host, _, port = host.partition(":")
    else:
        port = o.get("port")
    try:
        port = int(port or 8884)
    except (TypeError, ValueError):
        port = 8884
    path = "/" + quote(str(o.get("path") or "mqtt").strip().lstrip("/"), safe="/?=&%-._~")
    return f"wss://{host}:{port if 0 < port < 65536 else 8884}{path}", str(o.get("user") or ""), \
        str(o.get("password") or "")


__all__ = ["BROKERS", "Member", "Mine", "TeamKeys", "TeamLink", "TeamState", "clean_message", "new_code", "own_broker",
           "parse_code"]
