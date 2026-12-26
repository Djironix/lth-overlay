"""v0.10: komandos ryšys (kodas, šifravimas, MQTT, du TeamLink per vietinį brokerį) ir stintų planas."""
import json
import math
import os
import random
import socket
import struct
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from lth_overlays import teamlink as tl  # noqa: E402
from lth_overlays import wsclient  # noqa: E402
from lth_overlays.teamlink import Mine, MqttParser, TeamKeys, TeamLink  # noqa: E402
from lth_timing import stintplan as sp  # noqa: E402

CAR = {"fuel": 43.21, "fpl": 3.12, "left": 13.8, "fin": 131.0, "race": 42.0, "tank": 104.0, "add": 88.0, "tyres": 15,
       "fast": 1, "stint_s": 2292.0, "stint_laps": 21, "last": 107.4, "lap": 54, "pct": 0.4, "inc": 2, "tinc": 7,
       "pit": False}


def wait_for(fn, timeout=8.0, step=None):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if step is not None:
            step()
        if fn():
            return True
        time.sleep(0.02)
    return False


# ====================================================================== netikras MQTT brokeris (WebSocket, be TLS)
class FakeBroker:
    """Kelių klientų brokeris: CONNECT, SUBSCRIBE, PUBLISH visiems prenumeratoriams, PINGREQ."""

    def __init__(self, port=0, split=False, connack=0):
        self.split, self.connack, self.mute, self.pings = split, connack, False, 0
        self.clients = []  # [(sock, {temos})]
        self.published, self.connects, self.headers = [], [], []
        self.lock = threading.Lock()
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.url = f"ws://127.0.0.1:{self.port}/mqtt"
        self._stop = False
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while not self._stop:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    def _one(self, c):
        entry = (c, set())
        try:
            buf = b""
            while b"\r\n\r\n" not in buf:
                buf += c.recv(4096) or b"\r\n\r\n"
            head = buf.decode("latin-1")
            self.headers.append(head)
            key = head.split("Sec-WebSocket-Key: ")[1].split("\r\n")[0]
            c.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                       f"Sec-WebSocket-Protocol: mqtt\r\nSec-WebSocket-Accept: {wsclient.accept_key(key)}\r\n\r\n")
                      .encode())
            with self.lock:
                self.clients.append(entry)
            raw, parser = bytearray(), MqttParser()
            while not self._stop:
                fr = wsclient.parse_frame(raw)
                if fr is None:
                    data = c.recv(65536)
                    if not data:
                        return
                    raw += data
                    continue
                _, op, payload, used = fr
                del raw[:used]
                if op == wsclient.OP_CLOSE:
                    return
                for t, flags, body in parser.feed(payload):
                    self._packet(entry, t, flags, body)
        except (OSError, IndexError):
            pass
        finally:
            with self.lock:
                if entry in self.clients:
                    self.clients.remove(entry)
            c.close()

    def _packet(self, entry, t, flags, body):
        self.pings += t == tl.PINGREQ
        if self.mute:
            return
        if t == tl.CONNECT:
            self.connects.append(body)
            self.send(entry[0], bytes([tl.CONNACK << 4, 2, 0, self.connack]))
        elif t == tl.SUBSCRIBE:
            n = struct.unpack("!H", body[2:4])[0]
            entry[1].add(body[4:4 + n].decode())
            self.send(entry[0], bytes([tl.SUBACK << 4, 3]) + body[:2] + b"\0")
        elif t == tl.PUBLISH:
            topic, blob = tl.publish_parts(flags, body)
            self.publish(topic, blob)
        elif t == tl.PINGREQ:
            self.send(entry[0], bytes([tl.PINGRESP << 4, 0]))

    def publish(self, topic, blob):
        self.published.append((topic, blob))
        with self.lock:
            to = [c for c, topics in self.clients if topic in topics]
        for c in to:
            self.send(c, tl.mqtt_publish(topic, blob))

    def send(self, c, data):
        frames = [wsclient.encode_frame(wsclient.OP_BINARY, data, mask=False)]
        if self.split and len(data) > 3:  # vienas paketas per kelis kadrus ir suskaidytą WebSocket žinutę
            a, b = data[:1], data[1:]
            k = len(b) // 2
            frames = [wsclient.encode_frame(wsclient.OP_BINARY, a, mask=False),
                      wsclient.encode_frame(wsclient.OP_BINARY, b[:k], mask=False, fin=False),
                      wsclient.encode_frame(wsclient.OP_CONT, b[k:], mask=False)]
        try:
            c.sendall(b"".join(frames))
        except OSError:
            pass

    def kick(self):
        with self.lock:
            for c, _ in self.clients:
                try:
                    c.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def close(self):
        self._stop = True
        self.sock.close()
        self.kick()


@pytest.fixture()
def fast(monkeypatch):
    """Tikri intervalai (3 s, 20 s) testui per ilgi."""
    monkeypatch.setattr(tl, "CAR_EVERY_S", 0.2)
    monkeypatch.setattr(tl, "HELLO_EVERY_S", 0.4)
    monkeypatch.setattr(tl, "MIN_GAP_S", 0.1)
    monkeypatch.setattr(tl, "BACKOFF_S", (0.1, 0.4))


# ====================================================================== kodas
def test_team_code():
    codes = {tl.new_code() for _ in range(200)}
    assert len(codes) == 200
    c = codes.pop()
    assert len(c) == 4 + 24 + 5 and tl.parse_code(c) == c
    assert not set(c[4:]) & set("ILOU")
    assert tl.SECRET_CHARS * 5 >= 100
    assert tl.parse_code("  " + c.lower().replace("-", " ") + "\n") == c
    assert tl.parse_code(c[4:]) == c  # be priešdėlio
    assert tl.parse_code(c.replace("0", "O").replace("1", "l")) == c
    # bet kuri viena klaida ar dvi sukeistos raidės pagaunamos (patikra 15 bitų)
    body = c[4:].replace("-", "")
    miss = 0
    for i in range(24):
        bad = body[:i] + ("7" if body[i] != "7" else "8") + body[i + 1:]
        try:
            tl.parse_code(bad)
            miss += 1
        except ValueError:
            pass
    assert miss <= 1
    for junk in ("", None, "LTH-", "LTH-1234", c + "A", "x" * 5000, "ąčęėįšųūž" * 3, 12):
        with pytest.raises(ValueError):
            tl.parse_code(junk)


# ====================================================================== šifravimas
def test_crypto_round_trip_and_tampering():
    k = TeamKeys(tl.new_code())
    for n in (0, 1, 31, 32, 33, 1000, tl.MAX_PACKET - k.OVERHEAD):
        data = os.urandom(n)
        blob = k.seal(data)
        assert len(blob) == n + k.OVERHEAD and k.open(blob) == data
    msg = b'{"n":"Jonas Petraitis"}'
    a, b = k.seal(msg), k.seal(msg)
    assert a != b and msg not in a and b"Jonas" not in a  # kaskart kitas nonce, teksto nematyti
    for i in range(len(a)):  # pakeistas bet kuris baitas
        bad = bytearray(a)
        bad[i] ^= 1
        assert k.open(bytes(bad)) is None
    for bad in (b"", a[:-1], a + b"\0", a[:48], b"\x02" + a[1:], os.urandom(5000)):
        assert k.open(bad) is None


def test_wrong_code_and_key_separation():
    c1, c2 = tl.new_code(), tl.new_code()
    a, b = TeamKeys(c1), TeamKeys(c2)
    assert b.open(a.seal(b"x")) is None and a.topic != b.topic
    assert len({a._enc, a._mac, bytes.fromhex(a.topic[4:])[:20]}) == 3
    assert c1.replace("-", "")[3:] not in a.topic and TeamKeys(c1).topic == a.topic


