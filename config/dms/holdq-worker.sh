#!/bin/bash
# Satu putaran pemrosesan antrean tahan (hold) Postfix. Dijalankan berulang oleh user-patches.sh
# di kontainer mailserver (sebagai root). Panel admin (UID 10001) tidak punya akses ke postqueue/postsuper,
# jadi ia hanya menaruh berkas permintaan, dan skrip ini yang menjalankannya.
#
# Folder (host: data/holdq, di kontainer: /var/holdq):
#   req/  ditulis panel. Satu berkas = satu permintaan, nama <32 hex>.req, isi satu baris.
#   out/  ditulis skrip ini, dibaca panel (ro): hold-report.tsv dan hold-results.tsv
#
# Isi berkas permintaan diperlakukan sebagai data tak tepercaya, tidak pernah di-source atau di-eval.
# Daftar putih aksi (tidak ada yang lain):
#   refresh                     perbarui laporan
#   release <ID>                lepas satu surel dari antrean tahan lalu kirim
#   delete <ID>                 hapus satu surel dari antrean tahan
#   release-sender <email>      lepas semua surel tertahan dari pengirim itu
#   delete-sender <email>       hapus semua surel tertahan dari pengirim itu
#   autoclear <email>           catat pemulihan akun yang ditangguhkan otomatis (tombol Pulihkan di panel):
#                               menulis "epoch<TAB>email" ke out/autosuspend-clear.tsv. autosuspend.sh hanya
#                               menghitung surel SESUDAH waktu itu, sehingga akun tidak langsung ditangguhkan lagi.
# <ID> harus lolos ^[0-9A-Za-z]{8,24}$ DAN ada di daftar surel yang saat ini berstatus tahan.
# Dengan begitu panel tidak bisa menyentuh surel yang tidak ditahan.
#
# Format hold-report.tsv: "#generated<TAB>epoch", lalu "ID<TAB>byte<TAB>pengirim" per surel tertahan.
# Format hold-results.tsv: "epoch<TAB>id-permintaan<TAB>ok|gagal<TAB>pesan" (50 baris terakhir).
# Pengaturan lewat lingkungan (untuk uji): HOLDQ_DIR, HOLDQ_REPORT_MAX_AGE.
set -u
BASE=${HOLDQ_DIR:-/var/holdq}
REQ="$BASE/req"
OUT="$BASE/out"
MAX_AGE=${HOLDQ_REPORT_MAX_AGE:-30}
MAX_REQ=20
QID_RE='^[0-9A-Za-z]{8,24}$'
EMAIL_RE='^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,255}$'
REQ_RE='^(refresh|release|delete|release-sender|delete-sender|autoclear)( ([^ ]+))?$'
FILE_RE='^[0-9a-f]{32}\.req$'

mkdir -p "$REQ" "$OUT" || exit 1
chmod 0755 "$BASE" "$OUT" 2>/dev/null
umask 022
declare -A HELD_SIZE=() HELD_SENDER=()
HELD_ORDER=()

load_held() {
  HELD_SIZE=() HELD_SENDER=() HELD_ORDER=()
  local line qid flag size sender
  local re='^([0-9A-Za-z]+)([*!]?)[[:space:]]+([0-9]+)[[:space:]]+[A-Za-z]{3}[[:space:]]+[A-Za-z]{3}[[:space:]]+[0-9]+[[:space:]]+[0-9:]+[[:space:]]+(.*)$'
  while IFS= read -r line; do
    if [[ "$line" =~ $re ]]; then
      qid=${BASH_REMATCH[1]} flag=${BASH_REMATCH[2]} size=${BASH_REMATCH[3]} sender=${BASH_REMATCH[4]}
      [[ "$flag" == "!" && "$qid" =~ $QID_RE ]] || continue
      sender=${sender//[^A-Za-z0-9._%+@=-]/?}
      HELD_SIZE[$qid]=$size
      HELD_SENDER[$qid]=${sender,,}
      HELD_ORDER+=("$qid")
    fi
  done < <(postqueue -p 2>/dev/null)
}

write_report() {
  local tmp qid
  tmp="$(mktemp "$OUT/.hold-report.XXXXXX")" || return 1
  printf '#generated\t%s\n' "$(date +%s)" >"$tmp"
  for qid in "${HELD_ORDER[@]}"; do
    printf '%s\t%s\t%s\n' "$qid" "${HELD_SIZE[$qid]}" "${HELD_SENDER[$qid]}" >>"$tmp"
  done
  chmod 0644 "$tmp"
  mv -f "$tmp" "$OUT/hold-report.tsv"
}

record() {  # id status pesan
  local f="$OUT/hold-results.tsv" tmp
  printf '%s\t%s\t%s\t%s\n' "$(date +%s)" "$1" "$2" "$3" >>"$f"
  tmp="$(mktemp "$OUT/.hold-results.XXXXXX")" && tail -n 50 "$f" >"$tmp" && chmod 0644 "$tmp" && mv -f "$tmp" "$f"
  echo "holdq: $1 $2 $3" >&2
}

do_one() {  # aksi qid -> 0 bila berhasil
  case "$1" in
    release) postsuper -H "$2" >/dev/null 2>&1 && { postqueue -i "$2" >/dev/null 2>&1 || true; } ;;
    delete) postsuper -d "$2" hold >/dev/null 2>&1 ;;
  esac
}

