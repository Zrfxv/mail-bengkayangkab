# Server Email bengkayangkab.go.id

Stack email siap deploy di Docker untuk domain `bengkayangkab.go.id` dengan host `mail.bengkayangkab.go.id`.
Produksi: Ubuntu 26.04 di container LXC Proxmox (CT 104, unprivileged dengan nesting dan keyctl), RAM 4 GB, swap 2 GB, disk 50 GB, Docker Compose di `/opt/mail`. Minimum yang masih jalan: RAM 2 GB tanpa ClamAV (lihat [catatan LXC](#proxmox-lxc-nesting-dan-keyctl)).

Versi saat ini: **1.0.0** (berkas `VERSION`, tampil di footer panel admin).

## Komponen

| Layanan | Image | Fungsi |
|---|---|---|
| mailserver | docker-mailserver | SMTP, IMAP, Rspamd, DKIM, fail2ban, sieve |
| roundcube | roundcube/roundcubemail | Webmail (skin Elastic, lambang `branding/Lambang_Kabupaten_Bengkayang.png`) |
| caddy | caddy | HTTPS otomatis untuk webmail dan panel admin |
| admin | dibangun dari `admin/` (Python, tanpa dependensi) | Panel web untuk mengelola akun email dan admin: tambah, reset password, cari, kuota, pemakaian disk, pembatasan, 2FA |

```
Internet --80/443--> [Caddy] --> [Roundcube] --IMAP/SMTP (jaringan internal)--+
Internet --25/465/587/993-----------------------------------> [mailserver] <--+
                                   Caddy menyimpan sertifikat -> config/dms/cert-sync.sh (otomatis, di dalam mailserver) -> mailserver
```

ClamAV mati di host 2 GB dan otomatis hidup di host 4 GB atau lebih (`scripts/setup.sh`, atau `ENABLE_CLAMAV` di `.env`). Alasan pemilihan stack ini ada di [docs/KELAYAKAN-2GB.md](docs/KELAYAKAN-2GB.md).

## Versi 1.1

Versi 1.1.0 menambah data pegawai dan status pensiun (BUP sesuai jabatan, hanya penanda), filter akun Tidak aktif dengan login terakhir yang diperbaiki, impor CSV, arsip opsional dan pembersihan nyata kotak surel akun yang dihapus, serta ringkasan bulanan. Rincian, sumber BUP, dan bagian yang belum terverifikasi: [docs/PENSIUN-DAN-ARSIP.md](docs/PENSIUN-DAN-ARSIP.md). Petunjuk pembaruan dari 1.0.0: [migrasi ke 1.1.0](docs/PANDUAN-DEPLOY.md#migrasi-ke-110). **Menghapus akun kini menjadwalkan penghapusan data surelnya setelah 30 hari** (`MAILBOX_PURGE_ENABLED=0` mengembalikan perilaku 1.0).

## Versi stabil 1.0

Rilis 1.0.0 adalah versi stabil: seluruh fungsi setara pengelolaan email cPanel dan tidak ada pembaruan aplikasi yang direncanakan dalam waktu dekat. Yang berubah dibanding versi sebelumnya ada di [CHANGELOG.md](CHANGELOG.md), hasil audit keamanan dan keandalan di [docs/AUDIT-1.0.md](docs/AUDIT-1.0.md), dan cara merawatnya jangka panjang di [docs/PEMELIHARAAN-JANGKA-PANJANG.md](docs/PEMELIHARAAN-JANGKA-PANJANG.md).

### Fitur

- Email lengkap: SMTP (25, 465, 587), IMAP (993), Rspamd, DKIM, SPF, DMARC, MTA-STS, fail2ban, sieve, ClamAV opsional (aktif di host 4 GB).
- Webmail Roundcube (skin Elastic, lambang Kabupaten Bengkayang, mode terang dan gelap, responsif untuk ponsel) dengan indikator kuota penyimpanan.
- Panel admin akun: tambah, cari, hapus, ganti password, kuota (bawaan 50 MB), alias, DKIM, pemakaian disk, pembatasan kirim, terima, dan login, penangguhan otomatis akun pengirim tidak wajar, antrean tahan, log audit.
- Kelola admin panel: peran superadmin dan helpdesk, 2FA TOTP dengan QR, perangkat tepercaya, ubah peran, reset password (tampil sekali), reset 2FA, cabut perangkat, nonaktifkan, dan hapus dengan konfirmasi nama. Pengaman: tidak dapat menghapus, menurunkan, atau menonaktifkan diri sendiri, dan superadmin aktif terakhir dilindungi.
- HTTPS otomatis (Let's Encrypt) dan sinkron sertifikat ke mailserver otomatis tiap 10 menit, tanpa cron.
- Peringatan otomatis ke `ADMIN_EMAIL` tiap 15 menit: disk hampir penuh, sertifikat hampir habis, dan backup basi.
- Data pegawai di panel (nama, NIP, tanggal lahir, jenis, kategori jabatan): status pensiun berdasarkan BUP sesuai jabatan, kontrak berakhir, impor CSV, halaman **Pensiun**, dan ringkasan bulanan ke `ADMIN_EMAIL` (1.1). Akun pensiun hanya ditandai, tidak ditangguhkan.
- Filter akun **Tidak aktif** dengan login terakhir dari `mail.log` (1.1).
- Hapus akun dengan arsip opsional (`data/archive`) dan pembersihan data surel setelah masa tenggang, dapat dibatalkan (1.1).
- Backup terenkripsi dengan kunci publik (age atau gpg), restore, dan migrasi bertahap dari cPanel dengan imapsync.

### Checklist operasional

| Kapan | Apa | Panduan |
|---|---|---|
| Sekali, sebelum produksi | Pasang unattended-upgrades di Ubuntu | [PEMELIHARAAN, bagian 1](docs/PEMELIHARAAN-JANGKA-PANJANG.md#1-pembaruan-keamanan-otomatis-ubuntu-unattended-upgrades) |
| Sekali | Pasang jadwal backup di host (cron atau systemd timer). Stack hanya memperingatkan bila backup basi, tidak membuatnya | [PANDUAN-DEPLOY, bagian 13](docs/PANDUAN-DEPLOY.md#13-backup-terjadwal) |
| Sekali | Simpan kunci privat backup offline di dua tempat, salin backup ke luar server | [PINDAH-SERVER.md](docs/PINDAH-SERVER.md) |
| Saat pindah server atau CT | Backup akhir, restore di server bersih, atau vzdump CT, lalu alihkan DNS | [PINDAH-SERVER.md](docs/PINDAH-SERVER.md) |
| Saat IP publik berganti | TTL, PTR, SPF, rekaman A, port forwarding, verifikasi | [GANTI-IP-PUBLIK.md](docs/GANTI-IP-PUBLIK.md) |
| Sekali | Batasi panel admin ke IP kantor atau VPN (`ADMIN_ALLOW`), pastikan `ADMIN_EMAIL` kotak surel yang dibaca | [PANDUAN-DEPLOY, bagian 17](docs/PANDUAN-DEPLOY.md#17-panel-admin-akun-email) |
| Saat cutover | PTR (reverse DNS) untuk `36.67.17.107`, DNS dan MX, lalu Let's Encrypt | [DNS-PINDAH-RECORD.md](docs/DNS-PINDAH-RECORD.md), [MIGRASI-CUTOVER.md](docs/MIGRASI-CUTOVER.md) |
| Setelah cutover | Jalankan daftar uji | [UJI-SETELAH-CUTOVER.md](docs/UJI-SETELAH-CUTOVER.md) |
| Bulanan | Kesehatan kontainer, disk, sertifikat, backup, antrean, audit | [PEMELIHARAAN, bagian 3](docs/PEMELIHARAAN-JANGKA-PANJANG.md#3-checklist-bulanan) |
| Kuartalan | Uji pemulihan backup, pembaruan Docker Engine dan image, tinjau admin | [PEMELIHARAAN, bagian 8](docs/PEMELIHARAAN-JANGKA-PANJANG.md#8-checklist-kuartalan) |
| Saat surel peringatan datang | Disk, sertifikat, atau backup | [PEMELIHARAAN, bagian 7](docs/PEMELIHARAAN-JANGKA-PANJANG.md#7-bila-peringatan-admin_email-datang) |

### Deploy dan pembaruan

Di server produksi (`/opt/mail`):

```bash
cd /opt/mail
sudo git pull origin main
sudo scripts/fix-permissions.sh
sudo docker compose up -d --build
sudo docker compose up -d --force-recreate mailserver admin
sudo docker compose ps
sudo docker compose logs --tail=50 mailserver admin
sudo scripts/healthcheck.sh
```

Mailserver tidak melayani beberapa menit selama dibuat ulang. Surel aman karena data ada di `data/`.

### Migrasi ke 1.0.0: variabel `.env` baru

Semua opsional dan memakai nilai bawaan bila tidak ada di `.env` (contoh dan komentar ada di `.env.example`):

| Variabel | Bawaan | Arti |
|---|---|---|
| `ALERTS_ENABLED` | `1` | `0` mematikan semua peringatan otomatis |
| `ALERT_DISK_PERCENT` | `85` | Batas pemakaian disk (persen) |
| `ALERT_CERT_DAYS` | `14` | Peringatan bila sertifikat berakhir dalam hari sebanyak ini |
| `ALERT_BACKUP_MAX_HOURS` | `48` | Batas umur backup terbaru (jam), `0` mematikan |
| `ALERT_REPEAT_HOURS` | `24` | Jeda pengulangan peringatan yang sama |

Mount baru mailserver (`./data/caddy:/caddy-data:ro`, `./backups:/backups:ro`, dan `./data/certs:/certs` rw) hanya aktif setelah kontainer dibuat ulang, jadi `--force-recreate mailserver admin` wajib. Rincian: [PANDUAN-DEPLOY, migrasi ke 1.0.0](docs/PANDUAN-DEPLOY.md#migrasi-ke-100).

## Mulai cepat

Panduan lengkap dari container Proxmox, Docker, sampai deploy: [docs/PANDUAN-DEPLOY.md](docs/PANDUAN-DEPLOY.md). Ringkasannya:

```bash
git clone <url-repo> mail && cd mail
sudo scripts/setup.sh            # membuat .env, menjalankan stack, membuat DKIM
nano .env                        # isi OLD_IMAP_HOST dan ADMIN_EMAIL
cp migration/accounts.csv.example migration/accounts.csv   # isi akun yang dipilih
scripts/add-accounts-from-csv.sh # buat akun di server baru
```

Server baru dapat disiapkan dan diuji lebih dulu sementara cPanel tetap melayani email. DNS `mail` baru dialihkan setelah migrasi selesai dan webmail terverifikasi. Langkah lengkap: [docs/MIGRASI-CUTOVER.md](docs/MIGRASI-CUTOVER.md).

## Skrip

| Skrip | Fungsi |
|---|---|
| `scripts/setup.sh` | Setup awal, .env, DKIM, daftar rekaman DNS |
| `scripts/add-accounts-from-csv.sh` | Buat akun dari CSV (`--dry-run` tersedia) |
| `scripts/migrate-imapsync.sh` | Migrasi dari cPanel: `initial`, `delta`, `final` |
| `scripts/sync-certs.sh` | Salin sertifikat Caddy ke mailserver sekali (dipakai `setup.sh`). Selanjutnya otomatis, tanpa cron |
| `scripts/fix-permissions.sh` | Pulihkan pemilik dan izin folder data |
| `scripts/check-usage-report.sh` | Periksa laporan pemakaian untuk panel |
| `scripts/print-dns.sh` | Cetak rekaman DNS yang perlu dibuat |
| `scripts/admin-basic-auth.sh` | Buat hash basic auth opsional untuk panel |
| `scripts/backup.sh`, `scripts/restore.sh` | Backup terenkripsi (age atau gpg) dan pemulihan |
| `scripts/healthcheck.sh` | Cek kesehatan stack (termasuk panel admin) |
| `scripts/archive-seal.sh` | Enkripsi arsip kotak surel yang masih polos di `data/archive` (1.1) |

## Dokumen

- [Panduan deploy lengkap (Proxmox LXC, Docker, deploy, DNS, backup)](docs/PANDUAN-DEPLOY.md)
- [Pemeliharaan jangka panjang: pembaruan OS dan image, checklist, backup, peringatan](docs/PEMELIHARAAN-JANGKA-PANJANG.md)
- [Catatan perubahan](CHANGELOG.md)
- [Audit 1.0: temuan dan perbaikan](docs/AUDIT-1.0.md)
- [Kelayakan RAM 2 GB dan 4 GB, LXC, dan pemilihan stack](docs/KELAYAKAN-2GB.md)
- [Mengelola akun email (panel web, tambah, ganti password, hapus, kuota, alias, DKIM)](docs/MENGELOLA-AKUN.md)
- [Memasang panel admin akun email: bootstrap, 2FA (QR), IP allowlist](docs/PANDUAN-DEPLOY.md#17-panel-admin-akun-email)
- [Menarik surel dari cPanel lama, langkah demi langkah (imapsync)](docs/MIGRASI-IMAPSYNC-LANGKAH.md)
- [Migrasi dan cutover bertahap, rollback](docs/MIGRASI-CUTOVER.md)
- [Audit keamanan, risiko sisa, dan verifikasi](docs/KEAMANAN.md)
- [DNS, TLS, MTA-STS, dan keamanan jaringan](docs/DNS-DAN-KEAMANAN.md)
- [Memindahkan rekaman DNS ke server baru: tabel nilai, sumber, kolom cPanel, verifikasi (`scripts/print-dns.sh`)](docs/DNS-PINDAH-RECORD.md)
- [Daftar uji setelah cutover: Gmail, open relay (swaks), pembatasan akun, penangguhan otomatis, banner Roundcube](docs/UJI-SETELAH-CUTOVER.md)
- [Penangguhan dan pembatasan akun yang mengirim spam](docs/AKUN-SPAM.md)
- [Pensiun, akun tidak aktif, arsip, dan pembersihan kotak surel (1.1)](docs/PENSIUN-DAN-ARSIP.md)
- [Antrean tahan: memeriksa surel keluar yang ditahan](docs/ANTREAN-TAHAN.md)
- [Mailcow dibandingkan dengan stack ini](docs/MAILCOW-VS-STACK-INI.md)
- [Memperbarui deploy yang sudah berjalan](docs/PANDUAN-DEPLOY.md#18-memperbarui-deploy-yang-sudah-berjalan)
- [Pindah server, backup terjadwal, restore, pindah CT Proxmox](docs/PINDAH-SERVER.md)
- [Mengganti IP publik (server tetap): DNS, SPF, PTR, port forwarding, verifikasi](docs/GANTI-IP-PUBLIK.md)
- [Logo, tema, dan pratinjau](branding/README.md)

## Proxmox LXC: nesting dan keyctl

Produksi memakai container unprivileged (CT 104, lihat [panduan deploy](docs/PANDUAN-DEPLOY.md#1-persiapan-di-proxmox)). Docker memerlukan `nesting` dan `keyctl`. Di wizard container unprivileged keduanya dapat dicentang. Bila belum aktif:

1. Lewat web Proxmox: pilih container, Options > Features > Edit, centang Nesting dan keyctl, OK.
2. Atau di shell host Proxmox: `pct set <CTID> --features nesting=1,keyctl=1`.
3. Mulai ulang container: `pct reboot <CTID>` (perubahan fitur baru berlaku setelah restart).
4. Di dalam container, uji: `docker run --rm hello-world`.

Container privileged tidak dipakai: root di dalam container sama dengan root di host, sehingga isolasinya lebih lemah. Pada container privileged kotak Nesting abu-abu di wizard dan harus diaktifkan setelah container dibuat. Perbandingan, risiko, dan pemecahan masalah ada di [docs/KELAYAKAN-2GB.md](docs/KELAYAKAN-2GB.md#pengaturan-lxc-proxmox).

## Keamanan

Semua rahasia hanya ada di `.env` (diabaikan git, izin 600). Jangan commit `.env`, `migration/accounts.csv`, atau folder `data/` dan `backups/`. Backup selalu terenkripsi dengan kunci publik, kunci privatnya disimpan offline. Versi image dipatok ke tag persis (Roundcube 1.7.7, docker-mailserver 17.0.0, Caddy 2.11.9) dan perlu diperbarui rutin ([prosedur](docs/PEMELIHARAAN-JANGKA-PANJANG.md#2-memperbarui-image-docker)). Audit lengkap: [docs/KEAMANAN.md](docs/KEAMANAN.md) dan [docs/AUDIT-1.0.md](docs/AUDIT-1.0.md).
