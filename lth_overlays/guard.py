"""Apsauga: programa niekada neturi pakenkti žmogaus kompiuteriui ar žaidimui.

Kas čia yra:
- RunMarker  - run.json: ar praėję paleidimai baigėsi tvarkingai. Kelis kartus iš eilės nulūžus per pirmą minutę -
               saugus režimas (be overlay'ų, OBS serverio ir WebEngine), o paleista su Windows iškart užsidaro;
- Guard.tick - kas sekundę UI gijoje: atmintis, GDI / USER objektai, rankenos, gijos, CPU. Minkšta riba - atlaisvinam
               podėlius; kieta riba, kuri laikosi, - išjungiam Studio, tada OBS serverį, tada tvarkingai užsidarom;
- _watch     - maža gija: jei UI gija nustoja veikti, overlay'ai liktų ant žaidimo amžinai. Po FREEZE_LOG_S
               surašom visų gijų būseną į crash.log, po FREEZE_EXIT_S (kai overlay'ai matomi) procesas baigiamas;
- limit_own_memory (win32) - Windows Job Object riba, jei atmintis augtų greičiau, nei spėtume pastebėti;
- diskas     - likus < DISK_LOW_MB ratai ir žurnalai neberašomi; mūsų pačių senų ratų failai turi viršutinę ribą;
- WebEngine  - nulūžus Studio puslapiui bandom dar kartą, antrą kartą - uždarom (jokio rato).

Taisyklės: kiekvienas veiksmas įvyksta tik po kelių matavimų iš eilės; ribos daug didesnės nei įprastas naudojimas
(matavimai - prie LIMITS); klaida pačioje apsaugoje niekada nesustabdo programos.
"""
from __future__ import annotations

import faulthandler
import json
import os
import re
import shutil
import sys
import threading
import time
from collections import namedtuple

from . import win32

# (minkšta riba, kieta riba). Įprastai (Windows CI, demo, visi valdikliai + visi OBS šaltiniai + Studio): žr. testą
# tools/smoke_windows.py - jis krenta, jei programa pasiekia bent pusę minkštos ribos.
LIMITS = {
    "mem_mb": (900.0, 1600.0),
    "gdi": (3000, 6000),  # Windows leidžia 10 000 procesui
    "user": (3000, 6000),
    "handles": (5000, 20000),
    "threads": (120, 400),  # Python gijos
}
JOB_LIMIT_MB = 3072  # Windows riba šiam procesui; virš kietos ribos, kad pirmiau spėtų tvarkingas kelias
WEB_LIMIT_MB = 3000.0  # visi QtWebEngineProcess kartu: daugiau - uždarom tik Studio / peržiūrą
HARD_HOLD_S = 20  # tiek sekundžių iš eilės virš kietos ribos prieš kiekvieną žingsnį
SOFT_EVERY_S = 300
COMMIT_LOW_MB = 400.0
CPU_HIGH, CPU_HOLD_S = 180.0, 120  # % vieno branduolio

FREEZE_LOG_S = 10.0
FREEZE_EXIT_S = 30.0  # overlay'ai matomi
FREEZE_EXIT_IDLE_S = 180.0  # nieko neuždengia - laukiam ilgai (lėtas diskas, antivirusas)
EXIT_DEADLINE_S = 8.0

STABLE_S = 60.0  # tiek išveikus paleidimas laikomas pavykusiu
SAFE_AT = 3  # tiek taškų iš eilės: programos lūžis - 1, kartu dingęs kompiuteris - 2

DISK_LOW_MB, DISK_OK_MB = 500.0, 700.0
SESSIONS_MAX_MB = 1024.0
CLEAN_EVERY_S = 6 * 3600.0
STALE_PART_S = 24 * 3600.0
LOG_MAX = 500_000
CRASH_LOG_MAX = 1_000_000

RUN_FILE, TRIAL_FILE = "run.json", os.path.join("updates", "trial.json")


