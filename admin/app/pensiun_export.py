"""Ekspor status pegawai ke <pensiun_dir>/status.tsv untuk ringkasan bulanan (config/dms/pensiun-digest.sh).

Format (0600, tanpa NIP dan tanpa tanggal lahir utuh, hanya akun yang masih ada; tanggal pensiun tetap mengungkap bulan dan tahun lahir):
  #generated<TAB>epoch
  #belum_diisi<TAB>N
  email<TAB>status<TAB>YYYY-MM-DD<TAB>nama
status: pensiun_bulan_depan | sudah_pensiun | kontrak_berakhir | kontrak_bulan_depan.
Hanya pustaka standar."""
import datetime
import os
import re
import time

from . import employees
from .fsutil import atomic_write

_NAME_BAD = re.compile(r"[^A-Za-z0-9 .,'-]")


def _next_month(today):
    return (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)


def _safe_name(s):
    return " ".join(_NAME_BAD.sub("", str(s or "")).split())[:100]


def build(cfg, accounts, store, cats, today, now=None):
    """Isi status.tsv sebagai teks. `accounts` = daftar email yang masih ada."""
    db = store.all()
    nm = _next_month(today)
    belum = 0
    rows = []
    for email in sorted(set(accounts)):
        if not re.fullmatch(r"[a-z0-9._%+-]{1,64}@[a-z0-9.-]{1,255}", email, re.ASCII):
            continue
        emp = db.get(email) or {}
        st = employees.status(emp, today, cfg, cats)
        nama = _safe_name(emp.get("nama"))
        if "belum_diisi" in st["flags"]:
            belum += 1
        p, k = st["pensiun"], st["kontrak"]
        if p is not None:
            if p < today:
                rows.append((email, "sudah_pensiun", p, nama))
            elif (p.year, p.month) == nm:
                rows.append((email, "pensiun_bulan_depan", p, nama))
        if k is not None:
            if k < today:
                rows.append((email, "kontrak_berakhir", k, nama))
            elif (k.year, k.month) == nm:
                rows.append((email, "kontrak_bulan_depan", k, nama))
    out = ["#generated\t%d" % int(now if now is not None else time.time()), "#belum_diisi\t%d" % belum]
    out += ["%s\t%s\t%s\t%s" % (e, s, d.isoformat(), n) for e, s, d, n in rows]
    return "\n".join(out) + "\n"


def tulis_status(cfg, accounts, store, today=None, now=None):
    """Tulis status.tsv atomik 0600 (pembaca sah hanya root di mailserver, yang membaca apa pun modenya). Mengembalikan jalur berkas."""
    today = today or datetime.date.today()
    cats = employees.load_categories(cfg.data_dir)
    path = os.path.join(cfg.pensiun_dir, "status.tsv")
    atomic_write(path, build(cfg, accounts, store, cats, today, now), 0o600)
    return path
