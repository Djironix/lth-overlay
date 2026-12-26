"""OBS websocket v5 klientas (OBS 28+, numatytas prievadas 4455) per mūsų wsclient.

Visas tinklo darbas - vienoje darbo gijoje; UI gija tik deda darbus į eilę (connect, setup_stream,
sync_sources) ir gauna būseną per Qt signalą. Niekas neblokuoja UI.

setup_stream sukuria (arba atnaujina) vieną sceną „LTH Stream“: apačioje du vaizdo šaltiniai - iRacing UI
programos langas („LTH iRacing UI“, window capture; Starting soon / BRB žaidimo rėme) ir simuliatorius
(„LTH Game“, game capture; Live per visą ekraną), virš jų „LTH Camera“ (tik jei kamerą rodo OBS), viršuje
LTH puslapis („LTH Graphics“, /stream/program), o pačiame viršuje - Streamlabs Alert Box („LTH Alerts“, atskiras
naršyklės šaltinis; tik jei būsenoje yra gera streamlabs.alert_url). Tarp jų - Streamlabs Chat Box („LTH Chat“,
pokalbių langelio vietoje ir dydžio; įjungtas tik jei nuoroda gera ir pokalbiai rodomi dabartinėje scenoje).
Intro / Outro - nė vieno vaizdo šaltinio.
Puslapis pats seka sceną (intro / starting / live / brb / outro); sync_sources tik perdėlioja vaizdo šaltinius
ir kamerą pagal dabartinę sceną (sutraukiama: ne dažniau kaip kas 150 ms). Žmogaus šaltinių nelietė.
Žaidimo vaizdas, platesnis už 16:9 (trys monitoriai, 21:9, 32:9), apkarpomas iš šonų - matosi centras per visą
ekraną. Tai daroma VIENĄ kartą: kai pirmą kartą sužinomas žaidimo dydis ir vėliau tik jam ar OBS drobei pasikeitus
(fit_game; dydis įsimenamas ir tarp paleidimų). Įjungiant Live vaizdas nebeperstatomas, o ranka OBS'e pakeistas
dydis lieka. OBS išjungto šaltinio dydį rodo 0x0, todėl 0x0 niekada nereiškia „nebekarpyti“.
Kol prisijungta, kas CHECK_S tikrinama: ar pasikeitė žaidimo dydis ir ar „LTH Graphics“ vis dar viršuje.
„LTH Screen“ (monitor capture): Not in game / BRB rėme vietoj iRacing UI, jei būsenoje game_frame == "screen"
(sukuriamas tada, kai pasirenkama). Kitaip setup_stream jį išjungia (neištrina), sync_sources nebeįjungia
(nebent naujų šaltinių scenoje dar nėra - tada jis valdomas kaip anksčiau).
"""
from __future__ import annotations

import base64
import copy
import hashlib
import itertools
import json
import queue
import re
import sys
import threading
import time
from concurrent.futures import Future

from PySide6.QtCore import QObject, Signal

from . import wsclient
from .log import log_exc, notice
from .obs import STREAM_SCENES as SCENES

DEFAULT_PORT = 4455
STREAM_SCENE = "LTH Stream"
SCREEN = "LTH Screen"  # visas monitorius: Not in game / BRB, jei pasirinkta; seniau (iki 2026-12) - viskam
UI = "LTH iRacing UI"  # iRacing UI programos langas: Starting soon / BRB
GAME = "LTH Game"  # simuliatorius: Live
CAPTURES = (UI, GAME)
CAMERA = "LTH Camera"
GRAPHICS = "LTH Graphics"
ALERTS = "LTH Alerts"  # Streamlabs Alert Box - atskiras naršyklės šaltinis pačiame viršuje
CHAT = "LTH Chat"  # Streamlabs Chat Box - atskiras naršyklės šaltinis po alertais, virš grafikos
DEFAULT_CHAT = (1460, 140, 420, 560)  # kaip engine.js chatRect
CANVAS = (1920, 1080)
DEFAULT_GAME = (560, 300, 800, 450)
SYNC_GAP_S = 0.15
CHECK_S = 2.0  # kas kiek prisijungus tikrinama žaidimo vaizdo dydis ir sluoksnių tvarka
FIRST_FIT_S = 0.3  # kol žaidimo dydis dar niekada nežinotas - tikrinama dažniau, kad iškart būtų geras
STABLE_CHECKS = 2  # naujas dydis turi pasikartoti tiek kartų (paleidžiant žaidimą langas trumpam būna mažas)
WIDE_TOLERANCE = 1.01  # šaltinis iki 1 % platesnis už rėmą dar nepjaunamas

# OBS lango atpažinimas (pavadinimas, klasė, exe). Abu šaltiniai ieško pagal exe (priority 2),
# todėl pavadinimas / klasė svarbūs tik kol langas dar neatidarytas.
UI_WINDOW = ("iRacing UI", "Chrome_WidgetWin_1", "iRacingUI.exe")  # naujoji UI - Electron programa
GAME_WINDOW = ("iRacing.com Simulator", "SimWinClass", "iRacingSim64DX11.exe")
PRIORITY_EXE = 2  # OBS: 0 - klasė, 1 - pavadinimas, 2 - exe
SCREEN_CAPTURE = ("monitor_capture", {"capture_cursor": True})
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


