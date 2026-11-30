#!/bin/bash
# Dijalankan berkala oleh user-patches.sh di kontainer mailserver (root). Mengumpulkan login terakhir tiap akun
# dari /var/log/mail/mail.log dan menulis /var/usage/last-login.tsv yang dibaca panel admin (mount ro).
# Alasan: panel (UID 10001) tidak dapat membaca mail.log (0640 root/adm), log berputar mingguan lewat logrotate,
# dan Dovecot 2.4 menulis "Logged in:" (bukan "Login:"). Opsi plugin last_login Dovecot sengaja tidak dipakai.
# Format: "#generated<TAB>epoch", "#since<TAB>epoch" (awal cakupan data), lalu "email<TAB>epoch" per akun.
# Log dibaca bertahap: offset dan tanda awal berkas disimpan di /var/usage/.last-login.state. Log terpotong atau
# berganti (logrotate copytruncate) -> sisa dibaca dari mail.log.1 lalu mail.log dari awal. Pada putaran pertama
# (tanpa status) mail.log.*.gz dan mail.log.1 ikut dibaca. Pemrosesan idempoten (nilai terbaru menang).
# Hanya baris dengan program dovecot (imap-login/pop3-login) atau postfix/smtpd yang dihitung, isi log tidak
# pernah di-source atau di-eval, email divalidasi ketat dan dijadikan huruf kecil.
# LASTLOGIN_COLLECT=0 mematikan. Uji: LASTLOGIN_LOG, USAGE_REPORT_DIR, LASTLOGIN_NOW.
set -u
[[ "${LASTLOGIN_COLLECT:-1}" == "0" ]] && exit 0
export LC_ALL=C
LOG=${LASTLOGIN_LOG:-/var/log/mail/mail.log}
OUT_DIR=${USAGE_REPORT_DIR:-/var/usage}
NOW=${LASTLOGIN_NOW:-$(date +%s)}
OUT="$OUT_DIR/last-login.tsv"
STATE="$OUT_DIR/.last-login.state"
mkdir -p "$OUT_DIR" && chmod 0755 "$OUT_DIR" || exit 1
exec 2>"$OUT_DIR/lastlogin-report.err"
chmod 0644 "$OUT_DIR/lastlogin-report.err"
TMP="$(mktemp "$OUT_DIR/.last-login.XXXXXX")" || exit 1
CHUNK="$(mktemp "$OUT_DIR/.last-login-chunk.XXXXXX")" || exit 1
trap 'rm -f "$TMP" "$CHUNK" "$TMP.st"' EXIT

EMAIL_RE='^[a-z0-9._%+-]+@[a-z0-9.-]+$'
declare -A last=()
since=""

# Muat hasil sebelumnya (nilai tak valid dibuang)
if [[ -r "$OUT" ]]; then
  while IFS=$'\t' read -r k v _; do
    [[ "$v" =~ ^[0-9]{1,12}$ ]] || continue
    if [[ "$k" == "#since" ]]; then since=$v
    elif [[ "$k" =~ $EMAIL_RE ]]; then last["$k"]=$v; fi
  done <"$OUT"
fi

# Baca status: offset dan tanda awal berkas
off=""; sig=""
if [[ -r "$STATE" ]]; then
  while IFS='=' read -r k v; do
    case "$k" in
      offset) [[ "$v" =~ ^[0-9]{1,15}$ ]] && off=$v ;;
      sig) [[ "$v" =~ ^[0-9a-z]{1,40}$ ]] && sig=$v ;;
    esac
  done <"$STATE"
fi

