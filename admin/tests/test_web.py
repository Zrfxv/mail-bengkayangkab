import http.client
import io
import json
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
        self.trust = ""     # cookie perangkat tepercaya (tahan setelah keluar)
        self.csrf = ""

    def req(self, method, path, form=None, headers=None, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Cookie": "; ".join(x for x in (self.cookie, self.trust) if x)} if (self.cookie or self.trust) else {}
        h.update(headers or {})
        body = None
        if form is not None:
            body = urlencode(form, doseq=True)
            h["Content-Type"] = "application/x-www-form-urlencoded"
        if raw is not None:
            body = raw
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read().decode("utf-8", "replace")
        for k, v in r.getheaders():
            if k.lower() == "set-cookie":
                pair = v.split(";")[0]
                if pair.split("=")[0].endswith("trust"):
                    self.trust = "" if pair.endswith("=") else pair
                else:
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
                          mail_log=os.path.join(self.tmp, "mail.log"), pensiun_dir=os.path.join(self.tmp, "pensiun"))
        for d in (self.cfg.dms_dir, self.cfg.mail_dir, self.cfg.data_dir, self.cfg.pensiun_dir):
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
        st, _, body = c.post("/enroll", code=auth.totp_now(self.app.admins.get(name)["totp"]))
        self.assertEqual(st, 200)   # halaman kode pemulihan, tampil sekali
        self.last_recovery = re.findall(r'<code class="secret">([A-Z0-9]{5}-[A-Z0-9]{5})</code>', body)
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

    # ---- UI ---------------------------------------------------------
    def seed(self, c, names):
        for n in names:
            c.post("/accounts/new", local=n, quota_mb="100", generate="1")

    def set_usage(self, local, used_bytes):
        self.app.usage._cache.clear()
        self.app.usage.user_bytes = lambda l, _o=self.app.usage.user_bytes: used_bytes.get(l)

    def test_navbar_and_dropdown(self):
        clients = {}
        for name, pw, role in (("budi", SUPER_PW, "superadmin"), ("sari", HELP_PW, "helpdesk")):
            c = clients[name] = self.login(name, pw)
            body = c.req("GET", "/accounts")[2]
            nav = re.search(r'<nav class="nav">(.*?)</nav>', body).group(1)
            self.assertNotIn("Tambah akun", nav)
            self.assertNotIn("Admin", nav)
            self.assertNotIn("Kata sandi saya", nav)
            self.assertIn("Ringkasan", nav)
            menu = re.search(r'<div class="menu">(.*?)</div>', body, re.S).group(1)
            self.assertIn("Kata sandi saya", menu)
            self.assertIn("Keluar", menu)
            self.assertEqual("Kelola admin" in menu, role == "superadmin")
            self.assertIn("Alias", nav) if role == "superadmin" else self.assertNotIn("Alias", nav)
        self.assertIn("+ Tambah akun", clients["budi"].req("GET", "/accounts")[2])
        self.assertNotIn("+ Tambah akun", clients["sari"].req("GET", "/accounts")[2])

    def test_shared_wrapper_logo_and_theme(self):
        c = self.login("budi", SUPER_PW)
        for path in ("/login", "/accounts", "/admins"):
            body = (self.client() if path == "/login" else c).req("GET", path)[2]
            self.assertEqual(len(re.findall(r'class="container( [a-z]+)?"', body)), 3, path)
            self.assertIn('src="/static/theme.js"', body)
            self.assertIn("data-theme-toggle", body)
            self.assertIn('width="40" height="56"', body)
            self.assertNotIn("<script>", body)
        st, h, css = c.req("GET", "/static/style.css")
        self.assertRegex(css, r"\.logo \{[^}]*height: 56px; width: auto; object-fit: contain")
        st, h, js = c.req("GET", "/static/theme.js")
        self.assertEqual(st, 200)
        self.assertIn("localStorage", js)
        csp = c.req("GET", "/login")[1]["content-security-policy"]
        self.assertIn("script-src 'self'", csp)
        self.assertNotIn("unsafe-inline", csp)

    def test_accounts_filters_sort_pagination(self):
        c = self.login("budi", SUPER_PW)
        self.seed(c, ["ani", "budi", "citra", "dedi"])
        c.post("/account/toggle", email="dedi@" + DOM, state="disable")
        MB = 1048576
        self.set_usage(None, {"ani": 50 * MB, "budi": 85 * MB, "citra": int(100.11 * MB), "dedi": 1})
        def emails(path):
            body = c.req("GET", path)[2].split("<tbody>")[1]
            return re.findall(r'<summary>([^<]+)</summary>', body)
        self.assertEqual(emails("/accounts"), ["%s@%s" % (n, DOM) for n in ("ani", "budi", "citra", "dedi")])
        self.assertEqual(emails("/accounts?dir=desc")[0], "dedi@" + DOM)
        self.assertEqual(emails("/accounts?filter=off"), ["dedi@" + DOM])
        self.assertEqual(emails("/accounts?filter=near"), ["budi@" + DOM])
        self.assertEqual(emails("/accounts?filter=full"), ["citra@" + DOM])
        self.assertEqual(emails("/accounts?filter=bogus"), emails("/accounts"))
        self.assertEqual(emails("/accounts?sort=usage&dir=desc")[0], "citra@" + DOM)
        body = c.req("GET", "/accounts?filter=full")[2]
        self.assertIn("100,11%", body)
        self.assertIn('class="bar crit"', body)
        self.assertIn("Kuota hampir penuh", body)
        from app import web
        old = web.PAGE_SIZE
        web.PAGE_SIZE = 2
        self.addCleanup(setattr, web, "PAGE_SIZE", old)
        self.assertEqual(emails("/accounts?page=2"), ["citra@" + DOM, "dedi@" + DOM])
        self.assertEqual(emails("/accounts?page=99"), ["citra@" + DOM, "dedi@" + DOM])
        self.assertIn("Halaman 1 dari 2", c.req("GET", "/accounts?page=abc")[2])

    def test_pensiun_export_on_account_changes(self):
        c = self.login("budi", SUPER_PW)
        tsv = os.path.join(self.cfg.pensiun_dir, "status.tsv")
        self.seed(c, ["ani", "budi", "citra"])
        self.assertIn("#belum_diisi\t3\n", open(tsv).read())
        csrf = c.csrf
        c.req("POST", "/accounts/bulk-delete", {"csrf": csrf, "emails": ["ani@" + DOM], "confirm": "ya"})
        self.assertIn("#belum_diisi\t2\n", open(tsv).read())
        c.req("POST", "/account/delete", {"csrf": csrf, "email": "budi@" + DOM, "confirm": "budi@" + DOM})
        self.assertIn("#belum_diisi\t1\n", open(tsv).read())

    def test_maintenance_loop_exports_at_start_and_hourly(self):
        tsv = os.path.join(self.cfg.pensiun_dir, "status.tsv")
        self.assertFalse(os.path.exists(tsv))
        calls = []
        self.app.export_pensiun = lambda: calls.append(1)
        stop = threading.Event()
        waits = []
        stop.wait = lambda t: (waits.append(t), len(waits) >= 25 and stop.set())[0]
        self.app.maintenance_loop(interval=3600, stop=stop)
        self.assertEqual(waits, [300] * 25)
        self.assertEqual(len(calls), 3)  # saat mulai + putaran ke-12 dan ke-24 (jam pertama dan kedua)

    def test_maintenance_loop_purges_expired_import_previews(self):
        old = os.path.join(self.cfg.data_dir, "import-%s.json" % ("b" * 32))
        new = os.path.join(self.cfg.data_dir, "import-%s.json" % ("c" * 32))
        for path in (old, new):
            with open(path, "w") as f:
                f.write("{}")
        past = time.time() - 16 * 60
        os.utime(old, (past, past))
        self.app.export_pensiun = lambda: None
        stop = threading.Event()
        stop.wait = lambda t: stop.set()
        self.app.maintenance_loop(interval=3600, stop=stop)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(new))  # belum 15 menit

    def test_pensiun_export_failure_is_silent(self):
        self.cfg.pensiun_dir = os.path.join(self.tmp, "tidak-ada")
        self.assertFalse(self.app.export_pensiun())

    def test_bulk_delete(self):
        c = self.login("budi", SUPER_PW)
        self.seed(c, ["ani", "budi", "citra"])
        a, b = "ani@" + DOM, "budi@" + DOM
        csrf = c.req("GET", "/accounts")[2] and c.csrf
        st, _, _ = c.req("POST", "/accounts/bulk-delete", {"emails": [a], "confirm": "ya"})
        self.assertEqual(st, 403)
        st, _, body = c.req("POST", "/accounts/bulk-delete", {"csrf": csrf, "emails": [a, b]})
        self.assertEqual(st, 200)
        self.assertIn("Ya, hapus", body)
        self.assertTrue(self.app.store.has_account(a))
        st, _, _ = c.req("POST", "/accounts/bulk-delete", {"csrf": csrf, "emails": [a, b, "x@lain.com"], "confirm": "ya"})
        self.assertEqual(st, 303)
        self.assertFalse(self.app.store.has_account(a))
        self.assertFalse(self.app.store.has_account(b))
        self.assertTrue(self.app.store.has_account("citra@" + DOM))
        log = open(os.path.join(self.cfg.data_dir, "audit.log")).read()
        self.assertEqual(log.count('"hapus_akun"'), 2)
        h = self.login("sari", HELP_PW)
        self.assertNotIn("bulk-delete", h.req("GET", "/accounts")[2])
        self.assertEqual(h.req("POST", "/accounts/bulk-delete", {"csrf": h.csrf, "emails": ["citra@" + DOM], "confirm": "ya"})[0], 403)
        self.assertTrue(self.app.store.has_account("citra@" + DOM))

    def test_admin_page_add_button(self):
        c = self.login("budi", SUPER_PW)
        body = c.req("GET", "/admins")[2]
        self.assertIn("+ Tambah admin", body)
        self.assertNotIn('action="/admins/new"', body)
        self.assertIn('action="/admins/new"', c.req("GET", "/admins/new")[2])
        self.assertEqual(self.login("sari", HELP_PW).req("GET", "/admins/new")[0], 403)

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
        body = c.req("GET", "/accounts/new")[2]
        self.assertIn('name="quota_mb" type="number" min="10" max="102400" value="50"', body)
        self.assertIn("imapsync", body)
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
        # peringatan kuota < pemakaian: pemakaian 1,7 GB (maildirsize), kuota 4096 MB tidak memicu, 1024 MB memicu di server
        body = c.req("GET", "/account?email=siti.a@" + DOM)[2]
        self.assertIn('data-used-mb="1716.61"', body)
        self.assertIn("data-quota-warn hidden", body)
        c.post("/account/quota", email="siti.a@" + DOM, quota_mb="1024")
        body = c.req("GET", "/account?email=siti.a@" + DOM)[2]
        self.assertIn("data-quota-warn>", body)
        self.assertIn("imapsync", body)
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
        for p in ("/", "/accounts", "/aliases", "/audit", "/admins", "/admins/new", "/accounts/new"):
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

    # ---- hardening (FEAT-003) ---------------------------------------
    def audit_text(self):
        with open(os.path.join(self.cfg.data_dir, "audit.log")) as f:
            return f.read()

    def test_wrong_password_never_reveals_secret_or_starts_enrol(self):
        secret = self.app.admins.get("budi")["totp"]
        c = self.client()
        c.req("GET", "/login")
        st, h, body = c.post("/login", username="budi", password="salah-Salah-1", code="")
        self.assertEqual(st, 401)
        self.assertNotIn(secret, body)
        for path in ("/enroll", "/", "/accounts", "/recovery"):
            st, h, body = c.req("GET", path)
            self.assertEqual((st, h["location"]), (303, "/login"), path)
            self.assertNotIn(secret, body)
        self.assertEqual(self.app.admins.get("budi")["totp"], secret)
        self.assertIn("login_gagal", self.audit_text())
        self.assertNotIn("token", c.req("GET", "/login")[2].lower().replace("token keamanan", ""))

    def test_enrol_without_token_blocks_other_pages_and_shows_recovery_codes(self):
        c = self.client()
        c.req("GET", "/login")
        st, h, _ = c.post("/login", username="sari", password=HELP_PW, code="")
        self.assertEqual((st, h["location"]), (303, "/enroll"))
        for path in ("/", "/accounts", "/password", "/recovery"):
            self.assertEqual(c.req("GET", path)[1]["location"], "/enroll", path)
        st, _, body = c.req("GET", "/enroll")
        self.assertIn(self.app.admins.get("sari")["totp"], body)
        self.assertEqual(c.post("/enroll", code="000000")[0], 303)   # kode salah, tetap terkunci di /enroll
        st, _, body = c.post("/enroll", code=auth.totp_now(self.app.admins.get("sari")["totp"]))
        self.assertEqual(st, 200)
        codes = re.findall(r'<code class="secret">([A-Z0-9]{5}-[A-Z0-9]{5})</code>', body)
        self.assertEqual(len(codes), 10)
        self.assertEqual(c.req("GET", "/")[0], 200)
        self.assertNotIn(codes[0], c.req("GET", "/recovery")[2])
        log = self.audit_text()
        self.assertIn("enroll_2fa_mulai", log)
        self.assertIn("enroll_2fa_selesai", log)
        self.assertNotIn(codes[0], log)
        self.assertNotIn(self.app.admins.get("sari")["totp"], log)

    def test_pending_enrol_expires_and_blocks_other_pages(self):
        c = self.client()
        c.req("GET", "/login")
        c.post("/login", username="sari", password=HELP_PW, code="")
        c.req("GET", "/enroll")
        d = self.app.admins._load()
        d["sari"]["enroll_exp"] = int(time.time()) - 1
        self.app.admins._save(d)
        secret = self.app.admins.get("sari")["totp"]
        st, h, _ = c.post("/enroll", code=auth.totp_now(secret))
        self.assertEqual((st, h["location"]), (303, "/login"))
        self.assertFalse(self.app.admins.get("sari")["enrolled"])
        self.assertEqual(c.req("GET", "/")[1]["location"], "/login")

    def test_enrol_code_guessing_is_locked_out(self):
        c = self.client()
        c.req("GET", "/login")
        c.post("/login", username="sari", password=HELP_PW, code="")
        c.req("GET", "/enroll")
        for _ in range(4):
            self.assertEqual(c.post("/enroll", code="000000")[1]["location"], "/enroll")
        st, h, _ = c.post("/enroll", code="000000")
        self.assertEqual(h["location"], "/login")                # sesi dibatalkan
        self.assertGreater(self.app.lock_user.remaining("e:sari"), 0)
        self.assertIn("lockout_mulai", self.audit_text())

    def test_old_enroll_token_record_can_login_and_enrol(self):
        d = self.app.admins._load()
        d["sari"]["enroll_token"] = {"hash": "a" * 64, "exp": int(time.time()) + 3600}
        self.app.admins._save(d)
        c = self.client()
        c.req("GET", "/login")
        st, h, _ = c.post("/login", username="sari", password=HELP_PW, code="", token="apa-saja")
        self.assertEqual((st, h["location"]), (303, "/enroll"))
        c.req("GET", "/enroll")
        self.assertEqual(c.post("/enroll", code=auth.totp_now(self.app.admins.get("sari")["totp"]))[0], 200)
        self.assertNotIn("enroll_token", open(self.app.admins.path).read())

    def test_unhandled_error_is_logged_with_traceback(self):
        import contextlib
        def boom(*a, **k):
            raise RuntimeError("kaboom-uji")
        self.app.admins.authenticate = boom
        c = self.client()
        c.req("GET", "/login")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            st, _, body = c.post("/login", username="budi", password=SUPER_PW, code="")
        self.assertEqual(st, 500)
        self.assertIn("Terjadi galat internal.", body)
        self.assertIn("Traceback", err.getvalue())
        self.assertIn("kaboom-uji", err.getvalue())
        self.assertNotIn(SUPER_PW, err.getvalue())

    def test_corrupt_data_files_do_not_break_login(self):
        for name in ("trusted-devices.json", "lockout-user.json", "lockout-ip.json"):
            with open(os.path.join(self.cfg.data_dir, name), "w") as f:
                f.write('{"x": [1, "a"], "y": 5}' if name.startswith("lockout") else "[1, 2")
        from app.web import App
        app2 = App(self.cfg)
        self.assertEqual(app2.lock_user.remaining("u:x"), 0)
        self.assertEqual(app2.trust.list("budi"), [])
        d = {"h" + str(i): v for i, v in enumerate([5, "x", None, {"user": 1}, {"user": "budi"}])}
        with open(app2.trust.path, "w") as f:
            json.dump(d, f)
        self.assertEqual(app2.trust.list("budi"), [])
        self.assertFalse(app2.trust.valid("tok", "budi", 0, "p"))

    def test_startup_check_reports_unreadable_data_dir(self):
        from app.web import check_data_dir
        self.assertEqual(check_data_dir(self.cfg), [])
        if os.geteuid() == 0:
            return
        os.chmod(self.cfg.data_dir, 0)
        self.addCleanup(os.chmod, self.cfg.data_dir, 0o700)
        probs = check_data_dir(self.cfg)
        self.assertTrue(probs)
        self.assertIn("chown", " ".join(probs))
        os.chmod(self.cfg.data_dir, 0o700)
        p = os.path.join(self.cfg.data_dir, "admins.json")
        os.chmod(p, 0)
        self.addCleanup(os.chmod, p, 0o600)
        self.assertIn("admins.json", " ".join(check_data_dir(self.cfg)))

    def test_recovery_code_login_regenerate(self):
        self.login("budi", SUPER_PW)
        codes = self.last_recovery
        c = self.client()
        c.req("GET", "/login")
        st, h, _ = c.post("/login", username="budi", password=SUPER_PW, code=codes[0])
        self.assertEqual((st, h["location"]), (303, "/"))
        self.assertIn("kode pemulihan", c.req("GET", "/")[2])
        c2 = self.client()
        c2.req("GET", "/login")
        self.assertEqual(c2.post("/login", username="budi", password=SUPER_PW, code=codes[0])[0], 401)   # sekali pakai
        self.assertIn("kode_pemulihan", self.audit_text())
        # buat ulang butuh kata sandi
        c.req("GET", "/recovery")
        st, h, _ = c.post("/recovery", password="salah-salah")
        self.assertEqual(st, 303)
        st, _, body = c.post("/recovery", password=SUPER_PW)
        self.assertEqual(st, 200)
        new = re.findall(r'<code class="secret">([A-Z0-9]{5}-[A-Z0-9]{5})</code>', body)
        self.assertEqual(len(new), 10)
        c3 = self.client()
        c3.req("GET", "/login")
        self.assertEqual(c3.post("/login", username="budi", password=SUPER_PW, code=codes[1])[0], 401)

    def test_recovery_failures_do_not_lock_login(self):
        self.login("budi", SUPER_PW)
        c = self.client()
        c.req("GET", "/login")
        c.post("/login", username="budi", password=SUPER_PW, code=self.last_recovery[0])
        for _ in range(8):
            c.req("GET", "/recovery")
            c.post("/recovery", password="salah-salah")
        c2 = self.client()
        c2.req("GET", "/login")
        self.assertEqual(c2.post("/login", username="budi", password=SUPER_PW, code=self.last_recovery[1])[0], 303)

    def test_superadmin_reset_and_new_admin_hand_out_no_token(self):
        c = self.login("budi", SUPER_PW)
        c.req("GET", "/admins")
        body = c.req("GET", "/admins")[2]
        self.assertNotIn("token 2FA", body.lower())
        self.assertEqual(c.post("/admins/enroll-token", name="sari")[0], 404)
        # helpdesk tidak boleh mereset
        e = self.login("sari", HELP_PW)
        self.assertEqual(e.post("/admins/reset-totp", name="budi")[0], 403)
        # reset 2FA mencabut sesi dan tidak memberi token
        st, h, _ = c.post("/admins/reset-totp", name="sari")
        body = c.follow((st, h, ""))[2]
        self.assertIn("direset", body)
        self.assertIsNone(re.search(r'id="gp"', body))
        self.assertEqual(e.req("GET", "/accounts")[1]["location"], "/login")
        # admin baru lewat UI: hanya kata sandi tampil sekali
        st, h, _ = c.post("/admins/new", name="dewi", role="helpdesk", generate="1", password="")
        body = c.follow((st, h, ""))[2]
        self.assertEqual(len(re.findall(r'class="secret"', body)), 1)
        self.assertIn('id="gp"', body)

    def _audit_text(self):
        return open(os.path.join(self.cfg.data_dir, "audit.log")).read()

    def test_admin_manage_requires_super_and_csrf(self):
        h = self.login("sari", HELP_PW)
        for path, f in (("/admins/role", {"role": "superadmin"}), ("/admins/reset-password", {}),
                        ("/admins/toggle", {"disable": "1"}), ("/admins/delete", {"confirm": "budi"})):
            self.assertEqual(h.post(path, name="budi", **f)[0], 403)
        self.assertEqual(self.app.admins.get("budi")["role"], "superadmin")
        c = self.login("budi", SUPER_PW)
        c.req("GET", "/admins")
        for path in ("/admins/role", "/admins/reset-password", "/admins/toggle", "/admins/delete"):
            self.assertEqual(c.req("POST", path, {"name": "sari", "role": "superadmin", "confirm": "sari"})[0], 403)
        self.assertIsNotNone(self.app.admins.get("sari"))
        self.assertEqual(self.app.admins.get("sari")["role"], "helpdesk")

    def test_admin_page_shows_actions_and_status(self):
        c = self.login("budi", SUPER_PW)
        body = c.req("GET", "/admins")[2]
        for a in ("/admins/role", "/admins/reset-password", "/admins/toggle", "/admins/delete", "/admins/reset-totp"):
            self.assertIn('action="%s"' % a, body)
        self.assertIn("Status", body)
        self.assertIn("Akun Anda", body)

    def test_admin_change_role(self):
        c = self.login("budi", SUPER_PW)
        e = self.login("sari", HELP_PW)
        c.req("GET", "/admins")
        st, h, _ = c.post("/admins/role", name="sari", role="superadmin")
        self.assertIn("diubah", c.follow((st, h, ""))[2])
        self.assertEqual(self.app.admins.get("sari")["role"], "superadmin")
        self.assertEqual(e.req("GET", "/accounts")[1]["location"], "/login")
        self.assertIn("ubah_peran_admin", self._audit_text())
        c.post("/admins/role", name="sari", role="bukan")
        self.assertEqual(self.app.admins.get("sari")["role"], "superadmin")
        c.post("/admins/role", name="budi", role="helpdesk")      # diri sendiri
        self.assertEqual(self.app.admins.get("budi")["role"], "superadmin")
        c.post("/admins/role", name="sari", role="helpdesk")
        self.assertEqual(self.app.admins.get("sari")["role"], "helpdesk")

    def test_admin_reset_password_shown_once(self):
        c = self.login("budi", SUPER_PW)
        e = self.login("sari", HELP_PW)
        c.req("GET", "/admins")
        st, h, _ = c.post("/admins/reset-password", name="sari")
        body = c.follow((st, h, ""))[2]
        self.assertEqual(len(re.findall(r'class="secret"', body)), 1)
        pw = re.search(r'id="gp"[^>]*>([^<]+)<', body) or re.search(r'class="secret">([^<]+)<', body)
        pw = pw.group(1)
        self.assertTrue(self.app.admins.verify_password("sari", pw))
        self.assertFalse(self.app.admins.verify_password("sari", HELP_PW))
        self.assertNotIn(pw, self._audit_text())
        self.assertNotIn(pw, c.req("GET", "/admins")[2])
        self.assertEqual(e.req("GET", "/accounts")[1]["location"], "/login")
        self.assertTrue(self.app.admins.get("sari")["enrolled"])      # 2FA tidak berubah
        self.assertIn("reset_sandi_admin", self._audit_text())
        c.post("/admins/reset-password", name="budi")
        self.assertTrue(self.app.admins.verify_password("budi", SUPER_PW))
        c.post("/admins/reset-password", name="tidakada")

    def test_admin_disable_enable(self):
        c = self.login("budi", SUPER_PW)
        e = self.login("sari", HELP_PW)
        c.req("GET", "/admins")
        st, h, _ = c.post("/admins/toggle", name="sari", disable="1")
        self.assertIn("dinonaktifkan", c.follow((st, h, ""))[2])
        self.assertEqual(e.req("GET", "/accounts")[1]["location"], "/login")
        c2, (st, _, _) = self.login_totp("sari", HELP_PW)
        self.assertEqual(st, 401)
        self.assertIn("nonaktif", c.req("GET", "/admins")[2])
        c.post("/admins/toggle", name="sari", disable="0")
        c3, (st, _, _) = self.login_totp("sari", HELP_PW)
        self.assertEqual(st, 303)
        log = self._audit_text()
        self.assertIn("nonaktifkan_admin", log)
        self.assertIn("aktifkan_admin", log)
        c.post("/admins/toggle", name="budi", disable="1")
        self.assertFalse(self.app.admins.get("budi")["disabled"])

    def test_admin_delete_needs_typed_name(self):
        c = self.login("budi", SUPER_PW)
        e = self.login("sari", HELP_PW)
        c.req("GET", "/admins")
        st, h, _ = c.post("/admins/delete", name="sari", confirm="salah")
        self.assertIn("Konfirmasi tidak cocok", c.follow((st, h, ""))[2])
        self.assertIsNotNone(self.app.admins.get("sari"))
        st, h, _ = c.post("/admins/delete", name="sari", confirm="sari")
        self.assertIn("dihapus", c.follow((st, h, ""))[2])
        self.assertIsNone(self.app.admins.get("sari"))
        self.assertEqual(e.req("GET", "/accounts")[1]["location"], "/login")
        self.assertIn("hapus_admin", self._audit_text())
        c.post("/admins/delete", name="budi", confirm="budi")
        self.assertIsNotNone(self.app.admins.get("budi"))

    def test_admin_delete_removes_trusted_devices(self):
        self.app.trust.grant("sari", "uji", 0, "x")
        self.assertEqual(len(self.app.trust.list("sari")), 1)
        c = self.login("budi", SUPER_PW)
        c.req("GET", "/admins")
        c.post("/admins/delete", name="sari", confirm="sari")
        self.assertEqual(self.app.trust.list("sari"), [])

    def test_last_active_superadmin_protected(self):
        self.app.admins.set_role("sari", "superadmin")
        c = self.login("budi", SUPER_PW)
        c.req("GET", "/admins")
        c.post("/admins/toggle", name="sari", disable="1")        # sari nonaktif: budi satu-satunya aktif
        self.assertTrue(self.app.admins.get("sari")["disabled"])
        a = self.app.admins
        for fn in (lambda: a.set_role("budi", "helpdesk"), lambda: a.set_disabled("budi", True), lambda: a.delete("budi")):
            with self.assertRaises(ValueError):
                fn()
        self.assertEqual(a.get("budi")["role"], "superadmin")
        # superadmin nonaktif tidak dihitung: menghapus yang aktif lain tidak diizinkan lewat web
        a.set_disabled("sari", False)
        a.set_disabled("budi", True)
        with self.assertRaises(ValueError):
            a.delete("sari")
        with self.assertRaises(ValueError):
            a.set_role("sari", "helpdesk")
        a.delete("budi")      # yang dinonaktifkan boleh dihapus

    def test_legacy_admins_json_without_disabled_field(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        st = auth.AdminStore(tmp)
        st.create("lama", SUPER_PW, "superadmin")
        d = json.load(open(st.path))
        d["lama"].pop("disabled", None)
        json.dump(d, open(st.path, "w"))
        self.assertFalse(st.get("lama")["disabled"])
        self.assertEqual(st.overview()[0]["name"], "lama")
        self.assertFalse(st.overview()[0]["disabled"])
        self.assertEqual(st.authenticate("lama", SUPER_PW, "")[0], "enroll")

    def test_no_username_enumeration_and_backoff(self):
        c = self.client()
        c.req("GET", "/login")
        seen = {}
        for name in ("budi", "tidakada"):
            seen[name] = [c.post("/login", username=name, password="salah-Salah-1", code="")[0] for _ in range(1)]
        self.assertEqual(seen["budi"], seen["tidakada"])
        # lockout per akun: IP lain (X-Real-IP dipercaya hanya dari proksi, jadi uji lewat lock_user langsung)
        for name in ("budi", "tidakada"):
            for _ in range(3):
                self.app.lock_user.fail("u:" + name)
        bodies = []
        for name in ("budi", "tidakada"):
            self.app.lock_ip.success("i:127.0.0.1")
            r = c.post("/login", username=name, password="salah-Salah-1", code="")
            self.assertEqual(r[0], 401)             # kegagalan kelima
            self.app.lock_ip.success("i:127.0.0.1")
            r2 = c.post("/login", username=name, password=SUPER_PW, code="")
            self.assertEqual(r2[0], 429)            # terkunci walau sandi benar, sama untuk nama tidak ada
            bodies.append(re.sub(r'value="[^"]*"', "", r2[2]))
        self.assertEqual(bodies[0], bodies[1])
        self.assertAlmostEqual(self.app.lock_user.remaining("u:budi"), self.app.lock_user.remaining("u:tidakada"), delta=1.5)
        log = self.audit_text()
        self.assertIn('"login_gagal"', log)
        self.assertIn('"lockout_mulai"', log)
        self.assertIn('"login_terkunci"', log)

    def test_ip_lockout_across_usernames_and_persistence(self):
        c = self.client()
        c.req("GET", "/login")
        for i in range(5):
            self.assertEqual(c.post("/login", username="u%d" % i, password="x", code="")[0], 401)
        self.assertEqual(c.post("/login", username="budi", password=SUPER_PW, code="")[0], 429)
        app2 = App(self.cfg)   # kontainer dimulai ulang: kunci tetap berlaku
        self.assertGreater(app2.lock_ip.remaining("i:127.0.0.1"), 0)

    def test_audit_alerts_throttled(self):
        c = self.client()
        c.req("GET", "/login")
        for _ in range(5):
            c.post("/login", username="budi", password="x", code="")
        for _ in range(10):
            c.post("/login", username="budi", password="x", code="")
        self.assertEqual(self.audit_text().count('"login_terkunci"'), 1)

    def test_fail2ban_filter_matches_audit_line(self):
        c = self.client()
        c.req("GET", "/login")
        c.post("/login", username="budi", password="x", code="")
        root = os.path.join(os.path.dirname(__file__), "..", "..")
        conf = open(os.path.join(root, "config", "fail2ban-host", "filter.d", "admin-panel.conf")).read()
        rx = re.search(r"^failregex\s*=\s*(.+)$", conf, re.M).group(1).strip()
        rx = rx.replace("<HOST>", r"(?P<host>[0-9a-fA-F:.]+)")
        hits = [m.group("host") for m in (re.search(rx, l) for l in self.audit_text().splitlines()) if m]
        self.assertEqual(hits, ["127.0.0.1"])
        ok = '{"ts": "2026-01-01 00:00:00", "admin": "x", "role": "", "ip": "1.2.3.4", "action": "login", "target": "", "result": "ok"}'
        self.assertIsNone(re.search(rx, ok))
        # nama admin berisi tiruan baris tidak dapat memalsukan IP (JSON meloloskan tanda kutip)
        c.post("/login", username='x", "ip": "9.9.9.9", "action": "login_gagal"', password="x", code="")
        hits = [m.group("host") for m in (re.search(rx, l) for l in self.audit_text().splitlines()) if m]
        self.assertNotIn("9.9.9.9", hits)

    def test_headers_and_no_store_authenticated(self):
        c = self.login("budi", SUPER_PW)
        for path in ("/", "/accounts", "/password", "/recovery", "/admins", "/audit"):
            st, h, _ = c.req("GET", path)
            self.assertEqual(st, 200, path)
            self.assertEqual(h["cache-control"], "no-store", path)
            self.assertIn("noindex", h["x-robots-tag"])
            self.assertIn("default-src 'none'", h["content-security-policy"])
            self.assertIn("frame-ancestors 'none'", h["content-security-policy"])
            self.assertEqual(h["x-frame-options"], "DENY")
        body = c.req("GET", "/admins")[2]
        self.assertNotIn("<script>", body)
        self.assertNotIn(" style=", body)
        self.assertNotIn("onclick=", body)
        self.assertIn("noindex", c.req("GET", "/static/app.js")[1]["x-robots-tag"])

    def test_password_change_invalidates_all_sessions(self):
        a = self.login("sari", HELP_PW)
        b, (st, h, _) = self.login_totp("sari", HELP_PW)   # sesi kedua
        self.assertEqual(st, 303)
        self.assertEqual(b.req("GET", "/accounts")[0], 200)
        a.req("GET", "/password")
        st, h, _ = a.post("/password", old=HELP_PW, new="Burung-Hijau-Baru-66", new2="Burung-Hijau-Baru-66")
        self.assertEqual((st, h["location"]), (303, "/login"))
        self.assertEqual(b.req("GET", "/accounts")[1]["location"], "/login")
        self.assertEqual(a.req("GET", "/accounts")[1]["location"], "/login")
        # kata sandi lemah atau memuat nama pengguna ditolak
        c = self.login("budi", SUPER_PW)
        c.req("GET", "/password")
        st, h, _ = c.post("/password", old=SUPER_PW, new="budi-Budi-2026-x", new2="budi-Budi-2026-x")
        self.assertIn("nama pengguna", c.follow((st, h, ""))[2])

    def test_idle_and_absolute_timeout_from_config(self):
        self.assertEqual(self.app.sessions.idle, 1200)
        self.assertEqual(self.app.sessions.absolute, 28800)
        cfg = Config.from_env({"ADMIN_SESSION_IDLE_MIN": "7", "ADMIN_SESSION_MAX_HOURS": "3"})
        self.assertEqual((cfg.idle_timeout, cfg.absolute_timeout), (420, 10800))

    def test_mailbox_password_policy_in_panel(self):
        c = self.login("budi", SUPER_PW)
        c.req("GET", "/accounts/new")
        before = os.path.exists(os.path.join(self.cfg.dms_dir, "postfix-accounts.cf"))
        for weak in ("Aaaaaa-Bbbbbb-1111", "Siti-A-bengkayangkab-1", "siti.a-Siti.a-12"):
            st, _, body = c.post("/accounts/new", local="siti.a", quota_mb="100", password=weak)
            self.assertEqual(st, 400, weak)
        self.assertEqual(before, os.path.exists(os.path.join(self.cfg.dms_dir, "postfix-accounts.cf")))

    def test_audit_pruned_on_startup(self):
        path = os.path.join(self.cfg.data_dir, "audit.log")
        ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 400 * 86400))
        with open(path, "a") as f:
            f.write('{"ts": "%s", "admin": "x", "role": "", "ip": "1.1.1.1", "action": "kuno", "target": "", "result": "ok"}\n' % ts)
        App(self.cfg)
        text = self.audit_text()
        self.assertNotIn('"kuno"', text)
        self.assertIn('"audit_pangkas"', text)


    # ---- QR dan ganti/reset 2FA -------------------------------------
    def test_enroll_page_has_qr_and_text_fallback_no_store(self):
        c = self.client()
        c.req("GET", "/login")
        c.post("/login", username="sari", password=HELP_PW, code="")
        st, h, body = c.req("GET", "/enroll")
        secret = self.app.admins.get("sari")["totp"]
        self.assertIn("<svg", body)
        self.assertIn('class="qr"', body)
        self.assertIn(secret, body)                       # teks cadangan tetap ada
        self.assertIn("otpauth://totp/", body)
        self.assertEqual(h["cache-control"], "no-store")
        self.assertNotIn("img-src data:", h["content-security-policy"])
        self.assertNotIn("<script>", body)                # tidak ada skrip inline (CSP)
        self.assertNotIn("<img src=\"data:", body)
        self.assertNotIn(secret, self.audit_text())

    def test_qr_in_page_decodes_to_uri(self):
        sys.path.insert(0, os.path.dirname(__file__))
        import test_qr
        from app import qr
        uri = auth.otpauth_uri("sari", self.app.admins.get("sari")["totp"])
        m = qr.make_matrix(uri, "M")
        self.assertEqual(test_qr.decode(m)[0], uri)

    def change_start(self, c, name, pw, code):
        c.req("GET", "/2fa/change")
        return c.post("/2fa/change", password=pw, code=code)

    def test_self_change_2fa_flow_and_old_secret_dies(self):
        c = self.login("sari", HELP_PW)
        old = self.app.admins.get("sari")["totp"]
        old_codes = self.last_recovery
        # kata sandi salah atau kode salah: ditolak, tidak ada rahasia baru
        st, h, _ = self.change_start(c, "sari", "salah-salah-1", auth.totp_now(old, time.time() + 30))
        self.assertEqual(h["location"], "/2fa/change")
        st, h, _ = c.post("/2fa/change", password=HELP_PW, code="000000")
        self.assertEqual(h["location"], "/2fa/change")
        self.assertIsNone(self.app.admins.pending_secret("sari"))
        self.assertEqual(c.req("GET", "/2fa/change/confirm")[1]["location"], "/2fa/change")
        # benar
        st, h, _ = c.post("/2fa/change", password=HELP_PW, code=auth.totp_now(old, time.time() + 30))
        self.assertEqual((st, h["location"]), (303, "/2fa/change/confirm"))
        st, h, body = c.req("GET", "/2fa/change/confirm")
        new = self.app.admins.pending_secret("sari")
        self.assertIn("<svg", body)
        self.assertIn(new, body)
        self.assertEqual(h["cache-control"], "no-store")
        # sebelum konfirmasi, 2FA lama masih berlaku
        self.assertEqual(self.app.admins.get("sari")["totp"], old)
        # kode baru salah
        self.assertEqual(c.post("/2fa/change/confirm", code="000000")[0], 303)
        self.assertEqual(self.app.admins.get("sari")["totp"], old)
        # sesi lain milik sari
        other = self.client()
        other.req("GET", "/login")
        self.assertEqual(other.post("/login", username="sari", password=HELP_PW, code=old_codes[1])[0], 303)
        self.assertEqual(other.req("GET", "/accounts")[0], 200)
        st, _, body = c.post("/2fa/change/confirm", code=auth.totp_now(new))
        self.assertEqual(st, 200)
        codes = re.findall(r'<code class="secret">([A-Z0-9]{5}-[A-Z0-9]{5})</code>', body)
        self.assertEqual(len(codes), 10)
        self.assertEqual(self.app.admins.get("sari")["totp"], new)
        self.assertEqual(c.req("GET", "/accounts")[0], 200)                       # sesi ini tetap
        self.assertEqual(other.req("GET", "/accounts")[1]["location"], "/login")  # sesi lain dicabut
        # rahasia lama dan kode pemulihan lama tidak berlaku
        for code in (auth.totp_now(old, time.time() + 30), auth.totp_now(old), old_codes[0]):
            d = self.client()
            d.req("GET", "/login")
            self.assertEqual(d.post("/login", username="sari", password=HELP_PW, code=code)[0], 401)
        d = self.client()
        d.req("GET", "/login")
        self.assertEqual(d.post("/login", username="sari", password=HELP_PW, code=auth.totp_now(new, time.time() + 30))[0], 303)
        log = self.audit_text()
        self.assertIn("ganti_2fa", log)
        for secret in (old, new, codes[0]):
            self.assertNotIn(secret, log)

    def test_self_change_accepts_recovery_code_once(self):
        c = self.login("sari", HELP_PW)
        rc = self.last_recovery[0]
        st, h, _ = self.change_start(c, "sari", HELP_PW, rc)
        self.assertEqual(h["location"], "/2fa/change/confirm")
        st, h, _ = c.post("/2fa/change", password=HELP_PW, code=rc)       # sudah terpakai
        self.assertEqual(h["location"], "/2fa/change")

    def test_abandoned_change_keeps_old_2fa(self):
        c = self.login("sari", HELP_PW)
        old = self.app.admins.get("sari")["totp"]
        self.change_start(c, "sari", HELP_PW, self.last_recovery[0])
        self.assertIsNotNone(self.app.admins.pending_secret("sari"))
        d = self.client()
        d.req("GET", "/login")
        self.assertEqual(d.post("/login", username="sari", password=HELP_PW, code=auth.totp_now(old, time.time() + 30))[0], 303)

    def test_new_pages_csrf_and_login_required(self):
        c = self.login("sari", HELP_PW)
        for path in ("/2fa/change", "/2fa/change/confirm", "/recovery", "/admins/reset-totp"):
            st, _, _ = c.req("POST", path, {"csrf": "salah", "password": HELP_PW, "code": "1", "name": "budi"})
            self.assertEqual(st, 403, path)
        self.assertIsNone(self.app.admins.pending_secret("sari"))
        anon = self.client()
        anon.req("GET", "/login")
        for path in ("/2fa/change", "/2fa/change/confirm"):
            self.assertEqual(anon.req("GET", path)[1]["location"], "/login")
            self.assertEqual(anon.post(path, code="1", password="x")[1]["location"], "/login")
        self.assertIn("/2fa/change", c.req("GET", "/")[2])      # menu pengguna

    def test_change_2fa_lockout_is_separate_from_login(self):
        c = self.login("sari", HELP_PW)
        for _ in range(8):
            c.req("GET", "/2fa/change")
            c.post("/2fa/change", password="salah-salah", code="000000")
        d = self.client()
        d.req("GET", "/login")
        self.assertEqual(d.post("/login", username="sari", password=HELP_PW, code=self.last_recovery[1])[0], 303)

    def test_superadmin_reset_2fa_full(self):
        sari = self.login("sari", HELP_PW)
        old = self.app.admins.get("sari")["totp"]
        old_codes = self.last_recovery
        budi = self.login("budi", SUPER_PW)
        budi.req("GET", "/admins")
        self.assertIn("Reset 2FA", budi.req("GET", "/admins")[2])
        st, h, _ = budi.post("/admins/reset-totp", name="sari")
        body = budi.follow((st, h, ""))[2]
        self.assertIsNone(re.search(r'id="gp"', body))
        rec = self.app.admins.get("sari")
        self.assertNotEqual(rec["totp"], old)
        self.assertFalse(rec["enrolled"])
        self.assertEqual(rec["recovery"], [])
        self.assertEqual(sari.req("GET", "/accounts")[1]["location"], "/login")     # sesi dicabut
        # rahasia lama dan kode pemulihan lama tidak dapat masuk
        for code in (auth.totp_now(old, time.time() + 30), old_codes[0]):
            d = self.client()
            d.req("GET", "/login")
            st, h, _ = d.post("/login", username="sari", password=HELP_PW, code=code)
            self.assertEqual(h["location"], "/enroll")           # kode lama tidak memberi akses, hanya pendaftaran
            self.assertEqual(d.req("GET", "/accounts")[1]["location"], "/enroll")
        # login dengan kata sandi saja mendaftarkan perangkat baru dengan QR
        d = self.client()
        d.req("GET", "/login")
        self.assertEqual(d.post("/login", username="sari", password=HELP_PW, code="")[1]["location"], "/enroll")
        body = d.req("GET", "/enroll")[2]
        self.assertIn("<svg", body)
        self.assertEqual(d.post("/enroll", code=auth.totp_now(self.app.admins.get("sari")["totp"]))[0], 200)
        log = self.audit_text()
        self.assertIn("reset_2fa", log)

    def test_reset_2fa_authorization_csrf_and_self(self):
        sari = self.login("sari", HELP_PW)
        budi = self.login("budi", SUPER_PW)
        before = self.app.admins.get("budi")["totp"]
        self.assertEqual(sari.post("/admins/reset-totp", name="budi")[0], 403)      # helpdesk tidak boleh
        self.assertEqual(sari.req("GET", "/admins")[0], 403)
        self.assertEqual(self.app.admins.get("budi")["totp"], before)
        self.assertEqual(budi.req("POST", "/admins/reset-totp", {"name": "sari", "csrf": "salah"})[0], 403)
        self.assertTrue(self.app.admins.get("sari")["enrolled"])
        # superadmin tidak mereset dirinya sendiri lewat Kelola admin
        st, h, _ = budi.post("/admins/reset-totp", name="budi")
        self.assertEqual(h["location"], "/admins")
        self.assertEqual(self.app.admins.get("budi")["totp"], before)
        self.assertEqual(budi.post("/admins/reset-totp", name="tidakada")[0], 303)

    def test_reset_by_cli_revokes_running_sessions_and_old_secret(self):
        import contextlib
        import io
        from app import cli
        sari = self.login("sari", HELP_PW)
        old = self.app.admins.get("sari")["totp"]
        os.environ["ADMIN_DATA_DIR"] = self.cfg.data_dir
        self.addCleanup(os.environ.pop, "ADMIN_DATA_DIR", None)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["reset-2fa", "sari"]), 0)
        self.assertNotRegex(out.getvalue(), r"[A-Z0-9]{4}(-[A-Z0-9]{4}){4}")
        self.assertEqual(sari.req("GET", "/accounts")[1]["location"], "/login")   # tanpa restart server
        self.assertNotEqual(self.app.admins.get("sari")["totp"], old)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["reset-2fa", "tidakada"]), 1)

    def test_regenerate_recovery_needs_password_and_csrf(self):
        c = self.login("sari", HELP_PW)
        old = self.last_recovery
        c.req("GET", "/recovery")
        self.assertEqual(c.req("POST", "/recovery", {"password": HELP_PW, "csrf": "salah"})[0], 403)
        c.post("/recovery", password="salah-salah")
        self.assertEqual(self.app.admins.recovery_left("sari"), 10)
        self.assertEqual(c.post("/recovery", password=HELP_PW)[0], 200)
        d = self.client()
        d.req("GET", "/login")
        self.assertEqual(d.post("/login", username="sari", password=HELP_PW, code=old[0])[0], 401)




