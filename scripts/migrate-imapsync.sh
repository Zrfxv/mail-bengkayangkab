#!/usr/bin/env bash
# Migrasi mailbox dari cPanel ke server baru memakai imapsync (via Docker).
# Pemakaian: scripts/migrate-imapsync.sh [--dry-run] [--simulate] MODE [file.csv]
#   MODE: initial (semua folder), delta (hanya surel DELTA_DAYS hari terakhir), final (semua folder lagi)
#   --dry-run  : hanya membaca CSV dan menampilkan rencana, imapsync tidak dijalankan
#   --simulate : menjalankan imapsync dengan --dry (tidak ada yang ditulis ke server baru)
# Variabel opsional: EXCLUDE_JUNK=1 (lewati Junk/Spam/Trash), DELTA_DAYS=7
# CSV: email,old_password,new_password,quota_mb (hanya akun di CSV yang dimigrasi)
set -euo pipefail
umask 077   # log dan file sementara hanya untuk pemilik
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

dry=0; sim=0; mode=""; csv="$ROOT_DIR/migration/accounts.csv"
for a in "$@"; do
  case "$a" in
    --dry-run) dry=1 ;;
    --simulate) sim=1 ;;
    initial|delta|final) mode="$a" ;;
    *) csv="$a" ;;
  esac
done
[[ -n "$mode" ]] || { sed -n '2,9p' "$0"; exit 1; }
[[ -f "$csv" ]] || { echo "CSV tidak ditemukan: $csv" >&2; exit 1; }

if [[ -f "$ROOT_DIR/.env" ]]; then load_env; fi
OLD_IMAP_HOST=${OLD_IMAP_HOST:-CHANGE_ME_server-cpanel-lama}
OLD_IMAP_PORT=${OLD_IMAP_PORT:-993}
NEW_IMAP_HOST=${NEW_IMAP_HOST:-127.0.0.1}
NEW_IMAP_PORT=${NEW_IMAP_PORT:-993}
DELTA_DAYS=${DELTA_DAYS:-7}
EXCLUDE_JUNK=${EXCLUDE_JUNK:-1}

logdir="$ROOT_DIR/migration/logs/$(date +%Y%m%d-%H%M%S)-$mode"
tmp=""
cleanup() { [[ -n "$tmp" ]] && rm -rf "$tmp"; return 0; }
trap cleanup EXIT

args=(--host1 "$OLD_IMAP_HOST" --port1 "$OLD_IMAP_PORT" --ssl1
      --host2 "$NEW_IMAP_HOST" --port2 "$NEW_IMAP_PORT" --ssl2 --nosslcheck
      --automap --useheader Message-Id --subscribeall --nofoldersizes --skipsize)
case "$mode" in
  delta) args+=(--maxage "$DELTA_DAYS") ;;
esac
if [[ "$EXCLUDE_JUNK" == "1" ]]; then
  args+=(--exclude '^(INBOX\.)?(Junk|Spam|Trash|Deleted Items)$')
fi
(( sim )) && args+=(--dry)

if (( ! dry )); then
  mkdir -p "$logdir"
  chmod 700 "$logdir"
  tmp=$(mktemp -d)
  chmod 700 "$tmp"  # kontainer dijalankan dengan uid pengguna ini (--user) agar bisa membaca file 600
fi

n=0; ok=0; fail=0
while IFS=, read -r email oldpw newpw _quota _rest || [[ -n "${email:-}" ]]; do
  n=$((n+1))
  email=${email//$'\r'/}; oldpw=${oldpw//$'\r'/}; newpw=${newpw//$'\r'/}
  (( n == 1 )) && continue
  [[ -z "$email" || "$email" == \#* ]] && continue
  if [[ -n "${_rest:-}" ]]; then
    echo "Baris $n dilewati (kolom lebih dari empat, password mengandung koma?): $email" >&2
    fail=$((fail+1)); continue
  fi
  if [[ ! "$email" =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+$ ]] || [[ -z "$oldpw" || -z "$newpw" ]]; then
    echo "Baris $n dilewati (data tidak lengkap): $email" >&2
    fail=$((fail+1)); continue
  fi
  if (( dry )); then
    echo "[dry-run] $mode: $email  $OLD_IMAP_HOST:$OLD_IMAP_PORT -> $NEW_IMAP_HOST:$NEW_IMAP_PORT"
    ok=$((ok+1)); continue
  fi
  # Password lewat file agar tidak tampil di daftar proses
  printf '%s' "$oldpw" > "$tmp/p1"; printf '%s' "$newpw" > "$tmp/p2"; chmod 600 "$tmp/p1" "$tmp/p2"
  log "[$mode] $email"
  if docker run --rm --user "$(id -u):$(id -g)" --network host -v "$tmp:/pw:ro" gilleslamiral/imapsync imapsync \
      "${args[@]}" --user1 "$email" --passfile1 /pw/p1 --user2 "$email" --passfile2 /pw/p2 \
      >"$logdir/$email.log" 2>&1; then
    ok=$((ok+1))
  else
    log "GAGAL: $email (lihat $logdir/$email.log)"
    fail=$((fail+1))
  fi
  rm -f "$tmp/p1" "$tmp/p2"
done < "$csv"

echo "Selesai mode=$mode. Berhasil: $ok, gagal: $fail"
(( dry )) || echo "Log: $logdir"
(( fail == 0 ))
