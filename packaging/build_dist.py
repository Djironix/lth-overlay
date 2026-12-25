"""Builds the Windows distribution folder + zip.

Works on Windows or Linux (cross-download of Windows wheels).

    python packaging/build_dist.py [--python-url URL] [--sign] [--no-web]

Output: dist/LTH Overlays/ and dist/LTH-Overlays-<version>-win64.zip

Antivirus-friendly by design:
- no PyInstaller one-file / UPX packing (the most common false-positive trigger);
- plain portable Python + readable .py files + a tiny launcher with version info;
- nothing is written to the registry, no admin rights;
- updates are only downloaded when the user clicks "Update" (GitHub Releases, SHA-256 checked).

Also writes dist/LTH-Overlays-<version>-update.zip (+ .sha256): only the app/ folder, used by the
in-app updater when the Python / Qt runtime did not change (runtime.txt).

Qt WebEngine (Studio and the Stream Control preview inside the app): PySide6-Addons + PySide6-WebEngine are
downloaded separately and only the files in WEB_KEEP are copied in (no Qt 3D, Multimedia, Charts, QML plugins,
debug paks or other locales). The same files also go into dist/LTH-Overlays-webengine-<runtime>.zip (+ .sha256):
installs without WebEngine (0.8.0 and small updates from it) download it once from the Stream tab.
--no-web builds the old, smaller package.

Supply chain: the Python archive and every wheel are pinned to an exact version and SHA-256 (PY_SHA256,
requirements-app.txt, requirements-web.txt - see tools/update_lock.py). Anything else stops the build.
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lth_timing import VERSION  # noqa: E402

PY_URL = ("https://github.com/astral-sh/python-build-standalone/releases/download/20261026/"
          "cpython-3.13.18+20261026-x86_64-pc-windows-msvc-install_only_stripped.tar.gz")
# SHA256SUMS of that release; the unpacked files also match the 0.9.2 package that is already in use
PY_SHA256 = "7369f7a35f261222a6ac8b3a87c1c88eeebee8af945d85346202591a64038dd3"
APP_LOCK = os.path.join(ROOT, "packaging", "requirements-app.txt")
WEB_LOCK = os.path.join(ROOT, "packaging", "requirements-web.txt")


def locked(path: str) -> list:
    """Užrakinto sąrašo paketai: ["PySide6-Essentials==6.12.0", ...]."""
    with open(path, encoding="utf-8") as fh:
        return re.findall(r"^([A-Za-z0-9_.-]+==[0-9][\w.]*)", fh.read(), re.M)


PACKAGES = locked(APP_LOCK)
WEB_PACKAGES = locked(WEB_LOCK)
QT = PACKAGES[0].split("==")[1]
# Qt WebEngine Widgets + what its DLLs and Python modules load (relative to site-packages/PySide6).
# Python: QtWebEngineWidgets imports QtWebEngineCore, QtNetwork, QtPrintSupport, QtWebChannel; QtQuick (+ QtQml,
# QtOpenGL) is imported first on purpose (see lth_overlays/webview.py). DLLs: dependency closure of those modules
# and QtWebEngineProcess.exe (checked with the PE import tables of the 6.12.0 wheels).
WEB_KEEP = [
    "QtWebEngineWidgets.pyd", "QtWebEngineCore.pyd", "QtWebChannel.pyd", "QtNetwork.pyd", "QtPrintSupport.pyd",
    "QtQuick.pyd", "QtQml.pyd", "QtOpenGL.pyd",
    "Qt6WebEngineWidgets.dll", "Qt6WebEngineCore.dll", "Qt6WebChannel.dll", "Qt6Positioning.dll",
    "Qt6Network.dll", "Qt6PrintSupport.dll", "Qt6OpenGL.dll", "Qt6Qml.dll", "Qt6QmlMeta.dll", "Qt6QmlModels.dll",
    "Qt6QmlWorkerScript.dll", "Qt6Quick.dll", "Qt6QuickWidgets.dll", "pyside6qml.abi3.dll",
    "QtWebEngineProcess.exe",
    "resources/icudtl.dat", "resources/v8_context_snapshot.bin", "resources/qtwebengine_resources.pak",
    "resources/qtwebengine_resources_100p.pak", "resources/qtwebengine_resources_200p.pak",
    "translations/qtwebengine_locales/en-US.pak",  # the app starts WebEngine with --lang=en-US
]  # not shipped: qtwebengine_devtools_resources.pak (11.6 MB, DevTools only - Inspect is off), *.debug.*, other locales

# Qt parts the overlays never load (Widgets + Gui + Core only)
PRUNE_GLOBS = [
    "PySide6/Qt6Qml*", "PySide6/Qt6Quick*", "PySide6/Qt6Pdf*", "PySide6/Qt6Designer*", "PySide6/Qt6Help*",
    "PySide6/Qt6Network*", "PySide6/Qt6OpenGL*", "PySide6/Qt6Sql*", "PySide6/Qt6Test*", "PySide6/Qt6Xml*",
    "PySide6/Qt6Concurrent*", "PySide6/Qt6DBus*", "PySide6/Qt6PrintSupport*", "PySide6/Qt6SvgWidgets*",
    "PySide6/Qt6UiTools*", "PySide6/Qt6VirtualKeyboard*", "PySide6/Qt6ShaderTools*", "PySide6/Qt6Labs*",
    "PySide6/QtQml*", "PySide6/QtQuick*", "PySide6/QtPdf*", "PySide6/QtDesigner*", "PySide6/QtHelp*",
    "PySide6/QtNetwork*", "PySide6/QtOpenGL*", "PySide6/QtSql*", "PySide6/QtTest*", "PySide6/QtXml*",
    "PySide6/QtConcurrent*", "PySide6/QtDBus*", "PySide6/QtPrintSupport*", "PySide6/QtSvgWidgets*", "PySide6/QtUiTools*",
    "PySide6/opengl32sw.dll", "PySide6/translations", "PySide6/qml", "PySide6/resources", "PySide6/metatypes",
    "PySide6/typesystems", "PySide6/include", "PySide6/glue", "PySide6/scripts", "PySide6/examples",
    "PySide6/*.exe", "PySide6/plugins/qmltooling", "PySide6/plugins/sqldrivers", "PySide6/plugins/networkinformation",
    "PySide6/plugins/tls", "PySide6/plugins/generic", "PySide6/plugins/platforminputcontexts",
    "PySide6/plugins/virtualkeyboard", "PySide6/plugins/designer", "PySide6/plugins/qmllint",
    "PySide6/plugins/platforms/qminimal.dll", "PySide6/plugins/platforms/qoffscreen.dll",
    "PySide6/plugins/platforms/qdirect2d.dll", "PySide6/plugins/iconengines", "PySide6/plugins/vectorimageformats",
    "PySide6/plugins/imageformats/qpdf.dll", "PySide6/plugins/imageformats/qsvg.dll",
    "numpy/tests", "numpy/*/tests", "numpy/_core/include", "numpy/f2py", "numpy/distutils", "numpy/typing",
    "*.pyi", "*/*.pyi", "*/*/*.pyi",
]
PRUNE_PY = ["Lib/test", "Lib/idlelib", "Lib/tkinter", "Lib/turtledemo", "Lib/ensurepip", "Lib/lib2to3",
            "tcl", "DLLs/_tkinter.pyd", "DLLs/tcl*.dll", "DLLs/tk*.dll", "Scripts"]
APP_ITEMS = ["run.py", "lth_boot.py", "lth_timing", "lth_overlays", "tools/diagnose.py"]


def runtime_id() -> str:
    """Python + paketų rinkinio žymė. Pasikeitus - programos atnaujinimui reikia pilno zip.
    Qt WebEngine į ją neįeina: diegimai be jo atsinaujina mažu zip, o variklį (Studio programoje)
    parsisiunčia atskirai - LTH-Overlays-webengine-<runtime>.zip (žr. lth_boot.apply_addon)."""
    py = re.search(r"cpython-([\d.]+)", PY_URL).group(1)
    qt = next((p.split("==")[1] for p in PACKAGES if p.startswith("PySide6")), "x")
    return f"py{py}-qt{qt}"


# 0.8.0 ir 0.8.1 programos skaito tik „runtime:“ eilutę ir lygina ją su savo runtime.txt griežtai
# (0.8.1 pilnas paketas turi „-web“ galūnę). Kol bazė ta pati, tos eilutės nerašom - abu atsinaujina mažu zip;
# bazei pasikeitus („runtime:“ su nauja reikšme) - jiems reikės pilno zip, kaip ir turi būti.
LEGACY_RUNTIME = "py3.13.18-qt6.12.0"


def release_runtime_lines(rid: str) -> str:
    lines = [f"runtime-base: {rid}"]
    if rid != LEGACY_RUNTIME:
        lines.append(f"runtime: {rid}")
    return "\n".join(lines) + "\n"


def log(*a):
    print("[build]", *a, flush=True)


def sha256(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def fetch(url: str, cache: str, sha: str) -> str:
    """Parsiunčia (arba ima iš podėlio) ir patikrina SHA-256 - nesutapus kūrimas sustoja."""
    os.makedirs(cache, exist_ok=True)
    path = os.path.join(cache, url.rsplit("/", 1)[-1].replace("%2B", "+"))
    if not os.path.exists(path):
        log("downloading", url)
        urllib.request.urlretrieve(url, path + ".part")
        os.replace(path + ".part", path)
    got = sha256(path)
    if got != sha.lower():
        os.remove(path)
        raise SystemExit(f"checksum mismatch: {os.path.basename(path)}\n  expected {sha}\n  got      {got}")
    return path


def pip_install(target: str, lock: str):
    """Tik lock faile esantys paketai, tik wheel'ai, tik su sutampančiomis kontrolinėmis sumomis."""
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                           "--target", target, "--platform", "win_amd64", "--python-version", "3.13",
                           "--implementation", "cp", "--only-binary=:all:", "--no-compile", "--no-deps",
                           "--require-hashes", "-r", lock])


