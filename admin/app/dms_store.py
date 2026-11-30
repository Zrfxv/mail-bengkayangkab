"""Baca dan tulis berkas konfigurasi docker-mailserver.

postfix-accounts.cf : email|{SHA512-CRYPT}hash
dovecot-quotas.cf   : email:<n>M   (format `setup quota set`)
postfix-virtual.cf  : alias tujuan1,tujuan2   (dipisah spasi)
postfix-send-access.cf    : email<TAB>REJECT|HOLD ...   (tabel access Postfix, pembatasan kirim)
postfix-receive-access.cf : email<TAB>450 4.7.1 ...     (tabel access Postfix, pembatasan terima)

Kuota: `0` berarti tanpa batas (Dovecot quota_storage_size = 0). Di kode, tanpa batas dinyatakan 0 MB.

Baris yang tidak dikenal dan komentar dipertahankan apa adanya. Setiap perubahan
dilakukan di bawah kunci (thread dan fcntl) dan ditulis atomik.
"""
import fcntl
import json
import os
import re
import threading
from contextlib import contextmanager

from . import validators
from .fsutil import atomic_write

LOCKED_HASH = "{SHA512-CRYPT}!DISABLED"
# Pertahanan berlapis: hash disisipkan ke baris berkas akun DMS, jadi hanya {SHA512-CRYPT} dengan karakter hash (atau penanda
# terkunci) yang diterima. Baris baru atau "|" di dalam hash akan menyuntikkan akun lain.
_HASH_RE = re.compile(r"\{SHA512-CRYPT\}[A-Za-z0-9./$!]{1,200}", re.ASCII)
UNLIMITED = 0
SEND_STATES = ("allow", "suspend", "hold")
RECEIVE_STATES = ("allow", "suspend")
# Teks ASCII murni (dikirim ke klien SMTP). Kirim ditolak permanen (550) agar klien menampilkan galat;
# terima ditolak sementara (450) agar surel pengirim tidak hilang bila penangguhan hanya sementara.
SEND_SUSPEND_ACTION = "550 5.7.1 Pengiriman surel dari akun ini ditangguhkan oleh administrator"
SEND_HOLD_ACTION = "HOLD Ditahan menunggu pemeriksaan administrator"
RECEIVE_SUSPEND_ACTION = "450 4.7.1 Kotak surel penerima ditangguhkan sementara, coba kirim lagi nanti"
QUOTA_RE = re.compile(r"(\d+)([KMGT]?)", re.ASCII)
_UNITS = {"": 1 / (1024 * 1024), "K": 1 / 1024, "M": 1, "G": 1024, "T": 1024 * 1024}


class StoreError(Exception):
    """Kesalahan yang aman ditampilkan kepada admin."""


