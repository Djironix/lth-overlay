"""Car logo builder: big transparent PNGs -> lth_overlays/data/logos/<brand>.png (up to 192 px high).

Source: github.com/filippofilip95/car-logos-dataset (logos/original/*.png, MIT for the collection; the logos
belong to their owners). The table background is dark and a logo is only ~20 px high there, so:
  emblem  - only the badge, without the brand name under it,
  light   - black / dark blue parts become off-white, coloured parts stay,
  tint    - everything (or only the dark part) in one colour.

    python tools/build_logos.py /path/to/logos/original [--old /path/to/old/logos]

Not in the collection: HPD, Ray, Williams (--old: the leftover edge fringe is removed). Needs Pillow, numpy, OpenCV.
"""
from __future__ import annotations

import argparse
import os

import cv2
import numpy as np
from PIL import Image

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lth_overlays", "data", "logos")
MAX_W, MAX_H = 640, 192
WHITE = (240, 240, 242)
PLAN = {
    "aston-martin": "emblem", "buick": "rows", "cadillac": "emblem", "caterham": "", "chevrolet": "emblem",
    "dallara": "light", "ferrari": "", "ford": "", "holden": "", "honda": "emblem", "hyundai": "emblem",
    "lamborghini": "", "ligier": "ligier", "lotus": "", "mazda": "emblem", "mclaren": "light", "nissan": "light",
    "pontiac": "emblem", "porsche": "emblem", "radical": "left", "riley": "", "ruf": "ruf", "subaru": "emblem",
}


def trim(a):
    ys, xs = np.nonzero(a[..., 3] > 8)
    return a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def largest(a, axis):
    """The largest piece between fully transparent rows (axis 0) or columns (axis 1)."""
    on = (a[..., 3] > 8).any(axis=1 - axis)
    edges = np.flatnonzero(np.diff(np.r_[0, on.astype(int), 0]))
    lo, hi = max(zip(edges[::2], edges[1::2]), key=lambda e: e[1] - e[0])
    return a[lo:hi] if axis == 0 else a[:, lo:hi]


def recolor(a, mask, rgb):
    a[..., :3] = np.where(mask[..., None], np.array(rgb, np.uint8), a[..., :3])


def build(name, a):
    how = PLAN[name]
    a = trim(a)
    if how == "emblem":
        a = trim(largest(largest(a, 0), 1))
    elif how == "rows":  # a badge made of separate parts
        a = trim(largest(a, 0))
    elif how == "left":  # badge on the left, name on the right
        on = (a[..., 3] > 8).any(axis=0)
        a = trim(a[:, :int(np.flatnonzero(~on)[0])])
    rgb = a[..., :3].astype(int)
    mx, mn = rgb.max(2), rgb.min(2)
    if how == "light":
        recolor(a, (mx < 110) | (mx - mn < 40), WHITE)
    elif how == "ligier":
        a = a[:int(a.shape[0] * 0.86)]  # without the small print
        rgb = a[..., :3].astype(int)
        recolor(a, (rgb[..., 2] > rgb[..., 0] + 25) & (rgb[..., 0] < 90), (52, 110, 235))
        a = trim(a)
    elif how == "ruf":
        a = largest(a, 1) if not (a[..., 3] > 8).any(axis=0).all() else a
        recolor(a, np.ones(a.shape[:2], bool), (32, 150, 98))
    return a


def smooth(mask, k=6):
    """Clean anti-aliased edge from a jagged small mask."""
    m = cv2.resize(mask.astype(np.float32), None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    m = cv2.GaussianBlur(m, (0, 0), k * 0.55)
    return (np.clip((m - 0.5) * 6 + 0.5, 0, 1) * 255).astype(np.uint8)


def flat(alpha, rgb):
    a = np.empty(alpha.shape + (4,), np.uint8)
    a[..., :3], a[..., 3] = rgb, alpha
    return trim(a)


def williams(a):
    rgb = a[..., :3].astype(int)
    return flat(smooth((a[..., 3] > 128) & (rgb[..., 2] > rgb[..., 0] + 60)), (20, 112, 200))


def hpd(a):
    on = ((a[..., 3] > 128) & (a[..., :3].min(2) > 120)).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(on, connectivity=4)
    keep = [i for i in range(1, n) if st[i, cv2.CC_STAT_AREA] > 150 and st[i, cv2.CC_STAT_TOP] > 6
            and st[i, cv2.CC_STAT_TOP] + st[i, cv2.CC_STAT_HEIGHT] < on.shape[0] - 5
            and st[i, cv2.CC_STAT_LEFT] < on.shape[1] * 0.55]  # only the letters
    return flat(smooth(np.isin(lab, keep)), WHITE)


def save(name, a):
    h, w = a.shape[:2]
    k = min(1.0, MAX_W / w, MAX_H / h)
    # premultiplied resize: no dark or white halo around the edge
    f = a.astype(np.float32) / 255
    f[..., :3] *= f[..., 3:]
    if k < 1:
        f = cv2.resize(f, (max(1, round(w * k)), max(1, round(h * k))), interpolation=cv2.INTER_AREA)
    f[..., :3] = np.where(f[..., 3:] > 0, f[..., :3] / np.maximum(f[..., 3:], 1e-6), 0)
    Image.fromarray((np.clip(f, 0, 1) * 255 + 0.5).astype(np.uint8), "RGBA").save(os.path.join(OUT, name + ".png"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("--old")
    o = ap.parse_args()
    Image.MAX_IMAGE_PIXELS = None

    def load(d, n):
        return np.array(Image.open(os.path.join(d, n + ".png")).convert("RGBA"))
    for n in PLAN:
        save(n, build(n, load(o.src, n)))
    if o.old:
        save("williams", williams(load(o.old, "williams")))
        save("hpd", hpd(load(o.old, "hpd")))


if __name__ == "__main__":
    main()
