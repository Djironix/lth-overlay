"""Vartotojo duomenų failai: skaitymas, kai failą trumpam užrakina antivirusas, ir atominis rašymas."""
from __future__ import annotations

import os
import time

RETRY_S = (0.05, 0.1, 0.2, 0.3, 0.4)  # iš viso apie 1 s


def retry(fn, waits=RETRY_S):
    """fn(); užrakinus failą (OSError) bandoma dar po kiekvienos pauzės. Failo nėra - iškart FileNotFoundError."""
    for wait in (*waits, None):
        try:
            return fn()
        except FileNotFoundError:
            raise
        except OSError:
            if wait is None:
                raise
            time.sleep(wait)


def read_retry(path: str, waits=RETRY_S) -> bytes:
    def read():
        with open(path, "rb") as fh:
            return fh.read()
    return retry(read, waits)


def write_atomic(path: str, data, sync: bool = True):
    """Rašo į laikiną failą ir pakeičia: pusiau įrašyto failo nelieka. sync - dingus elektrai neliks
    tuščio (nuliais užpildyto) failo, bet lėtame diske tai trunka."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
        if sync:
            fh.flush()
            os.fsync(fh.fileno())
    os.replace(tmp, path)


def set_aside(path: str) -> bool:
    """Sugadintas failas paliekamas kaip <vardas>.bad, kad duomenys nedingtų be pėdsako."""
    try:
        os.replace(path, path + ".bad")
        return True
    except OSError:
        return False
