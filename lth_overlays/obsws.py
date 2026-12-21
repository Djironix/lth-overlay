"""OBS websocket v5 klientas (OBS 28+, numatytas prievadas 4455) per mūsų wsclient.

Visas tinklo darbas - vienoje darbo gijoje; UI gija tik deda darbus į eilę (connect, set_program_scene,
setup_stream, sync_sources) ir gauna būseną per Qt signalą. Niekas neblokuoja UI.

setup_stream sukuria (arba atnaujina) vieną sceną „LTH Stream“: apačioje du vaizdo šaltiniai - iRacing UI
programos langas („LTH iRacing UI“, window capture; Starting soon / BRB žaidimo rėme) ir simuliatorius
(„LTH Game“, game capture; Live per visą ekraną), virš jų „LTH Camera“ (tik jei kamerą rodo OBS), viršuje
LTH puslapis („LTH Graphics“, /stream/program). Intro / Outro - nė vieno vaizdo šaltinio.
Puslapis pats seka sceną (intro / starting / live / brb / outro); sync_sources tik perdėlioja vaizdo šaltinius
ir kamerą pagal dabartinę sceną (sutraukiama: ne dažniau kaip kas 150 ms). Žmogaus šaltinių nelietė.
Senas „LTH Screen“ (monitor capture) neištrinamas - setup_stream jį išjungia, sync_sources nebeįjungia
(nebent naujų šaltinių scenoje dar nėra - tada jis valdomas kaip anksčiau).
"""
from __future__ import annotations

import base64
import copy
import hashlib
import itertools
import json
import queue
import sys
import threading
import time
from concurrent.futures import Future

from PySide6.QtCore import QObject, Signal

from . import wsclient

DEFAULT_PORT = 4455
SCENES = ("intro", "starting", "live", "brb", "outro")
STREAM_SCENE = "LTH Stream"
SCREEN = "LTH Screen"  # senas (iki 2026-12) vienas ekrano šaltinis - tik migracijai
UI = "LTH iRacing UI"  # iRacing UI programos langas: Starting soon / BRB
GAME = "LTH Game"  # simuliatorius: Live
CAPTURES = (UI, GAME)
CAMERA = "LTH Camera"
GRAPHICS = "LTH Graphics"
CANVAS = (1920, 1080)
DEFAULT_GAME = (560, 300, 800, 450)
SYNC_GAP_S = 0.15

# OBS lango atpažinimas (pavadinimas, klasė, exe). Abu šaltiniai ieško pagal exe (priority 2),
# todėl pavadinimas / klasė svarbūs tik kol langas dar neatidarytas.
UI_WINDOW = ("iRacing UI", "Chrome_WidgetWin_1", "iRacingUI.exe")  # naujoji UI - Electron programa
GAME_WINDOW = ("iRacing.com Simulator", "SimWinClass", "iRacingSim64DX11.exe")
PRIORITY_EXE = 2  # OBS: 0 - klasė, 1 - pavadinimas, 2 - exe
WGC = 2  # window_capture „method“: Windows 10 (WGC) - Electron / GPU langai nebūna juodi


def obs_window(title: str, cls: str, exe: str) -> str:
    """OBS „window“ nustatymas: pavadinimas:klasė:exe (OBS koduoja # ir : kaip #22 ir #3A)."""
    enc = lambda v: v.replace("#", "#22").replace(":", "#3A")  # noqa: E731
    return ":".join(enc(v) for v in (title, cls, exe))


def capture_settings() -> dict:
    """Naujų vaizdo šaltinių rūšis ir nustatymai: {vardas: (inputKind, inputSettings)}."""
    return {
        UI: ("window_capture", {"window": obs_window(*UI_WINDOW), "priority": PRIORITY_EXE, "method": WGC,
                                "cursor": False}),
        GAME: ("game_capture", {"capture_mode": "window", "window": obs_window(*GAME_WINDOW),
                                "priority": PRIORITY_EXE, "capture_cursor": False}),
    }


