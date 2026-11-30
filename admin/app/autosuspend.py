"""Penangguhan otomatis akun yang mengirim tidak wajar: sisi panel.

Pembagian tugas (alasannya ada di docs/AKUN-SPAM.md):
  - Mailserver (config/dms/autosuspend.sh) hanya MENDETEKSI dari mail.log dan menulis kejadian ke
    <holdq>/out/autosuspend-events.tsv. Ia tidak menulis postfix-send-access.cf.
  - Panel adalah PENULIS TUNGGAL postfix-send-access.cf. Kunci flock-nya (data_dir/.dms.lock) tidak terlihat
    dari kontainer mailserver, jadi dua penulis akan bisa saling menimpa. Di sini kejadian diterapkan lewat
    DmsStore.set_send (format dan kunci sama dengan perubahan manual), dicatat di audit, dan disimpan
    di <data_dir>/autosuspend.json (alasan, waktu, hitungan) untuk lencana dan tombol Pulihkan.
Kejadian diberi id "<epoch>:<email>" dan hanya diterapkan sekali (daftar id terlihat disimpan di JSON).
"""
import json
import os
import re
import threading
import time

from .dms_store import StoreError
from .fsutil import atomic_write
from .holdq import HoldError

EVENT_RE = re.compile(r"(\d{9,11})\t([A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,255})\t(hold|suspend)\t(\d{1,9})\t(\d{1,9})\t(\d{1,9})\t(jam|hari|pesan)", re.ASCII)
MAX_AGE = 24 * 3600     # kejadian lebih tua dari ini diabaikan (mis. JSON hilang dan berkas kejadian lama terbaca ulang)
MAX_SEEN = 1000
STALE_HEARTBEAT = 300   # detik; skrip deteksi berjalan tiap 60 detik
REASONS = {"jam": "melebihi batas per jam", "hari": "melebihi batas per 24 jam", "pesan": "terlalu banyak penerima dalam satu surel"}


class AutoSuspend:
    def __init__(self, cfg, store, audit, holdq):
        self.cfg = cfg
        self.store = store
        self.audit = audit
        self.holdq = holdq
        self.events_path = os.path.join(cfg.holdq_dir, "out", "autosuspend-events.tsv")
        self.path = os.path.join(cfg.data_dir, "autosuspend.json")
        self._lock = threading.Lock()
        self._sig = None

    # ---- penyimpanan ------------------------------------------------
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                return {"records": d.get("records") if isinstance(d.get("records"), dict) else {},
                        "seen": d.get("seen") if isinstance(d.get("seen"), list) else []}
        except (OSError, ValueError):
            pass
        return {"records": {}, "seen": []}

    def _save(self, d):
        d["seen"] = d["seen"][-MAX_SEEN:]
        atomic_write(self.path, json.dumps(d, ensure_ascii=True, sort_keys=True), 0o600)

    def _read_events(self):
        """([(id, epoch, email, action, jam, hari, maks, alasan)], epoch_detak_jantung|None). Baris rusak dilewati."""
        try:
            with open(self.events_path, encoding="ascii", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            return [], None
        beat, out = None, []
        for l in lines:
            if l.startswith("#generated\t"):
                try:
                    beat = int(l.split("\t")[1])
                except (IndexError, ValueError):
                    pass
                continue
            m = EVENT_RE.fullmatch(l)
            if m:
                t, email, act, h, d, mx, why = m.groups()
                out.append(("%s:%s" % (t, email.lower()), int(t), email.lower(), act, int(h), int(d), int(mx), why))
        return out, beat

    # ---- penerapan --------------------------------------------------
    def poll(self, now=None, force=False):
        """Terapkan kejadian baru. Aman dipanggil dari utas latar dan dari permintaan halaman. Kembalikan jumlah diterapkan."""
        if not self.cfg.auto_suspend:
            return 0
        try:
            st = os.stat(self.events_path)
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            return 0
        with self._lock:
            if sig == self._sig and not force:
                return 0
            now = time.time() if now is None else now
            events, _beat = self._read_events()
            data = self._load()
            seen = set(data["seen"])
            applied, retry = 0, False
            for eid, t, email, act, hour, day, mx, why in events:
                if eid in seen:
                    continue
                if now - t > MAX_AGE:
                    seen.add(eid)
                    data["seen"].append(eid)
                    continue
                if email in self.cfg.as_exempt:
                    result = "dikecualikan"
                else:
                    try:
                        cur = self.store.get_restrictions(email)["send"] if self.store.has_account(email) else None
                        if cur is None:
                            result = "akun_tidak_ada"
                        elif cur != "allow":
                            result = "sudah_dibatasi"
                        else:
                            self.store.set_send(email, act)
                            result = "ok"
                    except StoreError:
                        result = "akun_tidak_ada"
                    except OSError:
                        retry = True   # berkas belum bisa ditulis: coba lagi di putaran berikut, id belum ditandai
                        continue
                seen.add(eid)
                data["seen"].append(eid)
                if result == "ok":
                    data["records"][email] = {"ts": t, "applied": int(now), "action": act, "hour": hour, "day": day,
                                              "max_msg": mx, "reason": why}
                    applied += 1
                self.audit.log("-", "", "-", "tangguhkan_otomatis" if result == "ok" else "tangguhkan_otomatis_lewati",
                               "%s: %s, %d penerima/jam, %d/hari, %s%s" % (
                                   email, act, hour, day, REASONS[why], "" if result == "ok" else " (%s)" % result),
                               "ok" if result == "ok" else "dilewati")
            try:
                self._save(data)
            except OSError:
                retry = True
            if not retry:
                self._sig = sig
            return applied

    def run(self, stop=None, interval=15):
        """Utas latar: periksa berkas kejadian tiap `interval` detik."""
        while not (stop and stop.is_set()):
            try:
                self.poll()
            except Exception as ex:   # utas latar tidak boleh mati karena satu galat
                import sys
                sys.stderr.write("autosuspend: %s\n" % type(ex).__name__)
            stop.wait(interval) if stop is not None else time.sleep(interval)

    # ---- tampilan dan pemulihan -----------------------------------
    def records(self, restr=None):
        """{email: rekaman} untuk akun yang masih dibatasi kirim. Rekaman milik akun yang sudah dipulihkan
        (manual maupun tombol) dibuang."""
        with self._lock:
            data = self._load()
            restr = self.store.restrictions() if restr is None else restr
            live = {e: r for e, r in data["records"].items() if restr.get(e, {}).get("send", "allow") != "allow"}
            if len(live) != len(data["records"]):
                data["records"] = live
                try:
                    self._save(data)
                except OSError:
                    pass
            return live

    def heartbeat(self, now=None):
        """('ok'|'stale'|'missing', umur_detik). Detak jantung = cap #generated skrip deteksi."""
        _e, beat = self._read_events()
        if beat is None:
            return "missing", None
        age = max(0, int((time.time() if now is None else now) - beat))
        return ("stale" if age > STALE_HEARTBEAT else "ok"), age

    def restore(self, email):
        """Pulihkan pengiriman akun: set_send allow, hapus rekaman, minta mailserver menaruh titik awal hitungan.
        Kembalikan True bila permintaan autoclear tertulis."""
        with self._lock:
            self.store.set_send(email, "allow")
            data = self._load()
            data["records"].pop(email, None)
            self._save(data)
        try:
            self.holdq.submit("autoclear", email)
            return True
        except HoldError:
            return False
