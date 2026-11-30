"""Antarmuka panel data pegawai, Pensiun, impor CSV, arsip dan pembersihan (hak akses, CSRF, audit tanpa NIP)."""
import datetime
import http.client
import json
import os
import re
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import test_web  # noqa: E402
from test_web import DOM, SUPER_PW, HELP_PW  # noqa: E402
from app import employees  # noqa: E402
from app.web import parse_multipart  # noqa: E402

TODAY = datetime.date.today()
NIP_A = "198503171010011001"       # lahir 1985-03-17
NIP_B = "197001012000122001"       # lahir 1970-01-01
BOUNDARY = "----testbatas"


def multipart(fields, files=None, boundary=BOUNDARY, close=True):
    out = b""
    for k, v in fields.items():
        out += ('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (boundary, k, v)).encode()
    for k, (fn, data) in (files or {}).items():
        out += ('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: text/csv\r\n\r\n' % (boundary, k, fn)).encode()
        out += data + b"\r\n"
    if close:
        out += ("--%s--\r\n" % boundary).encode()
    return out


def rd(path):
    with open(path) as f:
        return f.read()


def wr(path, text):
    with open(path, "w") as f:
        f.write(text)


def addr(local):
    return "%s@%s" % (local, DOM)


class PensiunWebTest(unittest.TestCase):
    setUp0 = test_web.WebTest.setUp
    client = test_web.WebTest.client
    login = test_web.WebTest.login

    def setUp(self):
        self.setUp0()
        self.cfg.mailops_dir = os.path.join(self.tmp, "mailops")
        for d in ("req", "out"):
            os.makedirs(os.path.join(self.cfg.mailops_dir, d))
        self.app.mailops.req_dir = os.path.join(self.cfg.mailops_dir, "req")
        self.app.mailops.out_dir = os.path.join(self.cfg.mailops_dir, "out")
        self.sup = self.login("budi", SUPER_PW)
        self.hlp = self.login("sari", HELP_PW)

    # ---- bantu ----
    def add(self, *locals_):
        for l in locals_:
            self.sup.req("GET", "/accounts/new")
            st, _, _ = self.sup.post("/accounts/new", local=l, quota_mb="50", generate="1")
            self.assertEqual(st, 303)

    def reqs(self):
        d = self.app.mailops.req_dir
        return sorted(rd(os.path.join(d, n)).strip() for n in os.listdir(d) if n.endswith(".req"))

    def audit_text(self):
        return rd(self.app.audit.path)

    def upload(self, client, data, fields=None, path="/pensiun/import", raw=None, ctype=None):
        client.req("GET", path)
        f = {"csrf": client.csrf}
        f.update(fields or {})
        body = raw if raw is not None else multipart(f, {"berkas": ("x.csv", data)})
        return client.req("POST", path, raw=body, headers={"Content-Type": ctype or "multipart/form-data; boundary=" + BOUNDARY})

    def csv(self, *rows, header="email,nama,nip,jenis,jabatan_kategori"):
        return ("\n".join((header,) + rows) + "\n").encode()

    # ---- tanpa data ----
    def test_pages_render_without_any_data_files(self):
        self.add("budi.s")
        for c in (self.sup, self.hlp):
            for path in ("/accounts", "/pensiun", "/accounts?filter=tidak_aktif", "/accounts?filter=belum_diisi", "/accounts?sort=pensiun",
                         "/account?email=" + addr("budi.s")):
                self.assertEqual(c.req("GET", path)[0], 200, path)
        body = self.sup.req("GET", "/pensiun")[2]
        self.assertIn("Belum ada data pegawai", body)
        for path in ("/mailops", "/pensiun/import", "/accounts/new"):
            self.assertEqual(self.sup.req("GET", path)[0], 200, path)
        self.assertIn("Laporan arsip dan pembersihan belum ada", self.sup.req("GET", "/mailops")[2])
        # folder mailops hilang sama sekali
        self.app.mailops.req_dir = self.app.mailops.out_dir = os.path.join(self.tmp, "tidak-ada")
        self.assertEqual(self.sup.req("GET", "/mailops")[0], 200)
        self.assertIn("Tidak ada akun yang dipilih", self.follow_text(self.sup.post("/accounts/bulk-delete")))

    def follow_text(self, resp):
        return self.sup.follow(resp)[2]

    def test_corrupt_employees_file_does_not_break_pages(self):
        self.add("budi.s")
        wr(self.app.employees.path, "{rusak")
        for path in ("/accounts", "/pensiun", "/account?email=" + addr("budi.s")):
            st, _, body = self.sup.req("GET", path)
            self.assertEqual(st, 200, path)
            self.assertIn("employees.json", body)

    # ---- data pegawai ----
    def test_super_saves_employee_data_helpdesk_cannot(self):
        self.add("budi.s")
        em = addr("budi.s")
        form = dict(email=em, nama="Budi Santoso", nip=NIP_A, tgl_lahir="", jenis="pns", kategori="administrasi", bup_override="", akhir_kontrak="")
        st, h, _ = self.hlp.post("/account/employee", **form)
        self.assertEqual(st, 403)
        self.assertEqual(self.app.employees.all(), {})
        st, h, _ = self.sup.post("/account/employee", **form)
        self.assertEqual((st, h["location"]), (303, "/account?email=" + em.replace("@", "%40")))
        rec = self.app.employees.get(em)
        self.assertEqual((rec["nama"], rec["tgl_lahir"]), ("Budi Santoso", "1985-03-17"))
        body = self.sup.req("GET", "/account?email=" + em)[2]
        self.assertIn(NIP_A, body)                       # superadmin melihat NIP di isian
        self.assertIn("31/03/2043", body)                 # BUP 58
        hbody = self.hlp.req("GET", "/account?email=" + em)[2]
        self.assertNotIn(NIP_A, hbody)
        self.assertNotIn("198503", hbody)
        self.assertIn("Budi Santoso", hbody)
        self.assertIn(employees.mask_nip(NIP_A), hbody)
        self.assertNotIn('name="nip"', hbody)
        self.assertNotIn("/account/employee", hbody)
        # audit: nama kolom, bukan nilai
        a = self.audit_text()
        self.assertIn("ubah_pegawai", a)
        self.assertNotIn(NIP_A, a)
        self.assertNotIn("Budi Santoso", a)
        # kolom dikosongkan pada penyimpanan berikutnya
        form.update(nama="", nip="", tgl_lahir="")
        self.sup.post("/account/employee", **form)
        self.assertEqual(self.app.employees.get(em)["jenis"], "pns")
        self.assertNotIn("nip", self.app.employees.get(em))

    def test_employee_validation_error_is_flashed_without_nip(self):
        self.add("budi.s")
        em = addr("budi.s")
        st, h, _ = self.sup.post("/account/employee", email=em, nama="", nip="123", tgl_lahir="", jenis="", kategori="", bup_override="", akhir_kontrak="")
        body = self.sup.follow((st, h, ""))[2]
        self.assertIn("NIP harus 18 digit", body)
        self.assertIn("gagal", self.audit_text())
        self.assertNotIn('"target": "123', self.audit_text())

    def test_employee_routes_need_csrf_and_login(self):
        self.add("budi.s")
        em = addr("budi.s")
        for path, form in (("/account/employee", {"email": em}), ("/pensiun/import/apply", {"id": "0" * 32}), ("/mailops", {}),
                           ("/mailops/cancel", {"email": em})):
            st, _, _ = self.sup.req("POST", path, dict(form, csrf="salah"))
            self.assertEqual(st, 403, path)
            st, h, _ = self.client().req("POST", path, dict(form, csrf="x"))
            self.assertIn(st, (303, 403), path)
        st, _, _ = self.sup.req("POST", "/pensiun/import", raw=multipart({"csrf": "salah"}, {"berkas": ("x.csv", b"email\n")}),
                                headers={"Content-Type": "multipart/form-data; boundary=" + BOUNDARY})
        self.assertEqual(st, 403)
        self.assertEqual(self.app.employees.all(), {})

    def test_new_account_with_employee_data_and_validation_before_create(self):
        self.sup.req("GET", "/accounts/new")
        st, _, _ = self.sup.post("/accounts/new", local="rina.a", quota_mb="50", generate="1", nama="Rina", nip=NIP_B, jenis="pns", kategori="fungsional_ahli_madya")
        self.assertEqual(st, 303)
        self.assertEqual(self.app.employees.get(addr("rina.a"))["tgl_lahir"], "1970-01-01")
        # NIP ganda: akun kedua TIDAK dibuat
        st, _, body = self.sup.post("/accounts/new", local="rina.b", quota_mb="50", generate="1", nip=NIP_B)
        self.assertEqual(st, 400)
        self.assertIn("NIP sudah dipakai", body)
        self.assertFalse(self.app.store.has_account(addr("rina.b")))
        self.assertNotIn(NIP_B, self.audit_text())

    # ---- daftar: pencarian, filter, urut ----
    def seed(self):
        self.add("lama", "dekat", "jauh", "kontrak", "kosong")
        cats = employees.load_categories(self.cfg.data_dir)
        near_birth = datetime.date(TODAY.year - 58, TODAY.month, 1)     # pensiun akhir bulan ini
        for local, f in (
                ("lama", dict(nama="Pak Lama", tgl_lahir="1960-01-15", jenis="pns", kategori="administrasi")),
                ("dekat", dict(nama="Bu Dekat", tgl_lahir=near_birth.isoformat(), jenis="pns", kategori="administrasi")),
                ("jauh", dict(nama="Mas Jauh", nip="199501011020121001", jenis="pns", kategori="administrasi")),
                ("kontrak", dict(nama="Bu Kontrak", tgl_lahir="1990-05-05", jenis="pppk", kategori="administrasi", akhir_kontrak="2020-01-01"))):
            self.app.employees.set(addr(local), f, "uji", cats)

    def emails_in(self, body):
        return re.findall(r'name="emails" value="([a-z.]+)@', body)

    def test_search_by_name_and_nip_superadmin_only_and_never_prints_nip(self):
        self.seed()
        sup = self.sup.req("GET", "/accounts?q=mas+jauh")[2]
        self.assertEqual(self.emails_in(sup), ["jauh"])
        self.assertEqual(self.emails_in(self.sup.req("GET", "/accounts?q=1995010110")[2]), ["jauh"])
        for c in (self.sup, self.hlp):
            self.assertNotIn("199501011020121001", c.req("GET", "/accounts?q=1995010110")[2])
        hl = self.hlp.req("GET", "/accounts?q=1995010110")[2]
        self.assertIn("Tidak ada akun", hl)
        self.assertIn("Mas Jauh", self.hlp.req("GET", "/accounts?q=mas")[2])
        self.assertNotIn("1995010110", self.hlp.req("GET", "/accounts?q=mas")[2])

    def test_filters_and_pensiun_sort(self):
        self.seed()

        def ids(path):
            body = self.sup.req("GET", path)[2]
            return re.findall(r'href="/account\?email=([a-z.]+)%40', body)
        self.assertEqual(sorted(set(ids("/accounts?filter=sudah_pensiun"))), ["lama"])
        self.assertEqual(sorted(set(ids("/accounts?filter=pensiun_segera"))), ["dekat"])
        self.assertEqual(sorted(set(ids("/accounts?filter=kontrak"))), ["kontrak"])
        self.assertEqual(sorted(set(ids("/accounts?filter=belum_diisi"))), ["kosong"])
        order = list(dict.fromkeys(ids("/accounts?sort=pensiun")))
        self.assertEqual(order[:3], ["lama", "kontrak", "dekat"])     # tanggal terdekat (pensiun atau kontrak) dulu
        self.assertEqual(order[-1], "kosong")              # tanpa tanggal terakhir
        body = self.sup.req("GET", "/accounts")[2]
        self.assertIn("Sudah pensiun", body)
        self.assertIn("Kontrak berakhir", body)
        self.assertIn("Data pegawai belum diisi", body)
        self.assertIn("Pensiun %s" % employees.tanggal_pensiun(
            {"tgl_lahir": datetime.date(TODAY.year - 58, TODAY.month, 1).isoformat(), "kategori": "administrasi"},
            employees.load_categories(self.cfg.data_dir)).strftime("%d/%m/%Y"), body)

    def test_inactive_filter_warns_when_source_missing_then_uses_tsv(self):
        self.seed()
        body = self.sup.req("GET", "/accounts?filter=tidak_aktif")[2]
        self.assertIn("last-login.tsv", body)
        self.assertEqual(self.emails_in(body), [])
        tsv = os.path.join(self.tmp, "last-login.tsv")
        old = int(time.time()) - 400 * 86400
        with open(tsv, "w") as f:
            f.write("#generated\t%d\n#since\t%d\n%s\t%d\n" % (time.time(), old - 86400, addr("lama"), old))
        self.app.last.tsv = tsv
        self.app.last._ts = -1e9
        body = self.sup.req("GET", "/accounts?filter=tidak_aktif")[2]
        self.assertIn("lama", self.emails_in(body))
        self.assertIn("Tidak aktif", body)

    def test_pensiun_page_roles_and_content(self):
        self.seed()
        for c in (self.sup, self.hlp):
            st, _, body = c.req("GET", "/pensiun")
            self.assertEqual(st, 200)
            self.assertIn("Pak Lama", body)
            self.assertIn("Tabel BUP yang berlaku", body)
            self.assertNotIn("199501011020121001", body)
        self.assertIn("/pensiun/import", self.sup.req("GET", "/pensiun")[2])
        self.assertNotIn("/pensiun/import", self.hlp.req("GET", "/pensiun")[2])
        self.assertIn("Mas Jauh", self.sup.req("GET", "/pensiun")[2])
        self.assertNotIn("Mas Jauh", self.sup.req("GET", "/pensiun?filter=sudah_pensiun")[2])
        self.assertIn(">Pensiun<", self.hlp.req("GET", "/")[2])
        self.assertNotIn("Arsip &amp; pembersihan", self.hlp.req("GET", "/")[2])
        self.assertIn("Arsip &amp; pembersihan", self.sup.req("GET", "/")[2])

    def test_xss_in_employee_name_is_escaped_everywhere(self):
        self.add("xss.u")
        cats = employees.load_categories(self.cfg.data_dir)
        self.app.employees.set(addr("xss.u"), {"nama": "<script>alert(1)</script>", "tgl_lahir": "1960-01-15", "jenis": "pns", "kategori": "administrasi"}, "uji", cats)
        for path in ("/accounts", "/pensiun", "/account?email=" + addr("xss.u"), "/accounts?q=%3Cscript%3E"):
            body = self.sup.req("GET", path)[2]
            self.assertNotIn("<script>alert(1)", body, path)
        self.assertIn("&lt;script&gt;alert(1)", self.sup.req("GET", "/accounts")[2])

    # ---- impor CSV ----
    def test_import_preview_does_not_write_apply_writes(self):
        self.add("budi.s", "siti.r")
        data = self.csv(addr("budi.s") + ",Budi Santoso,%s,pns,administrasi" % NIP_A, addr("siti.r") + ",Siti,,pns,administrasi", addr("hantu") + ",X,,pns,administrasi")
        st, _, body = self.upload(self.sup, data)
        self.assertEqual(st, 200)
        self.assertIn("Pratinjau", body)
        self.assertIn("baris valid", body)
        self.assertIn("Baris 4", body)
        self.assertNotIn(NIP_A, body)
        self.assertEqual(self.app.employees.all(), {})
        files = [n for n in os.listdir(self.cfg.data_dir) if n.startswith("import-")]
        self.assertEqual(len(files), 1)
        self.assertRegex(files[0], r"^import-[0-9a-f]{32}\.json$")
        path = os.path.join(self.cfg.data_dir, files[0])
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        iid = re.search(r'name="id" value="([0-9a-f]{32})"', body).group(1)
        # galat tanpa "lewati": tidak ada yang ditulis, dan berkas pratinjau tetap dikonsumsi
        st, h, _ = self.sup.post("/pensiun/import/apply", id=iid)
        self.assertEqual(st, 303)
        self.assertIn("tidak ada data yang ditulis", self.sup.follow((st, h, ""))[2])
        self.assertEqual(self.app.employees.all(), {})
        self.assertFalse(os.path.exists(path))
        # unggah lagi, terapkan dengan lewati galat
        st, _, body = self.upload(self.sup, data)
        iid = re.search(r'name="id" value="([0-9a-f]{32})"', body).group(1)
        st, h, _ = self.sup.post("/pensiun/import/apply", id=iid, skip="1")
        self.assertEqual(h["location"], "/pensiun")
        self.assertIn("Impor selesai: 2 akun", self.sup.follow((st, h, ""))[2])
        self.assertEqual(set(self.app.employees.all()), {addr("budi.s"), addr("siti.r")})
        self.assertFalse([n for n in os.listdir(self.cfg.data_dir) if n.startswith("import-")])
        # dipakai sekali
        st, h, _ = self.sup.post("/pensiun/import/apply", id=iid, skip="1")
        self.assertIn("tidak ditemukan", self.sup.follow((st, h, ""))[2])
        a = self.audit_text()
        self.assertIn("impor_pegawai_pratinjau", a)
        self.assertIn("impor_pegawai", a)
        self.assertNotIn(NIP_A, a)

    def test_import_clean_file_applies_without_skip(self):
        self.add("budi.s")
        st, _, body = self.upload(self.sup, self.csv(addr("budi.s") + ",Budi,,pns,administrasi"))
        iid = re.search(r'name="id" value="([0-9a-f]{32})"', body).group(1)
        self.assertNotIn('name="skip"', body)
        self.sup.post("/pensiun/import/apply", id=iid)
        self.assertEqual(self.app.employees.get(addr("budi.s"))["nama"], "Budi")
        self.assertTrue(os.path.exists(os.path.join(self.cfg.pensiun_dir, "status.tsv")))

    def test_import_expiry_and_ownership_and_bad_id(self):
        self.add("budi.s")
        st, _, body = self.upload(self.sup, self.csv(addr("budi.s") + ",Budi,,pns,administrasi"))
        iid = re.search(r'name="id" value="([0-9a-f]{32})"', body).group(1)
        path = os.path.join(self.cfg.data_dir, "import-%s.json" % iid)
        raw = json.loads(rd(path))
        # milik pengguna lain
        self.app.admins.create("rudi", "Kuda-Biru-Lari-78", "superadmin")
        other = self.login("rudi", "Kuda-Biru-Lari-78")
        st, h, _ = other.post("/pensiun/import/apply", id=iid)
        self.assertIn("bukan milik sesi Anda", other.follow((st, h, ""))[2])
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.app.employees.all(), {})
        # kedaluwarsa
        raw["exp"] = int(time.time()) - 5
        wr(path, json.dumps(raw))
        st, h, _ = self.sup.post("/pensiun/import/apply", id=iid)
        self.assertIn("kedaluwarsa", self.sup.follow((st, h, ""))[2])
        self.assertEqual(self.app.employees.all(), {})
        self.assertFalse(os.path.exists(path))
        for bad in ("../../etc/passwd", "abc", "G" * 32, ""):
            st, h, _ = self.sup.post("/pensiun/import/apply", id=bad)
            self.assertEqual(st, 303)
            self.assertIn("Pratinjau tidak ditemukan", self.sup.follow((st, h, ""))[2])

    def test_stale_preview_files_are_purged_on_new_preview(self):
        self.add("budi.s")
        stale = os.path.join(self.cfg.data_dir, "import-%s.json" % ("a" * 32))
        wr(stale, "{}")
        old = time.time() - 3600
        os.utime(stale, (old, old))
        self.upload(self.sup, self.csv(addr("budi.s") + ",Budi,,pns,administrasi"))
        self.assertFalse(os.path.exists(stale))

    def test_import_roles(self):
        self.add("budi.s")
        self.assertEqual(self.hlp.req("GET", "/pensiun/import")[0], 403)
        st, _, _ = self.upload(self.hlp, self.csv(addr("budi.s") + ",Budi,,pns,administrasi"))
        self.assertEqual(st, 403)
        self.assertEqual(self.hlp.post("/pensiun/import/apply", id="0" * 32)[0], 403)
        self.assertEqual(self.hlp.post("/mailops/cancel", email=addr("budi.s"))[0], 403)
        self.assertEqual(self.hlp.req("GET", "/mailops")[0], 403)
        self.assertEqual(self.app.employees.all(), {})

    def test_import_size_limit_and_other_routes_keep_small_limit(self):
        self.add("budi.s")
        big = b"email,nama\n" + (addr("budi.s") + ",x\n").encode() * 30000        # lebih dari 512 KB
        self.assertGreater(len(big), 512 * 1024)
        try:
            st = self.upload(self.sup, big)[0]
        except (BrokenPipeError, ConnectionResetError):
            st = 413      # server menutup sambungan segera setelah header (isi tidak dibaca)
        self.assertEqual(st, 413)
        # tepat di bawah batas masih diproses
        ok = b"email,nama\n" + b"#" * 400000 + b"\n"
        st, _, body = self.upload(self.sup, ok)
        self.assertEqual(st, 200)
        # rute lain: 16 KB dan hanya urlencoded
        self.sup.req("GET", "/accounts/new")
        st, _, _ = self.sup.req("POST", "/accounts/new", raw=multipart({"csrf": self.sup.csrf, "local": "x"}),
                                headers={"Content-Type": "multipart/form-data; boundary=" + BOUNDARY})
        self.assertEqual(st, 415)
        st, _, _ = self.sup.req("POST", "/account/employee", raw=b"x" * 20000, headers={"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(st, 413)
        st, _, _ = self.sup.req("POST", "/pensiun/import", raw=b"a=1", headers={"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(st, 415)

    def test_import_rejects_broken_multipart(self):
        self.add("budi.s")
        good = multipart({"csrf": "x"}, {"berkas": ("x.csv", b"email\n")})
        cases = (b"bukan multipart sama sekali", good.replace(b"--" + BOUNDARY.encode() + b"--", b""),
                 multipart({"csrf": "x"}, {"berkas": ("x.csv", b"email\n")}, boundary="lain"), b"")
        for raw in cases:
            st, _, _ = self.sup.req("POST", "/pensiun/import", raw=raw, headers={"Content-Type": "multipart/form-data; boundary=" + BOUNDARY})
            self.assertEqual(st, 400, raw[:30])
        st, _, _ = self.sup.req("POST", "/pensiun/import", raw=good, headers={"Content-Type": "multipart/form-data"})   # tanpa boundary
        self.assertEqual(st, 400)
        # tanpa berkas
        self.sup.req("GET", "/pensiun/import")
        st, _, body = self.sup.req("POST", "/pensiun/import", raw=multipart({"csrf": self.sup.csrf}),
                                   headers={"Content-Type": "multipart/form-data; boundary=" + BOUNDARY})
        self.assertEqual(st, 400)
        self.assertIn("Unggahan tidak terbaca", body)
        self.assertEqual(self.app.employees.all(), {})

    def test_parse_multipart_unit(self):
        form, files, bad = parse_multipart("multipart/form-data; boundary=" + BOUNDARY, multipart({"a": "1"}, {"berkas": ("x.csv", b"p,q\r\n1,2\n")}))
        self.assertEqual((form, files, bad), ({"a": ["1"]}, {"berkas": b"p,q\r\n1,2\n"}, False))
        self.assertTrue(parse_multipart("multipart/form-data; boundary=" + BOUNDARY, b"junk")[2])
        many = multipart({"f%d" % i: "x" for i in range(20)})
        self.assertTrue(parse_multipart("multipart/form-data; boundary=" + BOUNDARY, many)[2])

    def test_import_bad_csv_shows_message_not_500(self):
        for data in (b"\xff\xfe\x00bukan utf8", b"nama,nip\nx,1\n", b"   \n"):
            st, _, body = self.upload(self.sup, data)
            self.assertIn(st, (200, 400))
        self.assertIn("wajib ada di baris pertama", self.upload(self.sup, b"nama,nip\nx,1\n")[2])

    # ---- hapus akun, arsip, pembersihan ----
    def test_delete_with_archive_writes_retire_and_removes_employee(self):
        self.add("budi.s")
        em = addr("budi.s")
        cats = employees.load_categories(self.cfg.data_dir)
        self.app.employees.set(em, {"nama": "Budi", "nip": NIP_A}, "uji", cats)
        self.sup.req("GET", "/account?email=" + em)
        st, h, _ = self.sup.post("/account/delete", email=em, confirm=em, archive="1")
        body = self.sup.follow((st, h, ""))[2]
        self.assertFalse(self.app.store.has_account(em))
        self.assertEqual(self.reqs(), ["retire %s 1" % em])
        self.assertNotIn(em, self.app.employees.all())
        self.assertIn("diarsipkan", body)
        self.assertIn("masa tenggang 30 hari", body)
        a = self.audit_text()
        for act in ("hapus_akun", "arsip_diminta", "pembersihan_diminta", "hapus_pegawai"):
            self.assertIn(act, a)
        self.assertNotIn(NIP_A, a)
        self.assertNotIn("Data surel di disk perlu dibersihkan manual", body)

    def test_delete_without_archive_still_sends_purge_unless_disabled(self):
        self.add("budi.s", "siti.r")
        em, em2 = addr("budi.s"), addr("siti.r")
        st, h, _ = self.sup.post("/account/delete", email=em, confirm=em)
        body = self.sup.follow((st, h, ""))[2]
        self.assertEqual(self.reqs(), ["retire %s 0" % em])
        self.assertIn("dibersihkan otomatis setelah masa tenggang 30 hari", body)
        self.assertNotIn("arsip_diminta", self.audit_text())
        self.assertIn("pembersihan_diminta", self.audit_text())
        # 1.0: pembersihan dimatikan
        self.cfg.purge_enabled = False
        st, h, _ = self.sup.post("/account/delete", email=em2, confirm=em2)
        body = self.sup.follow((st, h, ""))[2]
        self.assertEqual(self.reqs(), ["retire %s 0" % em])        # tidak bertambah
        self.assertIn("Data surel di disk perlu dibersihkan manual.", body)
        self.assertFalse(self.app.store.has_account(em2))

    def test_delete_with_archive_when_purge_disabled_sends_archive_only_request(self):
        self.cfg.purge_enabled = False
        self.add("budi.s")
        em = addr("budi.s")
        st, h, _ = self.sup.post("/account/delete", email=em, confirm=em, archive="1")
        body = self.sup.follow((st, h, ""))[2]
        self.assertEqual(self.reqs(), ["retire %s 1" % em])
        self.assertIn("MAILBOX_PURGE_ENABLED=0", body)
        self.assertNotIn("pembersihan_diminta", self.audit_text())

    def test_grace_zero_text(self):
        self.cfg.purge_grace_days = 0
        self.add("budi.s")
        em = addr("budi.s")
        st, h, _ = self.sup.post("/account/delete", email=em, confirm=em)
        self.assertIn("segera", self.sup.follow((st, h, ""))[2])

    def test_submit_failure_warns_audits_and_account_stays_deleted(self):
        self.add("budi.s")
        em = addr("budi.s")
        cats = employees.load_categories(self.cfg.data_dir)
        self.app.employees.set(em, {"nama": "Budi"}, "uji", cats)
        self.app.mailops.req_dir = os.path.join(self.tmp, "tidak-ada", "req")
        st, h, _ = self.sup.post("/account/delete", email=em, confirm=em, archive="1")
        body = self.sup.follow((st, h, ""))[2]
        self.assertEqual(st, 303)
        self.assertFalse(self.app.store.has_account(em))
        self.assertNotIn(em, self.app.employees.all())
        self.assertIn("gagal dikirim", body)
        self.assertIn("bersihkan_gagal", self.audit_text())

    def test_bulk_delete_confirm_has_archive_checkbox_and_sends_requests(self):
        self.add("budi.s", "siti.r")
        emails = [addr("budi.s"), addr("siti.r")]
        st, _, body = self.sup.post("/accounts/bulk-delete", emails=emails)
        self.assertEqual(st, 200)
        self.assertIn('name="archive"', body)
        self.assertIn("masa tenggang 30 hari", body)
        self.assertEqual(self.reqs(), [])
        st, h, _ = self.sup.post("/accounts/bulk-delete", emails=emails, confirm="ya", archive="1")
        self.assertEqual(self.reqs(), sorted("retire %s 1" % e for e in emails))
        self.assertIn("2 akun dihapus", self.sup.follow((st, h, ""))[2])
        self.assertEqual(self.app.store.list_accounts(), [])

    def test_account_page_delete_card_and_status_export(self):
        self.add("budi.s")
        body = self.sup.req("GET", "/account?email=" + addr("budi.s"))[2]
        self.assertIn('name="archive"', body)
        self.assertIn("Arsipkan isi kotak surel", body)
        self.assertNotIn('name="archive"', self.hlp.req("GET", "/account?email=" + addr("budi.s"))[2])

    # ---- arsip dan pembersihan ----
    def test_mailops_page_lists_jobs_archives_results_and_cancel(self):
        now = int(time.time())
        out = self.app.mailops.out_dir
        arch = "%s__%s__20260101-120000.tar.gz" % (DOM, "budi.s")
        wr(os.path.join(out, "jobs.tsv"),
            "#generated\t%d\n%s\twaiting\t%d\t%d\t1\tdone\t%s\tcatatan <b>x</b>\n" % (now, addr("budi.s"), now - 86400, now + 86400 * 29, arch))
        wr(os.path.join(out, "archives.tsv"), "#generated\t%d\n%s\t2048\t%d\t%s\tplain\n" % (now, arch, now, addr("budi.s")))
        wr(os.path.join(out, "results.tsv"), "%d\tabc\tok\tselesai <i>\n" % now)
        body = self.sup.req("GET", "/mailops")[2]
        self.assertIn(addr("budi.s"), body)
        self.assertIn("Menunggu masa tenggang", body)
        self.assertIn("TIDAK terenkripsi", body)
        self.assertIn("catatan &lt;b&gt;x&lt;/b&gt;", body)
        self.assertIn("selesai &lt;i&gt;", body)
        self.assertIn('action="/mailops/cancel"', body)
        st, h, _ = self.sup.post("/mailops/cancel", email=addr("budi.s"))
        self.assertEqual(self.reqs(), ["cancel %s" % addr("budi.s")])
        self.assertIn("pembersihan_batal", self.audit_text())
        st, h, _ = self.sup.post("/mailops/cancel", email="../etc/passwd")
        self.assertIn("tidak valid", self.sup.follow((st, h, ""))[2])
        self.assertEqual(len(self.reqs()), 1)
        st, h, _ = self.sup.post("/mailops")
        self.assertIn("refresh", self.reqs())

    def test_mailops_stale_report_warns(self):
        out = self.app.mailops.out_dir
        wr(os.path.join(out, "jobs.tsv"), "#generated\t%d\n" % (time.time() - 3600))
        self.assertIn("mungkin berhenti", self.sup.req("GET", "/mailops")[2])

    def test_export_pensiun_runs_after_employee_changes(self):
        self.add("budi.s")
        calls = []
        orig = self.app.export_pensiun
        self.app.export_pensiun = lambda: calls.append(1) or orig()
        self.sup.post("/account/employee", email=addr("budi.s"), nama="Budi", nip="", tgl_lahir="", jenis="", kategori="", bup_override="", akhir_kontrak="")
        self.assertEqual(len(calls), 1)
        self.sup.post("/account/delete", email=addr("budi.s"), confirm=addr("budi.s"))
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
