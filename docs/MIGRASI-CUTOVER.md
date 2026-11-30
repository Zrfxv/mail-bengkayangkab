# Migrasi dan cutover bertahap

Ya, webmail baru dapat disiapkan dan diisi surel lebih dulu. cPanel tetap melayani email dan DNS sampai semuanya siap. DNS `mail` dialihkan terakhir.

Daftar rekaman DNS lengkap dengan sumber nilai dan kolom cPanel: [DNS-PINDAH-RECORD.md](DNS-PINDAH-RECORD.md).

## Gambaran

1. Siapkan server baru (DNS belum berubah).
2. Pilih akun yang dimigrasi (CSV).
3. Sinkronisasi awal (`initial`) saat cPanel masih aktif.
4. Uji webmail dan klien surel lewat file hosts.
5. Turunkan TTL, jadwalkan jendela pengalihan.
6. Sinkronisasi susulan (`delta`) berulang.
7. Alihkan DNS, sinkronisasi `final`, verifikasi.
8. Pertahankan cPanel 7 sampai 14 hari sebagai cadangan.

## 1. Persiapan server baru

```bash
sudo scripts/setup.sh
```

Biarkan `CADDY_TLS=internal` di `.env` pada tahap uji. Caddy tidak dapat memperoleh sertifikat Let's Encrypt sebelum `mail.bengkayangkab.go.id` mengarah ke server ini, jadi sementara dipakai sertifikat internal (browser akan memberi peringatan, wajar).

## 2. Pilih akun lewat CSV

Dari total 2 GB, hanya akun yang masih dipakai yang dipindahkan. Salin `migration/accounts.csv.example` menjadi `migration/accounts.csv`:

```
email,old_password,new_password,quota_mb
nama@bengkayangkab.go.id,PASSWORD_LAMA,PASSWORD_BARU,50
```

