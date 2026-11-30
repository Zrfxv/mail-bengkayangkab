import json
import os
import pickle
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import auth, sha512crypt, validators  # noqa: E402
from app.audit import AuditLog  # noqa: E402
from app.dms_store import DmsStore, StoreError, LOCKED_HASH  # noqa: E402
from app.usage import Usage, read_maildirsize, read_report, report_status  # noqa: E402
from app.config import Config  # noqa: E402
from app.web import Lockout, Sessions  # noqa: E402

try:
    import crypt as _crypt
except ImportError:  # Python 3.13+
    _crypt = None

DOM = "bengkayangkab.go.id"


def rd(path):
    with open(path) as f:
        return f.read()
auth.SCRYPT_N = 2 ** 10  # cepat untuk tes; produksi 2**15


class TmpCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.dms = os.path.join(self.tmp, "dms")
        self.data = os.path.join(self.tmp, "data")
        self.mail = os.path.join(self.tmp, "mail")
        for d in (self.dms, self.data, self.mail):
            os.makedirs(d)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def as_unprivileged(self, fn):
        """Jalankan fn() sebagai pengguna biasa. Root mengabaikan izin berkas,
        jadi saat root, fn dijalankan di proses anak yang turun ke nobody.
        Pengaturan (mkdir, chmod) harus dilakukan di luar fn, sebagai root."""
        if os.geteuid() != 0:
            return fn()
        try:
            import pwd
            pw = pwd.getpwnam("nobody")
        except KeyError:
            self.skipTest("pengguna nobody tidak ada")
        os.chmod(self.tmp, 0o755)  # mkdtemp membuat 0700; nobody perlu melintas
        rfd, wfd = os.pipe()
        pid = os.fork()
        if pid == 0:  # anak
            code = 1
            try:
                os.close(rfd)
                os.setgroups([])
                os.setgid(pw.pw_gid)
                os.setuid(pw.pw_uid)
                if os.geteuid() == 0:
                    raise RuntimeError("gagal turun hak")
                try:
                    out = ("ok", fn())
                except BaseException as e:  # noqa: BLE001
                    out = ("exc", e)
                with os.fdopen(wfd, "wb") as w:
                    pickle.dump(out, w)
                code = 0
            finally:
                os._exit(code)
        os.close(wfd)
        with os.fdopen(rfd, "rb") as r:
            data = r.read()
        _, status = os.waitpid(pid, 0)
        if not data:
            self.fail("proses anak tanpa hasil (status %s)" % status)
        kind, val = pickle.loads(data)
        if kind == "exc":
            raise val
        return val


class Sha512CryptTest(unittest.TestCase):
    def test_drepper_vectors(self):
        self.assertEqual(sha512crypt.sha512_crypt("Hello world!", "saltstring"),
                         "$6$saltstring$svn8UoSVapNtMuq1ukKS4tPQd8iKwSMHWjl/O817G3uBnIFNjnQJuesI68u4OTLiBFdcbYEdFCoEOfaS35inz1")
        self.assertEqual(sha512crypt.sha512_crypt("Hello world!", "saltstringsaltstring", 10000),
                         "$6$rounds=10000$saltstringsaltst$OW1/O6BYHV6BcXZu8QVeXbDWra3Oeqh0sbHbbMCVNSnCM/UrjmM0Dp8vOuZeHBy/YTBmSK6H9qs/y3RnOaw5v.")

    @unittest.skipIf(_crypt is None, "modul crypt tidak ada")
    def test_against_stdlib_crypt(self):
        import warnings
        warnings.simplefilter("ignore")
        for pw in ("a", "Kata-Sandi-Panjang_123!", "äöü", "x" * 100):
            for salt in ("abc", "S4ltS4ltS4ltS4lt"):
                self.assertEqual(sha512crypt.sha512_crypt(pw, salt), _crypt.crypt(pw, "$6$%s$" % salt))

    def test_openssl_equivalence_if_available(self):
        import shutil as sh
        if not sh.which("openssl"):
            self.skipTest("openssl tidak ada")
        import subprocess
        out = subprocess.run(["openssl", "passwd", "-6", "-salt", "abcdefgh", "-stdin"], input=b"Rahasia-123!",
                             capture_output=True, check=True).stdout.decode().strip()
        self.assertEqual(sha512crypt.sha512_crypt("Rahasia-123!", "abcdefgh"), out)

    def test_hash_format(self):
        h = sha512crypt.hash_password("Contoh-Sandi-12")
        self.assertTrue(h.startswith("{SHA512-CRYPT}$6$"))
        self.assertNotEqual(h, sha512crypt.hash_password("Contoh-Sandi-12"))


