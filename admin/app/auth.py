"""Akun admin panel: scrypt, TOTP (RFC 6238), peran, kebijakan kata sandi."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import struct
import threading
import time

from . import validators
from .fsutil import atomic_write

ROLES = ("superadmin", "helpdesk")
SCRYPT_N = 2 ** 15
SCRYPT_R = 8
SCRYPT_P = 1
COMMON = {
    "password", "password1", "password123", "passw0rd", "qwerty123", "123456789012",
    "admin123", "administrator", "bengkayang", "bengkayang123", "bengkayangkab", "welcome123",
    "letmein", "iloveyou", "kabupaten", "kabupatenbengkayang",
}
ISSUER = "Email Bengkayang"


# ---- kata sandi -----------------------------------------------------
def check_password(pw, username=""):
    """Kembalikan pesan kesalahan (Indonesia) atau None bila lolos."""
    if len(pw) < 12:
        return "Kata sandi minimal 12 karakter."
    if len(pw) > 128:
        return "Kata sandi maksimal 128 karakter."
    classes = sum([
        any(c.islower() for c in pw), any(c.isupper() for c in pw),
        any(c.isdigit() for c in pw), any(not c.isalnum() for c in pw),
    ])
    if classes < 3:
        return "Gunakan minimal 3 dari 4 jenis: huruf kecil, huruf besar, angka, simbol."
    low = pw.lower()
    name = username.split("@")[0].lower()
    if len(name) >= 3 and name in low:
        return "Kata sandi tidak boleh memuat nama pengguna."
    if any(w in low for w in COMMON):
        return "Kata sandi terlalu umum."
    return None


def generate_password(length=16):
    lower, upper, digits, sym = "abcdefghijkmnpqrstuvwxyz", "ABCDEFGHJKLMNPQRSTUVWXYZ", "23456789", "-_@#%+="
    alphabet = lower + upper + digits + sym
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(length))
        if all(any(c in grp for c in pw) for grp in (lower, upper, digits, sym)) and not check_password(pw):
            return pw


# ---- scrypt ---------------------------------------------------------
def _scrypt(pw, salt, n, r, p):
    return hashlib.scrypt(pw.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=128 * n * r * 2 + 1024 * 1024, dklen=32)


def hash_admin_password(pw):
    salt = secrets.token_bytes(16)
    h = _scrypt(pw, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return "scrypt$%d$%d$%d$%s$%s" % (SCRYPT_N, SCRYPT_R, SCRYPT_P,
                                        base64.b64encode(salt).decode(), base64.b64encode(h).decode())


def verify_admin_password(pw, stored):
    try:
        _, n, r, p, salt, h = stored.split("$")
        calc = _scrypt(pw, base64.b64decode(salt), int(n), int(r), int(p))
        return hmac.compare_digest(calc, base64.b64decode(h))
    except (ValueError, TypeError):
        return False


# ---- TOTP -----------------------------------------------------------
def new_totp_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def hotp(key, counter, digits=6):
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    off = mac[-1] & 0x0F
    code = (struct.unpack(">I", mac[off:off + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


def _key(secret_b32):
    return base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8))


def totp_now(secret_b32, t=None, digits=6):
    return hotp(_key(secret_b32), int((time.time() if t is None else t) // 30), digits)


def verify_totp(secret_b32, code, last_step=0, t=None):
    """Kembalikan step yang cocok (lebih besar dari last_step) atau None."""
    code = (code or "").strip().replace(" ", "")
    if len(code) != 6 or not code.isdigit():
        return None
    step = int((time.time() if t is None else t) // 30)
    key = _key(secret_b32)
    found = None
    for s in (step - 1, step, step + 1):
        if hmac.compare_digest(hotp(key, s), code) and s > last_step:
            found = s
    return found


def otpauth_uri(username, secret):
    from urllib.parse import quote
    return "otpauth://totp/%s:%s?secret=%s&issuer=%s&algorithm=SHA1&digits=6&period=30" % (
        quote(ISSUER), quote(username), secret, quote(ISSUER))


# ---- penyimpanan admin ----------------------------------------------
class AdminStore:
    def __init__(self, data_dir):
        self.path = os.path.join(data_dir, "admins.json")
        self.data_dir = data_dir
        self._lock = threading.RLock()
        self._dummy = None

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (FileNotFoundError, ValueError):
            return {}

    def _save(self, d):
        os.makedirs(self.data_dir, exist_ok=True)
        atomic_write(self.path, json.dumps(d, indent=1, sort_keys=True), 0o600)

    def list(self):
        with self._lock:
            return [(n, r["role"], bool(r.get("enrolled"))) for n, r in sorted(self._load().items())]

    def get(self, name):
        with self._lock:
            return self._load().get(name)

    def create(self, name, password, role="helpdesk"):
        if not validators.valid_admin_name(name):
            raise ValueError("Nama admin 3-32 karakter: huruf kecil, angka, titik, garis bawah, strip.")
        if role not in ROLES:
            raise ValueError("Peran tidak dikenal.")
        err = check_password(password, name)
        if err:
            raise ValueError(err)
        with self._lock:
            d = self._load()
            if name in d:
                raise ValueError("Admin sudah ada.")
            d[name] = {"role": role, "pw": hash_admin_password(password), "totp": new_totp_secret(),
                       "enrolled": False, "last_step": 0, "created": int(time.time())}
            self._save(d)

    def authenticate(self, name, password, code):
        """Kembalikan ("ok"|"enroll", role) atau None. Pesan galat sengaja tidak dibedakan."""
        with self._lock:
            rec = self._load().get(name)
        if rec is None:
            if self._dummy is None:
                self._dummy = hash_admin_password("dummy-password-Z9")
            verify_admin_password(password, self._dummy)
            return None
        if not verify_admin_password(password, rec["pw"]):
            return None
        if not rec.get("enrolled"):
            return ("enroll", rec["role"])
        with self._lock:
            d = self._load()
            rec = d.get(name)
            if rec is None:
                return None
            step = verify_totp(rec["totp"], code, rec.get("last_step", 0))
            if step is None:
                return None
            rec["last_step"] = step
            self._save(d)
            return ("ok", rec["role"])

    def confirm_enroll(self, name, code):
        with self._lock:
            d = self._load()
            rec = d.get(name)
            if rec is None:
                return False
            step = verify_totp(rec["totp"], code, rec.get("last_step", 0))
            if step is None:
                return False
            rec["enrolled"] = True
            rec["last_step"] = step
            self._save(d)
            return True

    def change_password(self, name, old, new):
        with self._lock:
            d = self._load()
            rec = d.get(name)
            if rec is None or not verify_admin_password(old, rec["pw"]):
                raise ValueError("Kata sandi lama salah.")
            err = check_password(new, name)
            if err:
                raise ValueError(err)
            rec["pw"] = hash_admin_password(new)
            self._save(d)

    def reset_totp(self, name):
        with self._lock:
            d = self._load()
            if name not in d:
                raise ValueError("Admin tidak ditemukan.")
            d[name].update({"totp": new_totp_secret(), "enrolled": False, "last_step": 0})
            self._save(d)