# ---------------------------------------------------------------- žurnalai su riba
class _Log:
    """guard.log: failas iki LOG_MAX (+ vienas .old), ta pati eilutė iš eilės - ne daugiau kaip kartą per REPEAT_S,
    iš viso ne daugiau kaip PER_MIN įrašų per minutę. (ui.log tą patį daro pats - log.py.)"""

    PER_MIN, REPEAT_S = 30, 60.0

    def __init__(self):
        self._lock = threading.Lock()
        self._last = {}  # failas -> (tekstas, kada, praleista)
        self._recent = {}  # failas -> paskutinės minutės įrašų laikai
        self.disk_low = False

    def write(self, path: str, text: str):
        now = time.monotonic()
        with self._lock:
            last, t, skipped = self._last.get(path, (None, 0.0, 0))
            recent = [x for x in self._recent.get(path, ()) if now - x < 60.0]
            if self.disk_low or (text == last and now - t < self.REPEAT_S) or len(recent) >= self.PER_MIN:
                self._last[path] = (last, t, skipped + 1)
                return
            self._recent[path] = recent + [now]
            self._last[path] = (text, now, 0)
            note = f"(+{skipped} more messages skipped)\n" if skipped else ""
            try:
                if os.path.exists(path) and os.path.getsize(path) > LOG_MAX:
                    os.replace(path, path + ".old")
                with open(path, "a", encoding="utf-8") as fh:
                    fh.write(f"{note}{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
            except (OSError, UnicodeError):
                pass


LOG = _Log()


def _read_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _remove(path: str) -> bool:
    try:
        os.remove(path)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- paleidimų žymė
class RunMarker:
    """run.json: {"state": "running" | "ended", "stable": bool, "points": n, "boot": s, "studio": bool, ...}.

    Tvarkinga pabaiga ir Windows išsijungimas - "ended". Nutrauktas procesas (Task Manager) po STABLE_S - jau
    "stable", todėl nesiskaito."""

    def __init__(self, folder: str):
        self.path = os.path.join(folder, RUN_FILE)
        self.trial = os.path.join(folder, TRIAL_FILE)
        self.prev = _read_json(self.path)
        p = self.prev
        self.crashed = p.get("state") == "running"
        early = self.crashed and not p.get("stable")
        self.pc_down = self.crashed and abs(int(p.get("boot") or 0) - win32.boot_id()) > 120
        self.points = (int(p.get("points") or 0) + (2 if self.pc_down else 1)) if early else 0
        # Studio buvo atidaryta ir programa dingo du kartus iš eilės - tikėtina vaizdo plokštės tvarkyklė
        self.studio_falls = int(p.get("studio_falls") or 0) + 1 if self.crashed and p.get("studio") else 0
        self.data = {}

    @property
    def safe(self) -> bool:
        return self.points >= SAFE_AT

    @property
    def soft_studio(self) -> bool:
        return self.studio_falls >= 2 or bool(self.prev.get("soft_studio"))

    def begin(self, version: str):
        self.data = {"state": "running", "stable": False, "points": self.points, "boot": win32.boot_id(),
                     "pid": os.getpid(), "version": version, "studio": False, "studio_falls": self.studio_falls,
                     "started": time.strftime("%Y-%m-%d %H:%M:%S")}
        self.save()

    def update(self, **kw):
        if self.data and any(self.data.get(k) != v for k, v in kw.items()):
            self.data.update(kw)
            self.save()

    def settled(self):
        """Paleidimas pavyko: atnaujinimas geras (lth_boot jo nebegrąžins), ankstesni lūžiai pamirštami."""
        self.update(stable=True, points=0)
        if os.path.exists(self.trial):
            _remove(self.trial)

    def end(self, **kw):
        if self.data:
            self.update(state="ended", points=0, **kw)
            if os.path.exists(self.trial):
                _remove(self.trial)

    def save(self):
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh)
            os.replace(tmp, self.path)
        except OSError:
            pass


# ---------------------------------------------------------------- mūsų failų valymas
_AUTO_LAP = re.compile(r"lap_(\d+)\.lthlap")


