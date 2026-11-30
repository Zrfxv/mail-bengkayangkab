"""Data pegawai, BUP, status pensiun, impor CSV, dan CLI."""
import contextlib
import datetime
import io
import json
import os
import stat
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import cli, employees as E, employees_import as I  # noqa: E402
from app.config import Config  # noqa: E402
from test_core import DOM, TmpCase  # noqa: E402

D = datetime.date
TODAY = D(2026, 11, 30)
NIP1 = "198503171010011001"  # lahir 1985-03-17


def mk_nip(y, m, d, tail="101001" "1" "001"):
    return "%04d%02d%02d%s" % (y, m, d, tail)


class Base(TmpCase):
    def setUp(self):
        super().setUp()
        self.cats = E.load_categories(self.data)
        self.cfg = Config()
        self.store = E.EmployeeStore(self.data)

    def put(self, email, **f):
        return self.store.set(email + "@" + DOM, f, "tester", self.cats, TODAY)


class ValidationTest(Base):
    def v(self, **raw):
        return E.validate_employee(raw, self.cats, TODAY)

    def test_nip_valid_fills_birth(self):
        r = self.v(nip=NIP1)
        self.assertEqual(r["tgl_lahir"], "1985-03-17")

    def test_nip_invalid(self):
        for bad in ("12345", NIP1 + "1", "19850317101001100a", "198513171010011001", "198502301010011001",
                    "198502291010011001", "299001011010011001", "18990101101001100" + "1", "20300101101001100" + "1"):
            with self.assertRaises(E.EmployeeError, msg=bad):
                self.v(nip=bad)

    def test_leap_day_valid(self):
        self.assertEqual(self.v(nip=mk_nip(1984, 2, 29))["tgl_lahir"], "1984-02-29")

    def test_birth_conflict_with_nip(self):
        with self.assertRaises(E.EmployeeError) as c:
            self.v(nip=NIP1, tgl_lahir="1985-03-18")
        self.assertNotIn(NIP1, str(c.exception))
        self.assertEqual(self.v(nip=NIP1, tgl_lahir="1985-03-17")["tgl_lahir"], "1985-03-17")

    def test_birth_only_and_range(self):
        self.assertEqual(self.v(tgl_lahir="1990-01-31")["tgl_lahir"], "1990-01-31")
        for bad in ("1990-02-30", "1990-13-01", "31-01-1990", "2027-01-01", "2020-01-01", "1900-01-01"):
            with self.assertRaises(E.EmployeeError, msg=bad):
                self.v(tgl_lahir=bad)

    def test_jenis_kategori_override(self):
        self.assertEqual(self.v(jenis="Non-ASN")["jenis"], "nonasn")
        for raw in ({"jenis": "swasta"}, {"kategori": "tidak_ada"}, {"bup_override": "49"}, {"bup_override": "76"},
                    {"bup_override": "abc"}):
            with self.assertRaises(E.EmployeeError, msg=str(raw)):
                self.v(**raw)
        self.assertEqual(self.v(bup_override="60")["bup_override"], 60)

    def test_akhir_kontrak_only_for_pppk_nonasn(self):
        self.assertEqual(self.v(jenis="pppk", akhir_kontrak="2027-01-31")["akhir_kontrak"], "2027-01-31")
        with self.assertRaises(E.EmployeeError):
            self.v(jenis="pns", akhir_kontrak="2027-01-31")
        with self.assertRaises(E.EmployeeError):
            self.v(akhir_kontrak="2027-01-31")
        with self.assertRaises(E.EmployeeError):
            self.v(jenis="pppk", akhir_kontrak="2027-02-30")

    def test_name_cleaned(self):
        self.assertEqual(self.v(nama="  Budi \t  Santoso\n")["nama"], "Budi Santoso")
        with self.assertRaises(E.EmployeeError):
            self.v(nama="x" * 101)


