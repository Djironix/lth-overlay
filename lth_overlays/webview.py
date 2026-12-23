"""Vietiniai puslapiai (Studio, programos peržiūra) programos viduje per Qt WebEngine.

Qt WebEngine yra tik pilname Windows pakete (PySide6-Addons + PySide6-WebEngine). Kūrimo aplinkoje ar senesniame
diegime jo gali nebūti - tada available() == False ir Studio atidaroma naršyklėje.

Saugumas ir atmintis:
- profilis be disko (off-the-record): jokio podėlio, slapukų ar leidimų diske;
- kamera, mikrofonas, vieta, pranešimai ir kiti leidimai - visada atmetami;
- iššokantys langai blokuojami; nuorodos už 127.0.0.1 / localhost ribų atidaromos sistemos naršyklėje;
- kontekstinis meniu tik su redagavimo veiksmais (be „Inspect“);
- vaizdas kuriamas tik kai reikia ir sunaikinamas (destroy) - kai nerodomas, nieko nekainuoja.
"""
from __future__ import annotations

import importlib.util
import os

from PySide6.QtCore import QUrl

LOCAL_HOSTS = ("127.0.0.1", "localhost")
INTERNAL_SCHEMES = ("about", "data", "blob")
_available = None


def available() -> bool:
    """Ar Qt WebEngine įdiegtas (be įkėlimo - pigu)."""
    global _available
    if _available is None:
        if os.environ.get("LTH_NO_WEBENGINE") == "1":
            _available = False
        else:
            try:
                _available = all(importlib.util.find_spec(f"PySide6.{m}") is not None
                                 for m in ("QtWebEngineWidgets", "QtQuick"))
            except (ImportError, ValueError):
                _available = False
    return _available


_gpu = True


def set_gpu(on: bool):
    """False - Studio piešia procesorius (Stream > Settings > Performance). Veikia tik iki pirmo vaizdo sukūrimo."""
    global _gpu
    _gpu = bool(on)


def prepare_app():
    """Prieš kuriant QApplication: WebEngine reikalauja bendrų OpenGL kontekstų. Nieko nekainuoja, jei jo nėra."""
    if not available():
        return
    from PySide6.QtCore import QCoreApplication, Qt
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)


def is_local(url: QUrl) -> bool:
    return url.scheme() in INTERNAL_SCHEMES or (url.scheme() in ("http", "https", "ws")
                                                 and url.host().lower() in LOCAL_HOSTS)


def camera_origin_ok(url: QUrl) -> bool:
    """Kamera - tik mūsų serverio puslapiui (http://127.0.0.1:<port>)."""
    return url.scheme() == "http" and url.host().lower() in LOCAL_HOSTS


def _open_external(url: QUrl) -> bool:
    if url.scheme() in ("http", "https") and not is_local(url):
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(url)
        return True
    return False


def _flags():
    """Chromium parametrai - tik kol WebEngine dar nepaleistas. Kalba - en-US (pakete tik en-US.pak)."""
    cur = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    if "--lang=" not in cur:
        cur = (cur + " --lang=en-US").strip()
    if not _gpu and "--disable-gpu" not in cur:
        cur += " --disable-gpu --disable-gpu-compositing"
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = cur


_classes = None


def _ptr(obj) -> int:
    import shiboken6
    return shiboken6.getCppPointer(obj)[0]


