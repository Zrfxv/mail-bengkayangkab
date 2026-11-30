# Audit keamanan dan keandalan rilis 1.0 (backend, konfigurasi, skrip)

Cakupan: panel admin (`admin/app`), `config/dms`, Roundcube (`custom.inc.php`, plugin `branding`), Caddyfile,
`docker-compose.yml`, dan `scripts/`. Audit UI, responsif, dan dokumentasi dicatat terpisah oleh pekerjaan lain.
Bagian "Yang tidak dapat dijalankan di lingkungan audit" menjelaskan batas verifikasi.

Skala tingkat: Tinggi (dapat dieksploitasi atau menyebabkan kehilangan data), Sedang, Rendah.
Prioritas: P1 segera, P2 sebelum produksi penuh, P3 bila ada waktu.

## Perbaikan yang dibuat pada audit ini

| Area | Temuan | Tingkat | Status | Prioritas |
|---|---|---|---|---|
| Sertifikat | Sinkronisasi sertifikat Caddy ke mailserver bergantung pada cron host (`scripts/sync-certs.sh`). Bila cron tidak dipasang, sertifikat Let's Encrypt kedaluwarsa dalam 90 hari dan SMTP/IMAP gagal TLS. | Tinggi | Diperbaiki: loop `config/dms/cert-sync.sh` di dalam mailserver tiap 10 menit, memeriksa pasangan sertifikat dan kunci, menyalin atomik, lalu `postfix reload` dan `doveadm reload`. `sync-certs.sh` tetap ada untuk setup awal. | P1 |
| Pemantauan | Tidak ada peringatan disk penuh, sertifikat hampir habis, atau backup basi; hanya `healthcheck.sh` manual. | Tinggi | Diperbaiki: `config/dms/stack-alerts.sh` tiap 15 menit mengirim surel ke `ADMIN_EMAIL`, dengan batas pengulangan dan surel pemulihan. | P1 |
| Panel admin | Kegagalan menulis `audit.log` (disk penuh, izin) melempar galat dan aksi yang sudah berjalan berakhir 500. | Sedang | Diperbaiki: galat ditangkap, entri ditulis ke stderr (`docker compose logs admin`). Diuji. | P2 |
| Panel admin | Jumlah sambungan serentak tidak dibatasi, sedangkan `pids_limit` kontainer 64. Sambungan lambat yang lolos dari Caddy dapat menghabiskan utas dan menggagalkan healthcheck. | Sedang | Diperbaiki: `LimitedServer` membatasi 40 sambungan serentak, sisanya ditutup. Diuji. | P2 |
| Panel admin | `DmsStore.add_account` dan `set_password` menyisipkan hash langsung ke baris berkas akun DMS tanpa validasi bentuk. Hash saat ini selalu dibuat panel, tetapi bila kode berubah, baris baru atau `\|` dapat menyuntikkan akun. | Rendah | Diperbaiki: hanya `{SHA512-CRYPT}` + karakter hash yang diterima. Diuji. | P3 |
| Skrip | `scripts/add-accounts-from-csv.sh` menulis `postfix-accounts.cf` tanpa kunci yang dipakai panel (`data/admin/.dms.lock`), sehingga penulisan bersamaan dapat saling menimpa. | Sedang | Diperbaiki: skrip memakai `flock` pada berkas kunci yang sama bila ada. Diuji. | P2 |
| Skrip | `scripts/restore.sh` hanya memeriksa jalur arsip. Tautan simbolik ke `/etc` atau `..` lolos dan entri berikutnya dapat menulis di luar proyek. Kunci publik backup bukan rahasia, jadi arsip palsu mungkin dibuat siapa pun yang dapat menulis ke `backups/`. | Sedang | Diperbaiki: arsip berisi tautan mutlak atau `..` ditolak sebelum ekstraksi. Diuji (`test-restore.sh`). | P2 |
| Skrip | `restore.sh` tidak membaca `ADMIN_UID` dari `.env` hasil pemulihan, sehingga `data/admin` bisa dimiliki UID salah bila nilainya bukan bawaan. | Rendah | Diperbaiki. | P3 |
| Skrip | `sync-certs.sh` menyalin langsung ke `fullchain.pem`, sehingga Postfix/Dovecot dapat membaca berkas setengah jadi. | Rendah | Diperbaiki: berkas sementara lalu rename. | P3 |
| Compose | Skrip baru di `config/dms` (folder rw untuk panel) akan dapat ditimpa panel lalu dijalankan root di mailserver. | Tinggi | Diperbaiki: `cert-sync.sh` dan `stack-alerts.sh` dipasang `ro` di kontainer admin. Test statis `test_compose.py` mewajibkan setiap `.sh` dan `.cf` di `config/dms` dipasang ro. | P1 |

