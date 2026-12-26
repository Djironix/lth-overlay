"""QR kodas (ISO/IEC 18004): baitų režimas, 1-10 versijos, M klaidų taisymo lygis, visos 8 kaukės.

encode(tekstas) -> eilučių sąrašas (True - tamsus modulis), be tylos zonos. image() - paveikslėlis su tylos zona.
"""
from __future__ import annotations

QUIET = 4  # tylos zona aplink kodą (moduliais)

# versija -> (EC baitų bloke, [(blokų, duomenų baitų bloke), ...]) M lygiui
_BLOCKS = {1: (10, ((1, 16),)), 2: (16, ((1, 28),)), 3: (26, ((1, 44),)), 4: (18, ((2, 32),)), 5: (24, ((2, 43),)),
           6: (16, ((4, 27),)), 7: (18, ((4, 31),)), 8: (22, ((2, 38), (2, 39))), 9: (22, ((3, 36), (2, 37))),
           10: (26, ((4, 43), (1, 44)))}
_ALIGN = {1: (), 2: (6, 18), 3: (6, 22), 4: (6, 26), 5: (6, 30), 6: (6, 34), 7: (6, 22, 38), 8: (6, 24, 42),
          9: (6, 26, 46), 10: (6, 28, 50)}
_MASKS = (lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0,
          lambda r, c: (r + c) % 3 == 0, lambda r, c: (r // 2 + c // 3) % 2 == 0,
          lambda r, c: r * c % 2 + r * c % 3 == 0, lambda r, c: (r * c % 2 + r * c % 3) % 2 == 0,
          lambda r, c: ((r + c) % 2 + r * c % 3) % 2 == 0)

# GF(256), polinomas 0x11d
_EXP, _LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _EXP[_i + 255] = _x
    _LOG[_x] = _i
    _x = (_x << 1) ^ (0x11d if _x & 0x80 else 0)


def _ecc(data: bytes, n: int) -> bytes:
    """Reed-Solomon: n taisymo baitų."""
    gen = [1]
    for i in range(n):
        nxt = gen + [0]
        for j, g in enumerate(gen):
            if g:
                nxt[j + 1] ^= _EXP[_LOG[g] + i]
        gen = nxt
    rem = [0] * n
    for b in data:
        f = b ^ rem.pop(0)
        rem.append(0)
        if f:
            for j in range(n):
                rem[j] ^= _EXP[_LOG[gen[j + 1]] + _LOG[f]]
    return bytes(rem)


def capacity(version: int) -> int:
    """Kiek baitų telpa."""
    bits = sum(k * n for k, n in _BLOCKS[version][1]) * 8 - 4 - (8 if version < 10 else 16)
    return bits // 8


def _codewords(data: bytes, version: int) -> bytes:
    n_ec, groups = _BLOCKS[version]
    total = sum(k * n for k, n in groups)
    n_len = 8 if version < 10 else 16
    bits = (0b0100 << n_len) | len(data)
    bits = (bits << (8 * len(data))) | int.from_bytes(data, "big")
    n = 4 + n_len + 8 * len(data)
    end = min(4, total * 8 - n)  # pabaigos ženklas, tada iki pilno baito
    end += -(n + end) % 8
    out = bytearray((bits << end).to_bytes((n + end) // 8, "big"))
    while len(out) < total:
        out.append(0xEC if (len(out) - (n + end) // 8) % 2 == 0 else 0x11)
    blocks, pos = [], 0
    for k, size in groups:
        for _ in range(k):
            blocks.append(bytes(out[pos:pos + size]))
            pos += size
    ecs = [_ecc(b, n_ec) for b in blocks]
    mixed = bytearray()
    for i in range(max(map(len, blocks))):
        mixed += bytes(b[i] for b in blocks if i < len(b))
    for i in range(n_ec):
        mixed += bytes(e[i] for e in ecs)
    return bytes(mixed)


def _frame(version: int):
    """(modules, rezervuota): paieškos, lygiavimo, laiko raštai ir versija; formato vieta tik rezervuojama."""
    size = 17 + 4 * version
    m = [[False] * size for _ in range(size)]
    res = [[False] * size for _ in range(size)]

    def put(r, c, dark):
        m[r][c] = dark
        res[r][c] = True

    for r0, c0 in ((0, 0), (0, size - 7), (size - 7, 0)):
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= r0 + r < size and 0 <= c0 + c < size:
                    ring = max(abs(r - 3), abs(c - 3))
                    put(r0 + r, c0 + c, ring in (0, 1, 3))
    pos = _ALIGN[version]
    last = len(pos) - 1
    for i, r0 in enumerate(pos):
        for j, c0 in enumerate(pos):
            if (i, j) in ((0, 0), (0, last), (last, 0)):
                continue
            for r in range(-2, 3):
                for c in range(-2, 3):
                    put(r0 + r, c0 + c, max(abs(r), abs(c)) != 1)
    for i in range(8, size - 8):
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)
    for i in range(9):  # formato vieta
        for r, c in ((8, i), (i, 8)):
            if not res[r][c]:
                put(r, c, False)
    for i in range(8):
        put(8, size - 1 - i, False)
        put(size - 1 - i, 8, False)
    put(size - 8, 8, True)  # visada tamsus
    if version >= 7:
        v = version
        for _ in range(12):
            v = (v << 1) ^ (0x1F25 if v & 0x800 else 0)
        bits = version << 12 | v
        for i in range(18):
            dark = bool(bits >> i & 1)
            put(size - 11 + i % 3, i // 3, dark)
            put(i // 3, size - 11 + i % 3, dark)
    return m, res


def _format(m, mask: int):
    size = len(m)
    d = mask  # M lygis - 00
    v = d
    for _ in range(10):
        v = (v << 1) ^ (0x537 if v & 0x200 else 0)
    bits = (d << 10 | v) ^ 0x5412
    for i in range(15):
        dark = bool(bits >> i & 1)
        if i < 6:
            m[i][8] = dark
        elif i < 8:
            m[i + 1][8] = dark
        elif i == 8:
            m[8][7] = dark
        else:
            m[8][14 - i] = dark
        if i < 8:
            m[8][size - 1 - i] = dark
        else:
            m[size - 15 + i][8] = dark


def _penalty(m) -> int:
    """Kuo mažiau - tuo lengviau nuskaityti (standarto N1..N4)."""
    size = len(m)
    score = 0
    for grid in (m, list(zip(*m))):
        for row in grid:
            run, prev = 0, None
            for v in row:
                run = run + 1 if v == prev else 1
                prev = v
                score += 3 if run == 5 else 1 if run > 5 else 0
            s = "".join("1" if v else "0" for v in row)
            for pat in ("10111010000", "00001011101"):
                i = s.find(pat)
                while i >= 0:
                    score += 40
                    i = s.find(pat, i + 1)
    for r in range(size - 1):
        a, b = m[r], m[r + 1]
        for c in range(size - 1):
            if a[c] == a[c + 1] == b[c] == b[c + 1]:
                score += 3
    dark = sum(map(sum, m))
    return score + 10 * (abs(dark * 20 - size * size * 10) // (size * size))


def encode(text, mask: int | None = None) -> list:
    data = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    version = next((v for v in _BLOCKS if len(data) <= capacity(v)), None)
    if version is None:
        raise ValueError("Too long for a QR code")
    base, res = _frame(version)
    size = len(base)
    words = _codewords(data, version)
    n_bits = len(words) * 8
    k = 0
    cells = []
    right, up = size - 1, True
    while right > 0:
        if right == 6:  # laiko rašto stulpelis praleidžiamas
            right = 5
        for i in range(size):
            r = size - 1 - i if up else i
            for c in (right, right - 1):
                if not res[r][c]:
                    cells.append((r, c, k < n_bits and bool(words[k >> 3] >> (7 - (k & 7)) & 1)))
                    k += 1
        up = not up
        right -= 2
    best = None
    for i in range(8) if mask is None else (mask,):
        m = [row[:] for row in base]
        f = _MASKS[i]
        for r, c, v in cells:
            m[r][c] = v != f(r, c)
        _format(m, i)
        p = _penalty(m)
        if best is None or p < best[0]:
            best = (p, m)
    return best[1]


def image(text, px: int = 240, dark: str = "#000000", light: str = "#ffffff"):
    """QImage ne didesnis kaip px x px (sveikas pikselių skaičius moduliui - ryškūs kraštai). Tik UI gijoje."""
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    m = encode(text)
    n = len(m) + 2 * QUIET
    k = max(1, px // n)
    img = QImage(n * k, n * k, QImage.Format.Format_RGB32)
    img.fill(QColor(light))
    p = QPainter(img)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(dark))
    for r, row in enumerate(m):
        for c, v in enumerate(row):
            if v:
                p.drawRect(QRect((c + QUIET) * k, (r + QUIET) * k, k, k))
    p.end()
    return img