def screen_frame(state: dict) -> bool:
    """Ar Not in game / BRB rėme rodomas visas monitorius (kitaip - iRacing UI langas)."""
    return (state or {}).get("game_frame") == "screen"


def main_monitor(items) -> str:
    """Pagrindinis monitorius iš OBS „monitor_id“ sąrašo: [{itemName: "Dell: 2560x1440 @ 0,0 (Primary Monitor)",
    itemValue}]. Pagrindinis Windows monitorius visada prasideda taške 0,0 (žodis „Primary“ - išverstas)."""
    ok = [(str(i.get("itemName") or ""), str(i.get("itemValue") or "")) for i in items or []]
    ok = [(n, v) for n, v in ok if v and v != "DUMMY"]
    return next((v for n, v in ok if re.search(r"@ 0,0(?!\d)", n)), ok[0][1] if ok else "")


def auth_string(password: str, salt: str, challenge: str) -> str:
    """obs-websocket v5: base64(sha256(base64(sha256(password + salt)) + challenge))"""
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()


class ObsError(Exception):
    pass


def not_added(name: str):
    """OBS atsisakė įdėti šaltinį (kviesti iš except): žiūrovai jo nemato, o žmogus kitaip nesužinotų."""
    log_exc(f"obs_add:{name}", f"{name} not added to OBS")
    notice(f"obs_add:{name}", f'"{name}" could not be added to OBS. Press Set up in OBS in Stream > Settings.')


# ---------------------------------------------------------------- išdėstymas (gryni skaičiavimai)
def layout_canvas(layout: dict) -> tuple:
    return tuple((layout.get("canvas") or CANVAS)[:2])


def camera_rect(layout: dict, cam: dict) -> tuple:
    """Kameros stačiakampis 1920x1080 koordinatėse pagal layout.json ir state.camera."""
    cw, ch = layout_canvas(layout)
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
    cw, ch = layout_canvas(layout)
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
    """Vaizdo šaltinių ir kameros vieta dabartinei scenai (taip pat kaip logic.js gameRect / camRect).
    -> {UI | GAME | SCREEN | CAMERA: (stačiakampis | None, įjungtas)}
    UI - Not in game / BRB žaidimo rėme; GAME - Live per visą ekraną; SCREEN - rėme vietoj UI, jei pasirinkta,
    kitaip (senas, nemigruotas) - abu atvejai."""
    scene = state.get("scene")
    if scene not in SCENES:
        scene = "starting"
    cw, ch = layout_canvas(layout)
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
    if screen_frame(state):
        screen, ui = ui, (ui[0], False)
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


def wide_crop(src_w, src_h, box_w, box_h) -> int:
    """Kiek pikselių nupjauti iš kairės ir iš dešinės (po lygiai), kad platesnis už rėmą vaizdas (trys
    monitoriai, 21:9, 32:9) rodytų tik centrą rėmo proporcijomis. 3x16:9 -> lygiai vidurinis monitorius.
    Siauresni (16:10, 4:3) ir dar nepagauti (0x0) šaltiniai nepjaunami."""
    try:
        w, h, bw, bh = float(src_w or 0), float(src_h or 0), float(box_w), float(box_h)
    except (TypeError, ValueError):
        return 0
    if w <= 0 or h <= 0 or bw <= 0 or bh <= 0:
        return 0
    keep = h * bw / bh  # matomo centro plotis šaltinio pikseliais
    if w <= keep * WIDE_TOLERANCE:
        return 0
    return int(round((w - keep) / 2))


def capture_transform(rect, canvas_in, canvas_out, size=None) -> dict:
    """Žaidimo vaizdas: rect_transform (talpinama į rėmą, centruojama) + šonų apkarpymas plačiam šaltiniui."""
    return with_crop(rect_transform(rect, canvas_in, canvas_out), size)


def with_crop(tr: dict, size) -> dict:
    """Transformacijos (su rėmu) kopija su šonų apkarpymu pagal šaltinio dydį."""
    tr = dict(tr)
    c = wide_crop(size[0], size[1], tr["boundsWidth"], tr["boundsHeight"]) if size else 0
    tr["cropLeft"] = tr["cropRight"] = c
    return tr


def _widget_url(state: dict, key: str, kind: str):
    sl = (state or {}).get("streamlabs")
    if not isinstance(sl, dict) or key not in sl:
        return None
    from . import streampkg  # čia, ne viršuje: streampkg importuoja šį modulį
    url = streampkg.clean_widget_url(str(sl.get(key) or ""))
    if not url or streampkg.widget_problem(url, kind):
        return ""
    return url


def alert_url(state: dict):
    """Streamlabs Alert Box nuoroda iš būsenos (state["streamlabs"]["alert_url"]).
    -> švari nuoroda; "" - nėra arba ne Alert Box nuoroda; None - būsenoje jos išvis nėra (nieko neliesti)."""
    return _widget_url(state, "alert_url", "alert-box")