def auth_string(password: str, salt: str, challenge: str) -> str:
    """obs-websocket v5: base64(sha256(base64(sha256(password + salt)) + challenge))"""
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()


class ObsError(Exception):
    pass


# ---------------------------------------------------------------- išdėstymas (gryni skaičiavimai)
def camera_rect(layout: dict, cam: dict) -> tuple:
    """Kameros stačiakampis 1920x1080 koordinatėse pagal layout.json ir state.camera."""
    cw, ch = (layout.get("canvas") or CANVAS)[:2]
    c = layout.get("camera") or {}
    size = (cam or {}).get("size", "m")
    w, h = c.get(size) or c.get("m") or (480, 270)
    m = c.get("margin", 40)
    corner = (cam or {}).get("corner", "br")
    x = m if corner in ("tl", "bl") else cw - w - m
    y = m if corner in ("tl", "tr") else ch - h - m
    return (x, y, w, h)


def game_rect(layout: dict, scene: str):
    """Žaidimo vaizdas: live - visas ekranas; kitur - layout.json „game“ arba nieko."""
    cw, ch = (layout.get("canvas") or CANVAS)[:2]
    if scene == "live":
        return (0, 0, cw, ch)
    g = ((layout.get("scenes") or {}).get(scene) or {}).get("game")
    return tuple(g) if g else None


def _rect(v):
    if (isinstance(v, (list, tuple)) and len(v) == 4
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v) and v[2] > 0 and v[3] > 0):
        return tuple(v)
    return None


def source_plan(layout: dict, state: dict) -> dict:
    """Vaizdo šaltinių ir kameros vieta dabartinei scenai (taip pat kaip engine.js gameRect / camRect).
    -> {UI | GAME | SCREEN | CAMERA: (stačiakampis | None, įjungtas)}
    UI - Starting soon / BRB žaidimo rėme; GAME - Live per visą ekraną; SCREEN (senas) - abu atvejai."""
    scene = state.get("scene")
    if scene not in SCENES:
        scene = "starting"
    cw, ch = (layout.get("canvas") or CANVAS)[:2]
    over = (state.get("layout") or {}).get(scene) if isinstance(state.get("layout"), dict) else None
    over = over if isinstance(over, dict) else {}
    g = over.get("game") if isinstance(over.get("game"), dict) else {}
    ui = game = (None, False)
    if scene == "live":
        game = ((0, 0, cw, ch), True)
    elif scene in ("starting", "brb"):
        r = _rect(g.get("rect")) or game_rect(layout, scene) or DEFAULT_GAME
        ui = (tuple(r), not g.get("hidden"))
    screen = game if scene == "live" else ui
    cam = state.get("camera") if isinstance(state.get("camera"), dict) else {}
    o = over.get("cam") if isinstance(over.get("cam"), dict) else {}
    if o.get("hidden") is not None:
        hidden = bool(o["hidden"])
    else:
        hidden = scene in ("intro", "outro") or cam.get("show") is False
    r = _rect(o.get("rect")) or camera_rect(layout, cam)
    return {UI: ui, GAME: game, SCREEN: screen,
            CAMERA: (tuple(r), cam.get("source", "lth") == "obs" and not hidden)}


def rect_transform(rect, canvas_in, canvas_out) -> dict:
    """Stačiakampis (layout koordinatės) -> OBS sceneItemTransform (talpinama į rėmus, centruojama)."""
    kx = canvas_out[0] / float(canvas_in[0])
    ky = canvas_out[1] / float(canvas_in[1])
    x, y, w, h = rect
    return {"positionX": round(x * kx, 3), "positionY": round(y * ky, 3), "rotation": 0.0,
            "alignment": 5, "boundsType": "OBS_BOUNDS_SCALE_INNER", "boundsAlignment": 0,
            "boundsWidth": round(max(1.0, w * kx), 3), "boundsHeight": round(max(1.0, h * ky), 3),
            "cropLeft": 0, "cropRight": 0, "cropTop": 0, "cropBottom": 0}


