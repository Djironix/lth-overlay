"""iRacing shared memory skaitytuvas (tik Windows).

Efektyvumas:
- laukiame iRacing signalo „nauji duomenys“ (WaitForSingleObject), o ne sukam ciklo;
- kiekvieną kadrą nukopijuojame vieną buferį (kelis KB) į iš anksto paruoštą
  masyvą ir skaitome tik reikalingus kintamuosius per numpy vaizdus (be kopijų);
- sesijos YAML parsinamas tik kai pasikeičia, atskiroje gijoje.
"""
from __future__ import annotations

import codecs
import ctypes
import mmap
import re
import struct
import sys
import threading
import time

import numpy as np

from .frame import ALL_VARS, DC_PREFIX, MAX_CARS, Frame
from .sessioninfo import build_model, parse_yaml

MEMMAP_NAME = "Local\\IRSDKMemMapFileName"
EVENT_NAME = "Local\\IRSDKDataValidEvent"
MEMMAP_SIZE = 1164 * 1024
STATUS_CONNECTED = 1
STALE_S = 15.0  # tiek laiko be naujo kadro - iRacing nulūžo ar užstrigo (veikdamas jis rašo 60 kartų per sekundę)

_HEADER = struct.Struct("<10i2i")  # ver..bufLen, pad[2]
_VARBUF = struct.Struct("<4i")  # tickCount, bufOffset, pad[2]
_VARHDR = struct.Struct("<3i?3x32s64s32s")
_NP_TYPES = {0: np.uint8, 1: np.bool_, 2: np.int32, 3: np.uint32, 4: np.float32, 5: np.float64}

SYNCHRONIZE = 0x00100000
FILE_MAP_READ = 0x0004


# Reikšmė tuščioms vietoms, kai iRacing masyvas trumpesnis už MAX_CARS
_CAR_FILL = {"CarIdxLapDistPct": -1.0, "CarIdxLap": -1, "CarIdxLapCompleted": -1, "CarIdxTrackSurface": -1,
             "CarIdxTrackSurfaceMaterial": -1,
             "CarIdxLastLapTime": -1.0, "CarIdxBestLapTime": -1.0}


def fit_car_array(name: str, arr: np.ndarray) -> np.ndarray:
    """iRacing CarIdx masyvo ilgis keičiasi (64 -> 72 ...). Pritaikom prie MAX_CARS."""
    if len(arr) == MAX_CARS:
        return arr
    out = np.full(MAX_CARS, _CAR_FILL.get(name, 0), dtype=arr.dtype)
    n = min(len(arr), MAX_CARS)
    out[:n] = arr[:n]
    return out



_MOJI = ("Ã", "Ä", "Å", "Â")
_LOST = "\x81\x8d\x8f\x90\x9d"  # baitai, kurių cp1252 neturi: iRacing juos palieka kaip yra (č = "Ä" + 0x8D)
# YAML draudžiami valdymo simboliai: vienas toks varde numuštų visos sesijos skaitymą
_BAD_YAML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f]")


# „Ä“ + prarastas baitas po balsės - č (Petkevič, Kačinskas): ā po balsės nebūna, Đ - tik vardo pradžioje.
# Kitur (Jānis, Đurić) neaišku, kuri raidė dingo, todėl nespėjam.
_LOST_C = re.compile("(?<=[aeiouyąęėįųūāēīAEIOUY])Ä\ufffd")


def repair_text(s: str) -> str:
    """Pataiso vardus, išsaugotus 0.7.0 ir senesnių versijų (UTF-8, perskaitytas kaip cp1252):
    "Å½iÅ«raitis" -> "Žiūraitis". Tikri vardai (pvz. "Åsa") nepakinta: grįžtama tik jei gaunasi teisingas UTF-8."""
    if not isinstance(s, str) or s.isascii() or not any(m in s for m in _MOJI):
        return s
    if _LOST_C.search(s):  # iki 0.9.2 išsaugoti vardai; „č“ jau tikra raidė, tad likusias dalis taisom atskirai
        return "č".join(repair_text(x) for x in _LOST_C.split(s))
    out = bytearray()
    for ch in s:
        if ch == "\ufffd":  # baitas prarastas (cp1252 neturi 0x81/0x8D/0x8F/0x90/0x9D) - neatspėsi
            return s
        if "\x80" <= ch <= "\x9f":  # baitas, paliktas kaip yra (č = "Ä" + 0x8D)
            out.append(ord(ch))
            continue
        try:
            out += ch.encode("cp1252")
        except UnicodeEncodeError:
            return s
    try:
        fixed = out.decode("utf-8")
    except UnicodeDecodeError:
        return s
    return fixed if fixed != s else s


def repair(obj):
    """repair_text visiems tekstams (ir raktams) JSON struktūroje."""
    if isinstance(obj, str):
        return repair_text(obj)
    if isinstance(obj, list):
        return [repair(x) for x in obj]
    if isinstance(obj, dict):
        return {repair_text(k) if isinstance(k, str) else k: repair(v) for k, v in obj.items()}
    return obj


