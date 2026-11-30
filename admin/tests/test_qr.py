"""Uji pembuat QR. Tanpa pemindai di sandbox, jadi diverifikasi dengan:
1. vektor acuan dari spesifikasi/tutorial (kata koreksi RS, bit format, bit versi),
2. dekoder independen di berkas ini (geometri, GF(256) dan RS ditulis ulang dengan cara berbeda):
   baca bit format dari kedua salinan, buka mask, ambil kata kode secara zigzag, periksa sindrom RS = 0 per blok,
   dan baca kembali teksnya."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import auth, qr  # noqa: E402


# ---- GF(256) tanpa tabel log (kali Rusia petani) ----------------------
def gmul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a <<= 1
        if a & 0x100:
            a ^= 0x11D
        b >>= 1
    return r


def gpow(a, n):
    r = 1
    for _ in range(n):
        r = gmul(r, a)
    return r


def is_function(version, x, y):
    s = version * 4 + 17
    if x == 6 or y == 6:
        return True
    if (x < 9 and y < 9) or (x >= s - 8 and y < 9) or (x < 9 and y >= s - 8):
        return True
    if version >= 7 and ((x >= s - 11 and y < 6) or (y >= s - 11 and x < 6)):
        return True
    pos = qr.ALIGN[version]
    for i, ax in enumerate(pos):
        for j, ay in enumerate(pos):
            if (i, j) in ((0, 0), (0, len(pos) - 1), (len(pos) - 1, 0)):
                continue
            if abs(x - ax) <= 2 and abs(y - ay) <= 2:
                return True
    return False


def bch_ok(bits15):
    """Bit format sah bila habis dibagi generator 0x537 setelah XOR 0x5412."""
    v = bits15 ^ 0x5412
    for i in range(14, 9, -1):
        if v & (1 << i):
            v ^= 0x537 << (i - 10)
    return v == 0


def decode(m):
    s = len(m)
    version = (s - 17) // 4
    assert s == version * 4 + 17
    # bit format: salinan 1 (sekitar pojok kiri atas) dan salinan 2
    c1 = []
    for i in range(15):
        if i < 6:
            c1.append(m[i][8])
        elif i == 6:
            c1.append(m[7][8])
        elif i == 7:
            c1.append(m[8][8])
        elif i == 8:
            c1.append(m[8][7])
        else:
            c1.append(m[8][14 - i])
    c2 = [m[8][s - 1 - i] for i in range(8)] + [m[s - 15 + i][8] for i in range(8, 15)]
    f1 = sum(int(b) << i for i, b in enumerate(c1))
    f2 = sum(int(b) << i for i, b in enumerate(c2))
    assert f1 == f2, "dua salinan bit format harus sama"
    assert bch_ok(f1), "bit format gagal BCH"
    data = (f1 ^ 0x5412) >> 10
    ecl = {1: "L", 0: "M"}[data >> 3]
    mask = data & 7
    assert m[s - 8][8], "modul gelap tetap"
    if version >= 7:
        v1 = sum(int(m[i // 3][s - 11 + i % 3]) << i for i in range(18))
        v2 = sum(int(m[s - 11 + i % 3][i // 3]) << i for i in range(18))
        assert v1 == v2 and (v1 >> 12) == version
    bits = []
    right = s - 1
    up = True
    while right > 0:
        if right == 6:
            right = 5
        for k in range(s):
            y = s - 1 - k if up else k
            for x in (right, right - 1):
                if not is_function(version, x, y):
                    v = m[y][x]
                    if qr.MASKS[mask](x, y):
                        v = not v
                    bits.append(int(v))
        up = not up
        right -= 2
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits) - len(bits) % 8, 8)]
    ec, groups = qr.BLOCKS[ecl][version]
    sizes = [d for n, d in groups for _ in range(n)]
    total_data = sum(sizes)
    blocks = [[] for _ in sizes]
    pos = 0
    for i in range(max(sizes)):
        for b, d in enumerate(sizes):
            if i < d:
                blocks[b].append(words[pos])
                pos += 1
    ecs = [[] for _ in sizes]
    for i in range(ec):
        for b in range(len(sizes)):
            ecs[b].append(words[pos])
            pos += 1
    assert pos == total_data + ec * len(sizes)
    for b in range(len(sizes)):
        cw = blocks[b] + ecs[b]
        for i in range(ec):                    # sindrom: nilai polinom di alfa^i harus 0
            acc = 0
            for c in cw:
                acc = gmul(acc, gpow(2, i)) ^ c
            assert acc == 0, "sindrom RS tidak nol (blok %d, i=%d)" % (b, i)
    stream = "".join("{:08b}".format(w) for blk in blocks for w in blk)
    assert stream[:4] == "0100"
    cb = 8 if version <= 9 else 16
    n = int(stream[4:4 + cb], 2)
    body = stream[4 + cb:4 + cb + 8 * n]
    return bytes(int(body[i:i + 8], 2) for i in range(0, len(body), 8)).decode("utf-8"), version, ecl, mask


class KnownVectors(unittest.TestCase):
    def test_rs_hello_world_1m(self):
        # Contoh baku (tutorial thonky, versi 1-M "HELLO WORLD")
        data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
        self.assertEqual(qr.rs_remainder(data, 10), [196, 35, 39, 119, 235, 215, 231, 226, 93, 23])

    def test_rs_generator_degree_7(self):
        self.assertEqual(qr.rs_generator(7), [1, 127, 122, 154, 164, 11, 68, 117])  # alfa^0,87,229,146,149,238,102,21

    def test_format_bits_spec(self):
        self.assertEqual(qr.format_bits("M", 0), 0b101010000010010)
        self.assertEqual(qr.format_bits("L", 0), 0b111011111000100)
        table_m = ["101010000010010", "101000100100101", "101111001111100", "101101101001011",
                   "100010111111001", "100000011001110", "100111110010111", "100101010100000"]
        self.assertEqual([format(qr.format_bits("M", i), "015b") for i in range(8)], table_m)

    def test_version_bits_spec(self):
        self.assertEqual(qr.version_bits(7), 0b000111110010010100)
        self.assertEqual(qr.version_bits(8), 0b001000010110111100)

    def test_table_totals_match_geometry(self):
        for v in range(1, qr.MAX_VERSION + 1):
            s = v * 4 + 17
            modules = sum(1 for y in range(s) for x in range(s) if not is_function(v, x, y))
            # modul bebas = kata kode * 8 + bit sisa (0 s/d 7), format dan modul gelap sudah dihitung sebagai fungsi
            for ecl in ("L", "M"):
                ec, groups = qr.BLOCKS[ecl][v]
                total = sum(n * (d + ec) for n, d in groups)
                self.assertTrue(0 <= modules - 8 * total <= 7, (v, ecl, modules, total))

    def test_capacity_covers_otpauth_uri(self):
        uri = auth.otpauth_uri("budi", auth.new_totp_secret())
        self.assertLessEqual(qr.pick_version(len(uri.encode()), "M"), 8)


class RoundTrip(unittest.TestCase):
    def check(self, text, ecl):
        m = qr.make_matrix(text, ecl)
        got, version, got_ecl, _ = decode(m)
        self.assertEqual((got, got_ecl), (text, ecl))
        return m, version

    def test_finder_and_timing(self):
        m, v = self.check("https://example.org", "M")
        s = len(m)
        for ox, oy in ((0, 0), (s - 7, 0), (0, s - 7)):
            for dy in range(7):
                for dx in range(7):
                    ring = max(abs(dx - 3), abs(dy - 3))
                    self.assertEqual(m[oy + dy][ox + dx], ring != 2 and True, (dx, dy))
        for i in range(8, s - 8):
            self.assertEqual(m[6][i], i % 2 == 0)
            self.assertEqual(m[i][6], i % 2 == 0)

    def test_many_lengths_and_levels(self):
        for ecl in ("L", "M"):
            for n in (1, 13, 14, 26, 27, 42, 62, 100, 122, 150, 180, 213):
                if n > qr.data_capacity(qr.MAX_VERSION, ecl) - 3:
                    continue
                text = "".join(chr(97 + (i * 7) % 26) for i in range(n))
                self.check(text, ecl)

    def test_every_version_both_levels(self):
        for ecl in ("L", "M"):
            for v in range(1, qr.MAX_VERSION + 1):
                n = qr.data_capacity(v, ecl) - 2 - (1 if v >= 10 else 0)   # tepat muat di versi v
                text = "a" * n
                _, got = self.check(text, ecl)
                self.assertEqual(got, v, (ecl, v))

    def test_otpauth_uri(self):
        for name in ("budi", "helpdesk.sari", "admin_panel-01"):
            uri = auth.otpauth_uri(name, auth.new_totp_secret())
            m, v = self.check(uri, "M")
            self.assertLessEqual(v, 8)

    def test_utf8(self):
        self.check("Pemkab Bengkayang \u00e9\u4e2d", "M")

    def test_too_long(self):
        with self.assertRaises(ValueError):
            qr.make_matrix("a" * 400, "M")

    def test_svg(self):
        svg = qr.svg_for("otpauth://totp/x?secret=ABC")
        self.assertTrue(svg.startswith("<svg"))
        self.assertIn('fill="#fff"', svg)           # zona tenang putih
        self.assertNotIn("<script", svg)
        self.assertNotIn("style=", svg)             # CSP: tanpa atribut style
        self.assertNotIn("<image", svg)


if __name__ == "__main__":
    unittest.main()
