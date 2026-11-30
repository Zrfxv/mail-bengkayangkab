#!/bin/bash
# Pekerja arsip dan pembersihan kotak surel akun yang sudah dihapus. Dijalankan berulang oleh user-patches.sh
# di kontainer mailserver (sebagai root). Panel admin (UID 10001) tidak boleh menyentuh /var/mail, jadi ia hanya
# menaruh berkas permintaan, dan skrip ini yang menjalankannya. Pola sama dengan holdq-worker.sh.
#
# Pemakaian:
#   mailops-worker intake    (loop 5 detik) memproses berkas permintaan baru dan menyegarkan laporan
#   mailops-worker process   (loop 60 detik, dikunci flock) mengarsipkan dan membersihkan pekerjaan yang jatuh tempo
#
# Folder (host: data/mailops, di kontainer: /var/mailops):
#   req/    ditulis panel. Satu berkas = satu permintaan, nama <32 hex>.req, isi satu baris.
#   out/    ditulis skrip ini, dibaca panel (ro): jobs.tsv, archives.tsv, results.tsv
#   state/  hanya root (700), TIDAK dipasang ke panel: catatan pekerjaan jobs/<domain>__<lokal>.job
# Arsip ada di /var/archive (host: data/archive, root 700, tidak dipasang ke kontainer lain).
#
# Isi berkas permintaan diperlakukan sebagai data tak tepercaya, tidak pernah di-source atau di-eval.
# Daftar putih aksi (tidak ada yang menerima path atau argumen bebas):
#   refresh                       tulis ulang laporan
#   retire <email> <0|1>          catat pekerjaan: arsipkan (bila 1) lalu bersihkan setelah masa tenggang.
#                                 DITOLAK bila akun masih ada di postfix-accounts.cf.
#   cancel <email>                batalkan pembersihan yang menunggu (data tetap)
# <email> harus huruf kecil, lokal ^[a-z0-9]([a-z0-9._-]{0,62}[a-z0-9])?$ tanpa "..", dan domainnya sama persis
# dengan MAILOPS_DOMAIN. Jalur kotak surel selalu dihitung dari domain dan lokal yang lolos pola itu, lalu
# diperiksa ulang (safe_mailbox_dir) sebelum arsip dan sebelum hapus: bukan simlink dan realpath sama persis.
#
# Format catatan pekerjaan (key=value, ditulis root, di-parse dengan pola ketat, tidak pernah di-source):
#   email requested archive(0|1) archive_state(none|pending|done|failed) archive_file purge_after(epoch, 0 = tidak ada)
#   state(waiting|archiving|purged|cancelled|failed|recreated|archived) note attempts next_try updated
# state archived: arsip selesai tetapi MAILBOX_PURGE_ENABLED=0 sehingga data tidak dihapus.
#
# Format jobs.tsv: "#generated<TAB>epoch", lalu
#   "email<TAB>state<TAB>requested<TAB>purge_after<TAB>archive<TAB>archive_state<TAB>archive_file<TAB>note"
# Format archives.tsv: "#generated<TAB>epoch", lalu "file<TAB>bytes<TAB>epoch<TAB>email<TAB>enc" (enc = age|gpg|plain)
# Format results.tsv: "epoch<TAB>id<TAB>ok|gagal<TAB>pesan" (50 baris terakhir; id = id permintaan atau "proses")
#
# Pengaturan lewat lingkungan (untuk uji): MAILOPS_DIR, MAIL_ROOT, ARCHIVE_DIR, ACCOUNTS_FILE, MAILOPS_DOMAIN,
# MAILOPS_NOW, MAILOPS_REPORT_MAX_AGE, MAILOPS_FREE_BYTES, MAILBOX_PURGE_ENABLED, MAILBOX_PURGE_GRACE_DAYS,
# ARCHIVE_ENCRYPTION, BACKUP_AGE_RECIPIENT, BACKUP_GPG_RECIPIENT, AGE_BIN, GPG_BIN.
set -u
MODE=${1:-}
[[ "$MODE" == "intake" || "$MODE" == "process" ]] || { echo "pemakaian: mailops-worker intake|process" >&2; exit 2; }