def clean_yaml(text: str) -> str:
    """Sesijos tekstas prieš YAML skaitymą: dvigubai užkoduotos raidės (eilutė po eilutės) ir valdymo simboliai."""
    if any(m in text for m in _MOJI):
        text = "\n".join(repair_text(ln) for ln in text.split("\n"))
    return _BAD_YAML.sub("", text)


def _bad_byte(e):
    """Netinkamas UTF-8 baitas - tik jis (ne visas tekstas) skaitomas kaip Windows-1252."""
    if not isinstance(e, UnicodeDecodeError):
        raise e
    b, nxt = e.object[e.start], e.object[e.start + 1:e.start + 2]
    if b in (0xC4, 0xC5) and nxt in (b"", b"\n", b"\r", b'"'):
        return "", e.start + 1  # iRacing nukirpo vardą per vidurį raidės - pusės raidės nerodom
    return (chr(b) if chr(b) in _LOST else bytes([b]).decode("cp1252")), e.start + 1


codecs.register_error("lth-cp1252", _bad_byte)


def decode_session(raw: bytes) -> str:
    """Sesijos YAML tekstas. Nuo 2026 S4 iRacing jį rašo UTF-8 (lietuviškos raidės vardų laukuose); senesni įrašai -
    Windows-1252. Pasitaiko ir abiejų viename tekste (vienas netinkamas baitas svetimame varde ar setup'o
    pavadinime): iki 0.9.2 dėl jo visas tekstas buvo skaitomas kaip cp1252 ir dingdavo visų „č“."""
    return raw.split(b"\0", 1)[0].decode("utf-8", errors="lth-cp1252")


