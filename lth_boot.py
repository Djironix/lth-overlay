"""Atnaujinimo pritaikymas paleidžiant (prieš įkeliant programą).

LTH Overlays.exe paleidžia python\\pythonw.exe app\\run.py. run.py pirmiausia iškviečia apply_pending():
jei Control Center'yje buvo paspausta „Update & restart“, %APPDATA%\\LTH Overlays\\updates\\pending.json
nurodo parsiųstą ir patikrintą (SHA-256) zip. Jo turinys pakeičia programos aplanką (lth_overlays,
lth_timing ...), sena versija lieka app\\_prev. Jei nauja versija nepasileidžia - rollback() grąžina seną.
Tik standartinė biblioteka: šis failas turi veikti net jei kita programos dalis sugadinta.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import zipfile

APP = os.path.dirname(os.path.abspath(__file__))
ITEMS = ("lth_overlays", "lth_timing", "lth_boot.py", "tools")


def data_dir() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "LTH Overlays")


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _log(text: str):
    try:
        os.makedirs(os.path.join(data_dir(), "updates"), exist_ok=True)
        with open(os.path.join(data_dir(), "updates", "update.log"), "a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    except OSError:
        pass


def _rm(path):
    if os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)
    elif os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


ADDON_PREFIX = "python/Lib/site-packages/PySide6/"


def apply_addon(zpath: str, sha: str, app: str = APP) -> bool:
    """Studio variklis (Qt WebEngine): failai tik į python/Lib/site-packages/PySide6/ šalia app aplanko.
    Qt dar neįkeltas (run.py tai daro prieš importuodamas programą). Pirma viskas išskleidžiama į
    laikiną aplanką, tik tada perkeliama - nutrūkus pusiaukelėje, PySide6 lieka nepaliestas."""
    root = os.path.dirname(os.path.abspath(app))
    site = os.path.join(root, *ADDON_PREFIX.split("/"))
    stage = os.path.join(root, "python", "_addon")
    if not os.path.isdir(site):
        _log("studio engine: no PySide6 folder - skipped")
        return False
    if not os.path.isfile(zpath) or _sha256(zpath) != sha.lower():
        _log("studio engine: file missing or checksum mismatch - skipped")
        _rm(zpath)
        return False
    _rm(stage)
    try:
        names = []
        with zipfile.ZipFile(zpath) as z:
            for m in z.infolist():
                name = m.filename.replace("\\", "/")
                if not name.startswith(ADDON_PREFIX) or name.endswith("/") or ".." in name.split("/"):
                    continue
                rel = name[len(ADDON_PREFIX):]
                dst = os.path.join(stage, *rel.split("/"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with z.open(m) as src, open(dst, "wb") as out:
                    shutil.copyfileobj(src, out)
                names.append(rel)
        if "QtWebEngineWidgets.pyd" not in names:
            raise ValueError("not a Studio engine package")
        # Python moduliai, pagal kuriuos programa sprendžia, ar variklis yra, - paskutiniai
        last = ("QtWebEngineWidgets.pyd", "QtQuick.pyd")
        for rel in sorted(names, key=lambda n: n in last):
            dst = os.path.join(site, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            os.replace(os.path.join(stage, *rel.split("/")), dst)
        _log(f"studio engine installed ({len(names)} files)")
        return True
    except Exception as e:  # noqa: BLE001
        _log(f"studio engine failed: {e!r}")
        return False
    finally:
        _rm(stage)
        _rm(zpath)


def apply_pending(app: str = APP) -> str | None:
    """Pritaiko laukiantį atnaujinimą (ir/ar Studio variklį). Grąžina naują versiją arba None."""
    pend = os.path.join(data_dir(), "updates", "pending.json")
    if not os.path.isfile(pend):
        return None
    try:
        with open(pend, encoding="utf-8") as fh:
            info = json.load(fh)
        if not isinstance(info, dict):
            raise ValueError("pending.json")
    except (OSError, ValueError):
        _rm(pend)
        return None
    _rm(pend)  # vieną kartą - net jei nepavyks, nesisuksim ratu
    if info.get("addon"):
        apply_addon(str(info["addon"]), str(info.get("addon_sha256") or ""), app)
    try:
        zpath, sha, ver = info["zip"], info["sha256"].lower(), info["version"]
    except (KeyError, AttributeError):
        return None
    if not os.path.isfile(zpath) or _sha256(zpath) != sha:
        _log(f"update {ver}: file missing or checksum mismatch - skipped")
        return None
    new = os.path.join(app, "_new")
    prev = os.path.join(app, "_prev")
    swapped = False  # kol dabartiniai failai nepajudinti, grąžinti nėra ko (_prev - dar ankstesnė versija)
    _rm(new)
    try:
        with zipfile.ZipFile(zpath) as z:
            for m in z.infolist():
                name = m.filename.replace("\\", "/")
                if not name.startswith("app/") or ".." in name.split("/"):
                    continue  # tik app/ aplankas, jokių kelių už jo ribų
                rel = name[4:]
                if not rel or name.endswith("/"):
                    continue
                dst = os.path.join(new, *rel.split("/"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with z.open(m) as src, open(dst, "wb") as out:
                    shutil.copyfileobj(src, out)
        for need in ("lth_overlays/__init__.py", "lth_timing/__init__.py"):
            if not os.path.isfile(os.path.join(new, *need.split("/"))):
                raise ValueError(f"{need} missing in the update")
        _rm(prev)
        os.makedirs(prev, exist_ok=True)
        swapped = True
        for item in ITEMS:
            cur = os.path.join(app, item)
            if os.path.exists(cur):
                if item == "lth_boot.py":
                    shutil.copy2(cur, os.path.join(prev, item))
                else:
                    os.replace(cur, os.path.join(prev, item))
        for item in os.listdir(new):
            if item == "run.py":
                continue  # run.py vykdomas dabar - jo nekeičiam (jis paprastas ir stabilus)
            dst = os.path.join(app, item)
            if os.path.isdir(dst):
                _rm(dst)
            os.replace(os.path.join(new, item), dst)
        _rm(new)
        _rm(zpath)
        _log(f"updated to {ver}")
        return ver
    except Exception as e:  # noqa: BLE001
        _log(f"update {ver} failed: {e!r}" + (" - restoring" if swapped else ""))
        if swapped:
            rollback(app)
        _rm(new)
        return None


def rollback(app: str = APP) -> bool:
    """Grąžina ankstesnę versiją iš app\\_prev."""
    prev = os.path.join(app, "_prev")
    if not os.path.isdir(prev) or not os.listdir(prev):
        return False
    for item in os.listdir(prev):
        dst = os.path.join(app, item)
        _rm(dst)
        os.replace(os.path.join(prev, item), dst)
    _log("rolled back to the previous version")
    return True