## Hasil pemeriksaan tanpa perubahan (sudah baik)

| Area | Pemeriksaan | Hasil |
|---|---|---|
| Panel admin | Cookie sesi | `HttpOnly`, `SameSite=Strict`, `Secure`, awalan `__Host-`. Baik. |
| Panel admin | CSRF | Semua POST wajib token. Baik. |
| Panel admin | Batas isi permintaan, tipe konten, jumlah field, timeout soket 15 detik | Ada (`max_body`, 413/415, `max_num_fields`). Baik. |
| Panel admin | Penguncian login, 2FA, perangkat tepercaya | Ada, dengan penyimpanan atomik. Berkas rusak dikarantina atau dianggap kosong, tidak membuat panel mati. |
| Panel admin | Penulisan berkas DMS | `flock` + tulis atomik + fsync. Hanya lima berkas daftar putih (diuji). Validasi alamat memakai `fullmatch` ASCII sehingga baris baru tidak lolos. |
| Panel admin | Retensi dan rotasi audit | 5 MB x 3 berkas, pemangkasan sesuai `AUDIT_RETENTION_DAYS`. Baik. |
| Roundcube | `custom.inc.php`, `branding.php` | `php -l` bersih. Semua teks banner lewat `htmlspecialchars`. Berkas status dibaca ro dengan parsing ketat. |
| Caddy | Header, TLS 1.2+, blokir jalur sensitif, log tanpa cookie | Baik. `caddy validate` lolos (v2.11.9, `XDG_DATA_HOME` diarahkan ke `/tmp` agar CA lokal dapat dibuat). |
| Compose | Port publik | Hanya 25, 80, 443, 465, 587, 993 (dijaga `test_compose.py`). `no-new-privileges`, `cap_drop`, `read_only` pada admin dan caddy, batas memori dan pids, rotasi log json-file, healthcheck semua layanan. |
| Skrip | `set -euo pipefail`, `umask 077`, kata sandi lewat stdin atau berkas, bukan argumen | Baik (`backup.sh`, `admin-basic-auth.sh`, `migrate-imapsync.sh`, `add-accounts-from-csv.sh`). |
| Backup | Enkripsi kunci publik (age atau gpg), berkas `.partial` lalu rename, menolak tanpa penerima | Baik. |

## Rekomendasi yang tidak diterapkan

| Area | Temuan | Tingkat | Alasan tidak diterapkan | Prioritas |
|---|---|---|---|---|
| Backup | Penjadwalan `scripts/backup.sh` masih perlu cron atau timer systemd di host. Peringatan backup basi kini membantu mendeteksinya, tetapi tidak membuat backup. | Sedang | Backup butuh akses root ke seluruh `data/` dan biner `age`. Menjalankannya dari dalam kontainer berarti menambah image atau mount penuh data ke layanan baru. Kompleksitas dan risiko lebih besar daripada manfaatnya untuk rilis ini. Dokumentasikan timer systemd. | P2 |
| Backup | `data/roundcube/db` (SQLite) disalin saat Roundcube berjalan, sehingga bisa tidak konsisten pada saat tulis. | Rendah | Perlu `sqlite3 .backup` atau menghentikan layanan. Dampak: sesi dan preferensi, bukan surel. | P3 |
| Compose | Image dipatok ke tag persis, belum ke digest `@sha256`. | Rendah | Digest tidak dapat dibaca tanpa registri (Docker tidak tersedia di lingkungan audit), dan tebakan akan merusak pull. | P3 |
| Compose | `mailserver` tanpa `read_only`, `no-new-privileges`, dan `cap_drop`. | Sedang | DMS memakai supervisord sebagai root, binary setgid Postfix, dan menulis ke banyak jalur. Pengerasan ini memutus layanan (lihat komentar di compose). | P3 |
| Skrip | `migrate-imapsync.sh` memakai image `gilleslamiral/imapsync` tanpa tag. | Rendah | Skrip sekali pakai untuk migrasi. Tag yang valid tidak dapat diverifikasi tanpa registri. Patok tag sebelum migrasi. | P3 |
| Skrip | `add-accounts-from-csv.sh` tidak memeriksa domain alamat (panel memeriksanya). | Rendah | CSV disiapkan admin, dan DMS menolak domain yang tidak dilayani. Tidak ada jalur eksploitasi. | P3 |
| Panel admin | Sesi disimpan di memori: restart kontainer memaksa semua admin login ulang. | Rendah | Disengaja (lebih aman, tidak ada sesi di disk). | P3 |
| Alert | Peringatan dikirim lewat Postfix lokal. Bila Postfix sendiri mati atau disk penuh sampai antrean gagal, surel peringatan ikut gagal. | Sedang | Tanpa kanal luar (webhook, SMS) tidak ada jalan keluar, dan stack ini sengaja tidak punya ketergantungan keluar. Tetap jalankan `scripts/healthcheck.sh` berkala. | P2 |