def test_keystream_blocks_differ():
    k = TeamKeys(tl.new_code())
    s = k._stream(b"n" * 16, bytes(320))
    assert len({s[i:i + 32] for i in range(0, 320, 32)}) == 10


# ====================================================================== priėmimas: pakartojimas, laikas, laikrodžiai
class Wire:
    """Vietoj brokerio gijos: surenka išsiųstus paketus."""
    error = ""

    def __init__(self):
        self.online, self.sent = True, []
        self.thread = threading.Thread(target=lambda: None)
        self.thread.start()

    def push(self, pkt):
        for t, flags, body in MqttParser().feed(pkt):
            self.sent.append(tl.publish_parts(flags, body)[1])

    def take_fresh(self):
        return False

    def stop(self):
        pass


class Clock:
    def __init__(self, t=1000.0, wall=1.8e9):
        self.t, self.w = t, wall

    def link(self, code, name, wall_off=0.0):
        ln = TeamLink(clock=lambda: self.t, wall=lambda: self.w + wall_off)
        ln.configure(code, ())
        ln._links = [Wire()]
        ln.set_mine(Mine(name))
        return ln

    def go(self, dt):
        self.t += dt
        self.w += dt


def take(ln):
    out, ln._links[0].sent = ln._links[0].sent, []
    return out


def give(ln, blobs):
    for b in blobs:
        ln.receive(ln._keys, b)


def test_replay_old_and_duplicate_messages():
    ck, code = Clock(), tl.new_code()
    a, b = ck.link(code, "Jonas"), ck.link(code, "Mantas")
    a.set_mine(Mine("Jonas", 5, 7, car=dict(CAR)))
    a.tick()
    first = take(a)
    give(b, first * 3)  # abu brokeriai atnešė tą patį
    assert len(b.state().members) == 1 and b.dropped == 0
    assert b.state().members[0].car["fuel"] == 43.21
    ck.go(5)
    a.set_mine(Mine("Jonas", 5, 7, car=dict(CAR, fuel=30.0)))
    a.tick()
    give(b, take(a))
    rev = b.rev
    give(b, first)  # senas kuro kiekis nebegrįžta
    assert b.state().members[0].car["fuel"] == 30.0 and b.rev == rev
    # įrašyta žinutė, pakišta po valandos kam nors, kas sesijos nematė
    ck.go(3600)
    c = ck.link(code, "Tomas")
    give(c, first)
    assert c.state().members == [] and c.dropped == 1
    # ir tam, kas matė, - per vėlu
    ck.go(5)
    a.tick()
    late = take(a)
    ck.go(90)
    give(b, late)
    assert all(m.car_age > 60 for m in b.state().members) or not b.state().members


def test_out_of_order_between_brokers():
    ck, code = Clock(), tl.new_code()
    a, b = ck.link(code, "Jonas"), ck.link(code, "Mantas")
    msgs = []
    for f in (40.0, 39.0, 38.0):
        a.set_mine(Mine("Jonas", car=dict(CAR, fuel=f)))
        a.tick()
        msgs += take(a)
        ck.go(3)
    give(b, [msgs[2], msgs[0], msgs[1], msgs[2]])
    assert b.state().members[0].car["fuel"] == 38.0 and b.dropped == 0


def test_wrong_pc_clock_still_joins():
    """Vieno kompiuterio laikrodis 3 h į priekį: vienas kitą patvirtina per „girdžiu“ sąrašą."""
    ck, code = Clock(), tl.new_code()
    a, b = ck.link(code, "Jonas"), ck.link(code, "Mantas", wall_off=3 * 3600)
    for _ in range(6):
        a.tick()
        b.tick()
        x, y = take(a), take(b)
        give(b, x)
        give(a, y)
        ck.go(1.0)
    assert [m.name for m in a.state().members] == ["Mantas"]
    assert [m.name for m in b.state().members] == ["Jonas"]


def test_restart_sleep_and_bye():
    ck, code = Clock(), tl.new_code()
    a, b = ck.link(code, "Jonas"), ck.link(code, "Mantas")
    a.tick()
    old = take(a)
    give(b, old)
    a._say_bye()
    give(b, take(a))
    assert b.state().members == []
    give(b, old)  # atsisveikinusios sesijos žinutės nebegalioja
    assert b.state().members == []
    # nutrūkus ryšiui 10 min. ta pati sesija grįžta
    ck.go(5)
    c = ck.link(code, "Tomas")
    c.tick()
    give(b, take(c))
    ck.go(600)
    assert b.state().members == []
    c.tick()
    give(b, take(c))
    assert [m.name for m in b.state().members] == ["Tomas"]
    # kompiuteris miegojo: laikrodis nušoko, sesija nauja ir vėl priimama
    sid = c._sid
    ck.w += 3600
    ck.go(5)
    c.tick()
    ck.go(1)
    c.tick()
    assert c._sid != sid
    give(b, take(c))
    assert [m.name for m in b.state().members] == ["Tomas"]


def test_rates_and_events():
    ck = Clock()
    a = ck.link(tl.new_code(), "Jonas")

    def run(secs, mine):
        n = 0
        for _ in range(secs):
            a.set_mine(mine())
            a.tick()
            n += len(take(a))
            ck.go(1.0)
        return n
    run(2, lambda: Mine("Jonas"))
    assert run(200, lambda: Mine("Jonas")) in (10, 11)  # nevairuoja: kas 20 s
    run(2, lambda: Mine("Jonas", car=dict(CAR)))
    assert run(90, lambda: Mine("Jonas", car=dict(CAR))) in (30, 31)  # vairuoja: kas 3 s
    ck.go(1)
    a.tick()
    take(a)
    ck.go(1)
    a.set_mine(Mine("Jonas", car=dict(CAR, pit=True)))  # boksai - iškart
    a.tick()
    assert len(take(a)) == 1
    fuel = iter(range(1000))
    assert run(20, lambda: Mine("Jonas", car=dict(CAR, fuel=50.0 + next(fuel)))) <= 20  # pilant - ne dažniau 1 k./s
    a.tick()
    a.tick()
    assert len(take(a)) <= 1
    a.configure("")
    a.set_mine(Mine("Jonas", car=dict(CAR)))
    ck.go(60)
    a.tick()
    assert a._links == []  # išjungta - nieko nesiunčiama


def test_member_flood_is_bounded():
    ck, code = Clock(), tl.new_code()
    b = ck.link(code, "Mantas")
    for i in range(300):
        a = ck.link(code, f"Bot {i}")
        a.tick()
        give(b, take(a))
    assert len(b._peers) <= tl.MAX_PEERS and len(b._pending) <= tl.MAX_MEMBERS and len(b._retired) <= 64


# ====================================================================== schema
def _msg(**kw):
    o = {"s": "0123456789ab", "q": 1, "u": 1.0, "t": 1000, "n": "Jonas", "car": dict(CAR)}
    o.update(kw)
    return json.dumps(o).encode()


