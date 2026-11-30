# Memindahkan rekaman DNS ke server baru

Dokumen ini menjawab dua hal: rekaman DNS apa saja yang harus dibuat atau diubah, dan dari mana setiap nilainya diperoleh. Semua nilai dapat dicetak sekaligus oleh `scripts/print-dns.sh` (hanya membaca, tidak mengubah apa pun). Urutan pengalihan bertahap dan rollback ada di [MIGRASI-CUTOVER.md](MIGRASI-CUTOVER.md). Penjelasan SPF, DMARC, MTA-STS, dan CAA ada di [DNS-DAN-KEAMANAN.md](DNS-DAN-KEAMANAN.md). Dokumen ini tidak mengganti keduanya, hanya menambahkan tabel sumber nilai dan daftar periksa.

DNS domain `bengkayangkab.go.id` dikelola di **cPanel Zone Editor** (cPanel > Domains > Zone Editor > Manage). Semua rekaman di bawah dibuat di sana, kecuali PTR.

## Cetak semua rekaman sekaligus

Di server baru, di folder repo (contoh `/opt/mail`):

```bash
sudo scripts/print-dns.sh                     # IP publik diambil lewat curl
sudo scripts/print-dns.sh --ip 203.0.113.5    # pakai IP yang ditentukan sendiri
sudo scripts/print-dns.sh --ttl 3600          # ubah TTL yang dicetak (bawaan 300)
```

Skrip membaca `.env` (`DOMAIN`, `MAIL_HOSTNAME`, `ADMIN_HOSTNAME`, `ADMIN_EMAIL`), kunci DKIM di `config/dms/rspamd/dkim/` atau `config/dms/opendkim/keys/`, dan `config/caddy/mta-sts.txt`. Skrip tidak menulis berkas dan tidak memanggil `docker`. `sudo` dipakai karena berkas kunci DKIM dapat dimiliki root. `scripts/setup.sh` juga mencetak daftar serupa di akhir prosesnya.

## Tabel rekaman

Ganti `IP_PUBLIK` dengan IP publik server baru. Kolom "Kolom Zone Editor" memakai nama kolom di cPanel. Di cPanel, kolom **Name** diisi nama lengkap dengan titik di akhir, mis. `mail.bengkayangkab.go.id.`.

