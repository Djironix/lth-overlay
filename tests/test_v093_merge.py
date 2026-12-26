"""0.9.3: OBS puslapis po programos atnaujinimo perkraunamas vieną kartą."""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("old", (True, False))
def test_old_obs_page_is_refreshed_once(qapp, old):
    from test_stream import FakeObs

    from lth_overlays.obsws import ObsWs
    fake = FakeObs(scenes={"LTH Stream": [{"sourceName": "LTH Graphics", "sceneItemId": 1}]})
    ws, told = ObsWs(), []
    ws.pages_refreshed.connect(lambda: told.append(1))
    ws.old_page = old
    end = time.monotonic() + 8
    for _ in range(2):  # antrą kartą prisijungus nebekartojama
        ws.connect("127.0.0.1", fake.port, FakeObs.PASSWORD)
        while not ws.connected and time.monotonic() < end:
            qapp.processEvents()
            time.sleep(0.01)
        ws.request("GetVersion").result(5)
    for _ in range(10):
        qapp.processEvents()
        time.sleep(0.01)
    ws.disconnect()
    hits = [d for rt, d in fake.requests if rt == "PressInputPropertiesButton"]
    assert hits == ([{"inputName": "LTH Graphics", "propertyName": "refreshnocache"}] if old else [])
    assert len(told) == len(hits)


def test_page_version_is_remembered(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from PySide6.QtCore import QRect

    from lth_overlays.app import OverlayApp
    from lth_overlays.config import Config
    from lth_overlays.sources import DemoSource
    from lth_timing import VERSION
    a = OverlayApp(qapp, DemoSource, Config(str(tmp_path / "config.json")), virtual_screen=QRect(0, 0, 1920, 1080))
    assert a.stream.obs.old_page
    a.stream._page_refreshed()
    assert a.config.data["stream_ui"]["page"] == VERSION


def test_waiting_in_the_car_does_not_fill_the_memory():
    """Iki 0.9.3 stovint boksuose telemetrija kaupėsi be ribos (~65 MB per valandą)."""
    from lth_timing.sim import SimRace
    from lth_timing.telemetry import LapRecorder
    sim = SimRace(n_cars=2, record=False)
    f = sim.step()
    rec = LapRecorder()
    rec.enabled = True
    n = 0

    def go(pct):
        nonlocal n
        n += 1
        f.values["SessionTime"] = 100.0 + n / 60
        f.values["LapDistPct"] = pct
        rec.sample(f, True)
    for pct in (0.999, 0.0005):  # linija: ratas pradedamas
        go(pct)
    for i in range(300):
        go(0.001 + i * 0.0005)
    moving = len(rec._buf)
    assert moving >= 300
    for _ in range(6000):
        go(0.1505)
    assert len(rec._buf) <= moving + 3
    for i in range(300):  # pajudėjus vėl rašoma viskas
        go(0.151 + i * 0.0005)
    assert len(rec._buf) >= moving + 300


def test_obs_pages_reuse_one_connection(qapp, tmp_path, monkeypatch):
    """Iki 0.9.3 kiekvienam kadrui - naujas TCP ryšys: Windows'e per porą minučių baigdavosi laisvi prievadai."""
    import http.client
    import socket
    import threading
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from PySide6.QtCore import QRect

    from lth_overlays.app import OverlayApp
    from lth_overlays.config import Config
    from lth_overlays.sources import DemoSource
    a = OverlayApp(qapp, DemoSource, Config(str(tmp_path / "config.json")), virtual_screen=QRect(0, 0, 1920, 1080))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        a.obs.cfg.update(enabled=True, port=s.getsockname()[1])
    a.obs.apply()
    assert a.obs.running(), a.obs.error
    server = a.obs._httpd
    out = {}

    def client():
        con = http.client.HTTPConnection("127.0.0.1", a.obs.port(), timeout=10)
        con.connect()
        sock = con.sock
        codes = []
        for i in range(150):
            path = ("/f/relative.png?demo=1&have=-1", "/stream/assets/themes.js", "/f/nope.png", "/layout.json")[i % 4]
            con.request("GET", path)
            r = con.getresponse()
            body = r.read()
            codes.append(r.status)
            if r.status == 204:
                assert r.getheader("Content-Length") is None and body == b""
            else:
                assert len(body) == int(r.getheader("Content-Length"))
        out.update(same=con.sock is sock, codes=codes, con=con)
    th = threading.Thread(target=client)
    th.start()
    end = time.monotonic() + 60
    while th.is_alive() and time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.001)
    assert out["same"] and {200, 404} <= set(out["codes"]) <= {200, 204, 404}
    assert len(server._conns) == 1
    # be uždelsto patvirtinimo (Linux ~40 ms, Windows ~200 ms kiekvienai užklausai) - tikrinam nustatymą, ne laikrodį
    assert all(c.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY) for c in server._conns)
    a.obs.stop()  # išjungus serverį senas ryšys nebeaptarnaujamas
    with pytest.raises((OSError, http.client.HTTPException)):
        for _ in range(100):
            out["con"].request("GET", "/layout.json")
            out["con"].getresponse().read()
            time.sleep(0.05)


# ---------------------------------------------------------------- skaitomumas ant šviesaus vaizdo
def test_default_backgrounds_keep_text_readable_over_a_bright_sky():
    from lth_overlays.theme import THEMES, Palette, contrast_ratio, effective_bgs
    for key, t in THEMES.items():
        if key in ("glass", "minimal"):
            assert Palette(key).halo  # permatomos temos: tekstas su apvadu
            continue
        pal = Palette(key)
        assert t["bg_alpha"] >= 0.9 and not pal.halo, key
        for name in ("text", "dim", "good", "bad"):
            c = getattr(pal, name)
            worst = min(contrast_ratio((c.red(), c.green(), c.blue()), b) for b in effective_bgs(t["bg"], t["bg_alpha"]))
            assert worst >= (4.4 if name != "text" else 6.9), (key, name, round(worst, 2))


def test_old_see_through_backgrounds_become_solid_once(tmp_path):
    import json
    from lth_overlays.config import CONFIG_VERSION, Config
    from lth_overlays.log import take_notices
    take_notices()
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"version": 10, "profile": "Default", "profiles": {"Default": {"widgets": {
        "standings": {"opacity": 0.5}, "relative": {"opacity": 0.0}, "fuel": {"opacity": 1.0}}}}}), encoding="utf-8")
    cfg = Config(str(path))
    assert cfg.widget("standings")["opacity"] == 1.0
    assert cfg.widget("relative")["opacity"] == 0.0  # be fono - sąmoningas pasirinkimas
    assert any("Background opacity" in n for n in take_notices())
    cfg.widget("standings")["opacity"] = 0.6  # naujas pasirinkimas lieka
    cfg.save()
    if hasattr(cfg, "flush"):
        cfg.flush()
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == CONFIG_VERSION
    assert Config(str(path)).widget("standings")["opacity"] == 0.6
    assert not take_notices()


def test_badge_text_colour_is_the_readable_one():
    from lth_overlays.widgets.table import contrast
    assert contrast(0xFEEC04) == "ink" and contrast(0xFC8A27) == "ink"
    assert contrast(0x0153DB) == "white" and contrast(0xFC0706) == "white" and contrast(0x000000) == "white"
