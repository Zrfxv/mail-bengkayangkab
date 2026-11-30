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
    # Laporan pertama dijalankan di latar agar start Dovecot tidak tertunda pada kotak surel besar
    setsid bash -c 'timeout 600 /usr/local/bin/usage-report || echo "usage-report awal gagal $(date)" >&2; while sleep 300; do /usr/local/bin/usage-report || echo "usage-report gagal $(date)" >&2; done' \
      </dev/null >/dev/null 2>&1 &
    echo "user-patches: laporan pemakaian diperbarui tiap 5 menit"
  else
    echo "user-patches: gagal memasang laporan pemakaian, panel menampilkan peringatan" >&2
  fi
fi

# Login terakhir per akun untuk panel admin (filter "Tidak aktif"): panel tidak bisa membaca mail.log, jadi loop ini
# merangkumnya ke /var/usage/last-login.tsv (host: data/usage). Dibatasi timeout dan dimatikan dengan LASTLOGIN_COLLECT=0.
LL_SRC=/tmp/docker-mailserver/lastlogin-report.sh
LL_DST=/usr/local/bin/lastlogin-report
if [[ -f "$LL_SRC" && "${LASTLOGIN_COLLECT:-1}" != "0" ]]; then
  if install -m 0755 -o root -g root "$LL_SRC" "$LL_DST" && mkdir -p /var/usage; then
    setsid bash -c 'sleep 30; while true; do timeout 120 /usr/local/bin/lastlogin-report || echo "lastlogin-report gagal $(date)" >&2; sleep 300; done' \
      </dev/null >/dev/null 2>&1 &
    echo "user-patches: login terakhir dikumpulkan tiap 5 menit ke /var/usage/last-login.tsv"
  else
    echo "user-patches: gagal memasang pengumpul login terakhir" >&2
  fi
fi

# Pembatasan kirim/terima per akun (panel admin menulis dua tabel access Postfix di config/dms).
# DMS hanya memasang check_*_access ke main.cf bila berkasnya SUDAH ada saat start, jadi berkas dibuat di sini
# dan pemeriksaannya dipasang idempoten (grep menjaga agar tidak ganda bila DMS sudah memasangnya).
# check_sasl_access mencocokkan nama login SASL, sehingga penangguhan kirim berlaku untuk akun itu di 587/465
# walau pengirim memakai alias. check_sender_access mencocokkan alamat pengirim amplop.
# Perubahan tabel dibaca ulang Postfix saat proses smtpd daur ulang. Loop di bawah memanggil `postfix reload`
# saat berkasnya berubah agar berlaku dalam hitungan detik.
SEND_ACC=/tmp/docker-mailserver/postfix-send-access.cf
RECV_ACC=/tmp/docker-mailserver/postfix-receive-access.cf
for f in "$SEND_ACC" "$RECV_ACC"; do
  [[ -e "$f" ]] || { : >"$f" && chmod 0644 "$f"; } || echo "user-patches: gagal membuat $f" >&2
done
if [[ -f "$SEND_ACC" && -f "$RECV_ACC" && -f /etc/postfix/main.cf ]]; then
  for chk in check_sasl_access check_sender_access; do
    grep -q "$chk texthash:$SEND_ACC" /etc/postfix/main.cf \
      || sed -i -E "s|^(dms_smtpd_sender_restrictions =)|\1 $chk texthash:$SEND_ACC,|" /etc/postfix/main.cf
  done
  grep -q "check_recipient_access texthash:$RECV_ACC" /etc/postfix/main.cf \
    || sed -i -E "s|^(smtpd_recipient_restrictions =)|\1 check_recipient_access texthash:$RECV_ACC,|" /etc/postfix/main.cf
  # Verifikasi: bila DMS mengganti nama variabel, sed tidak mengena dan harus terlihat di log
  if postconf -h dms_smtpd_sender_restrictions 2>/dev/null | grep -q "$SEND_ACC" \
    && postconf -h smtpd_recipient_restrictions 2>/dev/null | grep -q "$RECV_ACC"; then
    echo "user-patches: pembatasan kirim/terima per akun dipasang"
  else
    echo "user-patches: PERINGATAN: pembatasan kirim/terima TIDAK terpasang di main.cf (cek nama variabel DMS)" >&2
  fi
