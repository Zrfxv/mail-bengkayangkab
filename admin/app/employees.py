"""Data pegawai dan perhitungan Batas Usia Pensiun (BUP).

Berkas data/admin/employees.json (0600, opsional):
  {"version": 1, "employees": {"budi@dom": {"nama", "nip", "tgl_lahir", "jenis", "kategori", "bup_override",
                                            "akhir_kontrak", "diubah", "oleh"}}}
NIP dan tanggal lahir adalah data pribadi: tidak pernah masuk pesan galat, audit, atau log.
Hanya pustaka standar.
"""
import calendar
import datetime
import fcntl
import json
import os
import re
import threading
import time
from contextlib import contextmanager

from .fsutil import atomic_write

JENIS = ("pns", "pppk", "nonasn")
JENIS_LABEL = {"pns": "PNS", "pppk": "PPPK", "nonasn": "Non-ASN/honorer"}
_JENIS_ALIAS = {"non-asn": "nonasn", "non asn": "nonasn", "non_asn": "nonasn", "honorer": "nonasn"}
FIELDS = ("nama", "nip", "tgl_lahir", "jenis", "kategori", "bup_override", "akhir_kontrak")
STATUSES = ("belum_diisi", "sudah_pensiun", "pensiun_segera", "kontrak_berakhir", "kontrak_segera", "aktif")
BUP_MIN, BUP_MAX = 50, 75
CONVENTIONS = ("akhir_bulan", "tanggal_lahir")
BUNDLED_CATEGORIES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bup-kategori.json")

NIP_RE = re.compile(r"[0-9]{18}", re.ASCII)
DATE_RE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})", re.ASCII)
CAT_ID_RE = re.compile(r"[a-z0-9_]{1,40}", re.ASCII)
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


class EmployeeError(ValueError):
    """Pesan aman ditampilkan: tidak pernah memuat NIP atau tanggal lahir."""


# ---- tanggal -----------------------------------------------------------
def parse_date(text, label):
    """'YYYY-MM-DD' ketat (ASCII) menjadi date; galat tanpa mengulang nilai."""
    m = DATE_RE.fullmatch(text) if isinstance(text, str) else None
    if not m:
        raise EmployeeError("%s harus berformat TTTT-BB-HH." % label)
    try:
        return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        raise EmployeeError("%s bukan tanggal yang valid." % label)


def last_day(year, month):
    return datetime.date(year, month, calendar.monthrange(year, month)[1])


def add_months(d, n):
    """Tambah n bulan; hari dipotong ke akhir bulan tujuan (31 Des + 2 bulan = 28/29 Feb)."""
    idx = d.year * 12 + (d.month - 1) + n
    y, m = divmod(idx, 12)
    m += 1
    return datetime.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def birth_from_nip(nip):
    """Tanggal lahir dari 8 digit pertama NIP (YYYYMMDD). Posisi lain tidak dipakai."""
    if not isinstance(nip, str) or not NIP_RE.fullmatch(nip):
        raise EmployeeError("NIP harus 18 digit angka.")
    y, m, d = int(nip[0:4]), int(nip[4:6]), int(nip[6:8])
    try:
        return datetime.date(y, m, d)
    except ValueError:
        raise EmployeeError("8 digit pertama NIP bukan tanggal lahir yang valid.")


def check_birth(d, today):
    if d.year < 1900:
        raise EmployeeError("Tahun lahir tidak masuk akal.")
    if d > today:
        raise EmployeeError("Tanggal lahir tidak boleh di masa depan.")
    age = today.year - d.year - ((today.month, today.day) < (d.month, d.day))
    if age < 15 or age > 100:
        raise EmployeeError("Usia harus antara 15 dan 100 tahun.")


# ---- kategori BUP --------------------------------------------------------
class Categories:
    """Daftar kategori BUP. `warning` terisi bila berkas timpaan rusak dan bawaan dipakai."""

    def __init__(self, items, warning="", source="bawaan"):
        self.items = items          # id -> dict(id, label, bup, dasar, catatan, verifikasi)
        self.warning = warning
        self.source = source

    def get(self, cid):
        return self.items.get(cid)

    def bup(self, cid):
        c = self.items.get(cid)
        return c["bup"] if c else None

    def ordered(self):
        return list(self.items.values())


