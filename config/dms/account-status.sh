#!/bin/bash
# Menulis daftar akun yang sedang dibatasi ke data/holdq/out/account-status.tsv (host) supaya Roundcube
# dapat menampilkan pemberitahuan kepada pemilik akun. Dijalankan tiap 2 detik oleh user-patches.sh di kontainer
# mailserver (root). Roundcube hanya mendapat mount ro folder out, tidak pernah mendapat config/dms
# (berisi hash kata sandi) dan tidak pernah dapat menulis.
#
# Sumber (dibaca saja): postfix-send-access.cf dan postfix-receive-access.cf (penulisnya panel admin),
# autosuspend-events.tsv (untuk penanda otomatis).
# Keluaran, ditulis atomik (berkas sementara lalu mv, sebab itu Roundcube memakai mount folder):
#   "#generated<TAB>epoch"
#   "email<TAB>kirim<TAB>terima<TAB>otomatis"   satu baris per akun yang dibatasi
#     kirim  : allow | hold | suspend      terima : allow | suspend      otomatis: 1 | 0
#   otomatis=1 bila kejadian terakhir autosuspend untuk akun itu bertindak sama dengan status kirim saat ini
#   (perkiraan terbaik; penetapan manual sesudahnya dapat tetap tampak otomatis).
# Berkas ditulis ulang bila salah satu sumber berubah, dan paling lambat tiap 30 detik (detak jantung #generated;
# Roundcube mengabaikan berkas yang lebih tua dari 5 menit).
# Isi berkas sumber diperlakukan sebagai data tak tepercaya: alamat divalidasi ketat, tanpa eval.
# Lingkungan (untuk uji): STATUS_SEND_ACCESS, STATUS_RECV_ACCESS, STATUS_OUT, STATUS_SIG, STATUS_NOW.
set -u
SEND_ACC=${STATUS_SEND_ACCESS:-/tmp/docker-mailserver/postfix-send-access.cf}
RECV_ACC=${STATUS_RECV_ACCESS:-/tmp/docker-mailserver/postfix-receive-access.cf}
OUT=${STATUS_OUT:-/var/holdq/out}
SIG_FILE=${STATUS_SIG:-/run/account-status.sig}
NOW=${STATUS_NOW:-$(date +%s)}
EVENTS="$OUT/autosuspend-events.tsv"
TARGET="$OUT/account-status.tsv"
EMAIL_RE='^[a-z0-9._%+-]{1,64}@[a-z0-9.-]{1,255}$'

sig="$(stat -c '%Y:%s:%i' "$SEND_ACC" "$RECV_ACC" "$EVENTS" 2>/dev/null | tr '\n' ' ')"
if [[ -r "$SIG_FILE" && "$(cat "$SIG_FILE" 2>/dev/null)" == "$sig" && -r "$TARGET" ]]; then
  gen="$(awk -F'\t' '$1 == "#generated" {print $2; exit}' "$TARGET" 2>/dev/null)"
  [[ "$gen" =~ ^[0-9]+$ ]] && (( NOW - gen < 30 )) && exit 0
fi

mkdir -p "$OUT" || exit 1
umask 022
tmp="$(mktemp "$OUT/.account-status.XXXXXX")" || exit 1
trap 'rm -f "$tmp"' EXIT

# Tindakan terakhir autosuspend per akun: email<TAB>hold|suspend
last_events() {
  [[ -r "$EVENTS" ]] || return 0
  awk -F'\t' 'NF >= 3 && $1 ~ /^[0-9]+$/ && ($3 == "hold" || $3 == "suspend") {a[tolower($2)] = $3} END {for (k in a) print k "\t" a[k]}' "$EVENTS"
}

declare -A SEND=() RECV=() AUTO=() KEYS=()
read_access() {  # $1 berkas, $2 nama array, tindakan: HOLD* -> hold, selain itu (550/5xx/4xx) -> suspend
  [[ -r "$1" ]] || return 0
  local -n arr=$2
  local key rest word
  while IFS=$' \t' read -r key rest; do
    [[ -n "$key" && "${key:0:1}" != "#" ]] || continue
    key=${key,,}
    [[ "$key" =~ $EMAIL_RE ]] || continue
    word=${rest%% *}; word=${word,,}
    case "$word" in
      ok|dunno|"") continue ;;
      hold) arr[$key]=hold ;;
      *) arr[$key]=suspend ;;
    esac
    KEYS[$key]=1
  done <"$1"
}
read_access "$SEND_ACC" SEND
read_access "$RECV_ACC" RECV
# Penerima hanya mengenal allow|suspend
for k in "${!RECV[@]}"; do RECV[$k]=suspend; done

declare -A LAST=()
while IFS=$'\t' read -r e a; do [[ -n "$e" ]] && LAST[$e]=$a; done < <(last_events)

{
  printf '#generated\t%s\n' "$NOW"
  for k in $(printf '%s\n' "${!KEYS[@]}" | sort); do
    s=${SEND[$k]:-allow}; r=${RECV[$k]:-allow}; au=0
    [[ "$s" != allow && "${LAST[$k]:-}" == "$s" ]] && au=1
    printf '%s\t%s\t%s\t%s\n' "$k" "$s" "$r" "$au"
  done
} >"$tmp"
chmod 0644 "$tmp"
mv -f "$tmp" "$TARGET" || exit 1
printf '%s' "$sig" >"$SIG_FILE" 2>/dev/null
exit 0
