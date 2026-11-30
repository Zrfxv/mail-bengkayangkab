#!/bin/bash
# Dijalankan DMS (sebagai root) saat kontainer mulai, sebelum Dovecot hidup.
# 1. Memasang pesan peringatan kuota berbahasa Indonesia sebagai pengganti skrip bawaan DMS.
# 2. Memasang loop laporan pemakaian per kotak surel untuk panel admin (panel tidak membaca isi /var/mail).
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
# Laporan ditulis ke /var/usage (host: data/usage). Memakai loop latar, bukan cron: cron di kontainer
# bergantung pada PAM dan daemon cron, dan kegagalannya diam-diam. Loop ini berhenti bersama kontainer.
if [[ -f "$REPORT_SRC" ]]; then
  if install -m 0755 -o root -g root "$REPORT_SRC" "$REPORT_DST" && mkdir -p /var/usage; then
    rm -f /etc/cron.d/usage-report
    if timeout 120 "$REPORT_DST"; then
      echo "user-patches: laporan pemakaian pertama ditulis ke /var/usage/usage-report.tsv"
    else
      echo "user-patches: laporan pemakaian pertama GAGAL (lihat /var/usage/usage-report.err)" >&2
    fi
    setsid bash -c 'while sleep 300; do /usr/local/bin/usage-report || echo "usage-report gagal $(date)" >&2; done' \
      </dev/null >/dev/null 2>&1 &
    echo "user-patches: laporan pemakaian diperbarui tiap 5 menit"
  else
    echo "user-patches: gagal memasang laporan pemakaian, panel menampilkan peringatan" >&2
  fi
fi
exit 0
