"""Antrean tahan (hold) Postfix lewat berkas permintaan.

Panel tidak punya akses ke postqueue/postsuper. Ia menulis satu berkas permintaan per aksi ke <dir>/req,
lalu loop di mailserver (config/dms/holdq-worker.sh) menjalankan aksi dari daftar putih dan menulis
laporan ke <dir>/out yang dibaca panel. Validasi di sini sama ketatnya dengan di skrip (sabuk dan bretel).
"""
import os
import re
import secrets
import time

from .fsutil import atomic_write

QID_RE = re.compile(r"[0-9A-Za-z]{8,24}", re.ASCII)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,255}", re.ASCII)
ACTIONS = ("refresh", "release", "delete", "release-sender", "delete-sender", "autoclear")
MAX_PENDING = 50
STALE_SECONDS = 180


class HoldError(Exception):
    """Kesalahan yang aman ditampilkan kepada admin."""


class HoldQueue:
    def __init__(self, base):
        self.req_dir = os.path.join(base, "req")
        self.report_path = os.path.join(base, "out", "hold-report.tsv")
        self.results_path = os.path.join(base, "out", "hold-results.tsv")

    def submit(self, action, arg=""):
        """Tulis satu permintaan. Kembalikan id permintaan (32 hex)."""
        if action not in ACTIONS:
            raise HoldError("Aksi tidak dikenal.")
        if action == "refresh":
            line = "refresh"
        elif action in ("release", "delete"):
            if not QID_RE.fullmatch(arg or ""):
                raise HoldError("ID antrean tidak valid.")
            line = "%s %s" % (action, arg)
        else:
            arg = (arg or "").strip().lower()
            if not EMAIL_RE.fullmatch(arg):
                raise HoldError("Alamat pengirim tidak valid.")
            line = "%s %s" % (action, arg)
        try:
            pending = sum(1 for n in os.listdir(self.req_dir) if n.endswith(".req"))
        except OSError:
            raise HoldError("Folder permintaan antrean tahan tidak bisa diakses. Lihat docs/ANTREAN-TAHAN.md.")
        if pending >= MAX_PENDING:
            raise HoldError("Terlalu banyak permintaan menunggu. Pastikan mailserver berjalan.")
        rid = secrets.token_hex(16)
        try:
            atomic_write(os.path.join(self.req_dir, rid + ".req"), line + "\n", 0o644)
        except OSError:
            raise HoldError("Permintaan tidak bisa ditulis. Lihat docs/ANTREAN-TAHAN.md.")
        return rid

    def report(self, now=None):
        """(state, umur_detik, [(qid, bytes, pengirim)]). state: ok | stale | missing."""
        now = time.time() if now is None else now
        try:
            with open(self.report_path, encoding="ascii", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            return "missing", None, []
        gen, rows = None, []
        for l in lines:
            if l.startswith("#generated\t"):
                try:
                    gen = int(l.split("\t")[1])
                except (IndexError, ValueError):
                    pass
                continue
            p = l.split("\t")
            if len(p) == 3 and QID_RE.fullmatch(p[0]) and p[1].isdigit():
                rows.append((p[0], int(p[1]), p[2]))
        if gen is None:
            return "missing", None, []
        age = max(0, int(now - gen))
        return ("stale" if age > STALE_SECONDS else "ok"), age, rows

    def counts_by_sender(self):
        """{pengirim: jumlah} dari laporan terakhir."""
        res = {}
        for _qid, _size, sender in self.report()[2]:
            res[sender] = res.get(sender, 0) + 1
        return res

    def results(self):
        """Hasil permintaan terakhir: [(epoch, id, status, pesan)] terbaru dahulu."""
        try:
            with open(self.results_path, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            return []
        out = []
        for l in lines[-50:]:
            p = l.split("\t", 3)
            if len(p) == 4 and p[0].isdigit():
                out.append((int(p[0]), p[1], p[2], p[3]))
        return out[::-1]
