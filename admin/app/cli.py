"""CLI bootstrap: python -m app.cli create-admin <nama> [--role superadmin] | reset-2fa <nama> (alias reset-admin-totp) | list-admins.
Kata sandi dibaca lewat getpass atau stdin, tidak pernah dari argumen."""
import argparse
import getpass
import sys

from . import auth
from .config import Config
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
    args = ap.parse_args(argv)
    cfg = Config.from_env()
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


if __name__ == "__main__":
    sys.exit(main())
