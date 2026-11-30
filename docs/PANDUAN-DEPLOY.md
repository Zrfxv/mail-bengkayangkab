# Panduan deploy: dari container Proxmox sampai email berjalan

Panduan ini untuk container yang sudah dibuat:

| Item | Nilai |
|---|---|
| Container | CT 104 di node `srv2`, hostname `mail.bengkayangkab.go.id` |
| Jenis | Unprivileged (Ya), Features `keyctl=1,nesting=1` |
| Template | `ubuntu-26.04-standard_26.04-1_amd64.tar.zst` (Ubuntu 26.04) |
| Disk | 50 GB di LVM-thin `pve/data` |
| RAM, swap | 4 GB, 2 GB (rencana) |

Urutan kerja: persiapan Proxmox, persiapan OS, Docker, deploy stack, uji dengan file hosts, DNS dan pengalihan, backup. Server cPanel lama tetap melayani email sampai hari pengalihan. Jangan mengubah rekaman DNS yang ada sebelum bagian 12.

Tanda `[Proxmox]` berarti perintah dijalankan di shell host Proxmox (node `srv2`). Tanda `[CT]` berarti di dalam container.

## Daftar isi

1. [Persiapan di Proxmox](#1-persiapan-di-proxmox)
2. [Login pertama dan update OS](#2-login-pertama-dan-update-os)
3. [Zona waktu dan user sudo](#3-zona-waktu-dan-user-sudo)
4. [SSH dan firewall UFW](#4-ssh-dan-firewall-ufw)
5. [Pasang Docker Engine](#5-pasang-docker-engine)
6. [Ambil repo dan isi .env](#6-ambil-repo-dan-isi-env)
7. [Jalankan setup.sh dan healthcheck.sh](#7-jalankan-setupsh-dan-healthchecksh)
8. [Buat akun email](#8-buat-akun-email)
9. [Uji dengan file hosts, swaks, dan openssl](#9-uji-dengan-file-hosts-swaks-dan-openssl)
10. [Jaringan: port forwarding, port 25, PTR](#10-jaringan-port-forwarding-port-25-ptr)
11. [Rekaman DNS (SPF, DKIM, DMARC)](#11-rekaman-dns-spf-dkim-dmarc)
12. [Migrasi dan pengalihan, lalu Let's Encrypt](#12-migrasi-dan-pengalihan-lalu-lets-encrypt)
13. [Backup terjadwal](#13-backup-terjadwal)
14. [Daftar verifikasi](#14-daftar-verifikasi)
15. [Pemecahan masalah](#15-pemecahan-masalah)
16. [Rollback](#16-rollback)
17. [Panel admin akun email](#17-panel-admin-akun-email)
18. [Memperbarui deploy yang sudah berjalan](#18-memperbarui-deploy-yang-sudah-berjalan)

---

## 1. Persiapan di Proxmox

### 1.1 Periksa kapasitas LVM-thin (penting)

Log pembuatan container memperingatkan bahwa thin pool `pve/data` over-provisioned: jumlah semua thin volume 760 GiB, sedangkan VG hanya punya sekitar 16 GiB bebas, dan autoextend thin pool tidak aktif. Bila pool penuh, semua VM dan container di pool itu bisa rusak (bukan hanya CT 104). Periksa sebelum dan sesudah deploy:

```bash
# [Proxmox]
lvs -a -o lv_name,lv_size,data_percent,metadata_percent pve
vgs pve
pvesm status
```

- Kolom `Data%` dan `Meta%` pada `data` harus tetap di bawah 80%.
- Disk CT 104 (50 GB) tidak langsung terpakai penuh, tetapi akan tumbuh bersama surel, image Docker, dan log.
- Pasang pemantauan sederhana atau cek mingguan. Bila `Data%` mendekati 90%, hapus snapshot yang tidak perlu, pindahkan VM, atau tambah disk fisik sebelum pool penuh.
- Aktifkan autoextend hanya bila VG memang punya ruang bebas (ubah `thin_pool_autoextend_threshold` dan `thin_pool_autoextend_percent` di `/etc/lvm/lvm.conf`). Dengan ruang bebas sekitar 16 GiB, autoextend tidak menyelesaikan masalah over-provisioning.

### 1.2 Memori dan swap

Rencana 4 GB RAM dan 2 GB swap sudah sesuai: `scripts/setup.sh` menghidupkan ClamAV bila RAM host minimal 3,5 GB saat `.env` dibuat, dan memberi peringatan bila swap kurang dari 1 GB.

```bash
# [Proxmox]
pct set 104 --memory 4096 --swap 2048
pct config 104
```

Swap container diatur dari Proxmox (Resources > Swap), bukan dari dalam container. Di host, `sysctl vm.swappiness=10` disarankan (dan simpan di `/etc/sysctl.d/99-swappiness.conf`).

### 1.3 Pastikan fitur nesting dan keyctl aktif

```bash
# [Proxmox]
pct config 104 | grep -E "features|unprivileged"
```

Hasil yang diharapkan:

```
features: keyctl=1,nesting=1
unprivileged: 1
```

Bila `features` belum ada: `pct set 104 --features nesting=1,keyctl=1`. Pada container unprivileged, kotak Nesting dapat dicentang di wizard, jadi kemungkinan besar sudah benar sesuai tangkapan layar.

### 1.4 Modul kernel di host

Docker (overlay2, iptables) dan fail2ban (nftables) memakai kernel host. Muat modulnya di host, bukan di container:

```bash
# [Proxmox]
modprobe overlay nf_tables nft_ct nf_conntrack ip_tables
printf '%s\n' overlay nf_tables nft_ct nf_conntrack ip_tables | tee /etc/modules-load.d/docker-lxc.conf
lsmod | grep -E "overlay|nf_tables|nf_conntrack|ip_tables"
```

### 1.5 Mulai container

```bash
# [Proxmox]
pct start 104
pct status 104
pct enter 104        # masuk sebagai root tanpa SSH
```

Atau lewat web Proxmox: pilih CT 104, Start. Aktifkan juga Options > Start at boot agar server email hidup lagi setelah host restart.

```bash
# [Proxmox]
pct set 104 --onboot 1
```

### 1.6 Apakah Docker akan jalan di LXC unprivileged?

Bisa, dengan syarat nesting dan keyctl aktif dan kernel host cukup baru. Docker di LXC unprivileged memakai pemetaan UID: root di container adalah UID 100000 di host, jadi isolasinya lebih baik daripada container privileged. Perhatikan:

- **AppArmor.** Pada kombinasi tertentu (versi `runc`/`lxc-pve` di host dan Ubuntu baru di container), `docker run` gagal dengan pesan seperti `AppArmor enabled on system but the docker-default profile could not be loaded` atau `permission denied` pada `runc`. Pastikan Proxmox dan paket `lxc-pve` sudah terbaru (`apt update && apt full-upgrade` di host). Opsi terakhir, di host pada `/etc/pve/lxc/104.conf`: `lxc.apparmor.profile: unconfined`, lalu `pct reboot 104`. Ini melemahkan isolasi, jadi catat sebagai risiko sisa (lihat [KELAYAKAN-2GB.md](KELAYAKAN-2GB.md#pengaturan-lxc-proxmox)).
- **Sysctl.** Kontainer gagal dibuat dengan `open sysctl net.ipv4.ip_unprivileged_port_start: permission denied` atau `sysctl ... read-only file system`. Setel dari host di `/etc/pve/lxc/104.conf`, misalnya `lxc.sysctl.net.ipv4.ip_unprivileged_port_start = 0`, lalu `pct reboot 104`. Jangan menyetelnya di `docker-compose.yml`.
- **fail2ban.** fail2ban di dalam `mailserver` butuh `NET_ADMIN` dan nftables. Di LXC unprivileged ini mungkin tidak berfungsi walau modul sudah dimuat. Lihat [bagian 15](#15-pemecahan-masalah) untuk pilihan bila gagal.
- **Hak akses folder data.** Semua akses file tetap terjadi di dalam container, jadi pemetaan UID tidak mengubah langkah di panduan ini. `scripts/setup.sh` menjalankan `chown 33:33` pada `data/roundcube/db` di dalam container, yang diizinkan bagi root container.

Uji nyata dilakukan di [bagian 5.4](#54-uji-docker). Bila `hello-world` berjalan, Docker aman dipakai.

---

## 2. Login pertama dan update OS

```bash
# [Proxmox] masuk ke container
pct enter 104
```

```bash
# [CT]
cat /etc/os-release | head -3        # harus Ubuntu 26.04
hostnamectl                          # hostname: mail.bengkayangkab.go.id
ip -4 addr show                      # catat IP container
free -h                              # RAM 4 GB, swap 2 GB
df -h /
apt update && apt full-upgrade -y
apt install -y curl ca-certificates git ufw openssl swaks age dnsutils netcat-openbsd nano
reboot
```

Setelah `reboot`, `pct enter 104` lagi. Bila `hostnamectl` tidak menunjukkan `mail.bengkayangkab.go.id`: `hostnamectl set-hostname mail.bengkayangkab.go.id`.

Paket `age` dipakai oleh `scripts/backup.sh`, `swaks` untuk uji kirim, dan `dnsutils` untuk `dig`.

## 3. Zona waktu dan user sudo

```bash
# [CT]
timedatectl set-timezone Asia/Pontianak
timedatectl | grep -E "Time zone|synchronized"
```

Buat user admin non-root (ganti `adminmail` bila perlu):

```bash
# [CT]
adduser adminmail
usermod -aG sudo adminmail
```

Dari komputer admin, pasang kunci SSH (bukan password) dan uji login:

```bash
# [komputer admin]
ssh-keygen -t ed25519 -C "adminmail@bengkayangkab"     # lewati bila sudah punya kunci
ssh-copy-id adminmail@IP_CONTAINER
ssh adminmail@IP_CONTAINER
sudo -v
```

Bila `ssh-copy-id` gagal karena login password belum diizinkan, sementara tempel isi `~/.ssh/id_ed25519.pub` ke `/home/adminmail/.ssh/authorized_keys` lewat `pct enter 104` (izin folder `700`, file `600`, pemilik `adminmail`).

## 4. SSH dan firewall UFW

### 4.1 Perkuat SSH

Lakukan hanya setelah login `adminmail` dengan kunci berhasil. Biarkan sesi lama tetap terbuka sampai uji selesai.

```bash
# [CT] sebagai adminmail
sudo tee /etc/ssh/sshd_config.d/99-hardening.conf >/dev/null <<'EOF'
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
MaxAuthTries 3
LoginGraceTime 30
X11Forwarding no
AllowUsers adminmail
EOF
sudo sshd -t && sudo systemctl reload ssh
```

Buka sesi SSH kedua dari komputer admin untuk memastikan masih bisa masuk, baru tutup sesi lama. Bila terkunci, masuk lewat `pct enter 104` dari Proxmox dan hapus file `99-hardening.conf`.

### 4.2 UFW

Izinkan SSH lebih dulu, baru aktifkan UFW. Ganti `IP_ADMIN` dengan IP atau subnet komputer admin (disarankan, sesuai [DNS-DAN-KEAMANAN.md](DNS-DAN-KEAMANAN.md#firewall)).

```bash
# [CT]
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow from IP_ADMIN to any port 22 proto tcp     # atau: sudo ufw allow 22/tcp
sudo ufw allow 25,80,443,465,587,993/tcp
sudo ufw enable
sudo ufw status verbose
```

Catatan:
- Docker memasang aturan iptables sendiri, sehingga port yang dipublikasikan di `docker-compose.yml` (25, 465, 587, 993, 80, 443) tetap terbuka walau UFW tidak mengizinkannya. UFW di sini melindungi port lain di container (SSH dan layanan OS). Jangan menambah `ports:` di compose tanpa perlu.
- Bila `ufw enable` gagal di LXC karena modul kernel, pastikan `ip_tables` dan `nf_tables` dimuat di host (bagian 1.4), lalu coba lagi. Cadangannya adalah firewall di level Proxmox (Datacenter > Firewall atau CT 104 > Firewall) dengan aturan yang sama.

---

## 5. Pasang Docker Engine

### 5.1 Apakah repositori Docker mendukung Ubuntu 26.04?

Ya. Dicek pada [download.docker.com/linux/ubuntu/dists/](https://download.docker.com/linux/ubuntu/dists/): ada folder `resolute` (nama kode Ubuntu 26.04) dan paket `docker-ce` serta `docker-compose-plugin` dengan versi berakhiran `~ubuntu.26.04~resolute` tersedia untuk amd64.

Rekomendasi: pakai repositori resmi Docker dengan codename `resolute` (otomatis lewat `/etc/os-release`). Alasannya versi Docker Engine dan plugin compose v2 lebih baru dan pembaruan keamanannya datang langsung dari Docker. Skrip repo memerlukan `docker compose` (plugin v2), dan paket `docker.io` di Ubuntu sering tertinggal.

Bila saat Anda mengikuti panduan ini `apt update` menolak repositori `resolute` (pesan `does not have a Release file`), ada dua cadangan:
1. Pakai codename rilis Ubuntu terbaru yang didukung, misalnya `questing` (Ubuntu 25.10) atau `noble` (24.04 LTS). Pilih `noble` bila ingin rilis LTS. Paket repo rilis lama umumnya tetap berjalan di rilis yang lebih baru, tetapi ini tidak dijamin Docker.
2. Pasang paket distro: `sudo apt install -y docker.io docker-compose-v2`. Ini opsi terakhir karena versinya lebih lama.

### 5.2 Pasang dari repositori resmi

Sesuai [dokumentasi Docker](https://docs.docker.com/engine/install/ubuntu/):

```bash
# [CT] hapus paket konflik (aman bila belum ada)
sudo apt remove -y docker.io docker-compose docker-compose-v2 docker-doc podman-docker containerd runc 2>/dev/null || true

sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc

sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF

cat /etc/apt/sources.list.d/docker.sources     # Suites harus: resolute
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

Untuk cadangan 5.1 nomor 1, ganti baris `Suites:` dengan codename pilihan (misalnya `noble`) lalu `sudo apt update`.

### 5.3 Batasi log dan aktifkan layanan

Compose sudah membatasi log per kontainer (`json-file`, 10 MB x 5). Pastikan layanan aktif saat boot:

```bash
# [CT]
sudo systemctl enable --now docker containerd
systemctl is-active docker
```

### 5.4 Uji Docker

```bash
# [CT]
sudo docker version
sudo docker compose version
sudo docker run --rm hello-world
sudo docker info | grep -iE "storage driver|cgroup|warning"
```

Hasil yang baik: `Storage Driver: overlay2`, `Cgroup Version: 2`, dan `hello-world` mencetak "Hello from Docker!". Bila gagal, lihat [bagian 15](#15-pemecahan-masalah) dan [bagian 1.6](#16-apakah-docker-akan-jalan-di-lxc-unprivileged).

Skrip repo dijalankan dengan `sudo`, karena `setup.sh` memakai `chown` dan membuat `data/certs` berizin 700. Tidak perlu menambah user ke grup `docker` (grup itu setara akses root).

---

## 6. Ambil repo dan isi .env

### 6.1 Clone

```bash
# [CT] sebagai root (sudo -i), atau awali tiap perintah dengan sudo
sudo mkdir -p /opt/mail
sudo git config --global --add safe.directory /opt/mail    # sekali saja
sudo git clone <URL_REPO> /opt/mail
cd /opt/mail
sudo git checkout main      # atau cabang yang dipakai: git branch -a
ls
```

Biarkan `/opt/mail` dimiliki root. **Jangan** menjalankan `chown -R adminmail:adminmail /opt/mail` (atau `chown -R` lain pada folder ini): folder `data/` memakai pemilik berbeda per layanan (panel 10001, Roundcube 33, surel 5000, sisanya root), sehingga `chown -R` merusak izinnya dan Caddy atau panel mulai menolak dengan `permission denied`. Jalankan `git` dan semua skrip repo dengan `sudo` (git sebagai root, perintah `git config --global --add safe.directory /opt/mail` cukup sekali agar git tidak menolak folder). Bila terlanjur, pulihkan dengan `sudo scripts/fix-permissions.sh` (lihat bagian 15).

Ganti `<URL_REPO>` dengan alamat repositori. Semua perintah berikutnya dijalankan dari `/opt/mail` (path ini juga dipakai contoh jadwal backup di bagian 13 dan [PINDAH-SERVER.md](PINDAH-SERVER.md)). Logo sudah ada di `branding/` dan tidak perlu disalin.

### 6.2 Buat .env

Ada dua cara. Cara yang disarankan di sini: salin dulu, ubah nilai yang perlu, baru jalankan `setup.sh`. `setup.sh` tidak menimpa `.env` yang sudah ada.

```bash
# [CT]
cd /opt/mail
cp .env.example .env
chmod 600 .env
nano .env
```

Karena `.env` dibuat manual, `setup.sh` tidak menyesuaikan ClamAV dan batas memori otomatis (itu hanya terjadi saat `.env` dibuat oleh `setup.sh`). Untuk RAM 4 GB, ubah nilainya sendiri seperti tabel di bawah.

### 6.3 Arti tiap variabel

| Variabel | Nilai untuk server ini | Penjelasan |
|---|---|---|
| `TZ` | `Asia/Pontianak` | Zona waktu kontainer dan log. |
| `DOMAIN` | `bengkayangkab.go.id` | Domain surel (bagian setelah `@`). |
| `MAIL_HOSTNAME` | `mail.bengkayangkab.go.id` | Nama host server. Dipakai sertifikat, EHLO, dan alamat IMAP/SMTP klien. |
| `CADDY_TLS` | `internal` (uji), nanti email admin | `internal` = sertifikat self-signed. Isi email (mis. `postmaster@bengkayangkab.go.id`) untuk Let's Encrypt setelah DNS dialihkan. Pada mode `internal`, Roundcube tidak memverifikasi sertifikat mailserver. |
| `HSTS_MAX_AGE` | `300` (uji), nanti `31536000` | Masa berlaku HSTS dalam detik. Kecil saat uji supaya browser tidak "mengunci" sertifikat uji. |
| `ADMIN_EMAIL` | `postmaster@bengkayangkab.go.id` | Alamat admin: postmaster, laporan DMARC dan TLS-RPT, notifikasi Let's Encrypt. Buat akunnya di CSV (bagian 8). |
| `MESSAGE_SIZE_LIMIT` | `26214400` | Batas ukuran pesan Postfix (byte), 25 MB. |
| `ROUNDCUBE_UPLOAD_MAX` | `25M` | Batas upload lampiran Roundcube. Jangan lebih besar dari batas pesan. |
| `ROUNDCUBE_DES_KEY` | `CHANGE_ME` | Kunci enkripsi sesi Roundcube. `setup.sh` mengisi 24 karakter acak bila nilainya `CHANGE_ME` atau kosong. Jangan diubah setelah dipakai. |
| `ENABLE_CLAMAV` | `1` untuk 4 GB | Antivirus ClamAV, butuh sekitar 1,2 sampai 2 GB RAM. `0` untuk host 2 GB. |
| `MEM_MAILSERVER` | `2048m` untuk 4 GB | Batas memori kontainer mailserver. |
| `MEM_ROUNDCUBE` | `384m` untuk 4 GB | Batas memori Roundcube. |
| `MEM_CADDY` | `128m` untuk 4 GB | Batas memori Caddy. |
| `OLD_IMAP_HOST` | nama host/IP server cPanel lama | Sumber imapsync. Isi nama server hosting (bukan `mail.bengkayangkab.go.id` yang nanti dialihkan). Ganti `CHANGE_ME_server-cpanel-lama`. |
| `OLD_IMAP_PORT` | `993` | Port IMAPS server lama. |
| `NEW_IMAP_HOST`, `NEW_IMAP_PORT` | `127.0.0.1`, `993` | Server baru dilihat dari host Docker. Biarkan. |
| `BACKUP_AGE_RECIPIENT` | `age1...` | Kunci publik age untuk enkripsi backup (bagian 13). |
| `BACKUP_GPG_RECIPIENT` | kosong | Alternatif gpg. Isi salah satu saja. |
| `BACKUP_RETENTION_DAYS` | `14` | Backup lebih tua dari ini dihapus. |

Perubahan yang perlu dibuat untuk server 4 GB ini:

```bash
# [CT]
sed -i \
  -e 's|^ENABLE_CLAMAV=.*|ENABLE_CLAMAV=1|' \
  -e 's|^MEM_MAILSERVER=.*|MEM_MAILSERVER=2048m|' \
  -e 's|^MEM_ROUNDCUBE=.*|MEM_ROUNDCUBE=384m|' \
  -e 's|^MEM_CADDY=.*|MEM_CADDY=128m|' .env
nano .env     # ubah OLD_IMAP_HOST dan, bila perlu, ADMIN_EMAIL
```

Biarkan `CADDY_TLS=internal` dan `HSTS_MAX_AGE=300` sampai pengalihan DNS.

### 6.4 Rahasia

```bash
# [CT]
# Kunci sesi Roundcube dibuat otomatis oleh setup.sh. Untuk membuat manual:
LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 24; echo
# Kata sandi akun dibuat kuat dan unik, minimal 10 karakter (aturan di add-accounts-from-csv.sh):
openssl rand -base64 18
```

`.env` dan `migration/accounts.csv` berisi rahasia, sudah diabaikan git, dan jangan dikirim lewat chat atau email.

---

## 7. Jalankan setup.sh dan healthcheck.sh

Urutan: `setup.sh` dahulu, lalu `healthcheck.sh`.

```bash
# [CT]
cd /opt/mail
sudo scripts/setup.sh
```

Yang dilakukan `setup.sh`:
1. Memeriksa Docker, plugin compose, RAM, dan swap.
2. Mengisi `ROUNDCUBE_DES_KEY` bila masih `CHANGE_ME`.
3. Membuat folder `data/` (`mail-data`, `mail-state`, `mail-logs`, `certs`, `caddy`, `roundcube/db`), `backups/`, `migration/logs/`.
4. Menjalankan Roundcube dan Caddy lebih dulu, menunggu sertifikat Caddy (maks 90 detik), menyalinnya ke `data/certs` lewat `scripts/sync-certs.sh`.
5. Menjalankan mailserver sampai `healthy`, membuat kunci DKIM (selector `mail`, 2048 bit), lalu memulai ulang mailserver.
6. Mencetak daftar rekaman DNS yang diperlukan. Simpan keluaran ini.

Pull image pertama kali dapat memakan beberapa menit. Setelah selesai:

```bash
# [CT]
sudo docker compose ps
sudo scripts/healthcheck.sh
```

`healthcheck.sh` mengembalikan kode keluar 1 bila ada yang `GAGAL`. Hasil yang diharapkan pada tahap ini: semuanya `OK`. Boleh ada `GAGAL` pada `swap aktif` bila swap belum diatur (kembali ke bagian 1.2). Bila ada kegagalan lain, lihat [bagian 15](#15-pemecahan-masalah). Cek log: `sudo docker compose logs --tail=100 mailserver roundcube caddy`.

Menjalankan ulang `setup.sh` aman (idempoten).

---

## 8. Buat akun email

```bash
# [CT]
cd /opt/mail
cp migration/accounts.csv.example migration/accounts.csv
chmod 600 migration/accounts.csv
nano migration/accounts.csv
```

Format (baris pertama header, tanpa koma di dalam password):

```
email,old_password,new_password,quota_mb
postmaster@bengkayangkab.go.id,PASSWORD_LAMA,PASSWORD_BARU_MIN_10_KARAKTER,2048
nama@bengkayangkab.go.id,PASSWORD_LAMA,PASSWORD_BARU_MIN_10_KARAKTER,50
```

- `old_password` dipakai imapsync untuk menarik surel dari cPanel (bagian 12). Bila belum migrasi, isi sembarang.
- `new_password` minimal 10 karakter, dan `quota_mb` angka (bawaan 50 bila kosong; isi lebih besar untuk kotak surel migrasi yang melebihi 50 MB).
- Masukkan juga akun `ADMIN_EMAIL` agar postmaster dan laporan DMARC dapat diterima.

```bash
# [CT]
sudo scripts/add-accounts-from-csv.sh --dry-run
sudo scripts/add-accounts-from-csv.sh
sudo docker exec mailserver setup email list
```

Skrip membuat hash `SHA512-CRYPT` di host dan menuliskannya ke `config/dms/postfix-accounts.cf`. Akun aktif beberapa detik kemudian. Untuk alias: `sudo docker exec mailserver setup alias add info@bengkayangkab.go.id nama@bengkayangkab.go.id`.

Hapus CSV setelah migrasi selesai: `shred -u migration/accounts.csv`.

Kotak surel akun baru kosong sampai surel lama ditarik dari cPanel. Langkahnya ada di [MIGRASI-IMAPSYNC-LANGKAH.md](MIGRASI-IMAPSYNC-LANGKAH.md). Pengelolaan akun sehari-hari (ganti password, hapus, kuota, alias): [MENGELOLA-AKUN.md](MENGELOLA-AKUN.md).

---

## 9. Uji dengan file hosts, swaks, dan openssl

DNS belum diubah, jadi arahkan nama ke server baru hanya di komputer penguji. Ganti `IP_SERVER_BARU` dengan IP container (jaringan lokal) atau IP publik.

Linux atau macOS: `/etc/hosts`. Windows: `C:\Windows\System32\drivers\etc\hosts` (Notepad sebagai Administrator).

```
IP_SERVER_BARU  mail.bengkayangkab.go.id
```

### 9.1 Webmail

Buka `https://mail.bengkayangkab.go.id`. Peringatan sertifikat itu wajar pada mode `internal`. Login dengan alamat email lengkap, lalu periksa tampilan dan lambang.

### 9.2 Sertifikat dan TLS dengan openssl

```bash
# IMAPS (993, TLS implisit)
openssl s_client -connect mail.bengkayangkab.go.id:993 -servername mail.bengkayangkab.go.id </dev/null 2>/dev/null | openssl x509 -noout -subject -issuer -dates

# SMTP submission (587, STARTTLS)
openssl s_client -starttls smtp -connect mail.bengkayangkab.go.id:587 -servername mail.bengkayangkab.go.id </dev/null 2>/dev/null | openssl x509 -noout -subject -dates

# SMTPS (465, TLS implisit)
openssl s_client -connect mail.bengkayangkab.go.id:465 -servername mail.bengkayangkab.go.id </dev/null 2>/dev/null | openssl x509 -noout -subject
```

### 9.3 Kirim surel dengan swaks

```bash
# Kirim dari akun di server baru ke alamat luar (587 + STARTTLS + login)
swaks --server mail.bengkayangkab.go.id --port 587 --tls \
  --auth LOGIN --auth-user nama@bengkayangkab.go.id --auth-password \
  --from nama@bengkayangkab.go.id --to alamat-anda@gmail.com \
  --header "Subject: Uji server baru"

# Kirim ke akun lokal lewat port 25 (surel masuk)
swaks --server mail.bengkayangkab.go.id --port 25 --tls \
  --from uji@example.org --to nama@bengkayangkab.go.id
```

`--auth-password` tanpa nilai membuat swaks menanyakan password, sehingga tidak tersimpan di riwayat shell. Sertifikat self-signed tidak diverifikasi oleh swaks secara bawaan.

Pada tahap uji, SPF dan DKIM di internet belum menunjuk ke server ini, sehingga surel ke Gmail kemungkinan masuk spam atau ditolak. Itu normal sampai bagian 11 dan 12 selesai.

### 9.4 Cek stack

```bash
# [CT]
sudo scripts/healthcheck.sh
sudo docker exec mailserver setup email list
sudo docker exec mailserver fail2ban-client status
```

Hapus baris hosts setelah uji selesai.

---

## 10. Jaringan: port forwarding, port 25, PTR

Container ada di jaringan lokal. Agar dapat dijangkau dari internet, di router atau firewall jaringan:

| Port publik | Tujuan | Fungsi |
|---|---|---|
| 25/tcp | IP_CONTAINER:25 | SMTP antar server (masuk) |
| 80/tcp | IP_CONTAINER:80 | HTTP-01 Let's Encrypt, alihan ke HTTPS |
| 443/tcp | IP_CONTAINER:443 | Webmail, MTA-STS |
| 465/tcp | IP_CONTAINER:465 | SMTPS |
| 587/tcp | IP_CONTAINER:587 | Submission |
| 993/tcp | IP_CONTAINER:993 | IMAPS |

- Beri IP lokal tetap untuk CT 104 (reservasi DHCP atau IP statis di Proxmox) agar aturan forwarding tidak rusak.
- Jangan meneruskan 143, 110, 995, 4190, 2019, atau 22 ke internet (SSH bila perlu dibatasi ke IP admin).
- Lakukan forwarding setelah uji lokal berhasil. Selama MX masih ke cPanel, surel produksi tidak masuk ke server ini.
- Pastikan keluaran port 25 tidak diblokir:

```bash
# [CT]
nc -vz -w 5 gmail-smtp-in.l.google.com 25
curl -fsS https://api.ipify.org; echo        # IP publik keluar
```

- IP publik yang dipakai keluar harus sama dengan IP di rekaman A `mail`. Bila jaringan memakai NAT yang berbeda untuk keluar, atur agar container keluar lewat IP yang sama.
- **PTR (rDNS)** harus diminta ke pemilik blok IP (ISP atau penyedia): `IP_PUBLIK -> mail.bengkayangkab.go.id`. Tanpa PTR yang cocok dengan rekaman A, surel keluar sering masuk spam. Cek: `dig -x IP_PUBLIK +short`.

---

## 11. Rekaman DNS (SPF, DKIM, DMARC)

DNS dikelola di cPanel (Zone Editor). Jangan mengubah rekaman yang sudah ada sebelum hari pengalihan. Rekaman baru yang tidak bentrok (misalnya `mta-sts`, `_smtp._tls`, atau `mail._domainkey`) boleh ditambahkan lebih awal. Daftar lengkap dan rencana pengetatan ada di [DNS-DAN-KEAMANAN.md](DNS-DAN-KEAMANAN.md).

Ganti `IP_PUBLIK` dengan IP publik server.

| Tipe | Nama | Nilai |
|---|---|---|
| A | `mail.bengkayangkab.go.id` | `IP_PUBLIK` |
| MX | `bengkayangkab.go.id` | `10 mail.bengkayangkab.go.id.` |
| TXT (SPF) | `bengkayangkab.go.id` | `v=spf1 mx a:mail.bengkayangkab.go.id ~all` |
| TXT (DKIM) | `mail._domainkey.bengkayangkab.go.id` | isi dari file kunci DKIM (di bawah) |
| TXT (DMARC) | `_dmarc.bengkayangkab.go.id` | `v=DMARC1; p=none; rua=mailto:postmaster@bengkayangkab.go.id` |
| A | `mta-sts.bengkayangkab.go.id` | `IP_PUBLIK` |
| TXT | `_mta-sts.bengkayangkab.go.id` | `v=STSv1; id=20261129000000` |
| TXT | `_smtp._tls.bengkayangkab.go.id` | `v=TLSRPTv1; rua=mailto:postmaster@bengkayangkab.go.id` |
| CAA | `bengkayangkab.go.id` | `0 issue "letsencrypt.org"` |
| PTR | `IP_PUBLIK` | `mail.bengkayangkab.go.id` (diminta ke ISP) |

Nilai `id` pada `_mta-sts` cukup string unik, `setup.sh` mencetak contoh berbasis tanggal.

### Mengambil kunci DKIM

`setup.sh` membuat kunci DKIM dengan selector `mail`. Kunci publiknya ada di `config/dms/rspamd/dkim/`:

```bash
# [CT]
cd /opt/mail
sudo find config/dms/rspamd/dkim -type f -name "*public.dns.txt"
sudo cat config/dms/rspamd/dkim/*public.dns.txt
```

Salin nilai di dalam tanda kutip (`v=DKIM1; k=rsa; p=...`) sebagai satu string TXT, tanpa tanda kutip dan tanpa spasi tambahan. Di cPanel, TXT panjang dimasukkan sebagai satu nilai. Bila file tidak ada, buat ulang lalu mulai ulang mailserver:

```bash
sudo docker exec mailserver setup config dkim domain bengkayangkab.go.id keysize 2048 selector mail
sudo docker restart mailserver
```

Daftar rekaman lengkap dengan IP juga dicetak `setup.sh` di akhir, dan kapan saja dapat dicetak ulang dengan `sudo scripts/print-dns.sh` (hanya membaca). Tabel lengkap dengan sumber nilai, kolom Zone Editor cPanel, dan cara verifikasi ada di [DNS-PINDAH-RECORD.md](DNS-PINDAH-RECORD.md). Verifikasi setelah DNS menyebar:

```bash
dig +short TXT mail._domainkey.bengkayangkab.go.id
dig +short TXT bengkayangkab.go.id
dig +short TXT _dmarc.bengkayangkab.go.id
dig +short MX bengkayangkab.go.id
```

---

## 12. Migrasi dan pengalihan, lalu Let's Encrypt

Server cPanel lama tetap melayani email sampai hari pengalihan. Ikuti [MIGRASI-CUTOVER.md](MIGRASI-CUTOVER.md) secara berurutan:

1. Sinkronisasi awal (langkah rinci, uji satu akun, dan pemecahan galat: [MIGRASI-IMAPSYNC-LANGKAH.md](MIGRASI-IMAPSYNC-LANGKAH.md)): `scripts/migrate-imapsync.sh --dry-run initial`, `--simulate initial`, lalu `initial` (butuh `OLD_IMAP_HOST` di `.env` dan CSV).
2. Uji lewat file hosts (bagian 9 di sini).
3. Turunkan TTL ke 300 detik minimal 48 jam sebelum pengalihan.
4. `DELTA_DAYS=7 scripts/migrate-imapsync.sh delta` secara berkala.
5. Hari pengalihan: `delta`, ubah A `mail`, MX, SPF, DKIM, DMARC di cPanel, ubah Email Routing cPanel menjadi "Remote Mail Exchanger".
6. Setelah DNS menyebar, beralih ke Let's Encrypt (di bawah), lalu `scripts/migrate-imapsync.sh final`.

### Beralih dari self-signed ke Let's Encrypt

Syarat: `mail.bengkayangkab.go.id` sudah mengarah ke IP server ini (`dig +short A mail.bengkayangkab.go.id`), port 80 dan 443 dapat dijangkau dari internet, dan CAA (bila ada) mengizinkan `letsencrypt.org`.

```bash
# [CT]
cd /opt/mail
nano .env
#   CADDY_TLS=postmaster@bengkayangkab.go.id
#   HSTS_MAX_AGE=300     (naikkan ke 31536000 setelah webmail terverifikasi beberapa hari)
sudo docker compose up -d caddy
sudo docker compose logs --tail=50 caddy      # cari "certificate obtained successfully"
sudo scripts/sync-certs.sh      # sekali, untuk sertifikat pertama
sudo scripts/healthcheck.sh
```

`sync-certs.sh` menyalin sertifikat ke `data/certs/` dan memulai ulang Postfix dan Dovecot. Dalam mode non-internal, skrip menolak menyalin sertifikat self-signed, jadi bila keluar pesan "Sertifikat Let's Encrypt ... belum ada", tunggu dan periksa log Caddy. Setelah mode Let's Encrypt, Roundcube memverifikasi sertifikat mailserver, sehingga pastikan `sync-certs.sh` berhasil.

Perpanjangan berikutnya tidak memerlukan cron. Sejak 1.0, `config/dms/cert-sync.sh` berjalan tiap 10 menit di dalam kontainer mailserver (dari loop `user-patches.sh`), menyalin sertifikat baru Caddy ke `/certs`, lalu memuat ulang Postfix dan Dovecot. Kontainer mailserver harus memuat mount `./data/caddy:/caddy-data:ro` dan `./data/certs:/certs` (rw) dari `docker-compose.yml` terbaru, jadi buat ulang dengan `--force-recreate` setelah `git pull` ([bagian 18](#18-memperbarui-deploy-yang-sudah-berjalan)). Peringatan sertifikat hampir habis dikirim ke `ADMIN_EMAIL` oleh `stack-alerts.sh`.

Setelah stabil, ubah `HSTS_MAX_AGE=31536000` di `.env`, lalu `sudo docker compose up -d caddy`.

---

## 13. Backup terjadwal

Backup dienkripsi dengan kunci publik. Kunci privat disimpan offline, bukan di server (detail di [PINDAH-SERVER.md](PINDAH-SERVER.md)).

```bash
# [komputer admin] bukan server
age-keygen -o kunci-backup.txt
# catat baris "Public key: age1..."
```

```bash
# [CT]
cd /opt/mail
nano .env        # BACKUP_AGE_RECIPIENT=age1...
sudo scripts/backup.sh
ls -lh backups/
```

Jadwal dengan cron:

```bash
echo '30 2 * * * root /opt/mail/scripts/backup.sh >> /var/log/mail-backup.log 2>&1' | sudo tee /etc/cron.d/mail-backup
sudo chmod 644 /etc/cron.d/mail-backup
```

Atau systemd timer:

```bash
sudo tee /etc/systemd/system/mail-backup.service >/dev/null <<'EOF'
[Service]
Type=oneshot
ExecStart=/opt/mail/scripts/backup.sh
EOF
sudo tee /etc/systemd/system/mail-backup.timer >/dev/null <<'EOF'
[Timer]
OnCalendar=*-*-* 02:30:00
Persistent=true
[Install]
WantedBy=timers.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now mail-backup.timer
systemctl list-timers mail-backup.timer
```

Pilih salah satu, cron atau timer, bukan keduanya. Bila backup terakhir lebih tua dari `ALERT_BACKUP_MAX_HOURS` (bawaan 48 jam), mailserver mengirim peringatan ke `ADMIN_EMAIL`, tetapi tidak membuat backup sendiri. Salin backup ke luar server secara berkala, misalnya `rsync -a /opt/mail/backups/ user@backup-host:/backup/mail/`. Uji restore pada server uji sebelum mengandalkannya. Backup di dalam container yang sama tidak melindungi dari kerusakan thin pool Proxmox (bagian 1.1), jadi salinan di luar host wajib.

---

## 14. Daftar verifikasi

- [ ] `pct config 104` menampilkan `features: keyctl=1,nesting=1`, memori 4096, swap 2048, `onboot: 1`.
- [ ] `lvs` di Proxmox: `Data%` thin pool `data` di bawah 80%.
- [ ] `timedatectl` menampilkan `Asia/Pontianak`.
- [ ] SSH hanya dengan kunci, `PermitRootLogin no`, `sudo ufw status` aktif dengan port 22, 25, 80, 443, 465, 587, 993.
- [ ] `sudo docker run --rm hello-world` berhasil.
- [ ] `sudo docker compose ps`: `mailserver`, `roundcube`, `caddy` berstatus `healthy`.
- [ ] `sudo scripts/healthcheck.sh` semua `OK`, kode keluar 0 (`echo $?`).
- [ ] Login webmail berhasil, lambang tampil, surel uji terkirim dan diterima.
- [ ] `dig +short A mail.bengkayangkab.go.id` dan `dig -x IP_PUBLIK +short` saling cocok.
- [ ] SPF, DKIM, DMARC tampil lulus di header surel yang diterima Gmail ("Show original").
- [ ] Uji eksternal (opsional): [mail-tester.com](https://www.mail-tester.com/) nilai tinggi, dan `openssl s_client -connect mail.bengkayangkab.go.id:993` menampilkan sertifikat Let's Encrypt.
- [ ] `MIGRASI-CUTOVER.md` langkah 7 selesai dan `scripts/migrate-imapsync.sh final` dijalankan.
- [ ] Backup pertama terbentuk di `backups/` dan salinannya ada di luar server.
- [ ] Verifikasi keamanan tambahan: [KEAMANAN.md](KEAMANAN.md).

---

## 15. Pemecahan masalah

| Gejala | Penyebab umum | Tindakan |
|---|---|---|
| `docker run hello-world` gagal dengan `permission denied` atau AppArmor di LXC | Nesting belum aktif, host belum diperbarui, atau profil AppArmor | `[Proxmox]` `pct config 104 \| grep features`, `pct reboot 104`, perbarui host (`apt full-upgrade`). Opsi terakhir: `lxc.apparmor.profile: unconfined` di `/etc/pve/lxc/104.conf`, lalu `pct reboot 104`. Catat sebagai risiko sisa. |
| `open sysctl ... permission denied` atau `read-only file system` saat start kontainer | LXC membatasi `/proc/sys` | Setel sysctl di `/etc/pve/lxc/104.conf` (mis. `lxc.sysctl.net.ipv4.ip_unprivileged_port_start = 0`), bukan di compose. Lihat [KELAYAKAN-2GB.md](KELAYAKAN-2GB.md#kendala-umum-docker-di-lxc). |
| Docker daemon tidak start, `overlay` atau `iptables` error | Modul kernel tidak ada di host | `[Proxmox]` bagian 1.4. Lihat log: `sudo journalctl -u docker -n 50 --no-pager`. |
| `apt update` menolak repo Docker (`resolute` tidak punya Release) | Repo belum mendukung rilis | Bagian 5.1: ganti `Suites:` ke codename yang didukung (`noble` atau `questing`) atau pasang `docker.io` dan `docker-compose-v2`. |
| fail2ban error di mailserver (`nft`/`iptables`, `Operation not permitted`) | Unprivileged LXC tidak mengizinkan nftables, atau modul belum dimuat | Cek: `sudo docker exec mailserver fail2ban-client status` dan `sudo docker compose logs mailserver \| grep -i fail2ban`. Muat modul di host (bagian 1.4). Bila tetap gagal: ubah `ENABLE_FAIL2BAN: 1` menjadi `0` di `docker-compose.yml`, lalu `sudo docker compose up -d mailserver`. Kompensasi: batasi port di firewall Proxmox, gunakan password kuat, dan pertimbangkan fail2ban di host sesuai [KEAMANAN.md](KEAMANAN.md). Cabut perubahan ini bila nanti dipindah ke VM. |
| Roundcube restart terus, log menyebut permission atau capability | Himpunan `cap_drop`/`cap_add` belum teruji runtime | Fallback di [KEAMANAN.md](KEAMANAN.md) (baris risiko `cap_drop` Roundcube): hapus blok `cap_drop` dan `cap_add` pada service `roundcube` di `docker-compose.yml`, lalu `sudo docker compose up -d roundcube` dan laporkan hasilnya. |
| Roundcube `unhealthy` | Header Host tidak cocok atau Apache belum siap | `sudo docker compose logs roundcube`. Tunggu `start_period` 90 detik. Pastikan `MAIL_HOSTNAME` benar. |
| Webmail `502` atau tidak terbuka | Roundcube belum siap atau Caddy tidak berjalan | `sudo docker compose ps`, `sudo docker compose logs caddy roundcube`. |
| Login webmail gagal "Connection to storage server failed" | Mailserver belum healthy atau sertifikat Let's Encrypt belum tersalin | `sudo docker compose logs mailserver`, jalankan `sudo scripts/sync-certs.sh`. |
| Port 25 keluar diblokir (`nc` timeout) | ISP atau jaringan memblokir | Minta ISP membuka port 25 keluar untuk IP ini atau gunakan relay SMTP resmi. Tanpa itu, surel keluar tidak terkirim. |
| Port 25 masuk tidak sampai | Port forwarding atau firewall | Uji dari luar jaringan: `nc -vz IP_PUBLIK 25`. Periksa router dan firewall Proxmox. |
| Sertifikat Let's Encrypt gagal (log Caddy: challenge failed) | DNS belum mengarah, port 80 tertutup, atau CAA melarang | `dig +short A mail.bengkayangkab.go.id`, cek port 80 dari luar, `dig +short CAA bengkayangkab.go.id`. Hindari mencoba berulang cepat (ada batas laju Let's Encrypt). |
| `sync-certs.sh` menolak menyalin sertifikat | `CADDY_TLS` bukan `internal`, tetapi sertifikat ACME belum terbit | Tunggu Caddy, baca `sudo docker compose logs caddy`. |
| Browser menolak karena HSTS setelah uji | `HSTS_MAX_AGE` terlalu besar saat sertifikat uji | Pakai `300` pada tahap uji, naikkan setelah Let's Encrypt aktif. |
| Memori habis (`Killed`, kontainer restart, `OOMKilled`) | ClamAV dan mailserver butuh RAM | `free -h`, `sudo docker stats --no-stream`, `sudo docker inspect -f '{{.State.OOMKilled}}' mailserver`. Pastikan RAM 4096 dan swap 2048. Bila masih kurang, `ENABLE_CLAMAV=0` dan `MEM_MAILSERVER=1024m` di `.env`, lalu `sudo docker compose up -d`. |
| Disk penuh | Log, image, backup | `df -h`, `sudo docker system df`, `sudo docker image prune`. Periksa juga `lvs` di Proxmox (bagian 1.1). |
| Panel admin: kolom Terpakai `?` dan Pemakaian "tidak diketahui" pada semua akun, ada banner "Laporan pemakaian ... belum ada" | Laporan `data/usage/usage-report.tsv` tidak pernah ditulis. Penyebab di versi lama: skrip laporan hanya dipasang oleh `user-patches.sh`, yang dijalankan DMS hanya saat kontainer mailserver DIBUAT. `git pull` lalu `docker compose up -d` tidak membuat ulang mailserver (definisinya tidak berubah), jadi skrip tidak pernah jalan. Selain itu jadwalnya lewat cron (keluarannya dibuang, gagal diam-diam) dan berkas ditaruh di `/var/mail` yang izinnya diatur DMS/Dovecot, dan laporan lebih tua dari 6 jam diabaikan tanpa tanda. Panel (UID 10001) tidak boleh membaca kotak surel vmail (0700), jadi tanpa laporan hasilnya "tidak diketahui" | `sudo scripts/setup.sh` (membuat `data/usage` 755), `sudo docker compose up -d --force-recreate mailserver admin`, tunggu 1 menit, lalu `sudo scripts/check-usage-report.sh`. Log: `sudo docker logs mailserver 2>&1 \| grep user-patches` dan `data/usage/usage-report.err`. Skrip pemeriksa memastikan laporan ada, berumur < 30 menit, mencantumkan semua akun, dan terbaca dari `admin-panel`; `healthcheck.sh` memanggilnya. Banner yang sama tampil di panel saat laporan hilang atau macet. |
| `permission denied` di log Caddy atau panel admin (`sudo docker compose logs --tail=100 caddy admin`), data tidak terbaca, setelah `chown -R` pada `/opt/mail` | `chown -R` menimpa pemilik `data/` (panel 10001, Roundcube 33, surel 5000, sisanya root). `setup.sh` versi lama hanya memperbaiki `data/admin` sebagai folder, bukan isinya | `sudo scripts/fix-permissions.sh` (rekursif, aman diulang, wajib root; `setup.sh` juga memanggilnya), lalu `sudo docker compose up -d --force-recreate caddy admin roundcube`. |
| `docker compose` memperingatkan `The "xxxx" variable is not set. Defaulting to a blank string` dan Caddy gagal memuat basic auth | Hash bcrypt di `ADMIN_BASIC_HASH` tidak dikutip. Tanda `$` dibaca compose sebagai variabel (mis. `$2a$14$...`). Mengisi kata sandi biasa (bukan hash) juga merusak Caddy | Bungkus hash dengan kutip tunggal: `ADMIN_BASIC_HASH='$2a$14$...'`. Cara paling aman: `sudo scripts/admin-basic-auth.sh` (mencetak hash valid dan bisa menulisnya ke `.env`), lalu `sudo docker compose up -d caddy`. Bila tidak ingin basic auth, kosongkan `ADMIN_BASIC_HASH`. |
| Panel admin menampilkan galat 500 atau "Terjadi galat internal." | Galat di aplikasi (sering izin `data/admin` atau `config/dms`) | `sudo docker compose logs --tail=100 admin` (ada traceback), lalu `sudo scripts/fix-permissions.sh` bila galatnya `PermissionError`. Lihat juga [MENGELOLA-AKUN.md](MENGELOLA-AKUN.md). |
| Surel keluar masuk spam | PTR, SPF, DKIM, DMARC belum benar | Bagian 10 dan 11, uji dengan mail-tester.com. |
| `setup.sh`: "Sertifikat belum tersedia" | Caddy belum menerbitkan sertifikat internal | `sudo docker compose logs caddy`, lalu jalankan ulang `sudo scripts/setup.sh`. |

---

## 16. Rollback

**Selama tahap uji (DNS belum diubah).** Tidak ada dampak ke pengguna. Hentikan atau hapus stack, atau ulang dari awal:

```bash
# [CT]
cd /opt/mail
sudo docker compose down              # hentikan, data di folder data/ tetap
# Hapus total data uji (HAPUS SEMUA surel di server baru):
# sudo docker compose down && sudo rm -rf data/ config/dms/postfix-accounts.cf
```

Pada Proxmox, buat snapshot atau backup CT 104 sebelum perubahan besar: `pct snapshot 104 sebelum-deploy` (pantau pemakaian thin pool, snapshot memakan ruang). Kembali ke snapshot: `pct rollback 104 sebelum-deploy`.

**Setelah pengalihan DNS.** Ikuti [MIGRASI-CUTOVER.md](MIGRASI-CUTOVER.md#8-rollback):
1. Kembalikan rekaman A, MX, dan TXT ke nilai lama di Zone Editor cPanel (TTL 300 detik, pulih dalam beberapa menit).
2. Kembalikan Email Routing cPanel ke "Local Mail Exchanger".
3. Surel yang sempat masuk ke server baru ditarik kembali dengan imapsync arah terbalik, atau dibaca lewat webmail baru sampai diperbaiki.
4. Server baru dipertahankan untuk diperbaiki.

**Bila server baru rusak.** Pulihkan dari backup:

```bash
# [CT]
cd /opt/mail
sudo env RESTORE_AGE_IDENTITY=/jalur/aman/kunci-backup.txt scripts/restore.sh backups/mail-AAAAMMDD-JJMMSS.tar.gz.age
sudo scripts/healthcheck.sh
```

Skrip meminta Anda mengetik `YA` sebelum menimpa data. Detail ada di [PINDAH-SERVER.md](PINDAH-SERVER.md).

**Mundur dari perubahan Docker/OS.** Docker dapat dihapus dengan `sudo apt purge docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin`. Folder `/opt/mail/data` tidak ikut terhapus.

---

<!-- panel-admin:mulai -->
## 17. Panel admin akun email

Panel web untuk admin email (tambah akun, reset password, cari alamat, lihat penyimpanan) berjalan di kontainer `admin-panel` dan dilayani Caddy di hostname sendiri. Pemakaian sehari-hari: [MENGELOLA-AKUN.md](MENGELOLA-AKUN.md#10-panel-admin-web). Model ancaman: [KEAMANAN.md](KEAMANAN.md#8-panel-admin-akun-email).

### 17.1 DNS

Tambahkan rekaman A untuk hostname panel ke IP server (sama seperti `mail`):

| Tipe | Nama | Nilai |
|---|---|---|
| A | admin-mail.bengkayangkab.go.id | IP_PUBLIK |

Let's Encrypt (HTTP-01) membutuhkan hostname ini dapat dijangkau dari internet di port 80 saat sertifikat diterbitkan, sehingga rekaman A harus mengarah ke IP publik server. Pembatasan `ADMIN_ALLOW` hanya berlaku pada situs HTTPS panel, dan tantangan ACME ditangani Caddy sebelum aturan itu (belum diuji di server ini, periksa log Caddy saat penerbitan pertama).

### 17.2 Variabel .env

```bash
# [CT]
nano .env
```

| Variabel | Arti |
|---|---|
| `ADMIN_HOSTNAME` | Hostname panel, bawaan `admin-mail.<DOMAIN>` |
| `ADMIN_ALLOW` | Daftar CIDR yang boleh membuka panel, dipisah spasi. Bawaan `0.0.0.0/0 ::/0` (terbuka untuk semua). Batasi bila ada IP tetap atau VPN, mis. `203.0.113.10/32 10.8.0.0/24`. Bila tidak ada (IP kantor dinamis), biarkan terbuka dan pakai lapisan di bawah |
| `ADMIN_BASIC_USER`, `ADMIN_BASIC_HASH` | Basic auth Caddy opsional di depan halaman login. Buat dengan `scripts/admin-basic-auth.sh`. Kosong = mati |
| `AUDIT_RETENTION_DAYS` | Umur audit (hari) sebelum dipangkas otomatis. Bawaan 365, 0 = tidak dipangkas |
| `ADMIN_TRUST_DAYS` | Masa "percayai perangkat ini" di login panel (bawaan 30 hari, 0 = fitur mati). Lihat KEAMANAN.md 9.1a |
| `ADMIN_SESSION_IDLE_MIN`, `ADMIN_SESSION_MAX_HOURS`, `ADMIN_ENROLL_MINUTES` | Batas sesi diam (20 menit), sesi total (8 jam), dan masa pendaftaran 2FA yang belum selesai (15 menit) |
| `MEM_ADMIN` | Batas memori kontainer, bawaan `96m` |
| `ADMIN_UID`, `ADMIN_GID` | Pemilik proses panel dan folder `data/admin`, bawaan `10001` |
| `DEFAULT_QUOTA_MB` | Kuota bawaan akun baru dan akun tanpa kuota sendiri (jadi `POSTFIX_MAILBOX_SIZE_LIMIT` di DMS), bawaan `50`. Jangan 0 |
| `ALERTS_ENABLED`, `ALERT_DISK_PERCENT`, `ALERT_CERT_DAYS`, `ALERT_BACKUP_MAX_HOURS`, `ALERT_REPEAT_HOURS` | Peringatan otomatis ke `ADMIN_EMAIL`: 1, 85 persen, 14 hari, 48 jam (0 mematikan), 24 jam. Lihat [migrasi 1.0.0](#migrasi-ke-100) |

Pemasangan lama yang `.env`-nya dibuat sebelum panel ada: salin blok "Panel admin" dari `.env.example` ke `.env`.

### 17.3 Bangun dan jalankan

```bash
# [CT]
cd /opt/mail
sudo scripts/setup.sh            # aman diulang: membuat data/admin (700) dan mengatur izin config/dms
sudo docker compose config -q
sudo docker compose up -d --build admin caddy
sudo docker compose ps admin caddy
```

`setup.sh` memanggil `scripts/fix-permissions.sh` (bisa juga dijalankan sendiri, rekursif dan idempoten): `data/admin` ke `ADMIN_UID:ADMIN_GID` (folder 700, berkas 600), `data/roundcube/db` ke 33:33, `data/caddy`, `data/certs`, `data/usage`, `data/mail-logs`, `backups`, `migration/logs` ke root (certs 700, usage 755), dan `data/mail-data` ke 5000:5000 (pengguna `docker`/vmail bawaan docker-mailserver v17). Skrip ini juga memberi UID panel izin tulis pada **folder** `config/dms` (lewat `setfacl` bila ada, jika tidak `chown` folder tanpa `-R`). Izin berkas di dalamnya tidak diubah. Panel perlu izin pada folder karena menulis berkas sementara lalu me-rename-nya agar penulisan berkas akun atomik.

### 17.4 Admin pertama dan 2FA

```bash
# [CT]
sudo docker compose exec -it admin python -m app.cli create-admin NAMA --role superadmin
```

Perintah itu hanya membuat akun. Buka `https://admin-mail.bengkayangkab.go.id`, isi nama dan password, **kosongkan kolom kode 2FA**, lalu daftarkan 2FA TOTP saat diminta (panel menampilkan kode QR untuk dipindai, dengan kunci teks sebagai cadangan). Simpan **kode pemulihan** yang ditampilkan sesudahnya. Bila ponsel dan kode pemulihan hilang, reset lewat superadmin lain di menu Admin, atau lewat CLI: `docker compose exec admin python -m app.cli reset-admin-totp NAMA` (admin lalu mendaftar ulang saat login berikutnya, tanpa token). Bila kontainer `admin` belum berjalan, ganti `exec` dengan `run --rm`. Risiko sisa: siapa pun yang tahu password sebelum admin mendaftar 2FA dapat mendaftar lebih dulu, lihat [KEAMANAN.md bagian 9.1](KEAMANAN.md#91-pendaftaran-2fa-saat-pertama-masuk-tanpa-token). Detail perintah: [MENGELOLA-AKUN.md](MENGELOLA-AKUN.md#admin-pertama-bootstrap).

Mode `CADDY_TLS=internal` menghasilkan sertifikat self-signed, dan browser akan memberi peringatan. Cookie sesi panel bertanda Secure, jadi panel tetap harus dibuka lewat HTTPS.

### 17.5 Batasi akses: IP allowlist atau VPN

> Kantor tanpa VPN dan dengan IP dinamis: biarkan `ADMIN_ALLOW` terbuka, lalu aktifkan basic auth Caddy (`scripts/admin-basic-auth.sh`), pakai hostname panel yang sulit ditebak, dan tinjau audit secara berkala. Penjelasan, mTLS, dan panduan DNS dinamis: [KEAMANAN.md bagian 9](KEAMANAN.md#9-penguatan-akses-panel-admin). Log dan retensinya: [bagian 10](KEAMANAN.md#10-retensi-log).

Panel mengelola semua akun email, jadi jangan dibiarkan terbuka ke seluruh internet. Pilihan, dari yang paling disarankan:

1. **VPN** ([WireGuard](https://www.wireguard.com/) atau [Tailscale](https://tailscale.com/)): admin tersambung ke VPN, lalu `ADMIN_ALLOW` diisi subnet VPN (mis. `10.8.0.0/24`). Panel tidak dapat dijangkau dari luar VPN.
2. **IP kantor**: `ADMIN_ALLOW=203.0.113.10/32` (IP publik tetap kantor).
3. Tanpa pembatasan: hanya untuk uji. Login dilindungi password dan TOTP, tetapi permukaan serangannya tetap terbuka.

Setelah mengubah `ADMIN_ALLOW`: `sudo docker compose up -d caddy`. Uji dari IP di luar daftar: harus menerima `403 Forbidden`. `ADMIN_ALLOW` memakai alamat TCP klien. Bila ada proxy atau NAT lain di depan Caddy yang menyembunyikan IP klien, nilainya keliru dan harus ditinjau dahulu.

### 17.6 Backup

`scripts/backup.sh` ikut mengarsipkan `data/admin` (`admins.json` berisi hash password dan rahasia TOTP admin, serta `audit.log`) bila folder itu ada, dan `scripts/restore.sh` mengembalikan izin 700 serta pemiliknya. Arsip tetap terenkripsi (age atau gpg).

### 17.7 Pemeriksaan

`sudo scripts/healthcheck.sh` memeriksa kontainer `admin-panel`, jawaban `/healthz` lewat Caddy, header `X-Robots-Tag`, dan laporan pemakaian (`scripts/check-usage-report.sh`: ada, berumur < 30 menit, mencantumkan semua akun). Setelah memperbarui repo yang mengubah `config/dms/`, buat ulang mailserver (`sudo docker compose up -d --force-recreate mailserver`) agar `user-patches.sh` berjalan lagi. Bila `ADMIN_ALLOW` tidak mencakup 127.0.0.1, jawaban 403 dianggap normal.

Pemecahan masalah singkat:

- Panel gagal menulis akun ("izin ditolak"): jalankan `sudo scripts/fix-permissions.sh` (atau ulang `sudo scripts/setup.sh`), atau periksa `ls -ld config/dms data/admin` (pemilik atau ACL harus UID `ADMIN_UID`).
- IP di log audit tampak `172.28.0.x`: header `X-Real-IP` dari Caddy tidak sampai. Periksa `TRUSTED_PROXY` dan Caddyfile.
<!-- panel-admin:selesai -->

---

## 18. Memperbarui deploy yang sudah berjalan

Untuk server yang sudah berjalan dan perlu mengambil perubahan terbaru repo (tema Roundcube, panel admin, skrip):

```bash
# [CT]
cd /opt/mail
sudo git pull origin main
sudo scripts/fix-permissions.sh                # pemilik dan izin folder data (aman diulang)
sudo docker compose config -q                  # periksa sintaks compose dan .env
sudo docker compose up -d --build              # bangun ulang image admin, terapkan perubahan compose
sudo docker compose up -d --force-recreate mailserver admin   # wajib bila berkas config/dms atau mount berubah
sudo docker compose ps
sudo docker compose logs --tail=50 mailserver admin           # cari galat, dan baris "user-patches: cert-sync berjalan"
sudo scripts/check-usage-report.sh             # laporan pemakaian panel: ada, segar, lengkap
sudo scripts/healthcheck.sh
```

Urutan ini juga dipakai untuk pembaruan ke versi 1.0.0 (lihat [catatan migrasi 1.0.0](#migrasi-ke-100)) dan 1.1.0 (lihat [catatan migrasi 1.1.0](#migrasi-ke-110)). Perubahan di server produksi dilakukan di `/opt/mail`.

**Kapan perlu `--force-recreate`.** Beberapa berkas dipasang ke kontainer sebagai berkas tunggal (bind mount satu berkas, mis. `config/caddy/Caddyfile`, `config/caddy/mta-sts.txt`, `config/roundcube/custom.inc.php`, `branding/favicon.ico`, `branding/watermark.html`, dan berkas di `config/dms/`). `git pull` mengganti berkas dengan berkas baru, sedangkan kontainer yang sedang berjalan masih memegang berkas lama. Bila setelah `git pull` perubahan tidak terlihat, buat ulang kontainer yang bersangkutan:

```bash
sudo docker compose up -d --force-recreate caddy        # Caddyfile atau mta-sts.txt berubah
sudo docker compose up -d --force-recreate roundcube    # custom.inc.php, branding, favicon, watermark
sudo docker compose up -d --force-recreate mailserver   # berkas config/dms (user-patches.sh, usage-report.sh, dovecot.cf, dst.)
```

Surel tidak hilang karena data ada di `data/`. Mailserver beberapa menit tidak melayani selama dibuat ulang.

**Variabel `.env` baru.** `.env` lama tidak diubah otomatis. Bandingkan dengan `.env.example` (blok "Panel admin" di dalamnya) dan tambahkan yang belum ada. Yang relevan untuk panel: `ADMIN_BASIC_USER` dan `ADMIN_BASIC_HASH` (basic auth Caddy opsional, buat dengan `scripts/admin-basic-auth.sh`), `AUDIT_RETENTION_DAYS`, `ADMIN_SESSION_IDLE_MIN`, `ADMIN_SESSION_MAX_HOURS`, `ADMIN_ENROLL_MINUTES`, dan `DEFAULT_QUOTA_MB`. Semuanya punya nilai bawaan, jadi tidak wajib diisi. Penjelasan ada di [bagian 17.2](#172-variabel-env). Setelah mengubah `.env`, jalankan `sudo docker compose up -d`.

**Tema Roundcube.** Perubahan di `branding/custom.css` dan `branding/custom.js` terbaca dari mount folder, jadi cukup muat ulang browser dengan Ctrl+F5 (cache browser bisa menahan berkas lama). Bila `branding/favicon.ico` atau `watermark.html` yang diganti, buat ulang kontainer `roundcube` seperti di atas.

**Pendaftaran 2FA admin.** Tanpa token pendaftaran: admin yang belum punya 2FA login dengan password dan kolom 2FA kosong, lalu mendaftar dengan QR (berlaku `ADMIN_ENROLL_MINUTES`, bawaan 15 menit). Admin yang sudah punya 2FA tidak terpengaruh, dan catatan lama yang membawa token otomatis dirapikan. Bila panel menjawab "Terjadi galat internal.", lihat `sudo docker compose logs admin` dan [MENGELOLA-AKUN.md](MENGELOLA-AKUN.md#panel-admin-tidak-bisa-masuk-terjadi-galat-internal).

### Migrasi ke 1.0.0

Dari versi sebelum 1.0.0 (baca juga [CHANGELOG.md](../CHANGELOG.md)):

1. Jalankan urutan perintah di atas. `docker compose up -d --force-recreate mailserver admin` **wajib**, karena mailserver mendapat mount baru (`./data/caddy:/caddy-data:ro`, `./backups:/backups:ro`, dan `./data/certs:/certs` kini dapat ditulis) dan skrip baru `cert-sync.sh` dan `stack-alerts.sh` hanya dipasang saat kontainer mulai. Mailserver beberapa menit tidak melayani selama dibuat ulang.
2. Variabel `.env` baru, semuanya opsional dan sudah ada di `.env.example`. `.env` lama tidak diubah otomatis, jadi tambahkan hanya bila ingin mengubah nilai bawaan:

   | Variabel | Bawaan | Arti |
   |---|---|---|
   | `ALERTS_ENABLED` | `1` | `0` mematikan semua peringatan otomatis |
   | `ALERT_DISK_PERCENT` | `85` | Peringatan bila disk data surel terpakai sebesar persen ini atau lebih |
   | `ALERT_CERT_DAYS` | `14` | Peringatan bila sertifikat berakhir dalam hari sebanyak ini |
   | `ALERT_BACKUP_MAX_HOURS` | `48` | Peringatan bila backup terbaru lebih tua dari jam sebanyak ini. `0` mematikan peringatan backup |
   | `ALERT_REPEAT_HOURS` | `24` | Jeda minimal sebelum peringatan yang sama dikirim ulang |

   Peringatan dikirim ke `ADMIN_EMAIL`, jadi pastikan alamat itu benar dan dapat menerima surel.
3. Sinkronisasi sertifikat kini otomatis tiap 10 menit. Hapus cron lama bila ada: `sudo rm -f /etc/cron.d/mail-certs`.
4. Berkas `VERSION` (isi `1.0.0`) dipasang ke kontainer admin dan versinya tampil di footer panel.
5. Backup terjadwal tetap perlu timer atau cron di host ([bagian 13](#13-backup-terjadwal)). Stack hanya memperingatkan bila backup basi, dan tidak membuat backup sendiri.

**Belum diuji.** Perintah di bagian ini ditulis dari konfigurasi repo dan belum dijalankan di server nyata.

### Migrasi ke 1.1.0

Dari 1.0.0 ke 1.1.0 (baca juga [CHANGELOG.md](../CHANGELOG.md) dan [PENSIUN-DAN-ARSIP.md](PENSIUN-DAN-ARSIP.md)). Di server produksi (`/opt/mail`):

```bash
# [CT]
cd /opt/mail
sudo git pull origin main
sudo scripts/fix-permissions.sh                          # membuat data/mailops, data/archive, data/pensiun dengan izin yang benar
sudo docker compose config -q
sudo docker compose up -d --build admin                  # bangun ulang panel (kode baru, bup-kategori.json)
sudo docker compose up -d --force-recreate mailserver    # WAJIB, lihat di bawah
sudo docker compose ps
sudo docker compose logs --tail=80 mailserver admin      # cari "pekerja arsip dan pembersihan" dan "login terakhir dikumpulkan"
sudo scripts/healthcheck.sh
```

1. **Mengapa `--force-recreate mailserver` wajib.** `user-patches.sh` berubah (memasang tiga pekerja baru), tiga skrip baru dipasang sebagai berkas tunggal (`lastlogin-report.sh`, `mailops-worker.sh`, `pensiun-digest.sh`), ada mount baru (`./data/mailops`, `./data/archive`, `./data/pensiun`), dan ada variabel lingkungan baru. Semuanya hanya berlaku saat kontainer dibuat. **Sampai mailserver dibuat ulang**: pembersihan dan arsip tidak berjalan (permintaan hapus menumpuk di `data/mailops/req` dan halaman Arsip & pembersihan menampilkan "laporan belum ada"), login terakhir tidak dikumpulkan (kolom tetap "-" dan filter Tidak aktif "tidak diketahui") dan ringkasan bulanan tidak dikirim. Panel tetap berjalan, dan data surel tidak dihapus (aman). Mailserver beberapa menit tidak melayani selama dibuat ulang. Surel aman karena data ada di `data/`.
2. **Variabel `.env` baru**, semuanya opsional dan ada di `.env.example`. `.env` lama tidak diubah otomatis:

   | Variabel | Bawaan | Arti |
   |---|---|---|
   | `PENSIUN_WARN_MONTHS` | `3` | Jendela "pensiun segera" (bulan) |
   | `PENSIUN_CONTRACT_WARN_DAYS` | `60` | Jendela "kontrak segera" (hari) |
   | `PENSIUN_CONVENTION` | `akhir_bulan` | `akhir_bulan` atau `tanggal_lahir` |
   | `PENSIUN_DIGEST_ENABLED` | `1` | `0` mematikan surel ringkasan bulanan |
   | `PENSIUN_DIGEST_DAY` | `1` | Tanggal kirim ringkasan (1 sampai 28) |
   | `INACTIVE_DAYS` | `180` | Batas akun Tidak aktif (hari) |
   | `LASTLOGIN_COLLECT` | `1` | `0` mematikan pengumpul login terakhir |
   | `MAILBOX_PURGE_ENABLED` | `1` | `0` mengembalikan perilaku 1.0 |
   | `MAILBOX_PURGE_GRACE_DAYS` | `30` | Jeda sebelum data surel akun terhapus dibersihkan (hari) |
   | `ARCHIVE_ENCRYPTION` | `auto` | `auto` atau `off` |

3. **Perubahan perilaku hapus akun.** Menghapus akun lewat panel kini menjadwalkan penghapusan data kotak surelnya setelah `MAILBOX_PURGE_GRACE_DAYS` hari (bawaan 30). Di 1.0.0 data dibiarkan di disk. Untuk kembali ke perilaku 1.0 isi `MAILBOX_PURGE_ENABLED=0` di `.env` lalu `sudo docker compose up -d`. Dalam mode itu hanya arsip yang masih bisa diminta, dan data surel tetap dibersihkan manual.
4. **Akun yang dihapus di 1.0.0** meninggalkan data yatim di `data/mail-data/<domain>/<lokal>`. Data itu **tidak dibersihkan otomatis** (tidak pernah ada permintaan hapus untuk akun tersebut). Periksa dan bersihkan manual bila perlu.
5. Data pegawai kosong sampai diisi (panel atau impor CSV, [PENSIUN-DAN-ARSIP.md](PENSIUN-DAN-ARSIP.md#6-impor-csv)). Filter Tidak aktif baru bermakna penuh setelah data login terkumpul `INACTIVE_DAYS` hari, kecuali log lama masih ada.
6. Pantau `data/archive` ([PEMELIHARAAN, bagian 5a](PEMELIHARAAN-JANGKA-PANJANG.md#5a-pertumbuhan-data-arsip)).
7. Uji di server: hapus satu akun percobaan dengan arsip dicentang, periksa halaman **Arsip & pembersihan**, batalkan, dan periksa `data/archive`. Untuk menguji penghapusan sungguhan, set `MAILBOX_PURGE_GRACE_DAYS=0` sementara dan hapus akun percobaan saja.

**Belum diuji.** Seluruh langkah ini ditulis dari konfigurasi dan kode repo. Belum pernah dijalankan dengan Docker, DMS, Dovecot 2.4, `age`, atau `gpg` sungguhan.
