# Pindah server, backup, dan restore

Panduan ini untuk tiga keperluan: membuat backup dan memulihkannya, memindahkan seluruh stack ke server baru yang masih bersih, dan memindahkan CT Proxmox utuh ke host Proxmox lain. Bila server tetap sama dan hanya IP publik yang berganti, baca [GANTI-IP-PUBLIK.md](GANTI-IP-PUBLIK.md).

Semua perintah dijalankan dari `/opt/mail` dengan `sudo`, kecuali disebut lain. Tag `# [server lama]`, `# [server baru]`, `# [komputer admin]`, dan `# [Proxmox]` di awal blok menunjukkan tempat perintah dijalankan.

## Daftar isi

1. [Backup: apa yang disimpan](#1-backup-apa-yang-disimpan)
2. [Menyiapkan kunci enkripsi (sekali saja)](#2-menyiapkan-kunci-enkripsi-sekali-saja)
3. [Jadwal backup dan peringatan backup basi](#3-jadwal-backup-dan-peringatan-backup-basi)
4. [Restore di server yang sama atau server bersih](#4-restore-di-server-yang-sama-atau-server-bersih)
5. [Memilih cara pindah](#5-memilih-cara-pindah)
6. [Pindah ke server baru dengan backup dan restore](#6-pindah-ke-server-baru-dengan-backup-dan-restore)
7. [Pindah dengan backup CT Proxmox (vzdump atau PBS)](#7-pindah-dengan-backup-ct-proxmox-vzdump-atau-pbs)
8. [Rollback](#8-rollback)
9. [Pemecahan masalah](#9-pemecahan-masalah)

## 1. Backup: apa yang disimpan

```bash
# [server lama]
cd /opt/mail
sudo scripts/backup.sh
ls -lh backups/
```

Hasilnya `backups/mail-AAAAMMDD-JJMMSS.tar.gz.age` (atau `.gpg`), berizin 600, terenkripsi dengan kunci publik. Layanan tidak dihentikan. Arsip lama dihapus setelah `BACKUP_RETENTION_DAYS` hari (bawaan 14). Backup ditolak bila `BACKUP_AGE_RECIPIENT` dan `BACKUP_GPG_RECIPIENT` kosong di `.env`.

### Isi arsip

| Folder | Ikut backup | Alasan |
|---|---|---|
| `.env` | ya | Semua pengaturan dan rahasia, termasuk `ROUNDCUBE_DES_KEY` |
| `config/` | ya | Akun (`config/dms/postfix-accounts.cf`), alias, kuota, pembatasan kirim, kunci DKIM (`config/dms/rspamd/dkim/`), Caddyfile, kebijakan MTA-STS |
| `data/mail-data` | ya | Seluruh surel |
| `data/mail-state` | ya | Antrean Postfix termasuk antrean tahan (`spool/postfix` dipetakan ke `mail-state/spool-postfix` karena `ONE_DIR=1`), state Rspamd (Bayes, history), ClamAV, fail2ban, Dovecot |
| `data/roundcube` | ya | Database Roundcube (kontak, preferensi, identitas) |
| `data/caddy` | ya | Akun ACME dan sertifikat Let's Encrypt. Dengan ini sertifikat tetap berlaku di server baru |
| `data/admin` | ya | Admin panel, 2FA, audit. Folder ini baru ada setelah panel dipasang |
| `data/mailops` | ya | Catatan pekerjaan pembersihan kotak surel dan masa tenggangnya (`state/`). Bila hilang, jadwal penghapusan akun terhapus ikut hilang |
| `data/pensiun` | ya | Data pegawai dan status pensiun dari panel |
| `data/archive` | ya, bisa dimatikan | Arsip kotak surel akun yang dihapus (dibuat sebelum data dibersihkan). Ini satu-satunya salinan setelah kotak surelnya dibersihkan, jadi penting. Ukurannya bisa besar |
| `data/certs` | tidak | Salinan sertifikat Caddy, dibuat ulang oleh `scripts/sync-certs.sh` (dipanggil `restore.sh`) dan `config/dms/cert-sync.sh` |
| `data/usage` | tidak | Laporan pemakaian dan login terakhir, dibuat ulang tiap 5 menit dari log. Setelah restore, "login terakhir" dikumpulkan lagi dari awal, dan penanda akun tidak aktif baru dinilai bila cakupan datanya sudah melewati `INACTIVE_DAYS` |
| `data/mail-logs` | tidak | Log, dapat besar dan tidak diperlukan untuk menjalankan layanan |
| `data/holdq` | tidak | `req/` adalah permintaan sementara dari panel. `out/` dan `status/` adalah laporan yang dibuat ulang. Surel yang ditahan sendiri ada di antrean Postfix di `data/mail-state`, bukan di sini |
| `BACKUP-INFO.txt` | ya (entri pertama) | Versi, commit git, waktu, nama host, dan apakah arsip ikut. Dicetak oleh `restore.sh`. Tidak diekstrak ke folder proyek |

Saran: simpan salinan hasil `sudo cat /opt/mail/.env` di pengelola kata sandi bila Anda ingin tetap bisa membaca rahasia tanpa membuka arsip. Itu tidak wajib, karena `.env` ada di arsip.

### Ukuran dan `BACKUP_INCLUDE_ARCHIVE`

Periksa dahulu ukuran data:

```bash
# [server lama]
cd /opt/mail
sudo du -sh data/mail-data data/mail-state data/archive data/roundcube data/caddy
df -h /opt/mail
```

- Arsip kotak surel di `data/archive` sudah terkompresi (`.tar.gz`) dan biasanya terenkripsi (`ARCHIVE_ENCRYPTION=auto`), sehingga tidak mengecil lagi saat masuk backup. Ukuran backup kira-kira ukuran `data/mail-data` terkompresi ditambah ukuran `data/archive` apa adanya.
- Backup ditulis di `backups/` pada disk yang sama. Pastikan ruang kosong minimal sebesar ukuran data yang diharapkan, dan ingat retensi menyimpan beberapa salinan sekaligus (`BACKUP_RETENTION_DAYS`).
- Bila arsip sangat besar, isi `BACKUP_INCLUDE_ARCHIVE=0` di `.env`. `backup.sh` lalu melewatkan `data/archive` dan mencetak peringatan. Konsekuensinya: arsip tidak ada di backup. Salin `data/archive` dengan cara lain, mis. `sudo rsync -a data/archive/ user@backup-host:/backup/mail-archive/`, dan restore tidak akan memulihkannya. Nilai selain `0` atau `1` ditolak.

### Konsistensi backup tanpa menghentikan layanan

`backup.sh` membaca data yang sedang dipakai. Surel (Maildir) dan database yang ditulis atomik aman, dan `tar` yang melihat berkas berubah saat dibaca tidak dianggap gagal. Antrean Postfix dan state Rspamd bisa berubah di tengah penyalinan, jadi untuk backup harian ini dapat diterima. Untuk backup terakhir sebelum pindah server, hentikan layanan dahulu (bagian 6, langkah 5).

## 2. Menyiapkan kunci enkripsi (sekali saja)

Backup dienkripsi dengan kunci publik. Server hanya menyimpan kunci publik, jadi pencuri yang menguasai server tidak dapat membuka backup lama. Kunci privat disimpan di luar server.

```bash
# [komputer admin] bukan server. Pasang age: sudo apt install age
age-keygen -o kunci-backup.txt
# Catat baris "Public key: age1..." lalu isi di .env server:
#   BACKUP_AGE_RECIPIENT=age1...
```

- Simpan `kunci-backup.txt` di tempat aman dan terpisah (pengelola kata sandi instansi, brankas fisik), minimal dua salinan. Jangan simpan di server atau di folder `backups/`. Tanpa kunci ini backup tidak dapat dipulihkan, termasuk saat server lama sudah mati.
- Alternatif gpg: impor kunci publik ke keyring root server, lalu isi `BACKUP_GPG_RECIPIENT` di `.env`.
- Server perlu paket `age` (`sudo apt install age`). Server baru juga perlu `age` untuk restore.
- `BACKUP_ALLOW_PLAIN=1` memaksa backup tanpa enkripsi dan tidak disarankan.

## 3. Jadwal backup dan peringatan backup basi

Pasang jadwal harian di host (cron atau systemd timer, pilih salah satu). Perintah lengkapnya ada di [PANDUAN-DEPLOY.md bagian 13](PANDUAN-DEPLOY.md#13-backup-terjadwal). Stack tidak membuat backup sendiri.

Mailserver memeriksa berkas `backups/mail-*.tar.gz*` terbaru (folder `backups` dipasang read-only ke kontainer). Bila yang terbaru lebih tua dari `ALERT_BACKUP_MAX_HOURS` (bawaan 48 jam) atau belum ada, surel peringatan dikirim ke `ADMIN_EMAIL`. Isi `ALERT_BACKUP_MAX_HOURS=0` hanya bila Anda sengaja mematikannya.

Periksa jadwal berjalan:

```bash
# [server lama atau baru]
ls -lt /opt/mail/backups | head -5          # backup terbaru harus berumur kurang dari sehari
systemctl list-timers mail-backup.timer     # bila memakai systemd timer
sudo tail -20 /var/log/mail-backup.log      # bila memakai cron seperti contoh
```

Salin backup ke luar server secara berkala, karena backup di disk yang sama tidak melindungi dari kerusakan disk atau thin pool:

```bash
# [server lama]
sudo rsync -a /opt/mail/backups/ user@backup-host:/backup/mail/
```

Uji restore pada server uji tiap kuartal ([PEMELIHARAAN-JANGKA-PANJANG.md](PEMELIHARAAN-JANGKA-PANJANG.md)). Backup yang belum pernah dipulihkan belum dapat dipercaya.

## 4. Restore di server yang sama atau server bersih

Urutan yang aman, terutama bila backup lebih lama daripada kode di server:

1. Lihat versi backup. Dari komputer yang memiliki kunci, atau di server:

   ```bash
   # [server]
   cd /opt/mail
   age -d -i /jalur/aman/kunci-backup.txt backups/mail-AAAAMMDD-JJMMSS.tar.gz.age | tar -xzO --occurrence BACKUP-INFO.txt
   ```

   Backup dibuat sebelum 1.1.3 tidak memuat berkas itu. Versinya dapat dilihat dari tanggal backup di [CHANGELOG.md](../CHANGELOG.md).
2. Checkout kode pada versi yang sama dengan backup. Backup memuat `config/` yang akan menimpa `config/` di repo. Bila repo lebih baru, berkas config baru (mis. `config/dms/*.sh`) tertimpa versi lama, dan aplikasi tidak serasi dengan konfigurasinya.

   ```bash
   sudo git fetch --tags origin
   sudo git checkout v1.1.2        # ganti dengan versi dari BACKUP-INFO.txt
   ```
3. Restore.
4. Setelah semuanya sehat, upgrade ke versi terbaru: `sudo git checkout main && sudo git pull origin main`, lalu ikuti [PANDUAN-DEPLOY.md bagian 18](PANDUAN-DEPLOY.md#18-memperbarui-deploy-yang-sudah-berjalan) (termasuk catatan migrasi versinya).

Perintah restore:

```bash
# [server]
cd /opt/mail
sudo env RESTORE_AGE_IDENTITY=/jalur/aman/kunci-backup.txt scripts/restore.sh backups/mail-AAAAMMDD-JJMMSS.tar.gz.age
sudo scripts/healthcheck.sh
sudo scripts/check-usage-report.sh
```

Yang dilakukan `restore.sh`, berurutan:

1. Wajib root. Memeriksa isi arsip dan menolak jalur mutlak, jalur dengan `..`, dan tautan berbahaya.
2. Mencetak isi `BACKUP-INFO.txt` dan memperingatkan bila versi backup berbeda dengan `VERSION` repo.
3. Meminta Anda mengetik `YA` (lewati dengan `FORCE=1`), lalu `docker compose down`.
4. Mengekstrak arsip ke `/opt/mail`. Folder `data/` yang belum ada dibuat. Berkas yang sudah ada ditimpa, berkas lain yang tidak ada di arsip dibiarkan. Untuk hasil yang bersih, pulihkan di server yang `data/`-nya kosong.
5. Menjalankan `scripts/fix-permissions.sh`, sehingga pemilik semua folder benar (panel, Roundcube, vmail, root) dan folder yang belum ada dibuat.
6. Menjalankan `scripts/sync-certs.sh` untuk mengisi `data/certs` dari `data/caddy`, lalu `docker compose up -d --build`. Bila sertifikat tidak ada di backup, hanya Roundcube, panel, dan Caddy yang dijalankan, mailserver menunggu sampai Caddy mendapat sertifikat (perintah lanjutan dicetak di layar).

Restore membaca arsip beberapa kali (daftar isi, daftar tautan, catatan versi, ekstraksi), jadi arsip besar butuh waktu lebih lama. Sediakan ruang kosong sebesar data yang dipulihkan.

Arsip `.tar.gz` tanpa enkripsi dan backup lama tanpa `data/mailops` tetap dapat dipulihkan.

## 5. Memilih cara pindah

| Keadaan | Cara |
|---|---|
| Pindah ke host Proxmox lain, CT tetap Ubuntu dan Docker yang sama | [Bagian 7](#7-pindah-dengan-backup-ct-proxmox-vzdump-atau-pbs): vzdump atau PBS. Paling sederhana, semuanya identik (OS, Docker, UFW, user, jadwal backup) |
| Server baru berbeda jenis (VM, bukan LXC, atau OS lain), atau OS lama ingin dibersihkan | [Bagian 6](#6-pindah-ke-server-baru-dengan-backup-dan-restore): backup dan restore |
| Ingin memperbarui OS (mis. Ubuntu baru) sekaligus pindah | Bagian 6 |
| Hanya IP publik yang berganti, server tetap | [GANTI-IP-PUBLIK.md](GANTI-IP-PUBLIK.md) |
| Hanya CT dipindah dalam jaringan yang sama dengan IP publik tetap | Bagian 7, lalu ubah port forwarding di router ke IP lokal CT baru. DNS tidak berubah |

## 6. Pindah ke server baru dengan backup dan restore

### 6.1 Gambaran dan waktu henti

- Surel baru tidak diterima selama server lama berhenti dan DNS belum menunjuk ke server baru. Pengirim lain (Gmail dan lainnya) menyimpan surel di antrean mereka dan mencoba lagi selama beberapa hari, jadi pemadaman singkat tidak menghilangkan surel masuk. Surel keluar dari klien gagal terkirim selama waktu itu.
- Perkiraan waktu henti: waktu backup akhir, penyalinan, dan restore, ditambah penyebaran DNS (singkat bila TTL 300). Untuk data puluhan GB rencanakan beberapa jam. Pilih malam atau akhir pekan.
- Lakukan geladi bersih dahulu (6.5) agar jam henti sebenarnya hanya untuk salinan terakhir dan pengalihan.

### 6.2 Daftar periksa sebelum mulai

- [ ] Versi: catat `cat /opt/mail/VERSION` dan `git -C /opt/mail rev-parse HEAD` di server lama. Sebaiknya server lama sudah di versi yang Anda inginkan dan sehat (`sudo scripts/healthcheck.sh`).
- [ ] Ukuran data: `sudo du -sh /opt/mail/data/*`. Disk server baru minimal ukuran data ditambah ukuran satu berkas backup ditambah 30%. Bila `data/archive` besar, hitung dua kali (di data dan di backup).
- [ ] Kunci privat age tersedia secara offline dan bisa dibaca (`age-keygen -y kunci-backup.txt` menampilkan kunci publik yang cocok dengan `BACKUP_AGE_RECIPIENT`). Tanpa kunci ini, berhenti di sini.
- [ ] TTL rekaman DNS diturunkan ke 300 detik **24 sampai 48 jam sebelumnya** (`A mail`, `A admin-mail`, `A mta-sts`, `MX`, SPF TXT). Di cPanel Zone Editor, ubah kolom TTL tiap rekaman. Lihat [DNS-PINDAH-RECORD.md](DNS-PINDAH-RECORD.md).
- [ ] Server baru punya alamat IP publik dan jalur masuk untuk port 25, 80, 443, 465, 587, 993. Bila IP publik berubah, siapkan juga hal-hal di [GANTI-IP-PUBLIK.md](GANTI-IP-PUBLIK.md) (PTR baru, cek blocklist, port 25 keluar).
- [ ] Antrean surel di server lama kosong atau Anda tahu isinya: `sudo docker exec mailserver postqueue -p | tail -3`. Surel tertahan ikut pindah (lihat catatan geladi bersih).
- [ ] Jadwalkan jendela pemeliharaan dan beri tahu pengguna.

### 6.3 Menyiapkan server baru dari nol

Ikuti [PANDUAN-DEPLOY.md](PANDUAN-DEPLOY.md) sampai Docker terpasang. Jangan menjalankan `scripts/setup.sh` dan jangan mengisi `.env` dahulu, karena keduanya datang dari backup.

| Langkah | Bagian di PANDUAN-DEPLOY.md |
|---|---|
| Kapasitas penyimpanan Proxmox | [1.1](PANDUAN-DEPLOY.md#11-periksa-kapasitas-lvm-thin-penting) |
| Memori dan swap (disarankan 2 GB swap) | [1.2](PANDUAN-DEPLOY.md#12-memori-dan-swap) |
| LXC unprivileged dengan nesting dan keyctl (atau VM biasa) | [1.3](PANDUAN-DEPLOY.md#13-pastikan-fitur-nesting-dan-keyctl-aktif) sampai [1.6](PANDUAN-DEPLOY.md#16-apakah-docker-akan-jalan-di-lxc-unprivileged) |
| Update OS | [2](PANDUAN-DEPLOY.md#2-login-pertama-dan-update-os) |
| Zona waktu `Asia/Pontianak` dan user sudo | [3](PANDUAN-DEPLOY.md#3-zona-waktu-dan-user-sudo) |
| SSH dan UFW | [4](PANDUAN-DEPLOY.md#4-ssh-dan-firewall-ufw) |
| Docker Engine | [5](PANDUAN-DEPLOY.md#5-pasang-docker-engine) |
| Clone repo | [6.1](PANDUAN-DEPLOY.md#61-clone) |

Tambahan untuk server baru:

```bash
# [server baru]
# Paket Ubuntu bawaan yang memegang port 25 harus dihapus, kalau tidak mailserver gagal start
sudo ss -ltnp | grep ':25 ' || echo "port 25 bebas"
sudo apt purge -y postfix exim4-base exim4-config
sudo apt autoremove -y
sudo ss -ltnp | grep ':25 ' || echo "port 25 bebas"

# age untuk membuka backup, rsync untuk menyalin, dnsutils untuk dig
sudo apt install -y age rsync dnsutils
```

Biarkan `/opt/mail` dimiliki root dan jangan menjalankan `chown -R` pada folder itu (alasannya di [PANDUAN-DEPLOY.md 6.1](PANDUAN-DEPLOY.md#61-clone)). Setelah clone, checkout versi yang sama dengan server lama:

```bash
# [server baru]
cd /opt/mail
sudo git fetch --tags origin
sudo git checkout v1.1.2         # ganti dengan isi VERSION di server lama
cat VERSION
```

Batasan: Docker membutuhkan akses internet untuk mengunduh image saat restore pertama.

### 6.4 Memilih versi kode dan urutan

Urutan yang benar: checkout versi yang sama dengan backup, restore, sehat, baru upgrade (bagian 4 poin 2 dan 4). Jangan clone `main` terbaru lalu restore backup lama di atasnya, karena `config/` dari backup menimpa berkas konfigurasi baru.

Apakah `scripts/setup.sh` aman setelah restore? Ya, tetapi tidak perlu, karena `restore.sh` sudah membuat folder, mengatur izin, menyalin sertifikat, dan menjalankan stack. Diperiksa di `setup.sh`: `.env` yang sudah ada tidak ditimpa, `ROUNDCUBE_DES_KEY` hanya dibuat bila nilainya kosong atau `CHANGE_ME`, dan kunci DKIM hanya dibuat bila `config/dms/rspamd/dkim` dan `config/dms/opendkim/keys` tidak berisi berkas. Karena itu hanya jalankan `setup.sh` **sesudah** restore, tidak pernah sebelumnya (sebelum restore, `setup.sh` akan membuat kunci DKIM baru dan `.env` baru yang lalu ditimpa).

### 6.5 Geladi bersih (disarankan)

Tujuannya membuktikan backup dapat dipulihkan dan jam henti sebenarnya singkat. Server lama tetap melayani.

1. Buat backup di server lama (`sudo scripts/backup.sh`), salin (6.6 langkah 6 sampai 7), dan restore di server baru (6.6 langkah 8).
2. Uji lewat file hosts (6.6 langkah 10). Jangan mengubah DNS.
3. Catat berapa lama tiap langkah.
4. Hapus data uji sebelum pindah sungguhan, agar restore akhir tidak bercampur dengan data uji: `sudo docker compose down && sudo rm -rf /opt/mail/data /opt/mail/config/dms/postfix-accounts.cf`. Ini hanya untuk server baru dan menghapus semua data di sana.

Peringatan geladi bersih: antrean Postfix ikut dipulihkan. Server baru mencoba mengirim isinya begitu jalan, jadi surel yang masih mengantre di server lama bisa terkirim dua kali. Pastikan antrean server lama kosong (`postqueue -p`) sebelum backup geladi. Server baru juga menjalankan pekerja terjadwal (ringkasan pensiun bulanan, peringatan stack) yang mengirim surel ke `ADMIN_EMAIL`, jadi satu surel ganda mungkin muncul. Pekerjaan pembersihan kotak surel yang jatuh tempo berjalan pada salinan di server baru saja dan tidak memengaruhi server lama.

### 6.6 Hari pemindahan

**Server lama:**

1. Pastikan TTL sudah 300 (`dig +noall +answer A mail.bengkayangkab.go.id` menampilkan TTL 300 atau lebih kecil).
2. Cek ruang kosong dan versi: `df -h /opt/mail; cat /opt/mail/VERSION`.
3. Beri tahu pengguna bahwa layanan dihentikan.
4. Opsional: jalankan satu backup biasa dahulu (`sudo scripts/backup.sh`) sebagai cadangan bila sesuatu gagal.
5. Hentikan semua kontainer agar data berhenti berubah, lalu backup akhir. Setelah ini surel masuk ke server lama ditolak (koneksi gagal) dan pengirim mencoba lagi.

   ```bash
   # [server lama]
   cd /opt/mail
   sudo docker compose stop
   sudo scripts/backup.sh
   ls -lh backups/ | tail -3
   cd backups
   sudo sha256sum mail-AAAAMMDD-JJMMSS.tar.gz.age | sudo tee mail-AAAAMMDD-JJMMSS.sha256
   ```

   Berkas `.sha256` tidak disentuh retensi, hapus sendiri setelah pindah selesai. Jangan jalankan `docker compose start` lagi di server lama kecuali Anda membatalkan pemindahan.

6. Salin ke server baru. Dari server lama, dorong ke `/tmp` server baru (folder `backups` hanya bisa dibaca root, jadi `rsync` dijalankan dengan `sudo`):

   ```bash
   # [server lama]
   cd /opt/mail/backups
   sudo rsync -avP mail-AAAAMMDD-JJMMSS.tar.gz.age mail-AAAAMMDD-JJMMSS.sha256 adminmail@IP_SERVER_BARU:/tmp/
   ```

   Ganti `adminmail` dengan user sudo di server baru. Alternatif `scp`: `sudo scp berkas adminmail@IP_SERVER_BARU:/tmp/` (sama hasilnya, tanpa lanjutan bila putus). Bila server lama sudah tidak terjangkau, ambil backup dari salinan luar (bagian 3).

**Server baru:**

7. Pindahkan ke `backups` dan verifikasi checksum. Keduanya harus `OK`:

   ```bash
   # [server baru]
   cd /opt/mail
   sudo install -d -m 700 backups
   sudo mv /tmp/mail-AAAAMMDD-JJMMSS.tar.gz.age /tmp/mail-AAAAMMDD-JJMMSS.sha256 backups/
   cd backups && sudo sha256sum -c mail-AAAAMMDD-JJMMSS.sha256 && cd ..
   ```

8. Taruh kunci privat age sementara di server baru, restore, lalu hapus kunci itu:

   ```bash
   # [komputer admin]
   scp kunci-backup.txt adminmail@IP_SERVER_BARU:/tmp/kunci-backup.txt
   ```

   ```bash
   # [server baru]
   cd /opt/mail
   sudo install -m 600 /tmp/kunci-backup.txt /root/kunci-backup.txt
   rm -f /tmp/kunci-backup.txt
   sudo env RESTORE_AGE_IDENTITY=/root/kunci-backup.txt scripts/restore.sh backups/mail-AAAAMMDD-JJMMSS.tar.gz.age
   sudo shred -u /root/kunci-backup.txt
   ```

   Periksa `version=` yang dicetak sama dengan checkout Anda. Ketik `YA` saat diminta.

9. Periksa `.env` terhadap server baru. Nilai ini ikut dari server lama dan mungkin perlu disesuaikan:

   ```bash
   # [server baru]
   sudo grep -E '^(TZ|ENABLE_CLAMAV|MEM_[A-Z]+|ADMIN_ALLOW|ADMIN_UID|ADMIN_GID)=' .env
   free -m
   ```

   - RAM server baru lebih kecil dari 3,5 GB: `ENABLE_CLAMAV=0` dan batas memori kecil (lihat [KELAYAKAN-2GB.md](KELAYAKAN-2GB.md)).
   - `ADMIN_ALLOW` berisi IP kantor atau VPN. Bila IP publik berubah dan Anda mengakses panel dari jaringan yang sama dengan server, nilainya mungkin perlu diganti.
   - Setelah mengubah `.env`: `sudo docker compose up -d`.

10. Periksa kesehatan, lalu uji lewat file hosts **sebelum** DNS diubah:

    ```bash
    # [server baru]
    sudo docker compose ps
    sudo scripts/healthcheck.sh
    sudo scripts/check-usage-report.sh
    ls config/dms/rspamd/dkim/                      # berkas kunci DKIM harus ada (hasil restore)
    sudo docker compose logs --tail=30 mailserver
    ```

    `check-usage-report.sh` baru hijau setelah mailserver membuat laporan (sampai sekitar 5 menit setelah start). Ulangi bila awalnya gagal.

    Lalu dari komputer penguji, tambahkan di file hosts (cara di [PANDUAN-DEPLOY.md bagian 9](PANDUAN-DEPLOY.md#9-uji-dengan-file-hosts-swaks-dan-openssl)):

    ```
    IP_SERVER_BARU  mail.bengkayangkab.go.id admin-mail.bengkayangkab.go.id
    ```

    Uji: login webmail `https://mail.bengkayangkab.go.id` (surel lama ada, tidak ada peringatan sertifikat karena sertifikat Let's Encrypt ikut dipulihkan), login panel admin dan 2FA, daftar akun di panel, kirim dan terima surel dengan klien (IMAP 993, SMTP 587), serta `openssl s_client -connect mail.bengkayangkab.go.id:993 -servername mail.bengkayangkab.go.id </dev/null | openssl x509 -noout -dates`. Hapus baris hosts setelah uji.

### 6.7 Mengalihkan DNS dan jaringan

Tabel nilai rekaman lengkap dan kolom cPanel ada di [DNS-PINDAH-RECORD.md](DNS-PINDAH-RECORD.md). Ringkasannya:

| Rekaman | Bila IP publik tetap sama | Bila IP publik berubah |
|---|---|---|
| `A mail`, `A admin-mail`, `A mta-sts` | Tidak berubah | Ganti ke IP baru |
| `MX` | Tidak berubah (`10 mail.bengkayangkab.go.id.`) | Tidak berubah |
| SPF (TXT di `bengkayangkab.go.id`) | Tidak berubah | Ganti `ip4:IP_LAMA` menjadi `ip4:IP_BARU`, tetap satu rekaman |
| DKIM `mail._domainkey` | Tidak berubah (kunci ikut restore) | Tidak berubah |
| DMARC, `_mta-sts`, `_smtp._tls` | Tidak berubah | Tidak berubah |
| PTR (diminta ke ISP) | Tidak berubah | Minta PTR IP baru menjadi `mail.bengkayangkab.go.id` sebelum hari H |
| Port forwarding di router | Arahkan ke IP lokal server baru | Siapkan di jalur baru |

Cetak nilai yang benar di server baru:

```bash
# [server baru]
sudo scripts/print-dns.sh --ip IP_PUBLIK_BARU
```

Setelah rekaman diubah, periksa dari komputer lain (bukan server):

```bash
dig +short A mail.bengkayangkab.go.id
dig +short MX bengkayangkab.go.id
dig +short TXT bengkayangkab.go.id
dig +short TXT mail._domainkey.bengkayangkab.go.id
dig +short -x IP_PUBLIK_BARU
```

Port 80 server baru harus terjangkau dari internet agar Caddy dapat memperbarui sertifikat nanti. Sertifikat yang ikut dipulihkan tetap berlaku sampai masa berlakunya habis, dan Caddy memperbaruinya sendiri sekitar 30 hari sebelum habis. Bila A `mail` belum menunjuk ke server baru pada saat itu, pembaruan gagal dan dicoba lagi. Peringatan `ALERT_CERT_DAYS` dikirim ke `ADMIN_EMAIL` bila sertifikat hampir habis.

### 6.8 Setelah pindah

1. Jalankan [UJI-SETELAH-CUTOVER.md](UJI-SETELAH-CUTOVER.md) (SPF, DKIM, DMARC lulus di Gmail, bukan open relay, pembatasan akun). Perhatikan bahwa dokumen itu menyebut IP `36.67.17.107` sebagai contoh. Ganti dengan IP server baru bila berubah.
2. Pasang jadwal backup di server baru ([PANDUAN-DEPLOY.md bagian 13](PANDUAN-DEPLOY.md#13-backup-terjadwal)) dan jalankan sekali: `sudo scripts/backup.sh`. Pastikan `BACKUP_AGE_RECIPIENT` terisi (ikut dari `.env`).
3. Pasang kembali pembaruan keamanan otomatis ([PEMELIHARAAN-JANGKA-PANJANG.md](PEMELIHARAAN-JANGKA-PANJANG.md)).
4. Pantau 1 sampai 3 hari: `sudo docker compose logs --tail=100 mailserver`, antrean (`sudo docker exec mailserver postqueue -p`), dan surel peringatan ke `ADMIN_EMAIL`.
5. Server lama: biarkan **berhenti** (`docker compose stop`, jangan dihapus) selama 7 sampai 14 hari. Setelah itu aman dihapus, tetapi simpan satu backup akhir di luar server.
6. Naikkan TTL kembali (mis. 3600) setelah stabil.

## 7. Pindah dengan backup CT Proxmox (vzdump atau PBS)

Cocok bila server baru adalah host Proxmox lain dan Anda ingin hasil yang identik tanpa menyentuh isi aplikasi: OS, Docker, UFW, user, `/opt/mail`, jadwal backup, semuanya ikut. Backup di bagian 1 sampai 4 tetap perlu ada sebagai cadangan terpisah.

Persyaratan: host baru punya storage dengan ruang cukup, versi Proxmox sama atau lebih baru, dan bridge jaringan yang sesuai.

```bash
# [Proxmox lama]
# Mode stop: CT dimatikan sebentar sehingga salinan konsisten (disarankan untuk surel)
vzdump 104 --mode stop --compress zstd --storage NAMA_STORAGE
ls -lh /var/lib/vz/dump/ | tail -3          # lokasi bergantung storage; berkas vzdump-lxc-104-*.tar.zst
sha256sum /var/lib/vz/dump/vzdump-lxc-104-AAAA_BB_CC-JJ_MM_DD.tar.zst
rsync -avP /var/lib/vz/dump/vzdump-lxc-104-AAAA_BB_CC-JJ_MM_DD.tar.zst root@IP_PROXMOX_BARU:/var/lib/vz/dump/
```

Bila memakai Proxmox Backup Server (PBS), cukup backup CT 104 ke PBS, lalu di host baru tambahkan datastore yang sama dan pilih **Restore** di GUI. Tidak perlu `rsync`.

```bash
# [Proxmox baru]
sha256sum /var/lib/vz/dump/vzdump-lxc-104-AAAA_BB_CC-JJ_MM_DD.tar.zst        # cocokkan dengan di atas
pct restore 104 /var/lib/vz/dump/vzdump-lxc-104-AAAA_BB_CC-JJ_MM_DD.tar.zst --storage NAMA_STORAGE
pct config 104 | grep -E 'features|unprivileged|net0|memory|swap'
```

Periksa hasilnya:

- `features: keyctl=1,nesting=1` dan `unprivileged: 1` harus tetap ada (disimpan di backup). Bila tidak, set dengan `pct set 104 --features keyctl=1,nesting=1` sebelum start.
- Jaringan: ubah `net0` ke bridge, IP, dan gateway di host baru (GUI atau `pct set 104 -net0 name=eth0,bridge=vmbr0,ip=IP_LOKAL/24,gw=GATEWAY`). Beri IP lokal tetap.
- Jangan menyalakan CT lama dan CT baru bersamaan dengan IP yang sama.
- Subnet Docker internal stack adalah `172.28.0.0/24` (`docker-compose.yml`). Pastikan jaringan LAN di tempat baru tidak memakai subnet itu.

Hari pemindahan: matikan CT lama (`pct shutdown 104`), jalankan `vzdump` (atau backup PBS) final, restore di host baru, `pct start 104`, lalu di dalam CT:

```bash
# [CT di Proxmox baru]
cd /opt/mail
sudo docker compose ps
sudo scripts/healthcheck.sh
sudo scripts/check-usage-report.sh
```

Lalu alihkan jaringan: ubah port forwarding di router ke IP lokal CT baru. Bila IP publik tidak berubah, DNS tidak perlu diubah. Bila berubah, ikuti bagian 6.7. Lanjutkan dengan 6.8. Jangan menghapus CT lama selama masa rollback (bagian 8).

## 8. Rollback

Sebelum DNS diubah: tidak ada yang perlu dikembalikan. Nyalakan lagi server lama (`sudo docker compose up -d` di `/opt/mail`, atau `pct start 104`) dan hentikan server baru.

Setelah DNS diubah, dan surel sudah masuk ke server baru:

1. Kembalikan rekaman A (dan SPF bila IP berubah) ke nilai lama, dan arahkan port forwarding ke server lama. TTL 300 membuat ini cepat.
2. Surel yang sudah diterima server baru ada di server baru. Ambil dahulu: di server baru `sudo docker compose stop` lalu `sudo scripts/backup.sh`, kemudian restore ke server lama dengan cara yang sama seperti di 6.6. Tanpa langkah ini, surel yang masuk selama server baru aktif tidak ada di server lama.
3. Jalankan `sudo docker compose up -d` di server lama, lalu `sudo scripts/healthcheck.sh`.

## 9. Pemecahan masalah

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `Backup ditolak: isi BACKUP_AGE_RECIPIENT ...` | Penerima kosong di `.env` | Isi kunci publik (bagian 2) |
| `restore.sh`: `jalankan dengan sudo` | Bukan root | `sudo env RESTORE_AGE_IDENTITY=... scripts/restore.sh ...` |
| `Set RESTORE_AGE_IDENTITY ke berkas kunci privat age` | Variabel tidak sampai ke skrip | Pakai `sudo env RESTORE_AGE_IDENTITY=... scripts/restore.sh ...`, periksa jalur berkas |
| `Arsip rusak atau tidak dapat didekripsi` | Kunci salah, atau berkas terpotong | Cocokkan `sha256sum`, cek kunci: `age-keygen -y kunci-backup.txt` harus sama dengan `BACKUP_AGE_RECIPIENT` saat backup dibuat |
| `PERINGATAN: versi backup ... berbeda` | Repo di versi lain daripada backup | Batalkan, checkout tag versi backup (bagian 4), ulangi |
| Mailserver tidak jalan dan log menyebut `/certs/fullchain.pem` | Sertifikat tidak ada di backup atau `CADDY_TLS` bukan `internal` dan Let's Encrypt belum terbit | Jalankan Caddy, tunggu sertifikat (`sudo docker compose logs caddy`), lalu `sudo scripts/sync-certs.sh && sudo docker compose up -d` |
| Mailserver gagal start, port 25 dipakai | Postfix atau exim bawaan Ubuntu masih berjalan | `sudo ss -ltnp \| grep ':25 '`, lalu `sudo apt purge -y postfix exim4-base exim4-config` |
| Caddy atau panel `permission denied` | Pemilik folder rusak (mis. `chown -R`) | `sudo scripts/fix-permissions.sh` lalu `sudo docker compose up -d` |
| Webmail minta login ulang terus, atau data Roundcube tidak terbaca | `ROUNDCUBE_DES_KEY` di `.env` berubah | Pakai `.env` dari backup, jangan buat kunci baru |
| Gmail menandai SPF fail setelah pindah | IP baru belum ada di SPF | [GANTI-IP-PUBLIK.md](GANTI-IP-PUBLIK.md) |
| `check-usage-report.sh` gagal tepat setelah restore | Laporan belum dibuat | Tunggu 5 menit. Bila tetap gagal: `sudo docker compose up -d --force-recreate mailserver` |
| Peringatan backup basi dari mailserver di server baru | Jadwal backup belum dipasang | [PANDUAN-DEPLOY.md bagian 13](PANDUAN-DEPLOY.md#13-backup-terjadwal) |