class DmsStore:
    def __init__(self, dms_dir, data_dir, domain, default_quota_mb=50):
        self.dms_dir = dms_dir
        self.data_dir = data_dir
        self.domain = domain
        self.default_quota_mb = default_quota_mb
        self.accounts_path = os.path.join(dms_dir, "postfix-accounts.cf")
        self.quotas_path = os.path.join(dms_dir, "dovecot-quotas.cf")
        self.virtual_path = os.path.join(dms_dir, "postfix-virtual.cf")
        self.disabled_path = os.path.join(data_dir, "disabled.json")
        self.send_access_path = os.path.join(dms_dir, "postfix-send-access.cf")
        self.receive_access_path = os.path.join(dms_dir, "postfix-receive-access.cf")
        self._tlock = threading.RLock()

    # ---- penguncian -------------------------------------------------
    @contextmanager
    def _locked(self):
        with self._tlock:
            os.makedirs(self.data_dir, exist_ok=True)
            fd = os.open(os.path.join(self.data_dir, ".dms.lock"), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            finally:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    os.close(fd)

    @staticmethod
    def _read(path):
        try:
            with open(path, encoding="utf-8") as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    @staticmethod
    def _write(path, lines, mode=0o644):
        atomic_write(path, "".join(l + "\n" for l in lines), mode)

    def _read_disabled(self):
        try:
            with open(self.disabled_path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (FileNotFoundError, ValueError):
            return {}

    def _write_disabled(self, data):
        atomic_write(self.disabled_path, json.dumps(data, indent=1, sort_keys=True), 0o600)

    def _check_email(self, email):
        if not validators.valid_email(email, self.domain):
            raise StoreError("Alamat email tidak valid atau bukan domain @%s." % self.domain)

    # ---- akun -------------------------------------------------------
    @staticmethod
    def _parse_account(line):
        if not line.strip() or line.lstrip().startswith("#") or "|" not in line:
            return None
        email, _, h = line.partition("|")
        return email.strip().lower(), h.strip()

    def list_accounts(self):
        """Daftar (email, disabled) terurut."""
        with self._tlock:
            res = []
            for line in self._read(self.accounts_path):
                p = self._parse_account(line)
                if p:
                    res.append((p[0], p[1] == LOCKED_HASH))
            return sorted(res)

    def has_account(self, email):
        return any(e == email for e, _ in self.list_accounts())

    @staticmethod
    def _check_hash(pwhash):
        if not isinstance(pwhash, str) or not _HASH_RE.fullmatch(pwhash):
            raise StoreError("Format hash kata sandi tidak valid.")

    def add_account(self, email, pwhash, quota_mb):
        self._check_email(email)
        self._check_hash(pwhash)
        with self._locked():
            lines = self._read(self.accounts_path)
            if any((self._parse_account(l) or ("",))[0] == email for l in lines):
                raise StoreError("Akun %s sudah ada." % email)
            lines.append("%s|%s" % (email, pwhash))
            self._write(self.accounts_path, lines)
            self._set_quota_locked(email, quota_mb)

    def set_password(self, email, pwhash):
        self._check_email(email)
        self._check_hash(pwhash)
        with self._locked():
            lines = self._read(self.accounts_path)
            idx = self._find(lines, email)
            if idx is None:
                raise StoreError("Akun tidak ditemukan.")
            if self._parse_account(lines[idx])[1] == LOCKED_HASH:
                # akun dinonaktifkan: simpan hash baru, berlaku saat diaktifkan kembali
                d = self._read_disabled()
                d[email] = pwhash
                self._write_disabled(d)
                return
            lines[idx] = "%s|%s" % (email, pwhash)
            self._write(self.accounts_path, lines)

    def set_disabled(self, email, disabled):
        self._check_email(email)
        with self._locked():
            lines = self._read(self.accounts_path)
            idx = self._find(lines, email)
            if idx is None:
                raise StoreError("Akun tidak ditemukan.")
            cur = self._parse_account(lines[idx])[1]
            d = self._read_disabled()
            if disabled:
                if cur == LOCKED_HASH:
                    return
                d[email] = cur
                self._write_disabled(d)
                lines[idx] = "%s|%s" % (email, LOCKED_HASH)
            else:
                if cur != LOCKED_HASH:
                    return
                orig = d.pop(email, None)
                if not orig:
                    raise StoreError("Hash asli tidak ditemukan. Atur ulang kata sandi untuk mengaktifkan.")
                lines[idx] = "%s|%s" % (email, orig)
                self._write_disabled(d)
            self._write(self.accounts_path, lines)

    def delete_account(self, email):
        """Hapus login, kuota, dan alias yang menuju akun. Data surel di disk tidak disentuh."""
        self._check_email(email)
        with self._locked():
            lines = self._read(self.accounts_path)
            idx = self._find(lines, email)
            if idx is None:
                raise StoreError("Akun tidak ditemukan.")
            del lines[idx]
            self._write(self.accounts_path, lines)
            q = [l for l in self._read(self.quotas_path) if l.partition(":")[0].strip().lower() != email]
            self._write(self.quotas_path, q)
            out = []
            for l in self._read(self.virtual_path):
                parts = l.split()
                if len(parts) >= 2 and not l.lstrip().startswith("#"):
                    targets = [t for t in ",".join(parts[1:]).split(",") if t and t.lower() != email]
                    if not targets:
                        continue
                    l = "%s %s" % (parts[0], ",".join(targets))
                out.append(l)
            self._write(self.virtual_path, out)
            d = self._read_disabled()
            if d.pop(email, None) is not None:
                self._write_disabled(d)
            for path in (self.send_access_path, self.receive_access_path):
                lines = self._read(path)
                keep = [l for l in lines if self._access_key(l) != email]
                if len(keep) != len(lines):
                    self._write(path, keep)

    def _find(self, lines, email):
        for i, l in enumerate(lines):
            p = self._parse_account(l)
            if p and p[0] == email:
                return i
        return None

    # ---- kuota ------------------------------------------------------
    @staticmethod
    def parse_quota_mb(text):
        """MB dari nilai berkas kuota ("500M", "2G", "0" = tanpa batas -> 0). None bila tidak dikenal."""
        m = QUOTA_RE.fullmatch(text.strip().upper())
        if not m:
            return None
        return int(int(m.group(1)) * _UNITS[m.group(2)])

    @staticmethod
    def format_quota(mb):
        """Nilai untuk dovecot-quotas.cf (sama dengan `setup quota set`): "0" tanpa batas, selain itu jumlah+M."""
        return "0" if mb == UNLIMITED else "%dM" % mb

    def quotas(self):
        res = {}
        with self._tlock:
            for l in self._read(self.quotas_path):
                if not l.strip() or l.lstrip().startswith("#") or ":" not in l:
                    continue
                e, _, v = l.partition(":")
                mb = self.parse_quota_mb(v)
                if mb is not None:
                    res[e.strip().lower()] = mb
        return res

    def quota_mb(self, email):
        return self.quotas().get(email, self.default_quota_mb)

    def _set_quota_locked(self, email, mb):
        lines = self._read(self.quotas_path)
        new = "%s:%s" % (email, self.format_quota(mb))
        for i, l in enumerate(lines):
            if l.partition(":")[0].strip().lower() == email:
                lines[i] = new
                break
        else:
            lines.append(new)
        self._write(self.quotas_path, lines)

    def set_quota(self, email, mb):
        self._check_email(email)
        with self._locked():
            if self._find(self._read(self.accounts_path), email) is None:
                raise StoreError("Akun tidak ditemukan.")
            self._set_quota_locked(email, mb)

    # ---- alias ------------------------------------------------------
    def list_aliases(self):
        res = []
        with self._tlock:
            for l in self._read(self.virtual_path):
                parts = l.split()
                if len(parts) >= 2 and not l.lstrip().startswith("#"):
                    res.append((parts[0].lower(), [t for t in ",".join(parts[1:]).split(",") if t]))
        return sorted(res)

    def add_alias(self, source, targets):
        self._check_email(source)
        if not targets or not all(validators.valid_target(t) for t in targets):
            raise StoreError("Tujuan alias tidak valid.")
        with self._locked():
            lines = self._read(self.virtual_path)
            if any(l.split()[:1] == [source] and not l.lstrip().startswith("#") for l in lines):
                raise StoreError("Alias %s sudah ada." % source)
            lines.append("%s %s" % (source, ",".join(targets)))
            self._write(self.virtual_path, lines)

    def delete_alias(self, source):
        with self._locked():
            lines = self._read(self.virtual_path)
            keep = [l for l in lines if l.lstrip().startswith("#") or l.split()[:1] != [source]]
            if len(keep) == len(lines):
                raise StoreError("Alias tidak ditemukan.")
            self._write(self.virtual_path, keep)

    # ---- pembatasan kirim dan terima ---------------------------------
    @staticmethod
    def _access_key(line):
        if not line.strip() or line.lstrip().startswith("#"):
            return None
        parts = line.split(None, 1)
        return parts[0].strip().lower() if parts else None

    def _access_states(self, path, hold_ok):
        res = {}
        for l in self._read(path):
            k = self._access_key(l)
            if not k:
                continue
            rest = l.split(None, 1)[1].strip().upper() if len(l.split(None, 1)) > 1 else ""
            res[k] = "hold" if hold_ok and rest.startswith("HOLD") else "suspend"
        return res

    def restrictions(self):
        """{email: {"send": allow|suspend|hold, "receive": allow|suspend}} untuk semua akun (tanpa login)."""
        with self._tlock:
            snd = self._access_states(self.send_access_path, True)
            rcv = self._access_states(self.receive_access_path, False)
            return {e: {"send": snd.get(e, "allow"), "receive": rcv.get(e, "allow")} for e, _ in self.list_accounts()}

    def get_restrictions(self, email):
        return self.restrictions().get(email, {"send": "allow", "receive": "allow"})

    def _set_access(self, path, email, action):
        lines = self._read(path)
        out, done = [], False
        for l in lines:
            if self._access_key(l) == email:
                if action and not done:
                    out.append("%s\t%s" % (email, action))
                    done = True
                continue
            out.append(l)
        if action and not done:
            out.append("%s\t%s" % (email, action))
        if out != lines or not os.path.exists(path):
            self._write(path, out)

    def set_send(self, email, state):
        self._check_email(email)
        if state not in SEND_STATES:
            raise StoreError("Status kirim tidak dikenal.")
        with self._locked():
            if self._find(self._read(self.accounts_path), email) is None:
                raise StoreError("Akun tidak ditemukan.")
            self._set_access(self.send_access_path, email,
                             {"allow": None, "suspend": SEND_SUSPEND_ACTION, "hold": SEND_HOLD_ACTION}[state])

    def set_receive(self, email, state):
        self._check_email(email)
        if state not in RECEIVE_STATES:
            raise StoreError("Status terima tidak dikenal.")
        with self._locked():
            if self._find(self._read(self.accounts_path), email) is None:
                raise StoreError("Akun tidak ditemukan.")
            self._set_access(self.receive_access_path, email, RECEIVE_SUSPEND_ACTION if state == "suspend" else None)
