"""Login terakhir per akun.

Sumber utama: last-login.tsv yang ditulis config/dms/lastlogin-report.sh di mailserver (baris "#generated",
"#since", lalu "email<TAB>epoch"). Bila berkas itu tidak ada, jatuh ke pemindaian ekor mail.log (hanya bila
terbaca oleh panel). Dovecot 2.3 menulis "Login:", Dovecot 2.4 menulis "Logged in:"; keduanya dikenali.
"""
import datetime
import os
import re
import threading
import time

LOGIN_RE = re.compile(r"(?:imap|pop3)-login: (?:Login|Logged in): user=<([^>]+)>")
EMAIL_RE = re.compile(r"[a-z0-9._%+-]+@[a-z0-9.-]+")
TAIL_BYTES = 8 * 1024 * 1024
STALE_SECONDS = 1800   # pengumpul berjalan tiap 5 menit; lebih dari 30 menit berarti macet


def fmt_epoch(ep):
    """Epoch -> 'YYYY-MM-DD HH:MM:SS' di zona waktu kontainer; '' bila kosong."""
    if not ep:
        return ""
    try:
        return datetime.datetime.fromtimestamp(int(ep)).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return ""


class LastLogin:
    def __init__(self, path, tsv=None, ttl=60, clock=time.time):
        self.path = path
        self.tsv = tsv
        self.ttl = ttl
        self.clock = clock
        self._val = {}
        self._state = "missing"
        self._since = None
        self._generated = None
        self._ts = -1e9
        self._lock = threading.Lock()

    def _refresh(self):
        with self._lock:
            if time.monotonic() - self._ts < self.ttl:
                return
            val, since, gen = self._read_tsv()
            if val is not None:
                self._val, self._since, self._generated = val, since, gen
                self._state = "ok" if gen and self.clock() - gen <= STALE_SECONDS else "stale"
            else:
                self._val, self._since, self._generated = self._scan(), None, None
                self._state = "missing"
            self._ts = time.monotonic()

    def get(self):
        """{email: epoch}"""
        self._refresh()
        return self._val

    def state(self):
        """'ok' (TSV segar), 'stale' (TSV lama), 'missing' (tanpa TSV, hanya pemindaian log bila ada)."""
        self._refresh()
        return self._state

    def since(self):
        """Epoch awal cakupan data TSV, atau None."""
        self._refresh()
        return self._since

    def generated(self):
        self._refresh()
        return self._generated

    def _read_tsv(self):
        if not self.tsv:
            return None, None, None
        try:
            with open(self.tsv, "rb") as f:
                text = f.read(16 * 1024 * 1024).decode("utf-8", errors="replace")
        except OSError:
            return None, None, None
        val, since, gen = {}, None, None
        for line in text.splitlines():
            parts = line.split("\t")
            if len(parts) < 2 or not parts[1].isascii() or not parts[1].isdigit() or len(parts[1]) > 12:
                continue
            k, v = parts[0], int(parts[1])
            if k == "#generated":
                gen = v
            elif k == "#since":
                since = v
            elif EMAIL_RE.fullmatch(k):
                val[k] = v
        return val, since, gen

    def _scan(self):
        res = {}
        try:
            with open(self.path, "rb") as f:
                size = f.seek(0, os.SEEK_END)
                f.seek(max(0, size - TAIL_BYTES))
                data = f.read().decode("utf-8", errors="replace")
        except OSError:
            return res
        for line in data.splitlines():
            m = LOGIN_RE.search(line)
            if not m:
                continue
            try:
                ep = int(datetime.datetime.fromisoformat(line.split(" ", 1)[0]).timestamp())
            except ValueError:
                continue
            res[m.group(1).lower()] = ep
        return res

    def inactive(self, email, now, days):
        """True (tidak aktif), False (aktif), None (tidak diketahui).

        Login tercatat lebih tua dari `days` hari: tidak aktif. Tanpa catatan: tidak aktif hanya bila TSV segar
        dan cakupan datanya (#since) sudah lebih dari `days` hari; selain itu tidak diketahui.
        """
        limit = days * 86400
        ep = self.get().get(email)
        if ep:
            return now - ep > limit
        if self._state == "ok" and self._since and now - self._since > limit:
            return True
        return None
