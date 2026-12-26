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
