"""0.7.6: packet loss smoothing, grid order before the start, minimal look background, wheel fit."""
import numpy as np
import pytest

from lth_timing.engine import TimingEngine
from lth_timing.sim import SimRace


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _laggy(sim, eng, secs, car, seed=3):
    """Car `car` has a bad connection: position freezes for 0.2-0.6 s, then jumps; sometimes it rubber-bands
    back 5-15 m. Returns (true progress, shown progress) per 10 Hz sample."""
    rng = np.random.default_rng(seed)
    frozen_until, frozen_val, back = -1.0, None, 0.0
    true_p, shown = [], []
    for i in range(int(secs * 60)):
        f = sim.step()
        pct = np.array(f.values["CarIdxLapDistPct"], dtype=float)
        t = sim.t
        real = pct[car]
        if t > 20:
            if frozen_val is None and rng.random() < 0.02:
                frozen_until, frozen_val = t + rng.uniform(0.2, 0.6), real
                back = rng.uniform(5, 15) / sim.track_m if rng.random() < 0.4 else 0.0
            if frozen_val is not None:
                if t < frozen_until:
                    pct[car] = frozen_val
                else:  # packets arrive: rubber band behind first, then real
                    pct[car] = (real - back) % 1.0 if back else real
                    back = 0.0
                    frozen_val = None
        f.values["CarIdxLapDistPct"] = pct
        eng.update(f)
        if i % 6 == 0 and t > 25:
            true_p.append(float(sim.prog[car]))
            shown.append(float(eng.est_progress(t)[car]))
    return np.array(true_p), np.array(shown)


def test_packet_loss_does_not_jump():
    sim = SimRace(n_cars=10, events=False)
    eng = TimingEngine()
    eng.set_session(sim.model)
    car = 4
    tp, sp = _laggy(sim, eng, 120, car)
    m = sim.track_m
    step = np.diff(sp) * m  # shown movement per 0.1 s
    real_step = np.diff(tp) * m
    # never goes backwards visibly and never jumps far ahead of the real movement
    assert step.min() > -3.0, step.min()
    assert np.max(step - real_step) < 25.0, np.max(step - real_step)
    # and stays close to where the car really is
    off = (sp - tp + 0.5) % 1.0 - 0.5  # engine counts laps its own way
    assert np.percentile(np.abs(off - np.median(off)) * m, 95) < 25.0


def test_grid_order_before_the_start():
    """Lining up after qualifying: standings follow the starting grid, not car numbers / track position."""
    from lth_timing.engine import STATE_RACING
    from lth_timing.sessioninfo import build_model
    sim = SimRace(n_cars=8, events=False)
    grid = [5, 2, 7, 0, 3, 1, 6, 4]  # CarIdx in starting order
    sim.model.grid = {c: i + 1 for i, c in enumerate(grid)}
    eng = TimingEngine()
    eng.set_session(sim.model)
    for _ in range(60 * 5):
        f = sim.step()
        f.values["SessionState"] = STATE_RACING - 1  # parade / pace laps
        f.values["CarIdxPosition"] = np.zeros(64, dtype=np.int32)  # not set yet while gridding
        eng.update(f)
    order = [r.idx for r in sorted(eng.snapshot().cars, key=lambda r: r.pos)]
    assert order[:8] == grid
    # parsing: QualifyResultsInfo positions are 0-based
    m = build_model({"QualifyResultsInfo": {"Results": [{"Position": 0, "CarIdx": 3}, {"Position": 1, "CarIdx": 9}]},
                     "DriverInfo": {"Drivers": []}})
    assert m.grid == {3: 1, 9: 2}


def test_wheel_photo_fits_at_any_angle(qapp):
    """Wide wheel photos must not be cut off by the widget while turning."""
    import math
    from lth_overlays.registry import wheel_files
    from lth_overlays.widgets.wheel import ImageWheel
    for name, path in wheel_files().items():
        w = ImageWheel(path)
        pm = w.pixmap(100.0, 1.0)
        assert math.hypot(pm.width(), pm.height()) <= 100 * 1.05 + 2, name


def test_radar_side_car_is_smooth(qapp):
    """Blind spot block follows the car smoothly at frame rate (live positions + light smoothing)."""
    import numpy as np
    from lth_overlays.widgets.race import RadarWidget
    from types import SimpleNamespace
    w = SimpleNamespace(cfg={"range": 20}, _near_idx=(1,), _me=0, _L=4000.0, _sm={}, SMOOTH_S=RadarWidget.SMOOTH_S)
    rng = np.random.default_rng(1)
    shown, true = [], []
    for i in range(240):  # 4 s at 60 Hz, car 1 slowly passing from -6 m to +6 m with pct jitter
        d = -6.0 + 12.0 * i / 239
        pct = np.array([0.5, 0.5 + (d + rng.normal(0, 0.6)) / 4000.0])
        out = RadarWidget._live(w, pct, i / 60)
        shown.append(out[0])
        true.append(d)
    shown, true = np.array(shown), np.array(true)
    assert np.abs(np.diff(shown)).max() < 0.35  # no jumps between frames
    assert np.abs(shown[30:] - true[30:]).max() < 1.0  # still where the car is


def test_profile_name_is_mine_not_the_camera_car():
    """Watching another car (garage / replay): the profile chip kept showing that driver's name."""
    sim = SimRace(n_cars=6, events=False)
    eng = TimingEngine()
    eng.set_session(sim.model)
    mine = sim.model.drivers[sim.model.driver_car_idx].name
    other = next(i for i in sim.model.drivers if i != sim.model.driver_car_idx)
    for _ in range(120):
        f = sim.step()
        f.values["IsOnTrack"] = False
        f.values["CamCarIdx"] = other
        eng.update(f)
    snap = eng.snapshot()
    assert snap.me == other  # data shown for the camera car
    assert snap.driver_name == mine  # but the profile is still me