def full_transform(canvas_out) -> dict:
    return {"positionX": 0.0, "positionY": 0.0, "rotation": 0.0, "alignment": 5,
            "boundsType": "OBS_BOUNDS_STRETCH", "boundsAlignment": 0,
            "boundsWidth": float(canvas_out[0]), "boundsHeight": float(canvas_out[1]),
            "cropLeft": 0, "cropRight": 0, "cropTop": 0, "cropBottom": 0}


# ---------------------------------------------------------------- sinchroninis ryšys (darbo gijai)
class ObsConnection:
    """Vienas prisijungęs seansas. Metodai blokuoja - kviesti tik darbo gijoje."""

    def __init__(self, host: str, port: int, password: str = "", timeout: float = 5.0):
        self.ws = wsclient.connect(f"ws://{host}:{int(port)}", timeout=timeout)
        self.timeout = timeout
        self._ids = itertools.count(1)
        try:
            hello = self._recv_op(0)
            ident = {"rpcVersion": 1, "eventSubscriptions": 0}
            auth = hello.get("authentication")
            if auth:
                if not password:
                    raise ObsError("OBS wants a password")
                ident["authentication"] = auth_string(password, auth.get("salt", ""), auth.get("challenge", ""))
            self.ws.send_text(json.dumps({"op": 1, "d": ident}))
            self.identified = self._recv_op(2)
        except wsclient.WsClosed as e:
            self.ws.close()
            if e.code == 4009:
                raise ObsError("Wrong password") from None
            raise ObsError(f"OBS closed the connection ({e.code})") from None
        except BaseException:
            self.ws.close()
            raise

    def _recv_op(self, op: int) -> dict:
        end = time.monotonic() + self.timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise ObsError("OBS did not answer")
            try:
                msg = self.ws.recv(left)
            except TimeoutError:
                raise ObsError("OBS did not answer") from None
            try:
                m = json.loads(msg)
            except (TypeError, ValueError):
                continue
            if m.get("op") == op:
                return m.get("d") or {}

    def request(self, rtype: str, data: dict | None = None, check: bool = True) -> dict:
        rid = f"lth-{next(self._ids)}"
        msg = {"op": 6, "d": {"requestType": rtype, "requestId": rid}}
        if data is not None:
            msg["d"]["requestData"] = data
        self.ws.send_text(json.dumps(msg))
        end = time.monotonic() + self.timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise ObsError(f"{rtype}: no answer")
            try:
                raw = self.ws.recv(left)
            except TimeoutError:
                raise ObsError(f"{rtype}: no answer") from None
            try:
                m = json.loads(raw)
            except (TypeError, ValueError):
                continue
            d = m.get("d") or {}
            if m.get("op") == 7 and d.get("requestId") == rid:
                st = d.get("requestStatus") or {}
                if check and not st.get("result"):
                    raise ObsError(f"{rtype}: {st.get('comment') or st.get('code')}")
                return d.get("responseData") or {}

    def idle(self, timeout: float):
        """Laukimas be darbų: atsako į ping, pastebi uždarymą (WsClosed)."""
        try:
            self.ws.recv(timeout)
        except TimeoutError:
            pass

    def close(self):
        self.ws.close()

    def canvas(self) -> tuple:
        vs = self.request("GetVideoSettings")
        return (int(vs.get("baseWidth") or CANVAS[0]), int(vs.get("baseHeight") or CANVAS[1]))

    # ---- scenos paruošimas ----
    def setup_stream(self, base_url: str, layout: dict, state: dict, windows: bool | None = None) -> dict:
        """Scena „LTH Stream“: iRacing UI ir žaidimas apačioje, (OBS kamera), LTH grafika viršuje;
        ji tampa programos scena. Senas „LTH Screen“ išjungiamas (neištrinamas)."""
        ver = self.request("GetVersion")
        if windows is None:
            plat = str(ver.get("platform") or "").lower()
            windows = plat.startswith("win") if plat else sys.platform == "win32"
        canvas_out = self.canvas()
        canvas_in = tuple((layout.get("canvas") or CANVAS)[:2])
        full = (0, 0, canvas_in[0], canvas_in[1])
        scenes = {s.get("sceneName") for s in self.request("GetSceneList").get("scenes", [])}
        inputs = {i.get("inputName") for i in self.request("GetInputList").get("inputs", [])}
        report = {"created": [], "added": [], "moved": [], "notes": []}
        sname = STREAM_SCENE
        if sname not in scenes:
            if sname in inputs:
                raise ObsError(f"A source named \"{sname}\" already exists")
            self.request("CreateScene", {"sceneName": sname})
            report["created"].append(sname)
        listed = self.request("GetSceneItemList", {"sceneName": sname}).get("sceneItems", [])
        items = {it.get("sourceName"): it.get("sceneItemId") for it in listed}
        where = source_plan(layout, state)
        plan = []  # (vardas, rūšis, nustatymai, transformacija, įjungtas) - iš apačios į viršų
        how = {UI: "a window capture of the iRacing UI", GAME: "a game capture of iRacing"}
        for name, (kind, settings) in capture_settings().items():
            rect, on = where[name]
            if windows or name in inputs:
                plan.append((name, kind, settings, rect_transform(rect or full, canvas_in, canvas_out), on))
            else:
                report["notes"].append(f"Add {how[name]} named \"{name}\".")
        old = next((it for it in listed if it.get("sourceName") == SCREEN), None)
        if old is not None and any(p[0] in CAPTURES for p in plan):  # migracija: senas ekranas lieka, bet išjungtas
            if old.get("sceneItemEnabled", True):
                report["notes"].append(f"Turned off the old \"{SCREEN}\".")
            self.request("SetSceneItemEnabled", {"sceneName": sname, "sceneItemId": old.get("sceneItemId"),
                                                 "sceneItemEnabled": False})
        cam_obs = (state.get("camera") or {}).get("source", "lth") == "obs"
        if cam_obs:
            rect, on = where[CAMERA]
            if windows or CAMERA in inputs:
                plan.append((CAMERA, "dshow_input", {}, rect_transform(rect, canvas_in, canvas_out), on))
            else:
                report["notes"].append(f"Add your camera as a source named \"{CAMERA}\".")
        elif CAMERA in items:  # kamerą rodo puslapis - OBS kamera nereikalinga
            self.request("SetSceneItemEnabled", {"sceneName": sname, "sceneItemId": items[CAMERA],
                                                 "sceneItemEnabled": False})
        url = f"{base_url.rstrip('/')}/stream/program"
        plan.append((GRAPHICS, "browser_source", {"url": url, "width": 1920, "height": 1080, "reroute_audio": True,
                                                  "shutdown": False}, full_transform(canvas_out), True))
        ids = {}
        for name, kind, settings, tr, enabled in plan:
            if kind == "browser_source" and name in inputs:
                # mūsų pačių šaltinis: atnaujinam tik URL, kad nepasentų pasikeitus portui
                self.request("SetInputSettings", {"inputName": name, "inputSettings": {"url": url}, "overlay": True})
            if name in items:
                ids[name] = items[name]
                report["moved"].append(name)
                self.request("SetSceneItemEnabled", {"sceneName": sname, "sceneItemId": ids[name],
                                                     "sceneItemEnabled": enabled})
            elif name in inputs:
                r = self.request("CreateSceneItem", {"sceneName": sname, "sourceName": name,
                                                     "sceneItemEnabled": enabled})
                ids[name] = r.get("sceneItemId")
                report["added"].append(name)
            else:
                r = self.request("CreateInput", {"sceneName": sname, "inputName": name, "inputKind": kind,
                                                 "inputSettings": settings, "sceneItemEnabled": enabled})
                ids[name] = r.get("sceneItemId")
                inputs.add(name)
                report["created"].append(name)
            self.request("SetSceneItemTransform", {"sceneName": sname, "sceneItemId": ids[name],
                                                   "sceneItemTransform": tr})
        # tvarka: vaizdo šaltiniai apačioje (UI, po juo žaidimas), kamera virš žmogaus šaltinių, grafika - viršuje
        n = len(self.request("GetSceneItemList", {"sceneName": sname}).get("sceneItems", []))
        for name, *_ in plan:
            self.request("SetSceneItemIndex", {"sceneName": sname, "sceneItemId": ids[name],
                                               "sceneItemIndex": 0 if name in CAPTURES else n - 1})
        self.request("SetCurrentProgramScene", {"sceneName": sname})
        return report

    def sync_sources(self, layout: dict, state: dict) -> int:
        """Vaizdo šaltiniai ir kamera „LTH Stream“ scenoje pagal dabartinę sceną. Nieko nekuria.
        Senas „LTH Screen“ laikomas išjungtas, jei scenoje jau yra nauji šaltiniai. -> kiek pakeista."""
        try:
            listed = self.request("GetSceneItemList", {"sceneName": STREAM_SCENE}).get("sceneItems", [])
        except ObsError:
            return 0  # scenos dar nėra
        mine = [(it.get("sourceName"), it.get("sceneItemId")) for it in listed
                if it.get("sourceName") in (UI, GAME, SCREEN, CAMERA)]
        if not mine:
            return 0
        canvas_out = self.canvas()
        canvas_in = tuple((layout.get("canvas") or CANVAS)[:2])
        where = source_plan(layout, state)
        if any(name in CAPTURES for name, _ in mine):
            where[SCREEN] = (None, False)  # migruota: senas ekranas lieka išjungtas
        for name, iid in mine:
            rect, on = where[name]
            if rect is not None:
                self.request("SetSceneItemTransform", {"sceneName": STREAM_SCENE, "sceneItemId": iid,
                                                       "sceneItemTransform": rect_transform(rect, canvas_in,
                                                                                            canvas_out)})
            self.request("SetSceneItemEnabled", {"sceneName": STREAM_SCENE, "sceneItemId": iid,
                                                 "sceneItemEnabled": bool(on)})
        return len(mine)