def write_sha(path: str):
    with open(path + ".sha256", "w", encoding="utf-8", newline="\n") as fh:
        fh.write(f"{sha256(path)}  {os.path.basename(path)}\n")


def rm(path):
    if os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)
    elif os.path.exists(path):
        os.remove(path)


def prune(site: str, keep: set):
    """PRUNE_GLOBS šalinimas, bet keep failai (keliai nuo site, su /) lieka - ir aplankų viduje."""
    for pat in PRUNE_GLOBS:
        for p in glob.glob(os.path.join(site, pat)):
            rel = os.path.relpath(p, site).replace(os.sep, "/")
            if os.path.isdir(p):
                if not any(k.startswith(rel + "/") for k in keep):
                    rm(p)
                    continue
                for dp, _, files in os.walk(p, topdown=False):
                    for f in files:
                        full = os.path.join(dp, f)
                        if os.path.relpath(full, site).replace(os.sep, "/") not in keep:
                            os.remove(full)
                    if not os.listdir(dp):
                        os.rmdir(dp)
            elif rel not in keep:
                rm(p)


def add_web(site: str, work: str):
    """PySide6-Addons + PySide6-WebEngine į laikiną aplanką; į site/PySide6 - tik WEB_KEEP failai."""
    rm(work)
    log("installing", " ".join(WEB_PACKAGES), "(Qt WebEngine only)")
    pip_install(work, WEB_LOCK)
    for rel in WEB_KEEP:
        dst = os.path.join(site, "PySide6", *rel.split("/"))
        if os.path.exists(dst):
            continue  # jau iš PySide6-Essentials
        src = os.path.join(work, "PySide6", *rel.split("/"))
        if not os.path.isfile(src):
            raise SystemExit(f"Qt WebEngine file missing: PySide6/{rel}")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
    rm(work)


