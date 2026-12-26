"""Spalvos, šriftai ir skaičių formatavimas.

Visi QColor/QFont objektai sukuriami vieną kartą ir pernaudojami, kad
piešimas neturėtų alokacijų.
"""
from __future__ import annotations

import math

from PySide6.QtGui import QColor, QFont, QFontMetricsF

THEMES = {
    # LTH: logotipo auksas ant beveik juodo fono
    "lth": {
        "name": "LTH", "font": "montserrat", "header_style": "gold",
        "bg": (11, 11, 13), "bg_alpha": 0.78, "row_alt": (255, 255, 255, 14), "header": (6, 6, 8),
        "text": (246, 244, 238), "dim": (168, 160, 144), "accent": (236, 190, 88), "me_bg": (236, 190, 88, 46),
        "good": (92, 214, 122), "bad": (255, 88, 88), "purple": (190, 120, 255), "blue": (104, 172, 255),
        "red": (255, 88, 88), "pit": (130, 128, 122), "yellow": (251, 208, 105), "border": (0, 0, 0, 0),
        "ink": (12, 10, 4), "shadow": True, "row_k": 1.58, "radius": 3, "lumina": True, "upper_names": True,
    },
    # Tamsus, modernus stilius: Montserrat, tamsios eilutės, klasės spalvos linijos, šešėliai
    "racelab": {
        "name": "Modern dark", "font": "montserrat", "header_style": "marker",
        "bg": (18, 18, 21), "bg_alpha": 0.55, "row_alt": (255, 255, 255, 21), "header": (10, 10, 12),
        "text": (240, 240, 244), "dim": (160, 160, 170), "accent": (209, 4, 4), "me_bg": (255, 255, 255, 52),
        "good": (77, 211, 14), "bad": (254, 23, 31), "purple": (186, 104, 255), "blue": (92, 170, 255),
        "red": (254, 23, 31), "pit": (130, 130, 138), "yellow": (255, 210, 60), "border": (0, 0, 0, 0),
        "ink": (0, 0, 0), "shadow": True, "row_k": 1.58, "radius": 4, "lumina": True, "upper_names": True,
    },
    "carbon": {
        "name": "Carbon", "font": "barlow", "header_style": "line",
        "bg": (22, 23, 26), "bg_alpha": 0.9, "row_alt": (255, 255, 255, 10), "header": (32, 33, 38),
        "text": (232, 233, 238), "dim": (142, 145, 156), "accent": (226, 228, 235), "me_bg": (255, 255, 255, 34),
        "good": (70, 220, 140), "bad": (255, 96, 96), "purple": (184, 122, 255), "blue": (96, 176, 255),
        "red": (255, 96, 96), "pit": (118, 120, 128), "yellow": (255, 206, 72), "border": (0, 0, 0, 0),
        "ink": (0, 0, 0), "shadow": False, "row_k": 1.55, "radius": 2, "lumina": False, "upper_names": True,
    },
    "neon": {
        "name": "Midnight neon", "font": "rajdhani", "header_style": "marker",
        "bg": (10, 8, 24), "bg_alpha": 0.82, "row_alt": (120, 90, 255, 18), "header": (18, 12, 40),
        "text": (240, 238, 255), "dim": (150, 140, 190), "accent": (255, 46, 136), "me_bg": (255, 46, 136, 44),
        "good": (0, 245, 170), "bad": (255, 70, 110), "purple": (196, 120, 255), "blue": (0, 214, 255),
        "red": (255, 70, 110), "pit": (120, 110, 150), "yellow": (255, 222, 80), "border": (0, 0, 0, 0),
        "ink": (8, 4, 20), "shadow": True, "row_k": 1.6, "radius": 8, "lumina": True, "upper_names": True,
    },
    "broadcast": {
        "name": "Broadcast", "font": "saira", "header_style": "solid",
        "bg": (14, 22, 38), "bg_alpha": 0.92, "row_alt": (255, 255, 255, 12), "header": (226, 34, 44),
        "text": (248, 250, 255), "dim": (150, 166, 190), "accent": (226, 34, 44), "me_bg": (255, 255, 255, 40),
        "good": (60, 220, 120), "bad": (255, 84, 84), "purple": (190, 120, 255), "blue": (90, 170, 255),
        "red": (255, 84, 84), "pit": (120, 132, 150), "yellow": (255, 210, 70), "border": (0, 0, 0, 0),
        "ink": (0, 0, 0), "shadow": False, "row_k": 1.62, "radius": 0, "lumina": False, "upper_names": True,
    },
    "glass": {
        "name": "Glass", "font": "montserrat", "header_style": "plain",
        "bg": (18, 20, 26), "bg_alpha": 0.36, "row_alt": (255, 255, 255, 16), "header": (255, 255, 255),
        "header_alpha": 0.08,
        "text": (255, 255, 255), "dim": (205, 210, 220), "accent": (140, 200, 255), "me_bg": (255, 255, 255, 50),
        "good": (110, 240, 150), "bad": (255, 120, 120), "purple": (205, 150, 255), "blue": (140, 200, 255),
        "red": (255, 120, 120), "pit": (180, 186, 196), "yellow": (255, 224, 110), "border": (0, 0, 0, 0),
        "ink": (0, 0, 0), "shadow": True, "row_k": 1.6, "radius": 10, "lumina": True, "upper_names": False,
    },
    "contrast": {
        "name": "High contrast", "font": "system", "header_style": "line",
        "bg": (0, 0, 0), "bg_alpha": 0.94, "row_alt": (255, 255, 255, 22), "header": (0, 0, 0),
        "text": (255, 255, 255), "dim": (215, 215, 215), "accent": (255, 214, 0), "me_bg": (255, 214, 0, 60),
        "good": (0, 255, 120), "bad": (255, 70, 70), "purple": (215, 140, 255), "blue": (80, 190, 255),
        "red": (255, 70, 70), "pit": (170, 170, 170), "yellow": (255, 214, 0), "border": (0, 0, 0, 0),
        "ink": (0, 0, 0), "shadow": False, "row_k": 1.72, "radius": 2, "lumina": False, "upper_names": True,
    },
    "classic": {
        "name": "Classic gold", "font": "saira", "header_style": "line",
        "bg": (12, 12, 14), "bg_alpha": 0.82, "row_alt": (255, 255, 255, 10), "header": (24, 24, 28),
        "text": (238, 238, 238), "dim": (150, 150, 158), "accent": (226, 177, 60), "me_bg": (226, 177, 60, 46),
        "good": (64, 214, 120), "bad": (255, 86, 86), "purple": (186, 104, 255), "blue": (92, 160, 255),
        "red": (255, 92, 92), "pit": (120, 120, 128), "yellow": (255, 210, 60), "border": (226, 177, 60, 0),
    },
    "light": {
        "name": "Paddock light", "font": "montserrat", "header_style": "line",
        "bg": (247, 246, 242), "bg_alpha": 0.92, "row_alt": (0, 0, 0, 10), "header": (232, 230, 224),
        "text": (18, 18, 22), "dim": (96, 96, 104), "accent": (186, 134, 22), "me_bg": (236, 190, 88, 80),
        "good": (16, 150, 72), "bad": (200, 40, 40), "purple": (130, 60, 200), "blue": (30, 100, 210),
        "red": (210, 40, 40), "pit": (140, 140, 140), "yellow": (176, 128, 0), "border": (0, 0, 0, 0),
        "row_k": 1.6, "radius": 6,
    },
    "minimal": {
        "name": "Minimal", "font": "barlow", "header_style": "plain",
        "bg": (0, 0, 0), "bg_alpha": 0.45, "row_alt": (255, 255, 255, 0), "header": (0, 0, 0),
        "text": (255, 255, 255), "dim": (190, 190, 190), "accent": (255, 255, 255), "me_bg": (255, 255, 255, 40),
        "good": (90, 230, 140), "bad": (255, 110, 110), "purple": (200, 130, 255), "blue": (120, 180, 255),
        "red": (255, 110, 110), "pit": (150, 150, 150), "yellow": (255, 220, 90), "border": (0, 0, 0, 0),
    },
    "velocity": {
        "name": "LTH Velocity", "font": "russo", "header_style": "tab", "shape": "slant",
        "bg": (10, 10, 12), "bg_alpha": 0.82, "row_alt": (255, 255, 255, 12), "header": (6, 6, 8),
        "text": (248, 246, 240), "dim": (165, 158, 142), "accent": (240, 192, 80), "me_bg": (240, 192, 80, 50),
        "good": (92, 214, 122), "bad": (255, 88, 88), "purple": (190, 120, 255), "blue": (104, 172, 255),
        "red": (255, 88, 88), "pit": (130, 128, 122), "yellow": (251, 208, 105), "border": (0, 0, 0, 0),
        "ink": (12, 10, 4), "shadow": True, "row_k": 1.6, "radius": 0, "lumina": True, "upper_names": True,
    },
    "pitwall": {
        "name": "Pit wall", "font": "barlowsemi", "header_style": "line", "shape": "chamfer",
        "bg": (9, 16, 28), "bg_alpha": 0.88, "row_alt": (90, 170, 255, 14), "header": (14, 26, 44),
        "text": (232, 242, 255), "dim": (130, 152, 182), "accent": (0, 200, 255), "me_bg": (0, 200, 255, 40),
        "good": (60, 230, 150), "bad": (255, 92, 92), "purple": (180, 130, 255), "blue": (80, 170, 255),
        "red": (255, 92, 92), "pit": (110, 126, 150), "yellow": (255, 210, 70), "border": (0, 0, 0, 0),
        "ink": (0, 10, 20), "shadow": False, "row_k": 1.6, "radius": 0, "lumina": False, "upper_names": True,
    },
    "endurance": {
        "name": "Endurance", "font": "saira", "header_style": "solid", "shape": "chamfer",
        "bg": (10, 22, 16), "bg_alpha": 0.86, "row_alt": (255, 255, 255, 10), "header": (232, 196, 40),
        "text": (238, 244, 236), "dim": (148, 166, 150), "accent": (232, 196, 40), "me_bg": (232, 196, 40, 46),
        "good": (90, 225, 120), "bad": (255, 96, 86), "purple": (186, 120, 255), "blue": (96, 176, 255),
        "red": (255, 96, 86), "pit": (120, 136, 124), "yellow": (255, 214, 60), "border": (0, 0, 0, 0),
        "ink": (16, 14, 0), "shadow": False, "row_k": 1.62, "radius": 0, "lumina": False, "upper_names": True,
    },
    "redline": {
        "name": "Redline", "font": "chakra", "header_style": "tab", "shape": "slant",
        "bg": (14, 10, 10), "bg_alpha": 0.86, "row_alt": (255, 60, 60, 14), "header": (8, 6, 6),
        "text": (250, 244, 244), "dim": (170, 150, 150), "accent": (235, 30, 45), "me_bg": (235, 30, 45, 52),
        "good": (80, 225, 120), "bad": (255, 80, 80), "purple": (190, 120, 255), "blue": (100, 170, 255),
        "red": (255, 80, 80), "pit": (130, 120, 120), "yellow": (255, 205, 60), "border": (0, 0, 0, 0),
        "ink": (0, 0, 0), "shadow": True, "row_k": 1.58, "radius": 0, "lumina": True, "upper_names": True,
    },
    "ice": {
        "name": "Ice", "font": "manrope", "header_style": "plain",
        "bg": (236, 244, 252), "bg_alpha": 0.84, "row_alt": (20, 60, 120, 12), "header": (210, 226, 244),
        "text": (12, 24, 40), "dim": (84, 104, 130), "accent": (24, 120, 220), "me_bg": (24, 120, 220, 44),
        "good": (10, 150, 80), "bad": (210, 40, 50), "purple": (120, 60, 210), "blue": (24, 120, 220),
        "red": (210, 40, 50), "pit": (130, 140, 154), "yellow": (190, 130, 0), "border": (0, 0, 0, 0),
        "ink": (0, 0, 0), "shadow": False, "row_k": 1.62, "radius": 12, "lumina": False, "upper_names": False,
    },
    "nightrace": {
        "name": "Night race", "font": "oxanium", "header_style": "marker",
        "bg": (12, 10, 30), "bg_alpha": 0.8, "row_alt": (110, 120, 255, 16), "header": (22, 18, 54),
        "text": (236, 238, 255), "dim": (150, 150, 200), "accent": (0, 230, 255), "me_bg": (0, 230, 255, 40),
        "good": (60, 255, 170), "bad": (255, 80, 130), "purple": (200, 120, 255), "blue": (0, 200, 255),
        "red": (255, 80, 130), "pit": (120, 116, 160), "yellow": (255, 226, 90), "border": (0, 0, 0, 0),
        "ink": (4, 4, 20), "shadow": True, "row_k": 1.6, "radius": 14, "lumina": True, "upper_names": True,
    },
    "carbongold": {
        "name": "Carbon gold", "font": "titillium", "header_style": "gold", "shape": "chamfer",
        "bg": (24, 25, 28), "bg_alpha": 0.9, "row_alt": (255, 255, 255, 9), "header": (16, 16, 18),
        "text": (240, 236, 226), "dim": (156, 150, 136), "accent": (222, 176, 72), "me_bg": (222, 176, 72, 44),
        "good": (80, 214, 120), "bad": (255, 90, 90), "purple": (186, 110, 255), "blue": (96, 166, 255),
        "red": (255, 90, 90), "pit": (124, 122, 118), "yellow": (250, 206, 96), "border": (0, 0, 0, 0),
        "ink": (16, 12, 0), "shadow": False, "row_k": 1.58, "radius": 0, "lumina": False, "upper_names": True,
    },
    "tricolore": {
        "name": "Tricolore", "font": "sairasemi", "header_style": "solid",
        "bg": (12, 20, 44), "bg_alpha": 0.9, "row_alt": (255, 255, 255, 11), "header": (210, 30, 46),
        "text": (250, 250, 255), "dim": (156, 168, 200), "accent": (210, 30, 46), "me_bg": (255, 255, 255, 40),
        "good": (64, 220, 130), "bad": (255, 90, 90), "purple": (186, 120, 255), "blue": (90, 166, 255),
        "red": (255, 90, 90), "pit": (124, 134, 160), "yellow": (255, 210, 70), "border": (0, 0, 0, 0),
        "ink": (0, 0, 0), "shadow": False, "row_k": 1.62, "radius": 3, "lumina": False, "upper_names": True,
    },
    "data": {
        "name": "Telemetry", "font": "jetbrains", "header_style": "plain", "shape": "chamfer",
        "bg": (4, 8, 6), "bg_alpha": 0.86, "row_alt": (80, 255, 140, 10), "header": (8, 20, 12),
        "text": (200, 255, 214), "dim": (100, 170, 120), "accent": (60, 255, 130), "me_bg": (60, 255, 130, 36),
        "good": (60, 255, 130), "bad": (255, 90, 80), "purple": (200, 140, 255), "blue": (90, 200, 255),
        "red": (255, 90, 80), "pit": (90, 130, 100), "yellow": (240, 230, 90), "border": (0, 0, 0, 0),
        "ink": (0, 10, 4), "shadow": False, "row_k": 1.58, "radius": 0, "lumina": False, "upper_names": True,
    },
    "sunset": {
        "name": "Sunset", "font": "outfit", "header_style": "marker",
        "bg": (30, 14, 24), "bg_alpha": 0.82, "row_alt": (255, 140, 90, 14), "header": (46, 18, 34),
        "text": (255, 242, 236), "dim": (196, 160, 156), "accent": (255, 120, 60), "me_bg": (255, 120, 60, 46),
        "good": (110, 230, 140), "bad": (255, 84, 110), "purple": (210, 120, 255), "blue": (110, 180, 255),
        "red": (255, 84, 110), "pit": (150, 120, 130), "yellow": (255, 206, 90), "border": (0, 0, 0, 0),
        "ink": (30, 6, 0), "shadow": True, "row_k": 1.6, "radius": 12, "lumina": True, "upper_names": False,
    },
}

