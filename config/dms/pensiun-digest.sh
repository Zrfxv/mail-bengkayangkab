#!/bin/bash
# Ringkasan pensiun bulanan ke ADMIN_EMAIL. Dijalankan tiap jam oleh loop di user-patches.sh (kontainer mailserver),
# tetapi mengirim paling banyak SATU surel per bulan. Sumber data: status.tsv yang ditulis panel admin
# (admin/app/pensiun_export.py), dipasang ro di /var/pensiun. Berkas itu tidak memuat NIP maupun tanggal lahir utuh, tetapi tanggal pensiunnya mengungkap bulan dan tahun lahir (mode 0600, dibaca root).
#
# Dikirim bila: PENSIUN_DIGEST_ENABLED dan ALERTS_ENABLED tidak 0, tanggal hari ini >= PENSIUN_DIGEST_DAY (1..28,
# bawaan 1; terlewat tetap dikirim selama bulan itu), bulan ini belum tercatat, dan status.tsv tidak lebih tua dari
# 48 jam. Bila semua daftar kosong: tidak mengirim, bulan ini tetap dicatat selesai.
# Status: STATE/pensiun-digest.last berisi YYYYMM bulan terakhir selesai (STATE bawaan /var/mail-state/stack-alerts).
# Pengaturan lewat lingkungan (untuk uji): DIGEST_FILE, DIGEST_NOW (epoch), ALERT_STATE_DIR, SENDMAIL.
# Setiap kolom divalidasi dengan pola ketat; baris yang tidak lolos dibuang. Tidak ada data yang menjadi header surel.
set -u
[[ "${ALERTS_ENABLED:-1}" == "0" || "${PENSIUN_DIGEST_ENABLED:-1}" == "0" ]] && exit 0
num() { [[ "$1" =~ ^[0-9]{1,9}$ ]] && echo "$((10#$1))" || echo "$2"; }
FILE=${DIGEST_FILE:-/var/pensiun/status.tsv}
STATE=${ALERT_STATE_DIR:-/var/mail-state/stack-alerts}
NOW=${DIGEST_NOW:-$(date +%s)}
[[ "$NOW" =~ ^[0-9]{1,12}$ ]] && NOW=$((10#$NOW)) || NOW=$(date +%s)
SENDMAIL=${SENDMAIL:-sendmail -t -i}
DAY=$(num "${PENSIUN_DIGEST_DAY:-1}" 1); (( DAY >= 1 && DAY <= 28 )) || DAY=1
ADMIN=${ADMIN_EMAIL:-}
HOST=${MAIL_HOSTNAME:-${OVERRIDE_HOSTNAME:-mailserver}}
PANEL=${ADMIN_HOSTNAME:-}
[[ "$ADMIN" =~ ^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,255}$ ]] || { echo "pensiun-digest: ADMIN_EMAIL tidak valid, dilewati" >&2; exit 0; }
[[ "$HOST" =~ ^[A-Za-z0-9.-]+$ ]] || HOST=mailserver
[[ "$PANEL" =~ ^[A-Za-z0-9.-]{1,253}$ ]] || PANEL=""

ym=$(date -u -d "@$NOW" +%Y%m 2>/dev/null) || exit 0
dom=$(date -u -d "@$NOW" +%d 2>/dev/null) || exit 0
(( 10#$dom >= DAY )) || exit 0
mkdir -p "$STATE" 2>/dev/null && chmod 700 "$STATE" 2>/dev/null || { echo "pensiun-digest: $STATE tidak dapat dibuat" >&2; exit 0; }
last=$(cat "$STATE/pensiun-digest.last" 2>/dev/null | tr -dc 0-9 | head -c 6)
[[ "$last" == "$ym" ]] && exit 0

if [[ ! -f "$FILE" || -L "$FILE" ]]; then echo "pensiun-digest: $FILE tidak ada, dilewati" >&2; exit 0; fi
gen=""; belum=0
L_PB=(); L_SP=(); L_KB=(); L_KD=()
while IFS=$'\t' read -r c1 c2 c3 c4 _rest || [[ -n "${c1:-}" ]]; do
  c1=${c1%$'\r'}; c2=${c2%$'\r'}; c3=${c3%$'\r'}; c4=${c4%$'\r'}
  case "$c1" in
    '#generated') [[ "$c2" =~ ^[0-9]{1,12}$ ]] && gen=$((10#$c2)); continue ;;
    '#belum_diisi') [[ "$c2" =~ ^[0-9]{1,6}$ ]] && belum=$((10#$c2)); continue ;;
    '#'*) continue ;;
  esac
  [[ "$c1" =~ ^[a-z0-9._%+-]{1,64}@[a-z0-9.-]{1,255}$ ]] || continue
  [[ "$c3" =~ ^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$ ]] || continue
  nm=$(printf '%s' "$c4" | tr -cd "A-Za-z0-9 .,'-" | head -c 100)
  tgl=$(date -d "$c3" +%d/%m/%Y 2>/dev/null) || continue
  item="- $c1"; [[ -n "$nm" ]] && item+=" ($nm)"; item+=": $tgl"
  case "$c2" in
    pensiun_bulan_depan) L_PB+=("$item") ;;
    sudah_pensiun) L_SP+=("$item") ;;
    kontrak_bulan_depan) L_KB+=("$item") ;;
    kontrak_berakhir) L_KD+=("$item") ;;
  esac
done <"$FILE"

if [[ -z "$gen" ]] || (( NOW - gen > 48 * 3600 )) || (( gen - NOW > 3600 )); then
  echo "pensiun-digest: status.tsv usang atau tanpa stempel waktu, dilewati" >&2; exit 0
fi

total=$(( ${#L_PB[@]} + ${#L_SP[@]} + ${#L_KB[@]} + ${#L_KD[@]} + belum ))
if (( total == 0 )); then echo "$ym" >"$STATE/pensiun-digest.last"; exit 0; fi

section() {  # section "judul" item...
  local t=$1; shift
  (( $# )) || return 0
  printf '%s (%d)\n' "$t" "$#"; printf '%s\n' "$@"; printf '\n'
}
body=$(
  printf 'Ringkasan pensiun akun surel, %s.\n\n' "$(date -u -d "@$NOW" +%m/%Y)"
  section "Akan pensiun bulan depan" "${L_PB[@]}"
  section "Sudah pensiun, akun belum dihapus" "${L_SP[@]}"
  section "Kontrak berakhir bulan depan" "${L_KB[@]}"
  section "Kontrak sudah berakhir, akun belum dihapus" "${L_KD[@]}"
  (( belum )) && printf 'Data pegawai belum diisi: %d akun.\n\n' "$belum"
  [[ -n "$PANEL" ]] && printf 'Kelola di panel: https://%s/pensiun\n\n' "$PANEL"
  printf 'Surel otomatis, paling banyak sekali per bulan. Matikan dengan PENSIUN_DIGEST_ENABLED=0 di .env.\n'
)
subj="[$HOST] Ringkasan pensiun akun surel $(date -u -d "@$NOW" +%m/%Y)"
if printf 'To: %s\nFrom: %s\nSubject: %s\nContent-Type: text/plain; charset=utf-8\nAuto-Submitted: auto-generated\n\n%s\n' \
    "$ADMIN" "$ADMIN" "$subj" "$body" | $SENDMAIL >/dev/null 2>&1; then
  echo "$ym" >"$STATE/pensiun-digest.last"
else
  echo "pensiun-digest: gagal mengirim surel, dicoba lagi pada putaran berikutnya" >&2
fi
exit 0
