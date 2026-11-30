import os
import tempfile
import unittest

from app.mailops import MailOps, MailOpsError, valid_email

D = "bengkayangkab.go.id"


class MailOpsClientTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = self.tmp.name
        os.makedirs(os.path.join(self.base, "req"))
        os.makedirs(os.path.join(self.base, "out"))
        self.m = MailOps(self.base, D)

    def reqs(self):
        d = os.path.join(self.base, "req")
        return [open(os.path.join(d, n), encoding="utf-8").read() for n in sorted(os.listdir(d))]

    def out(self, name, text):
        with open(os.path.join(self.base, "out", name), "w", encoding="utf-8") as f:
            f.write(text)

    def test_submit_retire_and_cancel_write_whitelisted_lines(self):
        rid = self.m.submit_retire("budi@" + D, True)
        self.assertRegex(rid, r"^[0-9a-f]{32}$")
        self.assertTrue(os.path.exists(os.path.join(self.base, "req", rid + ".req")))
        self.m.submit_retire("siti@" + D, False)
        self.m.submit_cancel("budi@" + D)
        self.m.submit_refresh()
        self.assertEqual(self.reqs().count("refresh\n"), 1)
        self.assertEqual(sorted(self.reqs()),
                         sorted(["retire budi@%s 1\n" % D, "retire siti@%s 0\n" % D, "cancel budi@%s\n" % D, "refresh\n"]))

    def test_invalid_emails_rejected_and_nothing_written(self):
        bad = ["../x@" + D, "a/b@" + D, "Budi@" + D, "budi@other.go.id", "budi@" + D + " 1", "budi@" + D + "\nrefresh",
               "bu..di@" + D, ".budi@" + D, "budi.@" + D, "budi", "", None, "budi@" + D + "@" + D, "-x@" + D,
               "a" * 65 + "@" + D, "budi@" + D + "/..", "$(id)@" + D]
        for b in bad:
            with self.assertRaises(MailOpsError, msg=repr(b)):
                self.m.submit_retire(b, False)
            with self.assertRaises(MailOpsError, msg=repr(b)):
                self.m.submit_cancel(b)
        self.assertEqual(self.reqs(), [])

    def test_domain_optional(self):
        MailOps(self.base).submit_retire("budi@lain.go.id", False)
        self.assertTrue(valid_email("a@b.c"))
        self.assertFalse(valid_email("a@b..c"))

    def test_missing_dir_and_too_many_pending(self):
        with self.assertRaises(MailOpsError):
            MailOps(os.path.join(self.base, "tidak-ada"), D).submit_refresh()
        for _ in range(50):
            self.m.submit_refresh()
        with self.assertRaises(MailOpsError):
            self.m.submit_refresh()

    def test_reports_missing_state(self):
        self.assertEqual(self.m.state(), "missing")
        self.assertEqual((self.m.jobs(), self.m.archives(), self.m.results()), ([], [], []))

    def test_state_ok_and_stale(self):
        self.out("jobs.tsv", "#generated\t1000\n")
        self.assertEqual(self.m.state(now=1100), "ok")
        self.assertEqual(self.m.state(now=1000 + 601), "stale")
        self.assertEqual(self.m.age(now=1100), 100)

    def test_jobs_parsed_and_malformed_skipped(self):
        a = "%s__budi__20260101-000000.tar.gz.age" % D
        self.out("jobs.tsv",
                 "#generated\t1000\n"
                 "budi@%s\twaiting\t100\t900\t1\tdone\t%s\tarsip selesai\n" % (D, a)
                 + "siti@%s\tpurged\t200\t0\t0\tnone\t\tkotak surel dihapus\n" % D
                 + "../x@%s\twaiting\t1\t1\t0\tnone\t\t\n" % D
                 + "x@%s\tdihapus-semua\t1\t1\t0\tnone\t\t\n" % D
                 + "y@%s\twaiting\t1\t1\t0\tnone\t../../x\t\n" % D
                 + "kurang\tkolom\n")
        jobs = self.m.jobs()
        self.assertEqual([j.email for j in jobs], ["siti@" + D, "budi@" + D])
        b = jobs[1]
        self.assertEqual((b.state, b.requested, b.purge_after, b.archive, b.archive_state, b.archive_file),
                         ("waiting", 100, 900, True, "done", a))

    def test_archives_and_results(self):
        a = "%s__budi__20260101-000000.tar.gz" % D
        self.out("archives.tsv", "#generated\t5\n%s\t1234\t50\tbudi@%s\tplain\n" % (a, D)
                 + "evil\t1\t1\tbudi@%s\tplain\n" % D + "%s\t1\t1\tbudi@%s\trot13\n" % (a, D))
        arch = self.m.archives()
        self.assertEqual(len(arch), 1)
        self.assertEqual((arch[0].file, arch[0].bytes, arch[0].epoch, arch[0].enc), (a, 1234, 50, "plain"))
        self.out("results.tsv", "10\taa\tok\tsatu\n20\tbb\tgagal\tdua\tcatatan\nrusak\n")
        res = self.m.results()
        self.assertEqual([r.id for r in res], ["bb", "aa"])
        self.assertEqual(res[0].status, "gagal")


if __name__ == "__main__":
    unittest.main()