class RetirementTest(Base):
    def test_end_of_month(self):
        emp = {"tgl_lahir": "1985-03-17", "kategori": "administrasi"}
        self.assertEqual(E.tanggal_pensiun(emp, self.cats), D(2043, 3, 31))
        self.assertEqual(E.tmt_pensiun(emp, self.cats), D(2043, 4, 1))

    def test_leap_birth_and_december(self):
        self.assertEqual(E.tanggal_pensiun({"tgl_lahir": "1984-02-29", "kategori": "administrasi"}, self.cats), D(2042, 2, 28))
        self.assertEqual(E.tanggal_pensiun({"tgl_lahir": "1986-02-28", "kategori": "pimpinan_tinggi"}, self.cats), D(2046, 2, 28))
        dec = {"tgl_lahir": "1968-12-05", "kategori": "administrasi"}
        self.assertEqual(E.tanggal_pensiun(dec, self.cats), D(2026, 12, 31))
        self.assertEqual(E.tmt_pensiun(dec, self.cats), D(2027, 1, 1))

    def test_birthday_convention(self):
        emp = {"tgl_lahir": "1984-02-29", "kategori": "administrasi"}
        self.assertEqual(E.tanggal_pensiun(emp, self.cats, "tanggal_lahir"), D(2042, 2, 28))
        emp = {"tgl_lahir": "1985-03-17", "kategori": "administrasi"}
        self.assertEqual(E.tanggal_pensiun(emp, self.cats, "tanggal_lahir"), D(2043, 3, 17))

    def test_override_wins_and_special_category(self):
        emp = {"tgl_lahir": "1985-03-17", "kategori": "administrasi", "bup_override": 60}
        self.assertEqual(E.tanggal_pensiun(emp, self.cats), D(2045, 3, 31))
        self.assertEqual(E.tanggal_pensiun({"tgl_lahir": "1960-05-01", "kategori": "dosen"}, self.cats), D(2025, 5, 31))
        self.assertEqual(E.bup_effective({"kategori": "fungsional_ahli_utama"}, self.cats), 65)
        self.assertEqual(E.bup_effective({"kategori": "pimpinan_tinggi"}, self.cats), 60)
        # 'lainnya' tanpa override: tidak bisa dihitung
        self.assertIsNone(E.tanggal_pensiun({"tgl_lahir": "1985-03-17", "kategori": "lainnya"}, self.cats))
        self.assertIsNotNone(E.tanggal_pensiun({"tgl_lahir": "1985-03-17", "kategori": "lainnya", "bup_override": 62}, self.cats))

    def st(self, emp, today=TODAY):
        return E.status(emp, today, self.cfg, self.cats)

    def pns(self, lahir_tahun, bulan, hari=10):
        return {"tgl_lahir": "%04d-%02d-%02d" % (lahir_tahun, bulan, hari), "kategori": "administrasi", "jenis": "pns"}

    def test_status_boundaries(self):
        # tanggal pensiun = 2026-11-30 (hari ini): belum lewat, jadi pensiun_segera
        self.assertEqual(self.st(self.pns(1968, 11))["flags"], ["pensiun_segera"])
        # kemarin: sudah pensiun
        self.assertEqual(self.st(self.pns(1968, 11), D(2026, 12, 1))["flags"], ["sudah_pensiun"])
        # tepat 3 bulan: 2027-02-28 termasuk
        self.assertEqual(self.st(self.pns(1969, 2))["flags"], ["pensiun_segera"])
        # lewat 3 bulan: 2027-03-31 aktif
        self.assertEqual(self.st(self.pns(1969, 3))["flags"], ["aktif"])
        self.assertEqual(self.st({})["flags"], ["belum_diisi"])
        self.assertEqual(self.st({"jenis": "pns", "nama": "A"})["flags"], ["belum_diisi"])

    def test_status_contract(self):
        mk = lambda d: {"jenis": "pppk", "akhir_kontrak": d}
        self.assertEqual(self.st(mk("2026-11-29"))["flags"], ["kontrak_berakhir"])
        self.assertEqual(self.st(mk("2026-11-30"))["flags"], ["kontrak_segera"])
        self.assertEqual(self.st(mk("2027-01-29"))["flags"], ["kontrak_segera"])  # tepat 60 hari
        self.assertEqual(self.st(mk("2027-01-30"))["flags"], ["aktif"])

    def test_status_multiple_flags_and_sort(self):
        emp = {"jenis": "pppk", "tgl_lahir": "1968-12-05", "kategori": "administrasi", "akhir_kontrak": "2026-12-15"}
        s = self.st(emp)
        self.assertEqual(s["flags"], ["pensiun_segera", "kontrak_segera"])
        self.assertEqual(s["sort"], D(2026, 12, 15))

    def test_config_windows(self):
        cfg = Config()
        cfg.pensiun_warn_months = 1
        self.assertEqual(E.status(self.pns(1969, 2), TODAY, cfg, self.cats)["flags"], ["aktif"])
        cfg = Config.from_env({"PENSIUN_WARN_MONTHS": "99", "PENSIUN_CONVENTION": "x", "INACTIVE_DAYS": "30"})
        self.assertEqual((cfg.pensiun_warn_months, cfg.pensiun_convention, cfg.inactive_days), (3, "akhir_bulan", 30))


