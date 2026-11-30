"""Pembuat kode QR murni Python (ISO/IEC 18004), tanpa dependensi.

Mode byte (UTF-8), koreksi galat L atau M, versi 1 sampai 10 (cukup untuk URI otpauth sekitar 100 sampai 200
karakter). Keluaran berupa matriks boolean atau SVG inline. Tidak ada I/O dan tidak ada pencatatan: teks yang
dikodekan (berisi rahasia TOTP) hanya hidup di memori selama pemanggilan."""

# (jumlah EC per blok, [(jumlah blok, kata data per blok), ...]) untuk versi 1..10
BLOCKS = {
    "L": {1: (7, [(1, 19)]), 2: (10, [(1, 34)]), 3: (15, [(1, 55)]), 4: (20, [(1, 80)]), 5: (26, [(1, 108)]),
          6: (18, [(2, 68)]), 7: (20, [(2, 78)]), 8: (24, [(2, 97)]), 9: (30, [(2, 116)]),
          10: (18, [(2, 68), (2, 69)])},
    "M": {1: (10, [(1, 16)]), 2: (16, [(1, 28)]), 3: (26, [(1, 44)]), 4: (18, [(2, 32)]), 5: (24, [(2, 43)]),
          6: (16, [(4, 27)]), 7: (18, [(4, 31)]), 8: (22, [(2, 38), (2, 39)]), 9: (22, [(3, 36), (2, 37)]),
          10: (26, [(4, 43), (1, 44)])},
}
ECL_BITS = {"L": 1, "M": 0}
ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42],
         9: [6, 26, 46], 10: [6, 28, 50]}
MAX_VERSION = 10

# ---- GF(256), polinom 0x11D ------------------------------------------
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gmul(a, b):
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def rs_generator(n):
    g = [1]
    for i in range(n):
        nxt = [0] * (len(g) + 1)
        for j, c in enumerate(g):
            nxt[j] ^= c
            nxt[j + 1] ^= _gmul(c, _EXP[i])
        g = nxt
    return g           # koefisien dari pangkat tertinggi, g[0] == 1


def rs_remainder(data, n):
    """Kata koreksi galat (n kata) untuk blok data."""
    gen = rs_generator(n)
    rem = list(data) + [0] * n
    for i in range(len(data)):
        c = rem[i]
        if c:
            for j in range(1, n + 1):
                rem[i + j] ^= _gmul(gen[j], c)
    return rem[len(data):]


def data_capacity(version, ecl):
    ec, groups = BLOCKS[ecl][version]
    return sum(n * d for n, d in groups)


def _count_bits(version):
    return 8 if version <= 9 else 16


def pick_version(nbytes, ecl):
    for v in range(1, MAX_VERSION + 1):
        if 4 + _count_bits(v) + 8 * nbytes <= 8 * data_capacity(v, ecl):
            return v
    raise ValueError("Data terlalu panjang untuk kode QR (maks versi %d)." % MAX_VERSION)


