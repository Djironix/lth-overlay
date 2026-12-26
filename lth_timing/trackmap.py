"""Trasos žemėlapis iš savo mašinos greičio ir krypties.

iRacing telemetrijoje trasos formos nėra, todėl ją „nubrėžiame“ patys:
x += v·sin(kryptis)·dt, y -= v·cos(kryptis)·dt. Po pilno rato uždarymo paklaida tolygiai paskirstoma.

Pirmas švarus ratas iškart rodomas, bet žemėlapis tobulinamas toliau: įrašoma iki REFINE_LAPS ratų ir
kiekvienam trasos taškui imama mediana (2 ratai - lygesnis iš jų). Taip padangų šildymo „zigzagai“,
pace ratai ar vienas išvažiavimas nesugadina formos. Išsaugoma %APPDATA%\\LTH Overlays\\maps\\<trasa>.json
su ratų skaičiumi; seni (0.7.0 ir anksčiau, vieno rato) žemėlapiai patobulinami automatiškai.
"""
from __future__ import annotations

import json
import math
import os

import numpy as np

BINS = 400
on_error = None  # programa čia įdeda savo žurnalą: on_error(raktas, tekstas)
REFINE_LAPS = 5  # tiek ratų mediana = galutinis žemėlapis (atlaiku net 2 blogiems ratams)


