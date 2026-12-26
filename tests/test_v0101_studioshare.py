"""0.10.1: visos Studio eksportas ir importas (.lthstudio)."""
import json
import os
import re
import struct
import time
import zipfile
import zlib

import pytest

from lth_overlays import studioshare as ss
from lth_overlays.streampkg import UploadError, check_studio_state, defaults, load_themes

SECRETS = {"streamlabs": {"alert_url": "https://streamlabs.com/alert-box/v3/ALERTSECRET123", "socket_token": "TOKENSECRET",
                          "chat_url": "https://streamlabs.com/widgets/chat-box/v1/CHATSECRET123"},
           "obs_ws": {"host": "10.9.8.7", "port": 4455, "password": "OBSSECRET", "auto": True},
           "obs_exe": "C:/SECRETPATH/obs64.exe"}


def png(w=4, h=4, extra=b""):
    def chunk(k, d):
        return struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", w, h, 8, 2, 0, 0, 0)) + chunk(
        b"IDAT", zlib.compress((b"\0" + b"\x10\x80\xf0" * w) * h)) + chunk(b"IEND", b"") + extra


MP4 = b"\0\0\0\x18ftypisom\0\0\2\0isomiso2" + bytes(5000)


@pytest.fixture()
def two(make_app, tmp_path):
    """Siuntėjas su viskuo pakeista ir gavėjas su savo dalykais - du atskiri aplankai."""
    out = []
    for who in ("a", "b"):
        app = make_app()
        d = tmp_path / who
        d.mkdir()
        app.stream.files_dir = str(d)
        out.append(app.stream)
    a, b = out
    theme = load_themes()[7]["id"]
    a.replace({**SECRETS, "theme": theme, "scene": "live", "game_frame": "screen", "quality": "still",
               "brand": {"title": "Žaibas TV", "subtitle": "GT3", "logo": "", "accent": "#112233", "accent2": "",
                         "socials": ["twitch.tv/zaibas"], "palette": {"bg": "#010203"}},
               "texts": {"intro": "Labas", "starting": "Tuoj", "brb": "Grįšiu", "outro": "Ačiū", "live_tag": "EITERIS"},
               "camera": {"show": True, "name": "Žaibas", "corner": "tl", "size": "l", "source": "obs",
                          "device": "DEVICESECRET", "device_name": "My webcam", "mirror": True},
               "bar": {"show": True, "pos": "top", "items": ["viewers", "last_sub"], "socials": True, "brand": False},
               "goal": {"title": "Vairas", "target": 500, "raised": 123, "currency": "EUR", "raised_edit": 2},
               "layout": {"live": {"cam": {"rect": [10, 20, 300, 200]}, "ov1": {"rect": [1200, 100, 600, 500]},
                                   "goal": {"hidden": False, "x": 5, "y": 6, "s": 1.5}}},
               "style": {"title": {"color": "#ff0000", "font": "Oswald", "opacity": 0.5}, "socials": {"dir": "col"}},
               "custom": {"live": [{"id": "ov1", "w": "standings", "name": "Standings", "lw": 700, "nw": 700, "nh": 500}],
                          "brb": [{"id": "t1", "text": "Kava <3"}]}})
    a.set_logo_bytes(png(8, 8))
    p = tmp_path / "x.mp4"
    p.write_bytes(MP4)
    a.set_media_file("brb", str(p))
    a.set("media.brb.volume", 0.4)
    b.replace({"brand": {"title": "Mine", "subtitle": "", "logo": "", "accent": "", "accent2": "", "socials": ["me"],
                         "palette": {}},
               "streamlabs": {"alert_url": "https://streamlabs.com/alert-box/v3/MYOWN12345", "socket_token": "MYTOKEN",
                              "chat_url": ""},
               "custom": {"live": [{"id": "old", "text": "old"}]}})
    b.set("goal.raised", 77)
    b.set("camera.device", "mycam")
    b.set_logo_bytes(png(16, 2))
    b.set_media_file("intro", str(p))
    return a, b


def export(pkg, tmp_path, **k):
    path = str(tmp_path / "s.lthstudio")
    ss.write(path, ss.snapshot(pkg, **k))
    return path


