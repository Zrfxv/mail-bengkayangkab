"""Implementasi murni Python untuk SHA512-CRYPT ($6$), spesifikasi Ulrich Drepper.

Dipakai agar aplikasi tidak perlu modul crypt (dihapus di Python 3.13) atau proses luar.
Format keluaran sama dengan `openssl passwd -6` dan diterima Dovecot.
"""
import hashlib
import secrets

_ALPHA = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_ORDER = [
    (0, 21, 42), (22, 43, 1), (44, 2, 23), (3, 24, 45), (25, 46, 4), (47, 5, 26),
    (6, 27, 48), (28, 49, 7), (50, 8, 29), (9, 30, 51), (31, 52, 10), (53, 11, 32),
    (12, 33, 54), (34, 55, 13), (56, 14, 35), (15, 36, 57), (37, 58, 16), (59, 17, 38),
    (18, 39, 60), (40, 61, 19), (62, 20, 41),
]
DEFAULT_ROUNDS = 5000


def _b64(b2, b1, b0, n):
    w = (b2 << 16) | (b1 << 8) | b0
    out = []
    for _ in range(n):
        out.append(_ALPHA[w & 0x3F])
        w >>= 6
    return "".join(out)


def _repeat(block, n):
    return (block * (n // len(block) + 1))[:n]


def sha512_crypt(password, salt, rounds=DEFAULT_ROUNDS):
    """Kembalikan string $6$salt$hash. password dan salt bertipe str."""
    pw = password.encode("utf-8")
    sl = salt.encode("ascii")[:16]
    b = hashlib.sha512(pw + sl + pw).digest()
    a = hashlib.sha512(pw + sl)
    a.update(_repeat(b, len(pw)))
    n = len(pw)
    while n > 0:
        a.update(b if n & 1 else pw)
        n >>= 1
    ad = a.digest()
    p = _repeat(hashlib.sha512(pw * len(pw)).digest(), len(pw))
    s = _repeat(hashlib.sha512(sl * (16 + ad[0])).digest(), len(sl))
    c = ad
    for i in range(rounds):
        h = hashlib.sha512()
        h.update(p if i & 1 else c)
        if i % 3:
            h.update(s)
        if i % 7:
            h.update(p)
        h.update(c if i & 1 else p)
        c = h.digest()
    out = "".join(_b64(c[x], c[y], c[z], 4) for x, y, z in _ORDER) + _b64(0, 0, c[63], 2)
    prefix = "$6$" if rounds == DEFAULT_ROUNDS else "$6$rounds=%d$" % rounds
    return "%s%s$%s" % (prefix, sl.decode("ascii"), out)


def new_salt():
    return "".join(secrets.choice(_ALPHA) for _ in range(16))


def hash_password(password):
    """Hash dengan prefiks skema Dovecot: {SHA512-CRYPT}$6$..."""
    return "{SHA512-CRYPT}" + sha512_crypt(password, new_salt())
