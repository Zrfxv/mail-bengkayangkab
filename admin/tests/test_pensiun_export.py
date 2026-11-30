"""Ekspor status.tsv untuk ringkasan bulanan: tanpa data pribadi, hanya akun yang ada, batas bulan."""
import datetime
import os
import stat
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import pensiun_export as X  # noqa: E402
from app.config import Config  # noqa: E402
from test_core import DOM  # noqa: E402
from test_employees import Base, D, NIP1, mk_nip  # noqa: E402


class ExportTest(Base):
    def setUp(self):
        super().setUp()
        self.pdir = os.path.join(self.tmp, "pensiun")
        os.makedirs(self.pdir)
        self.cfg = Config(data_dir=self.data, pensiun_dir=self.pdir)

    def write(self, accounts, today):
        path = X.tulis_status(self.cfg, [a + "@" + DOM for a in accounts], self.store, today, now=1700000000)
        with open(path, encoding="utf-8") as f:
            return path, f.read()

    def rows(self, text):
        return [l.split("\t") for l in text.splitlines() if not l.startswith("#")]

    def test_no_personal_data_and_mode(self):
        self.put("budi", nama="Budi\tSantoso\n<x>", nip=NIP1, tgl_lahir="1985-03-17", kategori="administrasi")
        path, text = self.write(["budi"], D(2043, 2, 10))
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertNotIn(NIP1, text)
        self.assertNotIn("1985", text)
        self.assertNotIn("<", text)
        self.assertEqual(self.rows(text), [["budi@" + DOM, "pensiun_bulan_depan", "2043-03-31", "Budi Santoso x"]])
        self.assertTrue(text.startswith("#generated\t1700000000\n#belum_diisi\t0\n"))

    def test_only_existing_accounts(self):
        self.put("hantu", tgl_lahir="1960-01-10", kategori="administrasi")  # pensiun 2018-01-31
        self.put("ada", tgl_lahir="1960-01-10", kategori="administrasi")
        _, text = self.write(["ada"], D(2026, 11, 30))
        self.assertEqual([r[0] for r in self.rows(text)], ["ada@" + DOM])
        self.assertNotIn("hantu", text)

    def test_month_boundaries(self):
        # Hari ini 15 Des 2026: bulan depan = Januari 2027 (lintas tahun).
        self.put("jan", tgl_lahir="1969-01-20", kategori="administrasi")  # 2027-01-31
        self.put("feb", tgl_lahir="1969-02-05", kategori="administrasi")  # 2027-02-28
        self.put("des", tgl_lahir="1968-12-05", kategori="administrasi")  # 2026-12-31, bulan ini
        _, text = self.write(["jan", "feb", "des"], D(2026, 12, 15))
        got = {r[0].split("@")[0]: r[1] for r in self.rows(text)}
        self.assertEqual(got, {"jan": "pensiun_bulan_depan"})

    def test_dec_31_pensiun_not_yet_over(self):
        self.put("des", tgl_lahir="1968-12-05", kategori="administrasi")  # pensiun 2026-12-31
        _, t1 = self.write(["des"], D(2026, 12, 31))
        self.assertEqual(self.rows(t1), [])                       # hari terakhir bertugas, belum "sudah"
        _, t2 = self.write(["des"], D(2027, 1, 1))
        self.assertEqual(self.rows(t2)[0][1:3], ["sudah_pensiun", "2026-12-31"])
        _, t3 = self.write(["des"], D(2026, 11, 30))
        self.assertEqual(self.rows(t3)[0][1:3], ["pensiun_bulan_depan", "2026-12-31"])

    def test_contract_and_missing_count(self):
        self.put("k1", jenis="nonasn", akhir_kontrak="2026-12-15")
        self.put("k2", jenis="pppk", akhir_kontrak="2026-10-01")
        _, text = self.write(["k1", "k2", "kosong"], D(2026, 11, 30))
        got = {r[0].split("@")[0]: r[1:3] for r in self.rows(text)}
        self.assertEqual(got["k1"], ["kontrak_bulan_depan", "2026-12-15"])
        self.assertEqual(got["k2"], ["kontrak_berakhir", "2026-10-01"])
        self.assertIn("#belum_diisi\t1\n", text)

    def test_replaces_atomically_without_leftovers(self):
        self.write(["a"], D(2026, 11, 30))
        self.write(["a"], D(2026, 11, 30))
        self.assertEqual(os.listdir(self.pdir), ["status.tsv"])


if __name__ == "__main__":
    unittest.main()
