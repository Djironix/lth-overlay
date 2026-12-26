"""Sąsajos klaidų žurnalas (ui.log) ir trumpi pranešimai vartotojui iš bet kurios gijos.

Funkcijos pačios niekada nemeta klaidos. Pasikartojanti klaida (pvz. 60 kartų per sekundę) rašoma
kartą per REPEAT_S; failas neauga virš MAX_BYTES (senasis lieka ui.log.old).
"""
from __future__ import annotations

import os
import threading
import time
import traceback

MAX_BYTES = 300_000
REPEAT_S = 600.0
MAX_KEYS = 500

_lock = threading.Lock()
_seen = {}  # raktas -> [kada paskutinį kartą įrašyta, kiek kartų praleista]
_told = set()  # apie ką vartotojui jau pranešta (kartą per paleidimą)
_notices = []  # laukia, kol UI gija parodys (app._show_notices)


def _write(text: str):
    try:
        from .config import app_dir
        path = os.path.join(app_dir(), "ui.log")
        with _lock:
            if os.path.exists(path) and os.path.getsize(path) > MAX_BYTES:
                os.replace(path, path + ".old")
            with open(path, "a", encoding="utf-8", errors="replace") as fh:
                fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
    except Exception:  # noqa: BLE001 - žurnalas neturi nulaužti to, kas į jį rašo
        pass


def log_once(key: str, text):
    """Įrašo klaidą; ta pati (key) vėl rašoma tik po REPEAT_S. text - eilutė arba funkcija, kuri ją sukuria."""
    now = time.monotonic()
    with _lock:
        hit = _seen.get(key)
        if hit is not None and now - hit[0] < REPEAT_S:
            hit[1] += 1
            return
        if len(_seen) >= MAX_KEYS:
            _seen.clear()
        skipped = hit[1] if hit is not None else 0
        _seen[key] = [now, 0]
    try:
        text = str(text() if callable(text) else text)
    except Exception:  # noqa: BLE001
        text = key
    _write(text + (f"\n(repeated {skipped} more times)" if skipped else ""))


def log_exc(key: str, what: str):
    """Kaip log_once, su dabartinės klaidos aprašu (kviesti iš except)."""
    log_once(key, lambda: f"{what}\n{traceback.format_exc()}")


def notice(key: str, text: str):
    """Trumpas pranešimas vartotojui, kartą per paleidimą."""
    with _lock:
        if key in _told:
            return
        _told.add(key)
        _notices.append(text)
    _write(text)


def take_notices() -> list:
    with _lock:
        out = list(_notices)
        _notices.clear()
    return out