def test_no_secret_is_ever_in_the_file(two, tmp_path):
    path = export(two[0], tmp_path)
    with zipfile.ZipFile(path) as z:
        everything = b"".join(z.read(n) for n in z.namelist()) + " ".join(z.namelist()).encode()
    assert b"SECRET" not in everything and b"10.9.8.7" not in everything and b"webcam" not in everything
    doc = json.loads(zipfile.ZipFile(path).read("studio.json"))
    assert not {"streamlabs", "obs_ws", "obs_exe", "scene", "countdown", "game_frame", "quality"} & set(doc["state"])
    assert "raised" not in doc["state"]["goal"] and str(tmp_path) not in json.dumps(doc)


def test_the_other_person_gets_the_same_studio(two, tmp_path):
    a, b = two
    emitted = []
    b.changed.connect(emitted.append)
    v = b.version
    ss.load(b, ss.read(export(a, tmp_path)))
    for k in ("theme", "texts", "bar", "layout", "style", "custom"):
        assert b.get(k) == a.get(k), k
    for k in ("title", "subtitle", "accent", "accent2", "socials", "palette"):
        assert b.get("brand")[k] == a.get("brand")[k], k
    assert (b.get("camera.corner"), b.get("camera.size"), b.get("camera.mirror")) == ("tl", "l", True)
    assert open(b.logo_file(), "rb").read() == png(8, 8)
    f = b.media_file("brb")
    assert open(f[0], "rb").read() == MP4 and b.get("media.brb.volume") == 0.4
    assert b.media_file("intro") is None and not [n for n in os.listdir(b.dir) if "media_intro" in n]
    # sava lieka: ryšiai, kamera, eteris, surinkta suma, monitoriaus rodymas
    assert b.get("streamlabs.socket_token") == "MYTOKEN" and "MYOWN" in b.get("streamlabs.alert_url")
    assert b.get("camera.device") == "mycam" and b.get("camera.source") == "lth"
    assert b.get("scene") == "starting" and b.get("game_frame") == "ui" and b.get("quality") == "full"
    assert b.get("goal.raised") == 77 and b.get("goal.target") == 500
    assert b.version == v + 1 and {"brand", "media", "custom"} <= set(emitted)  # vienas pakeitimas puslapiams
    check_studio_state({k: b.state[k] for k in ("brand", "camera", "layout", "style", "custom", "media", "goal", "bar")})
    assert not [n for n in os.listdir(b.dir) if n.endswith(".part")]


def test_own_channel_can_stay(two, tmp_path):
    a, b = two
    ss.load(b, ss.read(export(a, tmp_path)), me=False)
    assert b.get("brand.title") == "Mine" and b.get("brand.socials") == ["me"] and b.get("camera.name") == ""
    assert b.get("goal.target") == 100 and open(b.logo_file(), "rb").read() == png(16, 2)
    assert b.get("brand.accent") == "#112233" and b.get("layout") == a.get("layout") and b.media_file("brb")


def test_undo_brings_everything_back(two, tmp_path):
    a, b = two
    before, logo = json.loads(json.dumps(b.state)), open(b.logo_file(), "rb").read()
    assert not ss.can_undo(b)
    ss.load(b, ss.read(export(a, tmp_path)))
    assert ss.can_undo(b)
    ss.load(b, ss.read(ss.undo_path(b)), undo=True)
    for k in ("theme", "texts", "bar", "layout", "style", "custom", "goal", "camera", "streamlabs", "scene"):
        assert b.get(k) == before[k], k
    assert b.get("brand.title") == "Mine" and open(b.logo_file(), "rb").read() == logo
    assert b.media_file("intro") and not b.media_file("brb") and not ss.can_undo(b)


def test_undo_to_the_sample_logo(two, tmp_path):
    a, b = two
    b.clear_logo()
    ss.load(b, ss.read(export(a, tmp_path)))
    ss.load(b, ss.read(ss.undo_path(b)), undo=True)
    assert b.get("brand.logo") == "" and "placeholder" in b.logo_file()


def test_without_videos_the_other_person_keeps_theirs(two, tmp_path):
    a, b = two
    f = ss.read(export(a, tmp_path, media=False))
    assert f.left_out == ("brb",) and not f.media and f.size < 5000
    b.set_media_file("brb", a.media_file("brb")[0])
    ss.load(b, f)
    assert b.media_file("brb") and not b.media_file("intro")


