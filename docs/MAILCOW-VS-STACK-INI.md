# Mailcow dibandingkan dengan stack ini

Pertanyaan: Mailcow tampak lengkap dan sudah punya pengelolaan email bawaan, tetapi kontainernya banyak. Apakah sebaiknya pindah ke Mailcow? Jawaban singkat: **tidak untuk server ini sekarang**. Alasan utamanya ada tiga: Mailcow secara resmi tidak mendukung LXC, kebutuhan RAM-nya melebihi 4 GB, dan untuk satu domain dengan beberapa puluh akun, fitur tambahannya belum sebanding dengan beban pemeliharaannya.

## Sumber dan apa yang diverifikasi

Diperiksa pada 30 November 2026:

- [Prepare your system (prerequisite)](https://docs.mailcow.email/getstarted/prerequisite-system/), dokumentasi resmi mailcow: dockerized. Sumber untuk kebutuhan RAM, disk, OS, dan dukungan LXC.
- [docker-compose.yml di repositori mailcow-dockerized](https://github.com/mailcow/mailcow-dockerized/blob/master/docker-compose.yml) (cabang `master`). Sumber untuk daftar kontainer.
- [generate_config.sh di repositori yang sama](https://github.com/mailcow/mailcow-dockerized/blob/master/generate_config.sh). Sumber untuk perilaku `SKIP_CLAMD` dan `SKIP_FTS`.

Daftar fitur Mailcow di tabel perbandingan berasal dari pengetahuan umum tentang Mailcow, belum dibuka satu per satu di dokumentasinya pada tanggal ini. Cek ulang di [docs.mailcow.email](https://docs.mailcow.email/) sebelum memutuskan.

## Persyaratan Mailcow saat ini

Dari halaman prerequisite:

| Hal | Isi dokumentasi |
|---|---|
| RAM | Minimum **6 GiB + 1 GiB swap** (konfigurasi bawaan). Sekitar 8 GiB disarankan untuk 5 sampai 10 pengguna. Kantor dengan 15 ponsel (ActiveSync) dan sekitar 50 koneksi IMAP bersamaan disarankan 16 GiB |
| Disk | 20 GiB tanpa surel |
| ClamAV dan FTS | Boros RAM. Dapat dimatikan di `mailcow.conf` dengan `SKIP_CLAMD=y` dan `SKIP_FTS=y` |
| SOGo | Satu worker dapat memakai sekitar 350 MiB sebelum dibersihkan. Bawaan 20 worker |
| Platform | Dokumentasi menyatakan **jangan memasang Mailcow di OpenVZ, LXC, atau platform kontainer lain**. KVM, ESX, Hyper-V dan virtualisasi penuh lain didukung |
| OS | Debian 11 sampai 13, Ubuntu 22.04 atau lebih baru, Alma 8 dan 9, Rocky 9 |

Catatan koreksi: dokumentasi **tidak** menyebut angka 4 GB sebagai batas yang cukup bila ClamAV dan FTS dimatikan. Angka minimum tetap 6 GiB. `generate_config.sh` hanya menawarkan mematikan ClamAV bila RAM host 2,5 GiB atau kurang. Menjalankan Mailcow di 4 GB dengan ClamAV dan FTS dimatikan mungkin berjalan, tetapi di luar yang didokumentasikan, sehingga tidak dapat dijadikan dasar rencana.

Server ini: 4 GB RAM, LXC unprivileged di Proxmox, Ubuntu 26.04. RAM (4 GB lawan minimum 6 GiB) dan platform (LXC) tidak memenuhi syarat. Ubuntu 26.04 termasuk "22.04 atau lebih baru" di tabel, tetapi bukan versi yang disebut diuji.

## Jumlah kontainer

| | Stack ini | Mailcow |
|---|---|---|
| Kontainer | 4: `mailserver` (docker-mailserver 17.0.0), `roundcube`, `caddy`, `admin-panel` | 18 layanan di `docker-compose.yml`: unbound, mysql, redis, clamd, rspamd, php-fpm, sogo, dovecot, postfix, postfix-tlspol, memcached, nginx, acme, netfilter, watchdog, dockerapi, olefy, ofelia |
| Basis data | Tidak ada. Akun dan alias berupa berkas teks yang dibaca DMS | MariaDB |
| Batas memori kontainer di server ini | `.env.example`: 2 GB mailserver, 384 MB Roundcube, 128 MB Caddy, 96 MB admin (host 4 GB) | Tidak dibatasi per kontainer secara bawaan. Kebutuhan mengikuti tabel di atas |

Banyaknya kontainer berarti lebih banyak proses yang harus dipantau, diperbarui, dan diamankan. Tiap kontainer punya jendela kerentanan sendiri.

## Fitur: yang ada di Mailcow dan celahnya di stack ini

| Fitur | Mailcow | Stack ini |
|---|---|---|
| Antarmuka admin web | Lengkap | Panel sendiri (`admin/`): tambah, nonaktifkan, hapus akun, kuota, alias, reset password, audit, 2FA admin, peran superadmin dan helpdesk |
| Admin per domain (domain admin) | Ada | Tidak ada. Hanya dua peran global |
| Banyak domain | Ada, terkelola di UI | Panel dibatasi satu domain (`ALLOWED_DOMAIN`) |
| Sinkronisasi dari server lain (sync job, imapsync) | Ada di UI, per pengguna | Skrip `scripts/migrate-imapsync.sh` dijalankan admin dari terminal |
| Karantina spam | Ada, dengan pemberitahuan ke pengguna | Tidak ada. Rspamd menandai atau menolak, surel spam masuk ke folder Junk |
| Webmail dan groupware | SOGo: surat, kalender, kontak, ActiveSync | Roundcube dengan tema instansi. Tanpa kalender, kontak bersama, atau ActiveSync |
| Kata sandi aplikasi | Ada | Tidak ada. Satu password per akun |
| Kebijakan TLS per tujuan (TLS policy map) | Ada | Tidak ada di UI. DMS mendukung lewat berkas konfigurasi Postfix |
| Perlindungan brute force | `netfilter-mailcow` | fail2ban bawaan DMS, plus `login_rate_limit` Roundcube dan penguncian login di panel |
| Pencarian isi surel (FTS) | Ada (Flatcurve) | Tidak aktif |
| Pengguna ganti password sendiri | Ada | Belum (lihat [MENGELOLA-AKUN.md](MENGELOLA-AKUN.md#8-mengapa-pengguna-belum-bisa-ganti-password-sendiri-di-webmail)). Pengguna meminta admin |
| Antivirus | ClamAV (opsional) | ClamAV (`ENABLE_CLAMAV`, aktif di host 4 GB) |
| Pembaruan | Skrip `update.sh` bawaan | Manual: ubah tag image, `docker compose pull`, uji |

## Biaya migrasi dari kondisi sekarang

- Pindah ke Mailcow berarti membangun ulang di mesin baru: VM KVM (bukan LXC) dengan RAM minimal 6 GiB, lebih baik 8 GiB.
- Akun dan password harus dibuat ulang di Mailcow (impor CSV tersedia, tetapi hash password DMS tidak otomatis cocok, jadi pengguna perlu password baru).
- Surel dipindahkan lagi dengan imapsync (Mailcow menyediakan fiturnya), padahal migrasi dari cPanel lama ke stack ini sedang atau baru selesai.
- DKIM dibuat ulang, rekaman DNS (`mail._domainkey`, kemungkinan PTR bila IP berubah) diubah lagi, dan pengguna menyesuaikan klien bila nama host berubah.
- Panel admin, tema Roundcube, dan dokumen di repo ini tidak terpakai lagi.

## Keamanan dan pemeliharaan

- Stack ini lebih kecil: 4 kontainer, tanpa basis data, tanpa `docker.sock` yang dipasang ke layanan web. Permukaan serangannya lebih sempit dan lebih mudah dipahami satu orang.
- Mailcow punya kontainer `dockerapi-mailcow` yang berinteraksi dengan Docker untuk kebutuhan UI dan watchdog, dan memakai MariaDB, PHP, serta SOGo. Itu lebih banyak komponen yang harus diperbarui rutin. Mailcow aktif dikembangkan dan menyediakan `update.sh`, sehingga beban pembaruan lebih ringan dibanding merakit sendiri, tetapi pembaruan yang rusak tetap harus diperbaiki sendiri.
- Stack ini membebani Anda dengan perawatan panel admin sendiri (`admin/`) dan tema Roundcube. Mailcow memberi UI yang dirawat komunitas dan perusahaan pengembangnya.

## Rekomendasi

**Tetap di stack ini** selama: satu domain, puluhan sampai beberapa ratus akun, admin pusat (tidak perlu admin per dinas), server 4 GB di LXC, dan kebutuhan utama surel serta webmail.

**Pertimbangkan Mailcow bila** minimal satu hal berikut menjadi kenyataan:

1. RAM dapat dinaikkan ke **8 GB atau lebih** dan server dipindah ke **VM KVM** (bukan LXC).
2. Banyak domain (mis. tiap dinas atau kecamatan punya domain sendiri).
3. Perlu **admin per domain**: operator dinas mengelola akun sendiri tanpa akses ke dinas lain.
4. Perlu kalender, kontak bersama, atau ActiveSync di ponsel.
5. Pengguna perlu karantina spam mandiri, kata sandi aplikasi, atau sinkronisasi dari akun lain lewat UI.

Selama belum, perbaikan yang lebih murah ada di stack ini: tambah fitur panel yang benar-benar diminta, aktifkan `p=quarantine` DMARC setelah laporan bersih, dan jadwalkan [backup](PINDAH-SERVER.md). Dasar pemilihan stack ini dijelaskan di [KELAYAKAN-2GB.md](KELAYAKAN-2GB.md).
