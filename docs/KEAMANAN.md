# Audit keamanan dan penguatan

Dokumen ini mencatat hasil audit stack `mail.bengkayangkab.go.id` (docker-mailserver, Roundcube, Caddy), perubahan yang dilakukan, risiko yang tersisa, dan perintah verifikasi setelah deploy. Tanggal audit dan pengambilan sumber: 29 November 2026.

Yang sudah diuji di lingkungan pengembangan: sintaks Caddyfile dan perilakunya (Caddy 2.11.9 dijalankan dengan upstream palsu), skrip bash (`bash -n`, `shellcheck`), alur akun, backup, dan restore dengan `age`. Yang belum dapat diuji, lihat bagian [Yang belum diuji](#yang-belum-diuji).

## 1. Versi yang dipilih

| Komponen | Sebelumnya | Sekarang | Alasan |
|---|---|---|---|
| Roundcube | `1.6.9-apache` | `roundcube/roundcubemail:1.7.7-apache` | 1.6.22 adalah rilis 1.6 terakhir. Catatan rilisnya menyatakan seri 1.7 menjadi satu-satunya yang menerima perbaikan keamanan. 1.7.7 (23 Nov 2026) memperbaiki antara lain bypass pemblokiran konten jarak jauh, bypass CSS-scoping, injeksi skrip Sieve, dan fallback ke koneksi IMAP/SMTP tanpa TLS. Versi 1.6.9 sudah melewatkan banyak perbaikan keamanan 1.6.x. |
| PHP di image Roundcube | belum dicatat | PHP 8.4 (image dibangun dari `php:8.4-apache`) | Cabang 8.4 mendapat dukungan keamanan sampai 31 Des 2028. PHP 8.2 berakhir dukungan keamanannya 31 Des 2026 dan 8.3 pada 31 Des 2027. Roundcube 1.7.7 juga memperbaiki bypass washtml yang hanya berlaku di PHP lebih lama dari 8.4. Periksa dengan `docker exec roundcube php -v` setelah deploy. |
| docker-mailserver | `:14` | `ghcr.io/docker-mailserver/docker-mailserver:17.0.0` | Instalasi ini baru (belum ada data), sehingga perubahan besar v15 sampai v17 tidak memerlukan migrasi. v16 beralih ke Debian 13 dan Dovecot 2.4. v17.0.0 (5 Nov 2026) fokus pada isu keamanan, mengganti Redis dengan Valkey, dan memperbarui Rspamd ke 4.1.5. Tag `17.0.0` dibangun ulang berkala dengan pembaruan paket Debian, dan setiap build punya tag tetap `17.0.0-rN` untuk rollback. |
| Caddy | `caddy:2-alpine` | `caddy:2.11.9-alpine` | Tag persis, supaya pembaruan terjadi secara sadar. |

Perubahan v16 dan v17 yang memengaruhi konfigurasi ini sudah dibaca di [CHANGELOG DMS](https://github.com/docker-mailserver/docker-mailserver/blob/v17.0.0/CHANGELOG.md):

- Dovecot 2.4: `config/dms/dovecot.cf` hanya berisi `mail_max_userip_connections`, yang masih valid di 2.4. Konfigurasi Dovecot 2.3 tidak akan terbaca, jadi jangan menyalin contoh lama dari internet.
- `ENABLE_RSPAMD_REDIS` diganti `ENABLE_RSPAMD_VALKEY`. Compose tidak lagi menyetelnya (nilai bawaan mengikuti `ENABLE_RSPAMD`).
- `setup config dkim` menulis kunci sebagai `<domain>-<selector>.private` di `config/dms/rspamd/dkim/`. `scripts/setup.sh` mencari berkas di folder yang sama, jadi tidak berubah.
- Fail2ban 1.1.1 memakai nftables. Di LXC modul `nf_tables` harus dimuat di host (lihat [KELAYAKAN-2GB.md](KELAYAKAN-2GB.md)).
- Diffie-Hellman custom tidak lagi dipakai (`dhparams.pem` diabaikan). Itu justru lebih aman.

Pin dengan digest (`image@sha256:...`) bersifat opsional. Digest membuat build bisa diulang persis, tetapi menutup pembaruan keamanan otomatis dari rebuild mingguan DMS. Untuk instansi dengan jadwal pemeliharaan, cukup pakai tag persis dan perbarui bulanan.

### Soal "RFC terbaru PHP"

PHP tidak memakai RFC IETF. Perubahan bahasa PHP lewat [PHP RFC](https://wiki.php.net/rfc) dan dicatat di panduan migrasi. Hasil pemeriksaan yang relevan untuk server webmail:

- PHP 8.5 menghentikan (deprecate) `register_argc_argv` di SAPI web, dan 8.6 mengeluarkan peringatan bagi rantai `php://filter` lebih dari 16 filter (teknik yang dipakai untuk mengubah LFI menjadi RCE). Roundcube 1.7.7 berjalan di PHP 8.4, dan `php-hardening.ini` sudah menyetel `register_argc_argv = Off`.
- PHP 8.5 juga mencatat `openssl_pkey_derive()` `key_length` dan DSN `uri:` PDO sebagai deprecated karena risiko keamanan. Roundcube tidak memakai keduanya.
- Konfigurasi sesi PHP mengikuti manual PHP: `session.use_strict_mode`, `use_only_cookies`, `cookie_httponly`, `cookie_secure`, `cookie_samesite`.
- Standar jaringan yang relevan untuk surel (bukan PHP) dicatat di bagian 6.

## 2. Daftar periksa audit

Status: `Selesai` berarti perubahan ada di repositori. `Sebagian` berarti ada keterbatasan yang dijelaskan di bagian risiko sisa. `Belum teruji` berarti perlu diperiksa saat deploy.

| # | Item | Status | Berkas |
|---|---|---|---|
| 1 | Image dipatok ke tag persis (Roundcube, DMS, Caddy) | Selesai | `docker-compose.yml` |
| 2 | Roundcube 1.7.x (seri yang masih menerima patch keamanan), docroot `public_html` | Selesai, belum teruji runtime | `docker-compose.yml` |
| 3 | Hanya port 25, 465, 587, 993, 80, 443 yang dipublikasikan. 143, 110, 995, 4190 tidak | Selesai | `docker-compose.yml`, `scripts/healthcheck.sh` |
| 4 | Roundcube tidak punya port terpublikasi, hanya di jaringan `mailnet` | Selesai | `docker-compose.yml` |
| 5 | `no-new-privileges`, `cap_drop: ALL` + kapabilitas minimal untuk Roundcube dan Caddy | Selesai, belum teruji runtime | `docker-compose.yml` |
| 6 | `read_only` dan tmpfs untuk Caddy | Selesai, belum teruji runtime | `docker-compose.yml` |
| 7 | `read_only` untuk Roundcube | Tidak dipasang (entrypoint menulis ke `/var/www/html`) | `docker-compose.yml` |
| 8 | `no-new-privileges` dan `cap_drop` untuk DMS | Tidak dipasang (Postfix memakai binary setgid, supervisord berjalan sebagai root) | `docker-compose.yml` |
| 9 | Batas memori, `pids_limit`, rotasi log `json-file` (10 MB x 5) | Selesai | `docker-compose.yml` |
| 10 | Healthcheck Roundcube dan Caddy (DMS memakai healthcheck bawaan image) | Selesai, belum teruji runtime | `docker-compose.yml` |
| 11 | Tidak ada mount `docker.sock`, tidak ada `privileged` | Selesai | `docker-compose.yml` |
| 12 | TLS minimum 1.2 di Caddy, Postfix, Dovecot (`TLS_LEVEL: modern`) | Selesai, belum teruji runtime | `Caddyfile`, `docker-compose.yml` |
| 13 | TLS implisit 465/993, submission 587 dengan STARTTLS wajib, AUTH hanya setelah TLS (RFC 8314) | Selesai | `docker-compose.yml`, `config/dms/postfix-main.cf` |
| 14 | Roundcube ke mailserver lewat TLS implisit (993/465) dengan verifikasi sertifikat dan nama host | Selesai (verifikasi nonaktif hanya pada mode uji `CADDY_TLS=internal`) | `custom.inc.php`, `docker-compose.yml` |
| 15 | HSTS, CSP, X-Content-Type-Options, X-Frame-Options, Referrer-Policy, Permissions-Policy, COOP, CORP | Selesai (diuji sebagai header, perilaku CSP di browser belum) | `Caddyfile` |
| 16 | Header `Server` dan `X-Powered-By` dibuang, `expose_php=Off`, `ServerTokens Prod` | Selesai | `Caddyfile`, `php-hardening.ini`, `apache-hardening.conf` |
| 17 | Jalur internal diblokir: `/installer`, `/config`, `/logs`, `/temp`, `/SQL`, `/bin`, `/vendor`, dotfile, README/CHANGELOG/composer | Selesai (diuji dengan Caddy nyata) | `Caddyfile`, `apache-hardening.conf` |
| 18 | `enable_installer=false`, `devel_mode=false`, tidak ada debug | Selesai | `custom.inc.php` |
| 19 | Cookie sesi: Secure, HttpOnly, SameSite=Lax, strict mode, sesi 30 menit | Selesai | `custom.inc.php`, `php-hardening.ini` |
| 20 | Gambar jarak jauh diblokir (`show_images=0`), tanda baca MDN tidak otomatis | Selesai | `custom.inc.php` |
| 21 | IP klien nyata ke Roundcube (`proxy_whitelist`, XFF dari Caddy, XFF palsu dibuang) | Selesai (diuji di Caddy) | `Caddyfile`, `custom.inc.php` |
| 22 | Pembatasan percobaan login webmail (`login_rate_limit` 3 per menit per IP klien). Tidak terlihat oleh fail2ban DMS, lihat risiko sisa | Sebagian | `custom.inc.php` |
| 23 | `disable_functions` untuk Apache (exec, system, proc_open, dan sejenisnya), tanpa memengaruhi composer CLI | Selesai, belum teruji runtime | `apache-hardening.conf` |
| 24 | Plugin dibatasi: archive, zipdownload, managesieve, newmail_notifier, emoticons, markasjunk, branding (semua bawaan image, tanpa sumber luar). Plugin `password` tidak dipakai | Selesai | `docker-compose.yml`, `custom.inc.php` |
| 25 | Pemeriksa ejaan eksternal dimatikan (`enable_spellcheck=false`) | Selesai | `custom.inc.php` |
| 26 | VRFY dimatikan, HELO wajib, banner Postfix tanpa versi, batas laju AUTH | Selesai | `config/dms/postfix-main.cf` |
| 27 | Bukan open relay: `PERMIT_DOCKER=none`, `mynetworks` hanya localhost, `SPOOF_PROTECTION=1` | Selesai | `docker-compose.yml` |
| 28 | Batas kirim per akun lewat Rspamd (burst 200, 100 per jam) | Selesai, belum teruji runtime | `config/dms/rspamd/override.d/ratelimit.conf` |
| 29 | DKIM, SPF, DMARC di Rspamd (OpenDKIM, OpenDMARC, policyd-spf tetap mati) | Selesai (bawaan DMS) | `docker-compose.yml` |
| 30 | ClamAV dapat diaktifkan (`ENABLE_CLAMAV`), otomatis aktif bila RAM >= 3,5 GB | Selesai | `.env.example`, `scripts/setup.sh` |
| 31 | fail2ban aktif, subnet `mailnet` dikecualikan | Sebagian | `config/dms/fail2ban-jail.cf` |
| 32 | MTA-STS (kebijakan disajikan Caddy, `ENABLE_MTA_STS=1` untuk surel keluar), TLS-RPT, CAA, DMARC bertahap | Selesai (perlu DNS) | `Caddyfile`, `config/caddy/mta-sts.txt`, [DNS-DAN-KEAMANAN.md](DNS-DAN-KEAMANAN.md) |
| 33 | `.env` tidak di-commit, izin 600, `umask 077` di skrip, tanpa rahasia di riwayat git | Selesai | `.gitignore`, `scripts/*.sh` |
| 34 | `ROUNDCUBE_DES_KEY` acak (24 karakter alfanumerik, sekitar 143 bit) dibuat otomatis | Selesai | `scripts/setup.sh` |
| 35 | Password akun tidak tampil di daftar proses (`add-accounts-from-csv.sh` memakai hash dari stdin) | Selesai (diuji dengan docker dan openssl tiruan) | `scripts/add-accounts-from-csv.sh` |
| 36 | `lib.sh` tidak lagi `source .env` (tidak mengeksekusi isi `.env`), `healthcheck.sh` tanpa `eval` | Selesai | `scripts/lib.sh`, `scripts/healthcheck.sh` |
| 37 | Backup terenkripsi (age atau gpg, kunci publik), `umask 077`, berkas 600, retensi | Selesai (diuji dengan age) | `scripts/backup.sh` |
| 38 | Restore mendukung `.age`, `.gpg`, dan arsip lama; menolak jalur berbahaya | Selesai (diuji) | `scripts/restore.sh` |
| 39 | `shellcheck` bersih untuk semua skrip | Selesai | `scripts/*.sh` |
| 40 | Docker di LXC privileged | Risiko diterima, lihat bagian 4 | [KELAYAKAN-2GB.md](KELAYAKAN-2GB.md) |

## 3. Ringkasan perubahan

**Image dan kontainer** (`docker-compose.yml`)
- Tag dipatok, lihat bagian 1.
- Roundcube: `no-new-privileges`, `cap_drop: ALL` lalu menambah `CHOWN, DAC_OVERRIDE, FOWNER, SETUID, SETGID, KILL, NET_BIND_SERVICE`. Varian `-apache-nonroot` tidak dipakai: entrypoint-nya menulis berkas ke `/var/www/html`, dan mount lambang serta plugin membuat folder induk milik root sehingga proses uid 33 gagal menulis. Keputusan ini perlu diuji ulang bila ingin pindah.
- Caddy: `read_only`, tmpfs `/tmp` dan `/config`, hanya `NET_BIND_SERVICE`.
- Roundcube terhubung ke `ssl://mail.bengkayangkab.go.id:993` dan `:465`. Nama itu diselesaikan DNS internal Docker (alias jaringan di service `mailserver`) ke kontainer DMS, sehingga sertifikat Let's Encrypt cocok dengan nama host dan dapat diverifikasi.
- Tambahan `ENABLE_MTA_STS`, `TLS_LEVEL: modern`, IPv4 saja untuk Postfix dan Dovecot.

**Caddy** (`config/caddy/Caddyfile`)
- Header keamanan lengkap. HSTS memakai `max-age` dari `HSTS_MAX_AGE` (kecil saat uji) dan `includeSubDomains` (hanya berlaku untuk `mail.bengkayangkab.go.id` dan turunannya). `preload` tidak dipakai karena mendaftarkan host tunggal bukan tujuan daftar preload dan sulit dibatalkan.
- CSP: `default-src 'self'`, tanpa sumber luar, `frame-ancestors 'self'`, `object-src 'none'`. `script-src` perlu `'unsafe-inline'` dan `'unsafe-eval'` karena Roundcube menyisipkan skrip inline dan `program/js/app.js` memanggil `eval()` untuk respons AJAX. Itu kelemahan Roundcube yang tidak dapat dihindari tanpa mengubah kodenya. Perlindungan XSS tetap bertumpu pada sanitasi HTML Roundcube (washtml) dan pembaruan versi. `img-src` hanya `'self' data: blob:`, sehingga gambar jarak jauh dalam surel tidak termuat meskipun pengguna memilih "tampilkan gambar". Itu disengaja (privasi dan pencegahan pelacakan). Bila instansi perlu gambar jarak jauh, tambahkan `https:` pada `img-src`.
- Jalur internal diblokir dengan 404. Header `X-Forwarded-For` dari klien dibuang oleh Caddy dan diisi IP asli. Hasil uji: permintaan dengan `X-Forwarded-For: 6.6.6.6` sampai ke upstream dengan IP klien sebenarnya.
- Timeout `read_header 10s` meredam serangan slowloris. Log akses tanpa cookie dan header Authorization.
- Situs `mta-sts.<domain>` menyajikan kebijakan MTA-STS sebagai `text/plain`.

**Roundcube** (`config/roundcube/`)
- `custom.inc.php`: lihat daftar periksa 14 sampai 25. Verifikasi sertifikat otomatis aktif bila `CADDY_TLS` bukan `internal`. `trusted_host_patterns` hanya menerima `MAIL_HOSTNAME`.
- `php-hardening.ini`: `expose_php`, `display_errors`, `allow_url_include`, `register_argc_argv`, `session.*`, `memory_limit=128M`, `max_execution_time=60`. `disable_functions` sengaja tidak di sini karena PHP CLI (entrypoint, composer) membaca berkas yang sama dan composer memerlukan `proc_open`.
- `apache-hardening.conf`: `ServerTokens Prod`, `TraceEnable Off`, batas body 30 MB, batas proses (`MaxRequestWorkers 8`, sekitar 8 x 30 MB di bawah batas 256 MB; uji dengan `docker stats` di bawah beban) agar sesuai batas memori, `disable_functions` hanya untuk PHP di dalam Apache, serta tolak berkas internal.

**Mailserver** (`config/dms/`)
- `postfix-main.cf`: VRFY mati, HELO wajib, banner tanpa versi, `smtpd_tls_auth_only`, batas laju AUTH 15 per menit per IP (subnet Roundcube dikecualikan), batas kesalahan.
- `rspamd/override.d/ratelimit.conf`: batas kirim per akun.
- `fail2ban-jail.cf`: batas bawaan DMS dipertahankan (blokir 1 minggu setelah 6 kegagalan).

**Skrip**
- `lib.sh` memuat `.env` tanpa `source`. `healthcheck.sh` tanpa `eval`, dengan pemeriksaan keamanan (port tertutup, HSTS, TLS 1.1 ditolak, `/installer/` 404).
- `add-accounts-from-csv.sh` tidak lagi mengirim password lewat argumen `docker exec`. Password minimal 10 karakter.
- `backup.sh` dan `restore.sh` mendukung enkripsi dan memeriksa isi arsip.
- `setup.sh` membuat `.env` dengan izin 600, menolak `chmod 777`, membuat `ROUNDCUBE_DES_KEY` bila masih `CHANGE_ME`, dan menyesuaikan ClamAV serta batas memori dengan RAM.

## 4. Risiko sisa

| Risiko | Penjelasan dan mitigasi |
|---|---|
| LXC privileged | Root di kontainer sama dengan root di host Proxmox. Bila kontainer Docker ditembus, host terancam. Disarankan LXC unprivileged dengan nesting dan keyctl, atau VM. Detail di [KELAYAKAN-2GB.md](KELAYAKAN-2GB.md). |
| CSP memerlukan `unsafe-inline` dan `unsafe-eval` | Batasan Roundcube. Tetap diperlukan sanitasi dan pembaruan Roundcube yang rutin. |
| Tebak password lewat webmail | Roundcube tidak meneruskan IP klien ke Dovecot (tidak ada `x-originating-ip` pada IMAP ID), jadi fail2ban DMS melihat semua login webmail dari IP kontainer Roundcube dan subnet itu dikecualikan agar tidak memblokir semua pengguna. Perlindungan yang ada: `login_rate_limit` Roundcube per IP klien nyata, batas laju per akun di Rspamd untuk pengiriman, kebijakan password kuat. Mitigasi yang dapat ditambahkan (belum dipasang, perlu uji): kebijakan password kuat dan unik per akun, kunci per akun lewat `auth_policy` Dovecot, atau meneruskan IP klien ke Dovecot dengan `imap_login_trusted_networks` dan `imap_ident` Roundcube. Alternatifnya, pasang fail2ban di host yang membaca `docker logs roundcube` (baris `Login failed for ... from IP`) dan memblokir port 443, lalu uji dengan hati-hati. Serangan langsung ke 993/587 terlihat dengan IP asli dan diblokir fail2ban DMS. |
| Verifikasi sertifikat mati pada mode uji | Hanya selama `CADDY_TLS=internal`. Lalu lintas tetap terenkripsi di jaringan Docker internal. |
| Rahasia di environment kontainer | `ROUNDCUBE_DES_KEY` terlihat lewat `docker inspect` oleh pengguna dengan akses Docker (setara root). Akses ke grup `docker` harus dibatasi. |
| Kunci privat TLS dan DKIM di disk host | `data/certs/privkey.pem` (600), `config/dms/rspamd/dkim/`. Backup terenkripsi. Batasi akses host. |
| Migrasi imapsync memakai `--nosslcheck` | Sertifikat tidak diverifikasi, termasuk ke server cPanel lama. Aman hanya bila dijalankan dari jaringan tepercaya. Server baru diakses lewat 127.0.0.1. |
| DANE/TLSA | Tidak diaktifkan. Memerlukan DNSSEC pada zona `bengkayangkab.go.id`, yang harus dipastikan ke pengelola `.go.id`. MTA-STS menjadi pengamanan utama. |
| Mode MTA-STS `testing` | Kebijakan awal tidak memaksa. Naikkan ke `enforce` setelah TLS-RPT bersih beberapa minggu. Baris `mx:` di berkas kebijakan ditulis tetap; ubah juga bila `MAIL_HOSTNAME` diganti. |
| `cap_drop` Roundcube | Himpunan kapabilitas disusun dari analisis entrypoint, belum dicoba. Bila kontainer gagal start, hapus blok `cap_drop` dan `cap_add` sementara, lalu laporkan. |
| ClamAV | Bila RAM host belum 4 GB, antivirus mati dan hanya Rspamd yang menyaring. |
| Pembaruan | Tidak ada pembaruan otomatis. Jadwalkan pemeriksaan bulanan (bagian 7). |

## 5. Perintah verifikasi setelah deploy

Ganti `mail.bengkayangkab.go.id` bila perlu. Jalankan dari komputer lain (bukan dari server) kecuali disebutkan.

**Bawaan repositori (di server)**
```bash
scripts/healthcheck.sh
docker compose config -q && docker compose ps
docker exec roundcube php -v          # harus PHP 8.4.x
docker exec roundcube php -i | grep -E 'disable_functions|expose_php|session.cookie'
docker stats --no-stream              # memori sesuai batas
docker logs roundcube --tail 50       # periksa kesalahan kapabilitas/izin
```

**TLS web dan surel**
```bash
# testssl.sh (https://testssl.sh)
testssl.sh --severity MEDIUM https://mail.bengkayangkab.go.id
testssl.sh --starttls smtp mail.bengkayangkab.go.id:25
testssl.sh --starttls smtp mail.bengkayangkab.go.id:587
testssl.sh mail.bengkayangkab.go.id:465
testssl.sh mail.bengkayangkab.go.id:993

openssl s_client -connect mail.bengkayangkab.go.id:993 -tls1_1 </dev/null   # harus gagal
openssl s_client -starttls smtp -connect mail.bengkayangkab.go.id:587 </dev/null | grep -E 'Protocol|Cipher'
```

**Header HTTP dan halaman internal**
```bash
curl -sI https://mail.bengkayangkab.go.id/ | grep -iE 'strict-transport|content-security|x-frame|x-content|referrer|permissions|cross-origin|^server'
for p in installer/ config/ logs/ temp/ SQL/ .git/config composer.json README.md; do
  printf '%s ' "$p"; curl -s -o /dev/null -w '%{http_code}\n' "https://mail.bengkayangkab.go.id/$p"
done   # semua 404
```
Lalu buka [securityheaders.com](https://securityheaders.com/) dan [Mozilla Observatory](https://developer.mozilla.org/en-US/observatory) untuk alamat webmail. Buka webmail di browser, tekan F12 > Console, dan pastikan tidak ada pelanggaran CSP saat login, membaca surel HTML, menulis surel (editor), dan mengunggah lampiran. Bila ada, ubah `Content-Security-Policy` menjadi `Content-Security-Policy-Report-Only` sementara dan sesuaikan.

**Pengiriman, relay, dan autentikasi**
```bash
# Open relay: harus ditolak (5xx) dari luar jaringan
swaks --to korban@gmail.com --from tes@example.org --server mail.bengkayangkab.go.id:25
# Submission tanpa TLS atau tanpa AUTH harus ditolak
swaks --to tujuan@contoh.id --from akun@bengkayangkab.go.id --server mail.bengkayangkab.go.id:587 --tls --auth LOGIN --auth-user akun@bengkayangkab.go.id
# VRFY harus ditolak
printf 'VRFY admin\r\nQUIT\r\n' | nc mail.bengkayangkab.go.id 25
```
Tes kirim ke alamat Gmail dan buka "Show original": SPF, DKIM, dan DMARC harus `PASS`.

**DNS dan reputasi**
```bash
dig +short TXT bengkayangkab.go.id            # SPF
dig +short TXT mail._domainkey.bengkayangkab.go.id
dig +short TXT _dmarc.bengkayangkab.go.id
dig +short TXT _mta-sts.bengkayangkab.go.id
dig +short TXT _smtp._tls.bengkayangkab.go.id
dig +short CAA bengkayangkab.go.id
dig +short -x IP_PUBLIK                        # PTR harus mail.bengkayangkab.go.id
curl -s https://mta-sts.bengkayangkab.go.id/.well-known/mta-sts.txt
```
Gunakan juga [MXToolbox](https://mxtoolbox.com/SuperTool.aspx) (blacklist, SMTP diagnostics, DMARC, MTA-STS) dan [mail-tester.com](https://www.mail-tester.com/).

**Audit Docker dan host (di server)**
```bash
# Docker Bench for Security (https://github.com/docker/docker-bench-security)
git clone https://github.com/docker/docker-bench-security.git /opt/docker-bench-security
cd /opt/docker-bench-security && sudo ./docker-bench-security.sh
```
Temuan terkait kapabilitas DMS (NET_ADMIN) dan LXC dapat diabaikan dengan alasan yang sudah dicatat di sini.

## 6. Standar yang dirujuk

| Standar | Status (dicek 29 Nov 2026) | Dipakai untuk |
|---|---|---|
| RFC 8314 | Berlaku (diperbarui RFC 8997) | TLS implisit 465/993, STARTTLS wajib di 587 |
| RFC 9325 | Berlaku (diperbarui RFC 9852, RFC 10015) | Rekomendasi versi TLS dan cipher |
| RFC 6797 | Berlaku | HSTS |
| RFC 8461 | Berlaku | MTA-STS |
| RFC 8460 | Berlaku | Laporan TLS-RPT |
| RFC 7208 | Berlaku (diperbarui RFC 7372, 8553, 8616) | SPF |
| RFC 6376 | Berlaku (diperbarui RFC 8301, 8463, 8553, 8616) | DKIM, kunci RSA minimal 1024, dipakai 2048 |
| RFC 6698, 7672 | Berlaku | DANE (belum dipakai, perlu DNSSEC) |
| RFC 7489 | **Usang.** Digantikan RFC 9989 (DMARC, Mei 2026), RFC 9990 (pelaporan agregat), RFC 9991 (pelaporan kegagalan) | DMARC. Rekaman `v=DMARC1` tetap dipakai. Rekaman di repositori hanya memakai `p`, `rua`, dan `sp`. Bila menambah tag lain (misalnya `pct`), periksa dahulu apakah RFC 9989 masih mendefinisikannya. |

## 7. Pemeliharaan rutin

- Bulanan: periksa rilis baru [Roundcube](https://github.com/roundcube/roundcubemail/releases), [DMS](https://github.com/docker-mailserver/docker-mailserver/releases), dan [Caddy](https://github.com/caddyserver/caddy/releases). Ubah tag di `docker-compose.yml`, baca catatan rilis, lalu `docker compose pull && docker compose up -d`. Backup dahulu.
- Saat ada rilis keamanan Roundcube: perbarui dalam hitungan hari.
- Tinjau log: `docker compose logs --since 24h mailserver | grep -i -E 'warning|error|fail'`.
- Pastikan `scripts/sync-certs.sh` dan `scripts/backup.sh` berjalan dari cron, dan uji `restore.sh` di server cadangan setahun dua kali.
- Pantau kedaluwarsa PHP: cabang 8.4 mendapat dukungan keamanan sampai 31 Des 2028.

## Yang belum diuji

Sandbox pengembangan tidak punya Docker yang berfungsi, sehingga hal berikut belum dijalankan dan harus diperiksa saat deploy:

- `docker compose config` dan `docker compose up` (sintaks YAML saja yang diperiksa dengan `yaml.safe_load`).
- Start kontainer Roundcube dengan `cap_drop: ALL`, layout `public_html` Roundcube 1.7, mount CSS dan lambang di `plugins/branding_assets`, serta favicon.
- Perilaku CSP di browser (alur login, editor HTML, lampiran).
- Verifikasi sertifikat IMAP/SMTP dari Roundcube lewat alias jaringan, dan koneksi ManageSieve.
- Pemindaian TLS (testssl.sh) dan pemeriksaan eksternal (securityheaders, MXToolbox).
- Konfigurasi Rspamd `ratelimit.conf`, `postfix-main.cf`, dan `dovecot.cf` pada DMS 17 (hanya disusun dari dokumentasi).
- fail2ban dan nftables di dalam LXC.
- `php -l` (PHP lokal tidak dapat dijalankan karena pustaka `libgd` tidak ada). `custom.inc.php` ditinjau secara manual.

Yang sudah diuji: Caddyfile (adaptasi dan permintaan nyata dengan Caddy 2.11.9: header, blokir jalur, XFF), semua skrip dengan `bash -n` dan `shellcheck`, alur akun CSV (dengan `docker` dan `openssl` tiruan, hash diverifikasi), backup dan restore terenkripsi `age`, serta penolakan arsip dengan jalur berbahaya.

<!-- panel-admin:mulai -->
## 8. Panel admin akun email

Panel di `admin/` (hostname `ADMIN_HOSTNAME`) memungkinkan admin email mengelola akun tanpa akses ke server. Bagian ini menjelaskan modelnya. Cara pakai: [MENGELOLA-AKUN.md](MENGELOLA-AKUN.md#10-panel-admin-web).

**Aset yang dilindungi:** hash password semua akun (`postfix-accounts.cf`), kemampuan mereset password akun mana pun (artinya membaca surel akun itu), kuota dan alias, serta rahasia login admin panel (`data/admin/admins.json`).

**Batas kepercayaan:** internet (hanya Caddy yang terbuka) -> Caddy (IP allowlist, CSP, header) -> kontainer `admin-panel` (jaringan `mailnet`, tanpa port dipublikasikan) -> berkas konfigurasi DMS lewat mount. Panel tidak berbicara dengan Docker, Dovecot, atau Postfix. Perubahan sampai ke DMS lewat berkas yang diamati DMS.

**Kompromi mount (hak akses):**

| Mount | Mode | Alasan dan dampak |
|---|---|---|
| `./config/dms` ke `/dms` | rw | Perlu menulis `postfix-accounts.cf`, `dovecot-quotas.cf`, `postfix-virtual.cf`. DMS mengharuskan berkas itu di akar folder, dan penulisan atomik butuh rename dalam folder yang sama, jadi seluruh folder harus rw. |
| `user-patches.sh`, `quota-warning.sh`, `usage-report.sh`, `dovecot.cf`, `postfix-main.cf`, `fail2ban-jail.cf`, `rspamd/` (termasuk kunci DKIM) di `/dms` | ro (mount bersarang) | Berkas yang dijalankan atau dimuat DMS sebagai root tidak dapat ditimpa panel. Semua harus sudah ada di host sebelum `docker compose up`. Berkas DMS lain yang belum ada (mis. `postfix-master.cf`, `postfix-regexp.cf`) masih dapat dibuat panel. |
| `./data/mail-data` ke `/var/mail` | ro | Kotak surel milik vmail dengan mode 0700 dan panel (UID 10001, tanpa kapabilitas) tidak dapat membacanya; izin itu sengaja tidak dilonggarkan, karena ACL default tidak efektif untuk direktori 0700 yang dibuat Dovecot dan grup bersama membuka isi surel ke panel. Ukuran per akun dibaca dari `data/usage/usage-report.tsv` (mount `./data/usage` ke `/var/usage`, ro di panel, ditulis loop di mailserver oleh `config/dms/usage-report.sh`), bukan dari `/var/mail`. Tanpa laporan, pemakaian tampil "tidak diketahui" dan panel menampilkan banner peringatan. |
| `./data/mail-logs` ke `/var/log/mail` | ro | Login terakhir dari `mail.log`. |
| `./data/admin` ke `/data` | rw | Akun admin panel dan log audit. |

Alternatif yang ditolak: `docker.sock` (setara root di host, dan memberi kendali atas semua kontainer) serta helper berhak istimewa di sisi DMS (menambah permukaan serangan dan komponen yang harus dirawat). Dengan desain ini, kebocoran panel tidak memberi eksekusi perintah di host atau kontainer lain, tetapi memberi kendali atas akun email, yang tetap berdampak besar.

**Kontrol autentikasi:** password admin di-hash dengan scrypt, 2FA TOTP wajib didaftarkan pada login pertama, sesi di cookie `__Host-sid` (Secure, HttpOnly, SameSite), peran `superadmin` dan `helpdesk`, dan percobaan login dibatasi (5 kegagalan per nama atau per IP, lalu kunci 30 detik berlipat dua sampai 15 menit; sesi habis setelah 15 menit diam atau 8 jam; soket klien habis waktu 15 detik). Pembatasan IP lewat `ADMIN_ALLOW`.

**CSRF, CSP, dan header:** setiap permintaan POST membawa token CSRF. CSP `default-src 'none'` dengan skrip dan gaya hanya dari `'self'` (tanpa inline), `frame-ancestors 'none'`, `X-Frame-Options: DENY`, `X-Robots-Tag: noindex`, HSTS dari Caddy. Aplikasi hanya memakai pustaka standar Python (tanpa dependensi pihak ketiga yang harus ditambal), tidak memakai `subprocess`, dan `dms_store` hanya membuka tiga berkas dengan nama tetap di `/dms`: `postfix-accounts.cf`, `dovecot-quotas.cf`, dan `postfix-virtual.cf`. Hal ini diuji otomatis (`admin/tests/test_dms_files.py`): semua operasi store dijalankan dengan `open`, `os.open`, `os.replace`, dan `tempfile.mkstemp` dipantau, lalu diperiksa bahwa tidak ada berkas lain di folder DMS yang dibuka (berkas pancingan seperti kunci DKIM tidak tersentuh). Uji itu hanya mencakup kode `dms_store`, bukan bagian lain aplikasi.

**Audit:** login, kegagalan, perubahan akun, kuota, alias, dan pengelolaan admin dicatat di `data/admin/audit.log` tanpa password. Cookie dan header Authorization tidak masuk log Caddy.

**Hardening kontainer:** `read_only`, `tmpfs /tmp`, `cap_drop: ALL`, `no-new-privileges`, bukan root (UID 10001), `mem_limit` 96m, `pids_limit` 64.

**Risiko sisa:**

- Admin panel yang dibobol (password dan TOTP) dapat mereset password akun mana pun dan membaca surelnya lewat webmail. Karena itu 2FA, VPN atau IP allowlist, dan pemantauan log audit dianjurkan.
- `ADMIN_ALLOW` bawaan terbuka untuk semua IP. Wajib dibatasi di produksi.
- `config/dms/user-patches.sh` dijalankan DMS sebagai root. Berkas itu, `dovecot.cf`, `postfix-main.cf`, `fail2ban-jail.cf`, skrip yang dipasangnya, dan `rspamd/` dipasang ro di kontainer panel, jadi panel yang dibobol tidak dapat menimpanya. Sisanya: berkas DMS lain yang belum ada di folder (mis. `postfix-master.cf`) dapat dibuat panel dan dimuat DMS saat restart. Tambahkan berkas baru ke daftar mount ro di `docker-compose.yml` bila Anda membuatnya. Mount ro baru berlaku setelah `docker compose up -d admin`, dan hanya bila berkas itu ada saat kontainer dibuat. Belum diuji dengan Docker.
- Berkas sementara `.tmp-*` dapat tertinggal di `config/dms` bila panel dimatikan paksa saat menulis. DMS mengabaikannya; hapus manual.
- Orang yang dapat menjangkau panel dapat mengunci sementara nama admin yang diketahuinya dengan login gagal berulang. Batasi `ADMIN_ALLOW`.
- Penulisan bersamaan lewat CLI DMS dan panel tidak dikunci satu sama lain.
- Hash scrypt dan rahasia TOTP di `data/admin/admins.json` ikut backup (terenkripsi).

**Yang belum diuji untuk panel:** `docker build` dan menjalankan image `python:3.12-alpine3.23` (uji hanya di Python 3.11 lokal), pembacaan berkas akun oleh DMS/Dovecot sungguhan, penguraian `mail.log` DMS sungguhan, tampilan di browser, `docker compose up` (YAML hanya dibaca dengan parser), perilaku `ADMIN_ALLOW` dan `X-Real-IP` pada permintaan nyata (hanya `caddy validate`), penerbitan Let's Encrypt untuk hostname panel, serta pembuatan izin `setfacl`/`chown` oleh `setup.sh` (hanya `bash -n`). Tidak ada uji penetrasi. Juga belum dijalankan: mount ro bersarang di atas bind mount rw (Docker), cron `usage-report` di DMS 17 (skrip hanya diuji dengan `BASE` sementara), `dovecot-lda -o quota_enforce=no` di Dovecot 2.4 sungguhan (opsi ini ada di dokumentasi resmi, tetapi jalur biner `/usr/lib/dovecot/dovecot-lda` di DMS 17 belum dicek; kegagalan kini dicatat lewat `logger`), dan uji izin baca untuk pengguna non-root hanya dijalankan manual lewat `setpriv` (uji otomatis dilewati bila berjalan sebagai root).
<!-- panel-admin:selesai -->

## Sumber

Diakses 29 November 2026.

- Roundcube 1.7.7 dan 1.6.22 (catatan rilis keamanan): https://github.com/roundcube/roundcubemail/releases
- Image Docker Roundcube (Dockerfile, entrypoint, varian nonroot): https://github.com/roundcube/roundcubemail-docker
- Tag image: https://hub.docker.com/r/roundcube/roundcubemail/tags dan https://hub.docker.com/_/caddy/tags
- Dukungan versi PHP: https://www.php.net/supported-versions.php
- PHP 8.5 deprecated: https://www.php.net/manual/en/migration85.deprecated.php
- PHP 8.6 deprecated: https://www.php.net/manual/en/migration86.deprecated.php
- PHP RFC: https://wiki.php.net/rfc
- docker-mailserver v17.0.0, v16.0.0 (rilis dan CHANGELOG): https://github.com/docker-mailserver/docker-mailserver/blob/v17.0.0/CHANGELOG.md
- DMS variabel lingkungan: https://github.com/docker-mailserver/docker-mailserver/blob/v17.0.0/docs/content/config/environment.md
- DMS Rspamd: https://github.com/docker-mailserver/docker-mailserver/blob/v17.0.0/docs/content/config/security/rspamd.md
- Rspamd ratelimit: https://docs.rspamd.com/modules/ratelimit
- Caddy: https://caddyserver.com/docs/caddyfile dan https://github.com/caddyserver/caddy/releases
- RFC 8314: https://www.rfc-editor.org/info/rfc8314
- RFC 9325: https://www.rfc-editor.org/info/rfc9325
- RFC 6797: https://www.rfc-editor.org/info/rfc6797
- RFC 8461: https://www.rfc-editor.org/info/rfc8461
- RFC 8460: https://www.rfc-editor.org/info/rfc8460
- RFC 7208: https://www.rfc-editor.org/info/rfc7208
- RFC 6376: https://www.rfc-editor.org/info/rfc6376
- RFC 6698: https://www.rfc-editor.org/info/rfc6698
- RFC 7489 (usang): https://www.rfc-editor.org/info/rfc7489
- RFC 9989 (DMARC): https://datatracker.ietf.org/doc/rfc9989/
- testssl.sh: https://testssl.sh
- Docker Bench for Security: https://github.com/docker/docker-bench-security
- securityheaders.com: https://securityheaders.com/
- MXToolbox: https://mxtoolbox.com/SuperTool.aspx
- Swaks: https://www.jetmore.org/john/code/swaks/
