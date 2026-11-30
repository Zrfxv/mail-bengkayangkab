"""Akun admin panel: scrypt, TOTP (RFC 6238), peran, kebijakan kata sandi."""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import struct
import sys
import threading
import time

from . import validators
from .fsutil import atomic_write

ROLES = ("superadmin", "helpdesk")
SCRYPT_N = 2 ** 15
SCRYPT_R = 8
SCRYPT_P = 1
COMMON = {
    "password", "passw0rd", "qwerty", "qwertyuiop", "asdfgh", "zxcvbn", "1q2w3e", "zaq12wsx", "abc123",
    "admin", "administrator", "letmein", "welcome", "iloveyou", "changeme", "rahasia", "katasandi",
    "bengkayang", "kabupaten", "pemkab", "pemda", "indonesia", "merdeka", "kalbar", "kalimantan",
    "123456", "654321", "111111", "000000",
}
LEET = str.maketrans({"0": "o", "1": "l", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"})
ISSUER = "Email Bengkayang"
ENROLL_TTL = 15 * 60            # masa berlaku pendaftaran 2FA yang belum selesai
RECOVERY_COUNT = 10
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


# ---- kata sandi -----------------------------------------------------
def _trivial(pw):
    """True bila kata sandi hanya pengulangan atau deret sederhana."""
    if re.search(r"(.)\1{3,}", pw):                      # aaaa
        return True
    if len(set(pw.lower())) < 6:                         # terlalu sedikit karakter berbeda
        return True
    for n in range(2, len(pw) // 2 + 1):                  # abab..., abcabc..., unit berulang
        unit = pw[:n]
        if (unit * (len(pw) // n + 1))[:len(pw)] == pw:
            return True
    run = 1
    for x, y in zip(pw.lower(), pw.lower()[1:]):          # 12345, abcde, 54321
        run = run + 1 if abs(ord(y) - ord(x)) == 1 and (x.isalnum() and y.isalnum()) else 1
        if run >= 5:
            return True
    return False


def check_password(pw, username="", domain=""):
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
    if name and (low == username.lower() or low == name):
        return "Kata sandi tidak boleh sama dengan nama pengguna."
    if len(name) >= 3 and name in low:
        return "Kata sandi tidak boleh memuat nama pengguna."
    dom = (domain or "").strip().lower()
    if dom and (dom in low or (len(dom.split(".")[0]) >= 4 and dom.split(".")[0] in low)):
        return "Kata sandi tidak boleh memuat nama domain."
    if _trivial(pw):
        return "Kata sandi terlalu sederhana (karakter berulang atau berurutan)."
    plain = re.sub(r"[^a-z0-9]", "", low)
    leet = re.sub(r"[^a-z0-9]", "", low.translate(LEET))
    if any(w in plain or w in leet for w in COMMON):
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
    if not secret_b32:
        return None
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


# ---- kode pemulihan ---------------------------
def _rand_groups(n_groups, size):
    return "-".join("".join(secrets.choice(CODE_ALPHABET) for _ in range(size)) for _ in range(n_groups))


def _norm_code(text):
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def _digest(text):
    return hashlib.sha256(_norm_code(text).encode()).hexdigest()


def new_recovery_codes(n=RECOVERY_COUNT):
    return [_rand_groups(2, 5) for _ in range(n)]   # 10 karakter, sekitar 50 bit


# ---- penyimpanan admin ----------------------------------------------
class AdminStore:
    def __init__(self, data_dir, domain="", enroll_ttl=ENROLL_TTL):
        self.domain = domain
        self.enroll_ttl = enroll_ttl
        self.path = os.path.join(data_dir, "admins.json")
        self.data_dir = data_dir
        self._lock = threading.RLock()
        self._dummy = None
        self._dropped_seen = None

    def _load(self):
        """Baca admins.json dan rapikan catatan lama atau rusak. Berkas rusak dipindah ke *.rusak-<waktu>
        (bukan ditimpa) dan dicatat ke stderr. Galat izin (OSError) sengaja dilempar agar terlihat di log."""
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except FileNotFoundError:
            return {}
        except ValueError:
            self._quarantine()
            return {}
        if not isinstance(d, dict):
            self._quarantine()
            return {}
        out = {n: r for n, r in ((n, self._normalize(r)) for n, r in d.items()) if r is not None}
        dropped = sorted(str(n) for n in d if n not in out)
        if dropped and dropped != self._dropped_seen:
            self._dropped_seen = dropped
            self._backup_before_rewrite(dropped)
        return out

    def _backup_before_rewrite(self, dropped):
        """Catatan tanpa kata sandi akan hilang pada penyimpanan berikutnya: catat namanya dan simpan salinan."""
        dest = "%s.rusak-%d" % (self.path, int(time.time()))
        try:
            shutil.copy2(self.path, dest)
            os.chmod(dest, 0o600)
            note = "salinan di %s" % os.path.basename(dest)
        except OSError as ex:
            note = "salinan gagal (%s)" % type(ex).__name__
        sys.stderr.write("PERINGATAN: catatan admin tidak valid dibuang dari admins.json: %s (%s)\n" % (", ".join(dropped), note))

    def _quarantine(self):
        dest = "%s.rusak-%d" % (self.path, int(time.time()))
        try:
            os.replace(self.path, dest)
            sys.stderr.write("PERINGATAN: admins.json tidak dapat dibaca sebagai JSON, dipindah ke %s. "
                             "Buat ulang admin dengan: python -m app.cli create-admin NAMA --role superadmin\n" % os.path.basename(dest))
        except OSError as ex:
            sys.stderr.write("PERINGATAN: admins.json rusak dan tidak dapat dipindah (%s)\n" % type(ex).__name__)

    @staticmethod
    def _normalize(r):
        """Catatan format lama: buang enroll_token, isi bidang yang hilang. None bila tidak dapat dipakai."""
        if not isinstance(r, dict) or not isinstance(r.get("pw"), str):
            return None
        r.pop("enroll_token", None)          # format lama: token pendaftaran sudah tidak dipakai
        if r.get("role") not in ROLES:
            r["role"] = "helpdesk"           # peran tidak dikenal: hak paling rendah
        r["enrolled"] = r.get("enrolled") is True
        if not isinstance(r.get("totp"), str) or not r["totp"]:
            if r["enrolled"]:
                r["totp"] = ""               # gagal tertutup: tetap terdaftar, kode TOTP tidak pernah cocok; superadmin harus Reset 2FA
            else:
                r["totp"] = new_totp_secret()
        r["disabled"] = r.get("disabled") is True    # berkas lama tanpa bidang ini: aktif
        for k in ("last_step", "gen"):
            if not isinstance(r.get(k), int) or isinstance(r.get(k), bool):
                r[k] = 0
        if not isinstance(r.get("recovery"), list):
            r["recovery"] = []
        return r

    def _save(self, d):
        os.makedirs(self.data_dir, exist_ok=True)
        atomic_write(self.path, json.dumps(d, indent=1, sort_keys=True), 0o600)

    def list(self):
        with self._lock:
            return [(n, r["role"], bool(r.get("enrolled"))) for n, r in sorted(self._load().items())]

    def get(self, name):
        with self._lock:
            return self._load().get(name)

    def overview(self):
        """Daftar admin untuk halaman Kelola admin: dict berisi name, role, enrolled, disabled, created."""
        with self._lock:
            return [{"name": n, "role": r["role"], "enrolled": bool(r.get("enrolled")), "disabled": bool(r.get("disabled")),
                     "created": r.get("created") if isinstance(r.get("created"), int) else 0}
                    for n, r in sorted(self._load().items())]

    @staticmethod
    def _active_supers(d, exclude=None):
        return [n for n, r in d.items() if r["role"] == "superadmin" and not r.get("disabled") and n != exclude]

    def set_role(self, name, role):
        if role not in ROLES:
            raise ValueError("Peran tidak dikenal.")
        with self._lock:
            d = self._load()
            rec = d.get(name)
            if rec is None:
                raise ValueError("Admin tidak ditemukan.")
            if rec["role"] == role:
                raise ValueError("Peran admin sudah %s." % role)
            if rec["role"] == "superadmin" and not rec.get("disabled") and not self._active_supers(d, name):
                raise ValueError("Tidak dapat menurunkan superadmin aktif terakhir.")
            rec["role"] = role
            rec["gen"] = rec.get("gen", 0) + 1       # sesi lama (dengan peran lama) berhenti berlaku
            self._save(d)

    def reset_password(self, name, new):
        """Atur kata sandi baru oleh superadmin. 2FA tetap. Sesi lama berhenti berlaku."""
        with self._lock:
            d = self._load()
            rec = d.get(name)
            if rec is None:
                raise ValueError("Admin tidak ditemukan.")
            err = check_password(new, name, self.domain)
            if err:
                raise ValueError(err)
            rec["pw"] = hash_admin_password(new)
            rec["pw_changed"] = int(time.time())
            rec["gen"] = rec.get("gen", 0) + 1
            self._save(d)

    def set_disabled(self, name, disabled):
        with self._lock:
            d = self._load()
            rec = d.get(name)
            if rec is None:
                raise ValueError("Admin tidak ditemukan.")
            if disabled and rec["role"] == "superadmin" and not rec.get("disabled") and not self._active_supers(d, name):
                raise ValueError("Tidak dapat menonaktifkan superadmin aktif terakhir.")
            rec["disabled"] = bool(disabled)
            rec["gen"] = rec.get("gen", 0) + 1
            self._save(d)

    def delete(self, name):
        with self._lock:
            d = self._load()
            rec = d.get(name)
            if rec is None:
                raise ValueError("Admin tidak ditemukan.")
            if rec["role"] == "superadmin" and not rec.get("disabled") and not self._active_supers(d, name):
                raise ValueError("Tidak dapat menghapus superadmin aktif terakhir.")
            del d[name]
            self._save(d)

    def create(self, name, password, role="helpdesk"):
        if not validators.valid_admin_name(name):
            raise ValueError("Nama admin 3-32 karakter: huruf kecil, angka, titik, garis bawah, strip.")
        if role not in ROLES:
            raise ValueError("Peran tidak dikenal.")
        err = check_password(password, name, self.domain)
        if err:
            raise ValueError(err)
        with self._lock:
            d = self._load()
            if name in d:
                raise ValueError("Admin sudah ada.")
            d[name] = {"role": role, "pw": hash_admin_password(password), "totp": new_totp_secret(),
                       "enrolled": False, "last_step": 0, "created": int(time.time())}
            self._save(d)

    def authenticate(self, name, password, code, trusted=False):
        """Kembalikan ("ok"|"recovery"|"trusted"|"enroll", role) atau None. Pesan galat sengaja tidak dibedakan.

        Admin yang belum punya 2FA dan memasukkan kata sandi benar mendapat ("enroll", role): rahasia TOTP
        baru dibuat, berlaku `enroll_ttl` detik, dan sesi itu hanya boleh membuka halaman pendaftaran sampai kode
        valid dimasukkan. `trusted=True` (cookie perangkat tepercaya sudah diperiksa pemanggil) hanya
        melewati kode 2FA yang dikosongkan, dan hanya setelah kata sandi benar."""
        with self._lock:
            rec = self._load().get(name)
        if rec is None:
            if self._dummy is None:
                self._dummy = hash_admin_password("dummy-password-Z9")
            verify_admin_password(password, self._dummy)
            return None
        if not verify_admin_password(password, rec["pw"]):
            return None
        if rec.get("disabled"):
            return None                      # akun dinonaktifkan: ditolak dengan pesan umum yang sama
        if not rec.get("enrolled"):
            return self.start_enroll(name)
        if trusted and not (code or "").strip():
            return ("trusted", rec["role"])
        with self._lock:
            d = self._load()
            rec = d.get(name)
            if rec is None:
                return None
            step = verify_totp(rec["totp"], code, rec.get("last_step", 0))
            if step is not None:
                rec["last_step"] = step
                self._save(d)
                return ("ok", rec["role"])
            digest = _digest(code)
            if len(_norm_code(code)) == 10 and digest in rec.get("recovery", []):
                rec["recovery"].remove(digest)
                self._save(d)
                return ("recovery", rec["role"])
            return None

    def start_enroll(self, name):
        """Mulai pendaftaran 2FA: rahasia TOTP baru dan waktu mulai. Dipanggil hanya setelah kata sandi terbukti benar."""
        with self._lock:
            d = self._load()
            rec = d.get(name)
            if rec is None or rec.get("enrolled"):
                return None
            exp = rec.get("enroll_exp")
            if isinstance(exp, int) and time.time() <= exp and rec.get("totp"):
                return ("enroll", rec["role"])   # pendaftaran berjalan: pakai rahasia yang sama agar QR yang sudah dipindai tetap sah
            rec["totp"] = new_totp_secret()
            rec["last_step"] = 0
            rec["enroll_exp"] = int(time.time() + self.enroll_ttl)
            self._save(d)
            return ("enroll", rec["role"])

    def enroll_pending(self, name):
        """True bila admin belum 2FA dan pendaftarannya sudah dimulai serta belum kedaluwarsa."""
        rec = self.get(name)
        if not rec or rec.get("enrolled"):
            return False
        exp = rec.get("enroll_exp")
        return isinstance(exp, int) and time.time() <= exp

    def confirm_enroll(self, name, code):
        """Kembalikan daftar kode pemulihan (tampil sekali) bila kode benar, atau None."""
        with self._lock:
            d = self._load()
            rec = d.get(name)
            if rec is None or rec.get("enrolled"):
                return None
            exp = rec.get("enroll_exp")
            if not (isinstance(exp, int) and time.time() <= exp):
                return None                          # pendaftaran kedaluwarsa: harus login ulang
            step = verify_totp(rec["totp"], code, rec.get("last_step", 0))
            if step is None:
                return None
            rec.pop("enroll_exp", None)
            rec["enrolled"] = True
            rec["last_step"] = step
            codes = new_recovery_codes()
            rec["recovery"] = [_digest(c) for c in codes]
            self._save(d)
            return codes

    def verify_second_factor(self, name, code):
        """Periksa kode TOTP aktif atau kode pemulihan (kode pemulihan langsung dipakai habis). True bila sah."""
        with self._lock:
            d = self._load()
            rec = d.get(name)
            if rec is None or not rec.get("enrolled"):
                return False
            step = verify_totp(rec["totp"], code, rec.get("last_step", 0))
            if step is not None:
                rec["last_step"] = step
                self._save(d)
                return True
            digest = _digest(code)
            if len(_norm_code(code)) == 10 and digest in rec.get("recovery", []):
                rec["recovery"].remove(digest)
                self._save(d)
                return True
            return False

    def start_change(self, name):
        """Siapkan rahasia TOTP baru (tertunda). 2FA lama tetap berlaku sampai kode baru dikonfirmasi."""
        with self._lock:
            d = self._load()
            rec = d.get(name)
            if rec is None or not rec.get("enrolled"):
                raise ValueError("2FA belum aktif.")
            rec["pending_totp"] = new_totp_secret()
            self._save(d)
            return rec["pending_totp"]

    def pending_secret(self, name):
        return (self.get(name) or {}).get("pending_totp")

    def confirm_change(self, name, code):
        """Pasang rahasia baru bila kodenya benar. Kembalikan kode pemulihan baru atau None."""
        with self._lock:
            d = self._load()
            rec = d.get(name)
            if rec is None or not rec.get("pending_totp"):
                return None
            if verify_totp(rec["pending_totp"], code, 0) is None:
                return None
            rec["totp"] = rec.pop("pending_totp")
            rec["last_step"] = int(time.time() // 30)
            rec["gen"] = rec.get("gen", 0) + 1       # sesi lain milik admin ini tidak berlaku lagi
            codes = new_recovery_codes()
            rec["recovery"] = [_digest(c) for c in codes]
            self._save(d)
            return codes

    def generation(self, name):
        rec = self.get(name)
        return None if rec is None else rec.get("gen", 0)

    def trust_version(self, name):
        """(generasi 2FA, versi kata sandi) dipakai untuk mengikat perangkat tepercaya, atau None bila admin tidak ada/belum 2FA."""
        rec = self.get(name)
        if rec is None or not rec.get("enrolled"):
            return None
        return rec.get("gen", 0), hashlib.sha256(rec["pw"].encode()).hexdigest()[:16]

    def verify_password(self, name, password):
        rec = self.get(name)
        return bool(rec) and verify_admin_password(password, rec["pw"])

    def regenerate_recovery(self, name):
        with self._lock:
            d = self._load()
            rec = d.get(name)
            if rec is None or not rec.get("enrolled"):
                raise ValueError("2FA belum aktif.")
            codes = new_recovery_codes()
            rec["recovery"] = [_digest(c) for c in codes]
            self._save(d)
            return codes

    def recovery_left(self, name):
        rec = self.get(name) or {}
        return len(rec.get("recovery", []))

    def change_password(self, name, old, new):
        with self._lock:
            d = self._load()
            rec = d.get(name)
            if rec is None or not verify_admin_password(old, rec["pw"]):
                raise ValueError("Kata sandi lama salah.")
            err = check_password(new, name, self.domain)
            if err:
                raise ValueError(err)
            if verify_admin_password(new, rec["pw"]):
                raise ValueError("Kata sandi baru harus berbeda dari yang lama.")
            rec["pw"] = hash_admin_password(new)
            rec["pw_changed"] = int(time.time())
            self._save(d)

    def reset_totp(self, name):
        with self._lock:
            d = self._load()
            if name not in d:
                raise ValueError("Admin tidak ditemukan.")
            d[name].update({"totp": new_totp_secret(), "enrolled": False, "last_step": 0, "recovery": [],
                            "gen": d[name].get("gen", 0) + 1})   # semua sesi lama berhenti berlaku
            d[name].pop("enroll_exp", None)
            d[name].pop("pending_totp", None)
            self._save(d)
