#!/bin/bash
# Satu putaran deteksi pengiriman tidak wajar. Dijalankan tiap 60 detik oleh user-patches.sh di kontainer
# mailserver (sebagai root). Skrip ini HANYA mendeteksi dan melapor. Ia tidak pernah menulis
# postfix-send-access.cf: penulis tunggal berkas itu adalah panel admin, yang memegang kunci flock
# (data/admin/.dms.lock) yang tidak terlihat dari kontainer ini. Dua penulis tanpa kunci bersama bisa
# saling menimpa. Panel membaca berkas kejadian di bawah (mount ro), menerapkan, mencatat audit, lalu menyimpan rekamannya.
#
# Cara kerja: dari mail.log dihitung penerima per akun SASL (pengirim terautentikasi di 587/465).
#   baris smtpd  "<ID>: client=..., sasl_method=..., sasl_username=<akun>"   memetakan ID antrean ke akun
#   baris qmgr   "<ID>: from=<...>, size=N, nrcpt=K (queue active)"          jumlah penerima surel itu
# Penerima dihitung dalam jendela geser 1 jam dan 24 jam. Cap waktu log berformat ISO 8601
# (2025-11-29T10:00:00.123456+07:00), format rsyslog di DMS. Baris dengan format lain dilewati.
#
# Akun dilaporkan bila melebihi AUTO_SUSPEND_PER_HOUR atau AUTO_SUSPEND_PER_DAY (0 = batas itu mati), atau satu
# surel punya penerima lebih dari AUTO_SUSPEND_MAX_RCPT_PER_MSG (0 = mati, bawaan), dan:
#   - tidak ada di AUTO_SUSPEND_EXEMPT (daftar alamat dipisah koma),
#   - belum dibatasi kirim (tidak ada di postfix-send-access.cf; dibaca saja),
#   - hanya penerima SESUDAH titik awal yang dihitung. Titik awal = waktu kejadian terakhir akun itu atau waktu
#     'autoclear' dari panel (tombol Pulihkan), mana yang lebih baru. Jadi pemulihan tidak memicu ulang seketika.
#
# Keluaran (folder out, host: data/holdq/out, dibaca panel ro):
#   autosuspend-events.tsv  "#generated<TAB>epoch" lalu "epoch<TAB>email<TAB>hold|suspend<TAB>per_jam<TAB>per_hari<TAB>maks_pesan<TAB>alasan"
#                           (alasan: jam | hari | pesan). 200 kejadian terakhir. Ditulis atomik.
#   autosuspend-state.tsv   "email<TAB>titik-awal-epoch", milik skrip ini
#   autosuspend-clear.tsv   "epoch<TAB>email", ditulis holdq-worker.sh saat menerima 'autoclear <email>'
# Satu surel ke ADMIN_EMAIL dikirim per kejadian lewat ${SENDMAIL} (bawaan "sendmail -t -i").
# Isi log diperlakukan sebagai data tak tepercaya: tidak ada eval, alamat divalidasi ketat sebelum dipakai.
# Pengaturan lewat lingkungan (untuk uji): AUTOSUSPEND_LOG, AUTOSUSPEND_OUT, AUTOSUSPEND_SEND_ACCESS,
# AUTOSUSPEND_NOW, AUTOSUSPEND_TAIL_BYTES, SENDMAIL.
set -u
[[ "${AUTO_SUSPEND_ENABLED:-1}" == "0" ]] && exit 0
LOG=${AUTOSUSPEND_LOG:-/var/log/mail/mail.log}
OUT=${AUTOSUSPEND_OUT:-/var/holdq/out}
SEND_ACC=${AUTOSUSPEND_SEND_ACCESS:-/tmp/docker-mailserver/postfix-send-access.cf}
NOW=${AUTOSUSPEND_NOW:-$(date +%s)}
TAIL_BYTES=${AUTOSUSPEND_TAIL_BYTES:-67108864}
SENDMAIL=${SENDMAIL:-sendmail -t -i}
EVENTS="$OUT/autosuspend-events.tsv"
STATE="$OUT/autosuspend-state.tsv"
CLEAR="$OUT/autosuspend-clear.tsv"
EMAIL_RE='^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,255}$'
MAX_EVENTS=200

