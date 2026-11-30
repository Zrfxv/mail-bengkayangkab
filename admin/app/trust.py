"""Perangkat tepercaya: lewati kode 2FA (bukan kata sandi) di perangkat yang sama selama beberapa hari.

Cookie berisi token acak. Di server hanya hash SHA-256 token yang disimpan, bersama nama admin, waktu
buat dan kedaluwarsa, label perangkat dari User-Agent (hanya untuk tampilan, tidak pernah dipercaya untuk
keamanan), serta generasi 2FA dan versi kata sandi admin saat itu. Bila salah satunya berubah, catatan
tidak berlaku lagi."""
import hashlib
import json
import os
import re
import secrets
import sys
import threading
import time

from .fsutil import atomic_write

MAX_PER_ADMIN = 10
LABEL_MAX = 60

_BROWSERS = (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("Safari/", "Safari"))
_SYSTEMS = (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Windows", "Windows"),
            ("Mac OS X", "macOS"), ("Linux", "Linux"))


def device_label(user_agent):
    """Label singkat untuk tampilan, mis. 'Firefox di Windows'. Tidak pernah dipakai untuk keputusan keamanan."""
    ua = re.sub(r"[\x00-\x1f\x7f]", "", user_agent or "")[:300]
    browser = next((n for k, n in _BROWSERS if k in ua), "")
    system = next((n for k, n in _SYSTEMS if k in ua), "")
    if browser and system:
        return "%s di %s" % (browser, system)
    return (browser or system or ua or "Perangkat tidak dikenal")[:LABEL_MAX]


def _hash(token):
    return hashlib.sha256((token or "").encode("utf-8", "replace")).hexdigest()


class TrustStore:
    def __init__(self, data_dir, days=30):
        self.days = days
        self.path = os.path.join(data_dir, "trusted-devices.json")
        self.data_dir = data_dir
        self._lock = threading.RLock()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as ex:
            sys.stderr.write("PERINGATAN: trusted-devices.json tidak dapat dibaca (%s), dianggap kosong\n" % type(ex).__name__)
            return {}
        if not isinstance(d, dict):
            return {}
        # abaikan catatan rusak atau berformat lama (bukan dict, tanpa user/created/exp bilangan)
        return {k: v for k, v in d.items() if isinstance(v, dict) and isinstance(v.get("user"), str)
                and isinstance(v.get("created"), (int, float)) and isinstance(v.get("exp"), (int, float))}

    def _save(self, d):
        os.makedirs(self.data_dir, exist_ok=True)
        atomic_write(self.path, json.dumps(d, indent=1, sort_keys=True), 0o600)

    @property
    def enabled(self):
        return self.days > 0

    def ttl(self):
        return self.days * 86400

    def grant(self, user, label, gen, pwv, replace_token=None):
        """Buat catatan baru dan kembalikan token (tampil sekali, untuk cookie). Paling banyak MAX_PER_ADMIN per admin."""
        if not self.enabled:
            return None
        with self._lock:
            d = self._load()
            now = time.time()
            d = {k: v for k, v in d.items() if v.get("exp", 0) > now}
            if replace_token:
                old = d.get(_hash(replace_token))
                if old and old.get("user") == user:
                    del d[_hash(replace_token)]
            mine = sorted((k for k, v in d.items() if v.get("user") == user), key=lambda k: d[k]["created"])
            for k in mine[:max(0, len(mine) - MAX_PER_ADMIN + 1)]:
                del d[k]
            token = secrets.token_urlsafe(32)
            d[_hash(token)] = {"user": user, "created": now, "exp": int(now) + self.ttl(), "label": (label or "")[:LABEL_MAX],
                               "gen": gen, "pwv": pwv}
            self._save(d)
            return token

    def valid(self, token, user, gen, pwv):
        """True bila token milik `user`, belum kedaluwarsa, dan generasi 2FA serta versi kata sandi masih sama."""
        if not self.enabled or not token or not user:
            return False
        rec = self._load().get(_hash(token))
        return bool(rec) and rec.get("user") == user and rec.get("exp", 0) > time.time() \
            and rec.get("gen") == gen and rec.get("pwv") == pwv

    def list(self, user):
        now = time.time()
        with self._lock:
            return sorted(({"id": k[:16], "hash": k, **v} for k, v in self._load().items()
                           if v.get("user") == user and v.get("exp", 0) > now), key=lambda r: -r["created"])

    def revoke(self, user, dev_id):
        """Cabut satu perangkat milik `user` menurut id. Kembalikan True bila ada yang dicabut."""
        with self._lock:
            d = self._load()
            hit = [k for k, v in d.items() if v.get("user") == user and k[:16] == dev_id and len(dev_id) == 16]
            for k in hit:
                del d[k]
            if hit:
                self._save(d)
            return bool(hit)

    def revoke_user(self, user):
        """Cabut semua perangkat `user`. Kembalikan jumlahnya."""
        with self._lock:
            d = self._load()
            hit = [k for k, v in d.items() if v.get("user") == user]
            for k in hit:
                del d[k]
            if hit:
                self._save(d)
            return len(hit)

    def id_of(self, token):
        return _hash(token)[:16] if token else ""
