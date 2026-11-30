# Catatan perubahan

Format mengikuti [Keep a Changelog](https://keepachangelog.com/id-ID/1.1.0/) dan penomoran versi mengikuti [Semantic Versioning](https://semver.org/lang/id/).

## [1.1.3] - 2026-12-04

Backup dan restore yang lengkap sejak 1.1, ditambah panduan pindah server dan ganti IP publik. Pembaruan: `sudo git pull origin main` saja. Tidak ada kontainer yang perlu dibangun ulang, tidak ada perubahan `docker-compose.yml`, `config/`, atau panel.

### Diperbaiki

- **`scripts/backup.sh`** kini memasukkan `data/mailops` (catatan pekerjaan pembersihan dan masa tenggangnya), `data/pensiun`, dan `data/archive` (arsip kotak surel akun terhapus), yang sebelumnya tidak ikut backup. `data/archive` dapat dilewati dengan `BACKUP_INCLUDE_ARCHIVE=0` di `.env` (bawaan `1`). `data/certs`, `data/usage`, `data/mail-logs`, dan `data/holdq` sengaja tidak ikut karena dibuat ulang atau sementara. Antrean Postfix (termasuk antrean tahan) dan state Rspamd sudah ada di `data/mail-state`.
- Arsip memuat `BACKUP-INFO.txt` (versi, commit git, waktu, host) sebagai entri pertama.
- **`scripts/restore.sh`** kini memanggil `scripts/fix-permissions.sh` setelah ekstraksi (semua pemilik folder benar, folder yang belum ada dibuat), sehingga bekerja di server baru yang repo-nya baru di-clone dan `data/` belum ada. Ia juga mencetak isi `BACKUP-INFO.txt` dan memperingatkan bila versi backup berbeda dengan `VERSION` repo, menjalankan `scripts/sync-certs.sh` agar `data/certs` terisi sebelum mailserver start (tanpa sertifikat, hanya Caddy, Roundcube, dan panel yang dijalankan), serta kini wajib dijalankan sebagai root. Pemeriksaan jalur dan tautan berbahaya dan konfirmasi `YA` tidak berubah.

### Ditambahkan

- [docs/PINDAH-SERVER.md](docs/PINDAH-SERVER.md) ditulis ulang: isi backup per folder, ukuran, jadwal, restore bertahap (checkout versi yang sama dengan backup, lalu upgrade), pindah ke server baru dari nol, pindah CT dengan vzdump atau PBS, rollback, dan pemecahan masalah. Tautan lama ke berkas ini tetap berlaku.
- [docs/GANTI-IP-PUBLIK.md](docs/GANTI-IP-PUBLIK.md): panduan mengganti IP publik tanpa memindahkan server (TTL, PTR, blocklist, port forwarding, DNS dan SPF, `ADMIN_ALLOW`, verifikasi, pemanasan reputasi, pemecahan masalah).
- Uji baru `scripts/tests/test-backup.sh`. `scripts/tests/test-restore.sh` diperluas (server baru tanpa `data/`, versi, `fix-permissions.sh`, sertifikat, penolakan non-root).

## [1.1.2] - 2026-12-03

Pencarian di halaman Pensiun dan Arsip & pembersihan. Pembaruan: `docker compose up -d --build admin` saja. Caddyfile, mailserver, dan mount tidak berubah (filter log `q` yang sudah ada mencakup halaman baru).

### Ditambahkan

- **Pensiun**: kolom cari (parameter `q`, maksimal 64 karakter, tanpa membedakan huruf besar kecil) untuk email, nama pegawai, kategori jabatan, dan NIP (NIP hanya dicocokkan untuk superadmin, helpdesk tidak bisa menebak NIP lewat pencarian). Kueri terbawa saat pindah tab dan halaman, jumlah per tab mengikuti kueri, ada tautan Reset dan pesan "Tidak ada hasil untuk ...". Daftar tetap 50 baris per halaman dengan urutan tanggal pensiun.
- **Arsip & pembersihan**: satu kolom cari untuk tabel pembersihan (email, label status) dan daftar arsip (nama berkas, email, tanggal), ditambah pilihan status pekerjaan (semua, menunggu, mengarsipkan, gagal, dibatalkan, dipulihkan, dibersihkan) dan halaman bernomor (25 baris) terpisah untuk pekerjaan dan arsip.

## [1.1.1] - 2026-12-02

Tombol **Pulihkan akun**. Pembaruan: `docker compose up -d --build admin` saja. Mailserver dan mount tidak berubah.

### Ditambahkan

- Tombol **Pulihkan akun** (superadmin) di halaman Arsip & pembersihan untuk pekerjaan berstatus menunggu, mengarsipkan, gagal, atau dibatalkan. Membuat ulang akun dengan alamat yang sama (kata sandi baru atau acak sekali tampil, kuota dari cuplikan), membatalkan pembersihan, dan mengembalikan data pegawai, kuota, serta pembatasan. Ditolak bila alamat sudah ada atau data sudah dibersihkan. Audit `pulihkan_akun` tanpa NIP.
- Cuplikan akun saat dihapus di `data/admin/deleted-accounts.json` (0600, tulis atomik di bawah flock), dibuang otomatis setelah pekerjaan `purged` atau `recreated`. Akun yang dihapus di 1.1.0 tidak punya cuplikan dan dipulihkan tanpa data pegawai.

## [1.1.0] - 2026-12-01

Data pegawai dan pensiun, filter akun Tidak aktif, arsip opsional, dan pembersihan nyata kotak surel akun yang dihapus. Dokumentasi lengkap, sumber BUP, dan hal yang belum terverifikasi: [docs/PENSIUN-DAN-ARSIP.md](docs/PENSIUN-DAN-ARSIP.md). Petunjuk pembaruan dari 1.0.0: [migrasi ke 1.1.0](docs/PANDUAN-DEPLOY.md#migrasi-ke-110).

### Ditambahkan

- Data pegawai per akun di panel (nama, NIP, tanggal lahir, jenis PNS/PPPK/Non-ASN, kategori jabatan, BUP manual, akhir kontrak) di `data/admin/employees.json` (0600). NIP dan tanggal lahir disamarkan untuk helpdesk dan tidak masuk audit, log, atau mailserver. Caddy menaikkan batas unggahan ke 600 KB hanya untuk `/pensiun/import` dan tidak mencatat kueri `q` serta Referer di log akses admin. `status.tsv` kini 0600. Pekerjaan `archived` dinilai ulang bila pembersihan dinyalakan kemudian. Pekerja pembersihan memuat ulang catatan di bawah kunci, mengganti nama ke `.purge-*` sebelum menghapus, dan menolak daftar akun kosong. Catatan: tanggal pensiun turunan (tampil bagi helpdesk, di `status.tsv` 0600 dan ringkasan bulanan) mengungkap bulan dan tahun lahir.
- Status pensiun berdasarkan BUP sesuai jabatan, kontrak segera atau berakhir, dan data belum diisi. Hanya penanda, akun tidak ditangguhkan. Daftar kategori bawaan `admin/app/bup-kategori.json` dengan sumber (UU 20/2023, PP 11/2017, PP 17/2020, UU 14/2005), dapat diganti lewat `data/admin/bup-kategori.json`. Yang belum terverifikasi ditandai (hakim, jaksa, guru, profesor 70, konvensi TMT tanggal 1 bulan berikutnya, pegawai lahir tanggal 1, kasus peralihan Pasal 355).
- Halaman **Pensiun**, lencana dan filter di daftar akun, pencarian nama pegawai dan NIP (superadmin), urutan menurut tanggal pensiun.
- Impor CSV data pegawai dengan pratinjau dan penerapan (panel `/pensiun/import`, atau `python -m app.cli import-employees`), contoh [docs/contoh-data-pegawai.csv](docs/contoh-data-pegawai.csv).
- Ringkasan pensiun bulanan ke `ADMIN_EMAIL` (`config/dms/pensiun-digest.sh`), paling banyak satu per bulan.
- Filter akun **Tidak aktif** berdasarkan login terakhir dan `INACTIVE_DAYS`.
- Arsip opsional kotak surel saat menghapus akun (`data/archive`, dienkripsi `age` atau `gpg` bila penerima backup diisi), halaman **Arsip & pembersihan**, dan `scripts/archive-seal.sh` untuk mengenkripsi arsip polos.
- Pekerja `config/dms/mailops-worker.sh` (arsip dan pembersihan) dan `config/dms/lastlogin-report.sh` (login terakhir) di mailserver.
- Variabel `.env` baru, semuanya opsional: `PENSIUN_WARN_MONTHS=3`, `PENSIUN_CONTRACT_WARN_DAYS=60`, `PENSIUN_CONVENTION=akhir_bulan`, `PENSIUN_DIGEST_ENABLED=1`, `PENSIUN_DIGEST_DAY=1`, `INACTIVE_DAYS=180`, `LASTLOGIN_COLLECT=1`, `MAILBOX_PURGE_ENABLED=1`, `MAILBOX_PURGE_GRACE_DAYS=30`, `ARCHIVE_ENCRYPTION=auto`.
- [docs/PENSIUN-DAN-ARSIP.md](docs/PENSIUN-DAN-ARSIP.md).

### Diubah

- **Perilaku hapus akun.** Menghapus akun lewat panel kini menjadwalkan penghapusan data kotak surelnya setelah `MAILBOX_PURGE_GRACE_DAYS` hari (bawaan 30), dapat dibatalkan, dan membuat ulang akun memasang kembali kotak surelnya selama belum dibersihkan. `MAILBOX_PURGE_ENABLED=0` mengembalikan perilaku 1.0. Akun yang dihapus di 1.0.0 meninggalkan data yatim yang tidak dibersihkan otomatis.
- Mount baru: mailserver `./data/mailops`, `./data/archive`, `./data/pensiun` (ro). Admin `./data/mailops/req`, `./data/mailops/out` (ro), `./data/pensiun`. `scripts/fix-permissions.sh` dan `scripts/setup.sh` membuat folder itu. Mailserver wajib dibuat ulang: `docker compose up -d --force-recreate mailserver`. Tanpa itu pembersihan, pengumpul login terakhir, dan ringkasan bulanan tidak berjalan.
- Variabel lingkungan mailserver `ADMIN_HOSTNAME` ditambahkan (tautan di ringkasan bulanan).

### Diperbaiki

- Kolom Login terakhir selalu "-": Dovecot 2.4 menulis `Logged in:` (bukan `Login:`) dan `mail.log` tidak terbaca panel. Pengumpul di mailserver kini merangkum login ke `data/usage/last-login.tsv` secara bertahap dan tahan logrotate.

### Catatan

- Semua diuji dengan tes unit, tes skrip dengan direktori dan perintah palsu, dan render Chromium headless. **Belum pernah dijalankan dengan Docker, DMS, Dovecot 2.4, `age`, atau `gpg` sungguhan.**
- BUP bawaan hanya untuk kategori yang terverifikasi dari teks peraturan. Tanggal pensiun di panel adalah pengingat, bukan penetapan resmi.

## [1.0.0] - 2026-11-30

Versi stabil pertama. Tidak ada pembaruan aplikasi yang direncanakan dalam waktu dekat, jadi rilis ini difokuskan pada keandalan, keamanan, dan dokumentasi. Petunjuk pembaruan dari versi sebelumnya: [migrasi ke 1.0.0](docs/PANDUAN-DEPLOY.md#migrasi-ke-100).

### Ditambahkan

- Kelola admin di panel: ubah peran, reset kata sandi (tampil sekali), reset 2FA, cabut perangkat tepercaya, nonaktifkan atau aktifkan, dan hapus dengan konfirmasi mengetik nama admin. Sebelumnya daftar admin tidak dapat diubah atau dihapus.
- Pengaman admin: tidak dapat menghapus, menurunkan, atau menonaktifkan diri sendiri, dan superadmin aktif terakhir dilindungi.
- Sinkronisasi sertifikat otomatis (`config/dms/cert-sync.sh`, tiap 10 menit dari loop `user-patches.sh` di mailserver). Cron untuk `scripts/sync-certs.sh` tidak diperlukan lagi.
- Peringatan otomatis ke `ADMIN_EMAIL` (`config/dms/stack-alerts.sh`, tiap 15 menit): disk hampir penuh, sertifikat hampir habis, dan backup basi, dengan surel pemulihan. Variabel `.env` baru, semuanya opsional: `ALERTS_ENABLED=1`, `ALERT_DISK_PERCENT=85`, `ALERT_CERT_DAYS=14`, `ALERT_BACKUP_MAX_HOURS=48` (0 mematikan), `ALERT_REPEAT_HOURS=24`.
- Berkas `VERSION` (1.0.0) dipasang ke kontainer admin dan tampil di footer panel.
- [docs/AUDIT-1.0.md](docs/AUDIT-1.0.md): hasil audit keamanan dan keandalan rilis.
- [docs/PEMELIHARAAN-JANGKA-PANJANG.md](docs/PEMELIHARAAN-JANGKA-PANJANG.md): unattended-upgrades, pembaruan image, checklist bulanan dan kuartalan, kedaluwarsa sertifikat, peringatan disk, uji pemulihan backup.
- README sebagai pintu masuk tunggal dengan bagian Versi stabil 1.0 dan checklist operasional.

### Diubah

- Mount kontainer mailserver: `./data/caddy:/caddy-data:ro` dan `./backups:/backups:ro` baru, `./data/certs:/certs` kini dapat ditulis. Mailserver dan admin harus dibuat ulang dengan `docker compose up -d --force-recreate mailserver admin`.
- Skrip baru di `config/dms` dipasang read-only di kontainer admin, dan uji `test_compose.py` mewajibkan hal itu untuk setiap skrip di folder tersebut.
- `sync-certs.sh` menulis lewat berkas sementara lalu rename, jadi Postfix dan Dovecot tidak membaca berkas setengah jadi.
- Tampilan panel admin dan webmail lebih rapi di layar sempit: tabel menjadi kartu di ponsel, laci menu, judul merek, dan entri audit ringkas. Pemberitahuan status webmail tidak lagi menutupi tombol Keluar di tablet.
- Warna baris terpilih di Pengaturan dan Kontak Roundcube memakai hijau lambang.
- Dokumentasi diselaraskan dengan kode: produksi memakai LXC unprivileged, server 4 GB, kuota bawaan 50 MB, pendaftaran 2FA tanpa token, dan sinkron sertifikat tanpa cron.

### Diperbaiki

- Kegagalan menulis `audit.log` (disk penuh atau izin) tidak lagi membuat aksi berakhir galat 500. Entri dialihkan ke stderr.
- Jumlah sambungan serentak panel dibatasi (40) agar sambungan lambat tidak menghabiskan utas.
- Validasi bentuk hash pada penulisan berkas akun DMS.
- `add-accounts-from-csv.sh` memakai kunci berkas yang sama dengan panel, sehingga penulisan bersamaan tidak saling menimpa.
- `restore.sh` menolak arsip berisi tautan mutlak atau `..`, dan membaca `ADMIN_UID` dari `.env` hasil pemulihan.

### Keamanan

- Lihat tabel temuan dan hasil pemeriksaan di [docs/AUDIT-1.0.md](docs/AUDIT-1.0.md).

### Diketahui dan belum dilakukan

- Backup terjadwal tetap memerlukan timer atau cron di host ([panduan](docs/PANDUAN-DEPLOY.md#13-backup-terjadwal)). Stack hanya memperingatkan bila backup basi.
- DNS masih di cPanel, MX belum dipindah, dan PTR sedang diminta. Pengalihan mengikuti [docs/MIGRASI-CUTOVER.md](docs/MIGRASI-CUTOVER.md).
- Beberapa jalur tidak teruji tanpa server hidup (Let's Encrypt asli, fail2ban di LXC, tampilan Roundcube sungguhan). Daftarnya ada di [docs/UJI-SETELAH-CUTOVER.md](docs/UJI-SETELAH-CUTOVER.md) dan [docs/AUDIT-1.0.md](docs/AUDIT-1.0.md).

## [Sebelum 1.0.0]

Riwayat sebelum 1.0.0 ada di riwayat git. Fitur utamanya: stack docker-mailserver, Roundcube, dan Caddy; panel admin akun dengan 2FA; pembatasan dan penangguhan otomatis akun; antrean tahan; kuota bawaan 50 MB dengan indikator di webmail; skrip migrasi imapsync, backup terenkripsi, dan restore.
