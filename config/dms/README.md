# Konfigurasi docker-mailserver

Folder ini dipasang ke `/tmp/docker-mailserver`. File berikut dibuat otomatis
dan tidak di-commit (berisi data akun dan kunci): `postfix-accounts.cf`,
`postfix-virtual.cf`, `dovecot-quotas.cf`, `opendkim/`, `rspamd/dkim/`.

- `dovecot.cf`: penyetelan Dovecot tambahan. Sintaks harus Dovecot 2.4 (DMS 16 ke atas).
- `postfix-main.cf`: penguatan Postfix (VRFY mati, batas laju AUTH, banner).
- `rspamd/override.d/ratelimit.conf`: batas kirim per akun lewat Rspamd.
- Kunci DKIM dibuat oleh `scripts/setup.sh` (`setup config dkim`).
- Batas ukuran pesan diatur lewat `MESSAGE_SIZE_LIMIT` di `.env`.
- Kuota per akun diatur lewat kolom `quota_mb` di CSV akun.
- `fail2ban-jail.cf`: mengecualikan localhost dan subnet `mailnet` (172.28.0.0/24) dari pemblokiran, agar kegagalan login webmail tidak memblokir kontainer Roundcube.
- `scripts/setup.sh` tidak membuat alias postmaster. Buat akun `ADMIN_EMAIL` lewat CSV akun, atau alias dengan `docker exec mailserver setup alias add postmaster@DOMAIN tujuan@DOMAIN`.