def test_schema_accepts_good_and_cleans_bad_fields():
    m = tl.clean_message(_msg())
    assert m["name"] == "Jonas" and m["car"] == {**CAR, **{k: float(CAR[k]) for k in tl._CAR_NUM}}
    m = tl.clean_message(_msg(n="A\u202eB\nC\x00<b>" + "x" * 500, ss=-5, ci="3", tr=["x"], pv=1e300))
    assert m["name"].startswith("AB C<b>x") and len(m["name"]) == sp.NAME_LEN
    assert m["sub"] == 0 and m["car_idx"] == -1 and m["track"] == "" and m["ver"] == 0
    assert tl.clean_message(_msg(car=dict(CAR, fuel="50")))["car"] is None
    c = tl.clean_message(_msg(car=dict(CAR, fpl=0, last=-1, inc=True, race=10 ** 400, tyres=99)))["car"]
    assert c["fpl"] is None and c["last"] is None and c["inc"] is None and c["race"] is None and c["tyres"] is None
    for bad in (b"", b"[]", b"1", b"\xff\xfe", b"[" * 4000, b'{"s":1}', _msg(s="zz"), _msg(q=0), _msg(q=True),
                _msg(u=-1), b'{"s":"0123456789ab","q":1,"u":NaN,"t":1}', b"9" * 4090):
        assert tl.clean_message(bad) is None


def test_schema_fuzz():
    rnd = random.Random(5)
    junk = [None, True, False, 0, -1, 1e308, 10 ** 60, "", "x" * 300, "\ud800", "\u0301" * 90, [], {}, [[]], {"a": 1},
            [1, 2, 3], ["a"] * 99, 0.5, "NaN"]
    base = json.loads(_msg(h=["0123456789ab"], plan=sp.demo_plan().to_dict()))

    def mutate(o, depth=0):
        if isinstance(o, dict):
            return {k: (rnd.choice(junk) if rnd.random() < 0.25 else mutate(v, depth + 1)) for k, v in o.items()}
        if isinstance(o, list):
            return [rnd.choice(junk) if rnd.random() < 0.2 else mutate(v, depth + 1) for v in o]
        return o
    ck, code = Clock(), tl.new_code()
    b = ck.link(code, "Mantas")
    ok = 0
    for i in range(1500):
        raw = json.dumps(mutate(base)).encode()
        if i % 5 == 0:  # ir tiesiog sugadinti baitai
            raw = bytearray(raw)
            for _ in range(rnd.randrange(1, 20)):
                raw[rnd.randrange(len(raw))] = rnd.randrange(256)
            raw = bytes(raw)
        m = tl.clean_message(raw)
        if m is None:
            continue
        ok += 1
        assert len(m["name"]) <= 32 and len(m["heard"]) <= tl.MAX_MEMBERS
        if m["car"]:
            assert all(v is None or isinstance(v, bool) or math.isfinite(v) for v in m["car"].values())
        if m["plan"]:
            p = m["plan"]
            r = sp.compute(p)
            assert len(r.rows) <= sp.MAX_STINTS and all(math.isfinite(x.end_t) for x in r.rows)
            sp.live(p, sp.StintLog(), sp.Now(100.0, 3, 0.2, "x", False, 20.0, None))
        b._accept(m, ck.t)
        b.state()
    assert ok > 100


def test_biggest_message_fits():
    ck = Clock()
    a = ck.link(tl.new_code(), "Ž" * 32)
    p = sp.demo_plan()
    p.drivers = ["\u8d5b" * 32] * sp.MAX_DRIVERS
    p.stints = [[11, 5000, 1999.9] for _ in range(sp.MAX_STINTS)]
    p.ver, p.uid, p.by = 10 ** 9, "f" * 8, "\u8d5b" * 32
    a.set_plan(sp.clean_plan(p.to_dict()))
    a._peers = {f"{i:012x}": tl._Peer(f"{i:012x}") for i in range(16)}
    for x in a._peers.values():
        x.seen = ck.t
    a.set_mine(Mine("\u8d5b" * 32, 10 ** 9, 60, "\u8d5b" * 48, "\u8d5b" * 48, dict(CAR)))
    a.tick()
    blobs = take(a)
    assert len(blobs) == 1 and len(blobs[0]) <= tl.MAX_PACKET
    assert tl.clean_message(a._keys.open(blobs[0]))["plan"].stints[-1] == [11, 5000, 1999.9]


# ====================================================================== MQTT kadrai
def test_mqtt_packets():
    c = tl.mqtt_connect("abc", "u", "p")
    assert c == bytes([0x10, 21, 0, 4]) + b"MQTT" + bytes([4, 0xC2, 0, 60, 0, 3]) + b"abc" + b"\0\1u\0\1p"
    assert tl.mqtt_connect("abc")[9] == 2
    assert tl.mqtt_subscribe("a/b") == bytes([0x82, 8, 0, 1, 0, 3]) + b"a/b\0"
    assert tl.mqtt_simple(tl.PINGREQ) == b"\xc0\x00" and tl.mqtt_simple(tl.DISCONNECT) == b"\xe0\x00"
    p = tl.mqtt_publish("t", b"x" * 200)
    assert p[:3] == bytes([0x30, 0xCB, 0x01])  # QoS 0, be retain; ilgis 203 dviem baitais
    assert tl.publish_parts(0, p[3:]) == ("t", b"x" * 200)
    assert tl.publish_parts(2, b"\0\1t\0\7data") == ("t", b"data")  # QoS 1 paketo numeris praleidžiamas
    for bad in (b"", b"\0", b"\0\5abc", b"\0\1t\0"):
        with pytest.raises(tl.MqttError):
            tl.publish_parts(2, bad)
    assert [tl._varlen(n) for n in (0, 127, 128, 16384)] == [b"\0", b"\x7f", b"\x80\1", b"\x80\x80\1"]


def test_mqtt_parser_fragments_and_oversize():
    pkts = [tl.mqtt_publish("t", bytes([i]) * n) for i, n in enumerate((0, 1, 130, 4000))] + [b"\xd0\x00"]
    stream = b"".join(pkts)
    want = [(3, 0)] * 4 + [(13, 0)]
    for size in (1, 2, 7, 1000, len(stream)):
        ps, out = MqttParser(), []
        for i in range(0, len(stream), size):
            out += ps.feed(stream[i:i + size])
        assert [(t, f) for t, f, _ in out] == want and out[3][2].endswith(b"\3" * 4000)
    # per didelis paketas praleidžiamas ir nekaupiamas, po jo einantis - gaunamas
    ps = MqttParser()
    big = tl.mqtt_publish("t", b"z" * 3_000_000)
    got, peak = [], 0
    for i in range(0, len(big), 50_000):
        got += ps.feed(big[i:i + 50_000])
        peak = max(peak, len(ps._buf))
    assert got == [] and peak < 100 and ps.feed(b"\xd0\x00") == [(13, 0, b"")]
    with pytest.raises(tl.MqttError):
        MqttParser().feed(b"\x30\xff\xff\xff\xff\x01")
    rnd = random.Random(1)
    for _ in range(300):
        try:
            for t, f, body in MqttParser().feed(rnd.randbytes(200)):
                if t == tl.PUBLISH:
                    tl.publish_parts(f, body)
        except tl.MqttError:
            pass


def test_ws_limit_is_per_connection():
    big = wsclient.encode_frame(wsclient.OP_BINARY, b"x" * 300_000, mask=False)
    assert wsclient.parse_frame(bytearray(big)) is not None
    with pytest.raises(wsclient.WsError):
        wsclient.parse_frame(bytearray(big), tl.WS_LIMIT)
    assert wsclient.WebSocket.max_message == wsclient.MAX_MESSAGE