BASE=${MAILOPS_DIR:-/var/mailops}
REQ="$BASE/req"
OUT="$BASE/out"
STATE="$BASE/state"
JOBS="$STATE/jobs"
MAIL_ROOT=${MAIL_ROOT:-/var/mail}
ARCHIVE_DIR=${ARCHIVE_DIR:-/var/archive}
ACCOUNTS_FILE=${ACCOUNTS_FILE:-/tmp/docker-mailserver/postfix-accounts.cf}
DOMAIN=${MAILOPS_DOMAIN:-}
DOMAIN=${DOMAIN,,}
MAX_AGE=${MAILOPS_REPORT_MAX_AGE:-120}
MAX_REQ=20
MAX_TRIES=3
RETRY_GAP=3600
KEEP_DONE=$((90 * 86400))
AGE_BIN=${AGE_BIN:-age}
GPG_BIN=${GPG_BIN:-gpg}

PURGE_ENABLED=1
[[ "${MAILBOX_PURGE_ENABLED:-1}" == "0" ]] && PURGE_ENABLED=0
GRACE_DAYS=${MAILBOX_PURGE_GRACE_DAYS:-30}
if [[ ! "$GRACE_DAYS" =~ ^[0-9]{1,4}$ ]] || (( 10#$GRACE_DAYS > 3650 )); then GRACE_DAYS=30; fi
GRACE_DAYS=$((10#$GRACE_DAYS))

LOCAL_RE='^[a-z0-9]([a-z0-9._-]{0,62}[a-z0-9])?$'
DOMAIN_RE='^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$'
EMAIL_RE='^([^@]+)@([^@]+)$'
REQ_RE='^(refresh|retire ([^ ]+) ([01])|cancel ([^ ]+))$'
FILE_RE='^[0-9a-f]{32}\.req$'
ARCH_RE='^[a-z0-9][a-z0-9.-]*__[a-z0-9][a-z0-9._-]*__[0-9]{8}-[0-9]{6}\.tar\.gz(\.age|\.gpg)?$'
AGE_RE='^age1[a-z0-9]+$'
GPG_RE='^[A-Za-z0-9@._+][A-Za-z0-9@._+-]{0,127}$'

if [[ -z "$DOMAIN" || ! "$DOMAIN" =~ $DOMAIN_RE || "$DOMAIN" == *..* ]]; then
  echo "mailops: MAILOPS_DOMAIN kosong atau tidak valid, tidak ada yang dikerjakan" >&2
  exit 1
fi
mkdir -p "$REQ" "$OUT" "$JOBS" || exit 1
chmod 0755 "$BASE" "$OUT" 2>/dev/null
chmod 0700 "$STATE" "$JOBS" 2>/dev/null
umask 077

# Kunci bersama intake dan process untuk semua tulis-ulang catatan pekerjaan (flock pada fd 9).
# Dapat bersarang: pelepasan nyata hanya saat kedalaman kembali ke 0. Pembacaan ulang + simpan harus dalam satu kunci.
exec 9>"$STATE/.jobs.lock" || exit 1
LOCK_DEPTH=0
lock() {
  if (( LOCK_DEPTH == 0 )); then flock -w 120 9 || return 1; fi
  LOCK_DEPTH=$((LOCK_DEPTH + 1))
}
unlock() {
  LOCK_DEPTH=$((LOCK_DEPTH - 1))
  if (( LOCK_DEPTH <= 0 )); then LOCK_DEPTH=0; flock -u 9; fi
}

now() { if [[ "${MAILOPS_NOW:-}" =~ ^[0-9]{1,12}$ ]]; then echo "$MAILOPS_NOW"; else date +%s; fi; }
clean() { local s=${1//[^A-Za-z0-9 .,:()=_-]/?}; echo "${s:0:200}"; }

record() {  # id status pesan
  local f="$OUT/results.tsv" tmp
  printf '%s\t%s\t%s\t%s\n' "$(now)" "$1" "$2" "$(clean "$3")" >>"$f"
  tmp="$(mktemp "$OUT/.results.XXXXXX")" && tail -n 50 "$f" >"$tmp" && chmod 0644 "$tmp" && mv -f "$tmp" "$f"
  echo "mailops: $1 $2 $3" >&2
}

# ---- daftar akun ----
accounts_has() {  # email -> 0 ada, 1 tidak ada, 2 daftar tidak terbaca atau tanpa baris akun (jangan menebak)
  local a
  local seen=0
  [[ -f "$ACCOUNTS_FILE" && -r "$ACCOUNTS_FILE" ]] || return 2
  while IFS='|' read -r a _ || [[ -n "$a" ]]; do
    [[ "${a,,}" =~ ^[^@[:space:]]+@[^@[:space:]]+$ ]] && seen=1
    [[ "${a,,}" == "$1" ]] && return 0
  done <"$ACCOUNTS_FILE"
  # Berkas kosong atau tanpa satu pun baris akun (terpotong, sedang ditulis) bukan bukti bahwa akun sudah tiada
  (( seen )) || return 2
  return 1
}

parse_email() {  # email -> P_LOC P_DOM, 0 bila lolos pola ketat dan domain sama persis
  P_LOC="" P_DOM=""
  [[ "$1" =~ $EMAIL_RE ]] || return 1
  local loc=${BASH_REMATCH[1]} dom=${BASH_REMATCH[2]}
  [[ "$dom" == "$DOMAIN" ]] || return 1
  [[ "$loc" =~ $LOCAL_RE && "$loc" != *..* ]] || return 1
  P_LOC=$loc P_DOM=$dom
}

# Jalur kotak surel yang terbukti ada langsung di bawah MAIL_ROOT/domain/lokal tanpa simlink.
# Hasil di BOX. Kembali: 0 aman, 1 tidak aman, 2 tidak ada.
safe_mailbox_dir() {  # domain lokal
  local dom=$1 loc=$2 real_root dom_dir box real
  BOX=""
  [[ "$dom" == "$DOMAIN" && "$loc" =~ $LOCAL_RE && "$loc" != *..* ]] || return 1
  real_root="$(realpath -e -- "$MAIL_ROOT" 2>/dev/null)" || return 1
  dom_dir="$real_root/$dom"
  if [[ ! -e "$dom_dir" && ! -L "$dom_dir" ]]; then return 2; fi
  [[ -d "$dom_dir" && ! -L "$dom_dir" ]] || return 1
  box="$dom_dir/$loc"
  if [[ ! -e "$box" && ! -L "$box" ]]; then return 2; fi
  [[ -d "$box" && ! -L "$box" ]] || return 1
  real="$(realpath -e -- "$box" 2>/dev/null)" || return 1
  [[ "$real" == "$box" ]] || return 1
  BOX=$box
}

# ---- catatan pekerjaan ----
job_path() { echo "$JOBS/$1__$2.job"; }

load_job() {  # berkas -> J_* ; 0 bila valid
  local f=$1 line k v name
  J_email="" J_requested=0 J_archive=0 J_archive_state=none J_archive_file="" J_purge_after=0
  J_state="" J_note="" J_attempts=0 J_next_try=0 J_updated=0
  [[ -f "$f" && ! -L "$f" ]] || return 1
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ "$line" =~ ^([a-z_]+)=(.*)$ ]] || continue
    k=${BASH_REMATCH[1]} v=${BASH_REMATCH[2]}
    case "$k" in
      email) J_email=$v ;;
      requested) [[ "$v" =~ ^[0-9]{1,12}$ ]] && J_requested=$v ;;
      archive) [[ "$v" =~ ^[01]$ ]] && J_archive=$v ;;
      archive_state) [[ "$v" =~ ^(none|pending|done|failed)$ ]] && J_archive_state=$v ;;
      archive_file) if [[ -z "$v" || "$v" =~ $ARCH_RE ]]; then J_archive_file=$v; else return 1; fi ;;
      purge_after) [[ "$v" =~ ^[0-9]{1,12}$ ]] && J_purge_after=$v ;;
      state) [[ "$v" =~ ^(waiting|archiving|purged|cancelled|failed|recreated|archived)$ ]] && J_state=$v ;;
      note) J_note=$(clean "$v") ;;
      attempts) [[ "$v" =~ ^[0-9]{1,3}$ ]] && J_attempts=$((10#$v)) ;;
      next_try) [[ "$v" =~ ^[0-9]{1,12}$ ]] && J_next_try=$v ;;
      updated) [[ "$v" =~ ^[0-9]{1,12}$ ]] && J_updated=$v ;;
    esac
  done <"$f"
  [[ -n "$J_state" ]] || return 1
  parse_email "$J_email" || return 1
  name=${f##*/}
  [[ "$name" == "${P_DOM}__${P_LOC}.job" ]] || return 1
  return 0
}