def data_codewords(payload, version, ecl):
    bits = [0, 1, 0, 0]
    bits += [(len(payload) >> i) & 1 for i in range(_count_bits(version) - 1, -1, -1)]
    for byte in payload:
        bits += [(byte >> i) & 1 for i in range(7, -1, -1)]
    cap = 8 * data_capacity(version, ecl)
    bits += [0] * min(4, cap - len(bits))
    bits += [0] * (-len(bits) % 8)
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = (0xEC, 0x11)
    while len(words) < cap // 8:
        words.append(pad[(len(words) - len(bits) // 8) % 2])
    return words


def interleave(words, version, ecl):
    ec, groups = BLOCKS[ecl][version]
    blocks, pos = [], 0
    for n, d in groups:
        for _ in range(n):
            blocks.append(words[pos:pos + d])
            pos += d
    ecs = [rs_remainder(b, ec) for b in blocks]
    out = []
    for i in range(max(len(b) for b in blocks)):
        out += [b[i] for b in blocks if i < len(b)]
    for i in range(ec):
        out += [b[i] for b in ecs]
    return out


# ---- matriks ---------------------------------------------------------
def format_bits(ecl, mask):
    data = (ECL_BITS[ecl] << 3) | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return ((data << 10) | rem) ^ 0x5412


def version_bits(version):
    rem = version
    for _ in range(12):
        rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
    return (version << 12) | rem


class _Grid:
    def __init__(self, version):
        self.version = version
        self.size = version * 4 + 17
        self.m = [[False] * self.size for _ in range(self.size)]
        self.fn = [[False] * self.size for _ in range(self.size)]

    def set(self, x, y, dark, fn=True):
        self.m[y][x] = bool(dark)
        if fn:
            self.fn[y][x] = True

    def function_patterns(self):
        s = self.size
        for i in range(s):
            self.set(6, i, i % 2 == 0)
            self.set(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (s - 4, 3), (3, s - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < s and 0 <= y < s:
                        self.set(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        pos = ALIGN[self.version]
        for i, ax in enumerate(pos):
            for j, ay in enumerate(pos):
                if (i == 0 and j == 0) or (i == 0 and j == len(pos) - 1) or (i == len(pos) - 1 and j == 0):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.set(ax + dx, ay + dy, max(abs(dx), abs(dy)) != 1)
        self.draw_format("L", 0)       # menyimpan tempatnya, ditimpa nanti
        if self.version >= 7:
            bits = version_bits(self.version)
            for i in range(18):
                a, b = s - 11 + i % 3, i // 3
                self.set(a, b, (bits >> i) & 1)
                self.set(b, a, (bits >> i) & 1)

    def draw_format(self, ecl, mask):
        bits = format_bits(ecl, mask)
        s = self.size
        g = lambda i: (bits >> i) & 1  # noqa: E731
        for i in range(6):
            self.set(8, i, g(i))
        self.set(8, 7, g(6))
        self.set(8, 8, g(7))
        self.set(7, 8, g(8))
        for i in range(9, 15):
            self.set(14 - i, 8, g(i))
        for i in range(8):
            self.set(s - 1 - i, 8, g(i))
        for i in range(8, 15):
            self.set(8, s - 15 + i, g(i))
        self.set(8, s - 8, True)       # modul gelap tetap

    def place(self, codewords):
        bits = [(w >> i) & 1 for w in codewords for i in range(7, -1, -1)]
        s, k = self.size, 0
        right = s - 1
        while right >= 1:
            if right == 6:
                right = 5
            for vert in range(s):
                for j in range(2):
                    x = right - j
                    y = s - 1 - vert if ((right + 1) & 2) == 0 else vert
                    if not self.fn[y][x] and k < len(bits):
                        self.m[y][x] = bool(bits[k])
                        k += 1
            right -= 2
        return k


MASKS = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)


def _apply_mask(g, mask):
    f = MASKS[mask]
    for y in range(g.size):
        for x in range(g.size):
            if not g.fn[y][x] and f(x, y):
                g.m[y][x] = not g.m[y][x]


def _penalty(m):
    s = len(m)
    score = 0
    for lines in (m, [list(c) for c in zip(*m)]):
        for row in lines:
            run, prev = 1, row[0]
            for v in row[1:]:
                if v == prev:
                    run += 1
                else:
                    score += 3 + run - 5 if run >= 5 else 0
                    run, prev = 1, v
            score += 3 + run - 5 if run >= 5 else 0
            text = "".join("1" if v else "0" for v in row)
            for pat in ("10111010000", "00001011101"):
                i = text.find(pat)
                while i != -1:
                    score += 40
                    i = text.find(pat, i + 1)
    for y in range(s - 1):
        for x in range(s - 1):
            if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                score += 3
    dark = sum(v for row in m for v in row)
    k = -(-abs(dark * 20 - s * s * 10) // (s * s)) - 1
    return score + k * 10


def make_matrix(text, ecl="M"):
    """Kembalikan matriks QR (list baris, True = gelap) untuk `text` (UTF-8, mode byte)."""
    if ecl not in BLOCKS:
        raise ValueError("Level koreksi galat harus L atau M.")
    payload = text.encode("utf-8")
    version = pick_version(len(payload), ecl)
    words = interleave(data_codewords(payload, version, ecl), version, ecl)
    base = _Grid(version)
    base.function_patterns()
    base.place(words)
    best = None
    for mask in range(8):
        g = _Grid(version)
        g.m = [row[:] for row in base.m]
        g.fn = [row[:] for row in base.fn]
        _apply_mask(g, mask)
        g.draw_format(ecl, mask)
        p = _penalty(g.m)
        if best is None or p < best[0]:
            best = (p, g.m)
    return best[1]


def to_svg(matrix, border=4, label="Kode QR"):
    """SVG inline. Hanya atribut presentasi (tanpa style, tanpa skrip), latar putih agar terbaca di tema gelap."""
    n = len(matrix)
    parts = []
    for y, row in enumerate(matrix):
        x = 0
        while x < n:
            if row[x]:
                start = x
                while x < n and row[x]:
                    x += 1
                parts.append("M%d,%dh%dv1h-%dz" % (start + border, y + border, x - start, x - start))
            else:
                x += 1
    dim = n + 2 * border
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" role="img" aria-label="%s" '
            'shape-rendering="crispEdges"><rect width="%d" height="%d" fill="#fff"/><path d="%s" fill="#000"/></svg>'
            % (dim, dim, label, dim, dim, "".join(parts)))


def svg_for(text, ecl="M", label="Kode QR"):
    return to_svg(make_matrix(text, ecl), label=label)
