"""Impor data pegawai dari CSV (pratinjau lalu terapkan). Hanya pustaka standar.

Kolom: email (wajib), nama, nip, tanggal_lahir, jenis, jabatan_kategori, bup_override, akhir_kontrak.
Kolom kosong berarti tidak diubah (impor tidak pernah menghapus data). Pesan galat tidak memuat NIP."""
import csv
import datetime
import io

from . import validators
from .employees import EmployeeError, plan_rows

MAX_ROWS = 5000
MAX_BYTES = 512 * 1024
REQUIRED = "email"
# nama kolom CSV -> nama kolom di employees.json
COLUMNS = {"email": "email", "nama": "nama", "nip": "nip", "tanggal_lahir": "tgl_lahir", "jenis": "jenis",
           "jabatan_kategori": "kategori", "bup_override": "bup_override", "akhir_kontrak": "akhir_kontrak"}
ALIASES = {"tgl_lahir": "tanggal_lahir", "kategori": "jabatan_kategori", "jabatan": "jabatan_kategori"}


class ImportResult:
    def __init__(self):
        self.fatal = ""          # galat yang menggagalkan seluruh berkas
        self.rows = []           # [(no_baris, email, fields)] baris valid
        self.errors = []         # [(no_baris, pesan)]
        self.skipped = 0         # baris kosong atau tanpa data yang diubah
        self.ignored_columns = []

    @property
    def valid(self):
        return len(self.rows)


def _decode(data):
    if isinstance(data, bytes):
        if len(data) > MAX_BYTES:
            raise EmployeeError("Berkas terlalu besar (maksimal 512 KB).")
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise EmployeeError("Berkas harus berkode UTF-8.")
    return data.lstrip("\ufeff")


def parse(data, domain, accounts):
    """Urai dan validasi bentuk CSV serta email terhadap `accounts` (himpunan email yang ada).

    Validasi isi pegawai (NIP, tanggal, kategori, duplikat NIP) dilakukan di `preview`/`apply`."""
    res = ImportResult()
    try:
        text = _decode(data)
    except EmployeeError as ex:
        res.fatal = str(ex)
        return res
    head = text.split("\n", 1)[0]
    delim = ";" if head.count(";") > head.count(",") else ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delim)
    try:
        header = next(reader)
    except StopIteration:
        res.fatal = "Berkas kosong."
        return res
    except csv.Error:
        res.fatal = "Berkas CSV tidak dapat dibaca."
        return res
    names = []
    for h in header:
        h = h.strip().lower().replace(" ", "_")
        names.append(ALIASES.get(h, h))
    if REQUIRED not in names:
        res.fatal = "Kolom 'email' wajib ada di baris pertama."
        return res
    if len(set(n for n in names if n)) != len([n for n in names if n]):
        res.fatal = "Ada nama kolom ganda di baris pertama."
        return res
    res.ignored_columns = [n for n in names if n and n not in COLUMNS]
    seen = set()
    n = 0
    try:
        for cells in reader:
            n += 1
            no = n + 1  # nomor baris di berkas (baris 1 = header)
            if n > MAX_ROWS:
                res.fatal = "Terlalu banyak baris (maksimal %d)." % MAX_ROWS
                res.rows, res.errors = [], []
                return res
            if not any(c.strip() for c in cells):
                res.skipped += 1
                continue
            row = {COLUMNS[k]: (cells[i].strip() if i < len(cells) else "") for i, k in enumerate(names) if k in COLUMNS}
            email = row.pop("email", "").lower()
            if not validators.valid_email(email, domain):
                res.errors.append((no, "Alamat surel tidak valid atau bukan domain %s." % domain))
                continue
            if email not in accounts:
                res.errors.append((no, "Akun %s tidak ada." % email))
                continue
            if email in seen:
                res.errors.append((no, "Akun %s muncul lebih dari sekali di berkas." % email))
                continue
            seen.add(email)
            fields = {k: v for k, v in row.items() if v}
            if not fields:
                res.skipped += 1
                continue
            res.rows.append((no, email, fields))
    except csv.Error:
        res.fatal = "Berkas CSV tidak dapat dibaca (baris %d)." % (n + 2)
        res.rows, res.errors = [], []
    return res


def preview(res, store, cats, who="impor", today=None):
    """Tahap 1: validasi isi terhadap data yang ada, tanpa menulis. Menambah galat ke `res`, `res.rows` menjadi
    baris yang lolos [(no, email, fields)] (juga dikembalikan)."""
    if res.fatal:
        return []
    today = today or datetime.date.today()
    db = store.all()  # salinan baru dari berkas; plan_rows hanya mengubah salinan ini
    ok = []
    errors = []
    for row in res.rows:
        a, e = plan_rows(db, [row], who, cats, today)
        if e:
            errors.extend(e)
        else:
            ok.append(row)
    res.errors = sorted(set(res.errors + errors))
    res.rows = ok
    return ok


def apply(res, store, cats, who="impor", today=None, skip_errors=False):
    """Tahap 2: tulis atomik. Bila ada galat (dari parse atau validasi) dan tidak skip_errors, tidak ada yang ditulis.
    Mengembalikan (jumlah_diterapkan, daftar_galat)."""
    if res.fatal:
        return 0, [(0, res.fatal)]
    if res.errors and not skip_errors:
        return 0, list(res.errors)
    applied, errors = store.bulk_set(res.rows, who, cats, today, skip_errors=skip_errors)
    return applied, sorted(set(res.errors + errors))