## Variabel `.env` baru dan catatan migrasi

Semua variabel opsional dan punya bawaan aman di `docker-compose.yml`, jadi `.env` lama tetap berfungsi tanpa diubah.
Daftar ini juga ada di `.env.example`.

| Variabel | Bawaan | Fungsi |
|---|---|---|
| `ALERTS_ENABLED` | `1` | `0` mematikan semua peringatan otomatis. |
| `ALERT_DISK_PERCENT` | `85` | Batas pemakaian disk (persen). |
| `ALERT_CERT_DAYS` | `14` | Peringatan bila sertifikat berakhir dalam sekian hari. |
| `ALERT_BACKUP_MAX_HOURS` | `48` | Peringatan bila backup terbaru lebih tua dari sekian jam. `0` mematikan. |
| `ALERT_REPEAT_HOURS` | `24` | Jeda minimal pengiriman ulang peringatan yang sama. |

Catatan migrasi (server yang sudah berjalan):

1. `sudo git pull`, lalu `docker compose up -d` agar mailserver dan admin dibuat ulang. Mailserver harus dibuat ulang karena mount baru
   (`./data/caddy:/caddy-data:ro`, `./backups:/backups:ro`, `./data/certs:/certs` tidak lagi ro) dan `user-patches.sh` hanya berjalan saat start.
2. Pastikan folder `backups/` ada di host (dibuat `scripts/setup.sh` dan `scripts/fix-permissions.sh`). Bila tidak ada, Docker membuatnya milik root, yang tetap berfungsi.
3. Setelah start, `docker logs mailserver` memuat `user-patches: cert-sync berjalan tiap 600 detik` dan `stack-alerts berjalan tiap 900 detik`.
4. Entri cron lama untuk `scripts/sync-certs.sh` dapat dihapus. Tetap aman bila dibiarkan (hasilnya sama, penulisan atomik).
5. Peringatan backup akan muncul 48 jam setelah start bila `backups/` kosong atau lama. Atur penjadwalan backup (lihat rekomendasi di atas) atau set `ALERT_BACKUP_MAX_HOURS=0`.
6. Uji peringatan: `docker exec -e ALERT_DISK_PCT_OVERRIDE=99 mailserver /usr/local/bin/stack-alerts`, lalu cek kotak surel `ADMIN_EMAIL`.
   Hapus status dengan `docker exec mailserver rm -rf /var/mail-state/stack-alerts`.

## Yang tidak dapat dijalankan di lingkungan audit

- Docker tidak dapat dipakai, jadi `docker compose config`, start kontainer nyata, dan loop `user-patches.sh` di DMS tidak diuji.
  Skrip `cert-sync.sh` dan `stack-alerts.sh` diuji sebagai skrip mandiri (`scripts/tests/test-cert-sync.sh`, `test-stack-alerts.sh`), bukan di dalam DMS.
- `openssl` tidak ada di lingkungan audit: pemeriksaan pasangan sertifikat-kunci di `cert-sync.sh` dan peringatan kedaluwarsa sertifikat di
  `stack-alerts.sh` (cabang `openssl`) tidak dijalankan. Kode itu dilewati bila `openssl` tidak ada, dan uji sertifikat otomatis aktif bila `openssl` tersedia.
  Image DMS memuat `openssl`.
- `shellcheck` tidak tersedia. Hanya `bash -n` yang dijalankan.
- Email peringatan lewat `sendmail` Postfix tidak diuji (diganti skrip palsu pada uji).
- `caddy validate` dijalankan dengan biner di `.scratch` dan lolos.