def test_own_broker_address():
    assert tl.own_broker({"host": "mqtt.team.lt"}) == ("wss://mqtt.team.lt:8884/mqtt", "", "")
    assert tl.own_broker({"host": "wss://a.lt:443/x", "path": "/ws", "user": "u", "password": "p"}) == \
        ("wss://a.lt:443/ws", "u", "p")
    assert tl.own_broker({"host": "a.lt", "port": "abc", "path": "a b\r\nX: 1"})[0] == \
        "wss://a.lt:8884/a%20b%0D%0AX%3A%201"
    for bad in (None, {}, {"host": " "}, {"host": "a b"}, {"host": "a\r\nb"}):
        assert tl.own_broker(bad) is None


# ====================================================================== du TeamLink per tikrą lizdą
def _pair(code, brokers):
    a, b = TeamLink(), TeamLink()
    for ln, name in ((a, "Jonas"), (b, "Mantas")):
        ln.set_mine(Mine(name))
        ln.configure(code, brokers)

    def step():
        a.tick()
        b.tick()
    return a, b, step


@pytest.mark.parametrize("split", [False, True])
def test_two_links_share_fuel_and_plan(fast, split):
    br = FakeBroker(split=split)
    code = tl.new_code()
    a, b, step = _pair(code, (br.url,))
    try:
        a.set_mine(Mine("Jonas", 77, 3, "Spa", "BMW M4 GT3", dict(CAR)))
        assert wait_for(lambda: b.state().members and b.state().members[0].driving and a.state().members, step=step)
        m = b.state().members[0]
        assert (m.name, m.sub, m.car_idx, m.track, m.car["fuel"]) == ("Jonas", 77, 3, "Spa", 43.21)
        assert m.same and m.car_age < 5 and b.state().status == "Connected"
        b.set_mine(Mine("Mantas", 78, 3))  # kitos lenktynės
        assert not b.state().members[0].same
        # planas: A pakeičia, B gauna; tada B pakeičia
        p = sp.demo_plan()
        p.ver, p.uid = 1, "aa"
        a.set_plan(p)
        assert wait_for(lambda: b.state().plan.ver == 1, step=step)
        q = b.state().plan.copy()
        q.ver, q.uid, q.drivers = 2, "bb", ["Tomas"]
        b.set_plan(q)
        assert wait_for(lambda: a.state().plan.drivers == ["Tomas"], step=step)
        # brokeris mato tik šifrą, temoje nėra vardo ar kodo; niekas nelaikoma
        assert br.published and all(b"Jonas" not in x and b"fuel" not in x for _, x in br.published)
        assert {t for t, _ in br.published} == {TeamKeys(code).topic}
        assert "Sec-WebSocket-Protocol: mqtt" in br.headers[0]
        ids = [c[12:12 + c[11]] for c in br.connects]
        assert len(set(ids)) == 2 and all(len(i) <= 23 for i in ids)
        a.stop()
        assert wait_for(lambda: not b.state().members, step=b.tick)  # atsisveikino
    finally:
        a.stop()
        b.stop()
        br.close()


def test_new_member_gets_plan_without_edit(fast, monkeypatch):
    monkeypatch.setattr(tl.random, "uniform", lambda lo, hi: lo if lo == 0.0 else 1.0)
    br = FakeBroker()
    a, b, step = _pair(tl.new_code(), (br.url,))
    try:
        p = sp.demo_plan()
        p.ver, p.uid = 4, "aa"
        a.set_plan(p, share=False)
        assert wait_for(lambda: b.state().plan.ver == 4, step=step)
    finally:
        a.stop()
        b.stop()
        br.close()


def test_duplicate_brokers_and_one_down(fast):
    b1, b2 = FakeBroker(), FakeBroker()
    a, b, step = _pair(tl.new_code(), (b1.url, b2.url))
    try:
        assert wait_for(lambda: a.state().online == 2 and b.state().online == 2, step=step)
        n = [0]
        orig = b._accept

        def count(m, now):
            n[0] += 1
            return orig(m, now)
        b._accept = count
        a.set_mine(Mine("Jonas", car=dict(CAR)))
        assert wait_for(lambda: n[0] >= 6, step=step)
        assert len(b.state().members) == 1 and b.dropped == 0
        b1.close()  # vienas brokeris dingo - duomenys eina per kitą
        assert wait_for(lambda: a.state().online == 1, step=step)
        a.set_mine(Mine("Jonas", car=dict(CAR, fuel=12.0)))
        assert wait_for(lambda: b.state().members[0].car["fuel"] == 12.0, step=step)
        assert a.state().status == "Connected"
    finally:
        a.stop()
        b.stop()
        b1.close()
        b2.close()


def test_reconnect_after_drop(fast):
    br = FakeBroker()
    a, b, step = _pair(tl.new_code(), (br.url,))
    try:
        assert wait_for(lambda: a.state().members and b.state().members, step=step)
        n = len(br.connects)
        br.kick()
        assert wait_for(lambda: len(br.connects) >= n + 2 and a.state().online and b.state().online, step=step)
        a.set_mine(Mine("Jonas", car=dict(CAR, fuel=9.0)))
        assert wait_for(lambda: b.state().members and (b.state().members[0].car or {}).get("fuel") == 9.0, step=step)
    finally:
        a.stop()
        b.stop()
        br.close()


def test_keepalive_and_half_open_connection(fast, monkeypatch):
    monkeypatch.setattr(tl, "KEEPALIVE_S", 1)
    monkeypatch.setattr(tl, "PING_WAIT_S", 0.6)
    br = FakeBroker()
    ln = TeamLink()
    ln.configure(tl.new_code(), (br.url,))
    try:
        assert wait_for(lambda: br.pings >= 2)  # nieko nesiunčiant ryšys palaikomas
        assert len(br.connects) == 1 and ln.state().online == 1
        br.mute = True  # laidas ištrauktas: lizdas gyvas, atsakymų nėra
        assert wait_for(lambda: ln.state().status == "No connection, retrying")
    finally:
        ln.stop()
        br.close()


def test_garbage_flood_from_strangers(fast):
    """Temą mato bet kas: šiukšlės ir milžiniški paketai neužkemša ir ryšio nenutraukia."""
    br = FakeBroker()
    code = tl.new_code()
    a, b, step = _pair(code, (br.url,))
    try:
        assert wait_for(lambda: b.state().members, step=step)
        topic = TeamKeys(code).topic
        for blob in (b"", b"x", os.urandom(3000), b"\x01" + os.urandom(200), os.urandom(100_000)):
            br.publish(topic, blob)
        n = len(br.connects)
        cpu = time.process_time()
        for _ in range(300):
            br.publish(topic, b"\x01" + os.urandom(100))
        time.sleep(0.5)
        assert time.process_time() - cpu < 0.5
        a.set_mine(Mine("Jonas", car=dict(CAR, fuel=8.0)))
        assert wait_for(lambda: (b.state().members[0].car or {}).get("fuel") == 8.0, timeout=20, step=step)
        assert len(br.connects) == n and b.dropped > 0
    finally:
        a.stop()
        b.stop()
        br.close()


def test_stop_is_quick_and_errors_are_quiet(fast):
    # neatsakantis serveris: priima ryšį ir tyli
    silent = socket.socket()
    silent.bind(("127.0.0.1", 0))
    silent.listen(2)
    br, bad = FakeBroker(), FakeBroker(connack=5)
    dead = socket.socket()
    dead.bind(("127.0.0.1", 0))
    dead_port = dead.getsockname()[1]
    dead.close()
    ln = TeamLink()
    ln.configure(tl.new_code(), (br.url, bad.url, f"ws://127.0.0.1:{silent.getsockname()[1]}/",
                                 f"ws://127.0.0.1:{dead_port}/"))
    try:
        assert wait_for(lambda: ln.state().online == 1, step=ln.tick)
        links = ln._links
        assert wait_for(lambda: links[1].error == "Wrong broker user or password" and links[3].error)
        t0 = time.monotonic()
        ln.stop()
        assert time.monotonic() - t0 < 2.0
        assert not links[0].thread.is_alive() and not ln.state().on
        only = TeamLink()
        only.configure(tl.new_code(), (bad.url,))
        assert wait_for(lambda: only.state().status == "Wrong broker user or password")
        only.stop()
    finally:
        br.close()
        bad.close()
        silent.close()


