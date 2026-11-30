"""Penangguhan otomatis sisi panel: menerapkan kejadian dari mailserver, dedupe, hold vs suspend, pemulihan, balapan tulis."""
import json
import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.autosuspend import AutoSuspend  # noqa: E402
from app.audit import AuditLog  # noqa: E402
from app.config import Config  # noqa: E402
from app.dms_store import DmsStore, SEND_HOLD_ACTION, SEND_SUSPEND_ACTION  # noqa: E402
from app.holdq import HoldQueue  # noqa: E402
from test_core import DOM, TmpCase  # noqa: E402
import test_web  # noqa: E402
from test_web import SUPER_PW, HELP_PW  # noqa: E402

A, B, C = "budi@" + DOM, "siti@" + DOM, "andi@" + DOM


def rd(path):
    with open(path) as f:
        return f.read()


def event(t, email, act="hold", hour=150, day=150, mx=10, why="jam"):
    return "%d\t%s\t%s\t%d\t%d\t%d\t%s\n" % (t, email, act, hour, day, mx, why)


class AutoSuspendUnitTest(TmpCase):
    def setUp(self):
        super().setUp()
        self.hq = os.path.join(self.tmp, "holdq")
        os.makedirs(os.path.join(self.hq, "req"))
        os.makedirs(os.path.join(self.hq, "out"))
        self.cfg = Config(dms_dir=self.dms, data_dir=self.data, domain=DOM, holdq_dir=self.hq)
        self.store = DmsStore(self.dms, self.data, DOM, 1024)
        for e in (A, B, C):
            self.store.add_account(e, "{SHA512-CRYPT}$6$a$b", 100)
        self.audit = AuditLog(self.data)
        self.a = AutoSuspend(self.cfg, self.store, self.audit, HoldQueue(self.hq))
        self.ev = os.path.join(self.hq, "out", "autosuspend-events.tsv")
        self.send = os.path.join(self.dms, "postfix-send-access.cf")
        self.now = int(time.time())

    def write_events(self, *lines, beat=None):
        with open(self.ev, "w") as f:
            f.write("#generated\t%d\n" % (beat or self.now))
            f.write("".join(lines))

    def audit_text(self):
        return rd(self.audit.path)

    def test_applies_hold_and_suspend_with_manual_file_format_and_audit(self):
        self.write_events(event(self.now - 5, A, "hold"), event(self.now - 4, B, "suspend", 20, 600, 5, "hari"))
        self.assertEqual(self.a.poll(), 2)
        self.assertEqual(rd(self.send).splitlines(), ["%s\t%s" % (A, SEND_HOLD_ACTION), "%s\t%s" % (B, SEND_SUSPEND_ACTION)])
        # identik dengan set_send manual
        self.store.set_send(C, "hold")
        self.assertIn("%s\t%s" % (C, SEND_HOLD_ACTION), rd(self.send).splitlines())
        log = self.audit_text()
        self.assertIn("tangguhkan_otomatis", log)
        self.assertIn(A, log)
        self.assertIn("melebihi batas per 24 jam", log)
        recs = self.a.records()
        self.assertEqual(set(recs), {A, B})
        self.assertEqual((recs[A]["reason"], recs[A]["hour"], recs[A]["action"]), ("jam", 150, "hold"))
        self.assertEqual(json.loads(rd(os.path.join(self.data, "autosuspend.json")))["records"][B]["day"], 600)
        self.assertEqual(oct(os.stat(os.path.join(self.data, "autosuspend.json")).st_mode & 0o777), "0o600")

    def test_dedupe_same_event_and_unchanged_file(self):
        self.write_events(event(self.now - 5, A))
        self.assertEqual(self.a.poll(), 1)
        n = len(self.audit_text().splitlines())
        self.assertEqual(self.a.poll(), 0)                # berkas tidak berubah
        self.assertEqual(self.a.poll(force=True), 0)      # dibaca ulang: id sama tidak diterapkan lagi
        # panel dimulai ulang: JSON menyimpan id yang sudah terlihat
        b = AutoSuspend(self.cfg, self.store, self.audit, HoldQueue(self.hq))
        self.assertEqual(b.poll(), 0)
        self.assertEqual(len(self.audit_text().splitlines()), n)
        self.assertEqual(rd(self.send).count(A), 1)

    def test_already_restricted_unknown_old_exempt_and_bad_lines_skipped(self):
        self.store.set_send(B, "suspend")
        self.cfg.as_exempt = (C,)
        self.write_events(event(self.now - 5, B, "hold"), event(self.now - 5, C), event(self.now - 5, "ghost@" + DOM),
                          event(self.now - 25 * 3600, A), "rusak\n", "1\tx;y@z\thold\t1\t1\t1\tjam\n",
                          event(self.now - 5, "a b@" + DOM))
        self.assertEqual(self.a.poll(), 0)
        self.assertEqual(rd(self.send).splitlines(), ["%s\t%s" % (B, SEND_SUSPEND_ACTION)])   # B tidak ditimpa jadi hold
        self.assertEqual(self.a.records(), {})
        self.assertIn("sudah_dibatasi", self.audit_text())
        self.assertIn("dikecualikan", self.audit_text())

    def test_disabled_does_nothing(self):
        self.cfg.auto_suspend = False
        self.write_events(event(self.now - 5, A))
        self.assertEqual(self.a.poll(), 0)
        self.assertFalse(os.path.exists(self.send))

    def test_restore_clears_and_requests_autoclear_and_manual_allow_drops_record(self):
        self.write_events(event(self.now - 5, A), event(self.now - 5, B))
        self.a.poll()
        self.assertTrue(self.a.restore(A))
        self.assertEqual(self.store.get_restrictions(A)["send"], "allow")
        self.assertNotIn(A, self.a.records())
        reqs = [rd(os.path.join(self.hq, "req", n)) for n in os.listdir(os.path.join(self.hq, "req"))]
        self.assertEqual(reqs, ["autoclear %s\n" % A])
        # pemulihan manual lewat set_send: rekaman hilang sendiri saat dibaca
        self.store.set_send(B, "allow")
        self.assertEqual(self.a.records(), {})
        # kejadian lama tidak menerapkan ulang setelah pemulihan
        self.assertEqual(self.a.poll(force=True), 0)
        self.assertEqual(self.store.get_restrictions(A)["send"], "allow")

    def test_restore_when_request_dir_missing_still_restores(self):
        self.write_events(event(self.now - 5, A))
        self.a.poll()
        os.rmdir(os.path.join(self.hq, "req"))
        self.assertFalse(self.a.restore(A))
        self.assertEqual(self.store.get_restrictions(A)["send"], "allow")

    def test_unwritable_target_retried_not_marked_seen(self):
        self.write_events(event(self.now - 5, A))
        orig = self.store.set_send

        def boom(*a, **k):
            raise OSError("disk penuh")
        self.store.set_send = boom
        self.assertEqual(self.a.poll(), 0)
        self.store.set_send = orig
        self.assertEqual(self.a.poll(), 1)
        self.assertEqual(self.store.get_restrictions(A)["send"], "hold")

    def test_heartbeat(self):
        self.assertEqual(self.a.heartbeat()[0], "missing")
        self.write_events(beat=self.now - 10)
        self.assertEqual(self.a.heartbeat(self.now)[0], "ok")
        self.write_events(beat=self.now - 3600)
        self.assertEqual(self.a.heartbeat(self.now)[0], "stale")

    def test_concurrent_with_manual_set_send_keeps_every_line(self):
        users = ["u%02d@%s" % (i, DOM) for i in range(20)]
        for u in users:
            self.store.add_account(u, "{SHA512-CRYPT}$6$a$b", 100)
        self.write_events(*[event(self.now - 5, u) for u in users[:10]])
        manual = users[10:]

        def man(u):
            self.store.set_send(u, "suspend")
        ts = [threading.Thread(target=self.a.poll)] + [threading.Thread(target=man, args=(u,)) for u in manual]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        rs = self.store.restrictions()
        self.assertEqual([u for u in users if rs[u]["send"] != "allow"], users)
        self.assertEqual(len(rd(self.send).splitlines()), 20)