class CategoriesTest(Base):
    def test_bundled_has_basis_and_unverified_flag(self):
        for c in self.cats.ordered():
            self.assertTrue(c["dasar"])
        self.assertTrue(self.cats.get("lainnya")["verifikasi"])
        self.assertFalse(self.cats.get("administrasi")["verifikasi"])
        self.assertIn("Pasal 239", self.cats.get("fungsional_ahli_utama")["dasar"])
        self.assertEqual(self.cats.warning, "")

    def test_override_file(self):
        with open(os.path.join(self.data, "bup-kategori.json"), "w") as f:
            json.dump({"version": 1, "kategori": [{"id": "x", "label": "X", "bup": 61}]}, f)
        c = E.load_categories(self.data)
        self.assertEqual(c.bup("x"), 61)
        self.assertIsNone(c.get("administrasi"))
        self.assertEqual(c.source, "timpaan")

    def test_corrupt_override_falls_back(self):
        p = os.path.join(self.data, "bup-kategori.json")
        for body in ("{bukan json", json.dumps({"version": 1, "kategori": [{"id": "x", "label": "X", "bup": 99}]}),
                     json.dumps({"version": 2, "kategori": []})):
            with open(p, "w") as f:
                f.write(body)
            c = E.load_categories(self.data)
            self.assertEqual(c.bup("administrasi"), 58)
            self.assertTrue(c.warning)


class StoreTest(Base):
    def test_missing_file_is_empty(self):
        self.assertEqual(self.store.all(), {})
        self.assertFalse(os.path.exists(self.store.path))

    def test_atomic_write_and_mode(self):
        self.put("budi", nama="Budi", nip=NIP1, jenis="pns", kategori="administrasi")
        self.assertEqual(stat.S_IMODE(os.stat(self.store.path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.data, ".employees.lock")).st_mode), 0o600)
        self.assertEqual([f for f in os.listdir(self.data) if f.startswith(".tmp-")], [])
        rec = self.store.get("budi@" + DOM)
        self.assertEqual(rec["tgl_lahir"], "1985-03-17")
        self.assertEqual(rec["oleh"], "tester")

    def test_update_keeps_and_clear(self):
        self.put("budi", nama="Budi", jenis="pns", kategori="administrasi")
        self.put("budi", nama="Budi S")  # kolom lain tidak berubah
        rec = self.store.get("budi@" + DOM)
        self.assertEqual((rec["nama"], rec["kategori"]), ("Budi S", "administrasi"))
        self.store.set("budi@" + DOM, {}, "t", self.cats, TODAY, clear=("kategori",))
        self.assertNotIn("kategori", self.store.get("budi@" + DOM))

    def test_failed_validation_does_not_write(self):
        with self.assertRaises(E.EmployeeError):
            self.put("budi", nip="123")
        self.assertFalse(os.path.exists(self.store.path))

    def test_duplicate_nip(self):
        self.put("budi", nip=NIP1)
        with self.assertRaises(E.EmployeeError) as c:
            self.put("siti", nip=NIP1)
        self.assertIn("budi@" + DOM, str(c.exception))
        self.assertNotIn(NIP1, str(c.exception))
        self.put("budi", nama="Budi")  # NIP sendiri tidak dianggap duplikat

    def test_new_nip_replaces_old_birth(self):
        self.put("budi", nip=NIP1)
        self.put("budi", nip=mk_nip(1990, 5, 5))
        self.assertEqual(self.store.get("budi@" + DOM)["tgl_lahir"], "1990-05-05")

    def test_delete_and_corrupt_file(self):
        self.put("budi", nama="Budi")
        self.assertTrue(self.store.delete("budi@" + DOM))
        self.assertFalse(self.store.delete("budi@" + DOM))
        with open(self.store.path, "w") as f:
            f.write("{rusak")
        with self.assertRaises(E.EmployeeError):
            self.store.all()
        with self.assertRaises(E.EmployeeError):
            self.put("budi", nama="X")  # tidak menimpa berkas rusak
        with open(self.store.path) as f:
            self.assertEqual(f.read(), "{rusak")

    def test_mask(self):
        self.assertEqual(E.mask_nip(NIP1), "1985" + "*" * 14)