# ====================================================================== stintų planas
def _plan(**kw):
    d = {"mode": "laps", "length_laps": 100, "lap_s": 100.0, "fpl": 2.5, "tank": 100.0, "margin": 0.5, "pit_s": 60,
         "drivers": ["Jonas Petraitis", "Mantas Kazlauskas"], "fair": False}
    d.update(kw)
    return sp.clean_plan(d)


def test_plan_lap_race():
    p = _plan()
    assert sp.auto_laps(p) == 39 and sp.fill(p) and len(p.stints) == 3
    r = sp.compute(p)
    assert [(x.start_lap, x.end_lap, x.name.split()[0]) for x in r.rows] == [(0, 39, "Jonas"), (39, 78, "Mantas"),
                                                                             (78, 100, "Jonas")]
    assert [x.start_t for x in r.rows] == [0, 3960, 7920] and r.end_t == 7920 + 2200
    assert r.rows[0].fuel_in == pytest.approx(98.75) and r.rows[2].fuel_in == pytest.approx(22.5 * 2.5 - 1.25)
    assert r.warnings == [] and r.totals[0][0] == 61


def test_plan_timed_race_and_modes():
    p = _plan(mode="time", length_s=6 * 3600)
    sp.fill(p)
    r = sp.compute(p)
    last = r.rows[-1]
    # paskutinis ratas prasideda iki laiko pabaigos ir baigiasi po jos
    assert last.end_t >= 6 * 3600 > last.end_t - p.lap_s and r.missing_laps == 0
    assert all(x.laps <= 39 for x in r.rows)
    p.stint_by, p.stint_min = "time", 45
    assert sp.auto_laps(p) == 27
    p.stint_by, p.stint_laps = "laps", 60
    assert sp.auto_laps(p) == 39  # automatinis stintas ne ilgesnis nei bakas
    p.fpl = 0
    assert sp.auto_laps(p) == 60


def test_plan_hand_edits_and_warnings():
    p = _plan()
    sp.fill(p)
    p.stints[0][1] = 45
    r = sp.compute(p)
    assert r.rows[1].start_lap == 45 and "Stint 1: fuel for 40 of 45 laps" in r.warnings
    p = _plan()
    sp.fill(p)
    p.stints[1][2] = 50.0
    assert sp.compute(p).warnings == ["Stint 2: fuel for 20 of 39 laps"]
    p.stints[1][2] = -1.0
    del p.stints[2]
    assert sp.compute(p).warnings == ["Plan ends 22 laps early. Add 1 more stint"]
    sp.add_stint(p)
    sp.add_stint(p)
    assert p.stints[2][0] == 0 and sp.compute(p).warnings == ["Stint 4 is after the finish"]
    p = _plan(min_drive=70, max_drive=90, fair=True)
    p.stints = [[0, 39, -1.0], [0, 39, -1.0], [0, 0, -1.0]]
    w = sp.compute(p).warnings
    assert "Mantas Kazlauskas: 0 laps, fair share is 13" in w
    assert "Mantas Kazlauskas: 0 min, minimum is 1 h 10 min" in w
    assert any(x.startswith("Jonas Petraitis: 2 h 47 min, maximum") for x in w)
    # vairuotojų ir stintų tvarka
    p = _plan(drivers=["A a", "B b", "C c"])
    sp.fill(p)
    sp.move_driver(p, 0, 1)
    assert sp.compute(p).rows[0].name == "B b"
    sp.remove_driver(p, 0)
    assert p.drivers == ["A a", "C c"] and all(s[0] < 2 for s in p.stints)
    sp.move_stint(p, 0, 1)
    sp.move_stint(p, 0, -1)
    sp.move_driver(p, 5, 1)
    sp.remove_driver(p, 9)


def test_plan_zero_and_missing_inputs():
    p = sp.Plan()
    assert p.empty and not sp.fill(p) and sp.compute(p).rows == []
    assert sp.needs(p) == ["race length", "lap time", "fuel per lap", "tank size", "drivers"]
    p = _plan(lap_s=None, fpl=None, tank=0, length_laps=0)
    p.stints = [[0, 0, -1.0], [1, 20, -1.0], [7, 5, 3.0]]
    assert sp.compute(p).rows == []  # pirmas stintas be ilgio
    p.stints[0][1] = 10
    r = sp.compute(p)
    assert [x.laps for x in r.rows] == [10, 20, 5] and r.end_t == 120 and r.rows[2].name == "?"
    assert sp.live(p, sp.StintLog(), sp.Now(0.0, 0)).index == 0
    assert sp.live(sp.Plan(), sp.StintLog(), sp.Now(0.0, 0)).index == -1
    p = _plan(mode="time", length_s=86400, lap_s=5, stint_laps=1, stint_by="laps")
    assert sp.fill(p) and len(p.stints) == sp.MAX_STINTS  # riba
    assert sp.compute(p).missing_laps <= sp.MAX_LAPS
    assert sp.clean_plan({"stints": [[0, 1]] * 5 + [[0, 3, None]] + ["x"], "drivers": [None, "A"]}).stints == \
        [[0, 3, -1.0]]


def test_plan_round_trip_and_versions():
    p = sp.demo_plan()
    p.ver, p.uid = 3, "aa"
    q = sp.clean_plan(json.loads(json.dumps(p.to_dict())))
    assert q.to_dict() == p.to_dict() and not q.newer_than(p)
    q.uid = "ab"
    assert q.newer_than(p) and not p.newer_than(q)  # vienu metu pakeitė du: visi pasirenka tą patį


def test_names():
    assert sp.same_name("Jonas", "Jonas Petraitis2") and sp.same_name("J. Žukauskas", "Jonas Zukauskas")
    assert not sp.same_name("Jonas P", "Mantas P") and not sp.same_name("", "Jonas") and not sp.same_name("123", "4")
    assert sp.find_driver(["Jonas", "Jonas Kazlas"], "Jonas Kazlas") == 1
    assert sp.find_driver(["A", "B"], "") == -1
    assert sp.clean_text("a\u200b\tb\r\n  c\u2028d") == "a b c d"


def test_stint_log():
    lg = sp.StintLog()
    assert lg.feed("k", 5, 0, "Jonas", False, None)
    for lap in range(1, 20):
        assert not lg.feed("k", lap * 100, lap, "Jonas", False, None)
    lg.feed("k", 2000, 20, "Jonas", True, None)
    assert not lg.feed("k", 2030, 20, "Jonas", False, 0.0)  # pravažiavimas per boksus (bauda)
    lg.feed("k", 3000, 30, "Jonas", True, None)
    lg.feed("k", 3040, 30, "Jonas", True, None)
    assert lg.feed("k", 3060, 30, "Jonas", False, 40.0)
    assert lg.feed("k", 3065, 30, "Mantas", False, 40.0)  # iRacing vardą parodė vėliau
    assert [(a.name, a.start_lap, a.end_lap) for a in lg.items] == [("Jonas", 0, 30), ("Mantas", 30, None)]
    assert lg.whole and lg.items[0].end_t == 3000
    other = sp.StintLog()
    other.load(json.loads(json.dumps(lg.to_dict())))
    assert other.items == lg.items and other.key == "k"
    assert other.feed("k2", 1, 0, "Tomas", False, None) and len(other.items) == 1  # kitos lenktynės
    for junk in (None, {}, {"key": 1, "items": []}, {"key": "a", "items": [[1]]},
                 {"key": "a", "items": [["x", None, 1, 2, 3]]}, {"key": "a", "items": "x"}):
        n = sp.StintLog()
        n.load(junk)
        assert n.items == []


