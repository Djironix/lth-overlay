"""Bendri testų fixture'ai: Qt programa, laikinas nustatymų aplankas, pilna LTH Overlays programa be iRacing."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def cfg_dir(tmp_path, monkeypatch):
    """Programos aplankas (app_dir) - laikiname testo aplanke."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    return tmp_path


@pytest.fixture()
def make_app(qapp, cfg_dir):
    """make_app(screens=..., onboarded=...) -> OverlayApp su demo duomenimis; po testo viskas sustabdoma."""
    from PySide6.QtCore import QRect
    from lth_overlays.app import OverlayApp
    from lth_overlays.config import Config
    from lth_overlays.sources import DemoSource
    apps = []

    def make(screens=None, onboarded=False):
        cfg = Config(str(cfg_dir / "config.json"))
        if onboarded:
            cfg.data["onboarding_done"] = True
        app = OverlayApp(qapp, DemoSource, cfg, virtual_screen=screens or QRect(0, 0, 1920, 1080))
        apps.append(app)
        return app
    yield make
    for app in apps:
        app.phone.stop(wait_s=2.0)
        app.team.stop()
        app.obs.stop()
        app.stream.stop()
        app.chat.stop()
        for w in app.widgets.values():
            w.close()
        if app.control is not None:
            app.control.deleteLater()


@pytest.fixture()
def oapp(make_app):
    return make_app()
