#!/bin/bash
# Dijalankan DMS (sebagai root) saat kontainer mulai, sebelum Dovecot hidup.
# 1. Memasang pesan peringatan kuota berbahasa Indonesia sebagai pengganti skrip bawaan DMS.
# 2. Memasang cron laporan pemakaian per kotak surel untuk panel admin (panel tidak membaca isi /var/mail).
# Kegagalan di sini tidak boleh menghentikan mailserver, jadi skrip bawaan dibiarkan bila gagal.
# Berkas ini dan skrip yang dipasangnya dipasang ro di kontainer admin (docker-compose.yml).
SRC=/tmp/docker-mailserver/quota-warning.sh
DST=/usr/local/bin/quota-warning
if [[ -f "$SRC" ]]; then
  install -m 0755 -o root -g root "$SRC" "$DST" \
    && echo "user-patches: quota-warning berbahasa Indonesia dipasang" \
    || echo "user-patches: gagal memasang quota-warning, memakai bawaan DMS" >&2
fi

REPORT_SRC=/tmp/docker-mailserver/usage-report.sh
REPORT_DST=/usr/local/bin/usage-report
if [[ -f "$REPORT_SRC" ]]; then
  if install -m 0755 -o root -g root "$REPORT_SRC" "$REPORT_DST" \
    && printf '*/15 * * * * root %s >/dev/null 2>&1\n' "$REPORT_DST" >/etc/cron.d/usage-report \
    && chmod 0644 /etc/cron.d/usage-report; then
    echo "user-patches: laporan pemakaian kotak surel dijadwalkan (tiap 15 menit)"
    "$REPORT_DST" >/dev/null 2>&1 &
  else
    echo "user-patches: gagal memasang laporan pemakaian, panel memakai pemindaian langsung" >&2
  fi
fi
exit 0