def chat_url(state: dict):
    """Streamlabs Chat Box nuoroda iš būsenos (state["streamlabs"]["chat_url"]) - kaip alert_url."""
    return _widget_url(state, "chat_url", "chat-box")


def chat_plan(state: dict) -> tuple:
    """Pokalbių langelis dabartinėje scenoje (kaip engine.js chatRect / isHidden("chat", true)).
    -> (stačiakampis 1920x1080 koordinatėse, rodomas): numatytai paslėptas, rodomas tik jei hidden aiškiai false."""
    scene = (state or {}).get("scene")
    if scene not in SCENES:
        scene = "starting"
    over = (state.get("layout") or {}).get(scene) if isinstance(state.get("layout"), dict) else None
    o = over.get("chat") if isinstance(over, dict) else None
    o = o if isinstance(o, dict) else {}
    rect = _rect(o.get("rect")) or DEFAULT_CHAT
    return tuple(rect), o.get("hidden") is not None and not o.get("hidden")


def chat_size(rect) -> tuple:
    """Naršyklės šaltinio dydis - langelio dydis puslapio pikseliais (Streamlabs piešia tokio dydžio)."""
    return (max(1, int(round(rect[2]))), max(1, int(round(rect[3]))))


def chat_settings(url: str, rect) -> dict:
    """„LTH Chat“ nustatymai: langelio dydis; kaip alertai - neišjungiamas paslėptas, neperkraunamas."""
    w, h = chat_size(rect)
    return {"url": url, "width": w, "height": h, "shutdown": False, "restart_when_active": False}


def alerts_settings(url: str, canvas_out) -> dict:
    """„LTH Alerts“ nustatymai: visa drobė; garsas - OBS numatytai (reroute_audio nenustatomas)."""
    return {"url": url, "width": int(canvas_out[0]), "height": int(canvas_out[1]), "shutdown": False,
            "restart_when_active": False}


def order_fixes(listed) -> list:
    """Sluoksnių tvarka „LTH Stream“ scenoje (OBS: didžiausias sceneItemIndex - viršuje). Vaizdo šaltiniai turi
    būti po kamera, grafika, pokalbiais ir alertais; „LTH Graphics“ - virš visų, išskyrus „LTH Chat“ ir „LTH Alerts“;
    „LTH Chat“ - virš visų, išskyrus „LTH Alerts“, kuris pats viršutinis.
    Žmogaus šaltinių tarpusavio tvarka neliečiama.
    -> [(sceneItemId, naujas indeksas)] - SetSceneItemIndex eilės tvarka; [] - tvarka gera."""
    items = sorted(enumerate(listed or []), key=lambda p: (p[1].get("sceneItemIndex", p[0]), p[0]))
    order = [(it.get("sourceName"), it.get("sceneItemId")) for _, it in items]  # iš apačios į viršų
    moves = []

    def move(item, index):
        order.remove(item)
        order.insert(index, item)
        moves.append((item[1], index))
    over = [i for i, (name, _) in enumerate(order) if name in (CAMERA, GRAPHICS, CHAT, ALERTS)]
    if over:
        low = min(over)
        for item in [it for i, it in enumerate(order) if it[0] in (SCREEN, *CAPTURES) and i > low]:
            move(item, 0)
    for top, allowed in ((GRAPHICS, (GRAPHICS, CHAT, ALERTS)), (CHAT, (CHAT, ALERTS)), (ALERTS, (ALERTS,))):
        mine = [it for it in order if it[0] == top]
        if mine and any(name not in allowed for name, _ in order[order.index(mine[0]):]):
            for item in mine:
                move(item, len(order) - 1)
    return moves


def full_transform(canvas_out) -> dict:
    return {"positionX": 0.0, "positionY": 0.0, "rotation": 0.0, "alignment": 5,
            "boundsType": "OBS_BOUNDS_STRETCH", "boundsAlignment": 0,
            "boundsWidth": float(canvas_out[0]), "boundsHeight": float(canvas_out[1]),
            "cropLeft": 0, "cropRight": 0, "cropTop": 0, "cropBottom": 0}