def accounts_file(case, names):
    with open(os.path.join(case.dms, "postfix-accounts.cf"), "w") as f:
        for n in names:
            f.write("%s@%s|{SHA512-CRYPT}$6$x$y\n" % (n, DOM))
    return {"%s@%s" % (n, DOM) for n in names}


class ImportTest(Base):
    def run_import(self, data, names=("budi", "siti", "agus")):
        acc = accounts_file(self, names)
        res = I.parse(data, DOM, acc)
        I.preview(res, self.store, self.cats, "t", TODAY)
        return res

    CSV = ("email,nama,nip,tanggal_lahir,jenis,jabatan_kategori,bup_override,akhir_kontrak\n"
           "budi@%s,Budi,%s,,pns,administrasi,,\n"
           "siti@%s,Siti,,1990-01-01,pppk,,,2027-06-30\n") % (DOM, NIP1, DOM)

    def test_bom_comma_and_preview_writes_nothing(self):
        res = self.run_import(("\ufeff" + self.CSV).encode("utf-8"))
        self.assertEqual((res.valid, res.errors, res.skipped, res.fatal), (2, [], 0, ""))
        self.assertFalse(os.path.exists(self.store.path))

    def test_semicolon_and_aliases(self):
        text = "Email;Nama;Tgl Lahir;Jenis;Kategori\nbudi@%s;Budi;1990-01-01;pns;administrasi\n" % DOM
        res = self.run_import(text.encode())
        self.assertEqual((res.valid, res.errors), (1, []))
        self.assertEqual(res.rows[0][2]["kategori"], "administrasi")

    def test_error_rows_and_nip_not_leaked(self):
        bad = "198513171010011001"
        text = ("email,nama,nip,jenis\n"
                "budi@%s,Budi,%s,pns\n"             # baris 2: NIP tanggal salah
                "hantu@%s,Hantu,,pns\n"             # baris 3: akun tidak ada
                "siti@%s,Siti,%s,pns\n"             # baris 4: valid
                "agus@%s,Agus,%s,pns\n"             # baris 5: NIP ganda dengan baris 4
                "budi@%s,Budi,,pns\n"               # baris 6: email ganda di berkas
                "x@lain.go.id,X,,pns\n"             # baris 7: domain lain
                ",,,\n"                             # baris 8: kosong
                "siti2@%s,,,\n") % (DOM, bad, DOM, DOM, NIP1, DOM, NIP1, DOM, DOM)
        res = self.run_import(text.encode(), names=("budi", "siti", "agus", "siti2"))
        nums = [n for n, _ in res.errors]
        self.assertEqual(nums, [2, 3, 5, 6, 7])
        self.assertEqual([r[0] for r in res.rows], [4])
        self.assertEqual(res.skipped, 2)
        blob = "\n".join(m for _, m in res.errors)
        self.assertNotIn(bad, blob)
        self.assertNotIn(NIP1, blob)
        self.assertIn("hantu@" + DOM, blob)

    def test_fatal_cases(self):
        self.assertTrue(self.run_import(b"").fatal)
        self.assertTrue(self.run_import(b"nama,nip\nA,1\n").fatal)
        self.assertTrue(self.run_import(b"\xff\xfe\x00bad").fatal)
        self.assertTrue(self.run_import(b"email,email\n").fatal)
        big = "email\n" + "".join("u%d@%s\n" % (i, DOM) for i in range(I.MAX_ROWS + 1))
        res = I.parse(big, DOM, set())
        self.assertIn("Terlalu banyak", res.fatal)
        self.assertTrue(I.parse(b"x" * (I.MAX_BYTES + 1), DOM, set()).fatal)

    def test_apply_atomic_and_skip_errors(self):
        text = ("email,nama,nip\nbudi@%s,Budi,%s\nsiti@%s,Siti,123\n") % (DOM, NIP1, DOM)
        res = self.run_import(text.encode())
        n, errs = I.apply(res, self.store, self.cats, "t", TODAY)
        self.assertEqual((n, len(errs)), (0, 1))
        self.assertFalse(os.path.exists(self.store.path))
        n, errs = I.apply(res, self.store, self.cats, "t", TODAY, skip_errors=True)
        self.assertEqual(n, 1)
        self.assertEqual(list(self.store.all()), ["budi@" + DOM])

    def test_import_never_clears(self):
        self.put("budi", nama="Budi", jenis="pns", kategori="administrasi")
        res = self.run_import(("email,nama,jenis\nbudi@%s,,\n" % DOM).encode())
        self.assertEqual((res.valid, res.skipped), (0, 1))
        res = self.run_import(("email,nama\nbudi@%s,Baru\n" % DOM).encode())
        I.apply(res, self.store, self.cats, "t", TODAY)
        rec = self.store.get("budi@" + DOM)
        self.assertEqual((rec["nama"], rec["kategori"]), ("Baru", "administrasi"))

    def test_sample_csv(self):
        path = os.path.join(os.path.dirname(__file__), "..", "..", "docs", "contoh-data-pegawai.csv")
        with open(path, "rb") as f:
            data = f.read()
        names = [l.split(b"@")[0].decode() for l in data.splitlines()[1:]]
        res = I.parse(data, DOM, accounts_file(self, names))
        I.preview(res, self.store, self.cats, "t", TODAY)
        self.assertEqual((res.fatal, res.errors, res.valid), ("", [], 5))


