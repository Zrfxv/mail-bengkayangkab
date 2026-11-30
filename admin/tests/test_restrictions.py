"""Pembatasan kirim/terima, kuota tanpa batas, pembuat kata sandi, antrean tahan (format berkas, validasi, hak akses, CSRF, audit)."""
import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import auth  # noqa: E402
from app.dms_store import DmsStore, StoreError, SEND_SUSPEND_ACTION, SEND_HOLD_ACTION, RECEIVE_SUSPEND_ACTION  # noqa: E402
from app.holdq import HoldQueue, HoldError  # noqa: E402
from test_core import DOM, TmpCase  # noqa: E402
import test_web  # noqa: E402
from test_web import SUPER_PW, HELP_PW  # noqa: E402

A, B = "budi@" + DOM, "siti@" + DOM


def rd(path):
    with open(path) as f:
        return f.read()


class StoreRestrictionTest(TmpCase):
    def setUp(self):
        super().setUp()
        self.s = DmsStore(self.dms, self.data, DOM, 1024)
        self.s.add_account(A, "{SHA512-CRYPT}$6$a$b", 500)
        self.s.add_account(B, "{SHA512-CRYPT}$6$c$d", 500)

    def test_formats_are_postfix_access_tables(self):
        self.s.set_send(A, "suspend")
        self.s.set_send(B, "hold")
        self.s.set_receive(A, "suspend")
        send = rd(os.path.join(self.dms, "postfix-send-access.cf")).splitlines()
        self.assertEqual(send, ["%s\t%s" % (A, SEND_SUSPEND_ACTION), "%s\t%s" % (B, SEND_HOLD_ACTION)])
        self.assertEqual(rd(os.path.join(self.dms, "postfix-receive-access.cf")), "%s\t%s\n" % (A, RECEIVE_SUSPEND_ACTION))
        # kode SMTP: kirim ditolak permanen 5xx, terima ditolak sementara 4xx, hold bukan penolakan
        self.assertRegex(SEND_SUSPEND_ACTION, r"^550 5\.7\.1 ")
        self.assertRegex(RECEIVE_SUSPEND_ACTION, r"^450 4\.7\.1 ")
        self.assertTrue(SEND_HOLD_ACTION.startswith("HOLD "))
        for t in (SEND_SUSPEND_ACTION, SEND_HOLD_ACTION, RECEIVE_SUSPEND_ACTION):
            t.encode("ascii")
        self.assertEqual(self.s.restrictions(), {A: {"send": "suspend", "receive": "suspend"}, B: {"send": "hold", "receive": "allow"}})

    def test_allow_removes_only_that_line_and_keeps_comments(self):
        path = os.path.join(self.dms, "postfix-send-access.cf")
        with open(path, "w") as f:
            f.write("# komentar\nlain@x.id\tREJECT\n")
        self.s.set_send(A, "suspend")
        self.s.set_send(A, "hold")          # ganti, bukan dobel
        self.assertEqual(rd(path).count(A), 1)
        self.s.set_send(A, "allow")
        self.assertEqual(rd(path), "# komentar\nlain@x.id\tREJECT\n")
        self.assertEqual(self.s.get_restrictions(A), {"send": "allow", "receive": "allow"})

    def test_dms_cli_reject_line_reads_as_suspend(self):
        with open(os.path.join(self.dms, "postfix-send-access.cf"), "w") as f:
            f.write("%s \t\t REJECT\n" % A)
        self.assertEqual(self.s.get_restrictions(A)["send"], "suspend")

    def test_validation(self):
        with self.assertRaises(StoreError):
            self.s.set_send(A, "block")
        with self.assertRaises(StoreError):
            self.s.set_receive(A, "hold")       # hold hanya untuk kirim
        with self.assertRaises(StoreError):
            self.s.set_send("tak-ada@" + DOM, "suspend")
        with self.assertRaises(StoreError):
            self.s.set_send("x@example.com", "suspend")
        with self.assertRaises(StoreError):
            self.s.set_send("a@%s\nlain@x REJECT" % DOM, "suspend")   # injeksi baris
        self.assertFalse(os.path.exists(os.path.join(self.dms, "postfix-send-access.cf")))

    def test_delete_account_removes_restrictions(self):
        self.s.set_send(A, "suspend")
        self.s.set_receive(A, "suspend")
        self.s.set_send(B, "hold")
        self.s.delete_account(A)
        self.assertNotIn(A, rd(os.path.join(self.dms, "postfix-send-access.cf")))
        self.assertEqual(rd(os.path.join(self.dms, "postfix-receive-access.cf")), "")
        self.assertIn(B, rd(os.path.join(self.dms, "postfix-send-access.cf")))

    def test_unlimited_quota_is_zero_like_setup_quota_set(self):
        self.s.set_quota(A, 0)
        self.assertIn("%s:0\n" % A, rd(os.path.join(self.dms, "dovecot-quotas.cf")))
        self.assertEqual(self.s.quota_mb(A), 0)          # 0 tidak jatuh kembali ke kuota bawaan
        self.s.set_quota(A, 2048)
        self.assertIn("%s:2048M\n" % A, rd(os.path.join(self.dms, "dovecot-quotas.cf")))
        self.assertEqual(self.s.parse_quota_mb("2G"), 2048)