# ---------------------------------------------------------------- sinchroninis ryšys (darbo gijai)
class ObsConnection:
    """Vienas prisijungęs seansas. Metodai blokuoja - kviesti tik darbo gijoje."""

    def __init__(self, host: str, port: int, password: str = "", timeout: float = 5.0, game_fit=None):
        self.ws = wsclient.connect(f"ws://{host}:{int(port)}", timeout=timeout)
        self.timeout = timeout
        self._ids = itertools.count(1)
        self.sent = {}  # sceneItemId -> paskutinė mūsų nusiųsta transformacija (check_sources nekartoja)
        self.game_fit = tuple(game_fit) if game_fit else None  # (žaidimo w, h, drobės w, h), kuriems jau pritaikyta
        self.new_size = (None, 0)  # (naujas žaidimo dydis, kiek kartų iš eilės matytas)
        self.screen_failed = False  # „LTH Screen“ sukurti nepavyko (nebebandom)
        self.alerts_url = None  # paskutinė „LTH Alerts“ nuoroda, kurią nusiuntėm į OBS
        self.alerts_failed = None  # nuoroda, su kuria „LTH Alerts“ sukurti nepavyko (nebebandom)
        self.chat_url = None  # paskutinė „LTH Chat“ nuoroda, kurią nusiuntėm į OBS
        self.chat_size = None  # paskutinis „LTH Chat“ dydis (width, height), kurį nusiuntėm į OBS
        self.chat_failed = None  # nuoroda, su kuria „LTH Chat“ sukurti nepavyko (nebebandom)
        try:
            hello = self._recv_op(0)
            ident = {"rpcVersion": 1, "eventSubscriptions": 0}
            auth = hello.get("authentication")
            if auth:
                if not password:
                    raise ObsError("OBS wants a password")
                ident["authentication"] = auth_string(password, auth.get("salt", ""), auth.get("challenge", ""))
            self.ws.send_text(json.dumps({"op": 1, "d": ident}))
            self._recv_op(2)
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

    def scene_items(self) -> list:
        """„LTH Stream“ šaltiniai; scenos nėra - ObsError."""
        return self.request("GetSceneItemList", {"sceneName": STREAM_SCENE}).get("sceneItems", [])

    def input_names(self) -> set:
        return {i.get("inputName") for i in self.request("GetInputList").get("inputs", [])}

    def add_input(self, name: str, kind: str, settings: dict, on: bool):
        """Naujas šaltinis „LTH Stream“ scenoje. -> sceneItemId"""
        return self.request("CreateInput", {"sceneName": STREAM_SCENE, "inputName": name, "inputKind": kind,
                                            "inputSettings": settings, "sceneItemEnabled": on}).get("sceneItemId")

    def add_item(self, name: str, on: bool):
        """OBS'e jau esantis šaltinis įdedamas į „LTH Stream“. -> sceneItemId"""
        return self.request("CreateSceneItem", {"sceneName": STREAM_SCENE, "sourceName": name,
                                                "sceneItemEnabled": on}).get("sceneItemId")

    def change_input(self, name: str, settings: dict):
        self.request("SetInputSettings", {"inputName": name, "inputSettings": settings, "overlay": True})

    def switch_item(self, iid, on: bool):
        self.request("SetSceneItemEnabled", {"sceneName": STREAM_SCENE, "sceneItemId": iid, "sceneItemEnabled": on})

    def source_size(self, scene: str, iid) -> tuple:
        """Šaltinio tikras dydis (game capture: 0x0, kol žaidimas nepagautas)."""
        r = self.request("GetSceneItemTransform", {"sceneName": scene, "sceneItemId": iid}, check=False)
        t = r.get("sceneItemTransform") or {}
        try:
            return (int(round(float(t.get("sourceWidth") or 0))), int(round(float(t.get("sourceHeight") or 0))))
        except (TypeError, ValueError):
            return (0, 0)

    def fit_game(self, scene: str, iid, rect, canvas_in, canvas_out, force: bool = False, sure: bool = False) -> int:
        """Žaidimo vaizdo vieta ir apkarpymas - tik kai reikia: force (Set up in OBS), pirmą kartą sužinojus dydį,
        jam ar drobei pasikeitus. Kitais atvejais neliečiama (nei įjungus Live, nei žmogui pakeitus ranka).
        sure - naujo dydžio nelaukti pasikartojant. -> 1, jei pakeista."""
        size = self.source_size(scene, iid)
        known = self.game_fit[:2] if self.game_fit else None
        if size[0] <= 0 or size[1] <= 0:  # išjungtas ar nepagautas: OBS dydžio nerodo - lieka žinomas
            size = known
        if size is None:
            if force:
                self.set_transform(scene, iid, capture_transform(rect, canvas_in, canvas_out))
            return int(force)
        fit = (*size, *canvas_out)
        if fit == self.game_fit and not force:
            self.new_size = (None, 0)
            return 0
        if known is not None and size != known and not force and not sure:
            seen = self.new_size[1] + 1 if self.new_size[0] == size else 1
            self.new_size = (size, seen)
            if seen < STABLE_CHECKS:
                return 0
        self.new_size = (None, 0)
        tr = capture_transform(rect, canvas_in, canvas_out, size)
        old = known and capture_transform(rect, canvas_in, self.game_fit[2:], known)
        self.game_fit = fit
        if not force and tr in (old, self.sent.get(iid)):  # tas pats apkarpymas (pvz. 1080p -> 1440p)
            return 0
        self.set_transform(scene, iid, tr)
        return 1

    def move_item(self, scene: str, iid, tr: dict) -> int:
        """Transformacija, tik jei kitokia nei paskutinė mūsų siųsta. -> 1, jei siųsta."""
        if self.sent.get(iid) == tr:
            return 0
        self.set_transform(scene, iid, tr)
        return 1

    def enable_item(self, item: dict, on: bool) -> int:
        """Šaltinis įjungiamas / išjungiamas, tik jei OBS'e dabar kitaip. -> 1, jei siųsta."""
        if bool(item.get("sceneItemEnabled", True)) == bool(on):
            return 0
        self.switch_item(item.get("sceneItemId"), bool(on))
        return 1

    def pick_monitor(self):
        """Ką tik sukurtam „LTH Screen“ - pagrindinis monitorius (OBS numatytai nerodo jokio)."""
        r = self.request("GetInputPropertiesListPropertyItems", {"inputName": SCREEN, "propertyName": "monitor_id"},
                         check=False)
        mid = main_monitor(r.get("propertyItems"))
        if mid:
            self.request("SetInputSettings", {"inputName": SCREEN, "inputSettings": {"monitor_id": mid},
                                              "overlay": True}, check=False)

    def set_transform(self, scene: str, iid, tr: dict):
        self.request("SetSceneItemTransform", {"sceneName": scene, "sceneItemId": iid, "sceneItemTransform": tr})
        self.sent[iid] = tr

    def fix_order(self, scene: str, listed) -> int:
        """Grafika viršuje, vaizdo šaltiniai po kamera ir grafika - tik jei tvarka bloga. -> kiek perkelta."""
        moves = order_fixes(listed)
        for iid, index in moves:
            self.request("SetSceneItemIndex", {"sceneName": scene, "sceneItemId": iid, "sceneItemIndex": index})
        return len(moves)

    def check_sources(self, layout: dict, state: dict) -> int:
        """Pigus periodinis patikrinimas: sluoksnių tvarka ir žaidimo vaizdo apkarpymas (jo dydis žinomas tik
        pagavus žaidimą ir gali keistis). Transformacija siunčiama tik pasikeitus. -> kiek pakeista."""
        try:
            listed = self.scene_items()
        except ObsError:
            return 0
        n = self.fix_order(STREAM_SCENE, listed)
        game = next((it for it in listed if it.get("sourceName") == GAME), None)
        rect = source_plan(layout, state)[GAME][0]
        if game is not None and rect is not None and game.get("sceneItemEnabled", True):
            n += self.fit_game(STREAM_SCENE, game.get("sceneItemId"), rect,
                               layout_canvas(layout), self.canvas())
        return n

    # ---- scenos paruošimas ----
    def setup_stream(self, base_url: str, layout: dict, state: dict, windows: bool | None = None) -> dict:
        """Scena „LTH Stream“: iRacing UI ir žaidimas apačioje, (OBS kamera), LTH grafika viršuje;
        ji tampa programos scena. Senas „LTH Screen“ išjungiamas (neištrinamas). -> ataskaita (setup_text)."""
        return _StreamSetup(self, base_url, layout, state, windows).run()

    def _add_browser(self, name: str, settings: dict, on: bool):
        """Naršyklės šaltinis, kurio scenoje dar nėra (žmogus nuorodą įklijavo po setup). -> sceneItemId"""
        if name in self.input_names():
            self.change_input(name, settings)
            return self.add_item(name, on)
        return self.add_input(name, "browser_source", settings, on)

    def sync_alerts(self, listed, state: dict) -> int:
        """„LTH Alerts“ pagal Streamlabs Alert Box nuorodą: yra - įjungtas visose scenose, nuoroda atnaujinama
        (tik pasikeitus); nėra / bloga - išjungiamas (neištrinamas). Scenoje jo dar nėra, o nuoroda gera -
        įdedamas viršuje (žmogus nuorodą įklijavo po setup). -> kiek pakeista."""
        url = alert_url(state)
        if url is None:
            return 0
        it = next((i for i in listed if i.get("sourceName") == ALERTS), None)
        if not url:
            return self.enable_item(it, False) if it is not None else 0
        if it is None:
            if self.alerts_failed == url:
                return 0
            try:
                canvas_out = self.canvas()
                iid = self._add_browser(ALERTS, alerts_settings(url, canvas_out), True)
                self.alerts_url = url
                self.set_transform(STREAM_SCENE, iid, full_transform(canvas_out))
                self.fix_order(STREAM_SCENE, self.scene_items())
            except ObsError:
                self.alerts_failed = url
                not_added(ALERTS)
                return 0
            return 1
        n = 0
        if self.alerts_url != url:
            self.change_input(ALERTS, {"url": url})
            self.alerts_url = url
            n += 1
        return n + self.enable_item(it, True)

    def sync_chat(self, listed, layout: dict, state: dict) -> int:
        """„LTH Chat“ pagal Streamlabs Chat Box nuorodą ir pokalbių langelį dabartinėje scenoje: įjungtas tik jei
        nuoroda gera ir langelis rodomas; vieta - langelio stačiakampis, dydis (width / height) ir nuoroda
        siunčiami tik pasikeitus (vienu SetInputSettings). Nuorodos nėra / bloga - išjungiamas (neištrinamas).
        Scenoje jo dar nėra, o nuoroda gera - įdedamas (žmogus nuorodą įklijavo po setup). -> kiek pakeista."""
        url = chat_url(state)
        if url is None:
            return 0
        it = next((i for i in listed if i.get("sourceName") == CHAT), None)
        if not url:
            return self.enable_item(it, False) if it is not None else 0
        rect, shown = chat_plan(state)
        size = chat_size(rect)
        canvas_in = layout_canvas(layout)
        if it is None:
            if self.chat_failed == url:
                return 0
            try:
                canvas_out = self.canvas()
                iid = self._add_browser(CHAT, chat_settings(url, rect), shown)
                self.chat_url, self.chat_size = url, size
                self.set_transform(STREAM_SCENE, iid, rect_transform(rect, canvas_in, canvas_out))
                self.fix_order(STREAM_SCENE, self.scene_items())
            except ObsError:
                self.chat_failed = url
                not_added(CHAT)
                return 0
            return 1
        n = 0
        upd = {}
        if self.chat_url != url:
            upd["url"] = url
        if self.chat_size != size:
            upd["width"], upd["height"] = size
        if upd:
            self.change_input(CHAT, upd)
            self.chat_url, self.chat_size = url, size
            n += 1
        n += self.move_item(STREAM_SCENE, it.get("sceneItemId"), rect_transform(rect, canvas_in, self.canvas()))
        return n + self.enable_item(it, shown)

    def add_screen(self) -> bool:
        """„LTH Screen“ įdedamas, kai pasirinkta rodyti monitorių, o scenoje jo dar nėra (po setup)."""
        if self.screen_failed:
            return False
        try:
            if SCREEN in self.input_names():
                self.add_item(SCREEN, False)
            else:
                self.add_input(SCREEN, *SCREEN_CAPTURE, False)
                self.pick_monitor()
            return True
        except ObsError:  # pvz. ne Windows
            self.screen_failed = True
            not_added(SCREEN)
            return False

    def sync_sources(self, layout: dict, state: dict) -> int:
        """Vaizdo šaltiniai, kamera, „LTH Chat“ ir „LTH Alerts“ „LTH Stream“ scenoje pagal dabartinę sceną.
        Kuriami tik „LTH Chat“ ir „LTH Alerts“ (žr. sync_chat, sync_alerts).
        Senas „LTH Screen“ laikomas išjungtas, jei scenoje jau yra nauji šaltiniai. Žaidimo vaizdas apkarpomas
        pagal tikrą dydį (žr. wide_crop), sluoksnių tvarka pataisoma, jei bloga. -> kiek pakeista."""
        try:
            listed = self.scene_items()
        except ObsError:
            return 0  # scenos dar nėra
        names = {it.get("sourceName") for it in listed}
        if screen_frame(state) and SCREEN not in names and names & set(CAPTURES) and self.add_screen():
            listed = self.scene_items()
        mine = [it for it in listed if it.get("sourceName") in (UI, GAME, SCREEN, CAMERA)]
        self.fix_order(STREAM_SCENE, listed)  # alertai ir grafika - viršuje (tik jei kas nors juos uždengė)
        n = self.sync_chat(listed, layout, state) + self.sync_alerts(listed, state)
        if not mine:
            return n
        canvas_out = self.canvas()
        canvas_in = layout_canvas(layout)
        where = source_plan(layout, state)
        if names & set(CAPTURES) and not screen_frame(state):
            where[SCREEN] = (None, False)  # nepasirinktas: ekranas lieka išjungtas
        for it in mine:  # pirma vieta, tada įjungimas - eteryje nesimato persistatymo
            rect, on = where[it.get("sourceName")]
            iid = it.get("sceneItemId")
            if rect is not None and it.get("sourceName") == GAME:
                n += self.fit_game(STREAM_SCENE, iid, rect, canvas_in, canvas_out)
            elif rect is not None:
                n += self.move_item(STREAM_SCENE, iid, rect_transform(rect, canvas_in, canvas_out))
            n += self.enable_item(it, on)
        return n


