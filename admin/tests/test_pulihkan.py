"""Tombol Pulihkan akun: cuplikan saat hapus, pembuatan ulang, pembatalan pembersihan, penolakan, dan pemangkasan."""
import json
import os
import stat
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import test_pensiun_web as tp  # noqa: E402
from test_pensiun_web import NIP_A, addr, rd, wr  # noqa: E402
from test_web import DOM  # noqa: E402
from app import employees  # noqa: E402


class PulihkanTest(unittest.TestCase):
    setUp1 = tp.PensiunWebTest.setUp
    setUp0 = tp.PensiunWebTest.setUp0
    client = tp.PensiunWebTest.client
    login = tp.PensiunWebTest.login
    add = tp.PensiunWebTest.add
    reqs = tp.PensiunWebTest.reqs
    audit_text = tp.PensiunWebTest.audit_text

    def setUp(self):
        self.setUp1()

    def job(self, local, state="waiting", age=3600):
        now = int(time.time())
        wr(os.path.join(self.app.mailops.out_dir, "jobs.tsv"),
           "#generated\t%d\n%s\t%s\t%d\t%d\t0\tnone\t\tcatatan\n" % (now - age + age, addr(local), state, now - 86400, now + 86400))

    def delete_with_employee(self, local="budi.s", quota="200"):
        self.add(local)
        em = addr(local)
        self.sup.post("/account/quota", email=em, quota_mb=quota, quota_unit="mb")
        cats = employees.load_categories(self.cfg.data_dir)
        self.app.employees.set(em, {"nama": "Budi", "nip": NIP_A}, "uji", cats)
        self.sup.post("/account/restrictions", email=em, send="suspend")
        self.sup.req("GET", "/account?email=" + em)
        self.sup.post("/account/delete", email=em, confirm=em)
        return em

    def test_snapshot_taken_on_delete_private_and_without_nip_in_audit(self):
        em = self.delete_with_employee()
        snap = self.app.deleted.get(em)
        self.assertEqual(snap["quota_mb"], 200)
        self.assertEqual(snap["send"], "suspend")
        self.assertEqual(snap["employee"]["nip"], NIP_A)
        self.assertEqual(stat.S_IMODE(os.stat(self.app.deleted.path).st_mode), 0o600)
        self.assertNotIn(NIP_A, self.audit_text())

    def test_no_snapshot_when_no_job_is_created(self):
        self.app.cfg.purge_enabled = False
        self.add("budi.s")
        em = addr("budi.s")
        self.sup.post("/account/delete", email=em, confirm=em)
        self.assertIsNone(self.app.deleted.get(em))

    def test_bulk_delete_takes_snapshots(self):
        self.add("budi.s", "siti.r")
        self.sup.post("/accounts/bulk-delete", emails=[addr("budi.s"), addr("siti.r")], confirm="ya")
        self.assertEqual(self.app.deleted.get(addr("siti.r"))["quota_mb"], 50)

    def test_button_on_allowed_states_only(self):
        for state, shown in (("waiting", 1), ("archiving", 1), ("failed", 1), ("cancelled", 1), ("purged", 0), ("recreated", 0), ("archived", 0)):
            self.job("budi.s", state)
            body = self.sup.req("GET", "/mailops")[2]
            self.assertEqual("Pulihkan akun" in body, bool(shown), state)

    def test_restore_success(self):
        em = self.delete_with_employee()
        self.job("budi.s")
        self.reqs()
        st, _, form = self.sup.req("GET", "/mailops/restore?email=" + em)
        self.assertEqual(st, 200)
        self.assertIn('value="200"', form)
        self.assertIn("Budi", form)
        self.assertIn("data-pw-generate", form)
        st, h, _ = self.sup.post("/mailops/restore", email=em, password="Zq7-vNmte-Plorx-91", quota_mb="300", quota_unit="mb")
        self.assertEqual(st, 303)
        self.assertEqual(h["location"], "/account?email=" + em.replace("@", "%40"))
        body = self.sup.follow((st, h, ""))[2]
        self.assertIn("Surel lama akan muncul kembali", body)
        self.assertIn("Data pegawai dipulihkan", body)
        self.assertTrue(self.app.store.has_account(em))
        self.assertEqual(self.app.store.quota_mb(em), 300)
        self.assertEqual(self.app.employees.get(em)["nip"], NIP_A)
        self.assertEqual(self.app.store.get_restrictions(em)["send"], "suspend")
        self.assertIn("cancel %s" % em, self.reqs())
        self.assertIsNone(self.app.deleted.get(em))
        a = self.audit_text()
        self.assertIn("pulihkan_akun", a)
        self.assertNotIn(NIP_A, a)
        self.assertNotIn("Zq7-vNmte", a)

    def test_restore_generated_password_shown_once(self):
        em = self.delete_with_employee()
        self.job("budi.s", "cancelled")
        st, h, _ = self.sup.post("/mailops/restore", email=em, generate="1", quota_mb="50", quota_unit="mb")
        self.assertEqual(st, 303)
        self.assertTrue(self.app.store.has_account(em))
        self.assertIn("kata sandi", self.sup.follow((st, h, ""))[2].lower())

    def test_restore_rejects_existing_account(self):
        self.add("budi.s")
        self.job("budi.s")
        self.assertIn("sudah ada", self.sup.follow(self.sup.post("/mailops/restore", email=addr("budi.s"), generate="1", quota_mb="50"))[2])
        self.assertEqual(self.reqs(), [])

    def test_restore_rejects_purged(self):
        em = self.delete_with_employee()
        self.job("budi.s", "purged")
        st, h, _ = self.sup.post("/mailops/restore", email=em, generate="1", quota_mb="50")
        self.assertIn("sudah dibersihkan", self.sup.follow((st, h, ""))[2])
        self.assertFalse(self.app.store.has_account(em))
        self.assertNotIn("cancel %s" % em, self.reqs())
        self.assertEqual(self.sup.req("GET", "/mailops/restore?email=" + em)[0], 303)

    def test_restore_without_job_is_refused(self):
        st, h, _ = self.sup.post("/mailops/restore", email=addr("tidak.ada"), generate="1", quota_mb="50")
        self.assertIn("Tidak ada pekerjaan", self.sup.follow((st, h, ""))[2])

    def test_restore_missing_snapshot_works_without_employee_data(self):
        self.job("lama.v110")
        em = addr("lama.v110")
        st, h, _ = self.sup.post("/mailops/restore", email=em, generate="1", quota_mb="75", quota_unit="mb")
        self.assertEqual(st, 303)
        body = self.sup.follow((st, h, ""))[2]
        self.assertIn("Cuplikan data pegawai tidak ada", body)
        self.assertTrue(self.app.store.has_account(em))
        self.assertIsNone(self.app.employees.get(em))
        self.assertIn("cancel %s" % em, self.reqs())

    def test_restore_bad_password_keeps_everything_unchanged(self):
        em = self.delete_with_employee()
        self.job("budi.s")
        st, h, _ = self.sup.post("/mailops/restore", email=em, password="pendek", quota_mb="50")
        self.assertEqual(self.sup.follow((st, h, ""))[0], 200)
        self.assertFalse(self.app.store.has_account(em))
        self.assertNotIn("cancel %s" % em, self.reqs())
        self.assertIsNotNone(self.app.deleted.get(em))

    def test_restore_cancel_failure_is_a_warning(self):
        em = self.delete_with_employee()
        self.job("budi.s")
        self.app.mailops.req_dir = os.path.join(self.tmp, "tidak-ada", "req")
        st, h, _ = self.sup.post("/mailops/restore", email=em, generate="1", quota_mb="50")
        body = self.sup.follow((st, h, ""))[2]
        self.assertTrue(self.app.store.has_account(em))
        self.assertIn("pembatalan pembersihan gagal dikirim", body)

    def test_csrf_and_roles(self):
        em = self.delete_with_employee()
        self.job("budi.s")
        st, _, _ = self.sup.req("POST", "/mailops/restore", {"email": em, "generate": "1", "quota_mb": "50"})
        self.assertEqual(st, 403)
        self.assertFalse(self.app.store.has_account(em))
        self.assertEqual(self.hlp.req("GET", "/mailops/restore?email=" + em)[0], 403)
        self.assertEqual(self.hlp.post("/mailops/restore", email=em, generate="1", quota_mb="50")[0], 403)
        self.assertFalse(self.app.store.has_account(em))

    def test_snapshot_pruned_after_purge(self):
        em = self.delete_with_employee()
        self.job("budi.s", "waiting")
        self.sup.req("GET", "/mailops")
        self.assertIsNotNone(self.app.deleted.get(em))
        self.job("budi.s", "purged")
        self.sup.req("GET", "/mailops")
        self.assertIsNone(self.app.deleted.get(em))
        self.assertNotIn(em, rd(self.app.deleted.path))

    def test_prune_orphan_old_snapshot_only_with_fresh_report(self):
        self.app.deleted.put(addr("x.y"), {"deleted_at": int(time.time()) - 3 * 86400})
        self.app.deleted.put(addr("baru"), {"deleted_at": int(time.time())})
        self.app.prune_deleted()      # laporan tidak ada: jangan buang apa pun
        self.assertIsNotNone(self.app.deleted.get(addr("x.y")))
        wr(os.path.join(self.app.mailops.out_dir, "jobs.tsv"), "#generated\t%d\n" % int(time.time()))
        self.app.prune_deleted()
        self.assertIsNone(self.app.deleted.get(addr("x.y")))
        self.assertIsNotNone(self.app.deleted.get(addr("baru")))


if __name__ == "__main__":
    unittest.main()