save_job() {  # tulis J_* secara atomik ke catatan milik J_email
  local tmp rc
  parse_email "$J_email" || return 1
  lock || return 1
  J_updated=$(now)
  tmp="$(mktemp "$JOBS/.job.XXXXXX")" || { unlock; return 1; }
  {
    printf 'email=%s\nrequested=%s\narchive=%s\narchive_state=%s\narchive_file=%s\npurge_after=%s\n' \
      "$J_email" "$J_requested" "$J_archive" "$J_archive_state" "$J_archive_file" "$J_purge_after"
    printf 'state=%s\nnote=%s\nattempts=%s\nnext_try=%s\nupdated=%s\n' \
      "$J_state" "$(clean "$J_note")" "$J_attempts" "$J_next_try" "$J_updated"
  } >"$tmp" && chmod 0600 "$tmp" && mv -f "$tmp" "$(job_path "$P_DOM" "$P_LOC")"; rc=$?
  (( rc == 0 )) || rm -f -- "$tmp"
  unlock
  return $rc
}

# ---- laporan ----
write_reports() {
  local tmp f name line gen email loc dom enc size mt rest
  gen=$(now)
  tmp="$(mktemp "$OUT/.jobs.XXXXXX")" || return 1
  printf '#generated\t%s\n' "$gen" >"$tmp"
  for f in "$JOBS"/*.job; do
    [[ -e "$f" ]] || continue
    load_job "$f" || continue
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$J_email" "$J_state" "$J_requested" "$J_purge_after" \
      "$J_archive" "$J_archive_state" "$J_archive_file" "$J_note" >>"$tmp"
  done
  chmod 0644 "$tmp"
  mv -f "$tmp" "$OUT/jobs.tsv"
  tmp="$(mktemp "$OUT/.archives.XXXXXX")" || return 1
  printf '#generated\t%s\n' "$gen" >"$tmp"
  for f in "$ARCHIVE_DIR"/*; do
    [[ -e "$f" || -L "$f" ]] || continue
    name=${f##*/}
    [[ "$name" =~ $ARCH_RE ]] && [[ -f "$f" && ! -L "$f" ]] || continue
    size=$(stat -c %s -- "$f" 2>/dev/null) || continue
    mt=$(stat -c %Y -- "$f" 2>/dev/null) || continue
    rest=${name%%__*}; dom=$rest
    rest=${name#*__}; loc=${rest%%__*}
    case "$name" in *.age) enc=age ;; *.gpg) enc=gpg ;; *) enc=plain ;; esac
    printf '%s\t%s\t%s\t%s@%s\t%s\n' "$name" "$size" "$mt" "$loc" "$dom" "$enc" >>"$tmp"
  done
  chmod 0644 "$tmp"
  mv -f "$tmp" "$OUT/archives.tsv"
}