def _log(*items):
    lg = sp.StintLog()
    lg.key = "k"
    lg.items = [sp.Actual(*i) for i in items]
    return lg


def test_live_replan():
    p = _plan()
    sp.fill(p)  # 39 / 39 / 22
    lg = _log(("Jonas Petraitis", 0, 0.0))
    # kuro užtenka 2 ratais ilgiau nei plane
    lv = sp.live(p, lg, sp.Now(3000.0, 30, 0.0, "Jonas Petraitis", False, 11.5 * 2.5 + 0.01, 2.5))
    assert (lv.index, lv.swap_laps, lv.diff_laps, lv.next_name) == (0, 11, 2, "Mantas Kazlauskas")
    assert lv.swap_s == pytest.approx(1100) and lv.result.rows[1].start_lap == 41
    assert lv.result.rows[1].state == "next" and lv.result.end_lap == 100 and lv.result.warnings == []
    # sustojo 9 ratais anksčiau: likusiems dviem stintams per daug - reikia dar vieno
    lg = _log(("Jonas Petraitis", 0, 0.0, 10, 1000.0), ("Mantas Kazlauskas", 10, 1060.0))
    lv = sp.live(p, lg, sp.Now(1160.0, 11, 0.0, "Mantas Kazlauskas", False, 38.6 * 2.5, 2.5))
    assert lv.index == 1 and lv.result.rows[0].state == "done" and lv.result.rows[0].laps == 10
    assert lv.result.missing_laps == 12 and lv.result.more_stops == 1
    assert lv.result.warnings[0] == "Plan ends 12 laps early. Add 1 more stint"
    # ranka įrašytas trumpesnis stintas laikomas, bet ne ilgiau nei leidžia kuras
    p.stints[0][1] = 20
    lg = _log(("Jonas Petraitis", 0, 0.0))
    assert sp.live(p, lg, sp.Now(1000.0, 10, 0.5, "Jonas Petraitis", False, 90.0, 2.5)).swap_laps == 10
    lv = sp.live(p, lg, sp.Now(1050.0, 10, 0.5, "Jonas Petraitis", False, 10.0, 2.5))
    assert lv.swap_laps == 4 and lv.diff_laps == -6 and lv.swap_s == pytest.approx(350)
    # pražiopsojo keitimą
    lv = sp.live(p, lg, sp.Now(2200.0, 22, 0.0, "Jonas Petraitis", False, 60.0, 2.5))
    assert lv.swap_laps == 1 and lv.diff_laps == 3
    assert sp.live(p, lg, sp.Now(2000.0, 20, 0.02, "Jonas Petraitis", True, 60.0, 2.5)).in_pit


def test_live_last_stint_and_late_start():
    p = _plan()
    sp.fill(p)
    lg = _log(("Jonas Petraitis", 0, 0.0, 39, 3900.0), ("Mantas Kazlauskas", 39, 3960.0, 78, 7860.0),
              ("Jonas Petraitis", 78, 7920.0))
    lv = sp.live(p, lg, sp.Now(9000.0, 88, 0.8, "Jonas Petraitis", False, 40.0, 2.5))
    assert lv.swap_laps is None and lv.next_name == "" and lv.result.end_lap == 100 and lv.result.warnings == []
    # programa paleista 50-ame rate: stintas pagal ratą
    lg = _log(("Mantas Kazlauskas", 50, 5100.0))
    lv = sp.live(p, lg, sp.Now(5200.0, 51, 0.0, "Mantas Kazlauskas", False, None, None))
    assert lv.index == 1 and lv.result.rows[1].start_lap == 39 and lv.swap_laps == 27
    # vairuoja kas nors, ko plane nėra
    lv = sp.live(p, _log(("Svečias", 0, 0.0)), sp.Now(100.0, 1, 0.0, "Svečias"))
    assert lv.result.rows[0].name == "Svečias"
    # daugiau sustojimų nei plane
    many = _log(*[("Jonas Petraitis", i, i * 100.0, i + 1, i * 100.0 + 50) for i in range(6)],
                ("Jonas Petraitis", 6, 700.0))
    assert sp.live(p, many, sp.Now(800.0, 7, 0.0, "Jonas Petraitis", False, 50.0, 2.5)).index == 2


def test_live_fuzz():
    rnd = random.Random(3)
    for _ in range(1500):
        p = _plan(mode=rnd.choice(["time", "laps"]), length_s=rnd.choice([0, 60, 7200, 86400]),
                  length_laps=rnd.choice([0, 1, 50, 900]), lap_s=rnd.choice([0, 5.0, 95.5, 500.0]),
                  fpl=rnd.choice([0, 0.5, 3.3]), tank=rnd.choice([0, 1.0, 60.0]), stint_by=rnd.choice(list(sp.BY)),
                  stint_laps=rnd.choice([0, 1, 30]), stint_min=rnd.choice([0, 1, 60]), fair=True,
                  drivers=["A", "B", "C"][:rnd.randrange(4)])
        sp.fill(p)
        for s in p.stints:
            if rnd.random() < 0.2:
                s[1] = rnd.randrange(60)
        lg, t, lap = sp.StintLog(), 0.0, rnd.choice([0, 0, 12])
        for _ in range(rnd.randrange(1, 8)):
            lg.feed("k", t, lap, rnd.choice("ABD"), rnd.random() < 0.4, rnd.choice([None, 0.0, 30.0]))
            t, lap = t + rnd.random() * 900, lap + rnd.randrange(12)
        lv = sp.live(p, lg, sp.Now(t, lap, rnd.random(), rnd.choice(["A", "", "Q"]), rnd.random() < 0.2,
                                   rnd.choice([None, 0.0, 20.0]), rnd.choice([None, 0.0, 2.0])))
        assert all(math.isfinite(r.end_t) and r.laps >= 0 for r in lv.result.rows)
        assert lv.swap_laps is None or lv.swap_laps >= 0


# ====================================================================== programa: valdikliai ir puslapis
@pytest.fixture()
def oapp(make_app, monkeypatch):
    from lth_overlays import team
    monkeypatch.setattr(tl, "BROKERS", ())  # testai į tinklą neina
    monkeypatch.setattr(team, "BROKERS", ())
    return make_app(onboarded=True)


def _engine(oapp, state=4, session="race", remain=None, on_track=True, me_idx=None):
    """Trumpa sintetinė lenktynė variklyje - be gijų."""
    from lth_timing.engine import TimingEngine
    from lth_timing.sim import SimRace
    sim = SimRace(n_cars=6, events=False, record=False, dt=1 / 20)
    sim.model.subsession_id = 555
    sim.model.fuel_max_l = 80.0
    eng = TimingEngine()
    eng.set_session(sim.model)
    for _ in range(20 * 230):
        f = sim.step()
        f.values["IsOnTrack"] = on_track
        eng.update(f)
    oapp.engine.timing, oapp.engine.connected = eng, True
    snap = oapp.engine.latest = eng.snapshot()
    return sim, eng, snap


