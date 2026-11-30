"""dms_store hanya boleh menyentuh lima berkas tetap di ADMIN_DMS_DIR (dan berkas statusnya di data dir)."""
import builtins
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.dms_store import DmsStore  # noqa: E402
from test_core import DOM, TmpCase  # noqa: E402

DMS_FILES = {"postfix-accounts.cf", "dovecot-quotas.cf", "postfix-virtual.cf", "postfix-send-access.cf", "postfix-receive-access.cf"}
DATA_FILES = {".dms.lock", "disabled.json"}


class DmsFilesTest(TmpCase):
    def test_only_five_fixed_files_are_touched(self):
        # Berkas lain di folder DMS (kunci DKIM, konfigurasi) tidak boleh dibuka sama sekali
        os.makedirs(os.path.join(self.dms, "rspamd", "dkim"))
        decoys = [os.path.join(self.dms, "rspamd", "dkim", "rsa-2048-mail-%s.private.txt" % DOM),
                  os.path.join(self.dms, "postfix-main.cf"), os.path.join(self.dms, "dovecot.cf")]
        for d in decoys:
            with open(d, "w") as f:
                f.write("rahasia\n")

        dms, data = os.path.realpath(self.dms), os.path.realpath(self.data)
        touched = []  # (cara, jalur absolut)
        real_open, real_os_open, real_replace = builtins.open, os.open, os.replace
        real_rename, real_mkstemp = os.rename, tempfile.mkstemp

        def rec(how, p):
            if isinstance(p, int):
                return
            touched.append((how, os.path.realpath(os.fspath(p))))

        def f_open(p, *a, **k):
            rec("open", p)
            return real_open(p, *a, **k)

        def f_os_open(p, *a, **k):
            rec("os.open", p)
            return real_os_open(p, *a, **k)

        def f_replace(src, dst, *a, **k):
            rec("replace-src", src)
            rec("replace-dst", dst)
            return real_replace(src, dst, *a, **k)

        def f_rename(src, dst, *a, **k):
            rec("rename-src", src)
            rec("rename-dst", dst)
            return real_rename(src, dst, *a, **k)

        def f_mkstemp(*a, **k):
            fd, path = real_mkstemp(*a, **k)
            rec("mkstemp", path)
            return fd, path

        s = DmsStore(self.dms, self.data, DOM, 1024)
        with mock.patch.object(builtins, "open", f_open), mock.patch.object(os, "open", f_os_open), \
                mock.patch.object(os, "replace", f_replace), mock.patch.object(os, "rename", f_rename), \
                mock.patch.object(tempfile, "mkstemp", f_mkstemp):
            a, b = "budi@" + DOM, "siti@" + DOM
            s.add_account(a, "{SHA512-CRYPT}$6$a$b", 500)
            s.add_account(b, "{SHA512-CRYPT}$6$c$d", 1024)
            s.list_accounts()
            s.has_account(a)
            s.set_password(a, "{SHA512-CRYPT}$6$e$f")
            s.set_disabled(a, True)
            s.set_password(a, "{SHA512-CRYPT}$6$g$h")  # akun nonaktif: hash disimpan di disabled.json
            s.set_disabled(a, False)
            s.set_quota(a, 2048)
            s.quotas()
            s.quota_mb(b)
            s.add_alias("info@" + DOM, [a, "luar@example.com"])
            s.list_aliases()
            s.delete_alias("info@" + DOM)
            s.add_alias("humas@" + DOM, [b])
            s.set_send(b, "hold")
            s.set_receive(b, "suspend")
            s.restrictions()
            s.delete_account(b)
            s.delete_account(a)

        self.assertTrue(touched, "perekam tidak menangkap apa pun")
        for how, p in touched:
            # tempfile.mkstemp memanggil os.open sendiri untuk membuat berkas sementara ".tmp-*"
            if how == "os.open" and os.path.basename(p).startswith(".tmp-") and os.path.dirname(p) in (dms, data):
                continue
            d, name = os.path.dirname(p), os.path.basename(p)
            if p == dms:
                # fsync direktori setelah rename (os.open O_RDONLY pada folder itu sendiri)
                self.assertEqual(how, "os.open", (how, p))
            elif d == dms:
                if how in ("mkstemp", "replace-src", "rename-src"):
                    self.assertTrue(name.startswith(".tmp-"), (how, p))
                else:
                    self.assertIn(name, DMS_FILES, (how, p))
            elif d == data:
                if how in ("mkstemp", "replace-src", "rename-src"):
                    self.assertTrue(name.startswith(".tmp-"), (how, p))
                else:
                    self.assertIn(name, DATA_FILES, (how, p))
            elif p == data:
                self.assertEqual(how, "os.open", (how, p))
            else:
                self.fail("jalur di luar dms/data dir: %s %s" % (how, p))
        # Kelimanya benar-benar dipakai, dan tidak ada yang lain di folder DMS
        used = {os.path.basename(p) for how, p in touched if os.path.dirname(p) == dms and not os.path.basename(p).startswith(".tmp-")}
        self.assertEqual(used, DMS_FILES)
        self.assertFalse(any(p in decoys for _, p in touched))
        # Folder DMS hanya berisi berkas semula (tanpa sisa berkas sementara)
        self.assertEqual(sorted(os.listdir(self.dms)), sorted(DMS_FILES | {"rspamd", "postfix-main.cf", "dovecot.cf"}))
        for d in decoys:
            with open(d) as f:
                self.assertEqual(f.read(), "rahasia\n")


if __name__ == "__main__":
    unittest.main()