class WebRestrictionTest(unittest.TestCase):
    # Meminjam fasilitas WebTest tanpa mewarisi (agar tes WebTest tidak berjalan dua kali)
    client = test_web.WebTest.client
    login = test_web.WebTest.login

    def audit(self):
        return rd(os.path.join(self.cfg.data_dir, "audit.log"))

    def setUp(self):
        test_web.WebTest.setUp(self)
        self.c = self.login("budi", SUPER_PW)
        self.c.post("/accounts/new", local="budi", quota_mb="100", generate="1")
        self.hd = self.login("sari", HELP_PW)

    def test_super_sets_restrictions_with_audit(self):
        st, h, _ = self.c.post("/account/restrictions", email=A, send="hold", receive="suspend", login="suspend")
        self.assertEqual(st, 303)
        r = self.app.store.get_restrictions(A)
        self.assertEqual(r, {"send": "hold", "receive": "suspend"})
        self.assertTrue(dict(self.app.store.list_accounts())[A])          # login = nonaktif yang sudah ada
        log = self.audit()
        for needle in ("batasi_send", "batasi_receive", "batasi_login", "allow->hold", "allow->suspend"):
            self.assertIn(needle, log)
        self.assertNotIn("SHA512", log)
        n = len(log.splitlines())
        self.c.post("/account/restrictions", email=A, send="hold")         # tanpa perubahan: tidak ada audit baru
        self.assertEqual(len(self.audit().splitlines()), n)
        self.c.post("/account/restrictions", email=A, send="allow", receive="allow", login="allow")
        self.assertEqual(self.app.store.get_restrictions(A), {"send": "allow", "receive": "allow"})
        self.assertFalse(dict(self.app.store.list_accounts())[A])

    def test_invalid_value_changes_nothing(self):
        st, h, _ = self.c.post("/account/restrictions", email=A, send="suspend", receive="hold")
        self.assertEqual(st, 303)
        self.assertEqual(self.app.store.get_restrictions(A), {"send": "allow", "receive": "allow"})
        self.assertIn('"gagal"', self.audit())

    def test_helpdesk_forbidden_and_csrf_required(self):
        st, _, _ = self.hd.post("/account/restrictions", email=A, send="suspend")
        self.assertEqual(st, 403)
        self.assertEqual(self.app.store.get_restrictions(A)["send"], "allow")
        self.assertIn("akses_ditolak", self.audit())
        st, _, _ = self.c.req("POST", "/account/restrictions", {"email": A, "send": "suspend", "csrf": "salah"})
        self.assertEqual(st, 403)
        st, _, _ = self.c.req("POST", "/account/restrictions", {"email": A, "send": "suspend"})
        self.assertEqual(st, 403)
        self.assertEqual(self.app.store.get_restrictions(A)["send"], "allow")
        anon = self.client()
        st, h, _ = anon.req("POST", "/account/restrictions", {"email": A, "send": "suspend", "csrf": "x"})
        self.assertIn(st, (303, 403))
        self.assertEqual(self.app.store.get_restrictions(A)["send"], "allow")

    def test_unknown_account_and_other_domain(self):
        for em in ("hantu@" + DOM, "x@example.com", ""):
            st, _, _ = self.c.post("/account/restrictions", email=em, send="suspend")
            self.assertIn(st, (303, 404))
        self.assertFalse(os.path.exists(os.path.join(self.cfg.dms_dir, "postfix-send-access.cf")))

    def test_quota_units(self):
        q = os.path.join(self.cfg.dms_dir, "dovecot-quotas.cf")
        self.c.post("/account/quota", email=A, quota_mb="2", quota_unit="gb")
        self.assertIn("%s:2048M\n" % A, rd(q))
        self.c.post("/account/quota", email=A, quota_mb="500", quota_unit="mb")
        self.assertIn("%s:500M\n" % A, rd(q))
        self.c.post("/account/quota", email=A, quota_mb="", quota_unit="unlimited")
        self.assertIn("%s:0\n" % A, rd(q))
        for bad in (("0", "mb"), ("5", "mb"), ("101", "gb"), ("abc", "gb"), ("-3", "gb"), ("1", "tb")):
            self.c.post("/account/quota", email=A, quota_mb=bad[0], quota_unit=bad[1])
            self.assertIn("%s:0\n" % A, rd(q), bad)
        self.assertIn("ubah_kuota", self.audit())
        self.assertIn("%s=0\"" % A, self.audit())
        st, _, _ = self.hd.post("/account/quota", email=A, quota_mb="5", quota_unit="gb")
        self.assertEqual(st, 403)
        body = self.c.req("GET", "/account?email=" + A)[2]
        self.assertIn("Tanpa batas", body)
        self.assertIn("Tanpa batas", self.c.req("GET", "/accounts")[2])

    def test_generate_password(self):
        st, h, body = self.c.post("/password/generate")
        self.assertEqual(st, 200)
        self.assertIn("application/json", h["content-type"])
        self.assertEqual(h["cache-control"], "no-store")
        pw = json.loads(body)["password"]
        self.assertIsNone(auth.check_password(pw, "budi", DOM))
        self.assertGreaterEqual(len(pw), 16)
        self.assertNotEqual(pw, json.loads(self.c.post("/password/generate")[2])["password"])
        self.assertNotIn(pw, self.audit())
        self.assertIn("buat_password", self.audit())
        self.assertEqual(self.hd.post("/password/generate")[0], 200)       # helpdesk boleh mengatur ulang sandi
        self.assertEqual(self.c.req("POST", "/password/generate", {"csrf": "salah"})[0], 403)
        self.assertIn(self.client().req("POST", "/password/generate", {"csrf": "x"})[0], (303, 403))
        self.assertEqual(self.c.req("GET", "/password/generate")[0], 405)

    def test_manage_page_superadmin_controls_and_no_inline_script(self):
        self.app.cfg.webmail_url = "https://mail.example.id"
        self.c.post("/account/restrictions", email=A, send="hold", receive="suspend")
        st, h, body = self.c.req("GET", "/account?email=" + A)
        self.assertEqual(st, 200)
        for name, vals in (("send", ("allow", "suspend", "hold")), ("receive", ("allow", "suspend")), ("login", ("allow", "suspend"))):
            for v in vals:
                self.assertRegex(body, r'<input type="radio" name="%s" value="%s"' % (name, v))
        self.assertRegex(body, r'<input type="radio" name="send" value="hold" checked')
        self.assertIn('action="/account/restrictions"', body)
        self.assertIn('data-pw-generate', body)
        self.assertIn('data-pw-toggle', body)
        self.assertIn('data-pw-meter', body)
        self.assertIn('name="quota_unit"', body)
        self.assertIn('value="unlimited"', body)
        self.assertIn('href="https://mail.example.id" target="_blank" rel="noopener noreferrer">Cek Email', body)
        self.assertIn("Kirim ditahan", body)
        self.assertIn("Terima ditangguhkan", body)
        # CSP melarang skrip dan penangan sebaris: halaman hanya memuat skrip dari 'self'
        self.assertNotRegex(body, r"<script(?![^>]*\ssrc=)")
        self.assertNotRegex(body, r"(?i)\son[a-z]+\s*=")
        self.assertNotIn("javascript:", body.lower())
        self.assertNotIn(' style="', body)
        self.assertIn("script-src 'self'", h["content-security-policy"])
        self.assertIn("/static/app.js", body)

    def test_manage_page_helpdesk_has_no_restriction_controls(self):
        body = self.hd.req("GET", "/account?email=" + A)[2]
        self.assertIn("/account/password", body)
        self.assertNotIn('name="send"', body)
        self.assertNotIn('name="receive"', body)
        self.assertNotIn('name="login"', body)
        self.assertNotIn("/account/restrictions", body)
        self.assertNotIn("/account/quota", body)
        self.assertIn("Hanya superadmin", body)
        self.assertNotRegex(body, r"<script(?![^>]*\ssrc=)")

    def test_webmail_link_hidden_without_config_and_unsafe_scheme(self):
        self.assertNotIn("Cek Email", self.c.req("GET", "/account?email=" + A)[2])
        self.app.cfg.webmail_url = "javascript:alert(1)"
        self.assertNotIn("Cek Email", self.c.req("GET", "/account?email=" + A)[2])

    def test_list_badges_and_limited_filter(self):
        self.c.post("/accounts/new", local="siti", quota_mb="100", generate="1")
        self.c.post("/account/restrictions", email=A, send="suspend", receive="suspend", login="suspend")
        self.c.post("/account/restrictions", email=B, send="hold")
        body = self.c.req("GET", "/accounts")[2]
        for t in ("Kirim ditangguhkan", "Kirim ditahan", "Terima ditangguhkan", "Login diblokir", "Terbatas"):
            self.assertIn(t, body)
        lim = self.c.req("GET", "/accounts?filter=limited")[2]
        self.assertIn(A, lim)
        self.assertIn(B, lim)
        self.c.post("/account/restrictions", email=A, send="allow", receive="allow", login="allow")
        self.c.post("/account/restrictions", email=B, send="allow")
        self.assertNotIn(A + "</summary>", self.c.req("GET", "/accounts?filter=limited")[2])

    def test_holdqueue_page_nav_and_confirm_forms(self):
        base = os.path.join(self.tmp, "holdq2")
        os.makedirs(os.path.join(base, "out"))
        self.app.holdq = HoldQueue(base)
        with open(os.path.join(base, "out", "hold-report.tsv"), "w") as f:
            f.write("#generated\t%d\n4ABCDEF1234\t2048\t%s\n5ABCDEF1234\t100\t%s\n" % (__import__("time").time(), A, A))
        body = self.c.req("GET", "/holdqueue")[2]
        self.assertIn('href="/holdqueue"', body)
        self.assertNotIn('href="/holdqueue"', self.hd.req("GET", "/accounts")[2])
        self.assertIn("<td data-label=\"Surel tertahan\">2</td>", body)
        self.assertRegex(body, r'data-confirm="Hapus permanen surel ini')
        self.assertIn('name="csrf"', body)
        self.assertNotRegex(body, r"<script(?![^>]*\ssrc=)")

    def test_holdqueue_routes(self):
        base = os.path.join(self.tmp, "holdq")
        os.makedirs(os.path.join(base, "req"))
        os.makedirs(os.path.join(base, "out"))
        self.app.holdq = HoldQueue(base)
        self.assertEqual(self.hd.req("GET", "/holdqueue")[0], 403)
        self.assertEqual(self.hd.post("/holdqueue/action", action="refresh")[0], 403)
        self.assertEqual(self.c.req("POST", "/holdqueue/action", {"action": "refresh", "csrf": "x"})[0], 403)
        self.assertIn("Laporan antrean tahan belum ada", self.c.req("GET", "/holdqueue")[2])
        self.c.post("/holdqueue/action", action="release", qid="4ABCDEF1234")
        self.c.post("/holdqueue/action", action="delete-sender", sender="Spam@" + DOM)
        reqs = sorted(rd(os.path.join(base, "req", n)) for n in os.listdir(os.path.join(base, "req")))
        self.assertEqual(reqs, ["delete-sender spam@%s\n" % DOM, "release 4ABCDEF1234\n"])
        n = len(os.listdir(os.path.join(base, "req")))
        for bad in (("release", "../../etc"), ("release", "AB"), ("delete", "AB CD1234"), ("rm", "x"), ("postsuper", "-d ALL")):
            self.c.post("/holdqueue/action", action=bad[0], qid=bad[1])
        self.c.post("/holdqueue/action", action="release-sender", sender="a b@x")
        self.assertEqual(len(os.listdir(os.path.join(base, "req"))), n)
        log = self.audit()
        self.assertIn("antrean_release", log)
        self.assertIn("antrean_delete-sender", log)
        with open(os.path.join(base, "out", "hold-report.tsv"), "w") as f:
            f.write("#generated\t%d\n4ABCDEF1234\t2048\tspam@%s\nXYZ12345678\t100\tspam@%s\n" % (__import__("time").time(), DOM, DOM))
        body = self.c.req("GET", "/holdqueue")[2]
        self.assertIn("4ABCDEF1234", body)
        self.assertIn("Lepas semua", body)