| Nama | Tipe | Nilai | TTL | Sumber nilai | Kolom Zone Editor cPanel | Verifikasi |
|---|---|---|---|---|---|---|
| `mail.bengkayangkab.go.id` | A | `IP_PUBLIK` | 300 | IP server: `curl https://api.ipify.org`, atau baris A di output `scripts/print-dns.sh`. Nama dari `MAIL_HOSTNAME` di `.env` | Name = nama host, Type = A, Address = IP | `dig +short A mail.bengkayangkab.go.id` |
| `admin-mail.bengkayangkab.go.id` | A | `IP_PUBLIK` | 300 | `ADMIN_HOSTNAME` di `.env`, IP sama | Name, Type = A, Address | `dig +short A admin-mail.bengkayangkab.go.id` |
| `mta-sts.bengkayangkab.go.id` | A | `IP_PUBLIK` | 300 | Nama tetap `mta-sts.${DOMAIN}` (blok situs di `config/caddy/Caddyfile`) | Name, Type = A, Address | `dig +short A mta-sts.bengkayangkab.go.id` |
| `bengkayangkab.go.id` | MX | `10 mail.bengkayangkab.go.id.` | 300 | `DOMAIN` dan `MAIL_HOSTNAME` di `.env` (output `print-dns.sh`, baris MX) | Name = domain, Type = MX, Priority = 10, Destination = `mail.bengkayangkab.go.id` | `dig +short MX bengkayangkab.go.id` |
| `bengkayangkab.go.id` | TXT (SPF) | `v=spf1 mx a:mail.bengkayangkab.go.id ~all` | 300 | Output `print-dns.sh`. Tambahkan `ip4:` server lain bila ada pengirim lain (lihat catatan di bawah tabel) | Name = domain, Type = TXT, TXT Data | `dig +short TXT bengkayangkab.go.id` |
| `mail._domainkey.bengkayangkab.go.id` | TXT (DKIM) | `v=DKIM1; k=rsa; p=...` | 300 | Berkas `config/dms/rspamd/dkim/*/mail.public.dns.txt` (atau `*public.dns.txt`). Selector `mail` dibuat `scripts/setup.sh`. `print-dns.sh` menyambung potongan string menjadi satu nilai | Name = `mail._domainkey.bengkayangkab.go.id.`, Type = TXT, TXT Data = satu string tanpa tanda kutip | `dig +short TXT mail._domainkey.bengkayangkab.go.id` |
| `_dmarc.bengkayangkab.go.id` | TXT (DMARC) | `v=DMARC1; p=none; rua=mailto:postmaster@bengkayangkab.go.id` | 300 | `ADMIN_EMAIL` di `.env` jadi alamat `rua` (output `print-dns.sh`) | Name = `_dmarc.bengkayangkab.go.id.`, Type = TXT | `dig +short TXT _dmarc.bengkayangkab.go.id` |
| `_mta-sts.bengkayangkab.go.id` | TXT | `v=STSv1; id=<angka>` | 300 | `id` boleh string unik apa pun. `print-dns.sh` memakai `cksum` isi `config/caddy/mta-sts.txt`, jadi berubah hanya bila kebijakan berubah. Ubah `id` setiap kebijakan diubah | Name = `_mta-sts.bengkayangkab.go.id.`, Type = TXT | `dig +short TXT _mta-sts.bengkayangkab.go.id` |
| `_smtp._tls.bengkayangkab.go.id` | TXT (TLS-RPT) | `v=TLSRPTv1; rua=mailto:postmaster@bengkayangkab.go.id` | 300 | `ADMIN_EMAIL` di `.env` | Name = `_smtp._tls.bengkayangkab.go.id.`, Type = TXT | `dig +short TXT _smtp._tls.bengkayangkab.go.id` |
| `bengkayangkab.go.id` | CAA | `0 issue "letsencrypt.org"` | 300 | Tetap (Caddy memakai Let's Encrypt). Baris `0 iodef "mailto:..."` opsional | Type = CAA, Flag = 0, Tag = issue, Value = `letsencrypt.org` | `dig +short CAA bengkayangkab.go.id` |
| `IP_PUBLIK` (rDNS) | PTR | `mail.bengkayangkab.go.id` | menurut ISP | Diminta ke ISP atau penyedia IP (bagian PTR di bawah) | Tidak ada di cPanel | `dig +short -x IP_PUBLIK` |

Kebijakan MTA-STS bukan rekaman DNS. Caddy menyajikannya di `https://mta-sts.bengkayangkab.go.id/.well-known/mta-sts.txt` dari `config/caddy/mta-sts.txt`. Verifikasi: `curl -s https://mta-sts.bengkayangkab.go.id/.well-known/mta-sts.txt`. Baris `mx:` harus sama dengan `MAIL_HOSTNAME`.

**Autoconfig dan autodiscover** tidak disajikan oleh stack ini (tidak ada di `config/caddy/Caddyfile`), jadi tidak ada rekaman untuk itu. Pengguna mengisi pengaturan klien secara manual: IMAP `mail.bengkayangkab.go.id:993`, SMTP `:587` (STARTTLS) atau `:465` (SSL), nama pengguna alamat email lengkap.

**Catatan SPF.** Bila situs di cPanel mengirim surel atas nama domain (formulir kontak, notifikasi aplikasi), tambahkan `a`, `ip4:` atau `include:` server itu sebelum `~all`. Satu domain hanya boleh punya satu rekaman TXT SPF. Gabungkan, jangan buat dua.

**Catatan nilai lama.** Rekaman yang sudah ada di zona (mis. `A mail`, `MX`, SPF lama) diubah hanya pada hari pengalihan. Rekaman baru yang tidak bentrok (`mta-sts`, `_mta-sts`, `_smtp._tls`, `mail._domainkey`, `admin-mail`, `CAA`) aman ditambahkan lebih awal. `_dmarc` dan SPF baru ikut hari pengalihan bila rekaman lama sudah ada, karena satu nama tidak boleh punya dua rekaman SPF atau DMARC.

## Permintaan PTR (rDNS) ke ISP

PTR tidak bisa dibuat di cPanel. Pemilik blok IP (ISP atau penyedia hosting) yang membuatnya. Kirim permintaan tertulis, mis.:

> Mohon dibuatkan PTR (reverse DNS) untuk IP `IP_PUBLIK` menjadi `mail.bengkayangkab.go.id`. Rekaman A `mail.bengkayangkab.go.id` sudah mengarah ke IP yang sama.

Nama PTR harus sama dengan `MAIL_HOSTNAME` dan A-nya harus mengarah balik ke IP itu. Tanpa PTR yang cocok, surel keluar sering ditolak atau masuk spam. Periksa: `dig +short -x IP_PUBLIK`. Periksa juga bahwa port 25 keluar tidak diblokir: `nc -vz gmail-smtp-in.l.google.com 25` dari server.

## Email Routing cPanel

Setelah MX dialihkan, cPanel tetap bisa menganggap domain "lokal" dan menyimpan surel untuk domain itu di server lama, sehingga surel dari situs di cPanel tidak pernah keluar ke server baru. Di cPanel > Email > **Email Routing**, pilih domain `bengkayangkab.go.id` lalu atur **Remote Mail Exchanger**. Lakukan pada hari pengalihan, bersamaan dengan perubahan MX. Untuk rollback, kembalikan ke **Local Mail Exchanger** ([MIGRASI-CUTOVER.md](MIGRASI-CUTOVER.md#8-rollback)).

## Daftar periksa pengalihan (berurutan)

1. **Persiapan.** `sudo scripts/setup.sh`. Biarkan `CADDY_TLS=internal` dan `HSTS_MAX_AGE=300` di `.env`. Cetak rekaman: `sudo scripts/print-dns.sh`. Simpan hasilnya.
2. **Rekaman yang tidak bentrok** (boleh lebih awal): `A admin-mail`, `A mta-sts`, `TXT mail._domainkey`, `TXT _mta-sts`, `TXT _smtp._tls`, `CAA`. Minta PTR ke ISP sekarang karena prosesnya bisa berhari-hari.
3. **Tangkapan layar** seluruh Zone Editor untuk rollback. Catat nilai lama `A mail`, `MX`, SPF, DMARC.
4. **Turunkan TTL** rekaman yang akan diubah (`A mail`, `MX`, SPF, DMARC) menjadi 300 detik, **minimal 48 jam** sebelum pengalihan. Tunggu TTL lama habis.
5. **Sinkronisasi** surel: `initial`, uji lewat file hosts, `delta` berulang ([MIGRASI-CUTOVER.md](MIGRASI-CUTOVER.md) langkah 3 sampai 6).
6. **Hari pengalihan.** `scripts/migrate-imapsync.sh delta`, lalu di Zone Editor: ubah `A mail` ke IP baru, `MX` ke `10 mail.bengkayangkab.go.id.`, SPF, dan `_dmarc` ke nilai baru. Atur **Email Routing = Remote Mail Exchanger**.
7. **Tunggu DNS menyebar**, lalu cek: `dig +short A mail.bengkayangkab.go.id` harus berisi IP baru, dari resolver lain juga (mis. `dig @8.8.8.8 ...`).
8. **Ganti ke Let's Encrypt.** Di `.env`: `CADDY_TLS=postmaster@bengkayangkab.go.id` (alamat admin untuk notifikasi Let's Encrypt) dan biarkan `HSTS_MAX_AGE=300` dahulu. Lalu:

   ```bash
   sudo docker compose up -d caddy
   sudo docker compose logs --tail=50 caddy     # cari "certificate obtained successfully"
   sudo scripts/sync-certs.sh
   sudo scripts/healthcheck.sh
   ```

   Syarat: `mail`, `admin-mail`, dan `mta-sts` sudah mengarah ke server ini, dan port 80 dan 443 terbuka dari internet.
9. **Pembaruan sertifikat mingguan** (`scripts/sync-certs.sh` menyalin sertifikat baru ke mailserver):

   ```bash
   echo '0 3 * * 1 root /opt/mail/scripts/sync-certs.sh >> /var/log/mail-certs.log 2>&1' | sudo tee /etc/cron.d/mail-certs
   sudo chmod 644 /etc/cron.d/mail-certs
   ```

10. **Sinkronisasi akhir:** `scripts/migrate-imapsync.sh final`.
11. **Verifikasi** (tabel di atas, ditambah): kirim surel ke Gmail dan balas, periksa header `spf=pass`, `dkim=pass`, `dmarc=pass`. Cek di [MXToolbox](https://mxtoolbox.com/SuperTool.aspx) (MX, SPF, DKIM dengan selector `mail`, DMARC, blacklist, reverse lookup) dan [Mail-Tester](https://www.mail-tester.com/).
12. **Setelah beberapa hari stabil:** `HSTS_MAX_AGE=31536000` di `.env`, lalu `sudo docker compose up -d caddy`. Naikkan TTL ke 3600. Setelah beberapa minggu laporan DMARC dan TLS-RPT bersih, ketatkan sesuai [DNS-DAN-KEAMANAN.md](DNS-DAN-KEAMANAN.md#rencana-pengetatan-spf-dan-dmarc) (`p=quarantine`, `-all`, MTA-STS `mode: enforce` dengan `id` baru).
13. **Pertahankan cPanel lama** 7 sampai 14 hari, lalu bersihkan ([MIGRASI-CUTOVER.md](MIGRASI-CUTOVER.md#9-pembersihan)).

## Alamat yang menerima laporan

Laporan DMARC (`rua`) dan TLS-RPT dikirim ke `ADMIN_EMAIL`. Kotak surel itu harus ada, mis. `postmaster@bengkayangkab.go.id` yang dibuat lewat panel admin. Alasannya ada di [MENGELOLA-AKUN.md](MENGELOLA-AKUN.md#7-akun-postmaster). Bila `ADMIN_EMAIL` diganti, jalankan ulang `scripts/print-dns.sh` dan perbarui `_dmarc` dan `_smtp._tls`.
