# Menarik surel dari server cPanel lama: langkah demi langkah

Dokumen ini untuk kasus: akun sudah dibuat di server baru dan webmail bisa dibuka, tetapi kotak surel masih kosong karena surel lama belum dipindahkan. Surel tidak pindah sendiri. Ia harus ditarik dari server cPanel lama dengan `scripts/migrate-imapsync.sh` (memakai imapsync dalam Docker). Gambaran besar dan jadwal pengalihan DNS ada di [MIGRASI-CUTOVER.md](MIGRASI-CUTOVER.md). Dokumen ini fokus pada langkah pertama sampai berhasil.

Perintah dijalankan di server baru (container Proxmox), di folder repo (contoh `/opt/mail`).

Yang tidak dapat dijalankan saat dokumen ini ditulis: Docker tidak tersedia di lingkungan penulis, jadi skrip dan imapsync belum dijalankan. Isi skrip dibaca dan perilakunya dijelaskan dari kodenya. Teks keluaran imapsync di bawah dapat sedikit berbeda antar versi.

## Cara kerja skrip (dari `scripts/migrate-imapsync.sh`)

- Membaca CSV (bawaan `migration/accounts.csv`). Baris pertama dianggap header dan dilewati. Kolom: `email,old_password,new_password,quota_mb`.
- Untuk tiap baris, menjalankan `docker run gilleslamiral/imapsync` dengan `--host1 $OLD_IMAP_HOST --port1 $OLD_IMAP_PORT --ssl1` (cPanel lama) dan `--host2 $NEW_IMAP_HOST --port2 $NEW_IMAP_PORT --ssl2` (server baru, bawaan `127.0.0.1:993`). Login di kedua sisi memakai alamat email penuh. Sisi lama memakai `old_password`, sisi baru memakai `new_password`.
- Jadi akun harus **sudah ada di server baru** dan `new_password` di CSV harus sama dengan password akun itu sekarang. Jalankan `scripts/add-accounts-from-csv.sh` dengan CSV yang sama bila belum (skrip itu juga menyetel ulang password akun ke `new_password`).
- Mode: `initial` dan `final` menyalin semua folder. `delta` hanya surel `DELTA_DAYS` hari terakhir (`--maxage`, bawaan 7).
- Folder `Junk`, `Spam`, `Trash`, `Deleted Items` dilewati (`EXCLUDE_JUNK=1` bawaan). Isi `EXCLUDE_JUNK=0` untuk menyertakannya.
- Duplikat dikenali dari header `Message-Id` (`--useheader Message-Id`), sehingga menjalankan ulang tidak menggandakan surel. Skrip tidak memakai opsi hapus, jadi surel yang dihapus di server lama tidak ikut terhapus di server baru.
- Pemeriksaan sertifikat dimatikan (`--nosslcheck`) pada sambungan imapsync.
- Akun diproses satu per satu. Log per akun: `migration/logs/<tanggal-jam>-<mode>/<email>.log`. Folder `migration/logs/` tidak masuk git.
- Tidak ada dukungan master user atau impersonasi di skrip ini (hanya `--user1`, `--passfile1`). Lihat [bagian 8](#8-password-cpanel-tidak-diketahui).

## 1. Cek `.env`

```bash
grep -E '^(OLD_IMAP_HOST|OLD_IMAP_PORT|NEW_IMAP_HOST|NEW_IMAP_PORT)=' .env
```

`OLD_IMAP_HOST` tidak boleh masih `CHANGE_ME_server-cpanel-lama`. Isi dengan nama host IMAP server cPanel lama. `OLD_IMAP_PORT` bawaan 993 (IMAP dengan SSL/TLS). Gunakan nama server hosting atau IP lamanya, bukan `mail.bengkayangkab.go.id` bila nama itu nantinya diarahkan ke server baru.

## 2. Cari host IMAP cPanel dan uji sambungan

Host IMAP biasanya tertera di cPanel: **Email Accounts > Connect Devices** pada akun email (bagian pengaturan manual: server masuk dan port IMAP). Bisa juga ditanyakan ke penyedia hosting.

Uji port dan sertifikat (tanpa password):

```bash
# [CT]
HOST=server-cpanel-lama.example.com     # ganti
nc -vz -w 5 "$HOST" 993
openssl s_client -connect "$HOST:993" -servername "$HOST" </dev/null 2>/dev/null | head -20
```

`nc` harus menampilkan "succeeded" (atau "open"). Bila timeout, port 993 diblokir firewall (di server cPanel atau di jaringan Anda). Hasil `openssl` yang berisi `CONNECTED` dan rantai sertifikat menandakan TLS berjalan. Sertifikat yang tidak cocok dengan nama host (umum pada hosting bersama) tidak menghalangi imapsync karena skrip memakai `--nosslcheck`.

Uji login satu akun tanpa menaruh password di riwayat shell:

```bash
# [CT]
read -rp "Email: " U; read -rsp "Password cPanel: " P; echo
{ sleep 1; printf 'a1 LOGIN "%s" "%s"\r\n' "$U" "$P"; sleep 1; printf 'a2 LIST "" "*"\r\n'; sleep 1; printf 'a3 LOGOUT\r\n'; } \
  | openssl s_client -quiet -connect "$HOST:993" -servername "$HOST" 2>/dev/null
unset P
```

- `a1 OK ... Logged in` berarti email dan password benar. Daftar `* LIST` menampilkan folder yang akan disalin.
- `a1 NO [AUTHENTICATIONFAILED]` berarti email atau password salah (lihat [bagian 7](#7-kesalahan-umum)).
- Bila password mengandung tanda kutip ganda atau garis miring terbalik, pengujian ini salah baca. Uji lewat webmail cPanel saja.

## 3. Siapkan CSV dengan satu akun uji

```bash
# [CT]
cd /opt/mail
cat > migration/uji.csv <<'EOF'
email,old_password,new_password,quota_mb
nama@bengkayangkab.go.id,PASSWORD_DI_CPANEL,PASSWORD_AKUN_DI_SERVER_BARU,2048
EOF
chmod 600 migration/uji.csv
```

- `old_password`: password kotak surel itu di cPanel.
- `new_password`: password akun di server baru (min. 10 karakter). Tanpa koma di password.
- `quota_mb`: dipakai `add-accounts-from-csv.sh`. Isi cukup besar untuk seluruh isi kotak lama (lihat ukurannya di cPanel, Email Disk Usage). Bawaan hanya 50 MB bila kosong.

> **Peringatan:** bila kuota lebih kecil dari isi kotak surel lama, imapsync akan kena batas kuota (`NO [OVERQUOTA]`) dan surel baru ke akun itu ditolak. Atur kuota yang lebih tinggi sebelum migrasi. Panel menampilkan peringatan saat kuota yang dipilih lebih kecil dari pemakaian akun.

Pastikan akunnya ada dan kuotanya cukup:

```bash
# [CT]
sudo scripts/add-accounts-from-csv.sh migration/uji.csv
sudo docker exec mailserver setup email list
```

`migration/*.csv` tidak masuk git. Hapus file ini setelah selesai: `shred -u migration/uji.csv`.

## 4. Dry-run, lalu simulasi

```bash
# [CT]
sudo scripts/migrate-imapsync.sh --dry-run initial migration/uji.csv
sudo scripts/migrate-imapsync.sh --simulate initial migration/uji.csv
```

- `--dry-run`: hanya membaca CSV dan mencetak rencana, misalnya `[dry-run] initial: nama@... server-lama:993 -> 127.0.0.1:993`. Periksa bahwa host lama benar (bukan `CHANGE_ME...`) dan baris tidak dilewati. Docker tidak dijalankan.
- `--simulate`: imapsync dijalankan dengan `--dry`. Login dan daftar folder diuji, tetapi tidak ada yang ditulis ke server baru. Pertama kali dijalankan, Docker mengunduh image `gilleslamiral/imapsync` (butuh akses internet dari server).

Lihat hasilnya di log:

```bash
# [CT]
ls -1t migration/logs | head -3
sudo tail -n 40 migration/logs/*-initial/nama@bengkayangkab.go.id.log
```

Bila skrip berakhir dengan `Berhasil: 1, gagal: 0`, lanjut. Bila gagal, lihat [bagian 7](#7-kesalahan-umum).

## 5. Sinkronisasi nyata untuk satu akun

```bash
# [CT]
sudo scripts/migrate-imapsync.sh initial migration/uji.csv
```

Kotak surel besar memakan waktu lama. Jalankan di `tmux` atau `screen` agar tidak berhenti saat SSH terputus (pasang bila belum ada: `sudo apt install tmux`).

Cek hasil:

1. **Log.** Cari ringkasan di akhir berkas log:

   ```bash
   sudo grep -iE 'transferred|skipped|error|Exiting with return value' migration/logs/*-initial/nama@bengkayangkab.go.id.log | tail -20
   ```

   Nilai `Messages transferred` harus sesuai dengan jumlah surel di server lama dan tidak ada galat berulang.

2. **Webmail.** Login `https://mail.bengkayangkab.go.id` sebagai akun itu. Folder Kotak Masuk, Terkirim, dan lainnya harus berisi surel lama. Bila folder belum tampil, buka Pengaturan > Folder dan centang langganan folder, lalu muat ulang.

3. **doveadm** (di dalam kontainer mailserver):

   ```bash
   sudo docker exec mailserver doveadm mailbox status -u nama@bengkayangkab.go.id "messages vsize" '*'
   sudo docker exec mailserver doveadm quota get -u nama@bengkayangkab.go.id
   ```

   Jumlah `messages` per folder dibandingkan dengan folder yang sama di cPanel. Kuota terpakai harus mendekati ukuran kotak lama. Perintah `doveadm` ini belum dijalankan oleh penulis dokumen.

## 6. Akun lainnya dan sinkronisasi berulang

Setelah satu akun berhasil, jalankan untuk semua akun di `migration/accounts.csv` (format sama dengan CSV uji):

```bash
# [CT]
sudo scripts/add-accounts-from-csv.sh --dry-run
sudo scripts/add-accounts-from-csv.sh
sudo scripts/migrate-imapsync.sh --dry-run initial
sudo scripts/migrate-imapsync.sh --simulate initial
sudo scripts/migrate-imapsync.sh initial
```

Skrip mengembalikan status gagal bila ada akun yang gagal, tetapi tetap melanjutkan akun berikutnya. Untuk mengulang hanya akun yang gagal, buat CSV baru berisi akun itu saja (dengan baris header) dan berikan sebagai argumen.

Selama surel baru masih masuk ke server cPanel lama (sebelum MX dialihkan), ulangi sinkronisasi susulan secara berkala:

```bash
# [CT]
DELTA_DAYS=7 sudo -E scripts/migrate-imapsync.sh delta
```

`sudo` membuang variabel lingkungan biasa, jadi gunakan `sudo -E` atau tulis `sudo DELTA_DAYS=7 scripts/migrate-imapsync.sh delta`. `DELTA_DAYS` harus lebih besar dari selang antar sinkronisasi. Bila sinkronisasi dilakukan harian, 3 sudah cukup. Bila berhari-hari terlewat, naikkan nilainya atau jalankan `initial` lagi. Perintah delta aman diulang karena duplikat dilewati.

## 7. Kesalahan umum

Lihat baris galat di `migration/logs/.../<email>.log`.

| Gejala | Kemungkinan penyebab | Tindakan |
|---|---|---|
| `Host1 failed login` atau `AUTHENTICATIONFAILED` untuk sisi lama (host1) | Password cPanel salah, atau login memakai alamat penuh (`user@domain`) tetapi cPanel butuh format lain | Ulangi uji login (bagian 2). Reset password di cPanel bila perlu (bagian 8). |
| Berhasil login lalu gagal berulang setelah beberapa percobaan | Perlindungan brute force di server cPanel (mis. cPHulk atau CSF) memblokir IP server baru | Minta admin hosting menambahkan IP server baru ke daftar putih. |
| `Host2 failed login` (server baru, host2) | `new_password` di CSV tidak sama dengan password akun sekarang, atau akun belum ada | Jalankan `scripts/add-accounts-from-csv.sh` dengan CSV yang sama, lalu ulangi. |
| `Connection refused` atau `timed out` ke host lama | Port 993 salah atau diblokir, `OLD_IMAP_HOST` salah | Ulangi `nc -vz` dan `openssl s_client` (bagian 2). Coba host lain dari cPanel. |
| Galat TLS atau sertifikat pada host lama | Hosting memakai sertifikat untuk nama host lain | Skrip sudah memakai `--nosslcheck`. Bila masih gagal, protokol TLS server lama terlalu tua. Catat teks galat lengkap dan evaluasi. |
| `Disk quota exceeded` atau `NO [OVERQUOTA]` di sisi baru | Kuota akun baru lebih kecil dari isi kotak lama | Naikkan: `docker exec mailserver setup quota set nama@bengkayangkab.go.id 5G` (atau ubah `quota_mb` di CSV dan jalankan `add-accounts-from-csv.sh`), lalu ulangi `initial`. Imapsync meneruskan dari yang belum tersalin. |
| Sebagian surel gagal karena terlalu besar | Batas ukuran pesan 25 MB (`MESSAGE_SIZE_LIMIT`) | Naikkan `MESSAGE_SIZE_LIMIT` di `.env` bila perlu lalu `docker compose up -d`. Catatan: ini juga mengubah batas surel keluar. |
| Skrip berhenti setelah SSH terputus | Proses ikut mati | Jalankan di `tmux` atau `screen`. Ulangi, hasil sebelumnya tidak diulang. |
| `Baris N dilewati (kolom lebih dari empat...)` | Password mengandung koma | Ganti password atau hindari koma. |
| `docker: command not found` atau gagal mengunduh image | Docker belum terpasang atau tidak ada internet dari server | Pasang Docker (PANDUAN-DEPLOY bagian 5). Pastikan server dapat mengakses Docker Hub. |

## 8. Password cPanel tidak diketahui

`migrate-imapsync.sh` hanya mendukung login biasa: email dan password kotak surel di server lama. Skrip tidak memakai master user atau impersonasi (tidak ada `--authuser1` dan sejenisnya), jadi opsi itu tidak bisa dipakai tanpa mengubah skrip. Catatan di [MIGRASI-CUTOVER.md](MIGRASI-CUTOVER.md) yang menyebut fitur itu perlu dibaca dengan batasan ini.

Cara yang didukung:

1. Reset password kotak surel itu di cPanel (Email Accounts > Manage > ubah password), lalu isi `old_password` dengan password baru itu.
2. Akibatnya pemilik akun tidak bisa login di server lama dengan password lamanya sampai ia diberi tahu. Lakukan reset tepat sebelum sinkronisasi dan beri tahu pemilik, atau selesaikan sampai hari pengalihan. Setelah pengalihan, pemilik memakai password dari server baru.
3. Tidak ingin mengubah password pengguna? Pakai akun yang passwordnya diketahui dulu, dan jadwalkan sisanya bersama pemilik akun.

Mengubah skrip agar memakai master user Dovecot hanya bisa bila server cPanel lama memang mengaktifkannya. Itu belum diperiksa dan bukan bagian skrip saat ini.

## Tip 1.1.0: akun pensiun dan data pegawai

Jangan migrasikan akun pegawai yang sudah pensiun atau tidak aktif bila surelnya tidak diperlukan. Untuk yang masih perlu disimpan, migrasikan dahulu, lalu hapus akunnya dengan opsi arsip setelah pengalihan, sehingga ada arsip di `data/archive` ([PENSIUN-DAN-ARSIP.md](PENSIUN-DAN-ARSIP.md#9-menghapus-akun-arsip-masa-tenggang-pembersihan)). Data pegawai (nama, NIP, tanggal lahir, jenis, kategori jabatan) dapat diisi selama masa migrasi lewat impor CSV, tanpa menunggu pengalihan: [PENSIUN-DAN-ARSIP.md, impor CSV](PENSIUN-DAN-ARSIP.md#6-impor-csv).

## 9. Sinkronisasi akhir sebelum pengalihan

Urutan lengkap ada di [MIGRASI-CUTOVER.md](MIGRASI-CUTOVER.md). Intinya:

1. Beberapa hari sebelumnya: `delta` berkala (bagian 6) dan turunkan TTL DNS.
2. Hari pengalihan: jalankan `delta` terakhir, ubah DNS (A `mail`, MX, SPF, DKIM, DMARC), lalu ubah Email Routing cPanel menjadi Remote Mail Exchanger agar surel baru tidak menyangkut di server lama.
3. Setelah DNS menyebar (surel baru sudah masuk ke server baru): jalankan `final`.

   ```bash
   sudo scripts/migrate-imapsync.sh final
   ```

   `final` menyalin semua folder lagi (bukan hanya `DELTA_DAYS` terakhir), jadi surel yang tertinggal di server lama ikut terambil.
4. Cek ulang dengan webmail dan `doveadm` seperti di bagian 5, pertahankan server cPanel lama beberapa minggu sebagai cadangan, lalu hapus CSV: `shred -u migration/accounts.csv migration/uji.csv`.