else
  echo "user-patches: pembatasan kirim/terima tidak dipasang (berkas atau main.cf tidak ada)" >&2
fi

# Antrean tahan (hold): panel menaruh permintaan di /var/holdq/req (host: data/holdq), loop ini menjalankannya
# dengan daftar aksi tetap (lihat holdq-worker.sh) dan menulis laporan ke /var/holdq/out untuk dibaca panel.
HOLD_SRC=/tmp/docker-mailserver/holdq-worker.sh
HOLD_DST=/usr/local/bin/holdq-worker
if [[ -f "$HOLD_SRC" ]]; then
  if install -m 0755 -o root -g root "$HOLD_SRC" "$HOLD_DST" && mkdir -p /var/holdq/req /var/holdq/out; then
    # Dua loop terpisah: reload tabel tidak boleh ikut tertahan bila pemroses antrean macet. Pemroses dibatasi timeout.
    setsid bash -c 'while sleep 5; do timeout 60 /usr/local/bin/holdq-worker || echo "holdq-worker gagal $(date)" >&2; done' \
      </dev/null >/dev/null 2>&1 &
    setsid bash -c 'last="$(stat -c %Y:%s '"$SEND_ACC $RECV_ACC"' 2>/dev/null)"; while sleep 2; do cur="$(stat -c %Y:%s '"$SEND_ACC $RECV_ACC"' 2>/dev/null)"; if [[ "$cur" != "$last" ]]; then postfix reload >/dev/null 2>&1; last="$cur"; fi; done' \
      </dev/null >/dev/null 2>&1 &
    echo "user-patches: pemroses antrean tahan berjalan tiap 5 detik"
  else
    echo "user-patches: gagal memasang pemroses antrean tahan" >&2
  fi
fi

# Arsip dan pembersihan kotak surel akun yang sudah dihapus (config/dms/mailops-worker.sh): panel menaruh permintaan di
# /var/mailops/req (host: data/mailops), loop intake memprosesnya dengan daftar aksi tetap, loop process (satu-satunya
# yang mengarsipkan dan menghapus, dikunci flock) bekerja per 60 detik. /var/mailops/state dan /var/archive hanya root (700)
# dan tidak dipasang ke kontainer lain. MAILBOX_PURGE_ENABLED=0: pekerja tetap jalan tetapi tidak pernah menghapus data.
MO_SRC=/tmp/docker-mailserver/mailops-worker.sh
MO_DST=/usr/local/bin/mailops-worker
if [[ -f "$MO_SRC" ]]; then
  if install -m 0755 -o root -g root "$MO_SRC" "$MO_DST" \
    && mkdir -p /var/mailops/req /var/mailops/out /var/mailops/state/jobs /var/archive \
    && chmod 700 /var/mailops/state /var/mailops/state/jobs /var/archive; then
    setsid bash -c 'while sleep 5; do timeout 30 /usr/local/bin/mailops-worker intake || echo "mailops-worker intake gagal $(date)" >&2; done' \
      </dev/null >/dev/null 2>&1 &
    setsid bash -c 'sleep 45; while true; do flock -n /var/mailops/state/.lock timeout 7200 /usr/local/bin/mailops-worker process || echo "mailops-worker process gagal atau sedang berjalan $(date)" >&2; sleep 60; done' \
      </dev/null >/dev/null 2>&1 &
    echo "user-patches: pekerja arsip dan pembersihan kotak surel berjalan (pembersihan ${MAILBOX_PURGE_ENABLED:-1}, tenggang ${MAILBOX_PURGE_GRACE_DAYS:-30} hari)"
  else
    echo "user-patches: gagal memasang pekerja arsip dan pembersihan kotak surel" >&2
  fi
