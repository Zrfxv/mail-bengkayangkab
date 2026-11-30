# Catatan perubahan

Format mengikuti [Keep a Changelog](https://keepachangelog.com/id-ID/1.1.0/) dan penomoran versi mengikuti [Semantic Versioning](https://semver.org/lang/id/).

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