def build(path, doc=None, members=(), **state):
    with zipfile.ZipFile(path, "w") as z:
        if doc is not False:
            z.writestr("studio.json", json.dumps(doc if doc is not None else {"lth_studio": 1, "state": state}))
        for n, d in members:
            z.writestr(n, d)
    return str(path)


def test_hostile_values_never_reach_the_pages(two, tmp_path):
    b = two[1]
    bad = '"><img src=x onerror=alert(1)>'
    state = {"theme": bad, "scene": "live", "game_frame": "screen", "countdown": {"end_ms": 5}, "quality": "still",
             "streamlabs": {"alert_url": "https://evil.example"}, "obs_ws": {"host": "evil"}, "obs_exe": "evil.exe",
             "brand": {"title": "A\u0000B\ud800", "logo": "C:/secret.png", "accent": "red;background:url(//evil)",
                       "socials": [1, "x" * 500], "palette": {"bg": bad, "fg": "#ffffff", "zz": "#ffffff"}},
             "camera": {"device": "evil", "source": "obs", "corner": bad, "size": "xl", "show": "yes"},
             "bar": {"items": ["viewers", bad], "pos": bad}, "goal": {"target": 1e300, "raised": 5, "title": 5},
             "layout": {"live": {bad: {"x": 1}, "__proto__": {"x": 1}, "a": {"x": bad, "s": 1e9, "rect": [0, 0, 0, 5]},
                                 "ok": {"x": 1, "zz": 1}}, "evil": {"a": {"x": 1}}},
             "style": {"title": {"color": bad, "font": 'x";}', "opacity": 5}, "sub": {"color": "#abcdef"}},
             "custom": {"live": [{"id": bad, "text": "x"}, {"id": "w1", "w": "nope"}, {"id": "w2", "w": "standings__9"},
                                 {"id": "w2", "text": "dup"}, 5, {"id": "t", "text": "y" * 900}]
                        + [{"id": f"n{i}", "text": ""} for i in range(500)]},
             "media": {"live": {"file": "../../x", "kind": "video", "volume": 9, "loop": False}}}
    f = ss.read(build(tmp_path / "h.lthstudio", **state))
    assert "onerror" not in json.dumps(f.state) and "evil" not in json.dumps(f.state)
    theme, mine = b.get("theme"), json.loads(json.dumps(b.state))
    ss.load(b, f)
    for k in ("streamlabs", "obs_ws", "obs_exe", "scene", "game_frame", "countdown", "quality"):
        assert b.state[k] == mine[k], k
    assert b.get("theme") == theme and b.get("brand.title") == "AB" and b.get("brand.accent") == ""
    assert b.get("brand.logo") == mine["brand"]["logo"] and b.get("brand.palette") == {"fg": "#ffffff"}
    assert b.get("layout") == {"live": {"ok": {"x": 1}}} and b.get("style") == {"sub": {"color": "#abcdef"}}
    live = b.get("custom.live")
    assert live[0] == {"id": "w2", "w": "standings"} and len(live[1]["text"]) == 500 and len(live) <= ss.MAX_ITEMS
    assert b.get("media") == {}
    check_studio_state({k: b.state[k] for k in ("brand", "camera", "layout", "style", "custom", "goal", "bar", "texts")})


