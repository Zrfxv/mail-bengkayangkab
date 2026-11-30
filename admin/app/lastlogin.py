"""Login terakhir dari mail.log (opsional). Tanpa berkas log, hasilnya kosong."""
import os
import re
import threading
import time

LOGIN_RE = re.compile(r"(?:imap|pop3)-login: Login: user=<([^>]+)>")
TAIL_BYTES = 4 * 1024 * 1024


class LastLogin:
    def __init__(self, path, ttl=60):
        self.path = path
        self.ttl = ttl
        self._val = {}
        self._ts = -1e9
        self._lock = threading.Lock()

    def get(self):
        with self._lock:
            if time.monotonic() - self._ts < self.ttl:
                return self._val
            self._val = self._scan()
            self._ts = time.monotonic()
            return self._val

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
            if m:
                ts = line.split(" ", 1)[0][:19].replace("T", " ")
                res[m.group(1).lower()] = ts
        return res