import os

FONT_DIR = os.path.join(os.path.dirname(__file__), "data", "fonts")
# Bundled fonts (SIL Open Font License, see data/fonts/OFL-*.txt)
FONT_CHOICES = {  # raktas: (šeima, pavadinimas, grupė)
    "montserrat": ("Montserrat", "Montserrat", "Wide"),
    "exo2": ("Exo 2", "Exo 2", "Techno"),
    "spacegrotesk": ("Space Grotesk", "Space Grotesk", "Wide"),
    "kanit": ("Kanit", "Kanit", "Wide"),
    "titillium": ("Titillium Web", "Titillium Web", "Wide"),
    "russo": ("Russo One", "Russo One", "Techno"),
    "saira": ("Saira Condensed", "Saira Condensed", "Condensed"),
    "sairasemi": ("Saira SemiCondensed", "Saira SemiCondensed", "Condensed"),
    "barlow": ("Barlow Condensed", "Barlow Condensed", "Condensed"),
    "barlowsemi": ("Barlow Semi Condensed", "Barlow Semi Condensed", "Condensed"),
    "oswald": ("Oswald", "Oswald", "Condensed"),
    "robotocondensed": ("Roboto Condensed", "Roboto Condensed", "Condensed"),
    "archivo": ("Archivo Narrow", "Archivo Narrow", "Condensed"),
    "plex": ("IBM Plex Sans Condensed", "IBM Plex Sans Condensed", "Condensed"),
    "teko": ("Teko", "Teko", "Condensed"),
    "rajdhani": ("Rajdhani", "Rajdhani", "Techno"),
    "chakra": ("Chakra Petch", "Chakra Petch", "Techno"),
    "sofia": ("Sofia Sans Condensed", "Sofia Sans Condensed", "Condensed"),
    "sofiasemi": ("Sofia Sans Semi Condensed", "Sofia Sans Semi Condensed", "Condensed"),
    "encode": ("Encode Sans Semi Condensed", "Encode Sans Semi Condensed", "Condensed"),
    "sairawide": ("Saira", "Saira", "Wide"),
    "barlowwide": ("Barlow", "Barlow", "Wide"),
    "chivo": ("Chivo", "Chivo", "Wide"),
    "geist": ("Geist", "Geist", "Modern"),
    "manrope": ("Manrope", "Manrope", "Modern"),
    "outfit": ("Outfit", "Outfit", "Modern"),
    "sora": ("Sora", "Sora", "Modern"),
    "figtree": ("Figtree", "Figtree", "Modern"),
    "jakarta": ("Plus Jakarta Sans", "Plus Jakarta Sans", "Modern"),
    "redhat": ("Red Hat Display", "Red Hat Display", "Modern"),
    "rubik": ("Rubik", "Rubik", "Modern"),
    "oxanium": ("Oxanium", "Oxanium", "Techno"),
    "jetbrains": ("JetBrains Mono", "JetBrains Mono", "Mono"),
    "system": ("Bahnschrift", "Bahnschrift (Windows)", "System"),
}
FONT_GROUPS = ("Modern", "Wide", "Condensed", "Techno", "Mono", "System")
FALLBACK = ["Bahnschrift", "Segoe UI", "Segoe UI Symbol", "DejaVu Sans", "Arial"]
_loaded = False


