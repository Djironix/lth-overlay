"""Track map: tyres warm-up weaving must not leave a "snake" in the map; map refines over several laps."""
import json
import math
from types import SimpleNamespace

import numpy as np

from lth_timing.trackmap import BINS, REFINE_LAPS, TrackMap

HZ = 60.0


def _oval(s):
    """Indianapolis-like rounded rectangle, s in 0..1 -> (x, y) metres (y down, like the recorder)."""
    L, R = 1000.0, 250.0  # long straights, corner radius
    per = 2 * L + 2 * math.pi * R
    d = (s % 1.0) * per
    if d < L:
        return d, 0.0
    d -= L
    if d < math.pi * R:
        a = d / R
        return L + R * math.sin(a), R - R * math.cos(a)
    d -= math.pi * R
    if d < L:
        return L - d, 2 * R
    d -= L
    a = d / R
    return -R * math.sin(a), R + R * math.cos(a)


def _lap_frames(weave_m=0.0, weave_period_m=60.0, speed=70.0):
    """One lap of telemetry frames. weave_m = lateral zigzag amplitude (tyre warming)."""
    per = 2 * 1000 + 2 * math.pi * 250
    n = int(per / speed * HZ)
    pts = []
    for i in range(n + 1):
        s = i / n
        x, y = _oval(s)
        if weave_m:
            x2, y2 = _oval(s + 1e-4)
            tx, ty = x2 - x, y2 - y
            nl = math.hypot(tx, ty) or 1
            off = weave_m * math.sin(2 * math.pi * s * per / weave_period_m)
            x, y = x - ty / nl * off, y + tx / nl * off
        pts.append((s, x, y))
    frames = []
    for (s, x, y), (_, x2, y2) in zip(pts, pts[1:]):
        dx, dy = x2 - x, y2 - y
        v = math.hypot(dx, dy) * HZ
        yaw = math.atan2(dx, -dy)  # recorder: x += v sin(yaw), y -= v cos(yaw)
        frames.append(SimpleNamespace(LapDistPct=s % 1.0, Speed=v, YawNorth=yaw, IsOnTrack=True, OnPitRoad=False))
    return frames


def _drive(tm, laps, t0=0.0):
    t = t0
    # a bit of the previous lap so the line is crossed cleanly
    lead = _lap_frames()[-30:]
    for f in lead:
        tm.update(f, t)
        t += 1 / HZ
    for lap in laps:
        for f in lap:
            tm.update(f, t)
            t += 1 / HZ
    return t


def _truth():
    xy = np.array([_oval(i / BINS) for i in range(BINS)])
    lo, hi = xy.min(axis=0), xy.max(axis=0)
    span = (hi - lo).max()
    return (xy - lo) / span + (1 - (hi - lo) / span) / 2


def _err(pts):
    return float(np.linalg.norm(pts - _truth(), axis=1).max())


def test_clean_lap_matches_shape(tmp_path):
    tm = TrackMap(str(tmp_path))
    tm.set_track("indy")
    _drive(tm, [_lap_frames(), _lap_frames()[:5]])
    assert tm.points is not None and tm.laps_used == 1
    assert _err(tm.points) < 0.01


def test_weaving_first_lap_is_fixed_by_later_laps(tmp_path):
    tm = TrackMap(str(tmp_path))
    tm.set_track("indy")
    weave = _lap_frames(weave_m=6.0)
    _drive(tm, [weave, _lap_frames()[:5]])
    first = _err(tm.points)
    assert tm.points is not None and tm.refining and not tm.recording  # shown at once, refined silently
    assert TrackMap.roughness(tm.points) > 0.02  # the snake is there after lap 1
    _drive(tm, [_lap_frames() for _ in range(REFINE_LAPS)] + [_lap_frames()[:5]], t0=1e4)
    assert tm.laps_used == REFINE_LAPS and not tm.refining
    assert _err(tm.points) < first / 3 and _err(tm.points) < 0.01
    saved = json.load(open(tmp_path / "indy.json"))
    assert saved["laps"] == REFINE_LAPS


def test_median_survives_two_weaving_laps(tmp_path):
    tm = TrackMap(str(tmp_path))
    tm.set_track("indy")
    laps = [_lap_frames(weave_m=6.0), _lap_frames(), _lap_frames(weave_m=5.0, weave_period_m=45), _lap_frames(),
            _lap_frames(), _lap_frames()[:5]]
    _drive(tm, laps)
    assert tm.laps_used == REFINE_LAPS
    assert _err(tm.points) < 0.012


def test_old_single_lap_map_gets_refined(tmp_path):
    # 0.7.0 file: no "laps" key, recorded while weaving
    bad = TrackMap(None)
    bad.set_track("x")
    _drive(bad, [_lap_frames(weave_m=6.0), _lap_frames()[:5]])
    (tmp_path / "indy.json").write_text(json.dumps({"key": "indy", "bins": BINS, "pts": bad.points.tolist()}))
    tm = TrackMap(str(tmp_path))
    tm.set_track("indy")
    assert tm.laps_used == 1 and tm.refining
    _drive(tm, [_lap_frames(), _lap_frames()[:5]])
    assert _err(tm.points) == _err(bad.points)  # one new lap is not enough to replace it
    _drive(tm, [_lap_frames(), _lap_frames()[:5]], t0=1e4)
    assert _err(tm.points) < 0.01


def test_finished_map_is_not_touched(tmp_path):
    tm = TrackMap(str(tmp_path))
    tm.set_track("indy")
    _drive(tm, [_lap_frames() for _ in range(REFINE_LAPS)] + [_lap_frames()[:5]])
    pts = tm.points.copy()
    _drive(tm, [_lap_frames(weave_m=8.0), _lap_frames()[:5]], t0=1e4)
    assert np.array_equal(pts, tm.points)
    tm2 = TrackMap(str(tmp_path))
    tm2.set_track("indy")
    assert not tm2.refining and tm2.laps_used == REFINE_LAPS