- `old_password`: password akun di cPanel. Jika tidak diketahui, reset dari cPanel. `migrate-imapsync.sh` hanya mendukung login biasa dan tidak memakai master user atau impersonasi (lihat [MIGRASI-IMAPSYNC-LANGKAH.md](MIGRASI-IMAPSYNC-LANGKAH.md#8-password-cpanel-tidak-diketahui)).
- `new_password`: password di server baru (boleh sama). Password tidak boleh mengandung koma (baris dengan kolom lebih dari empat ditolak) dan minimal 10 karakter. `add-accounts-from-csv.sh` membuat hash di host lewat stdin (`openssl passwd -6 -stdin`) lalu menulisnya ke `config/dms/postfix-accounts.cf`, sehingga password tidak muncul di daftar proses. Pastikan paket `openssl` terpasang.
- `quota_mb`: kuota akun baru (bawaan 50 MB bila kosong). Untuk akun migrasi, isi lebih besar dari ukuran kotak surel lama. Lihat peringatan kuota di [MENGELOLA-AKUN.md](MENGELOLA-AKUN.md#peringatan-kuota-akun-migrasi).
- Ukuran tiap akun dapat dilihat di cPanel (Email Disk Usage). Akun yang tidak dipakai cukup tidak dimasukkan ke CSV.

File ini berisi password. Setelah migrasi selesai, hapus: `shred -u migration/accounts.csv`.

Buat akun di server baru:

```bash
scripts/add-accounts-from-csv.sh --dry-run
scripts/add-accounts-from-csv.sh
```

## 3. Sinkronisasi awal

Isi `OLD_IMAP_HOST` di `.env` dengan nama host server cPanel lama (bukan `mail.bengkayangkab.go.id` bila nama itu nantinya dialihkan; pakai nama server hosting atau IP lamanya).

```bash
scripts/migrate-imapsync.sh --dry-run initial   # cek CSV
scripts/migrate-imapsync.sh --simulate initial  # imapsync --dry, tidak menulis
scripts/migrate-imapsync.sh initial
```

Log per akun ada di `migration/logs/`. Langkah rinci, pengujian satu akun, dan daftar galat umum ada di [MIGRASI-IMAPSYNC-LANGKAH.md](MIGRASI-IMAPSYNC-LANGKAH.md). Untuk mengulang akun yang gagal, buat CSV berisi akun itu saja dan berikan sebagai argumen. Secara default folder Junk, Spam, dan Trash dilewati (`EXCLUDE_JUNK=0` untuk menyertakannya). Imapsync aman dijalankan berulang karena tidak menggandakan surel.

## 4. Uji sebelum DNS dialihkan

Di komputer penguji, tambahkan ke file hosts (Windows: `C:\Windows\System32\drivers\etc\hosts`):

```
IP_SERVER_BARU  mail.bengkayangkab.go.id
```

Uji:
- Login webmail `https://mail.bengkayangkab.go.id`, cek folder dan logo.
- Kirim surel keluar ke Gmail, periksa SPF, DKIM, DMARC pada header.
- Tes klien (IMAP 993, SMTP 587 STARTTLS atau 465 SSL).
- `scripts/healthcheck.sh`

Hapus baris hosts setelah uji. Catatan: surel masuk dari luar belum sampai ke server baru karena MX masih ke cPanel. Itu sebabnya sinkronisasi susulan diperlukan.

## 5. Turunkan TTL (minimal 48 jam sebelum pengalihan)

Di cPanel: Zone Editor, ubah TTL rekaman `A mail`, `MX`, dan rekaman terkait menjadi 300 detik. Tunggu TTL lama habis.

Jika ingin memindahkan pengelolaan DNS dari cPanel (opsional, mis. ke Cloudflare): salin semua rekaman zona, ubah NS di registrar `.go.id` (lewat PANDI atau registrar), lakukan ini jauh hari sebelum cutover, bukan bersamaan.

## 6. Sinkronisasi susulan

Selama persiapan, jalankan berkala:

```bash
DELTA_DAYS=7 scripts/migrate-imapsync.sh delta
```

## 7. Hari pengalihan (jendela pemeliharaan, mis. malam atau akhir pekan)

1. Umumkan ke pengguna. Catat nilai rekaman lama (tangkapan layar Zone Editor) untuk rollback.
2. `scripts/migrate-imapsync.sh delta`
3. Di cPanel Zone Editor ubah:
   - `A mail.bengkayangkab.go.id` ke IP server baru.
   - `MX bengkayangkab.go.id` ke `mail.bengkayangkab.go.id` (prioritas 10).
   - Tambah/ubah TXT SPF, `mail._domainkey` (DKIM), `_dmarc` sesuai output `setup.sh`.
   - SPF: gabungkan dengan rekaman lama (satu rekaman SPF saja), tambahkan `ip4:` server baru dan pertahankan mekanisme cPanel selama situs di cPanel masih mengirim surel. Jika situs di cPanel mengirim surel atas nama domain ini, tambahkan `a`/`ip4:` server cPanel ke SPF.
   - Matikan layanan email lokal cPanel agar tidak menerima surel lagi untuk domain itu: ubah Email Routing menjadi "Remote Mail Exchanger".
4. Setelah DNS menyebar, ganti `.env`: `CADDY_TLS=<email admin>` lalu `docker compose up -d caddy`. Caddy mengambil sertifikat Let's Encrypt. Lalu `scripts/sync-certs.sh`.
5. `scripts/migrate-imapsync.sh final` untuk menarik surel yang sempat masuk ke cPanel.
6. Verifikasi: terima surel dari luar, kirim keluar, `scripts/healthcheck.sh`, minta beberapa pengguna uji.
7. Ubah SPF `~all` menjadi `-all` dan DMARC `p=quarantine` setelah stabil beberapa minggu.
8. Beritahu pengguna: pengaturan klien (IMAP `mail.bengkayangkab.go.id:993`, SMTP `:587`/`:465`, username alamat email lengkap).

Catatan: `delta` memakai `--maxage`, sehingga penghapusan dan perubahan flag pada surel lama tidak ikut tersinkron. Itu baru terjadi pada `initial` dan `final`.

## 8. Rollback

Jika ada masalah serius setelah pengalihan:

1. Kembalikan rekaman A, MX, dan TXT ke nilai lama di Zone Editor (TTL 300, jadi pulih dalam beberapa menit).
2. Kembalikan Email Routing cPanel ke "Local Mail Exchanger".
3. Surel yang sempat masuk ke server baru: tarik kembali ke cPanel dengan imapsync arah terbalik (tukar host1 dan host2), atau minta pengguna membacanya lewat webmail baru sampai diperbaiki.
4. Server baru dipertahankan untuk diperbaiki, lalu ulangi dari langkah 6.

Bila server baru rusak, pulihkan dengan `scripts/restore.sh` (lihat [PINDAH-SERVER.md](PINDAH-SERVER.md)).

## 9. Pembersihan

Pertahankan mailbox cPanel 7 sampai 14 hari (idealnya mode baca saja: ganti password akun lama). Setelah itu hapus akun yang sudah tidak dipakai di cPanel untuk mengosongkan penyimpanan. Hapus `migration/accounts.csv`.
