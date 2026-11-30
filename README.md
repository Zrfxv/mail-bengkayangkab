# Server Email bengkayangkab.go.id

Stack email siap deploy di Docker untuk domain `bengkayangkab.go.id` dengan host `mail.bengkayangkab.go.id`.
Dirancang untuk Ubuntu, RAM 2 GB (disarankan 4 GB), disk 50 GB (container LXC di Proxmox, unprivileged atau privileged, lihat [catatan LXC](#proxmox-lxc-privileged-nesting-dan-keyctl)).

## Komponen

| Layanan | Image | Fungsi |
|---|---|---|
| mailserver | docker-mailserver | SMTP, IMAP, Rspamd, DKIM, fail2ban, sieve |
| roundcube | roundcube/roundcubemail | Webmail (skin Elastic, lambang `branding/Lambang_Kabupaten_Bengkayang.png`) |
| caddy | caddy | HTTPS otomatis untuk webmail dan panel admin |
| admin | dibangun dari `admin/` (Python, tanpa dependensi) | Panel web untuk mengelola akun email: tambah, reset password, cari, kuota, pemakaian disk |

```
Internet --80/443--> [Caddy] --> [Roundcube] --IMAP/SMTP (jaringan internal)--+
Internet --25/465/587/993-----------------------------------> [mailserver] <--+
                                   Caddy menyimpan sertifikat -> scripts/sync-certs.sh -> mailserver
```

ClamAV mati di host 2 GB dan otomatis hidup di host 4 GB atau lebih (`scripts/setup.sh`, atau `ENABLE_CLAMAV` di `.env`). Alasan pemilihan stack ini ada di [docs/KELAYAKAN-2GB.md](docs/KELAYAKAN-2GB.md).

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
| `scripts/sync-certs.sh` | Salin sertifikat Caddy ke mailserver |
| `scripts/backup.sh`, `scripts/restore.sh` | Backup terenkripsi (age atau gpg) dan pemulihan |
| `scripts/healthcheck.sh` | Cek kesehatan stack (termasuk panel admin) |

## Dokumen

- [Panduan deploy lengkap (Proxmox LXC, Docker, deploy, DNS, backup)](docs/PANDUAN-DEPLOY.md)
- [Kelayakan 2 GB dan pemilihan stack](docs/KELAYAKAN-2GB.md)
- [Mengelola akun email (panel web, tambah, ganti password, hapus, kuota, alias, DKIM)](docs/MENGELOLA-AKUN.md)
- [Memasang panel admin akun email: bootstrap, 2FA (QR), IP allowlist](docs/PANDUAN-DEPLOY.md#17-panel-admin-akun-email)
- [Menarik surel dari cPanel lama, langkah demi langkah (imapsync)](docs/MIGRASI-IMAPSYNC-LANGKAH.md)
- [Migrasi dan cutover bertahap, rollback](docs/MIGRASI-CUTOVER.md)
- [Audit keamanan, risiko sisa, dan verifikasi](docs/KEAMANAN.md)
- [DNS, TLS, MTA-STS, dan keamanan jaringan](docs/DNS-DAN-KEAMANAN.md)
- [Memindahkan rekaman DNS ke server baru: tabel nilai, sumber, kolom cPanel, verifikasi (`scripts/print-dns.sh`)](docs/DNS-PINDAH-RECORD.md)
- [Daftar uji setelah cutover: Gmail, open relay (swaks), pembatasan akun, penangguhan otomatis, banner Roundcube](docs/UJI-SETELAH-CUTOVER.md)
- [Mailcow dibandingkan dengan stack ini](docs/MAILCOW-VS-STACK-INI.md)
- [Memperbarui deploy yang sudah berjalan](docs/PANDUAN-DEPLOY.md#18-memperbarui-deploy-yang-sudah-berjalan)
- [Pindah server, backup terjadwal](docs/PINDAH-SERVER.md)
- [Logo, tema, dan pratinjau](branding/README.md)

## Proxmox LXC: privileged, nesting, dan keyctl

Container dapat dibuat unprivileged (dipakai CT 104, lihat [panduan deploy](docs/PANDUAN-DEPLOY.md#1-persiapan-di-proxmox)) atau privileged. Pada container privileged, di wizard pembuatan, kotak Nesting menjadi abu-abu dan mati bila Unprivileged tidak dicentang, sehingga fitur ini harus diaktifkan setelah container dibuat. Docker memerlukan `nesting` dan `keyctl`:

1. Lewat web Proxmox: pilih container, Options > Features > Edit, centang Nesting dan keyctl, OK.
2. Atau di shell host Proxmox: `pct set <CTID> --features nesting=1,keyctl=1`.
3. Mulai ulang container: `pct reboot <CTID>` (perubahan fitur baru berlaku setelah restart).
4. Di dalam container, uji: `docker run --rm hello-world`.

Container privileged berarti root di dalam container sama dengan root di host, sehingga isolasinya lebih lemah. Pilihan yang lebih aman adalah container unprivileged dengan nesting dan keyctl, atau VM. Detail, risiko, dan pemecahan masalah ada di [docs/KELAYAKAN-2GB.md](docs/KELAYAKAN-2GB.md#pengaturan-lxc-proxmox).

## Keamanan

Semua rahasia hanya ada di `.env` (diabaikan git, izin 600). Jangan commit `.env`, `migration/accounts.csv`, atau folder `data/` dan `backups/`. Backup selalu terenkripsi dengan kunci publik, kunci privatnya disimpan offline. Versi image dipatok ke tag persis (Roundcube 1.7.7, docker-mailserver 17.0.0, Caddy 2.11.9) dan perlu diperbarui rutin. Audit lengkap: [docs/KEAMANAN.md](docs/KEAMANAN.md).
