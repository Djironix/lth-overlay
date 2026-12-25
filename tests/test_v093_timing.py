"""v0.9.3: laikų variklio klaidų regresijos testai."""
import math
import os
import sys

import pytest  # noqa: F401

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ---------------------------------------------------------------- 14: laikų formatas
def test_lap_time_rounds_before_splitting():
    from lth_timing.engineer import fmt_lap
    from lth_timing.fmt import lap_time
    from lth_timing.telemetry import fmt
    assert lap_time(119.9996) == fmt(119.9996) == fmt_lap(119.9996) == "2:00.000"
    assert lap_time(83.456) == "1:23.456" and lap_time(83.44, 1) == "1:23.4" and lap_time(83.6, 0) == "1:24"
    assert lap_time(59.96, 1) == "1:00.0" and lap_time(3725.5) == "1:02:05.500" and lap_time(3599.9999) == "1:00:00.000"
    assert lap_time(59.12) == "0:59.120" and lap_time(59.12, minutes=False) == fmt(59.12) == "59.120"
    for bad in (None, math.nan, math.inf, -1.0, 0, "x"):
        assert lap_time(bad) == "" and fmt(bad) == "–" and fmt_lap(bad) == "-"
