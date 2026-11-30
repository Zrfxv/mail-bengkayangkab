# Mengelola akun email

Cara utama mengelola akun adalah **panel admin web** (bagian [10](#10-panel-admin-web)): tambah akun, reset password pengguna yang lupa, cari alamat email, dan lihat pemakaian penyimpanan tanpa memberi admin akses ke server. Terminal di server (container Proxmox tempat Docker berjalan) tetap tersedia sebagai cadangan lewat skrip repo ini dan perintah `setup` bawaan docker-mailserver (DMS). Pengguna biasa hanya memakai webmail untuk membaca dan mengirim surel, mengatur filter, dan balasan otomatis. Mengganti password sendiri lewat webmail belum tersedia (alasan di [bagian 8](#8-mengapa-pengguna-belum-bisa-ganti-password-sendiri-di-webmail)); pengguna meminta admin mereset lewat panel.

Bagian 1 sampai 9 menjelaskan cara CLI (cadangan). Semua perintah di bawah dijalankan di folder repo (contoh `/opt/mail`) dan memakai nama kontainer `mailserver` seperti di `docker-compose.yml`. Perintah `docker exec` dengan `-it` diperlukan bila perintah menanyakan password.

## Ringkasan

| Tugas | Perintah |
|---|---|
| Tambah banyak akun dari CSV | `scripts/add-accounts-from-csv.sh [--dry-run] [file.csv]` |
| Tambah satu akun | `docker exec -it mailserver setup email add user@bengkayangkab.go.id` |
| Ganti password | `docker exec -it mailserver setup email update user@bengkayangkab.go.id` |
| Hapus akun | `docker exec -it mailserver setup email del user@bengkayangkab.go.id` |
| Daftar akun | `docker exec mailserver setup email list` |
| Atur kuota | `docker exec mailserver setup quota set user@bengkayangkab.go.id 2G` |
| Alias | `docker exec mailserver setup alias add\|del\|list ...` |
| DKIM | `docker exec mailserver setup config dkim domain bengkayangkab.go.id keysize 2048 selector mail` |

Daftar semua perintah dan opsinya: `docker exec mailserver setup help`.

## 1. Menambah akun

### Banyak akun sekaligus (disarankan)

1. Isi `migration/accounts.csv` (salin dari `migration/accounts.csv.example`, lalu `chmod 600`):

   ```
   email,old_password,new_password,quota_mb
   nama@bengkayangkab.go.id,PASSWORD_LAMA,PASSWORD_BARU_MIN_10_KARAKTER,50
   ```

   `old_password` hanya dipakai untuk migrasi dari cPanel. Bila bukan untuk migrasi, isi sembarang teks tanpa koma. Password baru minimal 10 karakter dan tidak boleh mengandung koma. `quota_mb` bawaan 50 (MB) bila kosong. Untuk akun migrasi, isi `quota_mb` lebih besar dari ukuran kotak surel lama (lihat peringatan di bawah).

2. Uji, lalu jalankan:

   ```bash
   sudo scripts/add-accounts-from-csv.sh --dry-run
   sudo scripts/add-accounts-from-csv.sh
   sudo docker exec mailserver setup email list
   ```

   Skrip membuat hash SHA512-CRYPT di host (`openssl passwd -6 -stdin`), menulisnya ke `config/dms/postfix-accounts.cf`, lalu menulis kuota (`email:<n>M`) ke `config/dms/dovecot-quotas.cf`, format yang sama dengan `setup quota set` dan panel admin. Tanpa `docker`. Kolom `quota_mb` yang kosong memakai `DEFAULT_QUOTA_MB` dari `.env`. Akun aktif beberapa detik kemudian. Bila akun sudah ada, password dan kuotanya diperbarui sesuai CSV.

3. Hapus CSV bila tidak dipakai lagi: `shred -u migration/accounts.csv`.

### Satu akun

```bash
sudo docker exec -it mailserver setup email add nama@bengkayangkab.go.id
```

Perintah meminta password secara interaktif. Hindari menulis password sebagai argumen (`... add user pass`), karena tampil di riwayat shell dan daftar proses.

## 2. Mengganti password

```bash
sudo docker exec -it mailserver setup email update nama@bengkayangkab.go.id
```

Alternatif: ubah kolom `new_password` di CSV, lalu jalankan `scripts/add-accounts-from-csv.sh` (akun yang sudah ada diperbarui). Password baru berlaku untuk webmail dan semua aplikasi surel (IMAP/SMTP). Sesi webmail yang sedang terbuka tetap berjalan sampai habis (30 menit tanpa aktivitas).

## 3. Menghapus akun

```bash
sudo docker exec -it mailserver setup email del nama@bengkayangkab.go.id
```

Perintah ini dapat menanyakan apakah data kotak surel ikut dihapus. Data yang sudah terhapus tidak dapat dipulihkan kecuali dari backup (`scripts/backup.sh`). Cek opsinya lebih dulu dengan `docker exec mailserver setup help`. Bila hanya ingin menonaktifkan sementara, ganti password dengan nilai acak panjang lewat `setup email update`.

**Hapus lewat panel (1.1.0).** Dialog hapus punya kotak centang "Arsipkan isi kotak surel sebelum dihapus" (bawaan tidak dicentang). Panel menghapus akun, lalu pekerja di mailserver membuat arsip bila diminta (`data/archive`) dan menghapus data surelnya setelah `MAILBOX_PURGE_GRACE_DAYS` hari (bawaan 30). Selama masa tenggang pembersihan dapat dibatalkan di menu **Arsip & pembersihan**, dan membuat ulang akun dengan alamat yang sama memasang kembali kotak surel lamanya. `MAILBOX_PURGE_ENABLED=0` mengembalikan perilaku 1.0 (data dibiarkan di disk). Perintah `setup email del` di atas tidak melalui alur ini. Rincian: [PENSIUN-DAN-ARSIP.md](PENSIUN-DAN-ARSIP.md#9-menghapus-akun-arsip-masa-tenggang-pembersihan).

**Memulihkan akun yang terhapus (1.1.1).** Selama data surelnya belum dibersihkan, buka **Arsip & pembersihan** dan klik **Pulihkan akun** pada baris akun itu. Tetapkan kata sandi baru (atau biarkan server membuatnya) dan periksa kuotanya. Akun dibuat ulang dengan alamat yang sama, surel lama muncul kembali, dan data pegawai, kuota, serta pembatasan ikut kembali (kecuali akun dihapus di 1.1.0, yang kembali tanpa data pegawai). Tidak bisa bila datanya sudah dibersihkan. Rincian: [PENSIUN-DAN-ARSIP.md](PENSIUN-DAN-ARSIP.md#10-membatalkan-dan-memulihkan).

### Data pegawai, pensiun, dan akun tidak aktif (1.1.0)

Di panel, kartu "Data pegawai" pada halaman Kelola akun (dan bagian opsional saat menambah akun) menyimpan nama, NIP, tanggal lahir, jenis (PNS, PPPK, Non-ASN), kategori jabatan, BUP manual, dan akhir kontrak. Daftar akun mendapat lencana status (Pensiun tanggal, Sudah pensiun, Kontrak berakhir, Data belum diisi, Tidak aktif), pencarian berdasarkan nama pegawai (dan NIP untuk superadmin), filter tab, dan urutan menurut tanggal pensiun. Halaman **Pensiun** merangkum semuanya dan menyediakan impor CSV. Helpdesk tidak melihat NIP dan tanggal lahir utuh. Akun pensiun hanya ditandai, tidak ditangguhkan otomatis. Rincian, sumber BUP, dan hal yang belum terverifikasi: [PENSIUN-DAN-ARSIP.md](PENSIUN-DAN-ARSIP.md).

**Mencari di Pensiun dan Arsip (1.1.2).** Halaman **Pensiun** dan **Arsip & pembersihan** punya kolom cari seperti halaman Akun. Kueri bertahan saat pindah tab dan halaman, dan tombol **Reset** menghapusnya. Helpdesk tidak bisa mencari lewat NIP. Rincian: [PENSIUN-DAN-ARSIP.md](PENSIUN-DAN-ARSIP.md#mencari-112).

## 4. Melihat akun dan kuota

```bash
sudo docker exec mailserver setup email list
sudo docker exec mailserver doveadm quota get -u nama@bengkayangkab.go.id
```

Kuota dipakai karena `ENABLE_QUOTAS: 1` di `docker-compose.yml`. Pengguna melihat pemakaian kuota di kiri bawah webmail (lihat bagian 5a).

## 5. Mengatur kuota

```bash
sudo docker exec mailserver setup quota set nama@bengkayangkab.go.id 2G
sudo docker exec mailserver setup quota del nama@bengkayangkab.go.id    # tanpa batas
```

Satuan umum: `500M`, `2G`. Bila surel masuk ditolak atau imapsync berhenti dengan "Disk quota exceeded", naikkan kuota akun yang bersangkutan.

## 5a. Kuota bawaan, indikator di webmail, dan peringatan

### Peringatan kuota akun migrasi

**Peringatan: kuota akun migrasi.** Kuota bawaan hanya 50 MB per pengguna. Bila kuota yang dipilih lebih kecil dari pemakaian kotak surel lama, imapsync akan kena batas kuota di tengah jalan (`NO [OVERQUOTA]`) dan surel baru yang masuk ke akun itu ditolak. Atur kuota lebih besar dari ukuran kotak surel lama SEBELUM migrasi (kolom `quota_mb` di CSV, `setup quota set`, atau halaman akun di panel). Panel menampilkan peringatan bila kuota yang dipilih lebih kecil dari pemakaian saat ini. Kuota akun yang sudah punya nilai sendiri tidak diubah oleh perubahan bawaan ini.

**Kuota bawaan.** Akun tanpa baris di `dovecot-quotas.cf` memakai `POSTFIX_MAILBOX_SIZE_LIMIT`, yang di `docker-compose.yml` diisi dari `DEFAULT_QUOTA_MB` di `.env` (bawaan 50 MB per pengguna). Tanpa pengaturan ini DMS 17 memakai batas 0, yang berarti tanpa batas, dan Dovecot tidak melaporkan kuota sama sekali. Akibatnya webmail tidak menampilkan indikator penyimpanan. Jangan mengisi `DEFAULT_QUOTA_MB=0`. Mengubah nilai ini perlu `docker compose up -d mailserver` (kontainer dibuat ulang, surel tidak hilang).

**Akun lama yang sudah ada.** Akun yang dibuat sebelum pengaturan ini ikut memakai kuota bawaan setelah mailserver dibuat ulang. Untuk memberi kuota sendiri, pakai panel (**Ubah kuota**) atau CLI. Satu kali jalan untuk semua akun yang belum punya baris kuota, misalnya 2 GB:

```bash
for a in $(sudo docker exec mailserver setup email list | awk '/^\* /{print $2}'); do
  grep -qi "^$a:" config/dms/dovecot-quotas.cf 2>/dev/null || sudo docker exec mailserver setup quota set "$a" 2G
done
```

Periksa hasilnya dengan `sudo docker exec mailserver doveadm quota get -u nama@bengkayangkab.go.id`.

**Yang dilihat pengguna.** Di dasar daftar folder webmail ada batang penyimpanan dengan teks seperti `1,2 GB dari 2 GB (60%)`. Batang hijau di bawah 80%, kuning tua mulai 80%, merah mulai 90%, dan kedua mode (terang dan gelap) punya warna sendiri. Mengeklik batang membuka rincian. Rincian per folder ada di **Pengaturan > Folder**.

**Peringatan lewat surel.** DMS 17 sudah mengirim surel ke kotak masuk pengguna saat pemakaian melewati 80% dan 95%, dan saat kembali di bawah batas (konfigurasi `quota_warning` bawaan di `90-quota.conf`). Repo ini mengganti isi pesannya ke bahasa Indonesia lewat `config/dms/user-patches.sh` dan `config/dms/quota-warning.sh`. Bila pemasangan gagal, pesan bawaan DMS (bahasa Inggris) tetap terkirim. Tidak ada konfigurasi `quota_warning` tambahan di `dovecot.cf`, supaya peringatan tidak terkirim ganda.

**Bila penyimpanan penuh**, surel baru ditolak pengirim dengan pesan "Mailbox is full". Pengguna dapat menghapus surel lama, mengosongkan folder Sampah dan Spam (Sampah mendapat ruang tambahan 50 MB agar penghapusan tetap bisa dilakukan), atau admin menaikkan kuota lewat panel.

**Belum diuji:** semua ini ditulis dari dokumentasi dan kode sumber DMS 17.0.0 dan Roundcube 1.7.7. Tidak ada Dovecot atau Roundcube yang dijalankan saat pembuatannya. Setelah deploy, periksa `doveadm quota get`, tampilan batang di webmail, dan kirim surel uji sampai 80% untuk melihat peringatan.

## 6. Alias dan penerusan

### Apa itu alias

Alias adalah alamat tambahan yang menerima surel lalu mengantarkannya ke kotak surel lain, di dalam server ini atau ke alamat di luar. Alias **bukan akun**: tidak punya password, tidak bisa dipakai login ke webmail, dan tidak punya penyimpanan atau kuota sendiri. Surel yang masuk ke alias langsung muncul di kotak surel tujuannya dan memakai kuota tujuan itu. Satu alias dapat diarahkan ke beberapa tujuan sekaligus. Satu kotak surel dapat punya banyak alias.

Contoh pemakaian di instansi pemerintah daerah:

| Alias | Tujuan | Kegunaan |
|---|---|---|
| `info@bengkayangkab.go.id` | `budi@bengkayangkab.go.id` | Alamat umum untuk masyarakat. Bila petugasnya berganti, cukup ubah tujuan, alamat di brosur dan situs tetap sama |
| `humas@bengkayangkab.go.id` | `sari@...` dan `andi@...` | Surel humas diterima dua staf sekaligus |
| `redaksi@bengkayangkab.go.id` | `staf1@...`, `staf2@...`, `staf3@...` | Kiriman berita atau naskah ke satu alamat, dibaca beberapa staf |
| `postmaster@bengkayangkab.go.id` | akun admin teknis | Lihat bagian 7. Cukup alias bila admin sudah punya kotak surel sendiri |

Cara membuat: menu **Alias** di panel admin (superadmin), atau perintah berikut. Mengirim **dari** alamat alias memerlukan pengaturan tambahan (identitas di webmail), karena alias hanya mengatur surel yang masuk.

```bash
sudo docker exec mailserver setup alias list
sudo docker exec mailserver setup alias add info@bengkayangkab.go.id nama@bengkayangkab.go.id
sudo docker exec mailserver setup alias del info@bengkayangkab.go.id nama@bengkayangkab.go.id
```

Penerusan ke alamat di luar domain memakai perintah yang sama dengan tujuan eksternal:

```bash
sudo docker exec mailserver setup alias add nama@bengkayangkab.go.id nama.pribadi@gmail.com
```

Catatan penerusan eksternal:

- Surel yang diteruskan ke penyedia lain (mis. Gmail) dapat gagal SPF di tujuan karena pengirim aslinya bukan server ini. Bila banyak yang masuk spam atau ditolak, pertimbangkan tidak meneruskan.
- Pengguna dapat membuat aturan penerusan sendiri dan balasan otomatis (cuti) di webmail: **Pengaturan > Filter** dan **Pengaturan > Balasan otomatis** (plugin `managesieve` aktif, terhubung ke port 4190 di mailserver).

## 7. Akun postmaster

Tidak ada akun "admin" khusus untuk surel. `POSTMASTER_ADDRESS` di `docker-compose.yml` diisi dari `ADMIN_EMAIL` di `.env` (bawaan `postmaster@bengkayangkab.go.id`).

**Membuatnya lewat panel admin sudah benar.** Menu **Akun**, tombol **+ Tambah akun**, isi `postmaster` sebagai nama sebelum `@`, password kuat, dan kuota. Hasilnya sama dengan `setup email add` atau CSV, karena panel menulis berkas akun yang sama dengan yang dibaca DMS. Tidak ada langkah tambahan. Sesudahnya, periksa dengan `docker exec mailserver setup email list`.

**Mengapa akun ini harus ada:**

- `ADMIN_EMAIL` dipakai sebagai alamat `rua` pada rekaman DMARC dan TLS-RPT (`scripts/print-dns.sh`, `scripts/setup.sh`). Laporan harian dari Google, Microsoft, dan penyedia lain dikirim ke alamat itu. Tanpa kotak surel, laporan ditolak dan Anda tidak melihat siapa yang memalsukan domain atau kegagalan TLS saat MTA-STS diperketat.
- RFC 5321 bagian 4.5.1 mewajibkan setiap domain yang menerima surel menerima surel untuk `postmaster` (tanpa membedakan huruf besar atau kecil). Server lain dan operator memakainya untuk melaporkan masalah pengiriman.
- RFC 2142 menetapkan alamat peran standar (`postmaster`, `abuse`, `hostmaster`, `webmaster`, dan lain-lain) yang diharapkan ada. Penyedia dan pihak yang memeriksa penyalahgunaan sering menulis ke `abuse@` dan `postmaster@`.
- DMS juga mengirim peringatan kuota dan pemberitahuan sistem dari alamat ini (`config/dms/quota-warning.sh`).

Pastikan seseorang membaca kotak surel itu secara berkala, atau buat alias dari `abuse@`, `hostmaster@`, dan `webmaster@` ke `postmaster@` (menu **Alias**). Bila `ADMIN_EMAIL` diubah, buat akunnya, jalankan ulang `scripts/print-dns.sh`, dan perbarui rekaman `_dmarc` dan `_smtp._tls`.

`scripts/setup.sh` hanya mencetak catatan bila akun `ADMIN_EMAIL` belum ada. Pengelolaan akun lain tetap lewat panel, bukan lewat akun ini.

## 8. Mengapa pengguna belum bisa ganti password sendiri di webmail

Plugin `password` bawaan Roundcube tidak diaktifkan. Alasannya:

- DMS menyimpan akun di `config/dms/postfix-accounts.cf` dengan format `email|{SHA512-CRYPT}hash`. Driver bawaan plugin yang paling mendekati (`dovecot_passwdfile`) membaca baris berformat `pengguna:hash` yang dipisah titik dua, sehingga tidak cocok dengan berkas ini (dibaca dari kode Roundcube 1.7.7).
- Agar plugin dapat menulis password, kontainer Roundcube harus diberi akses tulis ke berkas yang berisi hash semua akun. Roundcube adalah aplikasi yang terbuka ke internet. Bila ia diretas, penyerang dapat mengganti password akun mana pun. Itu menambah risiko besar untuk fitur kecil.
- Hasil tulis ke berkas itu juga harus tetap berformat dan berizin yang dibaca DMS. Itu belum diuji di server ini.

Karena itu penggantian password dilakukan administrator (bagian 2). Bila kelak diperlukan, jalur yang lebih aman adalah driver khusus yang memanggil layanan kecil terpisah dengan hak terbatas, bukan memberi Roundcube akses tulis langsung. Itu belum dibuat.

## 9. DKIM

DKIM dibuat oleh `scripts/setup.sh` (selector `mail`, 2048 bit). Kunci berada di `config/dms/rspamd/dkim/` dan kunci publiknya di berkas `*public.dns.txt`. Untuk membuat ulang (mis. kunci bocor):

```bash
sudo docker exec mailserver setup config dkim domain bengkayangkab.go.id keysize 2048 selector mail
sudo docker restart mailserver
sudo cat config/dms/rspamd/dkim/*public.dns.txt
```

Perbarui TXT `mail._domainkey.bengkayangkab.go.id` di DNS dengan isi baru. Detail DNS ada di [DNS-DAN-KEAMANAN.md](DNS-DAN-KEAMANAN.md) dan [PANDUAN-DEPLOY.md](PANDUAN-DEPLOY.md#11-rekaman-dns-spf-dkim-dmarc). Bila sudah ada kunci untuk selector yang sama, perintah di atas dapat menolak menimpa. Gunakan selector baru (mis. `mail2`) lalu perbarui DNS dengan nama selector itu.

<!-- panel-admin:mulai -->
## 10. Panel admin web

Panel ada di folder `admin/` (Python, hanya pustaka standar, tanpa dependensi pip) dan berjalan sebagai kontainer `admin-panel` di alamat `https://admin-mail.bengkayangkab.go.id` (nilai `ADMIN_HOSTNAME` di `.env`). Cara memasangnya ada di [PANDUAN-DEPLOY.md](PANDUAN-DEPLOY.md#17-panel-admin-akun-email). Model ancaman dan risiko sisa ada di [KEAMANAN.md](KEAMANAN.md#8-panel-admin-akun-email).

### Mengapa bukan dms-gui atau panel komunitas lain

Proyek yang ada dinilai November 2026. [docker-mailserver-admin](https://github.com/docker-mailserver/docker-mailserver-admin) tidak terawat (commit terakhir Oktober 2021). [dms-gui](https://github.com/audioscavenger/dms-gui) membuat akun dengan menjalankan perintah `setup` di kontainer DMS lewat `docker.sock` dan REST API tambahan di dalam kontainer DMS (dari README proyek). Akses `docker.sock` setara root di host, dan itu sama dengan memberi admin email akses ke server, persis yang ingin dihindari. Panel di repo ini tidak memakai `docker.sock`. Ia menulis langsung berkas akun DMS (`postfix-accounts.cf`, `dovecot-quotas.cf`, `postfix-virtual.cf`) yang diterapkan DMS secara otomatis, dan membaca ukuran direktori surel secara hanya-baca.

### Peran

| Peran | Boleh |
|---|---|
| `superadmin` | Semuanya: tambah, hapus, nonaktifkan akun, ubah kuota, kelola alias, kelola admin panel, reset 2FA admin, baca log audit |
| `helpdesk` | Cari akun, lihat pemakaian penyimpanan, reset password pengguna, ganti password sendiri |

### Admin pertama (bootstrap)

Panel butuh minimal satu admin sebelum bisa dipakai. Buat dari server, dengan kontainer `admin` yang sedang berjalan (`docker compose up -d --build admin caddy`):

```bash
# Password dibaca dari stdin (tidak tampil di daftar proses dan tidak di riwayat shell bila memakai read -s)
read -rs -p "Password: " PW; echo
printf '%s\n' "$PW" | docker compose exec -T admin python -m app.cli create-admin NAMA --role superadmin
unset PW

# Atau interaktif (diminta mengetik password dua kali): wajib -it, tanpa -T
docker compose exec -it admin python -m app.cli create-admin NAMA --role superadmin
```

Catatan:

- `docker compose exec` butuh kontainer `admin` berjalan. Bila belum, gunakan `docker compose run --rm -it admin python -m app.cli create-admin NAMA --role superadmin`. Perintah `run` memakai mount dan UID yang sama dari `docker-compose.yml`, sehingga berkas `data/admin/admins.json` tertulis di tempat yang benar.
- Tanpa terminal (stdin bukan TTY) CLI membaca satu baris dari stdin. Dengan terminal ia bertanya dua kali dan tidak menampilkan ketikan.
- Password admin panel minimal 12 karakter dan maksimal 128, minimal 3 dari 4 jenis karakter, tidak sama dengan atau memuat nama pengguna atau domain, tidak berupa karakter berulang atau berurutan (mis. `aaaa`, `12345`), dan tidak memuat kata umum. Aturan yang sama berlaku untuk password kotak surel yang dibuat di panel. Bila ditolak, pesan kesalahan menyebut alasannya.
- Perintah lain: `python -m app.cli list-admins`, dan `python -m app.cli reset-2fa NAMA` (nama lama `reset-admin-totp` tetap berlaku). Lihat bagian "Reset dan ganti 2FA" di bawah.
- Kebijakan login: setelah 5 kegagalan untuk satu nama admin, nama itu dikunci 30 detik, berlipat dua tiap kegagalan berikutnya sampai 15 menit. Kegagalan dari satu alamat IP dihitung sama, sehingga alamat itu terkunci untuk semua nama. Hukuman tersimpan di `data/admin` dan tetap berlaku setelah kontainer dimulai ulang. Nama yang tidak ada diperlakukan sama dengan nama yang ada. Akibatnya orang yang dapat menjangkau panel bisa mengunci sementara nama admin yang diketahuinya. Sesi habis setelah 20 menit tanpa aktivitas atau 8 jam sejak login (`ADMIN_SESSION_IDLE_MIN`, `ADMIN_SESSION_MAX_HOURS`). Ringkasan kontrol dan sarannya: [KEAMANAN.md bagian 9](KEAMANAN.md#9-penguatan-akses-panel-admin).
- Pemakaian penyimpanan per akun dibaca dari laporan `usage-report.tsv` yang ditulis loop di kontainer mailserver tiap 5 menit ke `data/usage/` (panel tidak membaca isi kotak surel). Bila laporan belum ada atau lebih tua dari 30 menit, halaman Ringkasan dan Akun menampilkan banner peringatan dan panel mencoba membaca langsung; bila tidak boleh, nilainya tampil `?` dan "tidak diketahui", bukan 0. Setelah panel dibuka, nilai bisa kosong beberapa detik karena pemindaian berjalan di latar. Angka panel adalah ukuran berkas, sedangkan persentase webmail dihitung Dovecot dari ukuran pesan, jadi keduanya dapat berbeda sedikit.
- Akun yang dinonaktifkan tetap menerima surel lewat Postfix dan tetap menghabiskan kuota; hanya login yang ditutup.
- Panel hanya dapat dibuka lewat HTTPS (cookie sesi `__Host-sid` bertanda Secure), jadi pakai alamat `https://` lewat Caddy, bukan port 8080 langsung.

Pendaftaran 2FA (TOTP) dilakukan admin sendiri saat pertama masuk, **tanpa token**. Di halaman login, admin mengisi nama dan password dan **mengosongkan kolom kode 2FA**, lalu panel menampilkan **kode QR**. Buka aplikasi autentikator (Google Authenticator, Aegis, FreeOTP), pilih tambah akun, pindai kodenya, lalu masukkan kode 6 digit. Pendaftaran harus selesai dalam 15 menit (`ADMIN_ENROLL_MINUTES`) dan sebelum itu tidak ada halaman lain yang terbuka. Login ulang dalam masa itu memakai kode QR yang sama (rahasia tidak diganti), jadi kode yang sudah dipindai tetap sah. Bila habis atau salah kode berkali-kali, login ulang untuk mendapat rahasia baru. Bila tidak bisa memindai, buka **Tidak bisa memindai?** untuk kunci rahasia dan URI `otpauth://` sebagai teks, lalu ketik kuncinya secara manual. Kode QR dibuat di server tanpa pustaka tambahan dan ditanam langsung di halaman (tidak ada gambar yang dapat disimpan atau di-cache, halaman `Cache-Control: no-store`). Panel kemudian menampilkan **10 kode pemulihan** sekali saja: simpan di tempat aman. Kode pemulihan dipakai di kolom kode 2FA bila ponsel hilang (tiap kode sekali pakai) dan dapat dibuat ulang di menu pengguna, **Kode pemulihan 2FA**. Setelah itu setiap login meminta password dan kode TOTP. Superadmin tidak menyerahkan token apa pun, hanya password awal.

**Risiko sisa, harap dipahami.** Sebelum admin yang sah mendaftarkan 2FA, password adalah satu-satunya penghalang. Siapa pun yang tahu password awal itu dapat masuk lebih dulu dan mendaftarkan 2FA di ponselnya sendiri. Karena itu: serahkan password awal hanya kepada orangnya lewat jalur aman, minta ia langsung masuk dan mendaftar 2FA, lalu ganti passwordnya di **Kata sandi saya**. Superadmin dapat memeriksa menu **Audit** untuk entri `enroll_2fa_mulai` dan `enroll_2fa_selesai`. Hal yang sama berlaku setelah **Reset 2FA**. Bila ada yang mencurigakan, jalankan **Reset 2FA** lagi dan ganti passwordnya. Rincian: [KEAMANAN.md bagian 9.1](KEAMANAN.md#91-pendaftaran-2fa-saat-pertama-masuk-tanpa-token).

### Reset dan ganti 2FA

| Situasi | Cara |
|---|---|
| Ganti ponsel dan ponsel lama masih ada | Menu pengguna (nama di kanan atas) > **Ganti 2FA saya**. Isi password dan kode 2FA saat ini (atau satu kode pemulihan), pindai QR baru, masukkan kode 6 digit. 2FA lama tetap berlaku sampai kode baru benar, jadi proses yang ditinggalkan di tengah jalan tidak mengunci Anda. Setelah selesai, 10 kode pemulihan baru tampil sekali, kode lama mati, dan sesi Anda di perangkat lain berakhir |
| Admin lain kehilangan ponsel dan kode pemulihan | Superadmin: menu **Kelola admin** > **Reset 2FA** pada barisnya. Rahasia dan kode pemulihan lama langsung tidak berlaku dan semua sesi admin itu dicabut. Tidak ada token: admin itu cukup login dengan password dan kolom 2FA kosong, lalu mendaftar ulang dengan QR. Tercatat di audit sebagai `reset_2fa`. Helpdesk tidak dapat melakukannya, dan superadmin memakai **Ganti 2FA saya** untuk dirinya sendiri |
| Kode pemulihan hampir habis atau bocor | Menu pengguna > **Kode pemulihan 2FA**, isi password, kode lama diganti 10 kode baru |
| Darurat: tidak ada superadmin yang bisa masuk | Orang dengan akses server menjalankan perintah di bawah |

Reset darurat lewat server (butuh kontainer `admin-panel` berjalan; bila belum, ganti `exec` dengan `run --rm`):

```
sudo docker compose exec admin python -m app.cli reset-2fa NAMA
```

Perintah ini tidak mencetak token: admin itu mendaftar ulang saat login berikutnya dengan password dan kolom 2FA kosong. Sesi yang sedang berjalan otomatis berhenti pada permintaan berikutnya, tanpa memulai ulang kontainer. Daftar admin: `docker compose exec admin python -m app.cli list-admins`.

### Tanya jawab: ganti 2FA, 2FA hilang, dan perangkat tepercaya

**Apakah mengganti 2FA sendiri harus login dulu?** Ya. **Ganti 2FA saya** ada di menu pengguna (nama di kanan atas), jadi admin harus sudah masuk. Di halaman itu admin mengisi password dan kode 2FA saat ini (atau satu kode pemulihan), lalu memindai QR baru.

**Bagaimana bila admin tidak punya perangkat 2FA saat login (ponsel hilang atau rusak)?** Pilih sesuai keadaan:

1. Punya kode pemulihan: di halaman login, isi kode pemulihan (10 karakter, mis. `ABCDE-FGHJK`) di kolom kode 2FA sebagai ganti kode 6 digit. Tiap kode hanya sekali pakai. Setelah masuk, buka **Ganti 2FA saya** (kode pemulihan juga diterima di sana), daftarkan perangkat baru, dan simpan 10 kode pemulihan baru.
2. Tidak punya kode pemulihan juga: superadmin membuka **Kelola admin**, menekan **Reset 2FA** pada baris admin itu, lalu memberi tahu admin itu. Admin login dengan password dan kolom 2FA kosong, lalu mendaftar ulang dengan QR.
3. Tidak ada superadmin yang bisa masuk: orang dengan akses server menjalankan `sudo docker compose exec admin python -m app.cli reset-2fa NAMA`, yang mereset 2FA tanpa token.

**Bisakah ada pilihan "percayai perangkat ini 30 hari" supaya tidak selalu memasukkan kode 2FA?** Bisa, dan sifatnya pilihan. Di halaman login ada kotak **Percayai perangkat ini selama 30 hari**. Bila dicentang saat masuk dengan password dan kode 2FA yang benar, peramban itu menyimpan cookie `__Host-trust`. Pada login berikutnya dari peramban yang sama, kolom kode 2FA boleh dikosongkan, tetapi **kata sandi tetap selalu diminta**. Aturannya:

- Masa berlaku diatur `ADMIN_TRUST_DAYS` di `.env` (bawaan 30). Isi `0` untuk mematikan fitur ini sama sekali (kotak hilang dan cookie lama tidak berlaku). Setelah mengubahnya, jalankan `sudo docker compose up -d admin`.
- Semua perangkat tepercaya admin dicabut otomatis bila kata sandinya diganti, 2FA-nya direset atau diganti, atau kode pemulihannya dibuat ulang.
- Admin melihat dan mencabut perangkatnya sendiri (satu per satu atau **Cabut semua**) di menu pengguna > **Perangkat tepercaya**. Superadmin dapat mencabut semua perangkat tepercaya admin lain lewat tombol **Cabut perangkat tepercaya** di **Kelola admin**. Helpdesk tidak dapat mencabut perangkat admin lain.
- Satu admin paling banyak 10 perangkat tepercaya, yang tertua dihapus bila lebih.
- Penguncian login per akun dan per IP tetap berlaku. Pemberian, pemakaian, dan pencabutan dicatat di audit (`trust_diberikan`, `trust_dipakai`, `trust_dicabut`), tanpa token.
- **Risiko:** siapa pun yang memegang profil peramban itu **dan** mengetahui password dapat masuk tanpa 2FA sampai 30 hari. Jangan dicentang di komputer bersama atau komputer umum, dan cabut perangkat bila laptop hilang.

### Tugas harian di panel

| Tugas | Cara |
|---|---|
| Cari alamat email pengguna yang lupa | Menu **Akun** (halaman gaya cPanel: jumlah akun, kolom cari, tab filter, tabel dapat diurutkan, hapus massal), ketik sebagian nama di kolom cari. Daftar menampilkan alamat, kuota, pemakaian, dan login terakhir (bila terbaca dari log) |
| Tambah akun | Menu **Akun**, tombol **+ Tambah akun** di kanan atas halaman itu (superadmin; tidak ada tombol di bilah menu atas). Isi nama sebelum `@`, password, dan kuota (bawaan `DEFAULT_QUOTA_MB`). Akun aktif dalam beberapa detik |
| Reset password yang lupa | Buka akun (**Kelola**), bagian **Keamanan**: ketik password baru atau klik **Buat kata sandi** (acak dari server, tampil sekali), perhatikan meter kekuatan, lalu simpan. Sampaikan password baru lewat jalur lain, minta pengguna menggantinya |
| Lihat pemakaian per pengguna | Kolom pemakaian di daftar akun dan halaman rincian akun |
| Lihat total penyimpanan | Menu **Ringkasan**: penyimpanan server (terpakai dan tersisa), total per domain, dan akun yang memakai 80% kuota atau lebih |
| Ubah kuota | Halaman akun, bagian **Penyimpanan**: angka dan satuan MB atau GB, atau **Tanpa batas** (superadmin). Bar pemakaian hijau, kuning mulai 70%, merah mulai 90% |
| Hentikan akun yang mengirim spam | Halaman akun, bagian **Pembatasan** (superadmin): Menerima, Mengirim (Izinkan, Tangguhkan, Tahan), Login. Daftar akun menandainya dengan lencana dan tab **Terbatas**. Panduan: [AKUN-SPAM.md](AKUN-SPAM.md) |
| Periksa surel tertahan | Menu **Antrean tahan** (superadmin), lihat [ANTREAN-TAHAN.md](ANTREAN-TAHAN.md) |
| Buka webmail akun | Tombol **Cek Email** di halaman akun (membuka tab baru, alamat dari `ADMIN_WEBMAIL_URL`, bawaan `https://MAIL_HOSTNAME`) |
| Nonaktifkan atau hapus akun | Halaman akun (superadmin). Nonaktifkan menutup login tanpa menghapus surel; hapus tidak menghapus folder surel di disk |
| Alias | Menu **Alias** (superadmin). Sumber alias hanya boleh di domain `ALLOWED_DOMAIN` |
| Kelola admin panel | Menu **Kelola admin** (superadmin): tambah admin, ubah peran, reset kata sandi (tampil sekali), reset 2FA, cabut perangkat tepercaya, nonaktifkan atau aktifkan, dan hapus (ketik nama admin untuk konfirmasi). Rincian di bagian [Kelola admin panel](#kelola-admin-panel) |
| Log audit | Menu **Audit** (superadmin). Semua login (termasuk yang gagal dan penguncian), perubahan akun, dan reset tercatat di `data/admin/audit.log` (password dan token tidak pernah dicatat). Entri lebih tua dari `AUDIT_RETENTION_DAYS` (365 hari) dihapus otomatis |

Pemakaian penyimpanan dibaca dari `maildirsize` bila ada, dan bila tidak ada panel menelusuri folder surel akun. DMS 17 memakai Dovecot 2.4 dengan `quota_driver = count`, yang tidak membuat `maildirsize`, jadi pada DMS 17 yang dipakai adalah penelusuran folder (belum diuji pada server nyata).

### Kelola admin panel

Menu **Kelola admin** (hanya superadmin) menampilkan daftar admin dan tombol **Kelola** pada tiap baris. Isinya:

| Aksi | Efek |
|---|---|
| Ubah peran | Menukar peran superadmin dan helpdesk. Sesi admin itu dicabut |
| Reset kata sandi | Membuat kata sandi sementara acak yang **tampil sekali** di layar. Serahkan lewat jalur aman. Sesi admin itu dicabut |
| Reset 2FA | Membuang rahasia dan kode pemulihan lama. Admin mendaftar ulang dengan QR saat login berikutnya |
| Cabut perangkat tepercaya | Menghapus semua perangkat tepercaya admin itu |
| Nonaktifkan atau Aktifkan | Admin nonaktif tidak bisa masuk dan sesinya dicabut. Data tetap ada |
| Hapus admin | Menghapus admin permanen. Harus mengetik nama admin untuk konfirmasi |

Pengaman: superadmin tidak dapat menghapus, menurunkan peran, atau menonaktifkan dirinya sendiri, dan superadmin aktif terakhir tidak dapat dihapus, diturunkan, atau dinonaktifkan. Untuk akun sendiri pakai **Kata sandi saya** dan **Ganti 2FA saya**. Setiap aksi tercatat di audit.

### Mengubah kuota

- **Lewat panel:** halaman akun, bagian **Penyimpanan**, lalu simpan. Panel menulis `config/dms/dovecot-quotas.cf`.
- **Lewat CLI:** `docker exec mailserver setup quota set user@bengkayangkab.go.id 2G` (bagian 5). Panel dan CLI memakai berkas yang sama, jadi perubahan dari salah satunya terlihat di yang lain.

Bila berkas akun diubah bersamaan lewat CLI dan panel, perubahan terakhir yang menulis berkas yang menang. Hindari memakai keduanya pada saat yang sama.

### Bila panel tidak bisa dipakai

CLI di bagian 1 sampai 9 tetap bekerja karena panel hanya mengedit berkas yang sama dengan yang dibaca DMS. Tidak ada status yang tersimpan hanya di panel, kecuali akun admin panel dan log audit di `data/admin/`.
<!-- panel-admin:selesai -->

### Panel admin tidak bisa masuk: "Terjadi galat internal."

Lihat lognya dulu: `sudo docker compose logs --tail 100 admin`. Setiap galat dicatat dengan traceback. Penyebab yang paling sering adalah izin `data/admin` berubah (mis. `chown -R` atau `chmod -R` rekursif di `/opt/mail`), sehingga panel (UID 10001) tidak dapat membaca atau menulis `admins.json`. Saat start panel memeriksa hal ini dan, bila bermasalah, berhenti dengan pesan di log yang menyebut berkas dan perbaikannya:

```
sudo chown -R 10001:10001 data/admin
sudo docker compose restart admin
```

Admin lama yang masih membawa token pendaftaran dari versi sebelumnya tidak perlu apa-apa: login dengan password dan kolom 2FA kosong, lalu daftarkan 2FA.
