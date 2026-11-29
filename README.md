# Server Email bengkayangkab.go.id

Stack email siap deploy di Docker untuk domain `bengkayangkab.go.id` dengan host `mail.bengkayangkab.go.id`.
Dirancang untuk Ubuntu, RAM 2 GB, disk 50 GB (container LXC privileged di Proxmox, lihat [catatan LXC](#proxmox-lxc-privileged-nesting-dan-keyctl)).

## Komponen

| Layanan | Image | Fungsi |
|---|---|---|
| mailserver | docker-mailserver | SMTP, IMAP, Rspamd, DKIM, fail2ban, sieve |
| roundcube | roundcube/roundcubemail | Webmail (skin Elastic, lambang `branding/Lambang_Kabupaten_Bengkayang.png`) |
| caddy | caddy | HTTPS otomatis untuk webmail |

```
Internet --80/443--> [Caddy] --> [Roundcube] --IMAP/SMTP (jaringan internal)--+
Internet --25/465/587/993-----------------------------------> [mailserver] <--+
                                   Caddy menyimpan sertifikat -> scripts/sync-certs.sh -> mailserver
```

ClamAV dimatikan secara default untuk menghemat RAM. Alasan pemilihan stack ini ada di [docs/KELAYAKAN-2GB.md](docs/KELAYAKAN-2GB.md).

## Mulai cepat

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
| `scripts/backup.sh`, `scripts/restore.sh` | Backup dan pemulihan |
| `scripts/healthcheck.sh` | Cek kesehatan stack |

## Dokumen

- [Kelayakan 2 GB dan pemilihan stack](docs/KELAYAKAN-2GB.md)
- [Migrasi dan cutover bertahap, rollback](docs/MIGRASI-CUTOVER.md)
- [DNS, TLS, dan keamanan](docs/DNS-DAN-KEAMANAN.md)
- [Pindah server, backup terjadwal](docs/PINDAH-SERVER.md)
- [Logo, tema, dan pratinjau](branding/README.md)

## Proxmox LXC: privileged, nesting, dan keyctl

Container dibuat privileged (kotak Unprivileged tidak dicentang). Pada wizard pembuatan, kotak Nesting menjadi abu-abu dan mati bila Unprivileged tidak dicentang, sehingga fitur ini harus diaktifkan setelah container dibuat. Docker memerlukan `nesting` dan `keyctl`:

1. Lewat web Proxmox: pilih container, Options > Features > Edit, centang Nesting dan keyctl, OK.
2. Atau di shell host Proxmox: `pct set <CTID> --features nesting=1,keyctl=1`.
3. Mulai ulang container: `pct reboot <CTID>` (perubahan fitur baru berlaku setelah restart).
4. Di dalam container, uji: `docker run --rm hello-world`.

Container privileged berarti root di dalam container sama dengan root di host, sehingga isolasinya lebih lemah. Pilihan yang lebih aman adalah container unprivileged dengan nesting dan keyctl, atau VM. Detail, risiko, dan pemecahan masalah ada di [docs/KELAYAKAN-2GB.md](docs/KELAYAKAN-2GB.md#pengaturan-lxc-proxmox).

## Keamanan

Semua rahasia hanya ada di `.env` (diabaikan git). Jangan commit `.env`, `migration/accounts.csv`, atau folder `data/` dan `backups/`.
