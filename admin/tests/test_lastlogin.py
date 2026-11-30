import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.lastlogin import LastLogin, fmt_epoch  # noqa: E402

DAY = 86400
NOW = 1_800_000_000


class LastLoginTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.log = os.path.join(self.tmp, "mail.log")
        self.tsv = os.path.join(self.tmp, "last-login.tsv")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def ll(self, tsv=True, now=NOW):
        return LastLogin(self.log, self.tsv if tsv else None, ttl=0, clock=lambda: now)

    def test_tsv_ok(self):
        self.write(self.tsv, "#generated\t%d\n#since\t%d\na@x.go.id\t1000\nB@x.go.id\t5\nsalah\t7\nc@x.go.id\tabc\n"
                   % (NOW - 60, NOW - 400 * DAY))
        ll = self.ll()
        self.assertEqual(ll.get(), {"a@x.go.id": 1000})
        self.assertEqual(ll.state(), "ok")
        self.assertEqual(ll.since(), NOW - 400 * DAY)
        self.assertEqual(ll.generated(), NOW - 60)

    def test_tsv_stale(self):
        self.write(self.tsv, "#generated\t%d\n#since\t1\na@x.go.id\t1000\n" % (NOW - 7200))
        ll = self.ll()
        self.assertEqual(ll.state(), "stale")
        self.assertEqual(ll.get(), {"a@x.go.id": 1000})

    def test_missing_without_log(self):
        ll = self.ll()
        self.assertEqual(ll.state(), "missing")
        self.assertEqual(ll.get(), {})
        self.assertIsNone(ll.since())

    def test_fallback_scan_both_formats(self):
        self.write(self.log,
                   "2026-11-01T08:00:00.100000+07:00 h dovecot: imap-login: Login: user=<Lama@x.go.id>, method=PLAIN\n"
                   "2026-11-02T08:00:00+00:00 h dovecot: imap-login: Logged in: user=<baru@x.go.id>, method=PLAIN\n"
                   "2026-11-03T08:00:00+00:00 h dovecot: pop3-login: Logged in: user=<pop@x.go.id>\n"
                   "rusak tanpa stempel imap-login: Logged in: user=<x@x.go.id>\n"
                   "2026-11-04T08:00:00+00:00 h dovecot: imap-login: Disconnected: user=<d@x.go.id>\n")
        ll = self.ll(tsv=False)
        got = ll.get()
        self.assertEqual(sorted(got), ["baru@x.go.id", "lama@x.go.id", "pop@x.go.id"])
        self.assertEqual(got["baru@x.go.id"], 1793606400)
        self.assertEqual(ll.state(), "missing")

    def test_tsv_preferred_over_log(self):
        self.write(self.log, "2026-11-02T08:00:00+00:00 h dovecot: imap-login: Logged in: user=<log@x.go.id>\n")
        self.write(self.tsv, "#generated\t%d\n#since\t1\na@x.go.id\t1000\n" % NOW)
        self.assertEqual(list(self.ll().get()), ["a@x.go.id"])

    def test_inactive_old_login(self):
        self.write(self.tsv, "#generated\t%d\n#since\t%d\nlama@x.go.id\t%d\nbaru@x.go.id\t%d\n"
                   % (NOW, NOW - 400 * DAY, NOW - 200 * DAY, NOW - 10 * DAY))
        ll = self.ll()
        self.assertIs(ll.inactive("lama@x.go.id", NOW, 180), True)
        self.assertIs(ll.inactive("baru@x.go.id", NOW, 180), False)

    def test_inactive_no_record_coverage(self):
        self.write(self.tsv, "#generated\t%d\n#since\t%d\n" % (NOW, NOW - 200 * DAY))
        self.assertIs(self.ll().inactive("x@x.go.id", NOW, 180), True)
        self.write(self.tsv, "#generated\t%d\n#since\t%d\n" % (NOW, NOW - 30 * DAY))
        self.assertIsNone(self.ll().inactive("x@x.go.id", NOW, 180))

    def test_inactive_unknown_when_stale_or_missing(self):
        self.write(self.tsv, "#generated\t%d\n#since\t%d\n" % (NOW - 7200, NOW - 400 * DAY))
        self.assertIsNone(self.ll().inactive("x@x.go.id", NOW, 180))
        self.assertIsNone(self.ll(tsv=False).inactive("x@x.go.id", NOW, 180))

    def test_fmt_epoch(self):
        self.assertEqual(fmt_epoch(None), "")
        self.assertRegex(fmt_epoch(NOW), r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")


if __name__ == "__main__":
    unittest.main()
