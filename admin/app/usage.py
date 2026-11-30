"""Pemakaian penyimpanan: maildirsize Dovecot, cadangan os.walk, dan statvfs."""
import os
import queue
import threading
import time


def read_maildirsize(path):
    """Jumlah byte dari berkas maildirsize (baris pertama definisi kuota), atau None."""
    try:
        with open(path, encoding="ascii", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    if not lines:
        return None
    total = 0
    for l in lines[1:]:
        parts = l.split()
        if not parts:
            continue
        try:
            total += int(parts[0])
        except ValueError:
            return None
    return max(total, 0)


def walk_size(path, budget):
    """Ukuran direktori; None bila melewati batas waktu `budget` detik atau ada bagian yang tidak terbaca."""
    deadline = time.monotonic() + budget
    total = 0
    failed = []
    for root, _dirs, files in os.walk(path, followlinks=False, onerror=failed.append):
        if failed or time.monotonic() > deadline:
            return None
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except FileNotFoundError:
                pass  # surel dipindah atau dihapus saat dipindai
            except OSError:
                return None
    return None if failed else total


REPORT_FRESH = 1800  # detik; laporan ditulis tiap 5 menit, lebih tua dari 30 menit dianggap macet


def read_report(path, max_age=None):
    """Baca laporan pemakaian yang ditulis di kontainer mailserver (baris: `domain/lokal<TAB>byte`).
    Baris yang diawali `#` dan baris rusak diabaikan. Mengembalikan dict {"domain/lokal": byte},
    atau {} bila tidak ada, tidak terbaca, atau (bila max_age diberikan) lebih tua dari max_age detik."""
    try:
        if max_age is not None and time.time() - os.stat(path).st_mtime > max_age:
            return {}
        with open(path, encoding="ascii", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return {}
    out = {}
    for l in lines:
        key, _, val = l.partition("\t")
        if val.isdigit() and key and not key.startswith("#"):
            out[key] = int(val)
    return out


def report_status(path, fresh=REPORT_FRESH):
    """(state, umur_detik): state "ok", "stale" (lebih tua dari `fresh`), atau "missing" (tidak ada/tidak terbaca)."""
    try:
        age = max(0, int(time.time() - os.stat(path).st_mtime))
        with open(path, "rb") as f:
            f.read(1)
    except OSError:
        return "missing", None
    return ("ok" if age <= fresh else "stale"), age


class Usage:
    """Pemakaian per pengguna. Nilai None berarti tidak diketahui (bukan nol).

    Dengan background=True, user_bytes tidak pernah memblokir: nilai dari cache (atau None bila belum
    ada) dikembalikan segera, dan pemindaian dikerjakan satu thread latar."""

    def __init__(self, mail_dir, domain, ttl=60, walk_budget=2.0, background=False, report=None):
        self.mail_dir = mail_dir
        self.domain = domain
        self.ttl = ttl
        self.walk_budget = walk_budget
        self.report = report if report is not None else os.path.join(mail_dir, "usage-report.tsv")
        self._cache = {}
        self._lock = threading.Lock()
        self._pending = set()
        self._queue = queue.Queue() if background else None
        if background:
            threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self):
        while True:
            local = self._queue.get()
            val = self._scan(local)
            with self._lock:
                self._cache[local] = (time.monotonic(), val)
                self._pending.discard(local)

    def report_state(self):
        return report_status(self.report)

    def _scan(self, local):
        entries = read_report(self.report)
        rep = entries.get("%s/%s" % (self.domain, local))
        if rep is not None:
            return rep
        if entries and report_status(self.report)[0] == "ok":
            return 0  # laporan segar mencantumkan semua akun; yang tidak ada belum punya kotak surel
        d = os.path.join(self.mail_dir, self.domain, local)
        try:
            os.stat(d)
        except FileNotFoundError:
            return 0  # belum pernah menerima surel
        except OSError:
            return None  # tidak bisa dilewati (izin): tidak diketahui
        val = read_maildirsize(os.path.join(d, "maildirsize"))
        if val is None:
            val = walk_size(d, self.walk_budget)
        return val

    def user_bytes(self, local):
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(local)
            if hit and now - hit[0] < self.ttl:
                return hit[1]
            if self._queue is not None:
                if local not in self._pending:
                    self._pending.add(local)
                    self._queue.put(local)
                return hit[1] if hit else None
        val = self._scan(local)
        with self._lock:
            self._cache[local] = (now, val)
        return val

    def disk(self):
        """(total, terpakai, tersedia) dalam byte untuk volume surel."""
        try:
            s = os.statvfs(self.mail_dir)
        except OSError:
            return None
        total = s.f_blocks * s.f_frsize
        free = s.f_bavail * s.f_frsize
        used = (s.f_blocks - s.f_bfree) * s.f_frsize
        return total, used, free
