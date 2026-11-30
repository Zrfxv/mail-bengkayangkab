# Konfigurasi docker-mailserver

Folder ini dipasang ke `/tmp/docker-mailserver`. File berikut dibuat otomatis
dan tidak di-commit (berisi data akun dan kunci): `postfix-accounts.cf`,
`postfix-virtual.cf`, `dovecot-quotas.cf`, `opendkim/`, `rspamd/dkim/`.

- `dovecot.cf`: penyetelan Dovecot tambahan. Sintaks harus Dovecot 2.4 (DMS 16 ke atas).
- `user-patches.sh` dan `quota-warning.sh`: DMS menjalankan `user-patches.sh` saat mulai, yang memasang `quota-warning.sh` (surel peringatan kuota 80%, 95%, dan pulih, berbahasa Indonesia) menggantikan skrip bawaan DMS. Kuota bawaan akun dari `DEFAULT_QUOTA_MB` (lewat `POSTFIX_MAILBOX_SIZE_LIMIT` di compose), bukan dari `dovecot.cf`.
- `usage-report.sh`: dijalankan `user-patches.sh` saat kontainer mulai dan lalu tiap 5 menit (loop latar, bukan cron), menulis `/var/usage/usage-report.tsv` (host: `data/usage/`) yang dibaca panel admin. Periksa dengan `scripts/check-usage-report.sh`.
- `lastlogin-report.sh`: loop latar tiap 5 menit dari `user-patches.sh`, merangkum login terakhir tiap akun dari `mail.log` (Dovecot 2.3 `Login:` dan 2.4 `Logged in:`, serta `sasl_username` Postfix) ke `/var/usage/last-login.tsv`, dibaca panel untuk kolom Login terakhir dan filter Tidak aktif. Dimatikan dengan `LASTLOGIN_COLLECT=0`. Plugin `last_login` Dovecot sengaja tidak dipakai (sintaks 2.4 berbeda dan butuh penyimpanan bersama yang tak dapat diuji tanpa Docker).
- `postfix-send-access.cf` dan `postfix-receive-access.cf`: tabel access Postfix yang ditulis panel admin (pembatasan kirim dan terima per akun, tidak di-commit). `user-patches.sh` membuatnya bila belum ada dan memasangnya ke `main.cf`. `holdq-worker.sh`: pemroses antrean tahan. Penjelasan di `docs/ANTREAN-TAHAN.md`.
- `pensiun-digest.sh`: loop latar tiap jam dari `user-patches.sh`; mengirim satu surel ringkasan pensiun per bulan ke `ADMIN_EMAIL` (akun pensiun bulan depan, sudah pensiun belum dihapus, kontrak, jumlah data belum diisi, tautan `https://ADMIN_HOSTNAME/pensiun`). Membaca `/var/pensiun/status.tsv` (host: `data/pensiun/`, ditulis panel saat data berubah dan tiap jam, tanpa NIP dan tanggal lahir utuh, tetapi tanggal pensiun mengungkap bulan dan tahun lahir; mode 0600); berkas hilang atau lebih tua dari 48 jam: tidak mengirim. Status bulan terakhir di `/var/mail-state/stack-alerts/pensiun-digest.last`. Dimatikan dengan `PENSIUN_DIGEST_ENABLED=0` atau `ALERTS_ENABLED=0`; hari kirim dengan `PENSIUN_DIGEST_DAY` (1..28). Uji: `scripts/tests/test-pensiun-digest.sh`.
- `mailops-worker.sh`: pekerja arsip dan pembersihan kotak surel akun yang dihapus (`intake` tiap 5 detik, `process` tiap 60 detik, keduanya dari `user-patches.sh`). Panel hanya menaruh permintaan di `data/mailops/req`. Arsip di `data/archive` (root, 700). Variabel: `MAILBOX_PURGE_ENABLED`, `MAILBOX_PURGE_GRACE_DAYS`, `ARCHIVE_ENCRYPTION`. Penjelasan: `docs/PENSIUN-DAN-ARSIP.md`. Uji: `scripts/tests/test-mailops-worker.sh`.
- Berkas di folder ini yang dijalankan DMS sebagai root dipasang ro di kontainer `admin` (lihat `docker-compose.yml`).
- `postfix-main.cf`: penguatan Postfix (VRFY mati, batas laju AUTH, banner).
- `rspamd/override.d/ratelimit.conf`: batas kirim per akun lewat Rspamd.
- Kunci DKIM dibuat oleh `scripts/setup.sh` (`setup config dkim`).
- Batas ukuran pesan diatur lewat `MESSAGE_SIZE_LIMIT` di `.env`.
- Kuota per akun diatur lewat kolom `quota_mb` di CSV akun.
- `fail2ban-jail.cf`: mengecualikan localhost dan subnet `mailnet` (172.28.0.0/24) dari pemblokiran, agar kegagalan login webmail tidak memblokir kontainer Roundcube.
- `scripts/setup.sh` tidak membuat alias postmaster. Buat akun `ADMIN_EMAIL` lewat CSV akun, atau alias dengan `docker exec mailserver setup alias add postmaster@DOMAIN tujuan@DOMAIN`.