fi

# Penangguhan otomatis akun yang mengirim tidak wajar (docs/AKUN-SPAM.md). Loop ini hanya MENDETEKSI dan menulis
# kejadian ke /var/holdq/out; panel admin yang menerapkannya ke postfix-send-access.cf (penulis tunggal, lihat autosuspend.sh).
AS_SRC=/tmp/docker-mailserver/autosuspend.sh
AS_DST=/usr/local/bin/autosuspend
if [[ -f "$AS_SRC" && "${AUTO_SUSPEND_ENABLED:-1}" != "0" ]]; then
  if install -m 0755 -o root -g root "$AS_SRC" "$AS_DST" && mkdir -p /var/holdq/out; then
    setsid bash -c 'while sleep 60; do timeout 50 /usr/local/bin/autosuspend || echo "autosuspend gagal $(date)" >&2; done' \
      </dev/null >/dev/null 2>&1 &
    echo "user-patches: deteksi pengiriman tidak wajar tiap 60 detik (batas ${AUTO_SUSPEND_PER_HOUR:-100}/jam, ${AUTO_SUSPEND_PER_DAY:-500}/hari, aksi ${AUTO_SUSPEND_ACTION:-hold})"
  else
    echo "user-patches: gagal memasang deteksi pengiriman tidak wajar" >&2
  fi
fi

# Status akun yang dibatasi untuk pemberitahuan di Roundcube: tulis /var/holdq/status/account-status.tsv (host: data/holdq/status,
# dipasang ro di Roundcube). Dicek tiap 2 detik, ditulis ulang hanya bila berkas pembatasan berubah atau tiap 30 detik.
ST_SRC=/tmp/docker-mailserver/account-status.sh
ST_DST=/usr/local/bin/account-status
if [[ -f "$ST_SRC" ]]; then
  if install -m 0755 -o root -g root "$ST_SRC" "$ST_DST" && mkdir -p /var/holdq/status; then
    setsid bash -c 'while sleep 2; do timeout 10 /usr/local/bin/account-status || echo "account-status gagal $(date)" >&2; done' \
      </dev/null >/dev/null 2>&1 &
    echo "user-patches: status akun untuk Roundcube ditulis ke /var/holdq/status/account-status.tsv"
  else
    echo "user-patches: gagal memasang penulis status akun" >&2
  fi
fi

# Sinkronisasi sertifikat otomatis (pengganti cron scripts/sync-certs.sh): salin sertifikat Caddy ke /certs tiap 10 menit
# dan muat ulang Postfix/Dovecot bila berubah. Peringatan disk, sertifikat, dan backup ke ADMIN_EMAIL tiap 15 menit.
# Ringkasan pensiun bulanan ke ADMIN_EMAIL (pensiun-digest) dicek tiap jam, surel paling banyak sekali per bulan.
# Keduanya loop latar yang berhenti bersama kontainer, dibatasi timeout, dan tidak pernah menghentikan mailserver.
for pair in "cert-sync:60:600" "stack-alerts:60:900" "pensiun-digest:60:3600"; do
  IFS=: read -r name tmo every <<<"$pair"
  src="/tmp/docker-mailserver/$name.sh"
  if [[ -f "$src" ]]; then
    if install -m 0755 -o root -g root "$src" "/usr/local/bin/$name"; then
      setsid bash -c "sleep 20; while true; do timeout $tmo /usr/local/bin/$name || echo \"$name gagal \$(date)\" >&2; sleep $every; done" \
        </dev/null >/dev/null 2>&1 &
      echo "user-patches: $name berjalan tiap $every detik"
    else
      echo "user-patches: gagal memasang $name" >&2
    fi
  fi
done
exit 0