# ---- arsip ----
# Memilih enkripsi: ENC_KIND (age|gpg|plain), ENC_RCPT, ENC_NOTE
choose_encryption() {
  ENC_KIND=plain ENC_RCPT="" ENC_NOTE=""
  [[ "${ARCHIVE_ENCRYPTION:-auto}" == "off" ]] && { ENC_NOTE="enkripsi dimatikan"; return; }
  local a=${BACKUP_AGE_RECIPIENT:-} g=${BACKUP_GPG_RECIPIENT:-}
  if [[ -n "$a" && "$a" =~ $AGE_RE ]] && command -v "$AGE_BIN" >/dev/null 2>&1; then
    ENC_KIND=age ENC_RCPT=$a; return
  fi
  if [[ -n "$g" && "$g" =~ $GPG_RE ]] && command -v "$GPG_BIN" >/dev/null 2>&1; then
    ENC_KIND=gpg ENC_RCPT=$g; return
  fi
  if [[ -n "$a$g" ]]; then
    ENC_NOTE="PERINGATAN: alat enkripsi tidak ada, arsip TIDAK terenkripsi"
  else
    ENC_NOTE="tanpa penerima enkripsi"
  fi
}

# Buat arsip kotak surel. Hasil: ARCH_NAME. Kembali 0 bila berhasil, bila gagal ARCH_ERR berisi sebabnya.
make_archive() {  # domain lokal
  local dom=$1 loc=$2 rc box size need avail stamp out tmp rcs
  ARCH_NAME="" ARCH_ERR=""
  safe_mailbox_dir "$dom" "$loc"; rc=$?
  if (( rc == 2 )); then ARCH_ERR="kotak surel tidak ditemukan"; return 1; fi
  if (( rc != 0 )); then ARCH_ERR="jalur kotak surel tidak aman, ditolak"; return 1; fi
  box=$BOX
  mkdir -p "$ARCHIVE_DIR" && chmod 0700 "$ARCHIVE_DIR" || { ARCH_ERR="folder arsip tidak bisa dibuat"; return 1; }
  size=$(du -sb -- "$box" 2>/dev/null | cut -f1)
  [[ "$size" =~ ^[0-9]+$ ]] || { ARCH_ERR="ukuran kotak surel tidak terbaca"; return 1; }
  need=$((size * 12 / 10))
  avail=${MAILOPS_FREE_BYTES:-$(df -B1 --output=avail -- "$ARCHIVE_DIR" 2>/dev/null | tail -n 1 | tr -d ' ')}
  [[ "$avail" =~ ^[0-9]+$ ]] || { ARCH_ERR="ruang kosong tidak terbaca"; return 1; }
  if (( avail < need )); then ARCH_ERR="ruang kosong kurang (butuh $need byte, ada $avail)"; return 1; fi
  choose_encryption
  stamp=$(date -d "@$(now)" +%Y%m%d-%H%M%S 2>/dev/null) || stamp=$(date +%Y%m%d-%H%M%S)
  out="${dom}__${loc}__${stamp}.tar.gz"
  case "$ENC_KIND" in age) out+=".age" ;; gpg) out+=".gpg" ;; esac
  [[ "$out" =~ $ARCH_RE ]] || { ARCH_ERR="nama arsip tidak valid"; return 1; }
  [[ ! -e "$ARCHIVE_DIR/$out" && ! -L "$ARCHIVE_DIR/$out" ]] || { ARCH_ERR="arsip dengan nama sama sudah ada"; return 1; }
  tmp="$ARCHIVE_DIR/$out.partial"
  rm -f -- "$tmp"
  # kode 1 dari tar (berkas berubah saat dibaca) wajar; lebih dari 1 gagal
  case "$ENC_KIND" in
    age) tar -C "$(dirname "$box")" -cf - -- "$loc" 2>/dev/null | gzip -c | "$AGE_BIN" -r "$ENC_RCPT" >"$tmp" 2>/dev/null; rcs=("${PIPESTATUS[@]}") ;;
    gpg) tar -C "$(dirname "$box")" -cf - -- "$loc" 2>/dev/null | gzip -c | "$GPG_BIN" --batch --yes --trust-model always --encrypt --recipient "$ENC_RCPT" >"$tmp" 2>/dev/null; rcs=("${PIPESTATUS[@]}") ;;
    *) tar -C "$(dirname "$box")" -cf - -- "$loc" 2>/dev/null | gzip -c >"$tmp" 2>/dev/null; rcs=("${PIPESTATUS[@]}") ;;
  esac
  if (( rcs[0] > 1 || rcs[1] != 0 )) || { [[ "$ENC_KIND" != plain ]] && (( rcs[2] != 0 )); } || [[ ! -s "$tmp" ]]; then
    rm -f -- "$tmp"
    ARCH_ERR="pembuatan arsip gagal (tar ${rcs[0]}, gzip ${rcs[1]:-?}, enkripsi ${rcs[2]:-?})"
    return 1
  fi
  # Arsip tanpa enkripsi harus bisa dibaca penuh (gzip dan daftar isi tar). Arsip age/gpg tidak bisa diperiksa isinya
  # di server karena kunci privat sengaja tidak ada di sini; hanya kode keluar semua tahap dan ukuran yang diperiksa.
  if [[ "$ENC_KIND" == plain ]] && { ! gzip -t -- "$tmp" 2>/dev/null || ! tar -tzf "$tmp" >/dev/null 2>&1; }; then
    rm -f -- "$tmp"; ARCH_ERR="arsip rusak (gzip atau daftar isi tar gagal dibaca)"; return 1
  fi
  if (( rcs[0] == 1 )); then ENC_NOTE+="${ENC_NOTE:+, }tar melaporkan berkas berubah saat dibaca (kode 1)"; fi
  chmod 0600 "$tmp" && mv -f "$tmp" "$ARCHIVE_DIR/$out" || { rm -f -- "$tmp"; ARCH_ERR="arsip tidak bisa dipindahkan"; return 1; }
  ARCH_NAME=$out
}

