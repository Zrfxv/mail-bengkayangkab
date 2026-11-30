"""Log audit JSON-lines, hanya ditambah. Tidak pernah memuat kata sandi, hash, rahasia TOTP, atau id sesi."""
import json
import os
import sys
import threading
import time

from .fsutil import atomic_write

MAX_BYTES = 5 * 1024 * 1024
KEEP = 3
_FORBIDDEN = {"password", "hash", "secret", "sid", "token"}


class AuditLog:
    def __init__(self, data_dir, retention_days=365):
        self.path = os.path.join(data_dir, "audit.log")
        self.data_dir = data_dir
        self.retention_days = retention_days
        self._lock = threading.Lock()

    def prune(self, now=None):
        """Hapus entri lebih tua dari retention_days dari audit.log dan berkas rotasinya.

        Menulis ulang secara atomik (berkas sementara, fsync, os.replace) selama memegang kunci yang sama
        dengan log(), jadi penulisan bersamaan dari utas lain tidak hilang. Kembalikan jumlah entri yang dibuang.
        Baris yang tidak terbaca dipertahankan. retention_days <= 0 berarti tidak memangkas."""
        if not self.retention_days or self.retention_days <= 0:
            return 0
        cutoff = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime((time.time() if now is None else now) - self.retention_days * 86400))
        removed = 0
        with self._lock:
            for path in [self.path] + ["%s.%d" % (self.path, i) for i in range(1, KEEP + 1)]:
                try:
                    with open(path, encoding="ascii") as f:
                        lines = f.read().splitlines()
                except OSError:
                    continue
                keep = [l for l in lines if not self._old(l, cutoff)]
                if len(keep) == len(lines):
                    continue
                removed += len(lines) - len(keep)
                if keep:
                    atomic_write(path, "\n".join(keep) + "\n", 0o600)
                elif path == self.path:
                    atomic_write(path, "", 0o600)
                else:
                    os.unlink(path)
        return removed

    @staticmethod
    def _old(line, cutoff):
        try:
            return json.loads(line)["ts"] < cutoff
        except (ValueError, KeyError, TypeError):
            return False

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
        try:
            with self._lock:
                os.makedirs(self.data_dir, exist_ok=True)
                self._rotate()
                fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                try:
                    os.write(fd, (line + "\n").encode("ascii"))
                finally:
                    os.close(fd)
        except OSError as ex:
            # Disk penuh atau izin salah: aksi yang sudah berjalan tidak boleh berakhir sebagai galat 500.
            # Entri tetap tercatat di stderr (docker compose logs admin) agar tidak hilang diam-diam.
            sys.stderr.write("PERINGATAN: audit.log tidak dapat ditulis (%s): %s\n" % (type(ex).__name__, line))
            sys.stderr.flush()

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