class TrustTest(WebTest):
    """Perangkat tepercaya. Mewarisi WebTest agar helper dipakai bersama; test induk dijalankan oleh kelasnya sendiri."""
    UA = "Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0"

    def trusted_login(self, name, pw, tick=True):
        """Daftarkan 2FA, lalu login dengan TOTP (dan centang) bagi klien baru. Kembalikan klien dengan cookie tepercaya."""
        self.login(name, pw)
        c = self.client()
        c.req("GET", "/login")
        code = auth.totp_now(self.app.admins.get(name)["totp"], time.time() + 30)
        form = {"username": name, "password": pw, "code": code}
        if tick:
            form["trust"] = "1"
        st, h, _ = c.req("POST", "/login", {**form, "csrf": c.csrf}, headers={"User-Agent": self.UA})
        self.assertEqual((st, h["location"]), (303, "/"))
        return c

    def fresh_login(self, c, name, pw, code=""):
        c.cookie = ""
        c.req("GET", "/login")
        return c.post("/login", username=name, password=pw, code=code)

    def test_checkbox_visible_and_disabled(self):
        self.assertIn("Percayai perangkat ini selama 30 hari", self.client().req("GET", "/login")[2])
        self.app.cfg.trust_days = 0
        self.assertNotIn("Percayai perangkat", self.client().req("GET", "/login")[2])

    def test_cookie_attributes_and_token_stored_hashed(self):
        self.login("sari", HELP_PW)
        c = self.client()
        c.req("GET", "/login")
        code = auth.totp_now(self.app.admins.get("sari")["totp"], time.time() + 30)
        conn = http.client.HTTPConnection("127.0.0.1", self.port)
        conn.request("POST", "/login", urlencode({"username": "sari", "password": HELP_PW, "code": code, "trust": "1", "csrf": c.csrf}),
                     {"Cookie": c.cookie, "Content-Type": "application/x-www-form-urlencoded", "User-Agent": self.UA})
        r = conn.getresponse()
        cookies = [v for k, v in r.getheaders() if k.lower() == "set-cookie"]
        trust = [v for v in cookies if v.startswith("__Host-trust=")][0]
        for part in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/", "Max-Age=2592000"):
            self.assertIn(part, trust)
        self.assertNotIn("Domain", trust)
        token = trust.split(";")[0].split("=", 1)[1]
        raw = open(os.path.join(self.cfg.data_dir, "trusted-devices.json")).read()
        self.assertNotIn(token, raw)
        self.assertIn("Firefox di Linux", raw)
        self.assertNotIn(token, open(os.path.join(self.cfg.data_dir, "audit.log")).read())
        self.assertIn("trust_diberikan", open(os.path.join(self.cfg.data_dir, "audit.log")).read())

    def test_no_cookie_without_tick(self):
        c = self.trusted_login("sari", HELP_PW, tick=False)
        self.assertEqual(c.trust, "")
        self.assertEqual(self.app.trust.list("sari"), [])

    def test_trusted_skips_totp_only_with_password(self):
        c = self.trusted_login("sari", HELP_PW)
        st, h, _ = self.fresh_login(c, "sari", HELP_PW)
        self.assertEqual((st, h["location"]), (303, "/"))
        self.assertIn("trust_dipakai", open(os.path.join(self.cfg.data_dir, "audit.log")).read())
        self.assertEqual(self.fresh_login(c, "sari", "salah-salah-12")[0], 401)
        # tanpa cookie, kode kosong tetap gagal
        d = self.client()
        self.assertEqual(self.fresh_login(d, "sari", HELP_PW)[0], 401)

    def test_wrong_totp_with_cookie_still_fails(self):
        c = self.trusted_login("sari", HELP_PW)
        self.assertEqual(self.fresh_login(c, "sari", HELP_PW, "000000")[0], 401)

    def test_failures_with_cookie_count_toward_lockout(self):
        c = self.trusted_login("sari", HELP_PW)
        for _ in range(6):
            self.fresh_login(c, "sari", "salah-salah-12")
        self.assertEqual(self.fresh_login(c, "sari", HELP_PW)[0], 429)

    def test_expired_token_fails(self):
        c = self.trusted_login("sari", HELP_PW)
        path = os.path.join(self.cfg.data_dir, "trusted-devices.json")
        import json
        d = json.load(open(path))
        for v in d.values():
            v["exp"] = int(time.time()) - 1
        json.dump(d, open(path, "w"))
        self.assertEqual(self.fresh_login(c, "sari", HELP_PW)[0], 401)

    def test_other_admins_token_unusable(self):
        c = self.trusted_login("sari", HELP_PW)
        self.login("budi", SUPER_PW)
        self.assertEqual(self.fresh_login(c, "budi", SUPER_PW)[0], 401)

    def test_disabled_ignores_existing_cookie(self):
        c = self.trusted_login("sari", HELP_PW)
        self.app.cfg.trust_days = 0
        self.app.trust.days = 0
        self.assertEqual(self.fresh_login(c, "sari", HELP_PW)[0], 401)

    def test_invalidated_on_password_change(self):
        c = self.trusted_login("sari", HELP_PW)
        e = self.client()
        e.cookie = ""
        self.app.admins.change_password("sari", HELP_PW, "Gajah-Merah-Besar-31")
        self.assertEqual(self.fresh_login(c, "sari", "Gajah-Merah-Besar-31")[0], 401)

    def test_invalidated_on_password_change_via_ui(self):
        c = self.trusted_login("sari", HELP_PW)
        s = self.client()
        s.cookie = c.cookie
        s.trust = c.trust
        s.req("GET", "/password")
        s.post("/password", old=HELP_PW, new="Gajah-Merah-Besar-31", new2="Gajah-Merah-Besar-31")
        self.assertEqual(self.app.trust.list("sari"), [])
        self.assertIn("trust_dicabut", open(os.path.join(self.cfg.data_dir, "audit.log")).read())

    def test_invalidated_on_2fa_reset(self):
        c = self.trusted_login("sari", HELP_PW)
        b = self.login("budi", SUPER_PW)
        b.req("GET", "/admins")
        b.post("/admins/reset-totp", name="sari")
        self.assertEqual(self.app.trust.list("sari"), [])
        self.assertEqual(self.fresh_login(c, "sari", HELP_PW)[1]["location"], "/enroll")   # tepercaya tidak berlaku, hanya pendaftaran

    def test_invalidated_on_cli_style_reset(self):
        c = self.trusted_login("sari", HELP_PW)
        self.app.admins.reset_totp("sari")   # generasi naik, catatan lama tidak berlaku walau berkas tidak dibersihkan
        self.assertEqual(self.fresh_login(c, "sari", HELP_PW)[1]["location"], "/enroll")   # tepercaya tidak berlaku, hanya pendaftaran

    def test_invalidated_on_2fa_change(self):
        c = self.trusted_login("sari", HELP_PW)
        s = self.client()
        s.cookie, s.trust = c.cookie, c.trust
        s.req("GET", "/2fa/change")
        self.assertEqual(s.post("/2fa/change", password=HELP_PW, code=self.last_recovery[0])[0], 303)
        s.req("GET", "/2fa/change/confirm")
        new = auth.totp_now(self.app.admins.pending_secret("sari"))
        self.assertEqual(s.post("/2fa/change/confirm", code=new)[0], 200)
        self.assertEqual(self.app.trust.list("sari"), [])
        self.assertEqual(self.fresh_login(c, "sari", HELP_PW)[0], 401)

    def test_invalidated_on_recovery_regeneration(self):
        c = self.trusted_login("sari", HELP_PW)
        s = self.client()
        s.cookie, s.trust = c.cookie, c.trust
        s.req("GET", "/recovery")
        self.assertEqual(s.post("/recovery", password=HELP_PW)[0], 200)
        self.assertEqual(self.app.trust.list("sari"), [])
        self.assertEqual(self.fresh_login(c, "sari", HELP_PW)[0], 401)

    def test_list_and_revoke_own(self):
        c = self.trusted_login("sari", HELP_PW)
        body = c.req("GET", "/devices")[2]
        self.assertIn("Firefox di Linux", body)
        self.assertIn("perangkat ini", body)
        dev = self.app.trust.list("sari")[0]["id"]
        self.assertEqual(c.post("/devices/revoke", id=dev)[0], 303)
        self.assertEqual(self.fresh_login(c, "sari", HELP_PW)[0], 401)

    def test_cannot_revoke_others_device(self):
        self.trusted_login("sari", HELP_PW)
        dev = self.app.trust.list("sari")[0]["id"]
        b = self.login("budi", SUPER_PW)
        b.req("GET", "/devices")
        b.post("/devices/revoke", id=dev)
        self.assertEqual(len(self.app.trust.list("sari")), 1)

    def test_revoke_all_own(self):
        c = self.trusted_login("sari", HELP_PW)
        c.req("GET", "/devices")
        self.assertEqual(c.post("/devices/revoke-all")[0], 303)
        self.assertEqual(self.app.trust.list("sari"), [])

    def test_superadmin_revokes_other_helpdesk_cannot(self):
        h = self.trusted_login("sari", HELP_PW)
        h.req("GET", "/")
        self.assertEqual(h.post("/admins/revoke-devices", name="sari")[0], 403)
        self.assertEqual(len(self.app.trust.list("sari")), 1)
        b = self.login("budi", SUPER_PW)
        self.assertIn("Cabut perangkat tepercaya", b.req("GET", "/admins")[2])
        self.assertEqual(b.post("/admins/revoke-devices", name="sari")[0], 303)
        self.assertEqual(self.app.trust.list("sari"), [])
        self.assertIn("dicabut superadmin", open(os.path.join(self.cfg.data_dir, "audit.log")).read())

    def test_csrf_on_new_posts(self):
        c = self.trusted_login("sari", HELP_PW)
        c.req("GET", "/devices")
        for path, form in (("/devices/revoke", {"id": "x"}), ("/devices/revoke-all", {}), ("/admins/revoke-devices", {"name": "sari"})):
            self.assertEqual(c.req("POST", path, {**form, "csrf": "salah"})[0], 403, path)
        self.assertEqual(len(self.app.trust.list("sari")), 1)

    def test_cap_per_admin(self):
        for i in range(12):
            self.app.trust.grant("sari", "L%d" % i, 0, "x")
        labels = [d["label"] for d in self.app.trust.list("sari")]
        self.assertEqual(len(labels), 10)
        self.assertNotIn("L0", labels)
        self.assertIn("L11", labels)


for _name in [n for n in dir(WebTest) if n.startswith("test_")]:   # jangan jalankan ulang test induk
    setattr(TrustTest, _name, None)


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
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["reset-admin-totp", "budi"]), 0)
        self.assertNotRegex(out.getvalue(), r"[A-Z0-9]{4}(-[A-Z0-9]{4}){4}")
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cli.main(["enroll-token", "budi"])



if __name__ == "__main__":
    unittest.main()