def _make_classes():
    global _classes
    if _classes is not None:
        return _classes
    _flags()
    # Būtina: programoje yra Python įvykių filtras visai programai (WheelGuard). Be įkelto QtQuick modulio
    # shiboken nežino WebEngine vidinių Qt Quick objektų tipų ir programa nulūžta (patikrinta su PySide6 6.12).
    import PySide6.QtQuick  # noqa: F401
    from PySide6.QtCore import Qt
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QMenu

    WA = QWebEnginePage.WebAction
    MENU_KEEP = tuple(getattr(WA, n) for n in ("Undo", "Redo", "Cut", "Copy", "Paste", "PasteAndMatchStyle",
                                                "SelectAll", "CopyLinkToClipboard", "CopyImageToClipboard")
                      if hasattr(WA, n))

    class _Catcher(QWebEnginePage):
        """Iššokančio lango „gaudyklė“: išorinę nuorodą atidaro naršyklėje, vietinį langą blokuoja."""

        def __init__(self, profile, parent):
            super().__init__(profile, parent)
            self._done = False

        def acceptNavigationRequest(self, url, nav_type, is_main):  # noqa: N802
            if not self._done:
                self._done = True
                _open_external(url)
                self.deleteLater()
            return False

    class LocalPage(QWebEnginePage):
        def __init__(self, profile, parent, camera=False):
            super().__init__(profile, parent)
            self.external_opened = []  # testams
            self.camera = bool(camera)  # Studio: kamera leidžiama tik vietiniam puslapiui; visa kita - ne
            if hasattr(self, "permissionRequested"):
                self.permissionRequested.connect(self._permission)
            elif hasattr(self, "featurePermissionRequested"):  # senesnis Qt
                self.featurePermissionRequested.connect(self._feature)

        def _permission(self, perm):
            from PySide6.QtWebEngineCore import QWebEnginePermission
            if (self.camera and perm.permissionType() == QWebEnginePermission.PermissionType.MediaVideoCapture
                    and camera_origin_ok(perm.origin())):
                perm.grant()
            else:
                perm.deny()

        def _feature(self, origin, feat):
            ok = self.camera and feat == QWebEnginePage.Feature.MediaVideoCapture and camera_origin_ok(origin)
            P = QWebEnginePage.PermissionPolicy
            self.setFeaturePermission(origin, feat, P.PermissionGrantedByUser if ok else P.PermissionDeniedByUser)

        def acceptNavigationRequest(self, url, nav_type, is_main):  # noqa: N802
            if is_local(url):
                return True
            if is_main and _open_external(url):
                self.external_opened.append(url.toString())
            return False

        def createWindow(self, _type):  # noqa: N802
            return _Catcher(self.profile(), self)

        def javaScriptConsoleMessage(self, *a):  # noqa: N802 - tylu
            pass

    class LocalView(QWebEngineView):
        def __init__(self, parent=None, muted=False, camera=False):
            super().__init__(parent)
            # profilis be vardo = off-the-record (niekas nerašoma į diską); tėvas - laikiklis, ne vaizdas,
            # kad būtų sunaikintas po puslapio
            self._holder = parent
            prof = QWebEngineProfile(parent)
            prof.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
            prof.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies)
            if hasattr(prof, "setPersistentPermissionsPolicy"):
                prof.setPersistentPermissionsPolicy(
                    QWebEngineProfile.PersistentPermissionsPolicy.AskEveryTime)
            prof.downloadRequested.connect(lambda item: item.cancel())
            self.profile_ = prof
            page = LocalPage(prof, self, camera=camera)
            page.setAudioMuted(bool(muted))
            self.setPage(page)
            self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.customContextMenuRequested.connect(self._menu)

        def _menu(self, pos):
            menu = self.createStandardContextMenu()
            if menu is None:
                return
            keep = {_ptr(self.page().action(a)) for a in MENU_KEEP}
            for act in list(menu.actions()):
                if not act.isSeparator() and _ptr(act) not in keep:
                    menu.removeAction(act)
            prev_sep = True
            for act in list(menu.actions()):  # be dvigubų / kraštinių skyriklių
                if act.isSeparator():
                    if prev_sep:
                        menu.removeAction(act)
                    prev_sep = True
                else:
                    prev_sep = False
            acts = menu.actions()
            if acts and acts[-1].isSeparator():
                menu.removeAction(acts[-1])
            if menu.actions():
                menu.exec(self.mapToGlobal(pos))
            menu.deleteLater()

        def destroy_later(self, now=False):
            """Vaizdas (kartu ir jo puslapis), tada profilis - profilis negali išnykti anksčiau už puslapį.
            now - iškart (programos pabaiga: po QApplication nieko neturi likti)."""
            page, prof = self.page(), self.profile_
            self.hide()
            try:
                page.setAudioMuted(True)
                page.triggerAction(QWebEnginePage.WebAction.Stop)
            except RuntimeError:
                pass
            if now:
                import shiboken6
                shiboken6.delete(self)
                shiboken6.delete(prof)
            else:
                self.deleteLater()
                prof.deleteLater()

    _classes = {"LocalPage": LocalPage, "LocalView": LocalView, "QMenu": QMenu}
    return _classes


FIT_PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;background:#000;overflow:hidden;width:100%%;height:100%%}
iframe{position:absolute;left:0;top:0;width:1920px;height:1080px;border:0;transform-origin:0 0}
</style></head><body><iframe id="f" src="%s" allow="autoplay"></iframe><script>
function fit(){const k=Math.min(innerWidth/1920,innerHeight/1080),f=document.getElementById("f");
f.style.transform="scale("+k+")";f.style.left=((innerWidth-1920*k)/2)+"px";f.style.top=((innerHeight-1080*k)/2)+"px";}
addEventListener("resize",fit);fit();
</script></body></html>"""


def make_view(holder, url: str, muted: bool = False, fit: bool = False, camera: bool = False):
    """QWebEngineView su vietiniu puslapiu. holder - ilgiau gyvenantis valdiklis (profilio tėvas). None - nepavyko.
    fit - 1920x1080 puslapis sumažinamas iki vaizdo dydžio (peržiūra)."""
    if not available():
        return None
    try:
        cls = _make_classes()["LocalView"]
    except ImportError:  # pvz. QApplication sukurtas be AA_ShareOpenGLContexts arba trūksta modulio
        return None
    view = cls(holder, muted=muted, camera=camera)
    if fit:
        base, _, name = url.rpartition("/")
        view.setHtml(FIT_PAGE % name, QUrl(base + "/"))
    else:
        view.setUrl(QUrl(url))
    return view


def destroy_view(view, now: bool = False):
    if view is None:
        return
    try:
        view.destroy_later(now)
    except RuntimeError:  # jau sunaikintas
        pass