class ValidatorTest(unittest.TestCase):
    def test_emails(self):
        ok = ["budi@" + DOM, "a@" + DOM, "budi.s-1_x@" + DOM]
        bad = ["budi@lain.com", "Budi@" + DOM, ".budi@" + DOM, "budi.@" + DOM, "a..b@" + DOM, "a@b.c\nroot|x",
               "a@" + DOM + "\n", "a b@" + DOM, "a;rm@" + DOM, "a|b@" + DOM, "a$(id)@" + DOM, "`id`@" + DOM,
               "аdmin@" + DOM, "a@@" + DOM, "@" + DOM, "x" * 70 + "@" + DOM, "a:b@" + DOM]
        for e in ok:
            self.assertTrue(validators.valid_email(e, DOM), e)
        for e in bad:
            self.assertFalse(validators.valid_email(e, DOM), repr(e))

    def test_local_and_targets(self):
        self.assertFalse(validators.valid_local("a@b"))
        self.assertFalse(validators.valid_local("a\n"))
        self.assertTrue(validators.valid_target("x.y+z@gmail.com"))
        self.assertFalse(validators.valid_target("x y@gmail.com"))
        self.assertFalse(validators.valid_target("x@gmail.com,evil@x.io"))


class StoreTest(TmpCase):
    def store(self):
        return DmsStore(self.dms, self.data, DOM, 1024)

    def test_roundtrip_preserves_unknown_lines(self):
        p = os.path.join(self.dms, "postfix-accounts.cf")
        with open(p, "w") as f:
            f.write("# komentar\nlama@%s|{SHA512-CRYPT}$6$x$y\nbaris-aneh\n" % DOM)
        s = self.store()
        s.add_account("baru@" + DOM, "{SHA512-CRYPT}$6$a$b", 500)
        txt = open(p).read()
        self.assertIn("# komentar\n", txt)
        self.assertIn("baris-aneh\n", txt)
        self.assertIn("baru@%s|{SHA512-CRYPT}$6$a$b\n" % DOM, txt)
        self.assertEqual(oct(os.stat(p).st_mode & 0o777), "0o644")
        self.assertEqual(open(os.path.join(self.dms, "dovecot-quotas.cf")).read(), "baru@%s:500M\n" % DOM)
        self.assertEqual([a for a, _ in s.list_accounts()], ["baru@" + DOM, "lama@" + DOM])
        self.assertEqual([f for f in os.listdir(self.dms) if f.startswith(".tmp-")], [])

    def test_duplicate_and_domain(self):
        s = self.store()
        s.add_account("a@" + DOM, "{SHA512-CRYPT}h", 100)
        with self.assertRaises(StoreError):
            s.add_account("a@" + DOM, "{SHA512-CRYPT}h", 100)
        with self.assertRaises(StoreError):
            s.add_account("a@lain.com", "{SHA512-CRYPT}h", 100)
        with self.assertRaises(StoreError):
            s.add_account("a@b.c\nroot|x", "{SHA512-CRYPT}h", 100)

    def test_quota_format_and_parse(self):
        s = self.store()
        s.add_account("a@" + DOM, "{SHA512-CRYPT}h", 100)
        s.set_quota("a@" + DOM, 2048)
        self.assertEqual(open(s.quotas_path).read(), "a@%s:2048M\n" % DOM)
        self.assertEqual(s.quota_mb("a@" + DOM), 2048)
        self.assertEqual(s.quota_mb("none@" + DOM), 1024)
        with open(s.quotas_path, "w") as f:
            f.write("a@%s:2G\nb@%s:512M\n" % (DOM, DOM))
        self.assertEqual(s.quotas(), {"a@" + DOM: 2048, "b@" + DOM: 512})

    def test_disable_enable_and_password(self):
        s = self.store()
        s.add_account("a@" + DOM, "{SHA512-CRYPT}orig", 100)
        s.set_disabled("a@" + DOM, True)
        self.assertIn(LOCKED_HASH, open(s.accounts_path).read())
        self.assertEqual(oct(os.stat(s.disabled_path).st_mode & 0o777), "0o600")
        s.set_password("a@" + DOM, "{SHA512-CRYPT}baru")
        self.assertIn(LOCKED_HASH, open(s.accounts_path).read())
        s.set_disabled("a@" + DOM, False)
        self.assertEqual(open(s.accounts_path).read(), "a@%s|{SHA512-CRYPT}baru\n" % DOM)

    def test_delete_cleans_aliases_quota(self):
        s = self.store()
        s.add_account("a@" + DOM, "{SHA512-CRYPT}h", 100)
        s.add_account("b@" + DOM, "{SHA512-CRYPT}h", 100)
        s.add_alias("info@" + DOM, ["a@" + DOM, "b@" + DOM])
        s.add_alias("solo@" + DOM, ["a@" + DOM])
        s.delete_account("a@" + DOM)
        self.assertEqual(s.list_aliases(), [("info@" + DOM, ["b@" + DOM])])
        self.assertNotIn("a@", open(s.quotas_path).read())
        self.assertEqual([a for a, _ in s.list_accounts()], ["b@" + DOM])

    def test_alias_validation(self):
        s = self.store()
        with self.assertRaises(StoreError):
            s.add_alias("x@" + DOM, ["bad target"])
        s.add_alias("x@" + DOM, ["y@gmail.com"])
        with self.assertRaises(StoreError):
            s.add_alias("x@" + DOM, ["y@gmail.com"])
        s.delete_alias("x@" + DOM)
        with self.assertRaises(StoreError):
            s.delete_alias("x@" + DOM)

    def test_concurrent_writes(self):
        s = self.store()
        errors = []

        def work(i):
            try:
                for j in range(5):
                    s.add_account("u%d-%d@%s" % (i, j, DOM), "{SHA512-CRYPT}h", 100)
            except Exception as ex:  # pragma: no cover
                errors.append(ex)
        ts = [threading.Thread(target=work, args=(i,)) for i in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errors, [])
        self.assertEqual(len(s.list_accounts()), 40)
        self.assertEqual(len(s.quotas()), 40)
        # dua instans (meniru dua proses) memakai kunci berkas yang sama
        s2 = self.store()
        s2.add_account("z@" + DOM, "{SHA512-CRYPT}h", 100)
        self.assertEqual(len(self.store().list_accounts()), 41)