class AutoSuspendConfigTest(unittest.TestCase):
    def test_env(self):
        c = Config.from_env({"AUTO_SUSPEND_PER_HOUR": "30", "AUTO_SUSPEND_PER_DAY": "x", "AUTO_SUSPEND_ACTION": "Suspend",
                             "AUTO_SUSPEND_EXEMPT": " A@x.id, ,b@x.id ", "AUTO_SUSPEND_ENABLED": "0"})
        self.assertEqual((c.as_per_hour, c.as_per_day, c.as_action, c.as_exempt, c.auto_suspend),
                         (30, 500, "suspend", ("a@x.id", "b@x.id"), False))
        d = Config.from_env({"AUTO_SUSPEND_ACTION": "hapus"})
        self.assertEqual((d.as_per_hour, d.as_action, d.auto_suspend, d.as_exempt), (100, "hold", True, ()))


class AutoSuspendWebTest(unittest.TestCase):
    client = test_web.WebTest.client
    login = test_web.WebTest.login

    def setUp(self):
        test_web.WebTest.setUp(self)
        self.hq = os.path.join(self.tmp, "holdq")
        os.makedirs(os.path.join(self.hq, "req"))
        os.makedirs(os.path.join(self.hq, "out"))
        self.cfg.holdq_dir = self.hq
        self.app.autosuspend.events_path = os.path.join(self.hq, "out", "autosuspend-events.tsv")
        self.app.autosuspend.holdq = HoldQueue(self.hq)
        self.c = self.login("budi", SUPER_PW)
        self.c.post("/accounts/new", local="budi", quota_mb="100", generate="1")
        self.hd = self.login("sari", HELP_PW)
        self.now = int(time.time())
        with open(self.app.autosuspend.events_path, "w") as f:
            f.write("#generated\t%d\n%s" % (self.now, event(self.now - 60, A, "hold", 130, 140, 10, "jam")))

    def test_page_load_applies_and_shows_badge_reason_and_restore(self):
        body = self.c.req("GET", "/accounts")[2]
        self.assertIn("Ditangguhkan otomatis", body)
        self.assertEqual(self.app.store.get_restrictions(A)["send"], "hold")
        acct = self.c.req("GET", "/account?email=" + A)[2]
        self.assertIn("Ditangguhkan otomatis", acct)
        self.assertIn("melebihi batas per jam", acct)
        self.assertIn("130 penerima per jam", acct)
        self.assertIn('action="/account/autosuspend/restore"', acct)
        self.assertIn("Batas penangguhan otomatis: 100 penerima/jam", acct)
        self.assertNotRegex(acct, r"<script(?![^>]*\ssrc=)")
        self.assertNotIn("/account/autosuspend/restore", self.hd.req("GET", "/account?email=" + A)[2])
        self.assertIn("Ditangguhkan otomatis", self.hd.req("GET", "/account?email=" + A)[2])

    def test_restore_route(self):
        self.c.req("GET", "/accounts")
        self.assertEqual(self.hd.post("/account/autosuspend/restore", email=A)[0], 403)
        self.assertEqual(self.c.req("POST", "/account/autosuspend/restore", {"email": A, "csrf": "x"})[0], 403)
        self.assertEqual(self.app.store.get_restrictions(A)["send"], "hold")
        st, _, _ = self.c.post("/account/autosuspend/restore", email=A)
        self.assertEqual(st, 303)
        self.assertEqual(self.app.store.get_restrictions(A)["send"], "allow")
        self.assertNotIn("Ditangguhkan otomatis", self.c.req("GET", "/accounts")[2])
        reqs = os.listdir(os.path.join(self.hq, "req"))
        self.assertEqual([rd(os.path.join(self.hq, "req", n)) for n in reqs], ["autoclear %s\n" % A])
        log = rd(os.path.join(self.cfg.data_dir, "audit.log"))
        self.assertIn("pulihkan_otomatis", log)
        self.c.post("/account/autosuspend/restore", email="x@evil.id")
        self.assertEqual(len(os.listdir(os.path.join(self.hq, "req"))), 1)   # akun tak dikenal: tidak ada permintaan baru
        # tidak diterapkan lagi oleh kejadian lama
        self.c.req("GET", "/accounts")
        self.assertEqual(self.app.store.get_restrictions(A)["send"], "allow")

    def test_manual_allow_from_form_also_requests_autoclear(self):
        self.c.req("GET", "/accounts")
        self.c.post("/account/restrictions", email=A, send="allow")
        self.assertEqual(self.app.store.get_restrictions(A)["send"], "allow")
        self.assertEqual([rd(os.path.join(self.hq, "req", n)) for n in os.listdir(os.path.join(self.hq, "req"))], ["autoclear %s\n" % A])

    def test_manual_allow_without_auto_record_still_requests_autoclear(self):
        self.app.store.set_send(A, "hold")
        self.app.autosuspend.records = lambda *a, **k: {}
        self.c.req("GET", "/accounts")
        self.c.post("/account/restrictions", email=A, send="allow")
        self.assertEqual(self.app.store.get_restrictions(A)["send"], "allow")
        self.assertEqual([rd(os.path.join(self.hq, "req", n)) for n in os.listdir(os.path.join(self.hq, "req"))], ["autoclear %s\n" % A])

    def test_heartbeat_warning_when_detector_stale(self):
        with open(self.app.autosuspend.events_path, "w") as f:
            f.write("#generated\t%d\n" % (self.now - 7200))
        self.assertIn("Skrip deteksi di mailserver tidak terlihat aktif", self.c.req("GET", "/account?email=" + A)[2])


if __name__ == "__main__":
    unittest.main()