class HoldQueueUnitTest(TmpCase):
    def test_submit_validation_and_pending_cap(self):
        hq = HoldQueue(self.tmp)
        with self.assertRaises(HoldError):
            hq.submit("release", "x")          # folder req belum ada
        os.makedirs(hq.req_dir)
        rid = hq.submit("release", "4ABCDEF1234")
        self.assertRegex(rid, r"^[0-9a-f]{32}$")
        self.assertEqual(rd(os.path.join(hq.req_dir, rid + ".req")), "release 4ABCDEF1234\n")
        for bad in ("", "short", "ABCDEFGH\nrelease X", "ABCD EFGH12", "abc/../def12345", "A" * 25):
            with self.assertRaises(HoldError, msg=bad):
                hq.submit("delete", bad)
        for bad in ("a", "a@b c", "a@b\nc", "@x.id", "a@"):
            with self.assertRaises(HoldError, msg=bad):
                hq.submit("release-sender", bad)
        with self.assertRaises(HoldError):
            hq.submit("flush")
        for _ in range(60):
            try:
                hq.submit("refresh")
            except HoldError:
                break
        else:
            self.fail("batas permintaan tertunda tidak berlaku")

    def test_report_parsing_and_state(self):
        hq = HoldQueue(self.tmp)
        self.assertEqual(hq.report()[0], "missing")
        os.makedirs(os.path.join(self.tmp, "out"))
        with open(hq.report_path, "w") as f:
            f.write("#generated\t1000\nAAAA1111BB\t10\ta@x.id\nbaris rusak\nBBBB2222CC\t20\ta@x.id\n../../etc\t5\tz\n")
        self.assertEqual(hq.report(now=1010)[0], "ok")
        self.assertEqual(hq.report(now=1000 + 999)[0], "stale")
        self.assertEqual(hq.counts_by_sender(), {"a@x.id": 2})
        with open(hq.results_path, "w") as f:
            f.write("5\tid1\tok\tpesan\nrusak\n")
        self.assertEqual(hq.results(), [(5, "id1", "ok", "pesan")])


if __name__ == "__main__":
    unittest.main()