# ---- permintaan (intake) ----
handle_retire() {  # id email archive
  local id=$1 email=$2 arch=$3 rc f
  parse_email "$email" || { record "$id" gagal "alamat atau domain tidak valid"; return; }
  accounts_has "$email"; rc=$?
  if (( rc == 2 )); then record "$id" gagal "daftar akun tidak terbaca, permintaan ditolak"; return; fi
  if (( rc == 0 )); then record "$id" gagal "akun masih ada, permintaan ditolak: $email"; return; fi
  if (( ! PURGE_ENABLED )) && [[ "$arch" != "1" ]]; then
    record "$id" gagal "pembersihan dimatikan (MAILBOX_PURGE_ENABLED=0), hanya arsip yang boleh: $email"
    return
  fi
  safe_mailbox_dir "$P_DOM" "$P_LOC"; rc=$?
  if (( rc == 2 )); then record "$id" gagal "kotak surel tidak ditemukan: $email"; return; fi
  if (( rc != 0 )); then record "$id" gagal "jalur kotak surel tidak aman, ditolak: $email"; return; fi
  f="$(job_path "$P_DOM" "$P_LOC")"
  if [[ -e "$f" || -L "$f" ]]; then
    if load_job "$f" && [[ "$J_state" == "waiting" || "$J_state" == "archiving" ]]; then
      record "$id" gagal "sudah ada pekerjaan untuk $email"
      return
    fi
  fi
  J_email=$email J_requested=$(now) J_archive=$arch J_archive_file="" J_state=waiting J_attempts=0 J_next_try=0
  if [[ "$arch" == "1" ]]; then J_archive_state=pending J_note="menunggu arsip"; else J_archive_state=none J_note="menunggu masa tenggang"; fi
  if (( PURGE_ENABLED )); then J_purge_after=$((J_requested + GRACE_DAYS * 86400)); else J_purge_after=0; fi
  if save_job; then
    record "$id" ok "retire $email arsip=$arch tenggang=${GRACE_DAYS}h"
  else
    record "$id" gagal "catatan pekerjaan tidak bisa ditulis: $email"
  fi
}