def _parse_categories(path):
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, dict) or raw.get("version") != 1 or not isinstance(raw.get("kategori"), list):
        raise ValueError("format tidak dikenal")
    items = {}
    for c in raw["kategori"]:
        if not isinstance(c, dict):
            raise ValueError("entri bukan objek")
        cid, label, bup = c.get("id"), c.get("label"), c.get("bup")
        if not isinstance(cid, str) or not CAT_ID_RE.fullmatch(cid) or cid in items:
            raise ValueError("id kategori tidak valid atau ganda")
        if not isinstance(label, str) or not label.strip() or len(label) > 120:
            raise ValueError("label kategori tidak valid")
        if bup is None:
            if cid != "lainnya":
                raise ValueError("bup kosong hanya untuk kategori 'lainnya'")
        elif type(bup) is not int or not BUP_MIN <= bup <= BUP_MAX:
            raise ValueError("bup di luar %d..%d" % (BUP_MIN, BUP_MAX))
        items[cid] = {"id": cid, "label": label.strip(), "bup": bup,
                      "dasar": str(c.get("dasar", ""))[:1000], "catatan": str(c.get("catatan", ""))[:1000],
                      "verifikasi": c.get("verifikasi") is True}
    if not items:
        raise ValueError("daftar kosong")
    return items


def load_categories(data_dir, bundled=BUNDLED_CATEGORIES):
    """Bawaan, ditimpa data/admin/bup-kategori.json bila ada dan valid. Berkas timpaan rusak: pakai bawaan + peringatan."""
    items = _parse_categories(bundled)
    path = os.path.join(data_dir, "bup-kategori.json")
    if not os.path.exists(path):
        return Categories(items)
    try:
        return Categories(_parse_categories(path), source="timpaan")
    except (OSError, ValueError):
        return Categories(items, warning="Berkas data/admin/bup-kategori.json rusak atau tidak valid; daftar bawaan dipakai.")


# ---- validasi ------------------------------------------------------------
def clean_name(s):
    s = _CTRL_RE.sub(" ", str(s))
    s = " ".join(s.split())
    if len(s) > 100:
        raise EmployeeError("Nama pegawai maksimal 100 karakter.")
    return s


def normalize_jenis(s):
    s = str(s).strip().lower()
    return _JENIS_ALIAS.get(s, s)


def validate_employee(raw, cats, today=None):
    """Validasi satu catatan lengkap. Mengembalikan dict bersih (hanya kolom berisi); EmployeeError bila salah."""
    today = today or datetime.date.today()
    out = {}
    nama = clean_name(raw.get("nama", "") or "")
    if nama:
        out["nama"] = nama
    jenis = normalize_jenis(raw.get("jenis", "") or "")
    if jenis:
        if jenis not in JENIS:
            raise EmployeeError("Jenis harus pns, pppk, atau nonasn.")
        out["jenis"] = jenis
    nip = str(raw.get("nip", "") or "").strip()
    tgl = str(raw.get("tgl_lahir", "") or "").strip()
    birth = None
    if nip:
        nip_birth = birth_from_nip(nip)
        check_birth(nip_birth, today)
        out["nip"] = nip
        birth = nip_birth
    if tgl:
        tb = parse_date(tgl, "Tanggal lahir")
        check_birth(tb, today)
        if birth is not None and tb != birth:
            raise EmployeeError("Tanggal lahir tidak sama dengan NIP.")
        birth = tb
    if birth is not None:
        out["tgl_lahir"] = birth.isoformat()
    kat = str(raw.get("kategori", "") or "").strip()
    if kat:
        if cats.get(kat) is None:
            raise EmployeeError("Kategori jabatan tidak dikenal.")
        out["kategori"] = kat
    ov = raw.get("bup_override", "")
    if ov not in ("", None, 0):
        s = str(ov).strip()
        if not re.fullmatch(r"[0-9]{2}", s, re.ASCII) or not BUP_MIN <= int(s) <= BUP_MAX:
            raise EmployeeError("BUP manual harus bilangan bulat %d sampai %d." % (BUP_MIN, BUP_MAX))
        out["bup_override"] = int(s)
    ak = str(raw.get("akhir_kontrak", "") or "").strip()
    if ak:
        ad = parse_date(ak, "Akhir kontrak")
        if not 1990 <= ad.year <= 2100:
            raise EmployeeError("Akhir kontrak di luar rentang yang masuk akal.")
        if out.get("jenis") not in ("pppk", "nonasn"):
            raise EmployeeError("Akhir kontrak hanya untuk jenis PPPK atau Non-ASN.")
        out["akhir_kontrak"] = ad.isoformat()
    return out


