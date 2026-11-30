# Pensiun, akun tidak aktif, arsip, dan pembersihan kotak surel (1.1.0, tombol Pulihkan akun 1.1.1, pencarian 1.1.2)

Dokumen ini menjelaskan fitur baru versi 1.1.0 sesuai perilaku kodenya. Bagian yang belum terverifikasi atau belum pernah dijalankan ditandai jelas. Ringkasan apa yang belum diuji ada di [bagian 14](#14-yang-belum-diuji-dan-pertanyaan-terbuka).

Daftar isi:

1. [Fitur dan prinsip](#1-fitur-dan-prinsip)
2. [Data pegawai dan privasi](#2-data-pegawai-dan-privasi)
3. [Batas Usia Pensiun (BUP) dan sumbernya](#3-batas-usia-pensiun-bup-dan-sumbernya)
4. [Tanggal pensiun dan TMT](#4-tanggal-pensiun-dan-tmt)
5. [Mengubah daftar kategori BUP](#5-mengubah-daftar-kategori-bup)
6. [Impor CSV](#6-impor-csv)
7. [Filter Tidak aktif dan login terakhir](#7-filter-tidak-aktif-dan-login-terakhir)
8. [Ringkasan bulanan ke ADMIN_EMAIL](#8-ringkasan-bulanan-ke-admin_email)
9. [Menghapus akun: arsip, masa tenggang, pembersihan](#9-menghapus-akun-arsip-masa-tenggang-pembersihan)
10. [Membatalkan dan memulihkan](#10-membatalkan-dan-memulihkan)
11. [Membuka dan mengambil arsip](#11-membuka-dan-mengambil-arsip)
12. [Variabel .env](#12-variabel-env)
13. [Pemecahan masalah](#13-pemecahan-masalah)
14. [Yang belum diuji dan pertanyaan terbuka](#14-yang-belum-diuji-dan-pertanyaan-terbuka)

## 1. Fitur dan prinsip

- **Data pegawai** per akun email (nama, NIP, tanggal lahir, jenis, kategori jabatan, BUP manual, akhir kontrak). Semua kolom opsional.
- **Status pensiun dan kontrak** dihitung dari data itu dan ditampilkan sebagai lencana, filter, dan halaman **Pensiun**. Akun pensiun **hanya ditandai**. Panel tidak menangguhkan, menonaktifkan, atau menghapus akun karena pensiun. Akun dibiarkan sampai admin menghapusnya sendiri.
- **Impor CSV** dari panel atau baris perintah.
- **Filter Tidak aktif** berdasarkan login terakhir, dengan perbaikan pengumpulan login terakhir.
- **Ringkasan bulanan** ke `ADMIN_EMAIL`.
- **Arsip opsional dan pembersihan nyata** kotak surel akun yang dihapus, dengan masa tenggang. Di 1.0.0 menghapus akun tidak menghapus data surelnya dari disk.

Batas pekerjaan: panel tidak punya akses ke data surel. Arsip dan penghapusan dikerjakan skrip root di kontainer mailserver (`config/dms/mailops-worker.sh`), panel hanya menaruh permintaan.

## 2. Data pegawai dan privasi

Berkas: `data/admin/employees.json` (di kontainer `/data/employees.json`), mode 0600, ditulis atomik di bawah kunci. Tanpa berkas berarti kosong, jadi pembaruan dari 1.0.0 tidak memerlukan langkah data.

| Kolom | Aturan |
|---|---|
| `nama` | Maksimal 100 karakter, karakter kontrol dibuang, spasi dirapikan |
| `nip` | 18 digit. Posisi 1 sampai 8 dibaca sebagai tanggal lahir `YYYYMMDD` dan harus tanggal yang valid. Posisi lain (TMT CPNS, jenis kelamin) tidak dipakai. Harus unik antar akun |
| `tgl_lahir` | `YYYY-MM-DD`, tidak boleh masa depan, usia 15 sampai 100. Bila kosong dan NIP valid, diisi dari NIP. Bila keduanya ada dan berbeda, ditolak |
| `jenis` | `pns`, `pppk`, atau `nonasn` |
| `kategori` | id kategori jabatan dari tabel BUP |
| `bup_override` | Tahun bulat 50 sampai 75, menang atas kategori |
| `akhir_kontrak` | `YYYY-MM-DD`, hanya untuk `pppk` dan `nonasn` |

Privasi:

- NIP dan tanggal lahir adalah data pribadi. Keduanya tidak ditulis ke log audit, log aplikasi, maupun berkas yang dibaca mailserver. Batasannya: tanggal pensiun adalah data turunan dan mengungkap bulan serta tahun lahir (dengan `PENSIUN_CONVENTION=tanggal_lahir`, tanggal dan bulan lahir persisnya, ditambah BUP yang terlihat). Tanggal itu tampil bagi helpdesk di halaman Pensiun dan halaman akun (helpdesk memang perlu tahu siapa yang akan pensiun), ada di `status.tsv`, dan dikirim dalam ringkasan bulanan ke `ADMIN_EMAIL`. Bila helpdesk tidak boleh mengetahui bulan lahir, jangan beri peran helpdesk akses ke panel ini. Panel tidak menyembunyikan tanggal pensiun dari helpdesk: itu dijustifikasi karena fungsinya adalah pemantauan pensiun.
- Pencarian NIP memakai kueri URL `/accounts?q=...`. Caddy tidak mencatat parameter `q` maupun header Referer di log akses host admin (lihat `config/caddy/Caddyfile`), tetapi NIP yang diketik tetap tersimpan di riwayat peramban dan bisa terlihat di bilah alamat. Hapus riwayat bila memakai komputer bersama.
- Pratinjau impor CSV (berisi NIP dan tanggal lahir) disimpan di `data/admin/import-<id>.json` (0600) paling lama 15 menit; panel membuang yang kedaluwarsa tiap 5 menit, juga bila tidak pernah diterapkan. Audit mencatat email dan nama kolom yang berubah, bukan nilainya.
- Hanya superadmin yang dapat mengubah data pegawai, memakai NIP untuk pencarian, dan melihat NIP serta tanggal lahir utuh. Helpdesk melihat nama, jenis, dan status; NIP tampil 4 digit pertama dan sisanya `*`, tanggal lahir tampil `****-**-**`. Penyamaran dilakukan di server.
- Data pegawai ikut dihapus saat akunnya dihapus (dicatat di audit sebagai `hapus_pegawai`).
- `data/admin` ikut dalam `scripts/backup.sh`, jadi `employees.json` berada di backup. Backup sudah terenkripsi dengan kunci publik, tetapi perlakukan salinannya sebagai data pribadi.
- Mailserver hanya menerima `status.tsv` (email, status, tanggal, nama) tanpa NIP dan tanggal lahir utuh. Berkas itu 0600 milik UID panel; satu-satunya pembacanya adalah proses ringkasan bulanan yang berjalan sebagai root di mailserver (root membaca apa pun modenya), jadi tidak ada pembaca lain di host yang perlu akses.

## 3. Batas Usia Pensiun (BUP) dan sumbernya

Daftar bawaan ada di `admin/app/bup-kategori.json` dan ikut dalam image panel. Sumber di bawah ini dibaca langsung dari teks lengkapnya di JDIH Kementerian Keuangan (diperiksa 2026-11-30), sama dengan isi berkas JSON.

### Tabel BUP bawaan

| id kategori | Jabatan | BUP | Dasar | Status |
|---|---|---|---|---|
| `administrasi` | Administrator, pengawas, pelaksana | 58 | UU 20/2023 Pasal 55 huruf a angka 2 dan huruf b angka 2. PP 11/2017 Pasal 239 ayat 2 huruf a | Terverifikasi dari teks |
| `pimpinan_tinggi` | Pimpinan tinggi utama, madya, pratama | 60 | UU 20/2023 Pasal 55 huruf a angka 1. PP 11/2017 Pasal 239 ayat 2 huruf b | Terverifikasi dari teks |
| `fungsional_ahli_pertama` | JF ahli pertama | 58 | PP 11/2017 Pasal 239 ayat 2 huruf a | Terverifikasi. Cek peralihan Pasal 355 |
| `fungsional_ahli_muda` | JF ahli muda | 58 | PP 11/2017 Pasal 239 ayat 2 huruf a | Terverifikasi. Cek peralihan Pasal 355 |
| `fungsional_keterampilan` | JF keterampilan (termasuk penyelia) | 58 | PP 11/2017 Pasal 239 ayat 2 huruf a. Pasal 355 dan 356 menyebut penyelia 58 | Terverifikasi dari teks |
| `fungsional_ahli_madya` | JF ahli madya | 60 | PP 11/2017 Pasal 239 ayat 2 huruf b | Terverifikasi. Cek peralihan Pasal 354 |
| `fungsional_ahli_utama` | JF ahli utama | 65 | PP 11/2017 Pasal 239 ayat 2 huruf c | Terverifikasi dari teks |
| `dosen` | Dosen | 65 | UU 14/2005 Pasal 67 ayat 4. PP 11/2017 Pasal 240 | Terverifikasi dari teks |
| `lainnya` | Jabatan lain | tanpa bawaan | | **Belum terverifikasi.** BUP manual wajib diisi |

### Sumber yang dibaca

- UU 20/2023 tentang Aparatur Sipil Negara, Pasal 55 (BUP jabatan) dan Pasal 75 (peraturan pelaksana UU 5/2014 tetap berlaku sepanjang tidak bertentangan): <https://jdih.kemenkeu.go.id/dok/uu-20-tahun-2023>
- PP 11/2017 tentang Manajemen PNS, Pasal 239 (BUP), Pasal 240 (JF yang diatur undang-undang), Pasal 283 (acuan akhir bulan tercapainya BUP), Pasal 354 sampai 356 (peralihan): <https://jdih.kemenkeu.go.id/fullText/2017/11TAHUN2017PP.pdf>
- PP 17/2020 perubahan PP 11/2017: tidak mengubah Pasal 239 dan 240 (hanya Pasal 349 ayat 2 dan 3 untuk PNS yang menjadi pejabat negara): <https://jdih.kemenkeu.go.id/fullText/2020/17TAHUN2020PP.pdf>
- UU 14/2005 tentang Guru dan Dosen, Pasal 67 ayat 4 dan 5 (dosen): <https://jdih.kemenkeu.go.id/api/download/fulltext/2005/14TAHUN2005UU.htm>

### BUP efektif

BUP manual (`bup_override`) bila ada, selain itu BUP kategori, selain itu tidak diketahui. Pegawai dengan BUP tidak diketahui atau tanpa tanggal lahir berstatus "Data pegawai belum diisi" (PNS tanpa data) dan tidak dihitung pensiunnya. PPPK dan non-ASN yang punya tanggal lahir dan kategori tetap dihitung BUP-nya juga, di samping akhir kontrak.

### Yang belum terverifikasi

Arti "terverifikasi" di tabel BUP: isi pasal dibaca dari salinan peraturan di jdih.kemenkeu.go.id oleh pengembang (sumber yang benar-benar dibaca tercantum per kategori), bukan ditinjau secara hukum atau dicocokkan dengan pedoman BKN. Hanya kategori `lainnya` yang bertanda "perlu verifikasi" di panel, tetapi nomor pasal di tabel tetap perlu dicek ulang oleh pihak kepegawaian sebelum dijadikan dasar keputusan. Guru tidak punya kategori (tidak ada jawaban terverifikasi); panel sengaja tidak menebaknya, dan bawaan jenjang Ahli Pertama/Muda (58) bisa keliru bagi guru, jadi untuk guru isi BUP manual.

Hal berikut **tidak** terverifikasi dari teks primer dan tidak dimasukkan sebagai angka bawaan. Cek sendiri ke peraturan yang berlaku atau BKN sebelum mengandalkannya:

- **Kategori `lainnya`**: tanpa BUP bawaan.
- **Hakim dan jaksa**: UU sektoralnya tidak ditemukan di JDIH Kemenkeu dengan alamat yang dicoba, jadi tidak ada angka bawaan. Pakai BUP manual.
- **Guru**: UU 14/2005 tidak menetapkan BUP guru, dan PP 74/2008 tidak berhasil diunduh. Panel tidak punya kategori guru. Praktik BUP 60 untuk guru perlu dicek. Sementara ini pakai kategori JF sesuai jenjang atau BUP manual.
- **Profesor 70 tahun**: UU 14/2005 Pasal 67 ayat 5 hanya mengizinkan perpanjangan bersyarat bagi profesor berprestasi, ditetapkan per orang. Isi BUP manual 70 bila sudah ditetapkan.
- **Peralihan Pasal 354 sampai 356 PP 11/2017** (mis. JF ahli madya yang BUP-nya semula 65 tetap 65, JF ahli pertama dan muda yang BUP-nya 60 tetap 60): panel tidak menerapkannya otomatis. Gunakan BUP manual untuk kasus itu. Kasus Pasal 355 tidak pernah diuji terhadap data nyata.
- **Konvensi tanggal 1 bulan berikutnya sebagai TMT** dan **aturan khusus pegawai yang lahir tanggal 1**: lihat bagian berikut.

## 4. Tanggal pensiun dan TMT

Kolom `PENSIUN_CONVENTION` di `.env` memilih cara menghitung tanggal pensiun yang ditampilkan:

| Nilai | Tanggal pensiun | Contoh (lahir 1985-03-17, BUP 58) |
|---|---|---|
| `akhir_bulan` (bawaan) | Hari terakhir bulan ketika usia BUP tercapai | 2043-03-31 |
| `tanggal_lahir` | Ulang tahun ke-BUP persis. Lahir 29 Februari pada tahun non-kabisat dihitung 28 Februari | 2043-03-17 |

Mulai pensiun (TMT) dihitung sebagai tanggal 1 bulan berikutnya setelah tanggal pensiun pada konvensi `akhir_bulan` (contoh di atas: 2043-04-01).

Dasarnya: PP 11/2017 Pasal 283 memakai ungkapan "terhitung sejak akhir bulan ... mencapai Batas Usia Pensiun". **Pasal yang menyebut tegas tanggal 1 bulan berikutnya sebagai mulai pensiun tidak ditemukan di teks PP 11/2017.** Itu praktik kepegawaian (BKN) yang belum diverifikasi. Pegawai yang lahir tanggal 1 punya aturan tersendiri dalam praktik, dan panel **tidak menerapkannya**. Anggap tanggal di panel sebagai pengingat. Tanggal resmi tetap dari surat keputusan pensiun.

Status per akun:

| Status | Syarat |
|---|---|
| Data belum diisi | Tidak ada tanggal pensiun dan tidak ada akhir kontrak yang bisa dihitung |
| Pensiun segera | Tanggal pensiun dalam `PENSIUN_WARN_MONTHS` bulan (bawaan 3) |
| Sudah pensiun | Tanggal pensiun sudah lewat |
| Kontrak segera | Akhir kontrak dalam `PENSIUN_CONTRACT_WARN_DAYS` hari (bawaan 60) |
| Kontrak berakhir | Akhir kontrak sudah lewat |
| Aktif | Tidak satu pun di atas |

Satu akun dapat membawa lebih dari satu penanda (mis. pensiun dan kontrak). Daftar diurutkan menurut tanggal terdekat.

## 5. Mengubah daftar kategori BUP

Tanpa mengubah kode, buat `data/admin/bup-kategori.json` (di kontainer `/data/bup-kategori.json`). Berkas ini **menggantikan seluruh daftar bawaan**, bukan menambah. Salin `admin/app/bup-kategori.json` lalu ubah. Berkas harus dapat dibaca UID panel (`sudo scripts/fix-permissions.sh` mengatur pemilik `data/admin`).

Aturan: `version` harus `1`. `id` hanya `[a-z0-9_]` (1 sampai 40 karakter) dan unik. `bup` bilangan bulat 50 sampai 75. `bup: null` hanya sah untuk id `lainnya`. `label` wajib. `dasar`, `catatan`, dan `verifikasi` (`true` menandai belum terverifikasi) opsional. Contoh menambah kategori guru dengan BUP 60 (angka ini **contoh**, bukan fakta terverifikasi):

```json
{
  "version": 1,
  "kategori": [
    {"id": "administrasi", "label": "Pejabat Administrasi", "bup": 58, "dasar": "PP 11/2017 Pasal 239", "catatan": ""},
    {"id": "guru", "label": "Guru", "bup": 60, "dasar": "Isi dengan peraturan yang berlaku", "catatan": "Belum diverifikasi", "verifikasi": true},
    {"id": "lainnya", "label": "Lainnya (isi BUP manual)", "bup": null, "dasar": "", "catatan": "", "verifikasi": true}
  ]
}
```

Bila berkas rusak atau tidak valid, panel memakai daftar bawaan dan menampilkan peringatan di halaman **Pensiun**. Bila perubahan belum terlihat, jalankan `sudo docker compose restart admin`. Kategori yang dipakai pegawai tetapi hilang dari daftar baru membuat BUP-nya tidak diketahui sampai kategori dikembalikan atau BUP manual diisi.

## 6. Impor CSV

Kolom: `email,nama,nip,tanggal_lahir,jenis,jabatan_kategori,bup_override,akhir_kontrak`. Contoh: [contoh-data-pegawai.csv](contoh-data-pegawai.csv).

- Email wajib dan harus akun yang sudah ada. Kolom kosong berarti tidak mengubah nilai yang ada (impor tidak pernah menghapus data).
- UTF-8 dengan atau tanpa BOM, pemisah koma atau titik koma, maksimal 5000 baris dan 512 KB. Caddy menaikkan batas isi permintaan menjadi 600 KB hanya untuk jalur `/pensiun/import`; semua jalur lain tetap 64 KB. Untuk berkas yang lebih besar pakai CLI `import-employees`.
- Selalu dua tahap. Tahap 1 pratinjau menampilkan jumlah baris valid, galat, dan dilewati, serta galat per baris (nomor baris dan pesan, tanpa mengulang NIP). Tidak ada yang ditulis. Tahap 2 menerapkan sekaligus. Bila ada galat, hanya diterapkan jika opsi lewati baris galat dicentang.

### Dari panel

Menu **Pensiun**, tombol impor CSV (superadmin). Pratinjau disimpan sementara di server (`/data/import-<id>.json`, 0600, terikat pengguna, 15 menit) dan dihapus saat diterapkan.

### Dari baris perintah

```bash
# [CT] pratinjau saja
sudo docker compose exec -T admin python -m app.cli import-employees - < docs/contoh-data-pegawai.csv
# terapkan, dan lewati baris galat bila perlu
sudo docker compose exec -T admin python -m app.cli import-employees - --apply [--skip-errors] < berkas.csv
# tabel status pensiun dan kontrak semua akun
sudo docker compose exec -T admin python -m app.cli list-retirement
```

Tanpa `--apply` hanya pratinjau. Impor lewat CLI tidak memicu pembaruan `status.tsv` seketika. Berkas itu diperbarui oleh utas pemeliharaan panel tiap jam.

## 7. Filter Tidak aktif dan login terakhir

Filter **Tidak aktif** di daftar akun menandai akun tanpa login lebih lama dari `INACTIVE_DAYS` hari (bawaan 180).

### Akar masalah di 1.0.0

Kolom Login terakhir selalu "-" di 1.0.0 karena dua hal:

1. Panel mencari baris `imap-login: Login: user=<...>`. DMS 17 memakai Dovecot 2.4 yang menulis `imap-login: Logged in: user=<...>`, jadi pola tidak pernah cocok.
2. `mail.log` dibuat rsyslog dengan mode 0640 root/adm, yang tidak terbaca UID panel (10001). Selain itu, ekor 4 MB hanya mencakup beberapa jam di server sibuk dan hilang saat logrotate mingguan.

### Perbaikan di 1.1.0

`config/dms/lastlogin-report.sh` berjalan sebagai root di mailserver (dari `user-patches.sh`, tiap 5 menit, dibatasi `timeout 120`, mulai 30 detik setelah kontainer hidup). Skrip ini:

- membaca `mail.log` secara bertahap (offset dan tanda awal berkas disimpan di `data/usage/.last-login.state`), termasuk `mail.log.1` saat log terpotong atau berganti, dan `mail.log.*.gz` pada putaran pertama;
- mencatat login terakhir per akun dari baris Dovecot `imap-login` dan `pop3-login` (`Login:` maupun `Logged in:`) dan dari baris Postfix `sasl_username=`;
- menulis `data/usage/last-login.tsv` dengan baris `#generated`, `#since` (awal cakupan data), lalu `email<TAB>epoch`, digabung dengan berkas sebelumnya supaya bertahan setelah rotasi log.

Panel membaca berkas itu (`ADMIN_LASTLOGIN_FILE`). Status sumber: `ok`, `stale` (lebih tua dari 30 menit), atau `missing`. Bila berkas tidak ada, panel memakai pemindaian `mail.log` lama dengan pola yang sudah diperbaiki, yang tetap bisa gagal bila log tidak terbaca.

### Cakupan data (`#since`)

Akun dinilai tidak aktif bila login terakhirnya lebih tua dari `INACTIVE_DAYS`, **atau** belum ada login tercatat **dan** cakupan data (`#since`) sudah lebih lama dari `INACTIVE_DAYS`. Bila sumber tidak tersedia atau cakupannya belum cukup, akun tanpa catatan berstatus "tidak diketahui", bukan tidak aktif, dan halaman menampilkan penjelasan serta tanggal mulai pemantauan. Artinya setelah memasang 1.1.0, filter ini baru bermakna penuh setelah data terkumpul selama `INACTIVE_DAYS` hari, kecuali log lama masih tersedia.

### Mengapa bukan plugin `last_login` Dovecot

Sintaks plugin itu berbeda di Dovecot 2.4, butuh penyimpanan (dict atau berkas) yang dipakai bersama, dan tidak dapat diuji tanpa Docker. Pengumpul berbasis log dipilih karena dapat diuji dengan berkas log palsu. `LASTLOGIN_COLLECT=0` mematikannya.

## 8. Ringkasan bulanan ke ADMIN_EMAIL

Panel menulis `data/pensiun/status.tsv` (di panel `/pensiun`, di mailserver `/var/pensiun` ro) saat data pegawai atau akun berubah dan tiap jam. Isinya hanya email, status, tanggal, dan nama akun yang masih ada, tanpa NIP dan tanggal lahir utuh (tanggal pensiun tetap mengungkap bulan dan tahun lahir).

`config/dms/pensiun-digest.sh` dicek tiap jam dari `user-patches.sh` dan mengirim paling banyak satu surel teks polos per bulan: akun pensiun bulan depan, sudah pensiun yang belum dihapus, kontrak berakhir atau segera, jumlah data belum diisi, dan tautan ke halaman Pensiun. Surel dikirim bila:

- hari ini sudah mencapai `PENSIUN_DIGEST_DAY` (1 sampai 28, bawaan 1; bila terlewat tetap terkirim selama bulan itu),
- bulan ini belum tercatat di `/var/mail-state/stack-alerts/pensiun-digest.last`, dan
- `status.tsv` tidak lebih tua dari 48 jam. Bila hilang atau usang, surel tidak dikirim dan alasannya ditulis ke stderr kontainer.

Bila semua daftar kosong, surel tidak dikirim dan bulan itu tetap dicatat selesai. Mati dengan `PENSIUN_DIGEST_ENABLED=0` (hanya ringkasan ini) atau `ALERTS_ENABLED=0` (semua peringatan otomatis).

## 9. Menghapus akun: arsip, masa tenggang, pembersihan

Di 1.0.0 menghapus akun hanya menghapus entri akun dan data surelnya dibiarkan. Di 1.1.0 (bawaan) data surel dibersihkan setelah masa tenggang.

Di dialog hapus (akun tunggal maupun massal) ada kotak centang **Arsipkan isi kotak surel sebelum dihapus**, bawaan tidak dicentang. Alurnya:

```
Admin menghapus akun di panel
  |  panel menghapus akun lebih dulu, lalu data pegawainya, lalu menaruh permintaan "retire"
  v
data/mailops/req/<id>.req  --(intake, tiap 5 detik)-->  catatan pekerjaan (root, data/mailops/state)
  |
  |-- bila arsip diminta: putaran process berikutnya (tiap 60 detik) membuat
  |     data/archive/<domain>__<lokal>__<waktu>.tar.gz[.age|.gpg]   (tidak menunggu masa tenggang)
  v
masa tenggang MAILBOX_PURGE_GRACE_DAYS (bawaan 30 hari)
  |-- akun dibuat lagi    -> pekerjaan "recreated", data TIDAK dihapus
  |-- admin membatalkan   -> pekerjaan "cancelled", data TIDAK dihapus
  v
jatuh tempo: akun dicek lagi, jalur dihitung ulang, kotak surel dihapus -> "purged"
```

Aturan yang dijalankan skrip:

- Pekerja hanya menerima tiga aksi: `refresh`, `retire <email> <0|1>`, dan `cancel <email>`. Tidak ada aksi yang menerima jalur berkas. Berkas permintaan 32 heksadesimal `.req`, maksimal 512 byte, bukan simlink, maksimal 20 per putaran. Isinya tidak pernah dieksekusi.
- Domain email harus sama persis dengan `DOMAIN`. Bagian lokal dibatasi huruf kecil, angka, titik, garis bawah, dan strip tanpa `..` atau `/`.
- `retire` **ditolak** bila akunnya masih ada di `postfix-accounts.cf`, bila kotak surelnya tidak ada atau berupa simlink, atau bila pekerjaan sebelumnya masih menunggu. Penolakan hanya terlihat di tabel hasil halaman **Arsip & pembersihan**.
- Sebelum mengarsip dan sebelum menghapus, jalur dicek: direktori domain dan kotak surel harus direktori nyata bukan simlink, dan `realpath` harus sama persis dengan `/var/mail/<domain>/<lokal>`. Penghapusan memakai `rm -rf --one-file-system` pada jalur itu, tanpa glob.
- Arsip: `tar` lalu `gzip`, dienkripsi dengan `age` bila `BACKUP_AGE_RECIPIENT` terisi dan `age` terpasang di mailserver, atau `gpg` bila `BACKUP_GPG_RECIPIENT` terisi. Bila penerima diisi tetapi alatnya tidak ada, arsip tetap dibuat **tanpa enkripsi** dan diberi tanda `plain` serta peringatan di hasil dan catatan pekerjaan. Tanpa penerima, arsip tidak terenkripsi. Berkas ditulis `.partial` lalu di-`mv`, mode 0600.
- Sebelum menghapus, pekerja mengambil kunci bersama (`state/.jobs.lock`), memuat ulang catatan pekerjaan, dan membatalkan penghapusan bila statusnya bukan lagi menunggu (pembatalan yang masuk lebih dulu selalu menang). Kotak surel lalu diganti nama ke `.purge-*` di direktori yang sama (satu langkah atomik), jalurnya diperiksa ulang, dan baru dihapus. Sisa `.purge-*` dari penghapusan yang terputus dibersihkan pada putaran berikutnya. Setelah penggantian nama pembatalan sudah terlambat, karena data sudah dikeluarkan dari kotak surel.
- Daftar akun yang kosong, tidak terbaca, atau tanpa satu pun baris akun dianggap "tidak diketahui": tidak ada penghapusan dan tidak ada pekerjaan baru. Akibatnya, setelah akun TERAKHIR sebuah instalasi dihapus, penghapusan data baru berjalan bila masih ada minimal satu akun lain. Panel tidak memeriksa penurunan ukuran berkas karena penghapusan akun yang sah juga mengecilkannya.
- Arsip tanpa enkripsi diperiksa dengan `gzip -t` dan `tar -tzf` sebelum dipakai. Arsip `age`/`gpg` tidak bisa diperiksa isinya di server (kunci privat sengaja tidak ada di sana); yang diperiksa adalah kode keluar semua tahap (tar, gzip, enkripsi) dan ukuran lebih dari 0. Kode keluar 1 dari `tar` (berkas berubah saat dibaca) ditoleransi dan dicatat di catatan pekerjaan; kode lebih dari 1 menggagalkan arsip. Karena itu pegang salinan penting sebelum masa tenggang habis, dan uji buka arsip `age`/`gpg` secara berkala dengan kunci privat Anda. Arsip tidak pernah kedaluwarsa otomatis: arsip tanpa enkripsi menumpuk di `data/archive` sampai dihapus manual.
- Ruang kosong disk harus minimal 1,2 kali ukuran kotak surel, kalau tidak arsip gagal dengan pesan jelas.
- Penghapusan hanya dilakukan bila arsip yang diminta berstatus selesai dan berukuran lebih dari 0. Arsip gagal menahan penghapusan. Percobaan maksimal 3 kali dengan jeda 1 jam, lalu menunggu admin (kirim permintaan arsip lagi dari panel, atau batalkan).
- `MAILBOX_PURGE_GRACE_DAYS=0` berarti hapus segera setelah arsip selesai (atau segera bila tanpa arsip).
- `MAILBOX_PURGE_ENABLED=0` mengembalikan perilaku 1.0: data surel dibiarkan di disk. Hanya arsip yang masih bisa diminta (pekerjaan berstatus `archived`). Bila `MAILBOX_PURGE_ENABLED=1` dinyalakan kemudian, pekerjaan `archived` dinilai ulang: masa tenggang `MAILBOX_PURGE_GRACE_DAYS` dimulai saat itu (bukan langsung hapus), dan masih bisa dibatalkan. Pesan hapus di panel kembali menyebut bahwa data perlu dibersihkan manual.
- Bila permintaan tidak terkirim (folder `data/mailops/req` tidak dapat ditulis), akun tetap terhapus. Panel menampilkan peringatan dan mencatat `bersihkan_gagal` di audit.

Audit: `hapus_akun` (dengan kata `arsip` bila diminta), `hapus_pegawai`, `arsip_diminta`, `pembersihan_diminta`, `pembersihan_batal`, `mailops_perbarui`, `bersihkan_gagal`.

Halaman **Arsip & pembersihan** (superadmin) menampilkan pembersihan yang menunggu, daftar arsip (nama, ukuran, tanggal, terenkripsi atau tidak), dan hasil permintaan terakhir. Peringatan muncul bila laporan hilang atau lebih tua dari 10 menit. Pekerjaan selesai dipangkas dari laporan setelah 90 hari.

### Akun yang dihapus di 1.0.0

Akun yang dihapus **sebelum** 1.1.0 meninggalkan data surel yatim di `data/mail-data/<domain>/<lokal>`. Pekerja tidak menemukannya dan **tidak membersihkannya otomatis**, karena tidak pernah ada permintaan hapus untuk akun itu. Bersihkan manual setelah memastikan datanya tidak dibutuhkan (dan membuat arsip bila perlu, lihat bagian 11).

## 10. Membatalkan dan memulihkan

- **Membatalkan pembersihan**: halaman **Arsip & pembersihan**, tombol Batalkan pada baris yang menunggu. Berlaku untuk status menunggu, mengarsipkan, atau gagal. Data tetap di disk, dan akun tetap terhapus.
- **Memulihkan akun (1.1.1)**: tombol **Pulihkan akun** (hanya superadmin) muncul pada baris berstatus menunggu, mengarsipkan, gagal, atau dibatalkan. Formnya meminta kata sandi baru (tombol Buat kata sandi, Tampilkan, dan meter kekuatan, atau centang agar server membuatnya dan menampilkannya sekali) dan kuota yang sudah terisi dari akun sebelum dihapus. Panel lalu membuat ulang akun dengan alamat yang sama lewat jalur yang sama dengan **+ Tambah akun** (validasi, hash, kunci, tulis atomik), mengirim permintaan pembatalan pembersihan, mengembalikan data pegawai, kuota, dan pembatasan kirim, terima, serta login, lalu membuka halaman Kelola akun. Kotak surel lama terpasang kembali karena jalurnya sama. Kata sandi lama tidak pernah disimpan, jadi pemilik perlu diberi kata sandi baru.
  - **Cuplikan.** Saat akun dihapus lewat panel (dan ada pekerjaan arsip atau pembersihan), panel menyimpan cuplikan kuota, pembatasan, dan data pegawai di `data/admin/deleted-accounts.json` (0600, termasuk NIP, sama sensitifnya dengan `employees.json`). Cuplikan dibuang otomatis begitu pekerjaan berstatus `purged` atau `recreated`, akunnya ada lagi, atau pekerjaannya sudah tidak ada di laporan lebih dari sehari. NIP tidak pernah masuk audit; audit hanya mencatat `pulihkan_akun` dengan kuota dan keterangan "data pegawai dipulihkan".
  - **Akun yang dihapus di 1.1.0** tidak punya cuplikan. Tombolnya tetap bekerja, tetapi tanpa data pegawai (isi ulang lewat tombol Kelola) dan dengan kuota bawaan.
  - **Ditolak** bila alamat sudah ada, bila pekerjaan berstatus `purged` (data sudah terhapus, pulihkan dari arsip atau backup), atau bila tidak ada pekerjaan di laporan.
  - **Keamanan data.** Pekerja di mailserver memeriksa ulang daftar akun di bawah kunci tepat sebelum menghapus kotak surel. Akun yang dibuat ulang selalu menang walau permintaan pembatalan terlambat dibaca, dan pekerjaannya ditandai `recreated`. Panel tetap mengirim pembatalan lebih dulu agar status bersih.
- **Cara manual** masih bisa: buat ulang akun dengan alamat yang sama lewat **+ Tambah akun** atau CSV. Data pegawai tidak ikut kembali dengan cara ini.
- Setelah status `purged`, data hanya bisa dipulihkan dari arsip (bila dibuat) atau dari backup `scripts/backup.sh`.

### Mencari (1.1.2)

- **Pensiun**: kolom cari di atas tab mencocokkan sebagian teks email, nama pegawai, kategori jabatan, dan NIP. NIP hanya dicocokkan bila yang mencari superadmin dan kueri berupa angka. Helpdesk hanya bisa mencari email, nama, dan jabatan, jadi NIP tersamar tidak bisa ditebak. Kueri tetap terbawa saat pindah tab atau halaman, angka di tiap tab menunjukkan hasil untuk kueri itu, dan **Reset** mengosongkannya. Satu halaman memuat 50 baris.
- **Arsip & pembersihan** (superadmin): satu kolom cari menyaring tabel pembersihan (email, nama status) dan daftar arsip (nama berkas, email, tanggal seperti `2026-12-01`). Pilihan status menyaring tabel pembersihan saja. Tiap tabel dibagi per 25 baris dengan nomor halaman sendiri.
- Kueri dibatasi 64 karakter dan selalu di-escape. Caddy tidak mencatat kueri `q` di log akses, jadi NIP yang diketik tidak masuk log. NIP tidak masuk audit.

## 11. Membuka dan mengambil arsip

Panel **tidak** menyediakan unduhan arsip. `data/archive` sengaja tidak dipasang ke kontainer mana pun selain mailserver (root, mode 700), sehingga panel yang dibobol tidak dapat mengambil surel. Ambil dari server:

```bash
# [CT] lihat arsip
sudo ls -lh data/archive
# salin ke komputer admin (dari komputer admin)
scp adminmail@server:/opt/mail/data/archive/NAMA-ARSIP ./   # perlu sudo atau chown dahulu karena berkas milik root
```

Karena berkas milik root dengan mode 0600, salin dahulu ke lokasi yang dapat dibaca akun SSH Anda (`sudo cp` lalu `sudo chown`), atau jalankan `sudo rsync` dari server ke tujuan.

Membuka arsip (nama berakhiran `.tar.gz`, `.tar.gz.age`, atau `.tar.gz.gpg`):

```bash
age -d -i kunci-backup.txt NAMA.tar.gz.age > NAMA.tar.gz   # arsip age
gpg -d NAMA.tar.gz.gpg > NAMA.tar.gz                       # arsip gpg
tar -xzf NAMA.tar.gz                                       # menghasilkan folder <lokal>/ berformat Maildir
```

Kunci privat tidak ada di server (lihat [PINDAH-SERVER.md](PINDAH-SERVER.md)). Isi arsip adalah folder Maildir akun (`cur`, `new`, `.Sent`, dan seterusnya). Dua cara memakainya:

1. Impor ke klien surel, atau gunakan `imapsync` dari folder itu.
2. Salin ke Maildir akun yang dibuat ulang lalu sinkronkan indeks: letakkan isinya di `data/mail-data/<domain>/<lokal>/` (pemilik `5000:5000`), lalu `sudo docker exec mailserver doveadm force-resync -u <email> '*'`.

Arsip polos (`plain`) dapat dienkripsi kemudian dengan kunci publik di `.env`:

```bash
sudo scripts/archive-seal.sh
```

Skrip ini mengenkripsi setiap `.tar.gz` polos di `data/archive`, menulis lewat `.partial`, dan menghapus berkas polos hanya bila hasil enkripsi berhasil dan tidak kosong. Aman diulang. Panel tidak menghapus arsip, dan stack tidak menghapus arsip otomatis (lihat [PEMELIHARAAN-JANGKA-PANJANG.md](PEMELIHARAAN-JANGKA-PANJANG.md#5a-pertumbuhan-data-arsip)).

## 12. Variabel .env

Semua opsional. Contoh dan komentar ada di `.env.example`, dan `docker-compose.yml` memakai bawaan yang sama.

| Variabel | Bawaan | Arti |
|---|---|---|
| `PENSIUN_WARN_MONTHS` | `3` | Jendela "pensiun segera" (1 sampai 24 bulan) |
| `PENSIUN_CONTRACT_WARN_DAYS` | `60` | Jendela "kontrak segera" (1 sampai 365 hari) |
| `PENSIUN_CONVENTION` | `akhir_bulan` | `akhir_bulan` atau `tanggal_lahir` (bagian 4) |
| `PENSIUN_DIGEST_ENABLED` | `1` | `0` mematikan surel ringkasan bulanan |
| `PENSIUN_DIGEST_DAY` | `1` | Tanggal kirim (1 sampai 28) |
| `INACTIVE_DAYS` | `180` | Batas akun Tidak aktif (1 sampai 3650 hari) |
| `LASTLOGIN_COLLECT` | `1` | `0` mematikan pengumpul login terakhir di mailserver |
| `MAILBOX_PURGE_ENABLED` | `1` | `0` = perilaku 1.0, data surel akun terhapus dibiarkan |
| `MAILBOX_PURGE_GRACE_DAYS` | `30` | Jeda sebelum data dihapus (0 sampai 3650, 0 = segera setelah arsip selesai) |
| `ARCHIVE_ENCRYPTION` | `auto` | `auto` mengenkripsi bila `BACKUP_AGE_RECIPIENT` atau `BACKUP_GPG_RECIPIENT` terisi dan alatnya ada, `off` tanpa enkripsi |

Nilai di luar rentang dipakai sebagai bawaan. Mengubah `.env` memerlukan `sudo docker compose up -d` (variabel mailserver) dan, untuk variabel panel, kontainer `admin` dibuat ulang otomatis oleh perintah itu.

## 13. Pemecahan masalah

| Gejala | Penyebab dan tindakan |
|---|---|
| Halaman Arsip & pembersihan: "Laporan belum ada" | Mailserver belum dibuat ulang setelah pembaruan, atau `data/mailops` belum ada. Jalankan `sudo scripts/fix-permissions.sh` lalu `sudo docker compose up -d --force-recreate mailserver`, tunggu 1 sampai 2 menit |
| Pesan "Folder permintaan pembersihan tidak bisa diakses" | `data/mailops/req` tidak ada atau bukan milik UID panel. Jalankan `sudo scripts/fix-permissions.sh` dan `sudo docker compose up -d admin` |
| Permintaan hapus ditolak di tabel hasil | Akun masih ada, kotak surel tidak ada atau simlink, atau pekerjaan sebelumnya masih menunggu |
| Arsip bertanda `plain` | Penerima enkripsi kosong atau `age`/`gpg` tidak terpasang di mailserver. Jalankan `sudo scripts/archive-seal.sh` |
| Pekerjaan `failed` | Lihat catatan di halaman (ruang disk kurang, tar gagal). Perbaiki penyebabnya, lalu hapus ulang permintaan atau batalkan |
| Kolom Login terakhir "-" | Periksa `data/usage/last-login.tsv` dan `data/usage/lastlogin-report.err`, serta `sudo docker compose logs mailserver` untuk baris `user-patches: login terakhir dikumpulkan` |
| Surel ringkasan tidak datang | Cek `PENSIUN_DIGEST_ENABLED`, `ALERTS_ENABLED`, umur `data/pensiun/status.tsv`, dan stderr mailserver |

## 14. Yang belum diuji dan pertanyaan terbuka

### Belum pernah dijalankan

Sandbox pengembangan tidak punya Docker. Semua yang tertulis di dokumen ini diuji lewat tes unit Python, tes skrip shell dengan direktori dan perintah palsu, dan render halaman di Chromium headless. **Belum pernah dijalankan terhadap**:

- Docker dan `docker compose` nyata (build image, mount baru, `--force-recreate`).
- docker-mailserver 17 nyata (pemasangan skrip dari `user-patches.sh`, loop latar, `mail.log` asli, `sendmail` untuk ringkasan).
- Dovecot 2.4 nyata (format baris log `Logged in:` diambil dari berkas uji DMS, bukan dari server ini; pemasangan kembali kotak surel lama setelah akun dibuat ulang; `doveadm force-resync`).
- `age` dan `gpg` sungguhan di mailserver (tes memakai perintah palsu), serta ukuran arsip dan lama pengarsipan pada kotak surel besar.
- Perilaku JavaScript di peramban secara interaktif (halaman hanya dirender).
- Bahwa panel dapat menulis ke `data/mailops/req` dan `data/pensiun` dengan pemilik hasil `fix-permissions.sh` di LXC unprivileged.

Jalankan daftar periksa di [PANDUAN-DEPLOY.md](PANDUAN-DEPLOY.md#migrasi-ke-110) di server uji sebelum mengandalkan fitur ini, terutama pembersihan: uji dengan satu akun percobaan dengan arsip dicentang dan `MAILBOX_PURGE_GRACE_DAYS=0`.

### Pertanyaan terbuka tentang BUP

1. Kategori lainnya dan peraturan sektoral: hakim, jaksa, guru (apakah BUP 60 dan dasarnya), dan jabatan lain belum terverifikasi.
2. Profesor 70 tahun: perlu ketentuan penetapan per orang, hanya lewat BUP manual.
3. Apakah mulai pensiun (TMT) memang tanggal 1 bulan berikutnya, dan apa dasar pasalnya. Panel memakai konvensi itu tetapi tidak menemukannya di teks PP 11/2017.
4. Pegawai yang lahir tanggal 1: aturan khusus dalam praktik tidak diterapkan.
5. Kasus peralihan Pasal 354 sampai 356 PP 11/2017 (Pasal 355 khususnya): tidak diterapkan otomatis dan tidak pernah diuji terhadap data nyata.
6. Apakah NIP PPPK memakai format posisi tanggal lahir yang sama dengan NIP PNS. Panel memeriksanya dengan aturan yang sama.
