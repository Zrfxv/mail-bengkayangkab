"""Pencarian di halaman Pensiun dan Arsip & pembersihan (1.1.2): kolom yang dicocokkan, NIP, persistensi q, filter status, XSS, halaman."""
import os
import re
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import test_pensiun_web as tp  # noqa: E402
from test_pensiun_web import addr, wr, NIP_A, NIP_B  # noqa: E402
from app import employees  # noqa: E402

XSS = "<script>alert(1)</script>"


class CariTest(unittest.TestCase):
    setUp1 = tp.PensiunWebTest.setUp
    setUp0 = tp.PensiunWebTest.setUp0
    client = tp.PensiunWebTest.client
    login = tp.PensiunWebTest.login
    add = tp.PensiunWebTest.add

    def setUp(self):
        self.setUp1()

    def emp(self, local, nama, nip, kategori="administrasi"):
        self.add(local)
        cats = employees.load_categories(self.cfg.data_dir)
        self.app.employees.set(addr(local), {"nama": nama, "nip": nip, "kategori": kategori, "jenis": "pns"}, "uji", cats)

    def pens(self, c, qs):
        st, _, body = c.req("GET", "/pensiun" + qs)
        self.assertEqual(st, 200)
        return body

    def table(self, body):
        return body.split("<tbody>")[1].split("</tbody>")[0]

    # ---- Pensiun ----
    def test_match_each_field_for_superadmin(self):
        self.emp("budi.s", "Budi Santoso", NIP_A)
        self.emp("sari.w", "Sari Wulan", NIP_B, kategori="dosen")
        for q, ada, tidak in (("budi.s", "budi.s@", "sari.w@"), ("WULAN", "sari.w@", "budi.s@"),
                              (NIP_A[:10], "budi.s@", "sari.w@"), ("pejabat administrasi", "budi.s@", "sari.w@")):
            t = self.table(self.pens(self.sup, "?q=" + q.replace(" ", "+")))
            self.assertIn(ada, t, q)
            self.assertNotIn(tidak, t, q)

    def test_helpdesk_cannot_probe_nip(self):
        self.emp("budi.s", "Budi Santoso", NIP_A)
        for c in (self.hlp,):
            body = self.pens(c, "?q=" + NIP_A[:12])
            self.assertNotIn("budi.s@", self.table(body))
            self.assertIn("Tidak ada hasil untuk", body)
            self.assertNotIn("NIP", body.split('class="search"')[1].split("</form>")[0])
            self.assertIn("budi.s@", self.table(self.pens(c, "?q=santoso")))
        self.assertIn("NIP", self.pens(self.sup, "").split('class="search"')[1].split("</form>")[0])

    def test_query_kept_across_tabs_and_pages(self):
        self.emp("budi.s", "Budi Santoso", NIP_A)
        body = self.pens(self.sup, "?q=budi")
        self.assertIn('<input type="hidden" name="filter" value="all">', body)
        tabs = body.split('<div class="tabs">')[1].split("</div>")[0]
        self.assertEqual(len(re.findall(r'href="/pensiun\?q=budi&amp;filter=', tabs)), 5)
        self.assertIn("1 hasil untuk", body)
        self.assertIn('href="/pensiun?filter=all"', body)   # reset
        # query dengan karakter khusus ikut ter-encode di tautan
        body = self.pens(self.sup, "?q=a%26b+c")
        self.assertIn("q=a%26b%20c&amp;filter=", body)

    def test_counts_follow_query(self):
        self.emp("budi.s", "Budi Santoso", NIP_A)
        self.emp("sari.w", "Sari Wulan", NIP_B)
        b = self.pens(self.sup, "")
        self.assertRegex(b, r'class="tab on" href="[^"]*">Semua yang punya tanggal <span class="count">2</span>')
        b = self.pens(self.sup, "?q=sari")
        self.assertRegex(b, r'class="tab on" href="[^"]*">Semua yang punya tanggal <span class="count">1</span>')

    def test_xss_and_empty_state(self):
        body = self.pens(self.sup, "?q=" + "%3Cscript%3Ealert(1)%3C/script%3E")
        self.assertNotIn(XSS, body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)
        self.assertIn("Tidak ada hasil untuk &ldquo;&lt;script&gt;", body)
        self.assertIn(">Reset<", body)
        long = self.pens(self.sup, "?q=" + "a" * 200)
        self.assertIn("a" * 64, long)
        self.assertNotIn("a" * 65, long)

    def test_pensiun_pagination_bounds(self):
        for i in range(55):
            self.emp("u%02d" % i, "Pegawai %02d" % i, "")
            self.app.employees.set(addr("u%02d" % i), {"tgl_lahir": "1970-01-01"}, "uji", employees.load_categories(self.cfg.data_dir))
        b = self.pens(self.sup, "?q=u&page=2")
        self.assertIn("Halaman 2 dari 2", b)
        self.assertIn("q=u&amp;filter=all&amp;page=1", b)
        self.assertIn("Halaman 2 dari 2", self.pens(self.sup, "?q=u&page=99"))
        self.assertIn("Halaman 1 dari 2", self.pens(self.sup, "?q=u&page=-3"))
        self.assertIn("Halaman 1 dari 2", self.pens(self.sup, "?q=u&page=abc"))

    def test_nip_not_in_logs_or_audit(self):
        self.emp("budi.s", "Budi Santoso", NIP_A)
        self.pens(self.sup, "?q=" + NIP_A)
        self.assertNotIn(NIP_A, tp.rd(self.app.audit.path))

    # ---- Arsip & pembersihan ----
    def seed(self, n_jobs=3, n_arch=2):
        now = int(time.time())
        rows = "#generated\t%d\n" % now
        states = ("waiting", "failed", "cancelled", "recreated", "purged", "archiving")
        for i in range(n_jobs):
            rows += "%s\t%s\t%d\t%d\t0\tnone\t\tcatatan\n" % (addr("akun%02d" % i), states[i % 6], now - 86400 - i, now + 86400)
        wr(os.path.join(self.app.mailops.out_dir, "jobs.tsv"), rows)
        ar = "#generated\t%d\n" % now
        for i in range(n_arch):
            ep = 1767268800 + i * 86400 * 40   # 2026-01-01 12:00 UTC dan seterusnya
            f = "%s__%s__%s.tar.gz.age" % (tp.DOM, "arsip%02d" % i, time.strftime("%Y%m%d-%H%M%S", time.gmtime(ep)))
            ar += "%s\t2048\t%d\t%s\tage\n" % (f, ep, addr("arsip%02d" % i))
        wr(os.path.join(self.app.mailops.out_dir, "archives.tsv"), ar)

    def mops(self, qs=""):
        st, _, body = self.sup.req("GET", "/mailops" + qs)
        self.assertEqual(st, 200)
        return body

    def test_mailops_search_email_status_label_archive_and_date(self):
        self.seed(6, 2)
        b = self.mops("?q=akun03")
        self.assertIn(addr("akun03"), b)
        self.assertNotIn(addr("akun02"), b)
        b = self.mops("?q=gagal")            # label status
        self.assertIn(addr("akun01"), b)
        self.assertNotIn(addr("akun00"), b)
        b = self.mops("?q=arsip01")           # nama arsip dan email
        self.assertIn("__arsip01__", b)
        self.assertNotIn("__arsip00__", b)
        when = time.strftime("%Y-%m-%d", time.localtime(1767268800 + 86400 * 40))
        b = self.mops("?q=" + when)           # tanggal sebagai teks
        self.assertIn("__arsip01__", b)
        self.assertNotIn("__arsip00__", b)

    def test_mailops_status_filter(self):
        self.seed(6, 0)
        for st, state_idx in (("waiting", 0), ("failed", 1), ("cancelled", 2), ("recreated", 3), ("purged", 4), ("archiving", 5)):
            b = self.mops("?status=" + st)
            self.assertIn(addr("akun%02d" % state_idx), b, st)
            self.assertEqual(len(set(re.findall(r"akun\d\d@", b.split("<h2>Arsip</h2>")[0].split("<h2>Pembersihan</h2>")[1]))), 1, st)
        b = self.mops("?status=ngawur")
        self.assertIn(addr("akun05"), b)
        self.assertIn('<option value="failed" selected>Gagal</option>', self.mops("?status=failed"))
        b = self.mops("?status=failed&q=akun00")
        self.assertIn("Tidak ada hasil untuk", b)

    def test_mailops_xss_and_empty_state(self):
        self.seed(2, 1)
        b = self.mops("?q=%3Cscript%3Ealert(1)%3C/script%3E")
        self.assertNotIn(XSS, b)
        self.assertIn("Tidak ada hasil untuk &ldquo;&lt;script&gt;", b)
        self.assertIn('href="/mailops">Reset', b)
        self.assertEqual(self.sup.req("GET", "/mailops?q=x&status=%3Cb%3E")[0], 200)

    def test_mailops_pagination_keeps_query_and_status(self):
        self.seed(60, 60)
        b = self.mops("?q=akun&status=all&jp=1&ap=1")
        self.assertIn("q=akun&amp;status=all&amp;jp=2&amp;ap=1", b)
        b = self.mops("?q=akun&status=waiting")
        self.assertIn("10 hasil", b)
        b = self.mops("?jp=3&ap=99")
        self.assertIn("Halaman 3 dari 3", b)
        self.assertIn("Halaman 3 dari 3", self.mops("?jp=1&ap=99"))
        self.assertIn("Halaman 1 dari 3", self.mops("?jp=0&ap=x"))

    def test_mailops_search_superadmin_only_and_buttons_remain(self):
        self.seed(2, 1)
        self.assertEqual(self.hlp.req("GET", "/mailops?q=akun")[0], 403)
        self.assertIn("/mailops/restore?email=", self.mops("?q=akun00"))


if __name__ == "__main__":
    unittest.main()
