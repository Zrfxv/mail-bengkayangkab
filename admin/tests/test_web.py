import http.client
import os
import time
import re
import shutil
import sys
import tempfile
import threading
import unittest
from urllib.parse import urlencode

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import auth, views  # noqa: E402
from app.config import Config  # noqa: E402
from app.web import App, make_handler  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402

auth.SCRYPT_N = 2 ** 10
DOM = "bengkayangkab.go.id"
SUPER_PW = "Kuda-Biru-Lari-77"
HELP_PW = "Burung-Hijau-Terbang-55"


class Client:
    def __init__(self, port):
        self.port = port
        self.cookie = ""
        self.csrf = ""

    def req(self, method, path, form=None, headers=None, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Cookie": self.cookie} if self.cookie else {}
        h.update(headers or {})
        body = None
        if form is not None:
            body = urlencode(form)
            h["Content-Type"] = "application/x-www-form-urlencoded"
        if raw is not None:
            body = raw
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read().decode("utf-8", "replace")
        for k, v in r.getheaders():
            if k.lower() == "set-cookie":
                pair = v.split(";")[0]
                self.cookie = "" if pair.endswith("=") else pair
        m = re.search(r'name="csrf" value="([^"]+)"', data)
        if m:
            self.csrf = m.group(1)
        c.close()
        return r.status, dict((k.lower(), v) for k, v in r.getheaders()), data

    def post(self, path, **form):
        form.setdefault("csrf", self.csrf)
        return self.req("POST", path, form)

    def follow(self, resp):
        st, h, _ = resp
        assert st == 303, st
        return self.req("GET", h["location"])


class WebTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cfg = Config(dms_dir=os.path.join(self.tmp, "dms"), mail_dir=os.path.join(self.tmp, "mail"),
                          data_dir=os.path.join(self.tmp, "data"), domain=DOM, bind="127.0.0.1", port=0,
                          mail_log=os.path.join(self.tmp, "mail.log"))
        for d in (self.cfg.dms_dir, self.cfg.mail_dir, self.cfg.data_dir):
            os.makedirs(d)
        self.app = App(self.cfg)
        self.app.admins.create("budi", SUPER_PW, "superadmin")
        self.app.admins.create("sari", HELP_PW, "helpdesk")
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.app))
        self.srv.daemon_threads = True
        self.srv.RequestHandlerClass.log_message = lambda *a: None
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def client(self):
        return Client(self.port)

    def login(self, name, pw):
        c = self.client()
        c.req("GET", "/login")
        st, h, _ = c.post("/login", username=name, password=pw, code="")
        self.assertEqual((st, h["location"]), (303, "/enroll"))
        c.req("GET", "/enroll")
        self.assertEqual(c.post("/enroll", code=auth.totp_now(self.app.admins.get(name)["totp"]))[0], 303)
        return c

    def login_totp(self, name, pw):
        """Login kedua kali dengan kode TOTP, memakai langkah berikutnya agar lolos anti-ulang."""
        c = self.client()
        c.req("GET", "/login")
        import time
        rec = self.app.admins.get(name)
        code = auth.totp_now(rec["totp"], time.time() + 30)
        return c, c.post("/login", username=name, password=pw, code=code)

    def test_usage_report_banner(self):
        import time
        rep = os.path.join(self.tmp, "usage-report.tsv")
        self.app.cfg.usage_report = rep
        self.app.usage.report = rep
        c = self.login("budi", SUPER_PW)
        for path in ("/", "/accounts"):
            body = c.req("GET", path)[2]
            self.assertIn("Laporan pemakaian dari mailserver belum ada", body)
            self.assertIn("check-usage-report.sh", body)
        open(rep, "w").write("#generated\t1\n")
        old = time.time() - 40 * 60
        os.utime(rep, (old, old))
        self.assertIn("diperbarui 40 menit lalu", c.req("GET", "/accounts")[2])
        os.utime(rep, None)
        for path in ("/", "/accounts"):
            self.assertNotIn("Laporan pemakaian", c.req("GET", path)[2])

    # ---- tes -------------------------------------------------------
    def test_login_page_headers(self):
        c = self.client()
        st, h, body = c.req("GET", "/login")
        self.assertEqual(st, 200)
        self.assertIn("default-src 'none'", h["content-security-policy"])
        self.assertIn("frame-ancestors 'none'", h["content-security-policy"])
        self.assertEqual(h["x-content-type-options"], "nosniff")
        self.assertEqual(h["referrer-policy"], "no-referrer")
        self.assertEqual(h["cache-control"], "no-store")
        self.assertNotIn("<script>", body)
        self.assertNotIn(" style=", body)
        st, h, _ = c.req("GET", "/static/style.css")
        self.assertEqual(st, 200)
        self.assertTrue(h["content-type"].startswith("text/css"))
        self.assertEqual(c.req("GET", "/static/../app/config.py")[0], 404)
        self.assertEqual(c.req("GET", "/healthz")[0], 200)

    def test_cookie_flags(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("GET", "/login")
        r = c.getresponse()
        ck = r.getheader("Set-Cookie")
        for part in ("__Host-sid=", "HttpOnly", "Secure", "SameSite=Strict", "Path=/"):
            self.assertIn(part, ck)

    def test_full_flow_and_files(self):
        c = self.login("budi", SUPER_PW)
        st, _, body = c.req("GET", "/")
        self.assertEqual(st, 200)
        self.assertIn("Penyimpanan server", body)
        # tambah akun dengan sandi acak
        st, h, _ = c.post("/accounts/new", local="siti.a", quota_mb="2048", generate="1", password="")
        self.assertEqual(st, 303)
        st, _, body = c.follow((st, h, ""))
        m = re.search(r'<code id="gp" class="secret">([^<]+)</code>', body)
        self.assertIsNotNone(m)
        pw = m.group(1)
        accounts = open(os.path.join(self.cfg.dms_dir, "postfix-accounts.cf")).read()
        line = accounts.strip().splitlines()[0]
        self.assertTrue(line.startswith("siti.a@%s|{SHA512-CRYPT}$6$" % DOM))
        from app import sha512crypt
        h_ = line.split("|")[1][len("{SHA512-CRYPT}"):]
        salt = h_.split("$")[2]
        self.assertEqual(sha512crypt.sha512_crypt(pw, salt), h_)
        self.assertEqual(open(os.path.join(self.cfg.dms_dir, "dovecot-quotas.cf")).read(), "siti.a@%s:2048M\n" % DOM)
        # sandi acak tampil sekali saja
        self.assertNotIn(pw, c.req("GET", "/account?email=siti.a@" + DOM)[2])
        # cari dan pemakaian
        d = os.path.join(self.cfg.mail_dir, DOM, "siti.a")
        os.makedirs(d)
        open(os.path.join(d, "maildirsize"), "w").write("2147483648S\n1800000000 10\n")
        self.app.usage._cache.clear()
        c.req("GET", "/accounts?q=SITI")  # memicu pemindaian latar
        for _ in range(100):
            if self.app.usage.user_bytes("siti.a") is not None:
                break
            time.sleep(0.05)
        st, _, body = c.req("GET", "/accounts?q=SITI")
        self.assertIn("siti.a@" + DOM, body)
        self.assertIn("1,7 GB", body)
        self.assertIn('class="bar warn"', body)  # 80%
        self.assertNotIn("siti.a@", c.req("GET", "/accounts?q=zzz")[2].split("<tbody>")[1])
        st, _, body = c.req("GET", "/")
        self.assertIn("siti.a@" + DOM, body)  # di atas 80%
        # ubah kuota
        c.req("GET", "/account?email=siti.a@" + DOM)
        self.assertEqual(c.post("/account/quota", email="siti.a@" + DOM, quota_mb="4096")[0], 303)
        self.assertIn("siti.a@%s:4096M" % DOM, open(os.path.join(self.cfg.dms_dir, "dovecot-quotas.cf")).read())
        # reset sandi ketik sendiri, lemah ditolak
        before = open(os.path.join(self.cfg.dms_dir, "postfix-accounts.cf")).read()
        c.post("/account/password", email="siti.a@" + DOM, password="lemah")
        self.assertEqual(before, open(os.path.join(self.cfg.dms_dir, "postfix-accounts.cf")).read())
        c.post("/account/password", email="siti.a@" + DOM, password="Sandi-Baru-Kuat-91")
        after = open(os.path.join(self.cfg.dms_dir, "postfix-accounts.cf")).read()
        self.assertNotEqual(before, after)
        # audit tidak memuat rahasia
        log = open(os.path.join(self.cfg.data_dir, "audit.log")).read()
        for secret in (pw, "Sandi-Baru-Kuat-91", SUPER_PW, "SHA512-CRYPT", "$6$", self.app.admins.get("budi")["totp"]):
            self.assertNotIn(secret, log)
        for act in ("login", "tambah_akun", "ubah_kuota", "reset_password"):
            self.assertIn('"%s"' % act, log)
        self.assertEqual(oct(os.stat(os.path.join(self.cfg.data_dir, "audit.log")).st_mode & 0o777), "0o600")
        # halaman audit untuk superadmin
        self.assertIn("reset_password", c.req("GET", "/audit")[2])

    def test_second_login_with_totp(self):
        self.login("budi", SUPER_PW)
        c, (st, h, _) = self.login_totp("budi", SUPER_PW)
        self.assertEqual((st, h["location"]), (303, "/"))
        # tanpa kode ditolak dengan pesan generik
        c2 = self.client()
        c2.req("GET", "/login")
        st, _, body = c2.post("/login", username="budi", password=SUPER_PW, code="")
        self.assertEqual(st, 401)
        self.assertIn("Nama admin, kata sandi, atau kode 2FA salah.", body)
        st, _, body2 = c2.post("/login", username="tidakada", password="x", code="")
        self.assertIn("Nama admin, kata sandi, atau kode 2FA salah.", body2)

    def test_session_rotation_on_login(self):
        c = self.client()
        c.req("GET", "/login")
        before = c.cookie
        c.post("/login", username="budi", password=SUPER_PW, code="")
        self.assertNotEqual(before, c.cookie)

    def test_csrf_required(self):
        c = self.login("budi", SUPER_PW)
        c.req("GET", "/accounts/new")
        st, _, _ = c.req("POST", "/accounts/new", {"local": "x", "quota_mb": "100", "generate": "1"})
        self.assertEqual(st, 403)
        st, _, _ = c.req("POST", "/accounts/new", {"csrf": "salah", "local": "x", "quota_mb": "100", "generate": "1"})
        self.assertEqual(st, 403)
        self.assertFalse(os.path.exists(os.path.join(self.cfg.dms_dir, "postfix-accounts.cf")))
        st, _, _ = c.req("POST", "/accounts/new", {"csrf": c.csrf, "local": "x", "quota_mb": "100", "generate": "1"},
                         headers={"Origin": "https://evil.example"})
        self.assertEqual(st, 403)

    def test_unauthenticated_redirect(self):
        c = self.client()
        for p in ("/", "/accounts", "/aliases", "/audit", "/admins", "/accounts/new"):
            st, h, _ = c.req("GET", p)
            self.assertEqual((st, h["location"]), (303, "/login"), p)

    def test_helpdesk_role_enforcement(self):
        su = self.login("budi", SUPER_PW)
        su.post("/accounts/new", local="ani", quota_mb="100", generate="1")
        c = self.login("sari", HELP_PW)
        self.assertEqual(c.req("GET", "/accounts")[0], 200)
        self.assertEqual(c.req("GET", "/account?email=ani@" + DOM)[0], 200)
        body = c.req("GET", "/account?email=ani@" + DOM)[2]
        self.assertNotIn("/account/delete", body)
        self.assertIn("/account/password", body)
        for path in ("/aliases", "/audit", "/admins", "/accounts/new"):
            self.assertEqual(c.req("GET", path)[0], 403, path)
        for path, f in (("/account/delete", {"email": "ani@" + DOM, "confirm": "ani@" + DOM}),
                        ("/account/quota", {"email": "ani@" + DOM, "quota_mb": "500"}),
                        ("/account/toggle", {"email": "ani@" + DOM, "state": "disable"}),
                        ("/aliases/add", {"local": "x", "targets": "a@b.co"}),
                        ("/admins/new", {"name": "xxx", "generate": "1", "role": "superadmin"}),
                        ("/accounts/new", {"local": "x", "quota_mb": "100", "generate": "1"})):
            f["csrf"] = c.csrf
            self.assertEqual(c.req("POST", path, f)[0], 403, path)
        self.assertTrue(self.app.store.has_account("ani@" + DOM))
        # helpdesk boleh atur ulang kata sandi
        self.assertEqual(c.post("/account/password", email="ani@" + DOM, password="Sandi-Baru-Kuat-91")[0], 303)

    def test_delete_requires_typed_confirmation(self):
        c = self.login("budi", SUPER_PW)
        c.post("/accounts/new", local="ani", quota_mb="100", generate="1")
        c.post("/account/delete", email="ani@" + DOM, confirm="salah")
        self.assertTrue(self.app.store.has_account("ani@" + DOM))
        c.post("/account/delete", email="ani@" + DOM, confirm="ani@" + DOM)
        self.assertFalse(self.app.store.has_account("ani@" + DOM))

    def test_aliases_and_disable(self):
        c = self.login("budi", SUPER_PW)
        c.post("/accounts/new", local="ani", quota_mb="100", generate="1")
        c.post("/aliases/add", local="info", targets="ani@%s, luar@gmail.com" % DOM)
        self.assertIn("info@%s ani@%s,luar@gmail.com" % (DOM, DOM),
                      open(os.path.join(self.cfg.dms_dir, "postfix-virtual.cf")).read())
        c.post("/account/toggle", email="ani@" + DOM, state="disable")
        self.assertIn("{SHA512-CRYPT}!DISABLED", open(os.path.join(self.cfg.dms_dir, "postfix-accounts.cf")).read())
        c.post("/account/toggle", email="ani@" + DOM, state="enable")
        self.assertNotIn("DISABLED", open(os.path.join(self.cfg.dms_dir, "postfix-accounts.cf")).read())

    def test_injection_rejected(self):
        c = self.login("budi", SUPER_PW)
        for bad in ("a@b.c\nroot|x", "a|b", "a\nb", "ani@lain.com", "<script>x</script>", "a b"):
            st, _, _ = c.post("/accounts/new", local=bad, quota_mb="100", generate="1")
            self.assertEqual(st, 400, repr(bad))
        self.assertFalse(os.path.exists(os.path.join(self.cfg.dms_dir, "postfix-accounts.cf")))
        c.post("/accounts/new", local="ani", quota_mb="99999999", generate="1")
        c.post("/accounts/new", local="ani", quota_mb="abc", generate="1")
        self.assertFalse(os.path.exists(os.path.join(self.cfg.dms_dir, "postfix-accounts.cf")))

    def test_html_escaped(self):
        c = self.login("budi", SUPER_PW)
        evil = "<script>alert(1)</script>"
        st, _, body = c.req("GET", "/accounts?q=" + evil)
        self.assertNotIn(evil, body)
        self.assertIn("&lt;script&gt;", body)
        with open(os.path.join(self.cfg.dms_dir, "postfix-accounts.cf"), "w") as f:
            f.write("<img src=x onerror=1>@%s|{SHA512-CRYPT}h\n" % DOM)
        self.assertNotIn("<img src=x", c.req("GET", "/accounts")[2])
        self.assertEqual(views.e("<b>\"'"), "&lt;b&gt;&quot;&#x27;")

    def test_lockout(self):
        c = self.client()
        c.req("GET", "/login")
        for _ in range(5):
            self.assertEqual(c.post("/login", username="budi", password="salah", code="")[0], 401)
        st, _, body = c.post("/login", username="budi", password=SUPER_PW, code="")
        self.assertEqual(st, 429)
        self.assertIn("Terlalu banyak percobaan", body)
        self.assertIn('"login_terkunci"', open(os.path.join(self.cfg.data_dir, "audit.log")).read())

    def test_body_limit_and_methods(self):
        c = self.client()
        c.req("GET", "/login")
        self.assertEqual(c.req("POST", "/login", raw="a=" + "x" * 20000, headers={"Content-Type": "application/x-www-form-urlencoded"})[0], 413)
        self.assertEqual(c.req("POST", "/login", raw="a=1", headers={"Content-Type": "application/json"})[0], 415)
        self.assertEqual(c.req("DELETE", "/login")[0], 405)
        self.assertEqual(c.req("GET", "/tidak-ada")[0], 404)

    def test_trusted_proxy_ip(self):
        self.assertEqual(self.app.client_ip("172.28.0.5", {"X-Real-IP": "203.0.113.9"}), "203.0.113.9")
        self.assertEqual(self.app.client_ip("198.51.100.1", {"X-Real-IP": "203.0.113.9"}), "198.51.100.1")
        self.assertEqual(self.app.client_ip("172.28.0.5", {"X-Real-IP": "bukan-ip"}), "172.28.0.5")

    def test_enroll_gate_and_change_password(self):
        c = self.client()
        c.req("GET", "/login")
        c.post("/login", username="budi", password=SUPER_PW, code="")
        st, h, _ = c.req("GET", "/accounts")
        self.assertEqual((st, h["location"]), (303, "/enroll"))
        c2 = self.login("sari", HELP_PW)
        c2.req("GET", "/password")
        st, h, _ = c2.post("/password", old=HELP_PW, new="Burung-Hijau-Baru-66", new2="Burung-Hijau-Baru-66")
        self.assertEqual((st, h["location"]), (303, "/login"))
        self.assertEqual(c2.req("GET", "/accounts")[1]["location"], "/login")  # sesi lama tidak berlaku


class CliTest(unittest.TestCase):
    def test_cli_create_from_stdin(self):
        import io
        from app import cli
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        os.environ["ADMIN_DATA_DIR"] = tmp
        self.addCleanup(os.environ.pop, "ADMIN_DATA_DIR", None)
        old = sys.stdin
        sys.stdin = io.StringIO("Kuda-Biru-Lari-77\n")
        import contextlib
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["create-admin", "budi", "--role", "superadmin"]), 0)
        finally:
            sys.stdin = old
        self.assertEqual(auth.AdminStore(tmp).list(), [("budi", "superadmin", False)])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["reset-admin-totp", "budi"]), 0)


if __name__ == "__main__":
    unittest.main()
