"""Log audit JSON-lines, hanya ditambah. Tidak pernah memuat kata sandi, hash, rahasia TOTP, atau id sesi."""
import json
import os
import threading
import time

MAX_BYTES = 5 * 1024 * 1024
KEEP = 3
_FORBIDDEN = {"password", "hash", "secret", "sid", "token"}


class AuditLog:
    def __init__(self, data_dir):
        self.path = os.path.join(data_dir, "audit.log")
        self.data_dir = data_dir
        self._lock = threading.Lock()

    def _rotate(self):
        try:
            if os.path.getsize(self.path) < MAX_BYTES:
                return
        except OSError:
            return
        for i in range(KEEP - 1, 0, -1):
            src = "%s.%d" % (self.path, i)
            if os.path.exists(src):
                os.replace(src, "%s.%d" % (self.path, i + 1))
        os.replace(self.path, self.path + ".1")

    def log(self, admin, role, ip, action, target="", result="ok"):
        entry = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
            "admin": str(admin)[:64], "role": str(role or "")[:16], "ip": str(ip)[:45],
            "action": str(action)[:40], "target": str(target)[:200], "result": str(result)[:40],
        }
        line = json.dumps(entry, ensure_ascii=True)
        with self._lock:
            os.makedirs(self.data_dir, exist_ok=True)
            self._rotate()
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                os.write(fd, (line + "\n").encode("ascii"))
            finally:
                os.close(fd)

    def tail(self, n=200):
        try:
            with open(self.path, encoding="ascii") as f:
                lines = f.read().splitlines()[-n:]
        except OSError:
            return []
        res = []
        for l in reversed(lines):
            try:
                res.append(json.loads(l))
            except ValueError:
                pass
        return res
