# DNS, TLS, dan keamanan

## Prasyarat jaringan

- Port 25 masuk dan keluar harus terbuka. Banyak penyedia memblokir port 25 keluar. Pastikan dengan: `nc -vz gmail-smtp-in.l.google.com 25` dari server.
- IP publik statis. Minta penyedia IP/ISP membuat PTR (rDNS): `IP -> mail.bengkayangkab.go.id`. Tanpa PTR yang cocok, surel keluar sering masuk spam.
- Domain `.go.id`: pengelolaan NS lewat registrar yang ditunjuk. Rekaman A, MX, TXT diubah di tempat DNS aktif (saat ini cPanel).

## Rekaman DNS (contoh)

Ganti `IP_PUBLIK` dengan IP server baru.

| Tipe | Nama | Nilai |
|---|---|---|
| A | mail.bengkayangkab.go.id | IP_PUBLIK |
| MX | bengkayangkab.go.id | 10 mail.bengkayangkab.go.id. |
| TXT | bengkayangkab.go.id | `v=spf1 mx a:mail.bengkayangkab.go.id ~all` |
| TXT | mail._domainkey.bengkayangkab.go.id | isi dari kunci publik DKIM (lihat bawah) |
| TXT | _dmarc.bengkayangkab.go.id | `v=DMARC1; p=none; rua=mailto:postmaster@bengkayangkab.go.id` |
| PTR | IP_PUBLIK | mail.bengkayangkab.go.id (diminta ke penyedia) |

Kunci publik DKIM dibuat oleh `scripts/setup.sh` dan berada di `config/dms/rspamd/dkim/` (file `*.public.dns.txt`). Bila tidak ditemukan, jalankan: `docker exec mailserver setup config dkim domain bengkayangkab.go.id selector mail`. Di cPanel, nilai TXT panjang dapat dimasukkan sebagai satu string.

Pengetatan setelah stabil: SPF `-all`, DMARC `p=quarantine` lalu `p=reject`.

## TLS

- Caddy memperoleh sertifikat Let's Encrypt lewat HTTP-01, sehingga port 80 dan 443 harus terbuka dari internet dan `mail.bengkayangkab.go.id` harus sudah mengarah ke server ini.
- Sebelum itu (tahap uji), `CADDY_TLS=internal` memakai sertifikat self-signed.
- Setelah pengalihan, isi `CADDY_TLS` dengan email admin, jalankan `docker compose up -d caddy`, lalu `scripts/sync-certs.sh`.
- Mailserver memakai sertifikat yang sama (disalin ke `data/certs/`). Pasang cron mingguan:

```
0 3 * * 1 /opt/mail/scripts/sync-certs.sh >> /var/log/mail-certs.log 2>&1
```

## Firewall

Buka: 25, 80, 443, 465, 587, 993. Tutup yang lain, SSH dibatasi ke IP admin.

```bash
ufw default deny incoming
ufw allow from IP_ADMIN to any port 22
ufw allow 25,80,443,465,587,993/tcp
ufw enable
```

Catatan: Docker memasang aturan iptables sendiri sehingga port yang dipublikasikan dapat melewati UFW. Hanya port di `docker-compose.yml` yang dipublikasikan, dan itu sudah sesuai daftar di atas. Jangan menambah `ports:` tanpa perlu.

## fail2ban

fail2ban aktif di dalam mailserver (`ENABLE_FAIL2BAN: 1`) dan butuh `NET_ADMIN`. Lihat status: `docker exec mailserver fail2ban-client status`. Di LXC, modul iptables perlu tersedia dari host.

Semua login webmail tampil di Dovecot dari satu IP kontainer Roundcube. Karena itu subnet `mailnet` dipatok ke `172.28.0.0/24` di `docker-compose.yml` dan dimasukkan ke `ignoreip` di `config/dms/fail2ban-jail.cf`. Jika subnet diubah, ubah keduanya. Serangan tebak password lewat webmail tidak diblokir fail2ban, jadi gunakan password kuat.

## Rahasia

- Semua rahasia di `.env` (izin 600), tidak di-commit.
- `migration/accounts.csv` berisi password, hapus setelah migrasi.
- Backup berisi `.env` dan data surel. Simpan terenkripsi dan dibatasi aksesnya.
- Admin sebaiknya memakai password unik per akun dan mengganti password sementara setelah migrasi.

## Logo dan tampilan Roundcube

Lambang daerah ada di `branding/Lambang_Kabupaten_Bengkayang.png`. Detail di [branding/README.md](../branding/README.md). Warna diatur di `branding/custom.css`.