# ---- perhitungan ---------------------------------------------------------
def bup_effective(emp, cats):
    """BUP efektif: override, lalu kategori, selain itu None."""
    ov = emp.get("bup_override")
    if isinstance(ov, int) and not isinstance(ov, bool) and BUP_MIN <= ov <= BUP_MAX:
        return ov
    cid = emp.get("kategori")
    return cats.bup(cid) if cid else None


def _date_or_none(s):
    try:
        return parse_date(s, "") if s else None
    except EmployeeError:
        return None


def tanggal_pensiun(emp, cats, convention="akhir_bulan"):
    """Tanggal pensiun (hari terakhir bertugas) atau None bila tanggal lahir/BUP belum ada.

    akhir_bulan: hari terakhir bulan ketika usia BUP tercapai. tanggal_lahir: ulang tahun ke-BUP
    (lahir 29 Februari pada tahun non-kabisat: 28 Februari)."""
    birth = _date_or_none(emp.get("tgl_lahir"))
    bup = bup_effective(emp, cats)
    if birth is None or bup is None:
        return None
    y = birth.year + bup
    if convention == "tanggal_lahir":
        return datetime.date(y, birth.month, min(birth.day, calendar.monthrange(y, birth.month)[1]))
    return last_day(y, birth.month)


def tmt_pensiun(emp, cats, convention="akhir_bulan"):
    """Mulai pensiun (TMT) = tanggal 1 bulan berikutnya setelah tanggal pensiun (konvensi akhir_bulan)."""
    d = tanggal_pensiun(emp, cats, convention)
    return None if d is None else d + datetime.timedelta(days=1)


def status(emp, today, cfg, cats):
    """Fungsi murni. Mengembalikan {"flags": [...], "pensiun": date|None, "kontrak": date|None, "sort": date|None, "primary": str}.

    flags: belum_diisi | sudah_pensiun | pensiun_segera | kontrak_berakhir | kontrak_segera | aktif.
    `sort` = tanggal terdekat antara pensiun dan akhir kontrak (untuk pengurutan)."""
    emp = emp or {}
    pensiun = tanggal_pensiun(emp, cats, getattr(cfg, "pensiun_convention", "akhir_bulan"))
    kontrak = _date_or_none(emp.get("akhir_kontrak"))
    flags = []
    if pensiun is None and kontrak is None:
        flags.append("belum_diisi")
    if pensiun is not None:
        if pensiun < today:
            flags.append("sudah_pensiun")
        elif pensiun <= add_months(today, getattr(cfg, "pensiun_warn_months", 3)):
            flags.append("pensiun_segera")
    if kontrak is not None:
        if kontrak < today:
            flags.append("kontrak_berakhir")
        elif kontrak <= today + datetime.timedelta(days=getattr(cfg, "pensiun_contract_warn_days", 60)):
            flags.append("kontrak_segera")
    if not flags:
        flags.append("aktif")
    dates = [d for d in (pensiun, kontrak) if d is not None]
    return {"flags": flags, "pensiun": pensiun, "kontrak": kontrak,
            "sort": min(dates) if dates else None, "primary": flags[0]}


