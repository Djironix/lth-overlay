"""Laikų formatai - vieni visai programai."""
from __future__ import annotations

import math


def lap_time(t, digits: int = 3, *, minutes: bool = True) -> str:
    """83.456 -> „1:23.456“, 3725.5 -> „1:02:05.500“. Negaliojantis laikas (None, NaN, inf, <= 0) -> „“.

    Pirma apvalinama, tada dalinama į minutes: 119.9996 yra „2:00.000“, ne „1:60.000“.
    minutes=False: trumpiau nei minutė rodoma be „0:“ („59.960“)."""
    try:
        t = float(t)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(t) or t <= 0:
        return ""
    whole, _, frac = f"{t:.{max(0, digits)}f}".partition(".")
    frac = f".{frac}" if frac else ""
    m, s = divmod(int(whole), 60)
    if m >= 60:
        return f"{m // 60}:{m % 60:02d}:{s:02d}{frac}"
    return f"{m}:{s:02d}{frac}" if m or minutes else f"{s}{frac}"


def hour_minute(sec: float) -> str:
    """Paros laikas sekundėmis -> „14:05“."""
    sec = int(sec) % 86400
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}"