def load_fonts():
    """Registers bundled fonts once (no install needed, nothing written to Windows)."""
    global _loaded
    if _loaded:
        return
    from PySide6.QtGui import QFontDatabase
    for name in sorted(os.listdir(FONT_DIR)) if os.path.isdir(FONT_DIR) else []:
        if name.lower().endswith(".ttf"):
            QFontDatabase.addApplicationFont(os.path.join(FONT_DIR, name))
    _loaded = True


# Fonas toks tamsus kaip iRacing langelių: ant šviesaus dangaus ar kerbų per permatomą foną tekstas nesiskaito.
# „Glass“ ir „Minimal“ permatomos sąmoningai - ten tekstas dar gauna apvadą (Palette.halo).
MIN_ALPHA = {"glass": 0.62, "minimal": 0.62}
HALO_BELOW = 0.8
for _k, _t in THEMES.items():
    _t["bg_alpha"] = max(_t["bg_alpha"], MIN_ALPHA.get(_k, 0.9))


# ---------------------------------------------------------------- skaitomumas
# Overlay'us žmonės mato ant labai skirtingo žaidimo vaizdo: tamsios naktinės trasos ir šviesaus dangaus.
# Todėl kiekvienos teksto spalvos kontrastas tikrinamas su temos fonu, uždėtu ant tamsaus IR ant šviesaus
# vaizdo (pagal tikrą fono permatomumą), ir prireikus spalva pašviesinama (ar patamsinama) išlaikant atspalvį.
_UNDER = ((25, 25, 28), (205, 212, 222))
CONTRAST_TARGET = {"normal": 4.5, "high": 7.0}


