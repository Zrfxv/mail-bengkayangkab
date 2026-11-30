"""Arsip dan pembersihan kotak surel akun yang sudah dihapus, lewat berkas permintaan.

Panel tidak boleh menyentuh /var/mail. Ia menulis satu berkas permintaan per aksi ke <dir>/req, lalu pekerja di
mailserver (config/dms/mailops-worker.sh) memeriksa ulang semuanya dan menjalankan aksi dari daftar putih, lalu
menulis laporan ke <dir>/out yang dibaca panel. Tidak ada aksi yang menerima path. Validasi di sini sama ketatnya
dengan di skrip (sabuk dan bretel). Panel tidak punya akses ke arsip itu sendiri (data/archive).

Format laporan (lihat komentar di mailops-worker.sh):
  jobs.tsv      email, state, requested, purge_after, archive, archive_state, archive_file, note
  archives.tsv  file, bytes, epoch, email, enc (age|gpg|plain)
  results.tsv   epoch, id, ok|gagal, pesan
"""
import os
import re
import secrets
import time
from collections import namedtuple

from .fsutil import atomic_write

LOCAL_RE = re.compile(r"[a-z0-9]([a-z0-9._-]{0,62}[a-z0-9])?", re.ASCII)
DOMAIN_RE = re.compile(r"[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?", re.ASCII)
ARCH_RE = re.compile(
    r"[a-z0-9][a-z0-9.-]*__[a-z0-9][a-z0-9._-]*__[0-9]{8}-[0-9]{6}\.tar\.gz(\.age|\.gpg)?", re.ASCII)
STATES = ("waiting", "archiving", "purged", "cancelled", "failed", "recreated", "archived")
ARCHIVE_STATES = ("none", "pending", "done", "failed")
ENCRYPTIONS = ("age", "gpg", "plain")
MAX_PENDING = 50
STALE_SECONDS = 600

Job = namedtuple("Job", "email state requested purge_after archive archive_state archive_file note")
Archive = namedtuple("Archive", "file bytes epoch email enc")
Result = namedtuple("Result", "epoch id status message")


class MailOpsError(Exception):
    """Kesalahan yang aman ditampilkan kepada admin."""


def valid_email(email, domain=None):
    """Email huruf kecil dengan lokal ketat tanpa '..'. Bila domain diberikan, harus sama persis."""
    if not isinstance(email, str) or email.count("@") != 1:
        return False
    local, dom = email.split("@")
    if not LOCAL_RE.fullmatch(local) or ".." in local:
        return False
    if not DOMAIN_RE.fullmatch(dom) or ".." in dom:
        return False
    return domain is None or dom == domain


class MailOps:
    def __init__(self, base, domain=None):
        self.req_dir = os.path.join(base, "req")
        self.out_dir = os.path.join(base, "out")
        self.domain = domain.strip().lower() if domain else None

    def _submit(self, line):
        try:
            pending = sum(1 for n in os.listdir(self.req_dir) if n.endswith(".req"))
        except OSError:
            raise MailOpsError("Folder permintaan pembersihan tidak bisa diakses. Lihat docs/PENSIUN-DAN-ARSIP.md.")
        if pending >= MAX_PENDING:
            raise MailOpsError("Terlalu banyak permintaan menunggu. Pastikan mailserver berjalan.")
        rid = secrets.token_hex(16)
        try:
            atomic_write(os.path.join(self.req_dir, rid + ".req"), line + "\n", 0o644)
        except OSError:
            raise MailOpsError("Permintaan tidak bisa ditulis. Lihat docs/PENSIUN-DAN-ARSIP.md.")
        return rid

    def _email(self, email):
        email = (email or "").strip()
        if not valid_email(email, self.domain):
            raise MailOpsError("Alamat surel tidak valid.")
        return email

    def submit_retire(self, email, archive=False):
        """Minta arsip (bila archive) dan pembersihan kotak surel akun yang SUDAH dihapus. Kembalikan id permintaan."""
        return self._submit("retire %s %d" % (self._email(email), 1 if archive else 0))

    def submit_cancel(self, email):
        """Batalkan pembersihan yang menunggu. Kembalikan id permintaan."""
        return self._submit("cancel %s" % self._email(email))

    def submit_refresh(self):
        return self._submit("refresh")

    def _read(self, name):
        """(generated|None, [kolom...]) dari satu laporan."""
        try:
            with open(os.path.join(self.out_dir, name), encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            return None, []
        gen, rows = None, []
        for l in lines:
            if l.startswith("#generated\t"):
                try:
                    gen = int(l.split("\t")[1])
                except (IndexError, ValueError):
                    pass
                continue
            if l and not l.startswith("#"):
                rows.append(l.split("\t"))
        return gen, rows

    def age(self, now=None):
        """Umur laporan jobs.tsv dalam detik, atau None bila tidak ada."""
        now = time.time() if now is None else now
        gen = self._read("jobs.tsv")[0]
        return None if gen is None else max(0, int(now - gen))

    def state(self, now=None):
        """ok | stale | missing."""
        age = self.age(now)
        if age is None:
            return "missing"
        return "stale" if age > STALE_SECONDS else "ok"

    def jobs(self):
        """Pekerjaan pembersihan, terbaru dahulu: [Job]."""
        out = []
        for p in self._read("jobs.tsv")[1]:
            if len(p) != 8 or not valid_email(p[0]) or p[1] not in STATES:
                continue
            if not (p[2].isdigit() and p[3].isdigit() and p[4] in ("0", "1") and p[5] in ARCHIVE_STATES):
                continue
            if p[6] and not ARCH_RE.fullmatch(p[6]):
                continue
            out.append(Job(p[0], p[1], int(p[2]), int(p[3]), p[4] == "1", p[5], p[6], p[7]))
        out.sort(key=lambda j: j.requested, reverse=True)
        return out

    def archives(self):
        """Arsip yang ada di data/archive (hanya nama dan metadata), terbaru dahulu: [Archive]."""
        out = []
        for p in self._read("archives.tsv")[1]:
            if len(p) != 5 or not ARCH_RE.fullmatch(p[0]) or not (p[1].isdigit() and p[2].isdigit()):
                continue
            if p[4] not in ENCRYPTIONS or not valid_email(p[3]):
                continue
            out.append(Archive(p[0], int(p[1]), int(p[2]), p[3], p[4]))
        out.sort(key=lambda a: a.epoch, reverse=True)
        return out

    def results(self):
        """Hasil terakhir, terbaru dahulu: [Result]."""
        try:
            with open(os.path.join(self.out_dir, "results.tsv"), encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            return []
        out = []
        for l in lines[-50:]:
            p = l.split("\t", 3)
            if len(p) == 4 and p[0].isdigit():
                out.append(Result(int(p[0]), p[1], p[2], p[3]))
        return out[::-1]