handle_cancel() {  # id email
  local id=$1 email=$2 f
  parse_email "$email" || { record "$id" gagal "alamat atau domain tidak valid"; return; }
  f="$(job_path "$P_DOM" "$P_LOC")"
  if load_job "$f" && [[ "$J_state" == "waiting" || "$J_state" == "archiving" || "$J_state" == "failed" || "$J_state" == "archived" ]]; then
    J_state=cancelled J_note="dibatalkan admin, data tetap"
    save_job && record "$id" ok "cancel $email" || record "$id" gagal "pembatalan tidak bisa ditulis: $email"
  else
    record "$id" gagal "tidak ada pembersihan yang dapat dibatalkan: $email"
  fi
}

handle() {  # id isi
  local id=$1 content=$2
  if [[ ! "$content" =~ $REQ_RE ]]; then
    record "$id" gagal "permintaan tidak dikenal"
    return
  fi
  case "$content" in
    refresh) record "$id" ok "laporan diperbarui" ;;
    retire\ *) handle_retire "$id" "${BASH_REMATCH[2]}" "${BASH_REMATCH[3]}" ;;
    cancel\ *) handle_cancel "$id" "${BASH_REMATCH[4]}" ;;
  esac
}

run_intake() {
  local processed=0 count=0 f name content mt
  for f in "$REQ"/*.req; do
    [[ -e "$f" || -L "$f" ]] || continue
    count=$((count + 1))
    [[ $count -le $MAX_REQ ]] || break
    name=${f##*/}
    if [[ ! "$name" =~ $FILE_RE ]] || [[ -L "$f" ]] || [[ ! -f "$f" ]]; then
      rm -f -- "$f"
      # direktori bernama permintaan tidak boleh memakan jatah putaran selamanya (rm tidak mengikuti simlink)
      if [[ -d "$f" && ! -L "$f" && "$name" =~ $FILE_RE ]]; then rm -rf --one-file-system -- "$f"; fi
      continue
    fi
    content=""
    if [[ "$(stat -c %s -- "$f" 2>/dev/null || echo 99999)" -le 512 ]]; then
      # timeout: berkas yang ditukar jadi FIFO setelah pemeriksaan tidak boleh menggantung proses root ini
      content="$(timeout 2 head -c 300 -- "$f" 2>/dev/null | head -n 1)" || content=""
    fi
    content=${content//$'\r'/}
    rm -f -- "$f"
    processed=$((processed + 1))
    if lock; then
      handle "${name%.req}" "$content"
      unlock
    else
      record "${name%.req}" gagal "kunci catatan pekerjaan tidak tersedia, ulangi permintaan"
    fi
  done
  if [[ $processed -gt 0 ]]; then
    write_reports
  else
    mt=$(stat -c %Y -- "$OUT/jobs.tsv" 2>/dev/null || echo 0)
    if (( $(date +%s) - mt >= MAX_AGE )); then write_reports; fi
  fi
}