def clean_data(folder: str, sessions_max_mb: float = SESSIONS_MAX_MB, now: float | None = None) -> dict:
    """Seniausių sesijų ratų failai virš ribos ir nutrūkusių parsiuntimų likučiai. Niekada neliečiama:
    laps/ (geriausi ir žmogaus eksportuoti ratai), session.json (istorija), geriausias sesijos ratas, naujausia
    sesija ir bet koks failas ne mūsų vardu."""
    now = time.time() if now is None else now
    out = {"laps": 0, "parts": 0}
    root = os.path.join(folder, "sessions")
    try:
        names = [n for n in os.listdir(root) if os.path.isdir(os.path.join(root, n))]
    except OSError:
        names = []
    sessions = []
    for n in names:
        d = os.path.join(root, n)
        try:
            laps = [(f, os.path.getsize(os.path.join(d, f))) for f in os.listdir(d) if _AUTO_LAP.fullmatch(f)]
            sessions.append((os.path.getmtime(d), d, laps))
        except OSError:
            continue
    sessions.sort()
    total = sum(size for _, _, laps in sessions for _, size in laps)
    limit = sessions_max_mb * 1048576
    for mtime, d, laps in sessions[:-1]:
        if total <= limit:
            break
        times = _read_json(os.path.join(d, "session.json")).get("laps")
        valid = [(v[0], int(k)) for k, v in times.items() if k.isdigit() and isinstance(v, list) and len(v) > 1
                 and v[1] and isinstance(v[0], (int, float))] if isinstance(times, dict) else []
        best = min(valid)[1] if valid else None
        for f, size in sorted(laps):
            if total <= limit:
                break
            if int(_AUTO_LAP.fullmatch(f).group(1)) != best and _remove(os.path.join(d, f)):
                total -= size
                out["laps"] += 1
        try:  # aplanko laikas - sesijos amžius (pagal jį rikiuoja ir sessions.py), trynimas jo keisti neturi
            os.utime(d, (mtime, mtime))
        except OSError:
            pass
    # nutrūkę parsiuntimai ir įkėlimai (Studio vaizdo įrašas - iki 300 MB)
    upd = os.path.join(folder, "updates")
    pend = _read_json(os.path.join(upd, "pending.json"))
    wanted = {os.path.normcase(str(pend.get(k) or "")) for k in ("zip", "addon")}
    for d, pat in ((upd, r".*\.(part|zip)"), (folder, r"\.stream_(media|logo)_.*\.part")):
        try:
            files = [f for f in os.listdir(d) if re.fullmatch(pat, f)]
        except OSError:
            continue
        for f in files:
            p = os.path.join(d, f)
            try:
                old = now - os.path.getmtime(p) > STALE_PART_S
            except OSError:
                continue
            if old and os.path.normcase(p) not in wanted and _remove(p):
                out["parts"] += 1
    return out


Action = namedtuple("Action", "kind why")


class Watchdog:
    """Sprendimai iš matavimų (be Qt - testuojama atskirai). sample() kas ~1 s -> Action arba None.
    kind: "soft" - atlaisvinti podėlius, "studio" / "obs" - išjungti, "exit" - užsidaryti."""

    STEPS = ("studio", "obs", "exit")
    SOFT_HOLD = 5

    def __init__(self, limits=None):
        self.limits = limits or LIMITS
        self._soft_t, self._soft_n = -1e9, 0
        self._over = {}  # rodiklis -> sekundės iš eilės virš kietos ribos
        self._step = 0

    def sample(self, usage: dict, now: float) -> Action | None:
        hard = soft = None
        for key, (lo, hi) in self.limits.items():
            v = usage.get(key) or 0
            self._over[key] = self._over.get(key, 0) + 1 if v > hi else 0
            if v > hi and self._over[key] >= HARD_HOLD_S:
                hard = f"{key} {v:.0f} > {hi:.0f}"
            elif v > lo:
                soft = f"{key} {v:.0f} > {lo:.0f}"
        if hard:
            self._over = {}  # kitam žingsniui - vėl HARD_HOLD_S matavimų iš eilės
            kind = self.STEPS[min(self._step, len(self.STEPS) - 1)]
            self._step += 1
            return Action(kind, hard)
        if soft is None and not any(self._over.values()):
            self._step = self._soft_n = 0  # susitvarkė: kitas kartas vėl pradedamas nuo švelniausio žingsnio
            return None
        self._soft_n += 1
        if self._soft_n >= self.SOFT_HOLD and now - self._soft_t >= SOFT_EVERY_S:
            self._soft_t = now
            return Action("soft", soft or "over the limit")
        return None