class _StreamSetup:
    """„Set up in OBS“ eiga: kas OBS'e jau yra -> planas (iš apačios į viršų) -> šaltiniai, vietos, tvarka."""

    def __init__(self, conn: ObsConnection, base_url: str, layout: dict, state: dict, windows: bool | None):
        self.conn, self.base_url, self.layout, self.state = conn, base_url, layout, state
        self.windows = windows
        self.plan = []  # (vardas, rūšis, nustatymai, transformacija, įjungtas) - iš apačios į viršų
        self.report = {"created": [], "added": [], "moved": [], "notes": []}

    def run(self) -> dict:
        self._read()
        self._plan_captures()
        self._plan_camera()
        self._plan_pages()
        ids = {}
        for name, kind, settings, tr, on in self.plan:
            ids[name] = self._put(name, kind, settings, on)
            self._place(name, ids[name], settings, tr)
        self._order(ids)
        self.conn.request("SetCurrentProgramScene", {"sceneName": STREAM_SCENE})
        return self.report

    def _note(self, text: str):
        self.report["notes"].append(text)

    def _read(self):
        """Kas OBS'e yra dabar; scena sukuriama, jei jos nėra."""
        c = self.conn
        ver = c.request("GetVersion")
        if self.windows is None:
            plat = str(ver.get("platform") or "").lower()
            self.windows = plat.startswith("win") if plat else sys.platform == "win32"
        self.canvas_out = c.canvas()
        self.canvas_in = layout_canvas(self.layout)
        self.full = (0, 0, *self.canvas_in)
        scenes = {s.get("sceneName") for s in c.request("GetSceneList").get("scenes", [])}
        self.inputs = c.input_names()
        if STREAM_SCENE not in scenes:
            if STREAM_SCENE in self.inputs:
                raise ObsError(f"A source named \"{STREAM_SCENE}\" already exists")
            c.request("CreateScene", {"sceneName": STREAM_SCENE})
            self.report["created"].append(STREAM_SCENE)
        self.listed = c.scene_items()
        self.items = {it.get("sourceName"): it.get("sceneItemId") for it in self.listed}
        self.where = source_plan(self.layout, self.state)

    def _can_add(self, name: str) -> bool:
        """Vaizdo šaltinius kuriam tik Windows; kitur - tik jei žmogus tokį jau turi."""
        return self.windows or name in self.inputs

    def _tr(self, rect) -> dict:
        return rect_transform(rect or self.full, self.canvas_in, self.canvas_out)

    # ---- planas ----
    def _plan_captures(self):
        """iRacing UI, žaidimas ir (jei pasirinktas) visas ekranas."""
        how = {UI: "a window capture of the iRacing UI", GAME: "a game capture of iRacing"}
        for name, (kind, settings) in capture_settings().items():
            rect, on = self.where[name]
            if self._can_add(name):
                self.plan.append((name, kind, settings, self._tr(rect), on))
            else:
                self._note(f"Add {how[name]} named \"{name}\".")
        if screen_frame(self.state):
            rect, on = self.where[SCREEN]
            if self._can_add(SCREEN):
                self.plan.insert(0, (SCREEN, *SCREEN_CAPTURE, self._tr(rect), on))
            else:
                self._note(f"Add a screen capture named \"{SCREEN}\".")
            return
        old = next((it for it in self.listed if it.get("sourceName") == SCREEN), None)
        if old is not None and self.plan:  # migracija: senas ekranas lieka, bet išjungtas
            if old.get("sceneItemEnabled", True):
                self._note(f"Turned off the old \"{SCREEN}\".")
            self.conn.switch_item(old.get("sceneItemId"), False)

    def _plan_camera(self):
        if (self.state.get("camera") or {}).get("source", "lth") == "obs":
            rect, on = self.where[CAMERA]
            if self._can_add(CAMERA):
                self.plan.append((CAMERA, "dshow_input", {}, self._tr(rect), on))
            else:
                self._note(f"Add your camera as a source named \"{CAMERA}\".")
        else:  # kamerą rodo puslapis - OBS kamera nereikalinga
            self._off(CAMERA)

    def _plan_pages(self):
        """LTH puslapis, virš jo Streamlabs pokalbiai ir alertai."""
        full = full_transform(self.canvas_out)
        self.plan.append((GRAPHICS, "browser_source", {"url": f"{self.base_url.rstrip('/')}/stream/program", "width": 1920,
                                                       "height": 1080, "reroute_audio": True, "shutdown": False}, full, True))
        url = chat_url(self.state)  # None - būsenoje nežinoma: „LTH Chat“ neliečiamas; "" - nėra (rodo LTH pokalbiai)
        if url:
            rect, shown = chat_plan(self.state)
            self.plan.append((CHAT, "browser_source", chat_settings(url, rect), self._tr(rect), shown))
            if CHAT not in self.items:
                self._note(f"Streamlabs chat is in \"{CHAT}\".")
        elif url == "":
            self._off(CHAT)
        url = alert_url(self.state)  # None - būsenoje nežinoma: „LTH Alerts“ neliečiamas
        if url:
            self.plan.append((ALERTS, "browser_source", alerts_settings(url, self.canvas_out), full, True))
            if ALERTS not in self.items:
                self._note(f"Streamlabs alerts are on top in \"{ALERTS}\".")
        elif url == "":
            self._off(ALERTS)
            self._note("Add your Streamlabs Alert Box link to show alerts.")

    def _off(self, name: str):
        if name in self.items:
            self.conn.switch_item(self.items[name], False)

    # ---- vykdymas ----
    def _put(self, name, kind, settings, on):
        """Šaltinis scenoje: atnaujinamas, įdedamas esamas arba sukuriamas. -> sceneItemId"""
        c = self.conn
        if kind == "browser_source" and name in self.inputs:
            # mūsų pačių šaltinis: grafikai atnaujinam tik URL (kad nepasentų pasikeitus portui),
            # alertams ir pokalbiams - viską
            c.change_input(name, settings if name in (ALERTS, CHAT) else {"url": settings["url"]})
        if name in self.items:
            self.report["moved"].append(name)
            c.switch_item(self.items[name], on)
            return self.items[name]
        if name in self.inputs:
            iid = c.add_item(name, on)
            self.report["added"].append(name)
            return iid
        iid = c.add_input(name, kind, settings, on)
        self.inputs.add(name)
        self.report["created"].append(name)
        if name == SCREEN:
            c.pick_monitor()
        return iid

    def _place(self, name, iid, settings, tr):
        """Vieta ir ką jau nusiuntėm (kad sync_sources nekartotų)."""
        c = self.conn
        if name == ALERTS:
            c.alerts_url = settings["url"]
        elif name == CHAT:
            c.chat_url, c.chat_size = settings["url"], (settings["width"], settings["height"])
        if name == GAME:  # platus vaizdas (trys monitoriai, 21:9, 32:9) - tik centras
            c.fit_game(STREAM_SCENE, iid, self.full, self.canvas_in, self.canvas_out, force=True)
        else:
            c.set_transform(STREAM_SCENE, iid, tr)

    def _order(self, ids: dict):
        """Vaizdo šaltiniai apačioje (UI, po juo žaidimas), kamera virš žmogaus šaltinių, grafika - viršuje.
        CreateInput deda naują šaltinį į viršų, todėl tvarka nustatoma po visų kūrimų ir dar patikrinama."""
        c = self.conn
        n = len(c.scene_items())
        for name, *_ in self.plan:
            c.request("SetSceneItemIndex", {"sceneName": STREAM_SCENE, "sceneItemId": ids[name],
                                            "sceneItemIndex": 0 if name in (SCREEN, *CAPTURES) else n - 1})
        c.fix_order(STREAM_SCENE, c.scene_items())


