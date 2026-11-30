"""Pemakaian penyimpanan: maildirsize Dovecot, cadangan os.walk, dan statvfs."""
import os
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
    """Ukuran direktori; None bila melewati batas waktu `budget` detik."""
    deadline = time.monotonic() + budget
    total = 0
    for root, _dirs, files in os.walk(path, followlinks=False):
        if time.monotonic() > deadline:
            return None
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


class Usage:
    def __init__(self, mail_dir, domain, ttl=60, walk_budget=2.0):
        self.mail_dir = mail_dir
        self.domain = domain
        self.ttl = ttl
        self.walk_budget = walk_budget
        self._cache = {}
        self._lock = threading.Lock()

    def user_bytes(self, local):
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(local)
            if hit and now - hit[0] < self.ttl:
                return hit[1]
        d = os.path.join(self.mail_dir, self.domain, local)
        val = None
        if os.path.isdir(d):
            val = read_maildirsize(os.path.join(d, "maildirsize"))
            if val is None:
                val = walk_size(d, self.walk_budget)
        else:
            val = 0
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