class Guard:
    """Sukuriamas main() pradžioje: begin() -> attach(oapp) -> finish(rc)."""

    def __init__(self, folder: str):
        self.dir = folder
        self.marker = RunMarker(folder)
        self.safe = False
        self.ctx = None
        self.dog = Watchdog()
        self.usage = {}
        self.peak = {}
        self._t0 = time.monotonic()
        self._n = 0
        self._beat = 0  # UI gijos pulsas
        self._visible = False
        self._stop = threading.Event()
        self._cpu_over = 0
        self._web_over = 0
        self._view_falls = 0
        self._view_fall_t = -1e9
        self._clean_t = None
        self._leaving = False
        self._crash_fh = None
        self._frozen_logged = False

    def log(self, text: str):
        LOG.write(os.path.join(self.dir, "guard.log"), text)

    # ---------------------------------------------------------------- paleidimas
    def begin(self, version: str, autostart: bool = False, ask=None) -> bool:
        """False - nestartuoti (paleista su Windows, o prieš tai kelis kartus nulūžo). ask() -> True: „Start
        normally“. Kviesti gavus vienintelės kopijos užraktą."""
        m = self.marker
        if m.crashed:
            self.log(f"the previous run did not close normally (started {m.prev.get('started')}, version "
                     f"{m.prev.get('version')}{', the PC went down' if m.pc_down else ''}), points {m.points}")
        if m.safe:
            if autostart:
                self.log("not starting with Windows: the last starts failed")
                return False
            self.safe = not (ask or _ask_safe_mode)()
            self.log("safe mode" if self.safe else "safe mode offered, starting normally")
        m.begin(version)
        self._open_crash_log(version)
        win32.limit_own_memory(JOB_LIMIT_MB)
        if self.safe:
            from . import webview
            webview._available = False  # Studio šįkart neįkeliama (aplinkos kintamasis persiduotų perkrovus)
        return True

    def _open_crash_log(self, version):
        """Nulūžus ne Python kode (Qt, vaizdo tvarkyklė) - gijų būsena lieka crash.log."""
        path = os.path.join(self.dir, "crash.log")
        try:
            if os.path.exists(path) and os.path.getsize(path) > CRASH_LOG_MAX // 4:
                os.replace(path, path + ".old")
            self._crash_fh = open(path, "a", encoding="utf-8")
            self._crash_fh.write(f"---- {time.strftime('%Y-%m-%d %H:%M:%S')} start v{version} pid {os.getpid()}\n")
            self._crash_fh.flush()
            faulthandler.enable(self._crash_fh, all_threads=True)
        except (OSError, ValueError, RuntimeError):
            self._crash_fh = None

    def attach(self, ctx):
        """Kviesti prieš ctx.start(): aboutToQuit pirmiausia turi ateiti čia."""
        from PySide6.QtCore import QCoreApplication, QTimer
        self.ctx = ctx
        ctx.safe_mode = self.safe
        if self.safe:
            ctx.hidden_all = True
        if self.marker.soft_studio:
            from . import webview
            webview.set_gpu(False)
            ui = ctx.config.data.setdefault("stream_ui", {})
            if ui.get("gpu") is not False:  # lieka, kol žmogus pats vėl įjungs (Stream > Settings > Performance)
                ui["gpu"] = False
                self.log("Studio graphics card use turned off: Studio was open when it or the app crashed")
        app = QCoreApplication.instance()
        app.aboutToQuit.connect(self.leaving)
        if hasattr(app, "commitDataRequest"):  # Windows išsijungia / atsijungiama - tai ne lūžis
            app.commitDataRequest.connect(lambda *_: self.marker.end())
        self._timer = QTimer(ctx)
        self._timer.timeout.connect(self._safe_tick)
        self._timer.start(1000)
        threading.Thread(target=self._watch, name="lth-guard", daemon=True).start()
        QTimer.singleShot(4000, self._tell_last_time)

    def _tell_last_time(self):
        """Kodėl programa praeitą kartą pati užsidarė."""
        why = self.marker.prev.get("closed")
        back = _read_json(os.path.join(self.dir, "updates", "rolled_back.json")).get("version")
        if back:
            _remove(os.path.join(self.dir, "updates", "rolled_back.json"))
            self.ctx.notify(f"Update {back} didn't start, so the previous version is back")
        if self.safe:
            act = getattr(self.ctx, "act_hide", None)
            if act is not None:
                act.blockSignals(True)
                act.setChecked(True)
                act.blockSignals(False)
            self.ctx.notify("Safe mode: overlays, OBS and Studio are off. Restart the app to turn them on")
        elif why:
            self.ctx.notify({"frozen": "LTH Overlays stopped responding last time and closed itself",
                             "limit": "LTH Overlays used too much memory last time and closed itself"}
                            .get(why, "LTH Overlays closed itself last time"))

    # ---------------------------------------------------------------- kas sekundę (UI gija)
    def _safe_tick(self):
        try:
            self.tick()
        except Exception:  # noqa: BLE001 - apsauga pati negali nieko sugadinti
            import traceback
            self.log("guard error\n" + traceback.format_exc())

    def tick(self):
        self._beat += 1
        self._n += 1
        ctx = self.ctx
        self._visible = any(w.isVisible() for w in list(ctx.widgets.values()))
        if self._leaving:
            return
        u = self.usage = self.measure()
        for k, v in u.items():
            self.peak[k] = max(self.peak.get(k, 0), v)
        act = self.dog.sample(u, time.monotonic())
        if act is not None:
            self._act(act)
        self._check_cpu(float((ctx.perf or {}).get("cpu") or 0.0))
        if self._n == int(STABLE_S):
            self.marker.settled()
        views = self._views()
        for v in views:
            self.watch_view(v)
        self.marker.update(studio=bool(views))
        if self._n % 15 == 0:
            self._check_web(bool(views))
        if self._n % 30 == 5:
            self._check_disk()
        if self._n % 60 == 0:
            free = win32.commit_free_mb()
            if free is not None and free < COMMIT_LOW_MB and u["mem_mb"] > self.dog.limits["mem_mb"][0] / 2:
                self._free_caches(f"Windows is almost out of memory ({free:.0f} MB left)")

    @staticmethod
    def measure() -> dict:
        u = win32.resources()
        u["threads"] = threading.active_count()
        return u

    def _act(self, act: Action):
        ctx = self.ctx
        if act.kind == "soft":
            self._free_caches(act.why)
        elif act.kind == "studio":
            self._drop_views()
            self._free_caches(act.why)
            self.log(f"Studio and previews closed: {act.why}")
        elif act.kind == "obs":
            self.log(f"OBS server stopped: {act.why}")
            if ctx.obs.running():
                ctx.obs.stop()
                ctx.notify("The OBS server was stopped: LTH Overlays is using too much memory. Restart the app")
        else:
            self._close_for_limit(act.why)

    def _free_caches(self, why: str):
        """Tik tai, kas pats susikuria iš naujo. Vaizdas nesikeičia."""
        import gc

        from PySide6.QtGui import QPixmapCache

        from .logos import STORE
        ctx = self.ctx
        before = self.usage.get("mem_mb", 0)
        obs = ctx.obs
        for w in list(ctx.widgets.values()) + list(getattr(obs, "_inst", {}).values()):
            texts = getattr(w, "_texts", None)
            if isinstance(texts, dict):
                texts.clear()
        STORE._pix.clear()
        QPixmapCache.clear()
        gc.collect()
        self.log(f"caches cleared: {why}; memory {before:.0f} -> {win32.resources()['mem_mb']:.0f} MB; {self.usage}")

    def _close_for_limit(self, why: str):
        """Paskutinis žingsnis: overlay'ai dingsta iškart, pranešimas prie laikrodžio, tada tvarkinga pabaiga."""
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QSystemTrayIcon
        self.log(f"closing: {why}; {self.usage}")
        self._leaving = True
        self.marker.update(closed="limit")
        ctx = self.ctx
        ctx.hidden_all = True
        for w in list(ctx.widgets.values()):
            w.hide()
        tray = getattr(ctx, "tray", None)
        if tray is not None:
            tray.showMessage("LTH Overlays closed", "It was using too much memory, so it closed itself to keep your "
                             "PC and iRacing safe. You can start it again.", QSystemTrayIcon.MessageIcon.Warning, 8000)
        QTimer.singleShot(3000, ctx.quit)

    def _check_cpu(self, cpu: float):
        self._cpu_over = self._cpu_over + 1 if cpu > CPU_HIGH else 0
        if self._cpu_over == CPU_HOLD_S:
            win32.set_low_priority(True)  # žaidimas procesorių visada gauna pirmas
            self.log(f"high CPU for {CPU_HOLD_S} s ({cpu:.0f}% of one core): priority lowered; {self.usage}")

    # ---------------------------------------------------------------- Studio / peržiūra (Qt WebEngine)
    def _holders(self) -> list:
        """[(langas, vaizdas)] - Stream skirtuko Studio ir Stream Control peržiūra, kurios dabar atidarytos."""
        ctx = self.ctx
        pages = getattr(getattr(ctx, "control", None), "_pages", None) or {}
        out = [(pages.get("stream"), "view"), (getattr(ctx, "stream_control", None), "_view")]
        return [(h, getattr(h, a)) for h, a in out if h is not None and getattr(h, a, None) is not None]

    def _views(self) -> list:
        return [v for _, v in self._holders()]

    def _drop_views(self):
        for h, _ in self._holders():
            h._drop_view()

    def _check_web(self, on: bool):
        mb = win32.children_mb("QtWebEngineProcess.exe") if on else 0.0
        self.peak["web_mb"] = max(self.peak.get("web_mb", 0), mb)
        self._web_over = self._web_over + 1 if mb > WEB_LIMIT_MB else 0
        if self._web_over >= 3:  # ~45 s
            self._web_over = 0
            self._drop_views()
            self.log(f"Studio closed: its processes used {mb:.0f} MB")
            self.ctx.notify("Studio was closed: it used too much memory. You can open it again")

    def watch_view(self, view):
        """Kviečiama kiekvienam WebEngine vaizdui (pakartotinai - nieko nedaro)."""
        if getattr(view, "_lth_guarded", False) or not hasattr(view, "renderProcessTerminated"):
            return
        view._lth_guarded = True
        view.renderProcessTerminated.connect(lambda status, code, v=view: self._view_died(v, status, code))

    def _view_died(self, view, status, code):
        if self._leaving or getattr(status, "value", status) == 0:  # NormalTerminationStatus
            return
        from PySide6.QtCore import QTimer
        now = time.monotonic()
        self._view_falls = self._view_falls + 1 if now - self._view_fall_t < 600 else 1
        self._view_fall_t = now
        self.log(f"Studio page crashed ({status}, code {code}), time {self._view_falls}")
        if self._view_falls == 1:
            QTimer.singleShot(1000, lambda: _quiet(view.reload))
            return
        QTimer.singleShot(0, self._drop_views)
        # piešimas be vaizdo plokštės įsijungia tik paleidžiant WebEngine iš naujo - kitą kartą atidarius programą
        self.marker.update(soft_studio=True)
        self.ctx.notify("Studio keeps crashing, so it was closed. Restart LTH Overlays: Studio will then run "
                        "without the graphics card")

    # ---------------------------------------------------------------- diskas
    def _check_disk(self):
        try:
            free = shutil.disk_usage(self.dir).free / 1048576
        except OSError:
            return
        low = LOG.disk_low
        if free < DISK_LOW_MB and not low:
            self.log(f"disk almost full ({free:.0f} MB left): laps and logs are not saved")
            self.ctx.notify("Your disk is almost full. Laps are not saved until there is more space")
            LOG.disk_low = True
        elif free > DISK_OK_MB and low:
            LOG.disk_low = False
        self.ctx.disk_low = LOG.disk_low
        now = time.monotonic()
        bg = getattr(self.ctx, "_bg", None)
        if bg is not None and now - (self._clean_t if self._clean_t is not None else self._t0 + 90 - CLEAN_EVERY_S) \
                >= CLEAN_EVERY_S:
            self._clean_t = now
            bg.submit("clean", self._clean)

    def _clean(self):
        n = clean_data(self.dir)
        if any(n.values()):
            self.log(f"old files removed: {n}")

    # ---------------------------------------------------------------- užstrigusi UI gija
    def _watch(self):
        """Skaičiuojam tik savo pačių pabudimus: miegas / hibernacija, derintuvo pauzė ar perkrautas kompiuteris
        sustabdo ir šią giją, todėl tuo metu nieko „neprisiskaičiuoja“."""
        frozen, beat, last = 0.0, -1, time.monotonic()
        while not self._stop.wait(1.0):
            now = time.monotonic()
            dt, last = now - last, now
            if self._beat != beat or dt > 5.0:
                beat, frozen, self._frozen_logged = self._beat, 0.0, False
                self._trim_crash_log()
                continue
            frozen += min(dt, 2.0)
            if self._leaving:  # pabaigą prižiūri leaving()
                continue
            if frozen >= FREEZE_LOG_S and not self._frozen_logged:
                self._frozen_logged = True
                self._dump(f"the window thread has not answered for {frozen:.0f} s")
            runaway = win32.resources()["mem_mb"] > self.dog.limits["mem_mb"][1] and frozen >= FREEZE_LOG_S
            if frozen >= (FREEZE_EXIT_S if self._visible else FREEZE_EXIT_IDLE_S) or runaway:
                self.log(f"closing: frozen for {frozen:.0f} s, overlays visible: {self._visible}, {self.measure()}")
                # nustatymai jau diske (rašomi 0,6 s po pakeitimo); čia nerašom, nes UI gija gali būti save() viduje
                self.marker.end(closed="frozen")
                self._die(70)

    def _dump(self, why: str):
        self.log(f"frozen: {why} (see crash.log)")
        fh = self._crash_fh
        if fh is None:
            return
        try:
            fh.write(f"---- {time.strftime('%Y-%m-%d %H:%M:%S')} {why}\n")
            fh.flush()
            faulthandler.dump_traceback(fh, all_threads=True)
            fh.flush()
        except (OSError, ValueError, RuntimeError):
            pass

    def _trim_crash_log(self):
        """faulthandler rašo ir apie sugautas Windows išimtis - jei jų būtų srautas, failas neaugtų be galo."""
        fh = self._crash_fh
        try:
            if fh is not None and os.fstat(fh.fileno()).st_size > CRASH_LOG_MAX and faulthandler.is_enabled():
                faulthandler.disable()
                self.log("crash.log is full: crash traces are off until the next start")
        except (OSError, ValueError):
            pass

    @staticmethod
    def _die(code: int):
        win32.kill_self(code)

    # ---------------------------------------------------------------- pabaiga
    def leaving(self):
        """aboutToQuit: nustatymai - iškart, o jei uždarymas užstrigtų, procesas po EXIT_DEADLINE_S baigiamas."""
        self._leaving = True
        try:
            self.ctx.save_config()
        except Exception:  # noqa: BLE001
            pass

        def deadline():
            time.sleep(EXIT_DEADLINE_S)
            self._dump("closing takes too long")
            self.marker.end()
            self._die(0)
        threading.Thread(target=deadline, name="lth-exit", daemon=True).start()
        try:  # atsarginis, veikia ir tada, kai Python nebegali vykdyti gijų
            faulthandler.dump_traceback_later(EXIT_DEADLINE_S + 4, exit=True, file=self._crash_fh or sys.stderr)
        except (OSError, ValueError, RuntimeError, AttributeError):
            pass

    def finish(self, rc: int) -> int:
        """Po app.exec(): viskas išsaugota ir sustabdyta. Windows'e procesas baigiamas iškart - nei gija, nei Qt ar
        tvarkyklės pabaigos kodas jo nebeužlaikys."""
        self._stop.set()
        bg = getattr(self.ctx, "_bg", None)
        end = time.monotonic() + 2.0
        while bg is not None and bg._pending and time.monotonic() < end:  # ką tik baigtas ratas dar rašomas
            time.sleep(0.02)
        self.marker.end()
        self.log(f"closed normally; peak {({k: round(v) for k, v in self.peak.items()})}")
        tray = getattr(self.ctx, "tray", None)
        if tray is not None:
            _quiet(tray.hide)  # kitaip prie laikrodžio liktų „vaiduoklis“
        if win32.IS_WIN:
            self._die(rc)
        faulthandler.cancel_dump_traceback_later()
        return rc


def _quiet(fn):
    try:
        fn()
    except RuntimeError:  # Qt objektas jau sunaikintas
        pass


def _ask_safe_mode() -> bool:
    """True - paleisti įprastai."""
    from PySide6.QtWidgets import QMessageBox
    box = QMessageBox(QMessageBox.Icon.Information, "LTH Overlays",
                      "LTH Overlays closed unexpectedly the last few times it started.\n\n"
                      "Safe mode starts it with overlays, the OBS server and Studio turned off, "
                      "so you can change settings.")
    normal = box.addButton("Start normally", QMessageBox.ButtonRole.AcceptRole)
    safe = box.addButton("Keep safe mode", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(safe)
    box.setEscapeButton(safe)
    box.exec()
    return box.clickedButton() is normal
