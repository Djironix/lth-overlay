"""0.10.2: Team skirtukas išimtas - seni nustatymai veikia, likučių nelieka."""
import json

import pytest

from lth_overlays.config import Config
from lth_overlays.registry import BY_NAME


def _config(tmp_path, data):
    p = tmp_path / "config.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return Config(str(p))


OLD = {
    "version": 12, "profile": "race", "seen_team": True,
    "team": {"code": "LTH-SECRETCODE", "on": True, "own": {"on": True, "host": "x", "password": "BROKERPASS"}},
    "copies": [{"name": "team_fuel__2", "base": "team_fuel"}, {"name": "dash__2", "base": "dash"}],
    "profiles": {"race": {"name": "Race", "widgets": {
        "team_fuel": {"visible": True}, "team_fuel__2": {"visible": True}, "stint_plan": {"visible": True},
        "fuel": {"x": 77, "teammate": True}, "dash__2": {"x": 5}, "standings": {"x": 33, "visible": True}}}},
    "stream_pkg": {"custom": {"live": [{"id": "a", "w": "team_fuel"}, {"id": "b", "w": "standings"},
                                       {"id": "c", "text": "team_fuel"}, {"id": "d", "w": "stint_plan__3"}]}},
}


def test_old_settings_lose_only_the_team_part(tmp_path):
    c = _config(tmp_path, OLD)
    c.save()
    text = (tmp_path / "config.json").read_text(encoding="utf-8")
    assert "SECRETCODE" not in text and "BROKERPASS" not in text and "stint_plan" not in text
    w = c.data["profiles"]["race"]["widgets"]
    assert "team_fuel" not in w and w["fuel"]["x"] == 77 and "teammate" not in w["fuel"]
    assert w["standings"]["x"] == 33 and w["dash__2"]["x"] == 5
    assert c.data["copies"] == [{"name": "dash__2", "base": "dash"}]
    assert [i["id"] for i in c.data["stream_pkg"]["custom"]["live"]] == ["b", "c"]
    assert "team_fuel" not in BY_NAME and "stint_plan" not in BY_NAME


@pytest.mark.parametrize("bad", [{"team": 5}, {"copies": 5}, {"stream_pkg": 5}, {"stream_pkg": {"custom": [1]}},
                                 {"stream_pkg": {"custom": {"live": 5}}}, {"copies": [None, {"base": 5}]}])
def test_odd_leftovers_do_not_break_loading(tmp_path, bad):
    c = _config(tmp_path, {**OLD, **bad})
    assert c.data["profiles"]["race"]["widgets"]["standings"]["x"] == 33


def test_app_starts_with_old_team_settings(tmp_path, make_app, cfg_dir):
    (cfg_dir / "config.json").write_text(json.dumps({**OLD, "onboarding_done": True}), encoding="utf-8")
    app = make_app()
    assert "standings" in app.widgets and not hasattr(app, "team")
    app.open_control_center()
    assert "team" not in app.control._nav


def test_shared_studio_file_skips_the_removed_overlays():
    from lth_overlays import studioshare as ss
    out = ss.clean({"custom": {"live": [{"id": "a", "w": "team_fuel"}, {"id": "b", "w": "fuel"}]}})
    assert out["custom"] == {"live": [{"id": "b", "w": "fuel"}]}


def test_shared_layout_skips_the_removed_widgets():
    from lth_overlays.share import validate
    out = validate({"lth_layout": 1, "widgets": {"team_fuel": {"x": 1, "y": 1}, "fuel": {"x": 1, "y": 1, "teammate": True}}})
    assert list(out["widgets"]) == ["fuel"] and "teammate" not in out["widgets"]["fuel"]