def test_bad_files_change_nothing(two, tmp_path):
    a, b = two
    good = open(export(a, tmp_path), "rb").read()
    before, files = json.dumps(b.state, sort_keys=True), sorted(os.listdir(b.dir))
    p = tmp_path / "bad.lthstudio"

    def says(text):
        with pytest.raises(UploadError) as e:
            ss.load(b, ss.read(str(p)))
        assert re.search(text, str(e.value)), str(e.value)
        assert json.dumps(b.state, sort_keys=True) == before and sorted(os.listdir(b.dir)) == files

    for data in (b"", b"hello", good[:200], good[: len(good) // 2]):
        p.write_bytes(data)
        says("not an LTH Studio|damaged")
    for doc in (False, [], {}, {"lth_studio": 1}, {"lth_studio": "1", "state": {}}, {"lth_layout": 1, "widgets": {}}):
        build(p, doc)
        says("not an LTH Studio")
    build(p, {"lth_studio": 2, "state": {}})
    says("newer version")
    build(p, members=[("media/brb.mp4", b"MZ" + bytes(500))])
    says("can't be used")
    build(p, members=[("logo.png", b"<svg onload=alert(1)>")])
    says("can't be used")
    flipped = bytearray(good)
    at = good.index(MP4) + 3000
    flipped[at] ^= 0xFF  # bloga kontrolinė suma vaizdo viduje
    p.write_bytes(bytes(flipped))
    says("damaged")
    with pytest.raises(UploadError):
        ss.read(str(tmp_path / "missing.lthstudio"))


def test_size_in_the_header_is_not_trusted(two, tmp_path, monkeypatch):
    b = two[1]
    monkeypatch.setattr(ss, "LOGO_MAX", 2000)
    p = tmp_path / "bomb.lthstudio"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("studio.json", json.dumps({"lth_studio": 1, "state": {}}))
        z.writestr("logo.png", png(extra=bytes(5_000_000)))
    with pytest.raises(UploadError, match="too big"):
        ss.load(b, ss.read(str(p)))
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("studio.json", b" " * (ss.MAX_JSON + 5))
    with pytest.raises(UploadError):
        ss.read(str(p))


def test_full_disk_stops_before_anything_changes(two, tmp_path, monkeypatch):
    a, b = two
    path = export(a, tmp_path)
    before = json.dumps(b.state, sort_keys=True)
    monkeypatch.setattr(ss.shutil, "disk_usage", lambda p: type("U", (), {"free": 1000})())
    for fn in (lambda: ss.load(b, ss.read(path)), lambda: ss.write(str(tmp_path / "n.lthstudio"), ss.snapshot(a))):
        with pytest.raises(UploadError, match="disk space"):
            fn()
    assert json.dumps(b.state, sort_keys=True) == before and not os.path.exists(tmp_path / "n.lthstudio")


def test_every_default_and_theme_survives_a_round_trip():
    d = defaults()
    out = ss.exported(d)
    for k in ("texts", "bar"):
        assert out[k] == d[k]
    assert ss.exported(out) == out
    for t in load_themes():
        assert ss.clean({"theme": t["id"]})["theme"] == t["id"]


# ---------------------------------------------------------------- langai
def spin(qapp, cond, s=10):
    end = time.monotonic() + s
    while not cond() and time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.01)
    assert cond()


def test_share_menu_and_dialogs(oapp, qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from lth_overlays.control import studio_share as ui
    oapp.open_control_center()
    cc = oapp.control
    cc.go("stream")
    page = cc._current_page() if hasattr(cc, "_current_page") else next(
        p for p in cc.findChildren(__import__("lth_overlays.control.stream_page", fromlist=["StreamPage"]).StreamPage))
    menu = page.b_share.menu()
    menu._sync()
    assert not menu.a_undo.isVisible()
    pkg = oapp.stream
    pkg.set("brand.title", "Mano / kanalas?")
    pkg.set("texts.brb", "Kava")
    names = []
    path = str(tmp_path / "out")

    def save_as(_parent, _title, name, _filter):
        names.append(name)
        return path, ""
    monkeypatch.setattr(QFileDialog, "getSaveFileName", save_as)
    d = ui.StudioExportDialog(cc)
    d.show()
    d._save()
    assert d.busy
    d.reject()  # kol rašo - neužsidaro
    spin(qapp, lambda: not d.isVisible())
    assert names == ["Mano__kanalas.lthstudio"] and os.path.isfile(path + ".lthstudio")

    pkg.set("texts.brb", "Kita")
    d = ui.StudioImportDialog(cc)
    d.show()
    assert not d.ok.isEnabled()
    (tmp_path / "junk.lthstudio").write_bytes(b"junk")
    d.open(str(tmp_path / "junk.lthstudio"))
    assert "not an LTH Studio" in d.state.text() and not d.ok.isEnabled()
    d.open(path + ".lthstudio")
    assert d.ok.isEnabled() and not d.state.text()
    d._import()
    spin(qapp, lambda: not d.isVisible())
    assert pkg.get("texts.brb") == "Kava"
    menu._sync()
    assert menu.a_undo.isVisible()
    menu.undo()
    spin(qapp, lambda: not menu.busy)
    assert pkg.get("texts.brb") == "Kita"