class LiveSource:
    """Teikia telemetrijos kadrus iš veikiančio iRacing."""

    min_interval_supported = True

    def __init__(self):
        if sys.platform != "win32":
            raise RuntimeError("iRacing telemetrija pasiekiama tik Windows")
        self._k32 = ctypes.windll.kernel32
        self._k32.OpenEventW.restype = ctypes.c_void_p
        self._k32.OpenFileMappingW.restype = ctypes.c_void_p
        self._k32.OpenFileMappingW.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p)
        self._k32.CloseHandle.argtypes = (ctypes.c_void_p,)
        self._k32.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        self._mm = None
        self._event = None
        self._buf = None  # vietinė vieno kadro kopija
        self._views = {}
        self._layout_key = None
        self._session_update = -1
        self._parse_fails = 0
        self._parse_after = 0.0  # nepavykus perskaityti sesijos - kada bandyti vėl
        self.session = None  # SessionModel
        self._parsing = False
        self._lock = threading.Lock()
        self._last_return = 0.0
        self._tick = None  # paskutinio kadro numeris ir kada jis pasikeitė
        self._tick_t = 0.0

    # ---- prisijungimas ----
    def _connect(self) -> bool:
        """Prisijungia TIK jei iRacing jau veikia.

        Svarbu: Python mmap su vardu, kai tokios atminties nėra, SUKURIA tuščią
        bloką tuo vardu. Jei overlay startuoja anksčiau už iRacing (paleidimas su
        Windows), tas tuščias blokas užimtų vardą: mes niekada negautume duomenų,
        o iRacing negalėtų normaliai paskelbti telemetrijos. Todėl pirmiausia
        tikriname, ar iRacing sukurti objektai egzistuoja."""
        if self._mm is not None and self._event is not None:
            return True
        if self._event is None:
            h = self._k32.OpenEventW(SYNCHRONIZE, False, EVENT_NAME)
            if not h:
                return False
            self._event = h
        if self._mm is None:
            probe = self._k32.OpenFileMappingW(FILE_MAP_READ, False, MEMMAP_NAME)
            if not probe:
                self._release()
                return False
            self._k32.CloseHandle(ctypes.c_void_p(probe))
            try:
                self._mm = mmap.mmap(-1, MEMMAP_SIZE, MEMMAP_NAME, access=mmap.ACCESS_READ)
            except OSError:
                self._release()
                return False
        return True

    def _release(self):
        """Paleidžia iRacing atminties rankenas, kad iRacing galėtų pasileisti iš naujo."""
        if self._mm is not None:
            try:
                self._mm.close()
            except (BufferError, ValueError):
                pass
            self._mm = None
        if self._event:
            self._k32.CloseHandle(ctypes.c_void_p(self._event))
            self._event = None
        self._layout_key = None
        self._session_update = -1
        self.session = None

    def close(self):
        self._release()

    @property
    def connected(self) -> bool:
        if self._mm is None:
            return False
        status = struct.unpack_from("<i", self._mm, 4)[0]
        return status & STATUS_CONNECTED == STATUS_CONNECTED

    # ---- kintamųjų išdėstymas ----
    def _build_layout(self, num_vars: int, var_offset: int, buf_len: int):
        self._buf = np.zeros(buf_len, dtype=np.uint8)
        self._views = {}
        self._dc_names = []
        wanted = {name: dt for name, dt in ALL_VARS}
        for i in range(num_vars):
            vtype, off, count, _, name, _, _ = _VARHDR.unpack_from(self._mm, var_offset + i * _VARHDR.size)
            name = name.split(b"\0", 1)[0].decode("latin-1")
            # "dc*" (stabdžių balansas, TC, ABS...) - kiekviena mašina turi savo, imame visus skaliarus
            is_dc = name.startswith(DC_PREFIX) and count == 1
            if name not in wanted and not is_dc:
                continue
            dt = _NP_TYPES.get(vtype)
            if dt is None:
                continue
            view = np.frombuffer(self._buf, dtype=dt, count=count, offset=off)
            self._views[name] = view  # skaliarai paimami [0]
            if is_dc:
                self._dc_names.append(name)
        self._scalar = {n for n in self._views if not n.startswith("CarIdx")}

    # ---- kadrai ----
    def wait_frame(self, timeout_ms: int = 100, min_interval_s: float = 0.0):
        """Grąžina Frame, kai iRacing paskelbia naujus duomenis, arba None.

        min_interval_s: miegam tiek nuo paskutinio kadro, kad nepabustume
        60 kartų per sekundę, kai variklis vis tiek skaičiuoja 20 Hz."""
        if not self._connect():
            time.sleep(1.0)  # iRacing neveikia - miego režimas
            return None
        rest = self._last_return + min_interval_s - time.perf_counter()
        if rest > 0.002:
            time.sleep(rest)
        self._k32.WaitForSingleObject(ctypes.c_void_p(self._event), timeout_ms)  # atleidžia GIL
        if not self.connected:
            self._release()  # iRacing užsidarė - atleidžiam, kad kitas paleidimas prisijungtų iš naujo
            return None
        mm = self._mm
        hdr = _HEADER.unpack_from(mm, 0)
        _, _, _, si_update, si_len, si_off, num_vars, var_off, num_buf, buf_len = hdr[:10]
        key = (num_vars, var_off, buf_len)
        if key != self._layout_key:
            self._build_layout(num_vars, var_off, buf_len)
            self._layout_key = key
        # iRacing nulūžus jo atmintis lieka (ją laiko mūsų rankena) su „connected“: be šito overlay'ai su senais
        # duomenimis liktų ekrane, o jei įvykis liko signalinis - gija suktųsi be pertraukos
        newest = max(_VARBUF.unpack_from(mm, _HEADER.size + i * _VARBUF.size)[0] for i in range(num_buf))
        now = time.monotonic()
        if newest != self._tick:
            self._tick, self._tick_t = newest, now
        else:
            if now - self._tick_t > STALE_S:
                self._release()
            else:
                time.sleep(0.005)
            return None
        for _ in range(3):  # naujausias buferis; jei iRacing jį perrašė kopijuojant - imam vėl naujausią
            bufs = [_VARBUF.unpack_from(mm, _HEADER.size + i * _VARBUF.size) for i in range(num_buf)]
            i = max(range(num_buf), key=lambda k: bufs[k][0])
            tick, off = bufs[i][:2]
            self._buf[:] = np.frombuffer(mm, dtype=np.uint8, count=buf_len, offset=off)
            if _VARBUF.unpack_from(mm, _HEADER.size + i * _VARBUF.size)[0] == tick:
                break
        else:
            return None  # tik sumaišytas kadras (pusė seno, pusė naujo) - geriau palaukti kito
        if si_update != self._session_update and not self._parsing and time.monotonic() >= self._parse_after:
            self._session_update = si_update
            raw = bytes(mm[si_off:si_off + si_len])
            self._parsing = True
            threading.Thread(target=self._parse_session, args=(raw, si_update), daemon=True).start()
        values = {"_dc": self._dc_names}
        for name, view in self._views.items():
            values[name] = view[0].item() if name in self._scalar else fit_car_array(name, view.copy())
        self._last_return = time.perf_counter()
        return Frame(values)

    def _parse_session(self, raw: bytes, update: int):
        try:
            # iRacing kartais siunčia vardus dvigubai užkoduotus ("Å½iÅ«raitis" net UTF-8 faile) - taisom kiekvieną tekstą
            model = build_model(repair(parse_yaml(clean_yaml(decode_session(raw)))), update)
            with self._lock:
                self.session = model
            self._parse_fails = 0
        except Exception:  # sugadintas ar pusiau įrašytas YAML: dar 3 bandymai kas 2 s, tada - kitas atnaujinimas
            self._parse_fails += 1
            self._parse_after = time.monotonic() + 2.0
            if self._parse_fails % 4:
                self._session_update = -1
        finally:
            self._parsing = False

    def raw_session_yaml(self) -> str:
        if self._mm is None:
            return ""
        hdr = _HEADER.unpack_from(self._mm, 0)
        si_len, si_off = hdr[4], hdr[5]
        return decode_session(bytes(self._mm[si_off:si_off + si_len]))