def setup_text(r: dict) -> str:
    """setup_stream ataskaita -> trumpas tekstas Stream skirtukui."""
    parts = []
    if r.get("created"):
        parts.append("Created " + ", ".join(r["created"]))
    if r.get("added"):
        parts.append("Added " + ", ".join(r["added"]))
    if not parts:
        parts.append(f"Updated {STREAM_SCENE}")
    parts += [str(n) for n in r.get("notes") or [] if n]
    text = ". ".join(p.rstrip(".") for p in parts)  # pastabos baigiasi tašku - be dvigubų taškų
    return text + "." if parts[-1].endswith(".") else text


# ---------------------------------------------------------------- UI pusė
class ObsWs(QObject):
    """OBS websocket valdymas iš UI gijos. Būsena - signalu status(tekstas, spalva)."""

    status = Signal(str, str)
    setup_done = Signal(bool, str)
    pages_refreshed = Signal()  # OBS puslapis perkrautas po programos atnaujinimo
    game_fitted = Signal(object)  # (žaidimo w, h, drobės w, h) - įsiminti kitam kartui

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
        self._check_data = None  # paskutinė pritaikyta (layout, state) - periodiniam patikrinimui
        self.game_fit = None  # kuriam žaidimo dydžiui ir drobei vaizdas jau pritaikytas (iš nustatymų)
        self.old_page = False  # programa atnaujinta: OBS dar gali laikyti seną „LTH Graphics“ puslapį
        self.sync_count = 0
        self.check_count = 0
        self.check_s = CHECK_S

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

    def setup_stream(self, base_url: str, layout: dict, state: dict) -> Future:
        win = self.windows
        data = (layout, copy.deepcopy(state))

        def job(c):
            r = c.setup_stream(base_url, layout, state, win)
            self._keep_fit(c)
            with self._sync_lock:
                if self._check_data is None:
                    self._check_data = data
            return r
        fut = self._submit(job)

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
            self._check_data = data
        try:
            conn.sync_sources(*data)
            self._keep_fit(conn)
            self.sync_count += 1
        except ObsError:
            log_exc("obs_sync", "OBS sources not updated")

    def _maybe_check(self, conn, due: float) -> float:
        """Periodinis patikrinimas (žaidimo vaizdo dydis, sluoksnių tvarka). -> kito patikrinimo laikas."""
        now = time.monotonic()
        if now < due:
            return due
        with self._sync_lock:
            data = self._check_data
        if data is not None:
            try:
                conn.check_sources(*data)
                self._keep_fit(conn)
                self.check_count += 1
            except ObsError:
                log_exc("obs_check", "OBS sources not checked")
            if conn.game_fit is None and data[1].get("scene") == "live":
                return now + min(self.check_s, FIRST_FIT_S)
        return now + self.check_s

    def _refresh_page(self, conn):
        """Vieną kartą po atnaujinimo: tas pats mygtukas kaip OBS „Refresh cache of current page“."""
        self.old_page = False
        try:
            conn.request("PressInputPropertiesButton", {"inputName": GRAPHICS, "propertyName": "refreshnocache"})
        except ObsError:  # tokio šaltinio dar nėra
            pass
        self.pages_refreshed.emit()

    def _keep_fit(self, conn):
        if conn.game_fit != self.game_fit:
            self.game_fit = conn.game_fit
            self.game_fitted.emit(self.game_fit)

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
                conn = ObsConnection(host, port, password, game_fit=self.game_fit)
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
            check_due = time.monotonic() + self.check_s
            try:
                if self.old_page:
                    self._refresh_page(conn)
                while not stop.is_set():
                    self._maybe_sync(conn)
                    check_due = self._maybe_check(conn, check_due)
                    try:
                        job = q.get(timeout=0.02)
                    except queue.Empty:
                        wait = self._sync_wait()
                        wait = max(0.0, check_due - time.monotonic()) if wait is None else wait
                        conn.idle(min(0.2, max(0.01, wait)))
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
                pass  # OBS uždarytas ar ryšys nutrūko - bandom iš naujo
            except Exception:  # noqa: BLE001 - netikėta klaida: jungiamasi iš naujo, o ne amžinai rodoma „Connected“
                log_exc("obs_thread", "OBS connection stopped")
                delay = 10.0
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
