# Konfigurasi docker-mailserver

Folder ini dipasang ke `/tmp/docker-mailserver`. File berikut dibuat otomatis
dan tidak di-commit (berisi data akun dan kunci): `postfix-accounts.cf`,
`postfix-virtual.cf`, `dovecot-quotas.cf`, `opendkim/`, `rspamd/dkim/`.

- `dovecot.cf`: penyetelan Dovecot tambahan.
- Kunci DKIM dibuat oleh `scripts/setup.sh` (`setup config dkim`).
- Batas ukuran pesan diatur lewat `MESSAGE_SIZE_LIMIT` di `.env`.
- Kuota per akun diatur lewat kolom `quota_mb` di CSV akun.
- Alias postmaster dibuat oleh `scripts/setup.sh`.