def _member(name="Mantas Kazlauskas", **kw):
    d = {"sub": 555, "car_idx": 3, "car": dict(CAR), "same": True, "car_age": 1.0}
    d.update(kw)
    return tl.Member(name, d.pop("age", 1.0), **d)


def test_hub_sends_only_when_joined_and_driving(oapp):
    hub = oapp.team
    sim, eng, snap = _engine(oapp)
    hub.tick(snap)
    assert not hub.link.on and hub.link._links == [] and hub.driving
    assert not any(t.name == "lth-team" for t in threading.enumerate())
    code = hub.create()
    hub.tick(snap)
    m = hub.link._mine
    assert hub.link.on and (m.sub, m.car_idx) == (555, sim.me)
    assert m.car["fuel"] == pytest.approx(snap.player.fuel_l, abs=0.01)
    assert tl.clean_car(json.loads(json.dumps(m.car, allow_nan=False))) is not None
    snap.on_track = False
    hub.tick(snap)
    assert hub.link._mine.car is None
    snap.on_track = True
    oapp.live = False  # demo režimas: išgalvotų duomenų komandai nesiunčiam
    hub.tick(snap)
    assert hub.link._mine.car is None and hub.link._mine.sub == 0
    hub.set_on(False)
    assert not hub.link.on and hub.code == code
    with pytest.raises(ValueError):
        hub.join("LTH-0000")
    hub.leave()
    assert hub.code == "" and oapp.config.data["team"]["code"] == ""


def test_hub_plan_versions_and_join(oapp):
    hub = oapp.team
    hub.edit_plan(sp.demo_plan())
    assert hub.plan.ver == 1 and hub.plan.uid and oapp.config.data["team"]["plan"]["ver"] == 1
    hub.join(tl.new_code())
    assert hub.plan.ver == 0 and hub.plan.stints  # savo planas lieka, bet komandos plano neperrašo
    remote = sp.demo_plan()
    remote.ver, remote.uid, remote.drivers = 1, "zz", ["Tomas"]
    hub.link._plan = remote
    from lth_timing.engine import Snapshot
    hub.tick(Snapshot())
    assert hub.plan.drivers == ["Tomas"]
    from lth_overlays.team import TeamHub
    again = TeamHub(oapp)  # perkrovus programą
    assert again.plan.to_dict() == remote.to_dict()
    # sugadinti nustatymai
    for bad in (5, {"code": 7, "plan": [], "log": "x", "own": None, "on": "yes"}, {"code": "LTH-XXXX", "on": True}):
        oapp.config.data["team"] = bad
        hub.tick(Snapshot())
        assert not hub.link.on and hub._err is None and hub.plan.empty
    # savo brokeris be adreso: į viešus nesiunčiam
    oapp.config.data["team"] = {"code": tl.new_code(), "on": True, "own": {"on": True, "host": ""}}
    hub.tick(Snapshot())
    assert not hub.link.on


def test_hub_live_plan_from_race(oapp):
    hub = oapp.team
    sim, eng, snap = _engine(oapp)
    assert hub.race_data(snap)["tank"] == 80.0
    hub.tick(snap)
    need = hub.fill_plan(snap)
    assert need == ["race length"]  # sintetinė sesija trukmės neturi
    sim.model.sessions[0].time_s = 2400.0
    assert hub.race_data(snap)["length_s"] == 2400
    assert hub.fill_plan(snap) == [] and hub.plan.stints and hub.plan.drivers
    hub.tick(snap)
    assert hub.now.t == pytest.approx(2400 - snap.time_remain)
    assert hub.now.lap == next(r.laps for r in snap.cars if r.idx == sim.me) >= 1
    lv = hub.live()
    assert lv is hub.live() and lv.index == 0 and lv.result.rows[0].state == "now"
    assert oapp.config.data["team"]["log"]["key"] == f"555:0:{sim.me}"
    snap.session_type = "practice"
    hub.tick(snap)
    assert hub.now is None and hub.live() is None


def test_session_yaml_fields():
    from lth_timing.sessioninfo import build_model, parse_yaml
    m = build_model(parse_yaml("""
WeekendInfo:
 SubSessionID: 42
DriverInfo:
 DriverCarIdx: 1
 DriverUserID: 9001
 Drivers:
 - CarIdx: 1
   UserName: Mantas K
   UserID: 9002
SessionInfo:
 Sessions:
 - SessionNum: 0
   SessionType: Race
   SessionLaps: unlimited
   SessionTime: 21600.0000 sec
 - SessionNum: 1
   SessionType: Race
   SessionLaps: 30
   SessionTime: unlimited
"""))
    assert m.driver_user_id == 9001 and [s.time_s for s in m.sessions.values()] == [21600.0, 0.0]


def _render(w, snap):
    w.push(snap, force=True)
    w.resize(w.target_width(), w.final_height())
    pm = w.grab()
    assert not pm.isNull()
    return pm


@pytest.mark.parametrize("scale", [0.5, 1.0, 1.5, 3.0])
def test_widgets_render(oapp, scale):
    from lth_overlays.registry import BY_NAME
    from lth_timing.engine import Snapshot
    long = "Žygimantas Konstantinavičius-Lap"
    states = [tl.TeamState(), tl.TeamState(True, 0, "No connection, retrying"), tl.TeamState(True, 2, "Connected"),
              tl.TeamState(True, 2, "Connected", [_member()]),
              tl.TeamState(True, 1, "Connected", [_member(long, car=dict(CAR, pit=True), car_age=33.0)]),
              tl.TeamState(True, 1, "Connected", [_member(long, same=False, track="Nürburgring Combined")]),
              tl.TeamState(True, 1, "Connected", [_member(car=None), _member("Tomas", car=None)]),
              tl.TeamState(True, 1, "Connected", [_member(car={**{k: None for k in CAR}, "fuel": 5.0, "pit": False})])]
    plans = [sp.Plan(), sp.demo_plan()]
    for name in ("team_fuel", "stint_plan"):
        c = oapp.config.widget(name)
        c["scale"] = scale
        for width in (120, 300, 600):
            c["width"] = width
            w = BY_NAME[name].load()(oapp)
            for st in states if name == "team_fuel" else plans:
                if name == "team_fuel":
                    oapp.team.state = st
                else:
                    oapp.team.plan = st
                w._key = object()
                _render(w, Snapshot())
            w.preview_mode = True
            _render(w, Snapshot())
            assert w._view is not None
            w.close()


def test_team_fuel_content(oapp):
    from lth_overlays.registry import BY_NAME
    from lth_timing.engine import Snapshot
    w = BY_NAME["team_fuel"].load()(oapp)
    hub, snap = oapp.team, Snapshot()

    def view(st):
        hub.state = st
        w.push(snap, force=True)
        return w._view
    on = {"on": True, "online": 1, "status": "Connected"}
    assert view(tl.TeamState())[1] == "Team link is off"
    assert view(tl.TeamState(**on))[1] == "No teammates online"
    name, note, right, dim, fuel, pit = view(tl.TeamState(**on, members=[_member()]))
    assert (name, note, right, dim, pit) == ("Mantas Kazlauskas", "", "live", False, False)
    rows = dict((r[0], r[1]) for r in fuel[2])
    assert fuel[0] == "43.2 l" and rows["Laps of fuel"] == "13.8" and rows["Add at stop"] == "+89.4 l"
    assert "Pit menu" not in rows and rows["Stint"] == "38 min   (21 laps)"
    assert view(tl.TeamState(**on, members=[_member(car_age=8.4)]))[2] == "8 s ago"
    assert view(tl.TeamState(**on, members=[_member(car_age=21.0)]))[3] is True
    v = view(tl.TeamState(**on, members=[_member(same=False, track="Spa")]))
    assert v[1] == "Other session: Spa" and v[4] is None  # kitų lenktynių kuro nerodom
    assert view(tl.TeamState(**on, members=[_member(car=None)]))[:2] == ("Mantas Kazlauskas", "Not in car")
    # vairuoju pats
    _, _, live = _engine(oapp)
    hub.tick(live)
    hub.state = tl.TeamState(**on, members=[_member("Tomas", car=None)])
    w.push(live, force=True)
    assert w._view[2] == "1 online" and w._view[4][0] == f"{live.player.fuel_l:.1f} l"
    k = w._key
    w.push(live)
    assert w._key == k  # tie patys duomenys - neperpiešiama
    w.close()