class TrackMap:
    def __init__(self, folder: str | None):
        self.folder = folder
        self.key = None
        self.points = None  # np.ndarray (BINS, 2), normalizuota 0..1
        self.laps_used = 0  # iš kiek ratų sudarytas žemėlapis
        self._laps = []  # šios sesijos švarūs ratai (BINS, 2) metrais
        self.recording = False
        self.progress = 0.0  # kiek rato surinkta (0..1)
        self._reset_lap()

    def _reset_lap(self):
        self._xy = np.full((BINS, 2), np.nan)
        self._x = self._y = 0.0
        self._last_t = None
        self._last_pct = None
        self._ok = False
        self.progress = 0.0
        self._partial_n = 0
        self._partial_cache = None

    def _path(self, key):
        return os.path.join(self.folder, f"{key}.json") if self.folder else None

    def set_track(self, key: str):
        if key == self.key:
            return
        self.key = key
        self.points = None
        self.laps_used = 0
        self._laps = []
        self._reset_lap()
        p = self._path(key)
        if p and os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as fh:
                    data = json.load(fh)
                pts = np.asarray(data["pts"], dtype=float)
                if pts.shape == (BINS, 2):
                    self.points = pts
                    self.laps_used = int(data.get("laps", 1))
            except (OSError, ValueError, KeyError, TypeError) as e:  # įrašys iš naujo
                self.points = None
                self._report("trackmap_read", f"track map {key} could not be read: {e!r}")

    @staticmethod
    def _report(key: str, text: str):
        if on_error is not None:
            on_error(key, text)

    def forget(self):
        """Ištrina žemėlapį (įrašys iš naujo)."""
        p = self._path(self.key) if self.key else None
        if p and os.path.exists(p):
            try:
                os.remove(p)
            except OSError as e:
                self._report("trackmap_forget", f"old track map {self.key} not deleted: {e}")
        self.points = None
        self.laps_used = 0
        self._laps = []
        self._reset_lap()

    @property
    def refining(self) -> bool:
        """Žemėlapis jau rodomas, bet dar renkami ratai, kad būtų tikslesnis (tyliai, be „Recording“)."""
        return self.points is not None and self.laps_used < REFINE_LAPS

    def update(self, f, t: float):
        """Kviečiama variklio dažniu. Įrašo tik kol žemėlapio dar nėra.

        Atlaidu: sustojimas, lėtas važiavimas ar boksų gatvė ratų nebenutraukia (padėtis skaičiuojama toliau,
        tik boksų gatvėje taškai nerašomi). Iš naujo pradedama tik po teleporto (reset, tow) ar trūkio duomenyse."""
        if self.key is None or (self.points is not None and not self.refining):
            self.recording = False
            return
        pct, v, yaw = f.LapDistPct, f.Speed, f.YawNorth
        usable = bool(f.IsOnTrack and pct is not None and v is not None and yaw is not None and 0.0 <= pct <= 1.0)
        if not usable:
            self.recording = False
            self._reset_lap()
            return
        self.recording = self.points is None
        if self._last_t is None:
            self._last_t, self._last_pct = t, pct
            return
        dt = t - self._last_t
        jump = abs(pct - self._last_pct)
        wrap = self._last_pct > 0.9 and pct < 0.1
        if dt <= 0 or dt > 0.4 or (jump > 0.05 and not wrap and jump < 0.95):  # trūkis / teleportas
            self._reset_lap()
            self._last_t, self._last_pct = t, pct
            return
        v = max(0.0, float(v))
        self._x += v * math.sin(yaw) * dt
        self._y -= v * math.cos(yaw) * dt
        self._last_t = t
        if wrap:
            if self._ok:
                self._finish()
                return
            # rato pradžia: skaičiuojam nuo linijos
            self._xy[:] = np.nan
            self._x = self._y = 0.0
            self._ok = True
            self._partial_n = 0
            self._partial_cache = None
        self._last_pct = pct
        if self._ok and not f.OnPitRoad and v > 1.0:
            b = min(BINS - 1, int(pct * BINS))
            if np.isnan(self._xy[b, 0]):
                self._xy[b] = (self._x, self._y)
                self._partial_n += 1
            self.progress = float(self._partial_n / BINS)

    def partial(self):
        """Kol įrašoma: jau nubrėžta trasos dalis (BINS, 2), normalizuota 0..1, NaN - dar nevažiuota.
        Kopija daroma tik kas ~1 % rato, kad momentinė nuotrauka (snapshot) nebūtų brangi."""
        if self.points is not None or not self._ok or self._partial_n < 8:
            return None
        if self._partial_cache is not None and self._partial_cache[0] == self._partial_n // 4:
            return self._partial_cache[1]
        xy = self._xy.copy()
        have = ~np.isnan(xy[:, 0])
        lo, hi = xy[have].min(axis=0), xy[have].max(axis=0)
        span = max(float((hi - lo).max()), 1.0)
        out = (xy - lo) / span
        out += (1 - (hi - lo) / span) / 2
        self._partial_cache = (self._partial_n // 4, out)
        return out

    def _finish(self):
        xy = self._xy
        have = ~np.isnan(xy[:, 0])
        if have.mean() < 0.9:
            self._reset_lap()
            return
        idx = np.arange(BINS)
        for k in (0, 1):  # užpildom spragas
            xy[:, k] = np.interp(idx, idx[have], xy[have, k])
        # uždarymo paklaida: pabaiga turi sutapti su pradžia
        end = np.array([self._x, self._y])
        err = end - xy[0]
        xy = xy - np.outer(idx / BINS, err)
        lo, hi = xy.min(axis=0), xy.max(axis=0)
        span = max(hi[0] - lo[0], hi[1] - lo[1])
        closing = float(np.hypot(*err))
        self._reset_lap()
        self._ok = True  # kitas ratas prasideda iškart (linija ką tik kirsta)
        self._xy[:] = np.nan
        if span < 50 or closing > span * 0.25:  # per maža trasa / per didelė paklaida - ratas netinka
            return
        self._laps.append(xy - xy.mean(axis=0))
        del self._laps[:-7]
        self._rebuild()

    @staticmethod
    def roughness(xy) -> float:
        """Kiek kreivas kelias: vidutinis antrasis skirtumas / žingsnis. Zigzagai (padangų šildymas) jį didina."""
        d2 = np.roll(xy, -1, axis=0) - 2 * xy + np.roll(xy, 1, axis=0)
        step = np.linalg.norm(np.roll(xy, -1, axis=0) - xy, axis=1).mean()
        return float(np.linalg.norm(d2, axis=1).mean() / max(step, 1e-6))

    @staticmethod
    def combine(laps: list):
        """Keli ratai -> vienas kelias: 1 ratas - jis pats, 2 - lygesnis, 3+ - kiekvieno taško mediana.
        Pabaigoje švelnus išlyginimas (3 taškai) - lieka visi posūkiai, dingsta smulkus triukšmas."""
        if len(laps) == 1:
            xy = laps[0]
        elif len(laps) == 2:
            xy = min(laps, key=TrackMap.roughness)
        else:
            xy = np.median(np.stack(laps), axis=0)
        return (np.roll(xy, 1, axis=0) + 2 * xy + np.roll(xy, -1, axis=0)) / 4.0

    def _rebuild(self):
        n = len(self._laps)
        if self.points is not None and n <= max(1, self.laps_used):
            return  # išsaugotas žemėlapis iš tiek pat ar daugiau ratų - geresnis arba toks pat, nekeičiam
        xy = self.combine(self._laps)
        lo, hi = xy.min(axis=0), xy.max(axis=0)
        span = max(hi[0] - lo[0], hi[1] - lo[1])
        pts = (xy - lo) / span
        pts += (1 - (hi - lo) / span) / 2  # centruojam
        self.points = pts
        self.laps_used = n
        self.recording = False
        p = self._path(self.key)
        if p:
            try:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p + ".tmp", "w", encoding="utf-8") as fh:
                    json.dump({"key": self.key, "bins": BINS, "laps": n, "pts": np.round(pts, 5).tolist()}, fh)
                os.replace(p + ".tmp", p)  # pusiau įrašyto žemėlapio nelieka
            except OSError as e:
                self._report("trackmap_save", f"track map {self.key} not saved: {e}")

    def position(self, pct: float):
        """Taškas žemėlapyje pagal rato dalį (0..1)."""
        if self.points is None or not math.isfinite(pct):
            return None
        x = (pct % 1.0) * BINS
        i = int(x) % BINS
        j = (i + 1) % BINS
        k = x - int(x)
        return self.points[i] * (1 - k) + self.points[j] * k


def bundled(name: str):
    """Programos kartu pateikiamas trasos kontūras (BINS, 2) - demo / peržiūrai. None, jei nėra."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lth_overlays", "data",
                        "tracks", f"{name}.json")
    try:
        with open(path, encoding="utf-8") as fh:
            pts = np.asarray(json.load(fh)["pts"], dtype=float)
        return pts if pts.shape == (BINS, 2) else None
    except (OSError, ValueError, KeyError):
        return None
