"""Country flag atlas builder: SVG flags -> lth_overlays/data/flags/flags.png + flags.json.

Source: github.com/hampusborgos/country-flags (svg/*.svg, public domain), one file per lowercase
ISO 3166 code (lt.svg, gb-eng.svg ...). Every flag is rendered once here, offline, into one 4:3 atlas,
so the app needs no SVG renderer at runtime.

    python tools/build_flags.py /path/to/country-flags-main/svg [--cell 128x96]

Needs rsvg-convert (librsvg) or cairosvg, and Pillow. Rendering is done at 4x and box-filtered
down, so edges are anti-aliased but stripes stay crisp.

The source flags keep their official proportions (1:1 ... 2.5:1); every cell is 4:3 like the old
flag-icons set, chosen per flag (see the tables below):
  cover   - scale to fill the cell height and crop the sides (centre; LEFT / RIGHT keep the hoist
            or fly side where the emblem / canton / triangle is),
  squash  - stretch to 4:3 (vertical tri-bands, where cropping would make the outer bands thin),
            or partly (PARTIAL: squeeze up to that factor, crop the rest - bands with an emblem),
  extend  - narrower than 4:3 (Switzerland, Vatican, Belgium-like) is centred and its left / right
            edge columns are repeated out to the cell edge,
  fit     - Nepal: whole flag, centred, transparent around it.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "..", "lth_overlays", "data", "flags")
SS = 4  # supersampling

# canton, hoist triangle / band or emblem at the hoist: crop from the fly side
LEFT = {
    "us", "um", "lr", "my", "gr", "cl", "uy", "tw", "ws", "to", "pr", "cu", "bs", "jo", "sd", "ss", "ps",
    "kw", "ae", "er", "zw", "tl", "st", "km", "eh", "ph", "gw", "cz", "mz", "bh", "qa", "kz", "by", "mh",
    "gy", "vu", "sb", "sc", "si", "lk", "mn", "cv", "au", "nz", "ck", "nu", "tv", "io", "hm", "cc", "om",
    "uz", "sx", "tf", "wf",
}
# emblem on the fly side
RIGHT = {"as", "zm"}
# vertical bands without a big emblem: stretch to 4:3
SQUASH = {
    "fr", "it", "ie", "ng", "be", "ml", "gn", "ci", "td", "ro", "pe", "bl", "mf", "pm", "re", "yt", "nc",
    "gp", "mq", "gf", "cm", "sn", "ad", "md", "bb", "gt", "nf", "vc", "mx", "ca",
}
# max horizontal squeeze for vertical bands with an emblem (the rest is cropped)
PARTIAL = {"mx": 1.15, "ca": 1.15, "md": 1.2, "gt": 1.12, "nf": 1.15, "ad": 1.07, "vc": 1.12, "cm": 1.125,
           "sn": 1.125, "bb": 1.125}
FIT = {"np"}
# British ensigns with a badge in the fly: canton kept whole, badge moved into the 4:3 cell (smaller)
ENSIGN = {"ai", "bm", "fk", "fj", "gs", "ky", "ms", "pn", "tc", "vg"}


def _render(path: str, height: int) -> Image.Image:
    """SVG -> RGBA at the given height (width from the SVG's own aspect)."""
    exe = shutil.which("rsvg-convert")
    if exe:
        png = subprocess.run([exe, "-h", str(height), "-f", "png", path], check=True,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    else:
        import cairosvg
        png = cairosvg.svg2png(url=path, output_height=height)
    return Image.open(io.BytesIO(png)).convert("RGBA")


def render_cell(path: str, code: str, w: int, h: int) -> Image.Image:
    W, H = w * SS, h * SS
    src = _render(path, H)
    sw, sh = src.size
    if sh != H:  # rsvg rounds; keep the exact height
        src = src.resize((max(1, round(sw * H / sh)), H), Image.LANCZOS)
        sw, sh = src.size
    cell = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if code in ENSIGN and sw > W:
        cell = _ensign(src, W, H)
    elif code in FIT:
        cell.alpha_composite(src, ((W - sw) // 2, 0))
    elif sw < W:
        if code in SQUASH:
            cell = src.resize((W, H), Image.LANCZOS)
        else:  # extend: repeat the edge colours outwards
            x0 = (W - sw) // 2
            cell.alpha_composite(src, (x0, 0))
            lc = src.crop((2, 0, 3, H)).resize((x0, H))
            rc = src.crop((sw - 3, 0, sw - 2, H)).resize((W - x0 - sw, H))
            if x0:
                cell.paste(lc, (0, 0))
            if W - x0 - sw:
                cell.paste(rc, (x0 + sw, 0))
    else:
        squeeze = sw / W if code in SQUASH else 1.0
        squeeze = min(squeeze, PARTIAL.get(code, squeeze))
        if squeeze > 1.0:
            src = src.resize((max(W, round(sw / squeeze)), H), Image.LANCZOS)
            sw = src.width
        extra = sw - W
        x = 0 if code in LEFT else extra if code in RIGHT else extra // 2
        cell = src.crop((x, 0, x + W, H))
    return cell.resize((w, h), Image.BOX)


def _ensign(src: Image.Image, W: int, H: int) -> Image.Image:
    """Ensign (2:1): left crop keeps the Union Jack; the fly badge is found against the field colour
    and placed, scaled down, in the strip right of the canton (instead of a sliver of it at the edge)."""
    sw, sh = src.size
    field = src.getpixel((sw - 2, sh - 2))
    cell = src.crop((0, 0, W, H))
    canton_w = sw // 2  # Union Jack canton: left half, top half
    fly = src.crop((canton_w, 0, sw, H))
    mask = Image.new("L", fly.size, 0)
    fp, mp = fly.load(), mask.load()
    for y in range(fly.height):
        for x in range(fly.width):
            if sum(abs(a - b) for a, b in zip(fp[x, y][:3], field[:3])) > 60:
                mp[x, y] = 255
    bbox = mask.getbbox()
    cell.paste(Image.new("RGBA", (W - canton_w, H), field), (canton_w, 0))
    if bbox:
        badge = fly.crop(bbox)
        zone_w, zone_h = (W - canton_w) * 0.9, H * 0.8
        k = min(zone_w / badge.width, zone_h / badge.height, 1.0)
        badge = badge.resize((max(1, round(badge.width * k)), max(1, round(badge.height * k))), Image.LANCZOS)
        cx = canton_w + (W - canton_w) / 2 - canton_w * 0.06  # a little into the field below the canton
        cy = H / 2 + badge.height * 0.15
        x = min(W - badge.width, round(cx - badge.width / 2))
        y = max(0, min(H - badge.height, round(cy - badge.height / 2)))
        cell.alpha_composite(badge, (x, y))
    return cell


def build(svg_dir: str, w: int, h: int, out_dir: str, cols: int = 16) -> dict:
    codes = sorted(f[:-4].lower() for f in os.listdir(svg_dir) if f.lower().endswith(".svg"))
    rows = (len(codes) + cols - 1) // cols
    atlas = Image.new("RGBA", (cols * w, rows * h), (0, 0, 0, 0))
    for i, code in enumerate(codes):
        cell = render_cell(os.path.join(svg_dir, code + ".svg"), code, w, h)
        atlas.paste(cell, ((i % cols) * w, (i // cols) * h))
    os.makedirs(out_dir, exist_ok=True)
    atlas.save(os.path.join(out_dir, "flags.png"), optimize=True)
    index = {"w": w, "h": h, "cols": cols, "source": "hampusborgos/country-flags (public domain)",
             "codes": {c: i for i, c in enumerate(codes)}}
    with open(os.path.join(out_dir, "flags.json"), "w", encoding="utf-8") as fh:
        json.dump(index, fh, separators=(",", ":"))
    return index


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("svg_dir", help="country-flags svg/ folder")
    ap.add_argument("--cell", default="128x96", help="cell size WxH (4:3), default 128x96")
    ap.add_argument("--out", default=OUT_DIR)
    a = ap.parse_args(argv)
    w, h = (int(v) for v in a.cell.lower().split("x"))
    idx = build(a.svg_dir, w, h, a.out)
    size = os.path.getsize(os.path.join(a.out, "flags.png"))
    print(f"{len(idx['codes'])} flags, {w}x{h} cells -> {os.path.normpath(a.out)} ({size / 1e6:.2f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
