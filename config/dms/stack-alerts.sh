#!/bin/bash
# Pemeriksaan berkala dari dalam stack, tanpa cron host. Dijalankan tiap 15 menit oleh loop di user-patches.sh
# (kontainer mailserver). Mengirim surel ke ADMIN_EMAIL bila:
#   disk    : pemakaian disk data surel >= ALERT_DISK_PERCENT (bawaan 85)
#   sertifikat: sertifikat /certs/fullchain.pem berakhir dalam ALERT_CERT_DAYS hari (bawaan 14) atau sudah lewat
#   backup  : backup terbaru di /backups lebih tua dari ALERT_BACKUP_MAX_HOURS jam (bawaan 48), atau belum pernah
#             ada sejak pemantauan mulai lebih dari batas itu. 0 mematikan pemeriksaan ini.
# Setiap jenis peringatan dikirim ulang paling cepat tiap ALERT_REPEAT_HOURS jam (bawaan 24), dan satu surel
# pemulihan dikirim saat masalah hilang. ALERTS_ENABLED=0 mematikan semuanya.
# Status disimpan di ALERT_STATE_DIR (bawaan /var/mail-state/stack-alerts, volume persisten).
# Pengaturan lewat lingkungan (untuk uji): ALERT_DISK_PATH, ALERT_DISK_PCT_OVERRIDE, ALERT_CERT_FILE,
# ALERT_BACKUP_DIR, ALERT_STATE_DIR, ALERT_NOW, SENDMAIL.
set -u
[[ "${ALERTS_ENABLED:-1}" == "0" ]] && exit 0
num() { [[ "$1" =~ ^[0-9]{1,9}$ ]] && echo "$((10#$1))" || echo "$2"; }
DISK_PATH=${ALERT_DISK_PATH:-/var/mail}
CERT=${ALERT_CERT_FILE:-/certs/fullchain.pem}
BDIR=${ALERT_BACKUP_DIR:-/backups}
STATE=${ALERT_STATE_DIR:-/var/mail-state/stack-alerts}
NOW=${ALERT_NOW:-$(date +%s)}
SENDMAIL=${SENDMAIL:-sendmail -t -i}
DISK_MAX=$(num "${ALERT_DISK_PERCENT:-85}" 85)
CERT_DAYS=$(num "${ALERT_CERT_DAYS:-14}" 14)
BK_HOURS=$(num "${ALERT_BACKUP_MAX_HOURS:-48}" 48)
REPEAT=$(num "${ALERT_REPEAT_HOURS:-24}" 24)
ADMIN=${ADMIN_EMAIL:-}
HOST=${MAIL_HOSTNAME:-${OVERRIDE_HOSTNAME:-mailserver}}
[[ "$ADMIN" =~ ^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,255}$ ]] || { echo "stack-alerts: ADMIN_EMAIL tidak valid, dilewati" >&2; exit 0; }
[[ "$HOST" =~ ^[A-Za-z0-9.-]+$ ]] || HOST=mailserver
mkdir -p "$STATE" 2>/dev/null && chmod 700 "$STATE" 2>/dev/null || { echo "stack-alerts: $STATE tidak dapat dibuat" >&2; exit 0; }

send() {  # send "subjek" "isi"
  { printf 'To: %s\nFrom: %s\nSubject: %s\nContent-Type: text/plain; charset=utf-8\nAuto-Submitted: auto-generated\n\n%s\n' \
      "$ADMIN" "$ADMIN" "$1" "$2"; } | $SENDMAIL >/dev/null 2>&1 \
    || echo "stack-alerts: gagal mengirim surel '$1'" >&2
}

# settle <jenis> <bermasalah 0/1> <subjek> <isi>
settle() {
  local kind=$1 bad=$2 subj=$3 body=$4 f="$STATE/$1.last" last
  if (( bad )); then
    last=$(cat "$f" 2>/dev/null); last=$(num "${last:-0}" 0)
    if (( last == 0 || NOW - last >= REPEAT * 3600 )); then
      send "[$HOST] PERINGATAN: $subj" "$body"
      echo "$NOW" >"$f"
    fi
  elif [[ -f "$f" ]]; then
    send "[$HOST] Pulih: $subj" "Masalah \"$subj\" sudah tidak terdeteksi."
    rm -f "$f"
  fi
}

# 1. Disk
if [[ -n "${ALERT_DISK_PCT_OVERRIDE:-}" ]]; then pct=$(num "$ALERT_DISK_PCT_OVERRIDE" 0)
else pct=$(df --output=pcent "$DISK_PATH" 2>/dev/null | tail -n1 | tr -dc 0-9); pct=$(num "${pct:-}" -1); fi
if (( pct >= 0 )); then
  bad=0; (( pct >= DISK_MAX )) && bad=1
  settle disk "$bad" "disk server terisi ${pct}%" "Pemakaian disk data surel ${pct}% (batas ${DISK_MAX}%). Hapus data tak terpakai, perbesar disk, atau turunkan retensi backup sebelum disk penuh dan surel masuk ditolak."
fi

# 2. Sertifikat
if [[ -f "$CERT" ]] && command -v openssl >/dev/null 2>&1; then
  bad=0
  if ! openssl x509 -checkend $((CERT_DAYS * 86400)) -noout -in "$CERT" >/dev/null 2>&1; then bad=1; fi
  end=$(openssl x509 -enddate -noout -in "$CERT" 2>/dev/null | cut -d= -f2)
  settle cert "$bad" "sertifikat TLS $HOST segera berakhir" "Sertifikat di $CERT berakhir pada: ${end:-tidak terbaca} (peringatan ${CERT_DAYS} hari sebelumnya). Periksa log kontainer caddy (perpanjangan Let's Encrypt, DNS, port 80/443). Sinkronisasi ke mailserver berjalan otomatis tiap 10 menit."
fi

# 3. Backup
if (( BK_HOURS > 0 )) && [[ -d "$BDIR" ]]; then
  [[ -f "$STATE/started" ]] || echo "$NOW" >"$STATE/started"
  started=$(num "$(cat "$STATE/started" 2>/dev/null)" "$NOW")
  newest=0
  for f in "$BDIR"/mail-*.tar.gz*; do
    [[ -f "$f" && "$f" != *.partial ]] || continue
    m=$(stat -c %Y "$f" 2>/dev/null) || continue
    (( m > newest )) && newest=$m
  done
  bad=0
  ref=$newest; (( newest == 0 )) && ref=$started
  (( NOW - ref >= BK_HOURS * 3600 )) && bad=1
  if (( newest == 0 )); then what="Belum ada berkas backup di folder backups/."
  else what="Backup terakhir: $(date -d "@$newest" '+%F %T' 2>/dev/null || echo "$newest")."; fi
  settle backup "$bad" "backup kedaluwarsa" "$what Batas ${BK_HOURS} jam. Jalankan scripts/backup.sh di host (lihat docs/PINDAH-SERVER.md) dan pastikan penjadwalannya berjalan."
fi
exit 0
