"""Perrašo užrakintų bibliotekų sąrašus (packaging/requirements-*.txt): tikslios versijos + SHA-256 iš PyPI.

    python tools/update_lock.py            # tos pačios versijos, tik atnaujinti kontrolines sumas
    (versijai pakeisti - pakeisk ją LOCKS lentelėje ir paleisk iš naujo)

Pakeitus PySide6 ar Python versiją pasikeičia runtime žymė (build_dist.runtime_id): visiems reikės pilno zip.
"""
from __future__ import annotations

import json
import os
import urllib.request

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "packaging")
QT = "6.12.0"
APP = [("PySide6-Essentials", QT), ("shiboken6", QT), ("numpy", "2.5.5"), ("PyYAML", "6.0.5")]
WEB = [("PySide6-Addons", QT), ("PySide6-WebEngine", QT + ".140")]
TEST = APP + [("pytest", "9.2.0"), ("iniconfig", "2.3.1"), ("packaging", "26.4"), ("pluggy", "1.7.0"),
              ("Pygments", "2.21.1"), ("colorama", "0.4.6"), ("ruff", "0.17.8")]
WIN, LINUX, ANY = "win_amd64.whl", "x86_64.whl", "none-any.whl"
LOCKS = {
    "requirements-app.txt": (APP, (WIN, ANY), "Windows bibliotekos programos pakete (cp313, win_amd64)"),
    "requirements-web.txt": (WEB, (WIN, ANY), "Studio variklis: iš jų imami tik build_dist.WEB_KEEP failai"),
    "requirements-test.txt": (TEST, (WIN, LINUX, ANY), "testams (Windows ir Linux)"),
}


def wheels(name: str, version: str, kinds: tuple) -> list:
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=30) as r:
        urls = json.load(r)["urls"]
    out = []
    for u in urls:
        f = u["filename"]
        if u["packagetype"] != "bdist_wheel" or not f.endswith(kinds) or "musllinux" in f or "macosx" in f:
            continue
        if f.endswith(ANY) or "-abi3-" in f or "-cp313-cp313-" in f or "-py3-none-" in f:
            out.append((f, u["digests"]["sha256"]))
    if not out:
        raise SystemExit(f"no wheel for {name} {version}")
    return sorted(out)


def main():
    for fname, (pkgs, kinds, what) in LOCKS.items():
        lines = [f"# {what}", "# Generuoja tools/update_lock.py. Diegti: pip install --require-hashes --no-deps "
                 "--only-binary=:all: -r <failas>"]
        for name, ver in pkgs:
            marker = " ; sys_platform == 'win32'" if name == "colorama" else ""
            hashes = [f"    --hash=sha256:{h}" for _, h in wheels(name, ver, kinds)]
            lines.append(f"{name}=={ver}{marker} \\\n" + " \\\n".join(hashes))
        with open(os.path.join(OUT, fname), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")
        print(fname)


if __name__ == "__main__":
    main()
