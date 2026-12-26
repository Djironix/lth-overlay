"""Phone view: kodas, ribos, tik savi maršrutai, kadrai tik kai reikia, sustojimas, QR teisingumas."""
import hashlib
import http.client
import json
import os
import socket
import struct
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

from lth_overlays import lan, phone, qr

# sugeneruota kita biblioteka (python-qrcode): M lygis, „LTH Overlays“, 1 versija, 2 kaukė
QR_V1 = """
#######....#..#######
#.....#....##.#.....#
#.###.#.#.##..#.###.#
#.###.#.###...#.###.#
#.###.#.#..##.#.###.#
#.....#.#.#.#.#.....#
#######.#.#.#.#######
........#####........
#.#####..##.#.#####..
##.#...#....#...####.
.###.#####.#..#...##.
######.#.....#...##..
#.....#.##.#..#...###
........###.#####....
#######...#.#.....##.
#.....#.####.#.##.#..
#.###.#.#.#.#.#....##
#.###.#.##.#....#.#..
#.###.#.#..###....#..
#.....#..#####..###..
#######.#....##.#.##."""
# versija -> sha256(matrica) pradžia, kaukė = versija % 8 (python-qrcode)
QR_SHA = {
    1: "ef79f6ab6388080e19b905d375acbda2",
    2: "58d7d5085351f5c2952e97ecaee5c13d",
    3: "93eff33ba4cfca0587e8a5226758bd32",
    4: "1c00953c2ead279b2ae920c417baa274",
    5: "4f91e532cb5a5a2649e1e0f385971a81",
    6: "fb3835d9bf412839e0be64a206d49059",
    7: "c86b1b78dbc8c46d555a6b1b3c71cf04",
    8: "daea9c6e6caad29f076445b21b1b716b",
    9: "5c1317a2a3e6da9e39f4d1a1ffb8352b",
    10: "a3efb78d7349d993fa06a3b2297860aa",
}


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def oapp(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(lan, "adapters", lambda: [lan.Adapter("192.168.1.52", "Wi-Fi", False, True)])
    from PySide6.QtCore import QRect
    from lth_overlays.app import OverlayApp
    from lth_overlays.config import Config
    from lth_overlays.sources import DemoSource
    cfg = Config(str(tmp_path / "config.json"))
    cfg.data["onboarding_done"] = True
    app = OverlayApp(qapp, DemoSource, cfg, virtual_screen=QRect(0, 0, 1920, 1080))
    yield app
    app.phone.stop(wait_s=2.0)
    app.obs.stop()
    app.stream.stop()
    for w in app.widgets.values():
        w.close()
    if app.control is not None:
        app.control.deleteLater()


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _until(qapp, cond, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    return False


@pytest.fixture()
def ph(oapp, qapp):
    """Įjungtas Phone view (laisvas prievadas)."""
    p = oapp.phone
    p.cfg.update(enabled=True, port=_free_port(), widgets=["relative", "fuel"])
    p.apply()
    assert _until(qapp, p.running)
    return p


def _get(ph, path="/", key=None, host=None, method="GET", headers=None, conn=None):
    c = conn or http.client.HTTPConnection("127.0.0.1", ph._run.port, timeout=8)
    h = dict(headers or {})
    if key is not None:
        h["X-LTH-Key"] = key
    if host is not None:
        h["Host"] = host
    try:
        c.request(method, path, headers=h)
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    finally:
        if conn is None:
            c.close()


def _bg(qapp, fn, timeout=10.0):
    """fn kitoje gijoje, kol UI gija apdoroja įvykius (kadrai piešiami joje)."""
    out = {}

    def run():
        try:
            out["v"] = fn()
        except Exception as e:  # noqa: BLE001
            out["e"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    assert _until(qapp, lambda: not t.is_alive(), timeout)
    if "e" in out:
        raise out["e"]
    return out["v"]


def _unpack(body):
    n = struct.unpack(">I", body[:4])[0]
    info, at, blobs = json.loads(body[4:4 + n].decode("utf-8")), 4 + n, []
    for f in info["f"]:
        for x, y, size in f["p"]:
            blobs.append((f["n"], x, y, body[at:at + size]))
            at += size
    assert at == len(body)
    return info, blobs


def _live(oapp):
    """Lyg iRacing prijungtas: momentinė būsena, kurią testas keičia pats."""
    import copy
    snap = copy.copy(oapp.preview_snapshot(wait=True))
    snap.connected = True
    oapp.engine.latest = snap
    return snap


# ---------------------------------------------------------------- kodas
def test_off_by_default_and_remembered(oapp):
    assert oapp.phone.cfg["enabled"] is False and not oapp.phone.running()
    oapp.phone.apply()
    assert oapp.phone._run is None and oapp.phone.frames.active_names() == set()


def test_code_is_in_the_fragment_and_random(ph):
    url = ph.url()
    base, key = url.split("#k=")
    assert base == f"http://192.168.1.52:{ph._run.port}/" and len(key) >= 22  # 128 bitai base64
    assert "?" not in url and key == ph.cfg["key"]


def test_only_the_right_code_opens_frames(ph):
    assert _get(ph, "/frames")[0] == 401
    assert _get(ph, "/frames", key="x" * 22)[0] == 401
    assert _get(ph, "/frames?k=" + ph.cfg["key"])[0] == 401  # adrese (žurnaluose) kodas negalioja
    st, h, body = _get(ph, "/frames", key=ph.cfg["key"])
    info, _ = _unpack(body)
    assert st == 200 and info["w"] == [["relative", "Relative"], ["fuel", "Fuel"]] and info["on"] is False
    assert "set-cookie" not in h and ph.devices() == 1


def test_page_holds_no_secret_and_strict_headers(ph):
    st, h, body = _get(ph, "/")
    assert st == 200 and ph.cfg["key"].encode() not in body and len(body) < 20_000
    csp = h["content-security-policy"]
    assert "default-src 'none'" in csp and "unsafe" not in csp and "frame-ancestors 'none'" in csp
    assert h["cache-control"] == "no-store" and h["x-content-type-options"] == "nosniff"
    assert h["referrer-policy"] == "no-referrer" and h["cross-origin-resource-policy"] == "same-origin"
    assert "access-control-allow-origin" not in h and "python" not in h["server"].lower()


def test_new_code_disconnects_a_waiting_phone(ph, qapp):
    key = ph.cfg["key"]
    ver = _unpack(_get(ph, "/frames", key=key)[2])[0]["v"]
    got = {}

    def wait():
        got["st"] = _get(ph, "/frames?v=" + ver, key=key)[0]
    t = threading.Thread(target=wait, daemon=True)
    t.start()
    time.sleep(0.2)
    t0 = time.monotonic()
    ph.new_code()
    t.join(3)
    assert got["st"] == 401 and time.monotonic() - t0 < 1.0
    assert _get(ph, "/frames", key=key)[0] == 401 and _get(ph, "/frames", key=ph.cfg["key"])[0] == 200


def test_wrong_codes_are_rate_limited(ph, monkeypatch):
    codes = [_get(ph, "/frames", key=f"{i:022d}")[0] for i in range(phone.WRONG_MAX + 2)]
    assert codes == [401] * phone.WRONG_MAX + [429] * 2
    assert _get(ph, "/frames", key=ph.cfg["key"])[0] == 429
    assert ph.check("192.168.1.9", ph.cfg["key"]) == 200  # kiti įrenginiai neblokuojami
    now = time.monotonic()
    monkeypatch.setattr(phone.time, "monotonic", lambda: now + phone.WRONG_S + 1)
    assert ph.check("127.0.0.1", ph.cfg["key"]) == 200
    for i in range(400):
        ph.check(f"10.0.{i // 250}.{i % 250}", "bad")
    assert len(ph._wrong) <= 256


# ---------------------------------------------------------------- kas gali jungtis
def test_only_private_addresses():
    for ip in ("192.168.1.7", "10.1.2.3", "172.16.0.1", "172.31.9.9", "100.64.0.1", "100.127.1.1", "169.254.1.1", "127.0.0.1",
               "::1", "fe80::1%4", "fd00::5", "::ffff:192.168.0.4"):
        assert lan.is_private(ip), ip
    for ip in ("8.8.8.8", "172.32.0.1", "100.128.0.1", "192.169.0.1", "2001:db8::1", "::ffff:8.8.8.8", "", "x"):
        assert not lan.is_private(ip), ip


def test_foreign_client_and_other_adapter_are_dropped(ph):
    class Conn:
        def __init__(self, ip):
            self.ip = ip

        def getsockname(self):
            return (self.ip, 1)
    ok = ph._run.httpd.verify_request
    assert ok(Conn("192.168.1.52"), ("192.168.1.7", 5))
    assert not ok(Conn("192.168.1.52"), ("8.8.8.8", 5))
    assert not ok(Conn("172.20.0.1"), ("172.20.0.9", 5))  # ne tas adapteris, kurį matė žmogus


def test_host_header(ph):
    assert _get(ph, "/", host="evil.example")[0] == 403
    assert _get(ph, "/", host=f"127.0.0.1.evil.example:{ph._run.port}")[0] == 403
    assert _get(ph, "/frames", key=ph.cfg["key"], host="evil.example")[0] == 403
    assert _get(ph, "/", host="192.168.1.52:8398")[0] == 200
    assert _get(ph, "/", host="[fe80::1]:8398")[0] == 200
    assert _get(ph, "/", host=socket.gethostname() + ":8398")[0] == 200


def test_only_known_routes_and_get(ph):
    key = ph.cfg["key"]
    for path in ("/stream/state.json", "/stream/studio", "/w/relative", "/f/relative.png", "/layout.json", "/index.html",
                 "/../config.json", "/%2e%2e/config.json", "/frames/", "/?k=1/.."):
        st = _get(ph, path, key=key)[0]
        assert st == (200 if path.startswith("/?") else 404), path
    for m in ("POST", "PUT", "DELETE", "OPTIONS", "HEAD", "TRACE"):
        assert _get(ph, "/", key=key, method=m)[0] == 501
    assert _get(ph, "/frames?w=" + "a" * 5000, key=key)[0] == 414
    assert _get(ph, "/", headers={"Content-Length": "5"})[0] == 400
    st, h, body = _get(ph, "/icon.png")
    assert st == 200 and body.startswith(b"\x89PNG")


def test_bad_queries_are_harmless(ph, qapp):
    key = ph.cfg["key"]
    for w in ("relative", "relative,1,2", "relative,a,b,c,d", "nope,0,300,0,1", "standings,0,300,0,1", ";;;,,,", "relative,-1,300,0,1"):
        info, _ = _unpack(_get(ph, "/frames?w=" + w, key=key)[2])
        assert info["f"] == []
    assert not ph.frames._wanted and not ph.frames._inst  # nepasirinkti valdikliai nepiešiami


def test_obs_server_stays_local(oapp, ph):
    oapp.obs.cfg.update(enabled=True, port=_free_port())
    oapp.obs.apply()
    assert oapp.obs._httpd.server_address[0] == "127.0.0.1"


# ---------------------------------------------------------------- ryšių ribos
def test_connection_cap_and_silent_ones_give_way(ph):
    held = [socket.create_connection(("127.0.0.1", ph._run.port), timeout=5) for _ in range(phone.MAX_CONNS + 10)]
    try:
        time.sleep(0.2)
        assert ph._run.httpd.count() <= phone.MAX_CONNS_IP
        assert _get(ph, "/")[0] == 200  # tylintys ryšiai vietos neužima
    finally:
        for s in held:
            s.close()


def test_silent_connection_is_closed(ph, monkeypatch):
    monkeypatch.setattr(phone, "WAIT_S", 0.3)
    with socket.create_connection(("127.0.0.1", ph._run.port), timeout=5) as s:
        s.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nX-Slow")  # antraštės niekada nebaigiamos
        t0 = time.monotonic()
        assert s.recv(100) == b"" and time.monotonic() - t0 < 2.0


def test_connections_do_not_pile_up(ph, qapp):
    before = threading.active_count()
    for _ in range(30):
        _get(ph, "/frames", key=ph.cfg["key"])
    assert _until(qapp, lambda: ph._run.httpd.count() == 0 and threading.active_count() <= before + 1, 3)
    assert len(ph._seen) == 1


# ---------------------------------------------------------------- kadrai
def test_nothing_is_drawn_without_a_phone(oapp, ph, qapp):
    _live(oapp)
    end = time.monotonic() + 0.4
    while time.monotonic() < end:
        qapp.processEvents()
    assert not ph.frames.timer.isActive() and not ph.frames._inst


def test_frames_first_full_then_only_changes(oapp, ph, qapp, monkeypatch):
    import copy
    key = ph.cfg["key"]
    snap = _live(oapp)
    ver = _unpack(_get(ph, "/frames", key=key)[2])[0]["v"]
    get = lambda have, v=ver: _unpack(_bg(qapp, lambda: _get(  # noqa: E731
        ph, f"/frames?v={v}&w=relative,{have},330,0,2", key=key))[2])
    info, blobs = get(0)
    f = info["f"][0]
    assert (f["w"], len(f["p"]), f["p"][0][:2]) == (660, 1, [0, 0]) and blobs[0][3].startswith(b"\x89PNG")
    assert ph.frames.active_names() == {"relative"} and not oapp.obs.active_names()
    from PySide6.QtGui import QImage
    img = QImage.fromData(blobs[0][3])
    assert (img.width(), img.height()) == (f["w"], f["h"])
    # tas pats turinys - užklausa laukia ir nieko nesiunčia, valdiklis neperpiešiamas
    monkeypatch.setattr(phone, "HOLD_S", 0.5)
    drawn = []
    real = phone.Frames._encode
    monkeypatch.setattr(phone.Frames, "_encode", lambda self, i: drawn.append(1) or real(self, i))
    t0 = time.monotonic()
    info, _ = get(f["s"])
    assert info["f"] == [] and "w" not in info and time.monotonic() - t0 > 0.4 and not drawn
    # pasikeitė vienas skaičius - siunčiama tik ta dalis
    snap = copy.copy(snap)
    snap.relative = [copy.copy(r) for r in snap.relative]
    ahead = next(i for i, x in enumerate(snap.relative) if x.is_me) - 1
    snap.relative[ahead].gap += 3.3
    oapp.engine.latest = snap
    info, blobs = get(f["s"])
    g = info["f"][0]
    part = QImage.fromData(blobs[0][3])
    assert g["s"] > f["s"] and part.width() * part.height() < 0.3 * f["w"] * f["h"]
    # kitas programos paleidimas: seni kadrų numeriai negalioja
    info, _ = get(10 ** 9, "00000000.1.1")
    assert info["f"][0]["p"][0][:2] == [0, 0] and info["f"][0]["w"] == 660


def test_drawing_stops_when_the_phone_goes_away(oapp, ph, qapp, monkeypatch):
    from lth_overlays import obs
    _live(oapp)
    monkeypatch.setattr(obs, "IDLE_S", 0.3)
    monkeypatch.setattr(obs, "DROP_S", 0.5)
    ver = _unpack(_get(ph, "/frames", key=ph.cfg["key"])[2])[0]["v"]
    _bg(qapp, lambda: _get(ph, f"/frames?v={ver}&w=relative,0,330,0,1;fuel,0,330,0,1", key=ph.cfg["key"]))
    assert ph.frames.timer.isActive()
    assert _until(qapp, lambda: not ph.frames.timer.isActive(), 4)
    fr = ph.frames
    assert not (fr._inst or fr._frames or fr._tiles or fr._last or fr._wanted) and not fr.active_names()


def test_phone_that_left_is_noticed(ph):
    ver = _unpack(_get(ph, "/frames", key=ph.cfg["key"])[2])[0]["v"]
    with socket.create_connection(("127.0.0.1", ph._run.port), timeout=5) as s:
        s.sendall(f"GET /frames?v={ver} HTTP/1.1\r\nHost: 127.0.0.1\r\nX-LTH-Key: {ph.cfg['key']}\r\n\r\n".encode())
        time.sleep(0.2)
        assert ph._run.httpd.count() == 1
    end = time.monotonic() + 2
    while ph._run.httpd.count() and time.monotonic() < end:
        time.sleep(0.02)
    assert ph._run.httpd.count() == 0


def test_narrow_table_drops_columns_not_text(oapp, ph):
    snap = _live(oapp)
    oapp.config.widget("relative")["scale"] = 1.6
    fr = ph.frames
    fr.frame("relative", False, "3", phone.pack(330))
    fr._tick()
    w = fr._inst[("relative", False, phone.pack(330))]
    assert w.width() == 330 and "license" not in w._all_cols and {"pos", "name", "gap"} <= set(w._all_cols)
    assert oapp.config.widget("relative")["columns"].get("license", True)  # savi nustatymai nepaliesti
    fr.frame("relative", False, "3", phone.pack(900, 150))
    fr._tick()
    wide = fr._inst[("relative", False, phone.pack(900, 150))]
    assert "license" in wide._all_cols and wide.height() == 150
    oapp.config.widget("relative")["columns"] = {"gap": False}
    fr.widget_changed("relative")
    fr._last.clear()
    fr._render("relative", False, snap, phone.pack(900, 150))
    assert "gap" not in wide._all_cols


def test_png_and_tiles():
    rng = np.random.default_rng(1)
    a = (rng.integers(0, 1 << 24, (50, 70), np.uint32) | 0xff000000).astype(np.uint32)
    from PySide6.QtGui import QImage
    img = QImage.fromData(phone.png(a[3:41, 5:66])).convertToFormat(QImage.Format.Format_RGB32)
    got = np.frombuffer(img.constBits(), np.uint32).reshape(img.height(), img.bytesPerLine() // 4)
    assert (got == a[3:41, 5:66]).all()
    t = phone._Tiles(a, 5)
    assert t.rects(0) == [(0, 0, 70, 50)] and t.rects(5) == []
    b = a.copy()
    b[49, 69] ^= 1
    b[0, 0] ^= 1
    t.update(b, 6)
    assert t.rects(5) == [(0, 0, 32, 16), (64, 48, 6, 2)] and t.rects(6) == []
    c = b.copy()
    c[20, 40] ^= 1
    t.update(c, 9)
    canvas = a.copy()  # telefonas, praleidęs 6 kadrą, vis tiek gauna viską
    for x, y, w, h in t.rects(5):
        canvas[y:y + h, x:x + w] = c[y:y + h, x:x + w]
    assert (canvas == c).all()


# ---------------------------------------------------------------- įjungimas, prievadas, adapteriai
def test_stop_is_quick_even_with_a_waiting_phone(ph, qapp):
    ver = _unpack(_get(ph, "/frames", key=ph.cfg["key"])[2])[0]["v"]
    run, port = ph._run, ph._run.port
    t = threading.Thread(target=lambda: _quiet(lambda: _get(ph, "/frames?v=" + ver, key=ph.cfg["key"])), daemon=True)
    t.start()
    time.sleep(0.2)
    t0 = time.monotonic()
    ph.cfg["enabled"] = False
    ph.apply()
    assert time.monotonic() - t0 < 0.3  # UI nelaukia
    run.thread.join(2)
    t.join(2)
    assert not run.thread.is_alive() and not t.is_alive() and time.monotonic() - t0 < 2
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
    ph.cfg["enabled"] = True  # vėl įjungus - tas pats prievadas ir kodas: telefonas prisijungia pats
    ph.apply()
    assert _until(qapp, ph.running) and ph._run.port == port
    assert _get(ph, "/frames", key=ph.cfg["key"])[0] == 200


def _quiet(fn):
    try:
        fn()
    except (OSError, http.client.HTTPException):
        pass


def test_busy_port(oapp, qapp):
    p = oapp.phone
    with socket.socket() as s:
        s.bind(("0.0.0.0", 0))
        s.listen()
        p.cfg.update(enabled=True, port=s.getsockname()[1])
        p.apply()
        assert _until(qapp, p.error) and not p.running() and "busy" in p.error() and p.url() == ""
        p.other_port()
        assert _until(qapp, p.running)
        assert _until(qapp, lambda: p.cfg["port"] == p._run.port) and p.error() == ""


def test_a_failure_here_never_reaches_the_app(oapp, monkeypatch):
    monkeypatch.setattr(phone, "_icon", lambda: 1 / 0)
    oapp.phone.cfg.update(enabled=True, port=_free_port())
    oapp.phone.apply()
    oapp.widget_changed("relative")
    oapp.config.data["phone"] = "broken"
    oapp.phone.apply()
    oapp.config.data["phone"] = {"enabled": True, "port": "x", "fps": None, "widgets": 5, "key": 7, "adapter": []}
    assert oapp.phone.names() == [] and oapp.phone.fps() == 15 and oapp.phone._port() == 0


def test_best_adapter_first():
    A = lan.Adapter
    wsl, wifi = A("172.20.0.1", "vEthernet (WSL)", True), A("192.168.1.5", "Wi-Fi", False, True)
    vpn, tail = A("10.5.0.2", "NordLynx", True, True), A("100.100.1.2", "Tailscale", True)
    lone, web = A("192.168.56.1", "Ethernet 3"), A("85.1.2.3", "Ethernet", False, True)
    assert lan.rank([wsl, tail, vpn, lone, web, wifi], "10.5.0.2") == [wifi, lone, tail]
    assert lan.rank([wsl, vpn], "172.20.0.1") == [wsl, vpn]  # nieko geresnio nėra
    assert all(isinstance(a, A) and lan.is_private(a.ip) for a in lan.adapters())


def test_windows_adapter_list_is_parsed():
    """Tokia pati atminties struktūra, kokią grąžina GetAdaptersAddresses."""
    import ctypes as c
    assert (lan._AdapterAddresses.friendly_name.offset, lan._AdapterAddresses.if_type.offset,
            lan._AdapterAddresses.gateway.offset) == (72, 100, 208)
    sa = lan._SockAddr(2, 0, (c.c_ubyte * 4)(192, 168, 1, 5))
    u = lan._Address(address=lan._SocketAddress(c.pointer(sa), 16))
    a = lan._AdapterAddresses(unicast=c.pointer(u), gateway=c.pointer(u), friendly_name="Wi-Fi", description="Intel",
                              if_type=71, oper_status=1)
    b = lan._AdapterAddresses(unicast=c.pointer(u), friendly_name="vEthernet (WSL)", description="Hyper-V", if_type=6,
                              oper_status=1, next=c.pointer(a))
    off = lan._AdapterAddresses(unicast=c.pointer(u), friendly_name="Off", oper_status=2, next=c.pointer(b))
    assert lan._read_chain(c.pointer(off)) == [lan.Adapter("192.168.1.5", "vEthernet (WSL)", True, False),
                                               lan.Adapter("192.168.1.5", "Wi-Fi", False, True)]


# ---------------------------------------------------------------- programos langas
def test_card(oapp, qapp):
    oapp.open_control_center("general")
    card = oapp.control._pages["general"].phone
    p = oapp.phone
    assert not card.panel.isVisible()
    card.toggle.click()
    assert _until(qapp, lambda: p.running() and p.address())
    card.refresh()
    assert card.panel.isVisible() and not card.qr.isVisible() and p.cfg["key"] not in card.address.text()
    card.b_show.click()
    assert card.qr.isVisible() and card.qr.pixmap().width() > 150
    card.toggles["track_map"].click()
    assert p.cfg["widgets"] == ["relative", "standings", "fuel", "track_map"] and "pit_commands" not in card.toggles
    old = p.cfg["key"]
    card.b_new.click()
    assert p.cfg["key"] != old and card._qr_url == p.url()
    oapp.control.go("overview")
    oapp.control.go("general")
    assert not card.qr.isVisible() and card.qr.pixmap().isNull()
    card.toggle.click()
    assert not p.cfg["enabled"] and p._run is None


# ---------------------------------------------------------------- QR
def _rows(m):
    return "\n".join("".join("#" if v else "." for v in r) for r in m)


def test_qr_matches_another_encoder():
    assert _rows(qr.encode("LTH Overlays", 2)) == QR_V1.strip()
    for v, sha in QR_SHA.items():
        text = ("http://192.168.1.52:8398/#k=" * 9)[:qr.capacity(v) - v % 3]
        m = qr.encode(text, v % 8)
        assert len(m) == 17 + 4 * v and hashlib.sha256(_rows(m).encode()).hexdigest().startswith(sha), v


def test_qr_picks_the_mask_with_the_lowest_penalty():
    text = "http://192.168.1.52:8398/#k=" + "Ab3-_" * 4
    marks = [qr._penalty(qr.encode(text, i)) for i in range(8)]
    assert qr.encode(text) == qr.encode(text, marks.index(min(marks)))
    assert [qr.capacity(v) for v in range(1, 11)] == [14, 26, 42, 62, 84, 106, 122, 152, 180, 213]
    with pytest.raises(ValueError):
        qr.encode("x" * 214)


def test_qr_image_has_a_quiet_zone(qapp):
    img = qr.image("LTH Overlays", 260)
    n = 21 + 8
    k = img.width() // n
    assert img.width() == n * k <= 260
    dark = {(x // k, y // k) for x in range(0, n * k, k) for y in range(0, n * k, k) if img.pixelColor(x, y).lightness() < 128}
    m = qr.encode("LTH Overlays")
    assert dark == {(c + 4, r + 4) for r, row in enumerate(m) for c, v in enumerate(row) if v}