# ---- pemrosesan pekerjaan jatuh tempo (process) ----
job_active() { [[ "$J_state" == "waiting" || "$J_state" == "archiving" || "$J_state" == "failed" ]]; }
# archived dinilai ulang bila pembersihan kemudian dinyalakan
job_pending() { job_active || { [[ "$J_state" == "archived" ]] && (( PURGE_ENABLED )); }; }

# Muat ulang di bawah kunci. Kembali 0 dengan kunci TERPEGANG bila pekerjaan masih tertunda; selain itu kunci dilepas.
relock_pending() {  # berkas
  lock || return 1
  if load_job "$1" && job_pending; then return 0; fi
  unlock
  return 1
}

arch_fail() {  # berkas pesan
  if relock_pending "$1"; then
    J_state=failed J_archive_state=failed J_next_try=$(($(now) + RETRY_GAP)) J_note="arsip gagal: $2"
    save_job
    unlock
  fi
  record proses gagal "arsip ${J_email}: $2 (percobaan $J_attempts dari $MAX_TRIES)"
}

# Hapus kotak surel. Seluruh keputusan diambil di bawah kunci setelah memuat ulang catatan, jadi pembatalan yang
# masuk sebelumnya selalu menang. Kotak surel diganti nama dulu ke saudara ".purge-*" (satu langkah atomik di
# direktori yang sama), jalurnya diperiksa ulang, baru dihapus di luar kunci.
purge_job() {  # berkas
  local f=$1 rc t arch_path email dom loc tomb real
  relock_pending "$f" || return
  t=$(now)
  parse_email "$J_email" || { unlock; return; }
  dom=$P_DOM loc=$P_LOC email=$J_email
  if (( J_purge_after == 0 )); then
    # dicatat saat pembersihan mati: masa tenggang dimulai sekarang, bukan langsung
    J_purge_after=$((t + GRACE_DAYS * 86400)) J_state=waiting J_note="pembersihan dinyalakan, menunggu masa tenggang"
    save_job; unlock; return
  fi
  if (( t < J_purge_after )) || { [[ "$J_state" == "failed" ]] && (( t < J_next_try )); }; then unlock; return; fi

  # Hapus hanya bila arsip yang diminta benar-benar ada
  if [[ "$J_archive" == "1" ]]; then
    arch_path="$ARCHIVE_DIR/$J_archive_file"
    if [[ -z "$J_archive_file" || ! -f "$arch_path" || -L "$arch_path" || ! -s "$arch_path" ]]; then
      J_state=failed J_archive_state=failed J_attempts=0 J_next_try=0 J_note="arsip hilang, data tidak dihapus"
      save_job; unlock; record proses gagal "arsip $email hilang, data tidak dihapus"
      return
    fi
  fi
  # Periksa ulang akun dan jalur tepat sebelum hapus (bukan hanya saat permintaan)
  accounts_has "$email"; rc=$?
  if (( rc != 1 )); then unlock; return; fi
  safe_mailbox_dir "$dom" "$loc"; rc=$?
  if (( rc == 2 )); then
    J_state=purged J_note="kotak surel sudah tidak ada"
    save_job; unlock; record proses ok "purged $email, kotak surel sudah tidak ada"
    return
  fi
  if (( rc != 0 )); then
    J_state=failed J_next_try=$((t + RETRY_GAP)) J_note="jalur kotak surel tidak aman, data tidak dihapus"
    save_job; unlock; record proses gagal "$email: jalur kotak surel tidak aman, data tidak dihapus"
    return
  fi
  tomb="$(dirname "$BOX")/.purge-$(date +%s)-$$-$RANDOM"
  if ! mv -T -- "$BOX" "$tomb" 2>/dev/null; then
    J_state=failed J_next_try=$((t + RETRY_GAP)) J_note="kotak surel tidak bisa dipindahkan untuk dihapus"
    save_job; unlock; record proses gagal "$email: kotak surel tidak bisa dipindahkan untuk dihapus"
    return
  fi
  real="$(realpath -e -- "$tomb" 2>/dev/null)" || real=""
  if [[ "$real" != "$tomb" || -L "$tomb" || ! -d "$tomb" ]]; then
    # bukan direktori biasa di tempat yang diharapkan: kembalikan, jangan hapus apa pun
    mv -T -- "$tomb" "$BOX" 2>/dev/null
    J_state=failed J_next_try=$((t + RETRY_GAP)) J_note="jalur kotak surel berubah, data tidak dihapus"
    save_job; unlock; record proses gagal "$email: jalur kotak surel berubah, data tidak dihapus"
    return
  fi
  J_state=purged J_note="kotak surel dihapus"
  save_job; unlock
  rm -rf --one-file-system -- "$tomb" 2>/dev/null
  if [[ -e "$tomb" ]]; then
    record proses gagal "$email: sisa penghapusan akan dibersihkan pada putaran berikutnya"
  else
    record proses ok "purged $email"
  fi
}

