# DNS, TLS, dan keamanan

Audit keamanan lengkap, daftar periksa, dan perintah verifikasi ada di [KEAMANAN.md](KEAMANAN.md).

## Prasyarat jaringan

- Port 25 masuk dan keluar harus terbuka. Banyak penyedia memblokir port 25 keluar. Pastikan dengan: `nc -vz gmail-smtp-in.l.google.com 25` dari server.
- IP publik statis. Minta penyedia IP/ISP membuat PTR (rDNS): `IP -> mail.bengkayangkab.go.id`. Tanpa PTR yang cocok, surel keluar sering masuk spam.
- Domain `.go.id`: pengelolaan NS lewat registrar yang ditunjuk. Rekaman A, MX, TXT diubah di tempat DNS aktif (saat ini cPanel).

## Rekaman DNS (contoh)

Ganti `IP_PUBLIK` dengan IP server baru.

Tabel dengan sumber nilai, kolom Zone Editor cPanel, dan cara verifikasi ada di [DNS-PINDAH-RECORD.md](DNS-PINDAH-RECORD.md). Semua nilai dapat dicetak dengan `scripts/print-dns.sh`.

| Tipe | Nama | Nilai |
|---|---|---|
| A | mail.bengkayangkab.go.id | IP_PUBLIK |
| MX | bengkayangkab.go.id | 10 mail.bengkayangkab.go.id. |
| TXT | bengkayangkab.go.id | `v=spf1 mx a:mail.bengkayangkab.go.id ~all` |
| TXT | mail._domainkey.bengkayangkab.go.id | isi dari kunci publik DKIM (lihat bawah) |
| TXT | _dmarc.bengkayangkab.go.id | `v=DMARC1; p=none; rua=mailto:postmaster@bengkayangkab.go.id` |
| A | mta-sts.bengkayangkab.go.id | IP_PUBLIK |
| A | admin-mail.bengkayangkab.go.id | IP_PUBLIK (panel admin akun, lihat [PANDUAN-DEPLOY.md](PANDUAN-DEPLOY.md#17-panel-admin-akun-email)) |
| TXT | _mta-sts.bengkayangkab.go.id | `v=STSv1; id=20261129000000` (ubah `id` setiap kebijakan berubah) |
| TXT | _smtp._tls.bengkayangkab.go.id | `v=TLSRPTv1; rua=mailto:postmaster@bengkayangkab.go.id` |
| CAA | bengkayangkab.go.id | `0 issue "letsencrypt.org"` (juga `0 iodef "mailto:postmaster@bengkayangkab.go.id"`) |
| PTR | IP_PUBLIK | mail.bengkayangkab.go.id (diminta ke penyedia) |

Kunci publik DKIM dibuat oleh `scripts/setup.sh` dan berada di `config/dms/rspamd/dkim/` (file `*.public.dns.txt`). Bila tidak ditemukan, jalankan: `docker exec mailserver setup config dkim domain bengkayangkab.go.id selector mail`. Di cPanel, nilai TXT panjang dapat dimasukkan sebagai satu string.

### Rencana pengetatan SPF dan DMARC

DMARC kini didefinisikan RFC 9989 (menggantikan RFC 7489), rekaman `v=DMARC1` tetap sama.

1. Minggu 1 sampai 4: `p=none` dengan `rua`. Baca laporan agregat, pastikan semua pengirim sah (server ini, layanan newsletter, aplikasi) lulus SPF atau DKIM selaras.
2. Setelah bersih: `p=quarantine`, pantau 2 sampai 4 minggu.
3. Terakhir: `p=reject`. SPF dari `~all` menjadi `-all` setelah daftar pengirim pasti.

### MTA-STS dan TLS-RPT (RFC 8461, RFC 8460)

- Kebijakan disajikan Caddy di `https://mta-sts.bengkayangkab.go.id/.well-known/mta-sts.txt` dari `config/caddy/mta-sts.txt`. Buat dahulu rekaman A `mta-sts` agar Caddy dapat memperoleh sertifikatnya.
- Mulai dengan `mode: testing` (bawaan). Setelah laporan TLS-RPT bersih beberapa minggu, ubah ke `mode: enforce`, naikkan `max_age` (misalnya 604800 lalu 31557600), dan ubah `id` pada rekaman TXT `_mta-sts`.
- `mx:` pada berkas harus sama dengan `MAIL_HOSTNAME`.
- Surel keluar dari server ini memeriksa MTA-STS tujuan (`ENABLE_MTA_STS=1`).

### DANE/TLSA (opsional)

DANE (RFC 6698, RFC 7672) memerlukan DNSSEC pada zona `bengkayangkab.go.id`. Pastikan lebih dulu ke pengelola domain `.go.id` apakah DNSSEC tersedia. Tanpa DNSSEC, jangan membuat rekaman TLSA.

### CAA

Rekaman CAA membatasi penerbit sertifikat. Pastikan zona induk tidak punya CAA yang melarang Let's Encrypt. Bila ragu, periksa dengan `dig +short CAA bengkayangkab.go.id`.

## TLS

- Caddy memperoleh sertifikat Let's Encrypt lewat HTTP-01, sehingga port 80 dan 443 harus terbuka dari internet dan `mail.bengkayangkab.go.id` harus sudah mengarah ke server ini.
- Sebelum itu (tahap uji), `CADDY_TLS=internal` memakai sertifikat self-signed.
- Setelah pengalihan, isi `CADDY_TLS` dengan email admin, jalankan `docker compose up -d caddy`, lalu `scripts/sync-certs.sh` sekali untuk sertifikat pertama.
- Caddy hanya menerima TLS 1.2 dan 1.3. Postfix dan Dovecot memakai `TLS_LEVEL: modern` (TLS 1.2 minimum, cipher kuat).
- Mailserver memakai sertifikat yang sama (disalin ke `data/certs/`). Sejak versi 1.0 penyalinan berjalan otomatis: `config/dms/cert-sync.sh` dijalankan dari loop di `user-patches.sh` di dalam kontainer mailserver tiap 10 menit, lalu memuat ulang Postfix dan Dovecot. Tidak perlu cron di host. Bila sertifikat tersisa kurang dari `ALERT_CERT_DAYS` hari, `config/dms/stack-alerts.sh` mengirim peringatan ke `ADMIN_EMAIL` (lihat [PEMELIHARAAN-JANGKA-PANJANG.md](PEMELIHARAAN-JANGKA-PANJANG.md#4-kedaluwarsa-sertifikat)).

## Firewall

Buka: 25, 80, 443, 465, 587, 993. Tutup yang lain (termasuk 143, 110, 995, 4190, 2019), SSH dibatasi ke IP admin.

```bash
ufw default deny incoming
ufw allow from IP_ADMIN to any port 22
ufw allow 25,80,443,465,587,993/tcp
ufw enable
```

Catatan: Docker memasang aturan iptables sendiri sehingga port yang dipublikasikan dapat melewati UFW. Hanya port di `docker-compose.yml` yang dipublikasikan, dan itu sudah sesuai daftar di atas. Jangan menambah `ports:` tanpa perlu.

## fail2ban

fail2ban aktif di dalam mailserver (`ENABLE_FAIL2BAN: 1`) dan butuh `NET_ADMIN`. Lihat status: `docker exec mailserver fail2ban-client status`. Di LXC, modul iptables perlu tersedia dari host.

Semua login webmail tampil di Dovecot dari satu IP kontainer Roundcube. Karena itu subnet `mailnet` dipatok ke `172.28.0.0/24` di `docker-compose.yml` dan dimasukkan ke `ignoreip` di `config/dms/fail2ban-jail.cf`. Jika subnet diubah, ubah keduanya. Roundcube tidak meneruskan IP klien ke Dovecot, jadi tebakan password lewat webmail tidak diblokir fail2ban DMS. Pembatasannya ada di `login_rate_limit` Roundcube (per IP klien nyata) dan password kuat. Rincian dan opsi fail2ban di host ada di [KEAMANAN.md](KEAMANAN.md).

## Rahasia

- Semua rahasia di `.env` (izin 600), tidak di-commit.
- `migration/accounts.csv` berisi password, hapus setelah migrasi.
- Backup berisi `.env` dan data surel, sehingga `scripts/backup.sh` mengenkripsinya dengan kunci publik (age atau gpg) dan menolak membuat backup tanpa kunci. Lihat [PINDAH-SERVER.md](PINDAH-SERVER.md).
- `ROUNDCUBE_DES_KEY` dibuat otomatis dan acak oleh `scripts/setup.sh`.
- Admin sebaiknya memakai password unik per akun dan mengganti password sementara setelah migrasi.

## Logo dan tampilan Roundcube

Lambang daerah ada di `branding/Lambang_Kabupaten_Bengkayang.png`. Detail di [branding/README.md](../branding/README.md). Warna diatur di `branding/custom.css`.