def test_fuel_widget_shows_teammate(oapp):
    from lth_overlays.registry import BY_NAME
    _, _, snap = _engine(oapp, on_track=False)
    hub = oapp.team
    hub.tick(snap)
    hub.state = tl.TeamState(True, 1, "Connected", [_member()])
    w = BY_NAME["fuel"].load()(oapp)
    w.push(snap, force=True)
    assert w._who == "" and w._view[0] == f"{snap.player.fuel_l:.1f} l"  # numatytai - kaip buvo
    oapp.config.widget("fuel")["teammate"] = True
    _render(w, snap)
    assert w._who == "Mantas Kazlauskas" and w._view[0] == "43.2 l"
    hub.state.members[0].car_age = 60.0
    w.push(snap, force=True)
    assert w._who == ""
    w.close()


def test_countdown_text():
    from lth_overlays.widgets.team import countdown
    f = sp.Live(sp.Result(), 0, 6, 750.0, next_name="B")
    assert countdown(f)[0] == "Swap in 12:30 / 6 laps"
    f.same_driver = True
    assert countdown(f)[0] == "Stop in 12:30 / 6 laps"
    f.swap_s = None
    assert countdown(f)[0] == "Stop in 6 laps"
    f.swap_laps = 1
    assert countdown(f)[0] == "Stop this lap"
    f.swap_laps = None
    assert countdown(f)[0] == "To the finish"


def test_page_parsers():
    from lth_overlays.control import team_page as T
    assert [T.parse_hours(x) for x in ("6", "2:40", "1.5h", "40 min", "x", "")] == [21600, 9600, 5400, 2400, None, None]
    assert [T.parse_minutes(x) for x in ("58", "1:05", "2,5", "a")] == [3480, 3900, 150, None]
    assert [T.parse_lap(x) for x in ("1:47.4", "107,4", "1:2:3", "")] == [pytest.approx(107.4), 107.4, None, None]
    now = time.mktime((2026, 12, 26, 23, 0, 0, 0, 0, -1))
    assert T.parse_clock("19:00", now) == int(now - 4 * 3600) and T.parse_clock("01:30", now) == int(now + 9000)
    assert T.parse_clock("25:00", now) is None and T.fmt_num(100.0, 0) == "100" and T.fmt_num(2.50, 2) == "2.5"


def test_team_page(oapp, qapp, monkeypatch):
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QMessageBox
    oapp.open_control_center("team")
    cc, hub = oapp.control, oapp.team
    pg = cc._pages["team"]
    pg.e_join.setText("LTH-1111")
    pg.b_join.click()
    assert pg.join_err.text() and not hub.link.on
    pg.b_create.click()
    assert hub.code and hub.link.on and QGuiApplication.clipboard().text() == hub.code
    assert hub.code not in pg.l_code.text()  # kodas paslėptas (transliacija)
    pg.b_show.click()
    assert pg.l_code.text() == hub.code
    # planas ranka
    pg.b_driver.click()
    pg.b_driver.click()
    assert len(hub.plan.drivers) == 2 and pg.b_make.isEnabled() is False

    def typed(e, text):
        e.setText(text)
        e.setModified(True)
        e._finish()
    typed(pg.e_len, "6:00")
    typed(pg.e_lap, "1:40")
    pg.n_fpl.setValue(2.5)
    pg.n_tank.setValue(100)
    pg.b_make.click()
    assert (hub.plan.length_s, hub.plan.lap_s) == (21600, 100.0) and len(hub.plan.stints) == 6
    ver = hub.plan.ver
    pg.reload()
    assert hub.plan.ver == ver  # rodymas pats plano nekeičia
    typed(pg._rows[1].laps, "20")
    assert hub.plan.stints[1][1] == 20 and pg._rows[1].range.text() == "40 - 59"
    typed(pg._rows[1].time, "50")
    assert hub.plan.stints[1][1] == 30
    typed(pg._rows[1].laps, "")
    typed(pg._rows[2].fuel, "77,5")
    pg._rows[0].driver.setCurrentIndex(1)
    assert hub.plan.stints[0][0] == 1 and hub.plan.stints[1][1] == 0 and hub.plan.stints[2][2] == 77.5
    pg._rows[5].rm.click()
    assert len(hub.plan.stints) == 5 and pg._rows[5].n.isHidden() and "early" in pg.l_warn.text()
    typed(pg.e_lap, "abc")
    assert hub.plan.lap_s == 100.0 and pg.e_lap.text() == "1:40.0"
    # pakeitė komandos draugas
    remote = hub.plan.copy()
    remote.ver, remote.uid, remote.by, remote.length_s = hub.plan.ver + 1, "zz", "Mantas", 3600
    hub.link._plan = remote
    hub.tick(oapp.engine.latest)
    pg.tick(oapp.engine.latest)
    assert pg.e_len.text() == "1:00" and pg.l_by.text() == "Last change: Mantas"
    qapp.processEvents()
    assert not cc.grab().isNull()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    pg.b_clear.click()
    assert hub.plan.empty and hub.plan.ver > remote.ver
    pg.b_leave.click()
    assert not hub.link.on and pg.stack.currentIndex() == 0
    cc.hide()


def test_goodbye_is_not_cut_off_by_unread_data():
    """Uždarius ryšį su neperskaitytais duomenimis siunčiamas RST, ir Windows išmeta paskutinę žinutę."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    got, end = bytearray(), []

    def serve():
        c, _ = srv.accept()
        head = b""
        while b"\r\n\r\n" not in head:
            head += c.recv(4096)
        key = head.decode("latin-1").split("Sec-WebSocket-Key: ")[1].split("\r\n")[0]
        c.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Accept: {wsclient.accept_key(key)}\r\n\r\n").encode())
        c.sendall(wsclient.encode_frame(wsclient.OP_BINARY, b"x" * 20000, mask=False))  # klientas to neskaito
        time.sleep(0.3)
        try:
            while data := c.recv(65536):
                got.extend(data)
            end.append("closed")
        except OSError as e:
            end.append(repr(e))
        c.close()
    th = threading.Thread(target=serve, daemon=True)
    th.start()
    ws = wsclient.connect(f"ws://127.0.0.1:{srv.getsockname()[1]}/mqtt", timeout=5)
    time.sleep(0.1)
    ws.send_binary(b"bye")
    t0 = time.monotonic()
    ws.close(linger=2.0)
    assert time.monotonic() - t0 < 1.5  # serveris užsidarė - daugiau nelaukiam
    th.join(5)
    srv.close()
    assert end == ["closed"] and wsclient.parse_frame(got)[2] == b"bye"
