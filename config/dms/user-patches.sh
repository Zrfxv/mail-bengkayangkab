#!/bin/bash
# Dijalankan DMS (sebagai root) saat kontainer mulai, sebelum Dovecot hidup.
# Memasang pesan peringatan kuota berbahasa Indonesia sebagai pengganti skrip bawaan DMS.
# Kegagalan di sini tidak boleh menghentikan mailserver, jadi skrip bawaan dibiarkan bila gagal.
SRC=/tmp/docker-mailserver/quota-warning.sh
DST=/usr/local/bin/quota-warning
if [[ -f "$SRC" ]]; then
  install -m 0755 -o root -g root "$SRC" "$DST" \
    && echo "user-patches: quota-warning berbahasa Indonesia dipasang" \
    || echo "user-patches: gagal memasang quota-warning, memakai bawaan DMS" >&2
fi
exit 0