class CliTest(Base):
    def run_cli(self, argv, stdin=b""):
        env = {"ADMIN_DMS_DIR": self.dms, "ADMIN_DATA_DIR": self.data, "ALLOWED_DOMAIN": DOM}
        out, err = io.StringIO(), io.StringIO()
        sin = mock.Mock()
        sin.buffer = io.BytesIO(stdin)
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "stdin", sin), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_preview_does_not_write_and_apply_does(self):
        accounts_file(self, ["budi", "siti"])
        path = os.path.join(self.tmp, "p.csv")
        with open(path, "w") as f:
            f.write("email,nama,nip\nbudi@%s,Budi,%s\nsiti@%s,Siti,xx\n" % (DOM, NIP1, DOM))
        code, out, err = self.run_cli(["import-employees", path])
        self.assertEqual(code, 0)
        self.assertIn("Baris valid: 1, galat: 1", out)
        self.assertNotIn(NIP1, out + err)
        self.assertFalse(os.path.exists(self.store.path))
        code, out, err = self.run_cli(["import-employees", path, "--apply"])
        self.assertEqual(code, 1)
        self.assertFalse(os.path.exists(self.store.path))
        code, out, err = self.run_cli(["import-employees", path, "--apply", "--skip-errors"])
        self.assertEqual(code, 0)
        self.assertIn("Diterapkan: 1", out)
        self.assertEqual(list(self.store.all()), ["budi@" + DOM])
        self.assertEqual(stat.S_IMODE(os.stat(self.store.path).st_mode), 0o600)

    def test_stdin_and_missing_file(self):
        accounts_file(self, ["budi"])
        code, out, _ = self.run_cli(["import-employees", "-", "--apply"], ("email,nama\nbudi@%s,Budi\n" % DOM).encode())
        self.assertEqual((code, self.store.get("budi@" + DOM)["nama"]), (0, "Budi"))
        self.assertEqual(self.run_cli(["import-employees", os.path.join(self.tmp, "tidak-ada.csv")])[0], 1)

    def test_list_retirement(self):
        accounts_file(self, ["budi", "siti"])
        self.put("budi", nip=NIP1, jenis="pns", kategori="administrasi")
        code, out, _ = self.run_cli(["list-retirement"])
        self.assertEqual(code, 0)
        self.assertIn("siti@%s\t\tbelum_diisi\t-\t-" % DOM, out)
        self.assertIn("2043-03-31", out)
        self.assertNotIn(NIP1, out)


if __name__ == "__main__":
    unittest.main()
