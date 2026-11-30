"""Cuplikan akun yang baru dihapus, agar tombol "Pulihkan akun" bisa mengembalikan data pegawai, kuota, dan pembatasan.

Disimpan di data/admin/deleted-accounts.json (0600, tulis atomik, di bawah flock), selama pekerjaan pembersihan
akun itu masih bisa dibatalkan. Berisi data pegawai (termasuk NIP) seperti employees.json, jadi izin dan perlakuannya
sama. Dibuang saat pekerjaan selesai dibersihkan, akun dibuat ulang, atau pekerjaan sudah tidak tercatat.
"""
import fcntl
import json
import os
import threading
from contextlib import contextmanager

from .fsutil import atomic_write

ORPHAN_SECONDS = 86400   # cuplikan tanpa pekerjaan di laporan dibuang setelah ini (laporan yang segar)


class DeletedStore:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.path = os.path.join(data_dir, "deleted-accounts.json")
        self._tlock = threading.RLock()

    @contextmanager
    def _locked(self):
        with self._tlock:
            os.makedirs(self.data_dir, exist_ok=True)
            fd = os.open(os.path.join(self.data_dir, ".deleted.lock"), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            finally:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    os.close(fd)

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError):
            return {}   # rusak atau belum ada: pemulihan tetap jalan tanpa cuplikan
        snaps = raw.get("accounts") if isinstance(raw, dict) else None
        if not isinstance(snaps, dict):
            return {}
        return {k: v for k, v in snaps.items() if isinstance(k, str) and isinstance(v, dict)}

    def _save(self, db):
        atomic_write(self.path, json.dumps({"version": 1, "accounts": db}, ensure_ascii=True, indent=1, sort_keys=True) + "\n", 0o600)

    def get(self, email):
        with self._tlock:
            return self._load().get(email)

    def put(self, email, snap):
        with self._locked():
            db = self._load()
            db[email] = snap
            self._save(db)

    def remove(self, email):
        with self._locked():
            db = self._load()
            if db.pop(email, None) is not None:
                self._save(db)
                return True
            return False

    def prune(self, jobs, has_account, now):
        """Buang cuplikan yang tidak diperlukan lagi. jobs: {email: state} dari laporan yang segar. Kembalikan daftar email yang dibuang."""
        with self._locked():
            db = self._load()
            drop = []
            for em, snap in db.items():
                st = jobs.get(em)
                if has_account(em) or st in ("purged", "recreated"):
                    drop.append(em)
                elif st is None and now - int(snap.get("deleted_at") or 0) > ORPHAN_SECONDS:
                    drop.append(em)
            for em in drop:
                del db[em]
            if drop:
                self._save(db)
            return drop