def size_mb(path):
    total = 0
    for dp, _, files in os.walk(path):
        for f in files:
            total += os.path.getsize(os.path.join(dp, f))
    return total / 1048576


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--python-url", default=PY_URL)
    ap.add_argument("--python-sha256", default=PY_SHA256, help="needed when --python-url is another archive")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    ap.add_argument("--sign", action="store_true", help="sign the .exe files with signtool (Windows)")
    ap.add_argument("--no-web", action="store_true", help="without Qt WebEngine (Studio opens in the browser)")
    args = ap.parse_args()
    web = not args.no_web
    rid = runtime_id()

    cache = os.path.join(ROOT, "packaging", ".cache")
    target = os.path.join(args.out, "LTH Overlays")
    rm(target)
    os.makedirs(target)

    # 1) portable Python
    tgz = fetch(args.python_url, cache, args.python_sha256)
    log("extracting Python")
    with tarfile.open(tgz) as tf:
        tf.extractall(target, filter="data")  # creates python/
    py = os.path.join(target, "python")
    for pat in PRUNE_PY:
        for p in glob.glob(os.path.join(py, pat)):
            rm(p)

    # 2) Windows wheels into site-packages
    site = os.path.join(py, "Lib", "site-packages")
    log("installing", " ".join(PACKAGES))
    pip_install(site, APP_LOCK)
    prune(site, {"PySide6/" + k for k in WEB_KEEP} if web else set())
    if web:
        add_web(site, os.path.join(args.out, "_web"))
    for p in glob.glob(os.path.join(site, "*", "__pycache__")) + glob.glob(os.path.join(site, "bin")):
        rm(p)

    # 3) app
    app = os.path.join(target, "app")
    for item in APP_ITEMS:
        src = os.path.join(ROOT, item)
        dst = os.path.join(app, item)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.isdir(src):
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(src, dst)

    # 4) launchers + docs
    for exe in ("LTH Overlays.exe", "LTH Diagnostics.exe"):
        shutil.copy2(os.path.join(ROOT, "packaging", "launcher", exe), os.path.join(target, exe))
    shutil.copy2(os.path.join(ROOT, "packaging", "README.txt"), os.path.join(target, "README.txt"))
    shutil.copy2(os.path.join(ROOT, "THIRD-PARTY-NOTICES.md"), os.path.join(target, "THIRD-PARTY-NOTICES.txt"))

    with open(os.path.join(target, "runtime.txt"), "w", encoding="utf-8") as fh:
        fh.write(rid + "\n")

    if args.sign:
        sign(target)

    # atnaujinimo zip: tik app/ (programos atnaujinimas per Control Center)
    upath = os.path.join(args.out, f"LTH-Overlays-{VERSION}-update.zip")
    rm(upath)
    with zipfile.ZipFile(upath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for dp, _, files in os.walk(app):
            for f in files:
                full = os.path.join(dp, f)
                z.write(full, "app/" + os.path.relpath(full, app).replace(os.sep, "/"))
        z.write(os.path.join(ROOT, "THIRD-PARTY-NOTICES.md"), "THIRD-PARTY-NOTICES.txt")
        z.writestr("update.json", f'{{"version": "{VERSION}", "runtime": "{rid}"}}')
    write_sha(upath)
    with open(os.path.join(args.out, "runtime.txt"), "w", encoding="utf-8") as fh:
        fh.write(rid + "\n")
    with open(os.path.join(args.out, "release-runtime.txt"), "w", encoding="utf-8") as fh:
        fh.write(release_runtime_lines(rid))
    log(f"update zip {os.path.getsize(upath) / 1048576:.1f} MB -> {upath}")

    # Studio variklio priedas: diegimams be Qt WebEngine (atsisiunčiamas iš Stream skirtuko)
    if web:
        wpath = os.path.join(args.out, f"LTH-Overlays-webengine-{rid}.zip")
        rm(wpath)
        with zipfile.ZipFile(wpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for rel in WEB_KEEP:
                z.write(os.path.join(site, "PySide6", *rel.split("/")), "python/Lib/site-packages/PySide6/" + rel)
        write_sha(wpath)
        log(f"studio engine zip {os.path.getsize(wpath) / 1048576:.1f} MB -> {wpath}")

    log(f"folder size {size_mb(target):.0f} MB")
    zpath = os.path.join(args.out, f"LTH-Overlays-{VERSION}-win64.zip")
    rm(zpath)
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for dp, _, files in os.walk(target):
            for f in files:
                full = os.path.join(dp, f)
                z.write(full, os.path.relpath(full, args.out))
    log(f"zip {os.path.getsize(zpath) / 1048576:.0f} MB -> {zpath}")


def sign(target):
    """Signs the launchers and the Python executables (Windows, signtool from the Windows SDK).

    Certificate: set LTH_SIGN_ARGS, e.g. '/n "LTH Racing"' for a certificate in the store
    or '/f cert.pfx /p password'. Timestamping keeps signatures valid after the cert expires."""
    sign_args = os.environ.get("LTH_SIGN_ARGS")
    if not sign_args:
        raise SystemExit("Set LTH_SIGN_ARGS (see README) to sign")
    files = glob.glob(os.path.join(target, "*.exe"))
    for f in files:
        cmd = f'signtool sign {sign_args} /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 "{f}"'
        log("signing", os.path.basename(f))
        subprocess.check_call(cmd, shell=True)


if __name__ == "__main__":
    main()