def setup_text(r: dict) -> str:
    """setup_stream ataskaita -> trumpas tekstas Stream skirtukui."""
    parts = []
    if r.get("created"):
        parts.append("Created " + ", ".join(r["created"]))
    if r.get("added"):
        parts.append("Added " + ", ".join(r["added"]))
    if not parts:
        parts.append(f"Updated {STREAM_SCENE}")
    return ". ".join(parts + list(r.get("notes") or []))


# ---------------------------------------------------------------- UI pusė
class ObsWs(QObject):
    """OBS websocket valdymas iš UI gijos. Būsena - signalu status(tekstas, spalva)."""

    status = Signal(str, str)
    setup_done = Signal(bool, str)

    RETRY_MAX = 20.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self._q = queue.Queue()
        self._thread = None
        self._stop = threading.Event()
        self._target = None  # (host, port, password)
        self.connected = False
        self.state = ("Off", "faint")
        self.windows = None  # testams: priverstinai Windows / ne
        self._sync_lock = threading.Lock()
        self._sync_data = None  # paskutinė (layout, state), dar nepritaikyta
        self._sync_last = 0.0
        self.sync_count = 0

    # ---- viešas API (UI gija) ----
    def connect(self, host: str, port: int, password: str = ""):
        self.disconnect()
        self._target = (host or "127.0.0.1", int(port or DEFAULT_PORT), password or "")
        self._stop = threading.Event()
        self._q = queue.Queue()
        self._thread = threading.Thread(target=self._run, args=(self._target, self._stop, self._q),
                                        name="lth-obs-ws", daemon=True)
        self._thread.start()

    def disconnect(self):
        if self._thread is not None:
            self._stop.set()
            self._q.put(None)
            self._thread = None
        self._target = None
        if self.connected or self.state[0] != "Off":
            self.connected = False
            self._set_status("Off", "faint")

    stop = disconnect

    def active(self) -> bool:
        return self._thread is not None

    def set_program_scene(self, name: str) -> Future:
        return self._submit(lambda c: c.request("SetCurrentProgramScene", {"sceneName": name}))

    def setup_stream(self, base_url: str, layout: dict, state: dict) -> Future:
        win = self.windows
        fut = self._submit(lambda c: c.setup_stream(base_url, layout, state, win))

        def done(f):
            err = f.exception()
            if err is None:
                self.setup_done.emit(True, setup_text(f.result()))
            else:
                self.setup_done.emit(False, str(err))
        fut.add_done_callback(done)
        return fut

    def sync_sources(self, layout: dict, state: dict):
        """Ekranas / kamera pagal sceną. Sutraukiama: darbo gija pritaiko tik paskutinę būseną, ne dažniau kaip
        kas SYNC_GAP_S. Neprisijungus - pritaikoma prisijungus."""
        with self._sync_lock:
            self._sync_data = (layout, copy.deepcopy(state))

    def _sync_wait(self):
        """Kiek sekundžių iki kito sinchronizavimo (None - nieko nelaukia)."""
        with self._sync_lock:
            if self._sync_data is None:
                return None
            return max(0.0, self._sync_last + SYNC_GAP_S - time.monotonic())

    def _maybe_sync(self, conn):
        with self._sync_lock:
            if self._sync_data is None or time.monotonic() < self._sync_last + SYNC_GAP_S:
                return
            data, self._sync_data = self._sync_data, None
            self._sync_last = time.monotonic()
        try:
            conn.sync_sources(*data)
            self.sync_count += 1
        except ObsError:
            pass

    def request(self, rtype: str, data: dict | None = None) -> Future:
        return self._submit(lambda c: c.request(rtype, data))

    # ---- vidus ----
    def _submit(self, fn) -> Future:
        fut = Future()
        if self._thread is None or not self.connected:
            fut.set_exception(ObsError("Not connected to OBS"))
            return fut
        self._q.put((fn, fut))
        return fut

    def _set_status(self, text, color):
        if (text, color) != self.state:
            self.state = (text, color)
            self.status.emit(text, color)

    def _run(self, target, stop, q):
        host, port, password = target

        def st(text, color):
            if not stop.is_set():
                self._set_status(text, color)
        delay = 2.0
        while not stop.is_set():
            st("Connecting", "warn")
            try:
                conn = ObsConnection(host, port, password)
            except ObsError as e:
                st(str(e), "bad")
                self._drain(q, e)
                if "password" in str(e).lower():
                    break  # be naujo slaptažodžio nebandom
                stop.wait(delay)
                delay = min(self.RETRY_MAX, delay * 2)
                continue
            except (OSError, wsclient.WsError) as e:
                st("OBS not running" if isinstance(e, ConnectionRefusedError) else "Can't reach OBS", "bad")
                self._drain(q, e)
                stop.wait(delay)
                delay = min(self.RETRY_MAX, delay * 2)
                continue
            if stop.is_set():
                conn.close()
                break
            delay = 2.0
            self.connected = True
            st("Connected", "good")
            try:
                while not stop.is_set():
                    self._maybe_sync(conn)
                    try:
                        job = q.get(timeout=0.02)
                    except queue.Empty:
                        wait = self._sync_wait()
                        conn.idle(0.2 if wait is None else min(0.2, max(0.01, wait)))
                        continue
                    if job is None:
                        break
                    fn, fut = job
                    if not fut.set_running_or_notify_cancel():
                        continue
                    try:
                        fut.set_result(fn(conn))
                    except (OSError, wsclient.WsError) as e:
                        fut.set_exception(e)
                        raise
                    except Exception as e:  # noqa: BLE001 - OBS atsakė klaida: ryšys lieka
                        fut.set_exception(e)
            except (OSError, wsclient.WsError):
                pass
            finally:
                if stop is self._stop:
                    self.connected = False
                conn.close()
            if not stop.is_set():
                st("OBS closed", "bad")
                stop.wait(delay)
        if stop is self._stop:
            self.connected = False
        self._drain(q, ObsError("Not connected to OBS"))

    @staticmethod
    def _drain(q, err):
        while True:
            try:
                job = q.get_nowait()
            except queue.Empty:
                return
            if job is not None and job[1].set_running_or_notify_cancel():
                job[1].set_exception(ObsError(str(err)))