def _lum(rgb) -> float:
    def ch(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(rgb[0]) + 0.7152 * ch(rgb[1]) + 0.0722 * ch(rgb[2])


def contrast_ratio(a, b) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def effective_bgs(bg, alpha: float) -> list:
    """Temos fonas, uždėtas ant tamsaus ir šviesaus žaidimo vaizdo."""
    a = max(0.0, min(1.0, alpha))
    return [tuple(bg[i] * a + u[i] * (1 - a) for i in range(3)) for u in _UNDER]


def fit_contrast(rgb, bgs, target: float, max_l: float = 1.0):
    """Pašviesina (ant tamsaus fono) ar patamsina (ant šviesaus) spalvą, kol kontrastas su VISAIS fonais
    pasiekia target. Atspalvis ir sodrumas lieka - žalia lieka žalia, tik ryškesnė."""
    worst = min(contrast_ratio(rgb, b) for b in bgs)
    if worst >= target:
        return tuple(int(round(v)) for v in rgb[:3])
    import colorsys
    h, l, s_ = colorsys.rgb_to_hls(*(v / 255.0 for v in rgb[:3]))
    lighten = sum(_lum(b) for b in bgs) / len(bgs) < 0.25
    best, best_r = rgb[:3], worst
    for _ in range(60):
        l = min(max_l, l + 0.015) if lighten else max(1.0 - max_l, l - 0.015)
        cand = tuple(int(round(v * 255)) for v in colorsys.hls_to_rgb(h, l, s_))
        r = min(contrast_ratio(cand, b) for b in bgs)
        if r > best_r:
            best, best_r = cand, r
        if r >= target or l in (max_l, 1.0 - max_l):
            break
    return tuple(best)


# Spalvos daltonikams (Control Center -> Appearance -> Colour vision): reikšminės spalvos vietoj temos spalvų.
# Parinktos simuliuojant regėjimą (Machado 2009): „gerai“ ir „blogai“ skiriasi 100+ (temos žalia ir raudona - 14).
VISION = {
    "red_green": {"good": (70, 165, 255), "bad": (255, 120, 0), "red": (255, 120, 0), "purple": (252, 84, 132),
                  "blue": (160, 220, 255), "yellow": (252, 240, 132)},
    "blue_yellow": {"good": (0, 205, 190), "bad": (255, 72, 64), "red": (255, 72, 64), "purple": (156, 108, 252),
                    "blue": (120, 190, 255), "yellow": (252, 180, 60)},
}


class Palette:
    def __init__(self, theme: str = "lth", opacity: float = 1.0, overrides: dict | None = None,
                 contrast: str = "normal", vision: str = "normal"):
        t = {**THEMES.get(theme, THEMES["lth"]), **VISION.get(vision, {})}
        for k, v in (overrides or {}).items():  # vartotojo spalvos (Control Center → Appearance)
            if k in t and isinstance(v, str) and v.startswith("#") and len(v) in (7, 9):
                c = QColor(v)
                if c.isValid():
                    t[k] = (c.red(), c.green(), c.blue()) if len(t[k]) == 3 else (c.red(), c.green(), c.blue(), t[k][3])
        self.key = theme
        self.bg = QColor(*t["bg"], int(255 * t["bg_alpha"] * opacity))
        ha = t.get("header_alpha")
        self.header = QColor(*t["header"], 0 if opacity <= 0.001 else int(255 * (ha * opacity if ha is not None
                                                      else min(1.0, t["bg_alpha"] * opacity + 0.08))))
        self.header_style = t.get("header_style", "marker" if t.get("lumina") else "line")
        self.row_alt = QColor(*t["row_alt"])
        # skaitomumas: teksto spalvos su tikru (permatomu) fonu - ant tamsaus ir šviesaus žaidimo vaizdo
        alpha = t["bg_alpha"] * opacity
        bgs = effective_bgs(t["bg"], alpha)
        target = CONTRAST_TARGET.get(contrast, 4.5)
        if alpha < 0.35:  # beveik be fono: vieno kontrasto abiem vaizdams nepasieksi - padeda šešėlis
            target = min(target, 3.0)
        for k in ("text", "dim", "accent", "good", "bad", "purple", "blue", "red", "pit", "yellow"):
            rgb = t[k]
            if k == "text":
                rgb = fit_contrast(rgb, bgs, max(target, 7.0))
            elif k != "accent":  # spalvos neišbalinamos iki baltos - žalia lieka žalia
                rgb = fit_contrast(rgb, bgs, target, max_l=0.86 if k != "dim" else 0.92)
            setattr(self, k, QColor(*rgb))
        if contrast == "high":  # papildomai: „dim“ beveik kaip tekstas, kad skaičiai gerai matytųsi
            d, tx = self.dim, self.text
            self.dim = QColor((d.red() + tx.red() * 2) // 3, (d.green() + tx.green() * 2) // 3,
                              (d.blue() + tx.blue() * 2) // 3)
        self.me_bg = QColor(*t["me_bg"])
        # neutrali „tuščios juostos“ spalva (progreso juostos, segmentai) - nepriklauso nuo antraštės stiliaus
        self.track = QColor(self.text.red(), self.text.green(), self.text.blue(), 34)
        self.border = QColor(*t["border"])
        self.ink = QColor(*t.get("ink", (0, 0, 0)), 230)  # tekstas ant ryškių (klasės spalvos) fonų
        # šešėlis: temos nustatymas, o beveik permatomam fonui - visada (tekstas matosi ant bet ko)
        # (arba kai fonas toks permatomas, kad net tekstas nepasiekia 7:1 ant šviesaus vaizdo)
        txt = (self.text.red(), self.text.green(), self.text.blue())
        self.shadow = bool(t.get("shadow", False)) or alpha < 0.35 or min(contrast_ratio(txt, b) for b in bgs) < 7.0
        self.halo = alpha < HALO_BELOW  # permatomas fonas: tekstas su apvadu iš visų pusių, ne tik šešėliu
        self.shadow = self.shadow or self.halo
        self.shadow_color = QColor(0, 0, 0, 200 if self.halo else 170) if _lum(txt) > 0.4 else QColor(255, 255, 255, 150)
        self.row_k = float(t.get("row_k", 1.62))
        self.radius = float(t.get("radius", 6))
        self.lumina = bool(t.get("lumina", False))  # klasės spalvos linija po eilute
        self.upper_names = bool(t.get("upper_names", False))
        self.shape = t.get("shape", "round")  # round, chamfer (nukirsti kampai), slant (pasvirę šonai)
        self.edit = QColor(226, 177, 60)
        self._class_cache = {}

    def class_color(self, rgb: int) -> QColor:
        c = self._class_cache.get(rgb)
        if c is None:
            c = QColor((rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255)
            self._class_cache[rgb] = c
        return c

    def hex_color(self, value: str) -> QColor:
        c = self._class_cache.get(value)
        if c is None:
            c = QColor(value)
            self._class_cache[value] = c
        return c


_PROBE = {}
try:
    _TNUM = QFont.Tag("tnum")
    _WGHT = QFont.Tag("wght")
except (AttributeError, TypeError):
    _TNUM = _WGHT = None


def _probe(family: str):
    """(didžiųjų raidžių aukštis / px, skaitmens plotis / didž. aukštis) - kad visi šriftai atrodytų vienodo dydžio."""
    hit = _PROBE.get(family)
    if hit is None:
        f = QFont()
        f.setFamilies([family])
        f.setPixelSize(100)
        m = QFontMetricsF(f)
        cap = m.capHeight() / 100.0 or 0.7
        digit = m.horizontalAdvance("0123456789") / 10.0 / 100.0
        hit = _PROBE[family] = (max(0.4, min(0.9, cap)), digit / max(cap, 0.01))
    return hit


WEIGHT_SHIFT = {"light": -200, "normal": 0, "bold": 200, "black": 350}


def font_style(config_data: dict, choice: str) -> tuple:
    """(storio poslinkis, kursyvas) pasirinktam šriftui - kiekvienas šriftas atsimena savo stilių."""
    st = (config_data.get("font_style") or {}).get(choice) or {}
    return WEIGHT_SHIFT.get(st.get("weight", "normal"), 0), bool(st.get("italic", False))


class Fonts:
    def __init__(self, scale: float = 1.0, choice: str = "saira", weight_shift: int = 0, italic: bool = False,
                 sharp: bool = True):
        load_fonts()
        self.scale = scale
        self.sharp = bool(sharp)
        self.weight_shift = int(weight_shift)
        self.italic = bool(italic)
        family = FONT_CHOICES.get(choice, FONT_CHOICES["saira"])[0]
        self.families = [family] + [f for f in FALLBACK if f != family]
        cap, digit_ratio = _probe(family)
        wide = digit_ratio > 0.8
        # Atskaitos: Montserrat (platūs) ir Saira Condensed (siauri) - tokio dydžio, kaip buvo suderinta
        ref_cap = _probe("Montserrat" if wide else "Saira Condensed")[0]
        k = ref_cap / cap  # vienodas didžiųjų raidžių aukštis visiems šriftams
        if not wide:
            k *= 1.14  # siauri šriftai - šiek tiek aukštesni
        if wide:  # platūs: šiek tiek mažesni, pusjuodžiai kaip modernuose overlay'uose
            self.base = self._font(12.0 * scale * k, QFont.Weight.DemiBold)
            self.bold = self._font(12.0 * scale * k, QFont.Weight.Bold)
            self.small = self._font(10.2 * scale * k, QFont.Weight.DemiBold)
            self.tiny = self._font(8.8 * scale * k, QFont.Weight.Bold)
            self.big = self._font(19.0 * scale * k, QFont.Weight.DemiBold)
        else:
            self.base = self._font(12.0 * scale * k, QFont.Weight.Normal)
            self.bold = self._font(12.0 * scale * k, QFont.Weight.DemiBold)
            self.small = self._font(10.5 * scale * k, QFont.Weight.Normal)
            self.tiny = self._font(9.0 * scale * k, QFont.Weight.DemiBold)
            self.big = self._font(20.0 * scale * k, QFont.Weight.Medium)
        self.m_base = QFontMetricsF(self.base)
        self.m_bold = QFontMetricsF(self.bold)
        self.m_small = QFontMetricsF(self.small)
        self.m_tiny = QFontMetricsF(self.tiny)
        self.huge = self._font(self.big.pixelSize() * 1.9, QFont.Weight.Bold)
        self.mid = self._font(self.base.pixelSize() * 1.35, QFont.Weight.DemiBold)
        self.m_big = QFontMetricsF(self.big)
        self.m_huge = QFontMetricsF(self.huge)
        self.m_mid = QFontMetricsF(self.mid)
        # Išdėstymo vienetai iš didžiųjų raidžių aukščio, ne iš šrifto eilutės aukščio
        # (siaurų lenktyninių šriftų tarpai tarp eilučių labai dideli).
        em_k = (1.45 if wide else 1.22) * cap / ref_cap
        self.em_base = self.base.pixelSize() * em_k
        self.em_bold = self.bold.pixelSize() * em_k
        self.em_small = self.small.pixelSize() * em_k

    def _font(self, px: float, weight) -> QFont:
        f = QFont()
        f.setFamilies(self.families)
        f.setPixelSize(max(6, int(round(px))))
        w0 = int(weight.value) if hasattr(weight, "value") else int(weight)
        shift = getattr(self, "weight_shift", 0)
        if shift:
            weight = QFont.Weight(int(max(100, min(900, round((w0 + shift) / 100) * 100))))
        f.setWeight(weight)
        if getattr(self, "italic", False):
            f.setItalic(True)  # jei šriftas neturi kursyvo, Qt jį pasvirina pats
        # „Sharp“: raidės pritraukiamos prie ekrano pikselių - mažas tekstas ant permatomo lango nesusilieja
        f.setHintingPreference(QFont.HintingPreference.PreferFullHinting if getattr(self, "sharp", True)
                               else QFont.HintingPreference.PreferNoHinting)
        f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        if _WGHT is not None:  # kintamo storio šriftai (VF) kitaip lieka ploniausi
            try:
                f.setVariableAxis(_WGHT, float(int(weight.value) if hasattr(weight, "value") else int(weight)))
            except (AttributeError, TypeError):
                pass
        if _TNUM is not None:  # vienodo pločio skaitmenys: gap'ai „nešokinėja“ pločiu
            try:
                f.setFeature(_TNUM, 1)
            except (AttributeError, TypeError):
                pass
        return f


# ---------------- formatavimas ----------------
def split_time(s: float, digits: int) -> tuple:
    """(minutės, sekundės), suapvalinta iki rodomų skaitmenų prieš dalinant: kitaip 119.9996 būtų „1:60.000"."""
    m, sec = divmod(round(s, digits), 60.0)
    return int(m), sec


def fmt_lap(s: float) -> str:
    if not s or s <= 0 or not math.isfinite(s):
        return "–"
    m, sec = split_time(s, 3)
    return f"{m}:{sec:06.3f}"


def fmt_gap(s, laps: int = 0, approx: bool = False) -> str:
    if laps:
        return f"+{laps} {'lap' if laps == 1 else 'laps'}"
    if s is None or not math.isfinite(s):
        return ""
    pre = "~" if approx else ""
    m, sec = split_time(abs(s), 1)
    if m:
        return f"{pre}{'+' if s >= 0 else '-'}{m}:{sec:04.1f}"
    return f"{pre}{s:+.1f}"


def fmt_rel(s: float, approx: bool = False) -> str:
    pre = "~" if approx else ""
    return f"{pre}{s:+.1f}"


def fmt_clock(seconds: float) -> str:
    if seconds is None or seconds < 0 or seconds > 1e6:
        return ""
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def short_name(row, mode: str, upper: bool = False) -> str:
    """upper=True: pavardė didžiosiomis (modernus stilius): "J. SMITH"."""
    u = (lambda s: s.upper()) if upper else (lambda s: s)
    if mode == "abbrev":
        if row.abbrev and "," in row.abbrev:  # iRacing: "Pavardė, V"
            last, first = [x.strip() for x in row.abbrev.split(",", 1)]
            return f"{first[:1]}. {u(last)}" if first else u(last)
        if row.name:
            parts = row.name.split()
            return f"{parts[0][0]}. {u(' '.join(parts[1:]))}" if len(parts) > 1 else row.name
        return row.abbrev
    if mode == "last":
        parts = (row.name or "").split()
        return u(parts[-1]) if parts else row.abbrev
    if mode == "three":
        parts = (row.name or row.abbrev or "?").split()
        return (parts[-1] if parts else "???")[:3].upper()
    return row.name or row.abbrev

