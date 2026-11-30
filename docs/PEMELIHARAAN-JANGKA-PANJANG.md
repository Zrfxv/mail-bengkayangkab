# Pemeliharaan jangka panjang

Panduan ini untuk operator yang menjaga server tetap sehat tanpa pembaruan aplikasi rutin. Versi stabil 1.0.0 dirancang agar berjalan lama dengan perawatan kecil: sertifikat tersinkron otomatis, dan peringatan disk, sertifikat, dan backup dikirim ke `ADMIN_EMAIL`. Yang tetap harus dilakukan manusia: pembaruan OS, pembaruan image Docker, backup terjadwal di host, dan uji pemulihan.

Semua perintah dijalankan dari `/opt/mail` di container produksi (CT 104, Ubuntu 26.04, unprivileged) kecuali disebut lain.

## 1. Pembaruan keamanan otomatis Ubuntu (unattended-upgrades)

Paket keamanan Ubuntu dipasang otomatis supaya celah di OpenSSH, OpenSSL, libc, dan lainnya tidak menunggu operator.

```bash
sudo apt update
sudo apt install -y unattended-upgrades
sudo dpkg-reconfigure -plow unattended-upgrades     # pilih Yes
```

Periksa bahwa berkas pemicu ada dan isinya benar:

```bash
cat /etc/apt/apt.conf.d/20auto-upgrades
# APT::Periodic::Update-Package-Lists "1";
# APT::Periodic::Unattended-Upgrade "1";
```

Bila isinya berbeda, tulis ulang:

```bash
sudo tee /etc/apt/apt.conf.d/20auto-upgrades >/dev/null <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
```

Di `/etc/apt/apt.conf.d/50unattended-upgrades`, bawaan Ubuntu sudah memasang pembaruan dari `${distro_id}:${distro_codename}-security`. Tambahan yang disarankan:

```
Unattended-Upgrade::Mail "postmaster@bengkayangkab.go.id";
Unattended-Upgrade::MailReport "only-on-error";
Unattended-Upgrade::Remove-Unused-Kernel-Packages "true";
Unattended-Upgrade::Automatic-Reboot "false";
```

Catatan:

- `Automatic-Reboot "false"` dipertahankan: reboot otomatis memutus layanan surel tanpa pemberitahuan. Reboot dilakukan manual saat ada pembaruan yang menandai `/var/run/reboot-required` (lihat checklist bulanan).
- Di LXC, kernel milik host Proxmox. Pembaruan kernel dilakukan di host Proxmox, bukan di container.
- Surel laporan memakai `sendmail` di container. Bila tidak ada MTA lokal, kosongkan `Unattended-Upgrade::Mail` dan baca `/var/log/unattended-upgrades/unattended-upgrades.log`.
- Paket Docker Engine dari repositori resmi Docker bukan bagian dari pembaruan `-security` Ubuntu, jadi tidak ikut otomatis. Perbarui manual saat checklist kuartalan: `sudo apt update && sudo apt install --only-upgrade docker-ce docker-ce-cli containerd.io docker-compose-plugin`. Docker memulai ulang kontainer yang memakai `restart: unless-stopped` setelahnya.

Uji tanpa memasang apa pun:

```bash
sudo unattended-upgrades --dry-run --debug 2>&1 | tail -20
sudo systemctl status apt-daily-upgrade.timer --no-pager
```

## 2. Memperbarui image Docker

Image dipatok ke tag persis di `docker-compose.yml` (docker-mailserver 17.0.0, Roundcube 1.7.7-apache, Caddy 2.11.9-alpine), jadi `docker compose pull` tidak mengubah versi tanpa Anda mengubah tag. Image panel admin dibangun dari `admin/` di server. Image dasar `python:3.12-alpine3.23` di `admin/Dockerfile` ikut diperbarui lewat `--pull`.

Prosedur:

1. Baca catatan rilis: [Roundcube](https://github.com/roundcube/roundcubemail/releases), [docker-mailserver](https://github.com/docker-mailserver/docker-mailserver/releases), [Caddy](https://github.com/caddyserver/caddy/releases). Untuk docker-mailserver, baca bagian "Breaking" karena versi mayor dapat mengubah format konfigurasi Dovecot.
2. Buat backup dan pastikan berkasnya ada: `sudo scripts/backup.sh && ls -lh backups/ | tail -3`.
3. Ubah tag di `docker-compose.yml` (hanya naik patch atau minor dalam satu langkah, jangan loncat banyak versi mayor).
4. Terapkan:

   ```bash
   sudo docker compose config -q
   sudo docker compose pull mailserver roundcube caddy
   sudo docker compose build --pull admin
   sudo docker compose up -d
   sudo docker compose ps
   sudo docker compose logs --tail=100 mailserver roundcube caddy admin
   sudo scripts/healthcheck.sh
   ```

5. Kirim surel uji ke dan dari Gmail, login webmail, dan buka panel admin.
6. Bila gagal, kembalikan tag lama di `docker-compose.yml`, jalankan `sudo docker compose up -d`, dan bila data rusak ikuti [PINDAH-SERVER.md](PINDAH-SERVER.md) untuk restore.

### Mengunci digest (opsional)

Tag seperti `caddy:2.11.9-alpine` dapat dipindahkan penerbitnya. Untuk pembaruan yang benar-benar dapat diulang, kunci ke digest:

```bash
sudo docker image inspect --format '{{index .RepoDigests 0}}' caddy:2.11.9-alpine
# caddy@sha256:...
```

Tulis di compose sebagai `image: caddy:2.11.9-alpine@sha256:<digest>`. Docker memverifikasi digest dan mengabaikan tag bila keduanya ada. Konsekuensinya: image tidak akan berubah sendiri, termasuk tambalan keamanan pada tag yang sama, jadi Anda wajib memperbarui digest saat checklist bulanan. Hanya kunci digest bila Anda sanggup melakukannya rutin. Untuk server yang jarang disentuh, tag persis (kondisi sekarang) sudah cukup.

### Membersihkan image lama

```bash
sudo docker image prune -f             # image tanpa tag
sudo docker system df                   # lihat pemakaian
```

Jangan menjalankan `docker system prune -a --volumes`: perintah itu dapat menghapus volume bernama.

## 3. Checklist bulanan

| Periksa | Perintah atau cara | Tindakan bila gagal |
|---|---|---|
| Semua kontainer sehat | `sudo docker compose ps` dan `sudo scripts/healthcheck.sh` | Baca `sudo docker compose logs --tail=100 <layanan>` |
| Disk | `df -h /` dan `sudo du -xsh data/* backups` | Lihat [bagian 5](#5-peringatan-disk) |
| Sertifikat | `echo \| openssl s_client -connect mail.bengkayangkab.go.id:465 -servername mail.bengkayangkab.go.id 2>/dev/null \| openssl x509 -noout -issuer -enddate` | Lihat [bagian 4](#4-kedaluwarsa-sertifikat) |
| Backup terbaru ada dan tidak kosong | `ls -lh backups/ \| tail -5` | Periksa timer atau cron backup ([bagian 6](#6-verifikasi-backup-dan-uji-pemulihan)) |
| Backup tersalin ke luar server | Cek tujuan `rsync` atau penyimpanan lain | Perbaiki penyalinan |
| Pembaruan OS terpasang | `sudo tail -20 /var/log/unattended-upgrades/unattended-upgrades.log` | Perbaiki konfigurasi ([bagian 1](#1-pembaruan-keamanan-otomatis-ubuntu-unattended-upgrades)) |
| Perlu reboot | `ls /var/run/reboot-required` | Jadwalkan reboot di luar jam sibuk (`sudo reboot`), lalu `sudo docker compose ps` |
| Rilis keamanan Roundcube dan docker-mailserver | Halaman rilis ([bagian 2](#2-memperbarui-image-docker)) | Perbarui dalam hitungan hari bila ada CVE |
| Antrean surel | `sudo docker compose exec mailserver postqueue -p \| tail -3` | Antrean besar berarti ada masalah pengiriman atau akun diretas ([AKUN-SPAM.md](AKUN-SPAM.md)) |
| Akun tertahan atau ditangguhkan | Panel: menu **Antrean tahan** dan tab **Terbatas** di **Akun** | [ANTREAN-TAHAN.md](ANTREAN-TAHAN.md) |
| Log audit panel | Menu **Audit**: cari login gagal berulang | Tinjau IP, aktifkan `ADMIN_ALLOW` bila perlu ([KEAMANAN.md](KEAMANAN.md)) |
| Daftar admin panel | Menu **Kelola admin** | Nonaktifkan atau hapus admin yang sudah tidak bertugas |
| Blacklist dan reputasi | [MXToolbox Blacklist](https://mxtoolbox.com/blacklists.aspx) untuk `36.67.17.107` | Ajukan delisting, cek akun pengirim spam |

## 4. Kedaluwarsa sertifikat

Sertifikat Let's Encrypt berlaku 90 hari. Caddy memperbarui sekitar 30 hari sebelum habis, dan `config/dms/cert-sync.sh` di dalam mailserver menyalinnya ke `/certs` tiap 10 menit, lalu memuat ulang Postfix dan Dovecot. Tidak ada cron di host.

Bila `stack-alerts.sh` mengirim peringatan sertifikat (sisa kurang dari `ALERT_CERT_DAYS`, bawaan 14 hari):

```bash
sudo docker compose logs --tail=100 caddy | grep -i -E 'certificate|acme|error'
sudo docker compose logs --tail=50 mailserver | grep -i cert-sync
sudo scripts/sync-certs.sh                     # sinkronisasi manual
echo | openssl s_client -connect mail.bengkayangkab.go.id:465 -servername mail.bengkayangkab.go.id 2>/dev/null | openssl x509 -noout -issuer -enddate
```

Penyebab umum: DNS `mail` tidak lagi mengarah ke server ini, port 80 atau 443 tertutup dari internet (Let's Encrypt memakai HTTP-01), `CADDY_TLS` masih `internal`, atau mailserver belum dibuat ulang setelah pembaruan sehingga mount `/caddy-data` dan `/certs` belum ada (`sudo docker compose up -d --force-recreate mailserver`). Sertifikat self-signed tidak pernah disalin saat `CADDY_TLS` bukan `internal`.

## 5. Peringatan disk

`stack-alerts.sh` mengirim surel bila disk data surel terpakai `ALERT_DISK_PERCENT` persen (bawaan 85) atau lebih. Tindakan:

```bash
df -h /
sudo du -xh --max-depth=1 /opt/mail | sort -h | tail
sudo docker system df
```

Urutan pembersihan yang aman:

1. Hapus backup lama yang sudah tersalin ke luar server: `sudo ls -lh backups/`. Turunkan `BACKUP_RETENTION_DAYS` di `.env` bila perlu.
2. `sudo docker image prune -f` untuk image lama.
3. Log Docker sudah dibatasi (json-file dengan rotasi). Periksa log lain: `sudo journalctl --disk-usage` dan `sudo journalctl --vacuum-size=200M`.
4. Surel besar: panel menunjukkan akun yang memakai 80 persen kuota atau lebih (menu **Ringkasan**). Minta pengguna mengosongkan Sampah dan Spam, atau naikkan kuota.
5. Bila tetap penuh, perbesar disk container di Proxmox (Resources > Resize disk), lalu jalankan `sudo resize2fs` bila perlu. Jangan membiarkan disk 100 persen: Dovecot dan Postfix menolak surel masuk dan basis data dapat rusak.

Setelah kembali di bawah batas, mailserver mengirim surel pemulihan.

### 5a. Pertumbuhan data arsip

Sejak 1.1.0 arsip kotak surel akun yang dihapus (bila diminta saat menghapus) menumpuk di `data/archive`. Tidak ada penghapusan otomatis arsip: stack tidak pernah menghapus berkas di sana, dan panel tidak dapat mengaksesnya. Peringatan disk `ALERT_DISK_PERCENT` mencakup disk yang memuat `data/mail-data` dan juga `data/archive` bila berada di disk yang sama, tetapi folder `data/archive` perlu dipantau sendiri:

```bash
sudo du -sh data/archive
sudo ls -lh data/archive
```

Saran retensi: tetapkan masa simpan arsip (mis. 1 sampai 5 tahun sesuai kebijakan kearsipan instansi), salin arsip ke penyimpanan luar server, lalu hapus yang sudah lewat dengan `sudo rm` secara manual. Arsip polos (`plain`) sebaiknya dienkripsi dengan `sudo scripts/archive-seal.sh`. Masukkan `data/archive` ke rencana backup bila arsip perlu bertahan lebih lama daripada server, dan perlakukan sebagai data pribadi. Data surel akun yang dihapus kini dibersihkan otomatis setelah masa tenggang, jadi `data/mail-data` tidak lagi menyimpan data akun terhapus kecuali `MAILBOX_PURGE_ENABLED=0`. Lihat [PENSIUN-DAN-ARSIP.md](PENSIUN-DAN-ARSIP.md#9-menghapus-akun-arsip-masa-tenggang-pembersihan).

## 6. Verifikasi backup dan uji pemulihan

Backup yang belum pernah dipulihkan belum dapat dipercaya. Backup terenkripsi dengan kunci publik, kunci privat disimpan offline ([PINDAH-SERVER.md](PINDAH-SERVER.md)).

Backup dibuat oleh `scripts/backup.sh`, yang dijadwalkan lewat cron atau systemd timer di host ([PANDUAN-DEPLOY.md bagian 13](PANDUAN-DEPLOY.md#13-backup-terjadwal)). Stack tidak menjadwalkan backup sendiri, hanya memperingatkan bila backup terbaru lebih tua dari `ALERT_BACKUP_MAX_HOURS` (bawaan 48 jam). Cek jadwalnya:

```bash
systemctl list-timers mail-backup.timer      # bila memakai timer
cat /etc/cron.d/mail-backup                  # bila memakai cron
```

### Pemeriksaan ringan (bulanan, di komputer admin)

Salin satu arsip terbaru dan kunci privat ke komputer admin, lalu pastikan arsip dapat didekripsi dan isinya lengkap:

```bash
age -d -i kunci-backup.txt mail-AAAAMMDD-JJMMSS.tar.gz.age | tar tzf - | head -30
```

Daftar harus memuat `.env`, `config/`, `data/mail-data`, dan `data/admin`. Pesan galat dari age berarti kunci tidak cocok atau arsip rusak. Bandingkan ukuran dengan arsip bulan lalu: penurunan tajam menandakan masalah.

### Uji pemulihan penuh (kuartalan, di server uji)

1. Buat container atau VM uji dengan Docker (jangan di server produksi).
2. `git clone` repo ke `/opt/mail`, salin arsip dan kunci privat ke server uji.
3. `sudo RESTORE_AGE_IDENTITY=/jalur/kunci-backup.txt scripts/restore.sh backups/mail-XXXX.tar.gz.age`.
4. `sudo scripts/healthcheck.sh`, login webmail dengan satu akun uji, dan pastikan surel lama terbaca.
5. Hapus server uji. Jangan menyalakan server uji dengan DNS produksi: ia akan mengirim surel atas nama domain.
6. Catat tanggal dan hasil uji.

## 7. Bila peringatan ADMIN_EMAIL datang

Peringatan berjudul disk, sertifikat, atau backup, dikirim ke `ADMIN_EMAIL` (bawaan `postmaster@bengkayangkab.go.id`). Alamat itu harus kotak surel yang benar-benar dibaca. Satu jenis peringatan diulang tiap `ALERT_REPEAT_HOURS` (24 jam) sampai masalah hilang, lalu satu surel pemulihan dikirim.

| Peringatan | Langkah pertama | Bagian |
|---|---|---|
| Disk hampir penuh | `df -h /`, cari folder terbesar, bersihkan | [5](#5-peringatan-disk) |
| Sertifikat hampir habis atau sudah lewat | Periksa log Caddy dan `cert-sync`, jalankan `scripts/sync-certs.sh` | [4](#4-kedaluwarsa-sertifikat) |
| Backup basi | Periksa timer atau cron backup, jalankan `sudo scripts/backup.sh` dan baca galatnya (kunci age, disk penuh) | [6](#6-verifikasi-backup-dan-uji-pemulihan) |

Jangan mengabaikan peringatan karena "nanti saja": ketiganya berujung layanan mati atau data hilang. Bila surel peringatan tidak pernah datang padahal masalah ada, periksa `ALERTS_ENABLED`, validitas `ADMIN_EMAIL`, dan `sudo docker compose logs mailserver | grep stack-alerts`. Peringatan hanya terkirim bila mailserver sendiri hidup. Bila server mati total, tidak ada surel, jadi tambahkan pemantauan dari luar (misalnya layanan uptime gratis yang memeriksa `https://mail.bengkayangkab.go.id`).

## 8. Checklist kuartalan

- Uji pemulihan penuh di server uji ([bagian 6](#6-verifikasi-backup-dan-uji-pemulihan)).
- Perbarui Docker Engine (`apt install --only-upgrade ...`, [bagian 1](#1-pembaruan-keamanan-otomatis-ubuntu-unattended-upgrades)) dan periksa pembaruan host Proxmox (kernel, `lxc-pve`).
- Tinjau versi image terhadap rilis terbaru ([bagian 2](#2-memperbarui-image-docker)) dan perbarui bila ada perbaikan keamanan.
- Putar kata sandi superadmin panel dan tinjau semua admin di **Kelola admin**.
- Tinjau `ADMIN_ALLOW` (IP kantor atau VPN) dan `ADMIN_BASIC_HASH`.
- Tinjau laporan DMARC dan TLS-RPT ([DNS-DAN-KEAMANAN.md](DNS-DAN-KEAMANAN.md)). Bila bersih beberapa bulan, ketatkan SPF, DMARC, dan MTA-STS.
- Pastikan salinan kunci privat backup masih ada di dua tempat terpisah dan dapat dibuka.
- Periksa PTR (reverse DNS) `36.67.17.107` dan SPF masih sesuai IP publik.
- Jalankan [UJI-SETELAH-CUTOVER.md](UJI-SETELAH-CUTOVER.md) bagian TLS, open relay, dan pengiriman ke Gmail.
- Periksa masa dukungan: Ubuntu 26.04, Python 3.12 pada image admin, dan PHP pada image Roundcube.

## 9. Bila ada yang tidak bisa dilakukan lagi oleh pengembang

Dokumentasi lengkap ada di [README.md](../README.md). Operator hanya memerlukan akses SSH ke `/opt/mail`, kunci privat backup, dan akses DNS. Panel admin dapat dipakai tanpa pengembang. Bila panel tidak bisa dibuka, CLI di [MENGELOLA-AKUN.md](MENGELOLA-AKUN.md) tetap berfungsi karena panel hanya mengedit berkas yang dibaca docker-mailserver.