handle() {  # id isi
  local id=$1 content=$2 action arg qid n=0 bad=0 f tmp
  if [[ ! "$content" =~ $REQ_RE ]]; then
    record "$id" gagal "permintaan tidak dikenal"
    return
  fi
  action=${BASH_REMATCH[1]} arg=${BASH_REMATCH[3]}
  case "$action" in
    refresh)
      [[ -z "$arg" ]] && record "$id" ok "laporan diperbarui" || record "$id" gagal "argumen tidak diizinkan"
      ;;
    release|delete)
      if [[ ! "$arg" =~ $QID_RE ]]; then
        record "$id" gagal "ID antrean tidak valid"
      elif [[ -z "${HELD_SIZE[$arg]:-}" ]]; then
        record "$id" gagal "ID $arg tidak ada di antrean tahan"
      elif do_one "$action" "$arg"; then
        record "$id" ok "$action $arg"
      else
        record "$id" gagal "$action $arg gagal"
      fi
      ;;
    release-sender|delete-sender)
      arg=${arg,,}
      if [[ ! "$arg" =~ $EMAIL_RE ]]; then
        record "$id" gagal "alamat pengirim tidak valid"
      else
        for qid in "${HELD_ORDER[@]}"; do
          [[ "${HELD_SENDER[$qid]}" == "$arg" ]] || continue
          if do_one "${action%-sender}" "$qid"; then n=$((n + 1)); else bad=$((bad + 1)); fi
        done
        record "$id" "$([[ $bad -eq 0 ]] && echo ok || echo gagal)" "${action%-sender} $n surel dari $arg, gagal $bad"
      fi
      ;;
    autoclear)
      arg=${arg,,}
      if [[ ! "$arg" =~ $EMAIL_RE ]]; then
        record "$id" gagal "alamat tidak valid"
      else
        f="$OUT/autosuspend-clear.tsv"
        tmp="$(mktemp "$OUT/.autosuspend-clear.XXXXXX")" \
          && { { [[ -r "$f" ]] && tail -n 199 "$f"; printf '%s\t%s\n' "$(date +%s)" "$arg"; } >"$tmp"; } \
          && chmod 0644 "$tmp" && mv -f "$tmp" "$f" \
          && record "$id" ok "autoclear $arg" || record "$id" gagal "autoclear $arg gagal"
      fi
      ;;
  esac
}

processed=0
count=0
for f in "$REQ"/*.req; do
  [[ -e "$f" || -L "$f" ]] || continue
  count=$((count + 1))
  [[ $count -le $MAX_REQ ]] || break
  name=${f##*/}
  if [[ ! "$name" =~ $FILE_RE ]] || [[ -L "$f" ]] || [[ ! -f "$f" ]]; then
    rm -f -- "$f"
    continue
  fi
  content=""
  if [[ "$(stat -c %s -- "$f" 2>/dev/null || echo 99999)" -le 512 ]]; then
    # timeout: berkas yang ditukar jadi FIFO setelah pemeriksaan tidak boleh menggantung proses root ini
    content="$(timeout 2 head -c 300 -- "$f" 2>/dev/null | head -n 1)" || content=""
  fi
  content=${content//$'\r'/}
  rm -f -- "$f"
  [[ $processed -eq 0 ]] && load_held
  processed=$((processed + 1))
  handle "${name%.req}" "$content"
  load_held   # daftar berubah setelah release/delete
done

if [[ $processed -gt 0 ]]; then
  write_report
else
  rep="$OUT/hold-report.tsv"
  now=$(date +%s)
  mt=$(stat -c %Y -- "$rep" 2>/dev/null || echo 0)
  if (( now - mt >= MAX_AGE )); then
    load_held
    write_report
  fi
fi
exit 0
