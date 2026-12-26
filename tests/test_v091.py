"""0.9.1: Šymkos sąrašas - overlay'us scenoje visada to paties dydžio, chat dydis po perkrovimo, Valkyrie, rėmo jungiklis."""
import json
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def make(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from PySide6.QtCore import QRect
    from lth_overlays.app import OverlayApp
    from lth_overlays.config import Config
    from lth_overlays.sources import DemoSource
    made = []

    def build():
        app = OverlayApp(qapp, DemoSource, Config(str(tmp_path / "config.json")),
                         virtual_screen=QRect(0, 0, 1920, 1080))
        made.append(app)
        return app
    build.path = tmp_path / "config.json"
    yield build
    for a in made:
        for w in a.widgets.values():
            w.close()


def _single_class(snap):
    """Ta pati būsena, kai visi vienoje klasėje ir niekas neboksuose (mažiau stulpelių)."""
    import copy
    s = copy.deepcopy(snap)
    cid = max(s.classes, key=lambda c: sum(1 for r in s.cars if r.class_id == c))
    assert len(s.classes) > 1
    s.classes = {cid: s.classes[cid]}
    s.cars = [r for r in s.cars if r.class_id == cid]
    s.relative = [r for r in s.relative if r.is_me]
    return s


# ---------------------------------------------------------------- overlay'aus dydis stream scenoje
def _width(oapp, name, snap, lw):
    from PySide6.QtGui import QImage
    oapp.obs._render(name, False, snap, lw)
    _, png, z = oapp.obs.frame(name, False, "", lw)
    img = QImage.fromData(png)
    return img.width() / z, img.height() / z


def test_stream_overlay_keeps_its_width_when_classes_change(make):
    oapp = make()
    multi = oapp.preview_snapshot(wait=True)
    for name in ("standings", "relative"):
        for lw in (300, 900):  # siauresnis už turinį ir platus
            a = _width(oapp, name, multi, lw)
            uw, um = oapp.obs.frame_width(name, False, lw)
            b = _width(oapp, name, _single_class(multi), lw)
            assert a[0] == b[0], (name, lw)
            assert oapp.obs.frame_width(name, False, lw) == (uw, um) and uw == max(lw, um)
    assert _width(oapp, "standings", multi, 900)[1] > _width(oapp, "standings", _single_class(multi), 900)[1]


def test_stream_width_ignores_the_width_on_the_desktop(make):
    oapp = make()
    snap = oapp.preview_snapshot(wait=True)
    before = _width(oapp, "relative", snap, 700)
    oapp.config.widget("relative")["width"] = 1200
    oapp.widget_changed("relative")
    assert _width(oapp, "relative", snap, 700)[0] == before[0]
    assert _width(oapp, "relative", snap, 0)[0] == 1200


def test_studio_and_obs_do_not_share_an_instance(make):
    oapp = make()
    snap = oapp.preview_snapshot(wait=True)
    oapp.obs._render("relative", True, snap, 700)
    oapp.obs._render("relative", False, snap, 700)
    assert len(oapp.obs._inst) == 2
    oapp.obs.drop("relative")
    assert not oapp.obs._inst and not oapp.obs._frames and not oapp.obs._widths


def test_unused_widths_are_dropped(make, monkeypatch):
    from lth_overlays import obs as obsmod
    oapp = make()
    oapp.preview_snapshot(wait=True)
    for lw in range(600, 632, 4):
        oapp.obs.frame("relative", True, "", lw)
    for _ in range(8):
        oapp.obs._tick()
    assert len(oapp.obs._inst) == 8
    now = time.monotonic()
    monkeypatch.setattr(obsmod.time, "monotonic", lambda: now + obsmod.DROP_S + obsmod.IDLE_S + 1)
    oapp.obs._tick()
    assert not oapp.obs._inst and not oapp.obs._frames


def test_old_free_boxes_become_the_size_that_was_visible(make):
    oapp = make()
    st = oapp.stream.state
    st["custom"] = {"live": [{"id": "w1", "w": "standings", "name": "Standings", "nw": 600, "nh": 300},
                             {"id": "w2", "w": "relative", "name": "Relative"},
                             {"id": "t1", "text": "hello"}]}
    st.setdefault("layout", {})["live"] = {"w1": {"rect": [100, 100, 900, 300]}, "w2": {"rect": [0, 0, 400, 200]}}
    oapp.config.widget("standings")["width"] = 640
    oapp.config.save()
    st = make().stream.state
    w1, w2, t1 = st["custom"]["live"]
    assert w1["lw"] == 640 and st["layout"]["live"]["w1"]["rect"] == [250, 100, 600, 300]
    assert w2["lw"] > 0 and st["layout"]["live"]["w2"]["rect"] == [0, 0, 400, 200]
    assert "lw" not in t1
    again = make().stream.state  # antrą kartą nieko nekeičia
    assert again["layout"]["live"]["w1"]["rect"] == [250, 100, 600, 300]


def test_studio_may_save_the_width(make):
    oapp = make()
    st = json.loads(json.dumps(oapp.stream.state))
    st["custom"] = {"live": [{"id": "w1", "w": "standings", "name": "Standings", "nw": 600, "nh": 300, "lw": 700}]}
    oapp.stream.apply_studio(st)
    assert oapp.stream.state["custom"]["live"][0]["lw"] == 700
    st["custom"]["live"][0]["lw"] = "700"
    with pytest.raises(ValueError):
        oapp.stream.apply_studio(st)


# ---------------------------------------------------------------- Stream Control
def test_chat_text_size_is_kept_after_a_restart(make, qapp):
    from lth_overlays.control.stream_control import FONT_PX
    for key in ("l", "s", "m"):
        a = make()
        s = a.open_stream_control()
        s.chat._font(key)
        a.config.save()
        s.close()
        s2 = make().open_stream_control()
        for _ in range(5):
            qapp.processEvents()
        assert s2.chat.size_seg.value == key
        assert s2.chat.view.font().pixelSize() == FONT_PX[key]
        assert s2.chat.view.document().defaultFont().pixelSize() == FONT_PX[key]
        s2.close()


def test_game_frame_switch_in_stream_control(make):
    oapp = make()
    s = oapp.open_stream_control()
    assert s.s_frame.value == "ui"
    oapp.stream.set("game_frame", "screen")
    assert s.s_frame.value == "screen"
    s.s_frame.changed.emit("ui")
    assert oapp.stream.get("game_frame") == "ui"
    s.close()


# ---------------------------------------------------------------- Valkyrie
def test_valkyrie_is_an_aston_martin():
    from lth_timing.sessioninfo import brand_for
    for path, short, full in (("amvalkyriegtp", "Valkyrie", "Aston Martin Valkyrie AMR-LMH"),
                              ("amvalkyriegtp", "AMR-LMH", ""), ("xyz", "AMR-LMH", "Aston Martin Valkyrie AMR-LMH"),
                              ("amvantagegt4", "Vantage GT4", ""), ("amvantageevogt3", "Vantage GT3 EVO", "")):
        assert brand_for(path, short, full)["name"] == "Aston Martin", path
    assert brand_for("porsche963gtp", "Porsche 963 GTP", "Porsche 963 GTP")["name"] == "Porsche"


def test_studio_undo_still_applies_the_old_state():
    """0.9.0 komentaras „prarijo“ eilutės galą: Undo pakeisdavo būseną, bet jos nerodydavo ir neišsaugodavo."""
    import re
    import lth_overlays
    p = os.path.join(os.path.dirname(lth_overlays.__file__), "data", "stream", "studio.html")
    with open(p, encoding="utf-8") as f:
        body = re.search(r"function restore\(step\) \{(.*?)\n  \}", f.read(), re.S).group(1)
    code = re.sub(r"//.*", "", body)
    assert "api.replace(S)" in code and "save()" in code and "renderAll()" in code