# ---- penyimpanan -----------------------------------------------------------
def merge_record(db, email, fields, who, cats, today, now=None, clear=()):
    """Gabungkan `fields` ke catatan `email` pada dict `db` (dimodifikasi), validasi penuh, kembalikan catatan baru.

    Nilai kosong berarti tidak diubah, kecuali nama kolom ada di `clear`. Dilempar EmployeeError tanpa mengubah db."""
    cur = dict(db.get(email, {}))
    merged = {k: cur.get(k, "") for k in FIELDS}
    for k in FIELDS:
        v = fields.get(k, "")
        if k in clear:
            merged[k] = ""
        elif v not in ("", None):
            merged[k] = v
    if fields.get("nip") and not fields.get("tgl_lahir"):
        merged["tgl_lahir"] = ""  # NIP baru: tanggal lahir lama dihitung ulang dari NIP, bukan dianggap konflik
    rec = validate_employee(merged, cats, today)
    if rec.get("nip"):
        for other, o in db.items():
            if other != email and o.get("nip") == rec["nip"]:
                raise EmployeeError("NIP sudah dipakai akun lain (%s)." % other)
    rec["diubah"] = int(time.time() if now is None else now)
    rec["oleh"] = str(who)[:64]
    db[email] = rec
    return rec


class EmployeeStore:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.path = os.path.join(data_dir, "employees.json")
        self._tlock = threading.RLock()

    @contextmanager
    def _locked(self):
        with self._tlock:
            os.makedirs(self.data_dir, exist_ok=True)
            fd = os.open(os.path.join(self.data_dir, ".employees.lock"), os.O_CREAT | os.O_RDWR, 0o600)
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
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            raise EmployeeError("Berkas employees.json rusak atau tidak terbaca; periksa berkas itu sebelum mengubah data pegawai.")
        emps = raw.get("employees") if isinstance(raw, dict) else None
        if not isinstance(emps, dict):
            raise EmployeeError("Berkas employees.json berformat tidak dikenal.")
        return {k: v for k, v in emps.items() if isinstance(k, str) and isinstance(v, dict)}

    def _save(self, db):
        atomic_write(self.path, json.dumps({"version": 1, "employees": db}, ensure_ascii=True, indent=1, sort_keys=True) + "\n", 0o600)

    def all(self):
        with self._tlock:
            return self._load()

    def get(self, email):
        return self.all().get(email)

    def set(self, email, fields, who, cats, today=None, clear=(), now=None):
        today = today or datetime.date.today()
        with self._locked():
            db = self._load()
            rec = merge_record(db, email, fields, who, cats, today, now, clear)
            self._save(db)
            return rec

    def delete(self, email):
        """Hapus catatan (dipanggil saat akun dihapus). True bila ada yang dihapus."""
        with self._locked():
            db = self._load()
            if email not in db:
                return False
            del db[email]
            self._save(db)
            return True

    def restore(self, email, rec):
        """Tulis kembali catatan apa adanya (pemulihan akun terhapus). Tidak menimpa catatan yang sudah ada. True bila ditulis."""
        with self._locked():
            db = self._load()
            if email in db or not isinstance(rec, dict):
                return False
            db[email] = {k: v for k, v in rec.items() if isinstance(k, str)}
            self._save(db)
            return True

    def bulk_set(self, rows, who, cats, today=None, skip_errors=False, now=None):
        """rows: [(no_baris, email, fields)]. Atomik: bila ada galat dan tidak skip_errors, tidak ada yang ditulis.
        Mengembalikan (jumlah_diterapkan, [(no_baris, pesan)])."""
        today = today or datetime.date.today()
        with self._locked():
            db = self._load()
            applied, errors = plan_rows(db, rows, who, cats, today, now)
            if errors and not skip_errors:
                return 0, errors
            if applied:
                self._save(db)
            return applied, errors


def plan_rows(db, rows, who, cats, today, now=None):
    """Terapkan baris satu per satu ke `db` (salinan kerja); baris galat dilewati. Kembalikan (jumlah, galat)."""
    applied, errors = 0, []
    for no, email, fields in rows:
        try:
            merge_record(db, email, fields, who, cats, today, now)
            applied += 1
        except EmployeeError as ex:
            errors.append((no, str(ex)))
    return applied, errors


def mask_nip(nip):
    """Untuk helpdesk: 4 digit pertama saja."""
    return (nip[:4] + "*" * (len(nip) - 4)) if nip else ""