# Sisa ".purge-*" dari penghapusan yang terputus (kotak surel sudah tidak terlihat oleh Dovecot)
sweep_tombs() {
  local d
  for d in "$MAIL_ROOT/$DOMAIN"/.purge-*; do
    [[ -d "$d" && ! -L "$d" ]] || continue
    rm -rf --one-file-system -- "$d" 2>/dev/null
  done
}

process_job() {  # berkas
  local f=$1 rc t
  load_job "$f" || return
  job_pending || return
  parse_email "$J_email" || return
  local dom=$P_DOM loc=$P_LOC email=$J_email
  t=$(now)
  accounts_has "$email"; rc=$?
  (( rc == 2 )) && return
  if (( rc == 0 )); then
    if relock_pending "$f"; then
      J_state=recreated J_note="akun dibuat ulang, data tidak dihapus"
      save_job; unlock; record proses ok "recreated $email, data tidak dihapus"
    fi
    return
  fi

  if [[ "$J_archive" == "1" && "$J_archive_state" != "done" ]]; then
    (( J_attempts >= MAX_TRIES )) && return
    (( t < J_next_try )) && return
    relock_pending "$f" || return
    J_state=archiving J_archive_state=pending J_attempts=$((J_attempts + 1)) J_note="mengarsipkan"
    save_job || { unlock; return; }
    unlock
    if ! make_archive "$dom" "$loc"; then arch_fail "$f" "$ARCH_ERR"; return; fi
    # pekerjaan bisa dibatalkan atau akun dibuat ulang selama arsip berjalan lama: muat ulang di bawah kunci
    lock || return
    if ! load_job "$f"; then unlock; return; fi
    if ! job_active; then record proses ok "arsip $email selesai tetapi pekerjaan sudah $J_state, data tidak dihapus"; fi
    J_archive_state=done J_archive_file=$ARCH_NAME J_attempts=0 J_next_try=0
    if job_active; then J_state=waiting; fi
    J_note="arsip selesai (${ENC_KIND}${ENC_NOTE:+, $ENC_NOTE})"
    save_job
    local active=0
    job_active && active=1
    unlock
    record proses ok "arsip $email: $ARCH_NAME ($ENC_KIND)${ENC_NOTE:+ $ENC_NOTE}"
    (( active )) || return
  fi

  if (( ! PURGE_ENABLED )); then
    if relock_pending "$f" && [[ "$J_archive" == "1" && "$J_archive_state" == "done" && "$J_state" != "archived" ]]; then
      J_state=archived J_purge_after=0 J_note="arsip selesai, data dibiarkan (MAILBOX_PURGE_ENABLED=0)"
      save_job
      unlock
    elif (( LOCK_DEPTH > 0 )); then unlock
    fi
    return
  fi
  purge_job "$f"
}

prune_jobs() {
  local f t
  t=$(now)
  for f in "$JOBS"/*.job; do
    [[ -e "$f" ]] || continue
    load_job "$f" || continue
    # archived tidak dipangkas: bisa dinilai ulang bila pembersihan dinyalakan kemudian
    case "$J_state" in
      purged|cancelled|recreated)
        if (( t - J_updated > KEEP_DONE )) && lock; then
          # muat ulang di bawah kunci: catatan yang diubah intake sejak tadi tidak boleh terhapus
          load_job "$f" && [[ "$J_state" =~ ^(purged|cancelled|recreated)$ ]] && (( t - J_updated > KEEP_DONE )) && rm -f -- "$f"
          unlock
        fi ;;
    esac
  done
}

case "$MODE" in
  intake) run_intake ;;
  process)
    sweep_tombs
    for jf in "$JOBS"/*.job; do
      [[ -e "$jf" ]] || continue
      process_job "$jf"
    done
    prune_jobs
    write_reports
    ;;
esac
exit 0
