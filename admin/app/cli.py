"""CLI bootstrap: python -m app.cli create-admin <nama> [--role superadmin] | reset-2fa <nama> (alias reset-admin-totp) | list-admins.
Kata sandi dibaca lewat getpass atau stdin, tidak pernah dari argumen.
Data pegawai: import-employees <berkas|-> [--apply] [--skip-errors] (tanpa --apply hanya pratinjau) | list-retirement."""
import argparse
import datetime
import getpass
import sys

from . import auth, employees, employees_import
from .config import Config
from .dms_store import DmsStore
from .trust import TrustStore


def main(argv=None):
    ap = argparse.ArgumentParser(prog="app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-admin")
    c.add_argument("name")
    c.add_argument("--role", choices=auth.ROLES, default="helpdesk")
    sub.add_parser("list-admins")
    r = sub.add_parser("reset-2fa", aliases=["reset-admin-totp"])
    r.add_argument("name")
    im = sub.add_parser("import-employees", help="impor CSV data pegawai (pratinjau, atau tulis dengan --apply)")
    im.add_argument("file", help="berkas CSV, atau - untuk stdin")
    im.add_argument("--apply", action="store_true", help="tulis ke employees.json (tanpa ini hanya pratinjau)")
    im.add_argument("--skip-errors", action="store_true", help="lewati baris galat, terapkan sisanya")
    sub.add_parser("list-retirement", help="tabel status pensiun/kontrak semua akun")
    args = ap.parse_args(argv)
    cfg = Config.from_env()
    if args.cmd == "import-employees":
        return _import_employees(cfg, args)
    if args.cmd == "list-retirement":
        return _list_retirement(cfg)
    store = auth.AdminStore(cfg.data_dir, cfg.domain, cfg.enroll_ttl)
    try:
        if args.cmd == "create-admin":
            if sys.stdin.isatty():
                pw = getpass.getpass("Kata sandi: ")
                if getpass.getpass("Ulangi: ") != pw:
                    print("Kata sandi tidak sama.", file=sys.stderr)
                    return 1
            else:
                pw = sys.stdin.readline().rstrip("\r\n")
            store.create(args.name, pw, args.role)
            print("Admin %s (%s) dibuat." % (args.name, args.role))
            print("Saat pertama masuk, admin mengisi nama dan kata sandi dengan kolom 2FA dikosongkan, lalu mendaftarkan 2FA.")
        elif args.cmd == "list-admins":
            for n, role, en in store.list():
                print("%s\t%s\t2FA=%s" % (n, role, "aktif" if en else "belum"))
        else:
            store.reset_totp(args.name)
            TrustStore(cfg.data_dir, cfg.trust_days).revoke_user(args.name)
            print("2FA %s direset. Rahasia dan kode pemulihan lama tidak berlaku, semua sesinya otomatis berhenti." % args.name)
            print("Admin mendaftar ulang 2FA saat masuk berikutnya (kolom 2FA dikosongkan).")
    except ValueError as ex:
        print(str(ex), file=sys.stderr)
        return 1
    return 0


def _import_employees(cfg, args):
    try:
        if args.file == "-":
            data = sys.stdin.buffer.read(employees_import.MAX_BYTES + 1)
        else:
            with open(args.file, "rb") as f:
                data = f.read(employees_import.MAX_BYTES + 1)
    except OSError as ex:
        print("Berkas tidak dapat dibaca: %s" % ex.strerror, file=sys.stderr)
        return 1
    dms = DmsStore(cfg.dms_dir, cfg.data_dir, cfg.domain, cfg.default_quota_mb)
    accounts = {e for e, _ in dms.list_accounts()}
    store = employees.EmployeeStore(cfg.data_dir)
    cats = employees.load_categories(cfg.data_dir)
    if cats.warning:
        print("PERINGATAN: " + cats.warning, file=sys.stderr)
    try:
        res = employees_import.parse(data, cfg.domain, accounts)
        if res.fatal:
            print(res.fatal, file=sys.stderr)
            return 1
        employees_import.preview(res, store, cats, "cli")
        print("Baris valid: %d, galat: %d, dilewati: %d" % (res.valid, len(res.errors), res.skipped))
        for n, msg in res.errors:
            print("  baris %d: %s" % (n, msg))
        if res.ignored_columns:
            print("Kolom diabaikan: %s" % ", ".join(res.ignored_columns))
        if not args.apply:
            print("Pratinjau saja, tidak ada yang ditulis. Tambahkan --apply untuk menerapkan.")
            return 0
        if res.errors and not args.skip_errors:
            print("Ada galat, tidak ada yang ditulis. Perbaiki berkas atau gunakan --skip-errors.", file=sys.stderr)
            return 1
        applied, _ = employees_import.apply(res, store, cats, "cli", skip_errors=args.skip_errors)
        print("Diterapkan: %d baris." % applied)
    except employees.EmployeeError as ex:
        print(str(ex), file=sys.stderr)
        return 1
    return 0


def _list_retirement(cfg):
    dms = DmsStore(cfg.dms_dir, cfg.data_dir, cfg.domain, cfg.default_quota_mb)
    cats = employees.load_categories(cfg.data_dir)
    try:
        db = employees.EmployeeStore(cfg.data_dir).all()
    except employees.EmployeeError as ex:
        print(str(ex), file=sys.stderr)
        return 1
    today = datetime.date.today()
    rows = []
    for email, _ in dms.list_accounts():
        emp = db.get(email, {})
        st = employees.status(emp, today, cfg, cats)
        rows.append((st["sort"] or datetime.date.max, email, emp.get("nama", ""), st))
    rows.sort(key=lambda r: (r[0], r[1]))
    print("EMAIL\tNAMA\tSTATUS\tPENSIUN\tAKHIR_KONTRAK")
    for _, email, nama, st in rows:
        print("%s\t%s\t%s\t%s\t%s" % (email, nama, ",".join(st["flags"]),
                                       st["pensiun"].isoformat() if st["pensiun"] else "-",
                                       st["kontrak"].isoformat() if st["kontrak"] else "-"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