# Ekstrak "waktu email" terakhir per akun dari aliran log (stdin), lalu keluarkan "epoch email" (stdout).
# Baris pertama keluaran: "#first <epoch>" (waktu baris pertama yang terbaca, untuk #since).
extract() {
  local lines
  lines="$(awk '
    function ok_ts(t) { return t ~ /^[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9](\.[0-9]+)?(Z|[+-][0-9][0-9]:[0-9][0-9])$/ }
    !ok_ts($1) { next }
    NR_first == "" { NR_first = $1; print "#first\t" $1 }
    {
      u = ""
      if ($3 == "dovecot:" && ($4 == "imap-login:" || $4 == "pop3-login:") &&
          (($5 == "Login:") || ($5 == "Logged" && $6 == "in:"))) {
        s = ($5 == "Login:") ? $6 : $7
        if (s ~ /^user=<[^<>]+>,?$/) { u = s; sub(/^user=</, "", u); sub(/>,?$/, "", u) }
      } else if ($3 ~ /^postfix\/[a-z0-9\/_-]*smtpd\[[0-9]+\]:$/) {
        for (i = 4; i <= NF; i++) if ($i ~ /^sasl_username=[^ ,]+,?$/) { u = $i; sub(/^sasl_username=/, "", u); sub(/,$/, "", u); break }
      }
      if (u != "") { seen[tolower(u)] = $1 }
    }
    END { for (k in seen) print seen[k] "\t" k }
  ')"
  [[ -n "$lines" ]] || return 0
  local ts email ep
  while IFS=$'\t' read -r ts email; do
    if [[ "$ts" == "#first" ]]; then
      ep="$(date -d "$email" +%s 2>/dev/null)" || continue
      [[ "$ep" =~ ^[0-9]+$ ]] && printf '#first\t%s\n' "$ep"
      continue
    fi
    [[ "$email" =~ $EMAIL_RE && ${#email} -le 254 ]] || continue
    ep="$(date -d "$ts" +%s 2>/dev/null)" || continue
    [[ "$ep" =~ ^[0-9]+$ ]] && printf '%s\t%s\n' "$ep" "$email"
  done <<<"$lines"
}

# Gabungkan keluaran extract (stdin) ke array last dan first_seen (paling awal). Dipanggil dengan
# "merge_loop < <(... | extract)" agar berjalan di shell utama (array tidak hilang di subshell).
first_seen=""
merge_loop() {
  local a b
  while IFS=$'\t' read -r a b; do
    if [[ "$a" == "#first" ]]; then
      [[ -z "$first_seen" || "$b" -lt "$first_seen" ]] && first_seen=$b
    elif [[ "$a" =~ ^[0-9]+$ ]]; then
      [[ -z "${last[$b]:-}" || "$a" -gt "${last[$b]}" ]] && last["$b"]=$a
    fi
  done
}

# Baca berkas teks mulai dari offset $2 (byte) sampai baris lengkap terakhir; cetak byte terpakai di $OFF_USED
OFF_USED=0
read_from() {
  local f=$1 start=$2 size total used lastlen
  OFF_USED=$start
  [[ -f "$f" && ! -L "$f" && -r "$f" ]] || return 1
  size="$(stat -c %s "$f" 2>/dev/null)" || return 1
  [[ "$size" =~ ^[0-9]+$ ]] || return 1
  (( size > start )) || return 0
  tail -c +"$((start + 1))" "$f" 2>/dev/null | head -c "$((size - start))" >"$CHUNK"
  total="$(stat -c %s "$CHUNK")"
  used=$total
  if [[ "$(tail -c1 "$CHUNK" | od -An -c | tr -d ' ')" != '\n' ]]; then
    lastlen="$(tail -n1 "$CHUNK" | wc -c)"
    used=$(( total - lastlen ))
  fi
  (( used > 0 )) || return 0
  merge_loop < <(head -c "$used" "$CHUNK" | extract)
  OFF_USED=$(( start + used ))
}

cur_sig=""
if [[ -f "$LOG" && ! -L "$LOG" && -r "$LOG" ]]; then
  cur_sig="$(head -c 200 "$LOG" | cksum | tr -d ' \t' | tr -c 'a-z0-9\n' x)"
  size="$(stat -c %s "$LOG")"
  if [[ -z "$off" ]]; then
    # Putaran pertama: arsip lama dulu, lalu mail.log.1, lalu mail.log
    for z in "$LOG".*.gz; do
      [[ -f "$z" && ! -L "$z" && -r "$z" ]] || continue
      merge_loop < <(zcat -- "$z" 2>/dev/null | extract)
    done
    [[ -f "$LOG.1" ]] && read_from "$LOG.1" 0
    read_from "$LOG" 0
    newoff=$OFF_USED
  else
    if (( size < off )) || [[ "$sig" != "$cur_sig" && "$sig" != "" ]]; then
      # Log terpotong atau berganti: sisa lama ada di mail.log.1
      read_from "$LOG.1" "$off"
      off=0
    fi
    read_from "$LOG" "$off"
    newoff=$OFF_USED
  fi
else
  echo "log tidak terbaca: $LOG" >&2
  newoff=${off:-0}
  cur_sig=$sig
fi

if [[ -z "$since" ]]; then
  since=${first_seen:-$NOW}
elif [[ -n "$first_seen" && "$first_seen" -lt "$since" ]]; then
  since=$first_seen
fi

{
  printf '#generated\t%s\n' "$NOW"
  printf '#since\t%s\n' "$since"
  for k in "${!last[@]}"; do printf '%s\t%s\n' "$k" "${last[$k]}"; done | sort
} >"$TMP"
chmod 0644 "$TMP"
mv -f "$TMP" "$OUT"
printf 'offset=%s\nsig=%s\n' "$newoff" "${cur_sig:-x}" >"$TMP.st" && chmod 0600 "$TMP.st" && mv -f "$TMP.st" "$STATE"