class PasswordPolicyTest(unittest.TestCase):
    def test_policy(self):
        self.assertIsNotNone(auth.check_password("Pendek1!"))
        self.assertIsNotNone(auth.check_password("hanyahurufkecilpanjang"))
        self.assertIsNotNone(auth.check_password("Budisantoso-123", "budisantoso@x"))
        self.assertIsNotNone(auth.check_password("Password123456!"))
        self.assertIsNone(auth.check_password("Kuda-Biru-Lari-77"))

    def test_generated_passes(self):
        for _ in range(20):
            pw = auth.generate_password()
            self.assertEqual(len(pw), 16)
            self.assertIsNone(auth.check_password(pw))


class TotpTest(unittest.TestCase):
    SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # "12345678901234567890"

    def test_rfc6238_vectors(self):
        for t, code in ((59, "94287082"), (1111111109, "07081804"), (1111111111, "14050471"),
                        (1234567890, "89005924"), (2000000000, "69279037"), (20000000000, "65353130")):
            self.assertEqual(auth.totp_now(self.SECRET, t, 8), code)

    def test_window_and_replay(self):
        t = 1000000
        code = auth.totp_now(self.SECRET, t)
        step = auth.verify_totp(self.SECRET, code, 0, t)
        self.assertEqual(step, t // 30)
        self.assertIsNone(auth.verify_totp(self.SECRET, code, step, t))      # ulang ditolak
        self.assertEqual(auth.verify_totp(self.SECRET, code, 0, t + 30), t // 30)  # +-1 langkah
        self.assertIsNone(auth.verify_totp(self.SECRET, code, 0, t + 90))
        self.assertIsNone(auth.verify_totp(self.SECRET, "abcdef", 0, t))


class AdminStoreTest(TmpCase):
    def test_login_flow(self):
        a = auth.AdminStore(self.data)
        a.create("budi", "Kuda-Biru-Lari-77", "superadmin")
        self.assertEqual(oct(os.stat(a.path).st_mode & 0o777), "0o600")
        self.assertIsNone(a.authenticate("budi", "salah", ""))
        self.assertIsNone(a.authenticate("tidakada", "Kuda-Biru-Lari-77", ""))
        self.assertEqual(a.authenticate("budi", "Kuda-Biru-Lari-77", ""), ("enroll", "superadmin"))
        secret = a.get("budi")["totp"]
        self.assertFalse(a.confirm_enroll("budi", "000000"))
        code = auth.totp_now(secret)
        self.assertTrue(a.confirm_enroll("budi", code))
        self.assertIsNone(a.authenticate("budi", "Kuda-Biru-Lari-77", code))   # replay
        self.assertIsNone(a.authenticate("budi", "Kuda-Biru-Lari-77", ""))
        a.reset_totp("budi")
        self.assertEqual(a.authenticate("budi", "Kuda-Biru-Lari-77", ""), ("enroll", "superadmin"))   # tanpa token

    def test_create_rejects_weak_and_bad(self):
        a = auth.AdminStore(self.data)
        with self.assertRaises(ValueError):
            a.create("budi", "lemah")
        with self.assertRaises(ValueError):
            a.create("Bu di", "Kuda-Biru-Lari-77")
        with self.assertRaises(ValueError):
            a.create("budi", "Kuda-Biru-Lari-77", "root")

    def test_change_password(self):
        a = auth.AdminStore(self.data)
        a.create("budi", "Kuda-Biru-Lari-77")
        with self.assertRaises(ValueError):
            a.change_password("budi", "salah", "Kuda-Biru-Lari-88")
        a.change_password("budi", "Kuda-Biru-Lari-77", "Kuda-Biru-Lari-88")
        self.assertTrue(a.verify_password("budi", "Kuda-Biru-Lari-88"))
        self.assertFalse(a.verify_password("budi", "Kuda-Biru-Lari-77"))
        with self.assertRaises(ValueError):   # sama dengan yang lama
            a.change_password("budi", "Kuda-Biru-Lari-88", "Kuda-Biru-Lari-88")

    def test_scrypt_params_stored(self):
        h = auth.hash_admin_password("Kuda-Biru-Lari-77")
        self.assertTrue(h.startswith("scrypt$"))
        self.assertTrue(auth.verify_admin_password("Kuda-Biru-Lari-77", h))
        self.assertFalse(auth.verify_admin_password("lain", h))
        self.assertFalse(auth.verify_admin_password("x", "rusak"))


class LockoutSessionTest(unittest.TestCase):
    def test_lockout(self):
        now = [0.0]
        lk = Lockout(lambda: now[0])
        for _ in range(4):
            lk.fail("k")
        self.assertEqual(lk.remaining("k"), 0)
        lk.fail("k")
        self.assertEqual(lk.remaining("k"), 30)
        now[0] = 31
        self.assertEqual(lk.remaining("k"), 0)
        lk.fail("k")
        self.assertEqual(lk.remaining("k"), 60)   # eksponensial
        lk.success("k")
        self.assertEqual(lk.remaining("k"), 0)

    def test_session_expiry(self):
        now = [0.0]
        s = Sessions(900, 28800, lambda: now[0])
        a = s.create("u", "helpdesk")
        now[0] = 800
        self.assertIsNotNone(s.get(a.sid))      # menyegarkan idle
        now[0] = 1600
        self.assertIsNotNone(s.get(a.sid))
        now[0] = 1600 + 901
        self.assertIsNone(s.get(a.sid))
        b = s.create("u", "helpdesk")
        for i in range(1, 40):                  # aktif terus, tetap kedaluwarsa absolut
            now[0] += 800
            if s.get(b.sid) is None:
                break
        self.assertIsNone(s.get(b.sid))
        c = s.create("u2", "helpdesk")
        s.destroy_user("u2")
        self.assertIsNone(s.get(c.sid))


class UsageTest(TmpCase):
    def test_maildirsize(self):
        d = os.path.join(self.mail, DOM, "budi")
        os.makedirs(d)
        with open(os.path.join(d, "maildirsize"), "w") as f:
            f.write("1073741824S\n1000 3\n2000 2\n-500 -1\n")
        self.assertEqual(read_maildirsize(os.path.join(d, "maildirsize")), 2500)
        u = Usage(self.mail, DOM)
        self.assertEqual(u.user_bytes("budi"), 2500)

    def test_fallback_walk_and_missing(self):
        d = os.path.join(self.mail, DOM, "ani", "cur")
        os.makedirs(d)
        with open(os.path.join(d, "m1"), "wb") as f:
            f.write(b"x" * 1234)
        u = Usage(self.mail, DOM)
        self.assertEqual(u.user_bytes("ani"), 1234)
        self.assertEqual(u.user_bytes("belum"), 0)

    def test_unreadable_is_unknown_not_zero(self):
        d = os.path.join(self.mail, DOM, "kunci", "cur")
        os.makedirs(d)
        with open(os.path.join(d, "m1"), "wb") as f:
            f.write(b"x" * 10)
        os.chmod(os.path.join(self.mail, DOM, "kunci"), 0)
        try:
            self.assertIsNone(self.as_unprivileged(lambda: Usage(self.mail, DOM).user_bytes("kunci")))
            os.chmod(os.path.join(self.mail, DOM, "kunci"), 0o311)  # bisa dilewati, tidak bisa dibaca
            self.assertIsNone(self.as_unprivileged(lambda: Usage(self.mail, DOM).user_bytes("kunci")))
        finally:
            os.chmod(os.path.join(self.mail, DOM, "kunci"), 0o700)
        os.chmod(os.path.join(self.mail, DOM), 0)
        try:
            self.assertIsNone(self.as_unprivileged(lambda: Usage(self.mail, DOM).user_bytes("kunci")))
        finally:
            os.chmod(os.path.join(self.mail, DOM), 0o700)

    def test_report_file(self):
        rep = os.path.join(self.mail, "usage-report.tsv")
        with open(rep, "w") as f:
            f.write("%s/dewi\t4096\nrusak\nx/y\tabc\n" % DOM)
        self.assertEqual(read_report(rep), {DOM + "/dewi": 4096})
        self.assertEqual(Usage(self.mail, DOM).user_bytes("dewi"), 4096)
        old = time.time() - 7 * 3600
        os.utime(rep, (old, old))
        self.assertEqual(read_report(rep, max_age=6 * 3600), {})
        self.assertEqual(read_report(rep), {DOM + "/dewi": 4096})  # tanpa batas umur, angka usang tetap terbaca
        self.assertEqual(read_report(os.path.join(self.mail, "tidak-ada")), {})

    def test_report_header_and_status(self):
        rep = os.path.join(self.mail, "laporan.tsv")
        self.assertEqual(report_status(rep), ("missing", None))
        with open(rep, "w") as f:
            f.write("#generated\t1796015479\n%s/a\t10\n%s/b\t0\n" % (DOM, DOM))
        self.assertEqual(read_report(rep), {DOM + "/a": 10, DOM + "/b": 0})  # baris #generated bukan akun
        state, age = report_status(rep)
        self.assertEqual(state, "ok")
        self.assertLess(age, 5)
        old = time.time() - 31 * 60
        os.utime(rep, (old, old))
        state, age = report_status(rep)
        self.assertEqual(state, "stale")
        self.assertGreaterEqual(age, 31 * 60)
        self.assertEqual(Usage(self.mail, DOM, report=rep).report_state()[0], "stale")

    def test_fresh_report_missing_key_is_zero_stale_falls_back(self):
        rep = os.path.join(self.mail, "laporan.tsv")
        with open(rep, "w") as f:
            f.write("#generated\t1\n%s/a\t10\n" % DOM)
        u = Usage(self.mail, DOM, report=rep)
        self.assertEqual(u.user_bytes("a"), 10)
        self.assertEqual(u.user_bytes("baru"), 0)  # laporan segar tanpa akun ini
        d = os.path.join(self.mail, DOM, "b", "cur")
        os.makedirs(d)
        with open(os.path.join(d, "m"), "wb") as f:
            f.write(b"x" * 7)
        old = time.time() - 3600
        os.utime(rep, (old, old))
        self.assertEqual(Usage(self.mail, DOM, report=rep).user_bytes("b"), 7)  # laporan macet: pindai langsung
        os.remove(rep)
        self.assertEqual(Usage(self.mail, DOM, report=rep).user_bytes("b"), 7)

    def test_missing_report_and_unreadable_mail_is_unknown(self):
        d = os.path.join(self.mail, DOM, "kunci")
        os.makedirs(d)
        os.chmod(os.path.join(self.mail, DOM), 0)
        try:
            def check():
                u = Usage(self.mail, DOM, report=os.path.join(self.mail, "tidak-ada.tsv"))
                return u.user_bytes("kunci"), u.report_state()[0]
            got, state = self.as_unprivileged(check)
            self.assertIsNone(got)
            self.assertEqual(state, "missing")
        finally:
            os.chmod(os.path.join(self.mail, DOM), 0o700)

    def test_background_does_not_block(self):
        d = os.path.join(self.mail, DOM, "rani", "cur")
        os.makedirs(d)
        with open(os.path.join(d, "m1"), "wb") as f:
            f.write(b"x" * 77)
        u = Usage(self.mail, DOM, background=True)
        first = u.user_bytes("rani")
        self.assertIn(first, (None, 77))
        for _ in range(100):
            if u.user_bytes("rani") == 77:
                break
            time.sleep(0.05)
        self.assertEqual(u.user_bytes("rani"), 77)

    def test_disk(self):
        total, used, free = Usage(self.mail, DOM).disk()
        self.assertGreater(total, 0)
        self.assertLessEqual(used, total)
        self.assertLessEqual(free, total)
        self.assertIsNone(Usage(os.path.join(self.mail, "nope"), DOM).disk())


class AuditTest(TmpCase):
    def test_append_and_perm(self):
        a = AuditLog(self.data)
        a.log("budi", "superadmin", "1.2.3.4", "login", "", "ok")
        a.log("budi", "superadmin", "1.2.3.4", "reset_password", "x@" + DOM)
        self.assertEqual(oct(os.stat(a.path).st_mode & 0o777), "0o600")
        t = a.tail()
        self.assertEqual([x["action"] for x in t], ["reset_password", "login"])


class HardeningPolicyTest(unittest.TestCase):
    def test_new_rules(self):
        self.assertIn("nama pengguna", auth.check_password("Budi.santoso-9!", "budi.santoso@x"))
        self.assertIn("domain", auth.check_password("Zebra-Mawar-91-bengkayangkab", "x", DOM))
        self.assertIn("domain", auth.check_password("Zebra-Mawar-91-bengkayangkab.go.id", "x", DOM))
        for weak in ("Aaaaaa-Bbbbbb-1111", "Abcd1234Abcd1234", "Ab1!Ab1!Ab1!Ab1!", "Qwerty-Kuat-12345", "Xk-Abcde-9-Mn-Zq"):
            self.assertIn("sederhana", auth.check_password(weak) or "", weak)
        self.assertIsNotNone(auth.check_password("P@ssw0rd-Kuat-91x"))   # leetspeak
        self.assertIsNone(auth.check_password("Kuda-Biru-Lari-77", "budi", DOM))

    def test_admin_create_uses_domain(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        with self.assertRaises(ValueError):
            auth.AdminStore(d, DOM).create("budi", "Zebra-Mawar-91-bengkayangkab")


class EnrollTokenTest(TmpCase):
    PW = "Kuda-Biru-Lari-77"

    def store(self):
        a = auth.AdminStore(self.data)
        a.create("budi", self.PW, "superadmin")
        return a

    def test_wrong_password_never_starts_enrol(self):
        a = self.store()
        before = a.get("budi")["totp"]
        self.assertIsNone(a.authenticate("budi", "salah-salah-1A!", ""))
        self.assertIsNone(a.authenticate("tidakada", self.PW, ""))
        self.assertEqual(a.get("budi")["totp"], before)
        self.assertFalse(a.enroll_pending("budi"))

    def test_enrol_start_rotates_secret_and_expires(self):
        a = auth.AdminStore(self.data, enroll_ttl=900)
        a.create("budi", self.PW, "superadmin")
        old = a.get("budi")["totp"]
        self.assertEqual(a.authenticate("budi", self.PW, ""), ("enroll", "superadmin"))
        self.assertNotEqual(a.get("budi")["totp"], old)
        self.assertTrue(a.enroll_pending("budi"))
        d = a._load()
        d["budi"]["enroll_exp"] = int(time.time()) - 1       # kedaluwarsa
        a._save(d)
        self.assertFalse(a.enroll_pending("budi"))
        self.assertIsNone(a.confirm_enroll("budi", auth.totp_now(a.get("budi")["totp"])))
        self.assertEqual(a.authenticate("budi", self.PW, ""), ("enroll", "superadmin"))   # login ulang memulai lagi
        self.assertTrue(a.confirm_enroll("budi", auth.totp_now(a.get("budi")["totp"])))
        self.assertNotIn("enroll_exp", a.get("budi"))

    def test_no_enrol_restart_for_enrolled(self):
        a, _ = self.enrolled()
        self.assertIsNone(a.start_enroll("budi"))
        self.assertIsNone(a.authenticate("budi", self.PW, ""))      # kode kosong tidak cukup

    def test_old_enroll_token_record_migrates(self):
        a = self.store()
        d = a._load()
        d["budi"]["enroll_token"] = {"hash": "x" * 64, "exp": int(time.time()) + 100}
        a._save(d)
        self.assertNotIn("enroll_token", a.get("budi"))
        self.assertEqual(a.authenticate("budi", self.PW, ""), ("enroll", "superadmin"))
        self.assertNotIn("enroll_token", rd(a.path))

    def test_reset_totp_needs_no_token(self):
        a, _ = self.enrolled()
        a.reset_totp("budi")
        self.assertEqual(a.authenticate("budi", self.PW, ""), ("enroll", "superadmin"))
        self.assertFalse(hasattr(a, "create_enroll_token"))

    def test_corrupt_and_odd_admins_json(self):
        a = self.store()
        with open(a.path, "w") as f:
            f.write("{bukan json")
        self.assertEqual(a.list(), [])
        self.assertIsNone(a.authenticate("budi", self.PW, ""))
        self.assertTrue([n for n in os.listdir(self.data) if n.startswith("admins.json.rusak-")])
        for raw in ("[1,2]", "null", '"x"'):
            with open(a.path, "w") as f:
                f.write(raw)
            self.assertEqual(a.list(), [])

    def test_old_format_records_are_normalized(self):
        a = auth.AdminStore(self.data)
        pw = auth.hash_admin_password(self.PW)
        with open(a.path, "w") as f:
            json.dump({"lama": {"pw": pw}, "rusak": "bukan dict", "tanpapw": {"role": "superadmin"},
                       "aneh": {"pw": pw, "role": "dewa", "enrolled": True, "recovery": "x", "last_step": "1"}}, f)
        self.assertEqual(a.list(), [("aneh", "helpdesk", True), ("lama", "helpdesk", False)])
        self.assertIsNone(a.authenticate("aneh", self.PW, "123456"))   # terdaftar tanpa TOTP: tidak turun ke pendaftaran
        a.create("baru", "Zx9-quartz-meadow-47")                      # menyimpan ulang berkas
        self.assertTrue([n for n in os.listdir(self.data) if n.startswith("admins.json.rusak-")])
        self.assertEqual(a.authenticate("lama", self.PW, ""), ("enroll", "helpdesk"))

    def test_enroll_secret_reused_while_window_open(self):
        a = self.store()
        a.authenticate("budi", self.PW, "")
        s1 = a.get("budi")["totp"]
        self.assertEqual(a.authenticate("budi", self.PW, ""), ("enroll", a.get("budi")["role"]))
        self.assertEqual(a.get("budi")["totp"], s1)
        d = json.load(open(a.path)); d["budi"]["enroll_exp"] = int(time.time()) - 1
        json.dump(d, open(a.path, "w"))
        a.authenticate("budi", self.PW, "")
        self.assertNotEqual(a.get("budi")["totp"], s1)

    def test_unreadable_admins_json_raises_instead_of_empty(self):
        a = self.store()
        os.chmod(a.path, 0)
        self.addCleanup(os.chmod, a.path, 0o600)
        with self.assertRaises(PermissionError):
            self.as_unprivileged(a.list)

    def enrolled(self):
        a = self.store()
        a.authenticate("budi", self.PW, "")
        codes = a.confirm_enroll("budi", auth.totp_now(a.get("budi")["totp"]))
        return a, codes

    def test_recovery_codes(self):
        a, codes = self.enrolled()
        self.assertEqual(len(codes), 10)
        raw = rd(a.path)
        for c in codes:
            self.assertNotIn(c, raw)                                  # di-hash
        self.assertEqual(a.authenticate("budi", self.PW, codes[0]), ("recovery", "superadmin"))
        self.assertIsNone(a.authenticate("budi", self.PW, codes[0]))  # sekali pakai
        self.assertEqual(a.recovery_left("budi"), 9)
        self.assertIsNone(a.authenticate("budi", "salah-salah-1A!", codes[1]))
        new = a.regenerate_recovery("budi")
        self.assertIsNone(a.authenticate("budi", self.PW, codes[1]))  # kode lama tidak berlaku
        self.assertEqual(a.authenticate("budi", self.PW, new[0].lower()), ("recovery", "superadmin"))
        a.reset_totp("budi")
        self.assertEqual(a.recovery_left("budi"), 0)


class PersistentLockoutTest(TmpCase):
    def test_backoff_persists_and_decays(self):
        path = os.path.join(self.data, "lk.json")
        now = [1000.0]
        lk = Lockout(lambda: now[0], path)
        for _ in range(4):
            self.assertEqual(lk.fail("u:budi"), 0)
        self.assertEqual(lk.fail("u:budi"), 30)
        self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")
        self.assertNotIn("budi", rd(path))                   # kunci di-hash
        lk2 = Lockout(lambda: now[0], path)                           # mulai ulang kontainer
        self.assertEqual(lk2.remaining("u:budi"), 30)
        now[0] += 31
        self.assertEqual(lk2.fail("u:budi"), 60)
        now[0] += 61
        self.assertEqual(lk2.fail("u:budi"), 120)
        now[0] += Lockout.DECAY + 1                                   # lama tidak gagal: hitungan dilupakan
        self.assertEqual(lk2.fail("u:budi"), 0)
        lk2.success("u:budi")
        self.assertEqual(Lockout(lambda: now[0], path).count("u:budi"), 0)

    def test_cap_and_max_wait(self):
        now = [0.0]
        lk = Lockout(lambda: now[0], os.path.join(self.data, "lk.json"))
        lk.MAX_ENTRIES = 10
        for i in range(30):
            lk.fail("k%d" % i)
        self.assertLessEqual(len(lk._d), 11)
        for _ in range(40):
            w = lk.fail("x")
        self.assertEqual(w, 900)


class LockoutHardeningTest(TmpCase):
    def test_active_locks_survive_flood(self):
        now = [1000.0]
        lk = Lockout(lambda: now[0], os.path.join(self.data, "lk.json"))
        lk.MAX_ENTRIES = 50
        for _ in range(6):
            lk.fail("u:target")
        self.assertGreater(lk.remaining("u:target"), 0)
        for i in range(500):
            lk.fail("u:rand%d" % i)
        self.assertGreater(lk.remaining("u:target"), 0)
        self.assertLessEqual(len(lk._d), lk.MAX_ENTRIES * 2 + 1)

    def test_plain_failures_are_debounced_but_locks_saved(self):
        path = os.path.join(self.data, "lk.json")
        now = [1000.0]
        lk = Lockout(lambda: now[0], path)
        lk.fail("u:a")
        mtime_data = rd(path)
        lk.fail("u:b")                      # dalam jendela SAVE_EVERY: belum ditulis
        self.assertEqual(rd(path), mtime_data)
        for _ in range(5):
            lk.fail("u:c")                  # kunci berlaku: ditulis segera
        self.assertGreater(Lockout(lambda: now[0], path).remaining("u:c"), 0)


class AuditPruneTest(TmpCase):
    def put(self, a, path, days_ago, action):
        ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - days_ago * 86400))
        with open(path, "a") as f:
            f.write('{"ts": "%s", "admin": "x", "role": "", "ip": "1.2.3.4", "action": "%s", "target": "", "result": "ok"}\n' % (ts, action))

    def test_prune_old_entries_and_rotated_files(self):
        a = AuditLog(self.data, retention_days=365)
        self.put(a, a.path, 400, "lama")
        self.put(a, a.path, 364, "baru")
        self.put(a, a.path + ".1", 500, "lama1")
        self.put(a, a.path + ".2", 10, "baru2")
        with open(a.path, "a") as f:
            f.write("baris rusak\n")
        self.assertEqual(a.prune(), 2)
        acts = [x["action"] for x in a.tail()]
        self.assertEqual(acts, ["baru"])
        self.assertIn("baris rusak", rd(a.path))              # baris tak terbaca tidak dibuang
        self.assertFalse(os.path.exists(a.path + ".1"))                # berkas rotasi kosong dihapus
        self.assertTrue(os.path.exists(a.path + ".2"))
        self.assertEqual(oct(os.stat(a.path).st_mode & 0o777), "0o600")
        self.assertEqual(a.prune(), 0)                                 # idempoten
        self.assertEqual([f for f in os.listdir(self.data) if f.startswith(".tmp-")], [])

    def test_retention_zero_disables_and_custom_days(self):
        a = AuditLog(self.data, retention_days=0)
        self.put(a, a.path, 4000, "kuno")
        self.assertEqual(a.prune(), 0)
        a.retention_days = 30
        self.put(a, a.path, 31, "lewat")
        self.assertEqual(a.prune(), 2)

    def test_concurrent_writes_survive_prune(self):
        a = AuditLog(self.data, retention_days=365)
        self.put(a, a.path, 400, "lama")
        stop = threading.Event()
        written = []

        def writer():
            i = 0
            while not stop.is_set():
                a.log("w", "", "1.1.1.1", "tulis", str(i))
                written.append(i)
                i += 1
        t = threading.Thread(target=writer)
        t.start()
        for _ in range(20):
            a.prune()
        stop.set()
        t.join()
        a.prune()
        lines = [x for x in rd(a.path).splitlines() if x]
        self.assertEqual(len(lines), len(written))

    def test_default_quota_is_50_mb(self):
        self.assertEqual(Config().default_quota_mb, 50)
        self.assertEqual(Config.from_env({}).default_quota_mb, 50)
        self.assertEqual(Config.from_env({"DEFAULT_QUOTA_MB": "200"}).default_quota_mb, 200)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.assertEqual(DmsStore(tmp, tmp, DOM).default_quota_mb, 50)

    def test_default_retention_and_env(self):
        self.assertEqual(Config().audit_retention_days, 365)
        self.assertEqual(Config.from_env({}).audit_retention_days, 365)
        self.assertEqual(Config.from_env({}).trust_days, 30)
        self.assertEqual(Config.from_env({"ADMIN_TRUST_DAYS": "0"}).trust_days, 0)
        self.assertEqual(Config.from_env({"ADMIN_TRUST_DAYS": "7"}).trust_days, 7)
        self.assertEqual(Config.from_env({"ADMIN_TRUST_DAYS": "x"}).trust_days, 30)
        self.assertEqual(Config.from_env({"AUDIT_RETENTION_DAYS": "90"}).audit_retention_days, 90)
        self.assertEqual(Config.from_env({"AUDIT_RETENTION_DAYS": "abc"}).audit_retention_days, 365)
        self.assertEqual(Config.from_env({"AUDIT_RETENTION_DAYS": "-4"}).audit_retention_days, 365)

    def test_session_env(self):
        c = Config.from_env({})
        self.assertEqual((c.idle_timeout, c.absolute_timeout), (20 * 60, 8 * 3600))
        c = Config.from_env({"ADMIN_SESSION_IDLE_MIN": "5", "ADMIN_SESSION_MAX_HOURS": "2", "ADMIN_ENROLL_MINUTES": "60"})
        self.assertEqual((c.idle_timeout, c.absolute_timeout, c.enroll_ttl), (300, 7200, 3600))
        self.assertEqual(Config.from_env({"ADMIN_SESSION_IDLE_MIN": "0"}).idle_timeout, 1200)


if __name__ == "__main__":
    unittest.main()


class Hardening10Test(TmpCase):
    def test_audit_write_failure_does_not_raise(self):
        import io
        from contextlib import redirect_stderr
        a = AuditLog(self.data)
        a.log("budi", "superadmin", "1.2.3.4", "login")
        err = io.StringIO()
        with mock.patch("app.audit.os.open", side_effect=OSError(28, "No space left")), redirect_stderr(err):
            a.log("budi", "superadmin", "1.2.3.4", "delete_account", "x@" + DOM)
        self.assertIn("delete_account", err.getvalue())
        self.assertNotIn("password", err.getvalue())
        self.assertEqual(len(a.tail()), 1)

    def test_store_rejects_injected_hash(self):
        st = DmsStore(self.dms, self.data, DOM)
        evil = "{SHA512-CRYPT}$6$abc$" + "A" * 86 + "\nroot@" + DOM + "|{SHA512-CRYPT}x"
        for bad in (evil, "x|y", "", None, "{SHA512-CRYPT}ab cd", "{SHA512-CRYPT}"):
            with self.assertRaises(StoreError):
                st.add_account("a@" + DOM, bad, 50)
        st.add_account("a@" + DOM, sha512crypt.hash_password("Kuda-Biru-Lari-77"), 50)
        with self.assertRaises(StoreError):
            st.set_password("a@" + DOM, evil)
        self.assertEqual([e for e, _ in st.list_accounts()], ["a@" + DOM])

    def test_server_limits_concurrent_connections(self):
        import socket
        import threading
        from app.web import LimitedServer
        from http.server import BaseHTTPRequestHandler

        class H(BaseHTTPRequestHandler):
            timeout = 5
            def do_GET(self):
                self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
        LimitedServer.max_connections = 2
        self.addCleanup(setattr, LimitedServer, "max_connections", 40)
        srv = LimitedServer(("127.0.0.1", 0), H)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        port = srv.server_address[1]
        hold = [socket.create_connection(("127.0.0.1", port)) for _ in range(2)]   # dua sambungan diam menahan slot
        for h in hold:
            self.addCleanup(h.close)
        import time
        time.sleep(0.3)
        c = socket.create_connection(("127.0.0.1", port))
        self.addCleanup(c.close)
        c.settimeout(3)
        c.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        self.assertEqual(c.recv(100), b"")   # ditutup tanpa jawaban
        hold[0].close()
        time.sleep(0.5)                       # slot kembali setelah klien pertama putus
        c2 = socket.create_connection(("127.0.0.1", port))
        self.addCleanup(c2.close)
        c2.settimeout(3)
        c2.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        self.assertTrue(c2.recv(100).startswith(b"HTTP/1.0 200"))