num() {  # nilai bawaan -> bilangan bulat tak negatif dari $1, selain itu bawaan
  [[ "$1" =~ ^[0-9]{1,9}$ ]] && echo "$((10#$1))" || echo "$2"
}
PER_HOUR=$(num "${AUTO_SUSPEND_PER_HOUR:-100}" 100)
PER_DAY=$(num "${AUTO_SUSPEND_PER_DAY:-500}" 500)
MAX_RCPT=$(num "${AUTO_SUSPEND_MAX_RCPT_PER_MSG:-0}" 0)
ACTION=${AUTO_SUSPEND_ACTION:-hold}
[[ "$ACTION" == "hold" || "$ACTION" == "suspend" ]] || ACTION=hold
ADMIN=${ADMIN_EMAIL:-}
[[ "$ADMIN" =~ $EMAIL_RE ]] || ADMIN=""

declare -A EXEMPT=()
IFS=',' read -ra _ex <<<"${AUTO_SUSPEND_EXEMPT:-}"
for x in "${_ex[@]}"; do
  x=${x//[[:space:]]/}; x=${x,,}
  [[ "$x" =~ $EMAIL_RE ]] && EXEMPT[$x]=1
done

mkdir -p "$OUT" || exit 1
umask 022
[[ -r "$LOG" ]] || { echo "autosuspend: $LOG tidak terbaca, dilewati" >&2; exit 0; }
tmpd="$(mktemp -d "$OUT/.autosuspend.XXXXXX")" || exit 1
trap 'rm -rf "$tmpd"' EXIT

# Titik awal per akun: yang terbesar dari state dan clear (format: salah satu kolom epoch, lainnya email)
{
  [[ -r "$STATE" ]] && awk -F'\t' 'NF==2 && $1 ~ /@/ && $2 ~ /^[0-9]+$/ {print tolower($1) "\t" $2}' "$STATE"
  [[ -r "$CLEAR" ]] && awk -F'\t' 'NF==2 && $2 ~ /@/ && $1 ~ /^[0-9]+$/ {print tolower($2) "\t" $1}' "$CLEAR"
} >"$tmpd/base.tsv" 2>/dev/null

# Hitung. Keluaran: email<TAB>per_jam<TAB>per_hari<TAB>maks_penerima_per_surel
tail -c "$TAIL_BYTES" -- "$LOG" 2>/dev/null | awk -v now="$NOW" -v basefile="$tmpd/base.tsv" '
function epoch(ts,   y, mo, d, h, mi, s, off, sign, rest, era, yoe, doy, doe, days, m2) {
  if (!match(ts, /^[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]/)) return -1
  y = substr(ts,1,4)+0; mo = substr(ts,6,2)+0; d = substr(ts,9,2)+0
  h = substr(ts,12,2)+0; mi = substr(ts,15,2)+0; s = substr(ts,18,2)+0
  rest = substr(ts, 20); off = 0
  if (match(rest, /[+-][0-9][0-9]:[0-9][0-9]$/)) {
    sign = (substr(rest, RSTART, 1) == "-") ? -1 : 1
    off = sign * (substr(rest, RSTART+1, 2) * 3600 + substr(rest, RSTART+4, 2) * 60)
  }
  if (mo <= 2) y--
  era = int(y / 400); yoe = y - era * 400
  m2 = (mo > 2) ? mo - 3 : mo + 9
  doy = int((153 * m2 + 2) / 5) + d - 1
  doe = yoe * 365 + int(yoe / 4) - int(yoe / 100) + doy
  days = era * 146097 + doe - 719468
  return days * 86400 + h * 3600 + mi * 60 + s - off
}
BEGIN {
  while ((getline line < basefile) > 0) {
    split(line, p, "\t")
    if (!(p[1] in base) || p[2] + 0 > base[p[1]] + 0) base[p[1]] = p[2] + 0
  }
  close(basefile)
}
{
  if (index($0, "smtpd[") && match($0, /smtpd\[[0-9]+\]: [0-9A-Za-z]+: client=/) && match($0, /sasl_username=[^ ,]+/)) {
    user = tolower(substr($0, RSTART + 14, RLENGTH - 14))
    q = $0; sub(/^.*smtpd\[[0-9]+\]: /, "", q); sub(/:.*$/, "", q)
    who[q] = user
    next
  }
  if (index($0, "/qmgr[") && match($0, /qmgr\[[0-9]+\]: [0-9A-Za-z]+: from=/)) {
    q = $0; sub(/^.*qmgr\[[0-9]+\]: /, "", q); sub(/:.*$/, "", q)
    if (!(q in who)) next
    if (!match($0, /, nrcpt=[0-9]+/)) next
    n = substr($0, RSTART + 8, RLENGTH - 8) + 0
    t = epoch($1)
    if (t < 0 || t > now) next
    u = who[q]
    if (u in base && t <= base[u]) next
    if (now - t < 86400) {
      day[u] += n
      if (now - t < 3600) hour[u] += n
      if (n > mx[u]) mx[u] = n
      seen[u] = 1
    }
  }
}
END { for (u in seen) printf "%s\t%d\t%d\t%d\n", u, hour[u], day[u], mx[u] }
' >"$tmpd/counts.tsv" 2>/dev/null

restricted() {  # 0 bila akun sudah punya baris di tabel kirim
  [[ -r "$SEND_ACC" ]] || return 1
  awk -F'[ \t]+' -v e="$1" '$0 !~ /^[ \t]*#/ && tolower($1) == e {f = 1} END {exit !f}' "$SEND_ACC"
}

new=()
while IFS=$'\t' read -r user hour day mx; do
  [[ "$user" =~ $EMAIL_RE ]] || continue
  [[ "$hour" =~ ^[0-9]+$ && "$day" =~ ^[0-9]+$ && "$mx" =~ ^[0-9]+$ ]] || continue
  [[ -z "${EXEMPT[$user]:-}" ]] || continue
  reason=""
  if (( PER_HOUR > 0 && hour > PER_HOUR )); then reason=jam
  elif (( PER_DAY > 0 && day > PER_DAY )); then reason=hari
  elif (( MAX_RCPT > 0 && mx > MAX_RCPT )); then reason=pesan
  fi
  [[ -n "$reason" ]] || continue
  restricted "$user" && continue
  new+=("$NOW"$'\t'"$user"$'\t'"$ACTION"$'\t'"$hour"$'\t'"$day"$'\t'"$mx"$'\t'"$reason")
done <"$tmpd/counts.tsv"

# Berkas kejadian ditulis ulang tiap putaran (cap waktu #generated = detak jantung untuk panel)
{
  printf '#generated\t%s\n' "$(date +%s)"
  { [[ -r "$EVENTS" ]] && grep -v '^#' "$EVENTS"; printf '%s\n' "${new[@]}"; } | grep -v '^$' | tail -n "$MAX_EVENTS"
} >"$tmpd/events.tsv"
if [[ ${#new[@]} -gt 0 ]]; then
  # State lebih dulu: bila penulisan kejadian atau surel gagal, tidak ada pengiriman ganda di putaran berikut
  { [[ -r "$STATE" ]] && cat "$STATE"
    for l in "${new[@]}"; do IFS=$'\t' read -r t u _ <<<"$l"; printf '%s\t%s\n' "$u" "$t"; done
  } | tail -n 1000 >"$tmpd/state.tsv"
  chmod 0644 "$tmpd/state.tsv"
  mv -f "$tmpd/state.tsv" "$STATE"
fi
chmod 0644 "$tmpd/events.tsv"
mv -f "$tmpd/events.tsv" "$EVENTS"

for l in "${new[@]}"; do
  IFS=$'\t' read -r t u act hour day mx reason <<<"$l"
  echo "autosuspend: $u dilaporkan ($act, $hour penerima per jam, $day per hari, alasan $reason)" >&2
  [[ -n "$ADMIN" ]] || continue
  case "$act" in hold) aksi="surel baru ditahan di antrean tahan" ;; *) aksi="pengiriman ditolak" ;; esac
  {
    printf 'From: %s\nTo: %s\nSubject: [Peringatan] Akun %s dibatasi otomatis karena pengiriman tidak wajar\n' "$ADMIN" "$ADMIN" "$u"
    printf 'Content-Type: text/plain; charset=us-ascii\nAuto-Submitted: auto-generated\n\n'
    printf 'Akun %s mengirim surel melebihi batas wajar.\n\n' "$u"
    printf 'Penerima dalam 1 jam terakhir : %s (batas %s)\n' "$hour" "$PER_HOUR"
    printf 'Penerima dalam 24 jam terakhir: %s (batas %s)\n' "$day" "$PER_DAY"
    printf 'Penerima terbanyak dalam satu surel: %s\n' "$mx"
    printf 'Tindakan: %s. Panel admin menerapkannya dalam hitungan detik bila panel berjalan.\n\n' "$aksi"
    printf 'Periksa akun di panel admin (menu Akun), ganti kata sandi bila akun diduga dibobol,\n'
    printf 'lalu klik Pulihkan bila pengiriman itu sah. Panduan: docs/AKUN-SPAM.md\n'
  } | timeout 30 $SENDMAIL >/dev/null 2>&1 || echo "autosuspend: surel pemberitahuan untuk $u gagal dikirim" >&2
done
exit 0
