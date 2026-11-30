"""CLI bootstrap: python -m app.cli create-admin <nama> [--role superadmin] | reset-admin-totp <nama> | list-admins.
Kata sandi dibaca lewat getpass atau stdin, tidak pernah dari argumen."""
import argparse
import getpass
import sys

from . import auth
from .config import Config


def main(argv=None):
    ap = argparse.ArgumentParser(prog="app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-admin")
    c.add_argument("name")
    c.add_argument("--role", choices=auth.ROLES, default="helpdesk")
    sub.add_parser("list-admins")
    r = sub.add_parser("reset-admin-totp")
    r.add_argument("name")
    args = ap.parse_args(argv)
    store = auth.AdminStore(Config.from_env().data_dir)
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
            print("Admin %s (%s) dibuat. Saat login pertama, daftarkan 2FA." % (args.name, args.role))
        elif args.cmd == "list-admins":
            for n, role, en in store.list():
                print("%s\t%s\t2FA=%s" % (n, role, "aktif" if en else "belum"))
        else:
            store.reset_totp(args.name)
            print("2FA %s direset." % args.name)
    except ValueError as ex:
        print(str(ex), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
