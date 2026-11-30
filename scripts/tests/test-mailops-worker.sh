#!/usr/bin/env bash
# Menguji config/dms/mailops-worker.sh dengan direktori palsu, daftar akun palsu, serta age dan gpg palsu
# (tidak menyentuh /var/mail sungguhan). Termasuk percobaan traversal dan simlink: berkas di luar kotak surel
# (sentinel) tidak boleh tersentuh.
# Pemakaian: bash scripts/tests/test-mailops-worker.sh
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
W="$here/config/dms/mailops-worker.sh"
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fail() { echo "GAGAL: $*" >&2; exit 1; }
DOM=bengkayangkab.go.id
T0=1800000000
DAY=86400

mkdir -p "$tmp/bin"
printf '#!/bin/sh\nprintf "FAKE-AGE-V1\\n"; cat\n' >"$tmp/bin/age"
printf '#!/bin/sh\nprintf "FAKE-GPG-V1\\n"; cat\n' >"$tmp/bin/gpg"
printf '#!/bin/sh\ncat >/dev/null; exit 1\n' >"$tmp/bin/age-rusak"
chmod +x "$tmp/bin/age" "$tmp/bin/gpg" "$tmp/bin/age-rusak"

setup() {  # direktori baru untuk tiap skenario
  rm -rf "$tmp/w"
  mkdir -p "$tmp/w/mail/$DOM" "$tmp/w/ops/req" "$tmp/w/ops/out" "$tmp/w/outside"
  : >"$tmp/w/outside/sentinel"; echo "rahasia" >"$tmp/w/outside/sentinel"
  for u in budi siti sentinel2; do
    mkdir -p "$tmp/w/mail/$DOM/$u/cur" "$tmp/w/mail/$DOM/$u/new" "$tmp/w/mail/$DOM/$u/tmp" "$tmp/w/mail/$DOM/$u/sieve"
    echo "surel $u" >"$tmp/w/mail/$DOM/$u/cur/1.eml"
    echo "sieve" >"$tmp/w/mail/$DOM/$u/.dovecot.sieve"
  done
  # akun yang masih ada: siti dan sentinel2 (budi sudah dihapus)
  printf 'siti@%s|{SHA512-CRYPT}x\nsentinel2@%s|{SHA512-CRYPT}y\n' "$DOM" "$DOM" >"$tmp/w/accounts.cf"
  export MAILOPS_DIR="$tmp/w/ops" MAIL_ROOT="$tmp/w/mail" ARCHIVE_DIR="$tmp/w/arch" ACCOUNTS_FILE="$tmp/w/accounts.cf"
  export MAILOPS_DOMAIN=$DOM MAILOPS_NOW=$T0 MAILBOX_PURGE_GRACE_DAYS=30 MAILBOX_PURGE_ENABLED=1
  export MAILOPS_REPORT_MAX_AGE=0 MAILOPS_FREE_BYTES=1000000000 AGE_BIN="$tmp/bin/nao-ada" GPG_BIN="$tmp/bin/nao-ada"
  unset BACKUP_AGE_RECIPIENT BACKUP_GPG_RECIPIENT ARCHIVE_ENCRYPTION || true
}
req_n=0
req() {  # isi permintaan
  req_n=$((req_n + 1))
  printf '%s\n' "$1" >"$tmp/w/ops/req/$(printf '%032x' "$req_n").req"
}
intake() { bash "$W" intake 2>"$tmp/err" || fail "intake keluar dengan galat: $(cat "$tmp/err")"; }
process() { bash "$W" process 2>"$tmp/err" || fail "process keluar dengan galat: $(cat "$tmp/err")"; }
mbox() { echo "$tmp/w/mail/$DOM/$1"; }
job() { echo "$tmp/w/ops/state/jobs/${DOM}__$1.job"; }
jobval() { grep -m1 "^$2=" "$(job "$1")" | cut -d= -f2-; }
results() { cat "$tmp/w/ops/out/results.tsv" 2>/dev/null || true; }
assert_intact() {  # semua kotak surel yang tidak boleh tersentuh
  for u in "$@"; do
    [[ -f "$(mbox "$u")/cur/1.eml" && -f "$(mbox "$u")/.dovecot.sieve" ]] || fail "kotak surel $u rusak atau hilang"
  done
  [[ "$(cat "$tmp/w/outside/sentinel")" == "rahasia" ]] || fail "sentinel di luar kotak surel tersentuh"
}
no_jobs() { [[ -z "$(ls "$tmp/w/ops/state/jobs" 2>/dev/null)" ]] || fail "tidak boleh ada catatan pekerjaan: $(ls "$tmp/w/ops/state/jobs")"; }

# --- Argumen dan konfigurasi ---
setup
bash "$W" 2>/dev/null && fail "tanpa mode harus ditolak"
bash "$W" hapus 2>/dev/null && fail "mode tak dikenal harus ditolak"
MAILOPS_DOMAIN="" bash "$W" intake 2>/dev/null && fail "tanpa MAILOPS_DOMAIN harus berhenti"
MAILOPS_DOMAIN="a/b" bash "$W" intake 2>/dev/null && fail "domain berisi / harus ditolak"

# --- retire akun yang sudah dihapus: berhasil, dihapus hanya setelah masa tenggang ---
setup
req "retire budi@$DOM 0"
intake
[[ -f "$(job budi)" ]] || fail "catatan pekerjaan budi tidak dibuat: $(results)"
[[ $(jobval budi state) == waiting ]] || fail "state harus waiting"
[[ $(jobval budi purge_after) == $((T0 + 30 * DAY)) ]] || fail "purge_after salah"
[[ $(stat -c %a "$(job budi)") == 600 ]] || fail "catatan harus 600"
[[ $(stat -c %a "$tmp/w/ops/state") == 700 ]] || fail "state harus 700"
rep="$tmp/w/ops/out/jobs.tsv"
head -1 "$rep" | grep -q '^#generated	[0-9]*$' || fail "baris #generated jobs.tsv hilang"
grep -q "^budi@$DOM	waiting	$T0	$((T0 + 30 * DAY))	0	none		" "$rep" || fail "baris jobs.tsv salah: $(cat "$rep")"
[[ $(stat -c %a "$rep") == 644 ]] || fail "jobs.tsv harus 644"
head -1 "$tmp/w/ops/out/archives.tsv" | grep -q '^#generated	' || fail "archives.tsv tanpa #generated"
grep -q $'\tok\t' "$tmp/w/ops/out/results.tsv" || fail "results.tsv harus mencatat ok"
MAILOPS_NOW=$((T0 + 29 * DAY)) process
[[ -d "$(mbox budi)" ]] || fail "dihapus sebelum masa tenggang berakhir"
MAILOPS_NOW=$((T0 + 30 * DAY + 1)) process
[[ ! -e "$(mbox budi)" ]] || fail "harus dihapus setelah masa tenggang"
[[ $(jobval budi state) == purged ]] || fail "state harus purged"
assert_intact siti sentinel2
[[ -d "$tmp/w/mail/$DOM" ]] || fail "direktori domain tidak boleh terhapus"

# hapus kedua kali aman: ditolak (kotak surel sudah tidak ada) dan proses ulang tidak merusak apa pun
req "retire budi@$DOM 0"
intake
grep -q 'kotak surel tidak ditemukan' "$tmp/w/ops/out/results.tsv" || fail "retire kedua harus ditolak"
MAILOPS_NOW=$((T0 + 31 * DAY)) process
assert_intact siti sentinel2

# --- akun masih ada: ditolak ---
setup
req "retire siti@$DOM 1"
req "retire SITI@$DOM 1"
intake
no_jobs
grep -q 'akun masih ada' "$tmp/w/ops/out/results.tsv" || fail "akun masih ada harus ditolak"
assert_intact budi siti sentinel2

# --- daftar akun tak terbaca: jangan menebak ---
setup
rm -f "$ACCOUNTS_FILE"
req "retire budi@$DOM 0"
intake
no_jobs
grep -q 'daftar akun tidak terbaca' "$tmp/w/ops/out/results.tsv" || fail "daftar akun hilang harus menolak"
assert_intact budi

# --- email dan perintah jahat ditolak, tidak ada yang berubah ---
setup
bad=("retire ../outside@$DOM 0" "retire ../../etc@$DOM 0" "retire a/b@$DOM 0" "retire /etc/passwd@$DOM 0" "retire Budi@$DOM 0"
  "retire budi@other.go.id 0" "retire budi@$DOM extra 0" "retire budi@$DOM 0 extra" "retire budi@$DOM 2" "retire budi@$DOM"
  "retire budi@${DOM}/.. 0" "retire bu..di@$DOM 0" "retire .budi@$DOM 0" "retire budi.@$DOM 0" 'retire $(touch /tmp/x)@'"$DOM 0"
  "retire budi@$DOM@$DOM 0" "retire -rf@$DOM 0" "retire" "cancel" "cancel ../x@$DOM" "rm -rf /" "purge /var/mail" "retire  budi@$DOM 0"
  "REFRESH" "refresh extra")
for b in "${bad[@]}"; do req "$b"; done
intake
no_jobs
n_gagal=$(grep -c $'\tgagal\t' "$tmp/w/ops/out/results.tsv" || true)
n_ok=$(grep -c $'\tok\t' "$tmp/w/ops/out/results.tsv" || true)
[[ $n_ok == 0 ]] || fail "permintaan jahat tidak boleh ada yang ok: $(results)"
[[ $n_gagal == 20 ]] || fail "hanya 20 permintaan per putaran, ada $n_gagal"
# putaran berikutnya memproses sisanya
intake
n_gagal=$(grep -c $'\tgagal\t' "$tmp/w/ops/out/results.tsv" || true)
[[ $n_gagal == ${#bad[@]} ]] || fail "semua ${#bad[@]} permintaan jahat harus gagal, ada $n_gagal"
assert_intact budi siti sentinel2
[[ -z "$(ls "$tmp/w/ops/req")" ]] || fail "berkas permintaan harus dihapus semua"

# --- berkas permintaan: simlink, FIFO, terlalu besar, nama salah dibuang tanpa dibuka ---
setup
echo "retire budi@$DOM 0" >"$tmp/w/outside/payload"
ln -s "$tmp/w/outside/payload" "$tmp/w/ops/req/$(printf '%032x' 901).req"
mkfifo "$tmp/w/ops/req/$(printf '%032x' 902).req"
{ printf 'retire budi@%s 0 ' "$DOM"; head -c 600 /dev/zero | tr '\0' 'a'; echo; } >"$tmp/w/ops/req/$(printf '%032x' 903).req"
echo "retire budi@$DOM 0" >"$tmp/w/ops/req/salah.req"
echo "retire budi@$DOM 0" >"$tmp/w/ops/req/$(printf "%032X" 2748).req"
mkdir "$tmp/w/ops/req/$(printf '%032x' 905).req"
start=$(date +%s)
intake
(( $(date +%s) - start < 10 )) || fail "FIFO menggantung pekerja"
no_jobs
[[ -z "$(ls -A "$tmp/w/ops/req")" ]] || fail "berkas aneh harus dibuang: $(ls -A "$tmp/w/ops/req")"
[[ -f "$tmp/w/outside/payload" ]] || fail "target simlink permintaan tidak boleh dihapus"
assert_intact budi

# --- kotak surel berupa simlink ke luar: ditolak, target tidak tersentuh ---
setup
mkdir -p "$tmp/w/outside/korban/cur"; echo data >"$tmp/w/outside/korban/cur/x"
ln -s "$tmp/w/outside/korban" "$(mbox evil)"
req "retire evil@$DOM 1"
req "retire evil@$DOM 0"
intake
no_jobs
grep -q 'tidak aman' "$tmp/w/ops/out/results.tsv" || fail "simlink harus ditolak"
[[ -f "$tmp/w/outside/korban/cur/x" ]] || fail "target simlink tersentuh"
[[ ! -e "$tmp/w/arch" || -z "$(ls -A "$tmp/w/arch")" ]] || fail "tidak boleh ada arsip dari simlink"

# --- kotak surel ditukar simlink SETELAH permintaan diterima: process menolak, data tidak tersentuh ---
setup
MAILBOX_PURGE_GRACE_DAYS=0
req "retire budi@$DOM 0"
intake
[[ -f "$(job budi)" ]] || fail "pekerjaan harus tercatat"
mkdir -p "$tmp/w/outside/korban2/cur"; echo data >"$tmp/w/outside/korban2/cur/x"
mv "$(mbox budi)" "$tmp/w/budi-pindah"
ln -s "$tmp/w/outside/korban2" "$(mbox budi)"
MAILOPS_NOW=$((T0 + 100)) process
[[ -f "$tmp/w/outside/korban2/cur/x" ]] || fail "target simlink tersentuh saat hapus"
[[ -L "$(mbox budi)" ]] || fail "simlink tidak boleh disentuh"
[[ $(jobval budi state) == failed ]] || fail "state harus failed untuk jalur tidak aman"
[[ -f "$tmp/w/budi-pindah/cur/1.eml" ]] || fail "data asli tersentuh"
assert_intact siti sentinel2

# --- kotak surel diganti simlink dengan arsip diminta: arsip juga ditolak ---
setup
req "retire budi@$DOM 1"
intake
rm -rf "$(mbox budi)"; ln -s "$tmp/w/outside" "$(mbox budi)"
MAILOPS_NOW=$((T0 + 100)) process
[[ -z "$(ls -A "$tmp/w/arch" 2>/dev/null)" ]] || fail "simlink tidak boleh diarsipkan"
[[ $(jobval budi state) == failed ]] || fail "state harus failed"
assert_intact siti

# --- direktori domain berupa simlink: ditolak ---
setup
mkdir -p "$tmp/w/outside/domreal/budi/cur"; echo data >"$tmp/w/outside/domreal/budi/cur/x"
rm -rf "$tmp/w/mail2"; mkdir -p "$tmp/w/mail2"
ln -s "$tmp/w/outside/domreal" "$tmp/w/mail2/$DOM"
MAIL_ROOT="$tmp/w/mail2" req "retire budi@$DOM 1"
MAIL_ROOT="$tmp/w/mail2" intake
no_jobs
grep -q 'tidak aman' "$tmp/w/ops/out/results.tsv" || fail "domain simlink harus ditolak"
[[ -f "$tmp/w/outside/domreal/budi/cur/x" ]] || fail "target simlink domain tersentuh"
# MAIL_ROOT sendiri boleh simlink (dinormalisasi), selama domain dan kotak surel nyata
ln -s "$tmp/w/mail" "$tmp/w/mail-link"
req "retire budi@$DOM 0"
MAIL_ROOT="$tmp/w/mail-link" intake
[[ -f "$(job budi)" ]] || fail "MAIL_ROOT simlink yang dinormalisasi harus diterima: $(results)"

# --- arsip polos: 0600, isi benar, tercatat, hapus setelah arsip selesai ---
setup
MAILBOX_PURGE_GRACE_DAYS=0
req "retire budi@$DOM 1"
intake
[[ $(jobval budi archive_state) == pending ]] || fail "archive_state harus pending"
MAILOPS_NOW=$((T0 + 10)) process
a=$(ls "$tmp/w/arch")
[[ "$a" =~ ^${DOM}__budi__[0-9]{8}-[0-9]{6}\.tar\.gz$ ]] || fail "nama arsip salah: $a"
[[ $(stat -c %a "$tmp/w/arch/$a") == 600 ]] || fail "arsip harus 0600"
[[ $(stat -c %a "$tmp/w/arch") == 700 ]] || fail "folder arsip harus 700"
tar -tzf "$tmp/w/arch/$a" | grep -qx 'budi/cur/1.eml' || fail "isi arsip salah: $(tar -tzf "$tmp/w/arch/$a")"
tar -tzf "$tmp/w/arch/$a" | grep -qx 'budi/.dovecot.sieve' || fail "arsip tanpa .dovecot.sieve"
ls "$tmp/w/arch" | grep -q partial && fail "tidak boleh ada .partial"
[[ ! -e "$(mbox budi)" ]] || fail "kotak surel harus dihapus setelah arsip selesai (tenggang 0)"
[[ $(jobval budi state) == purged && $(jobval budi archive_state) == done ]] || fail "state akhir salah"
[[ $(jobval budi archive_file) == "$a" ]] || fail "archive_file salah"
grep -q "^$a	[0-9]*	[0-9]*	budi@$DOM	plain$" "$tmp/w/ops/out/archives.tsv" || fail "archives.tsv salah: $(cat "$tmp/w/ops/out/archives.tsv")"
grep -q 'plain) tanpa penerima enkripsi' "$tmp/w/ops/out/results.tsv" || fail "catatan plain harus eksplisit"
assert_intact siti sentinel2

# --- enkripsi age / gpg bila penerima diisi dan alat ada ---
setup
MAILBOX_PURGE_GRACE_DAYS=0 BACKUP_AGE_RECIPIENT=age1qqqqqqqq AGE_BIN="$tmp/bin/age" req "retire budi@$DOM 1"
MAILBOX_PURGE_GRACE_DAYS=0 BACKUP_AGE_RECIPIENT=age1qqqqqqqq AGE_BIN="$tmp/bin/age" intake
MAILBOX_PURGE_GRACE_DAYS=0 BACKUP_AGE_RECIPIENT=age1qqqqqqqq AGE_BIN="$tmp/bin/age" MAILOPS_NOW=$((T0 + 10)) process
a=$(ls "$tmp/w/arch"); [[ "$a" == *.tar.gz.age ]] || fail "arsip age harus berakhiran .age: $a"
[[ "$(head -1 "$tmp/w/arch/$a")" == "FAKE-AGE-V1" ]] || fail "arsip harus melewati age"
[[ $(stat -c %a "$tmp/w/arch/$a") == 600 ]] || fail "arsip age harus 0600"
grep -q "	age$" "$tmp/w/ops/out/archives.tsv" || fail "enc harus age"
[[ ! -e "$(mbox budi)" ]] || fail "harus dihapus"

setup
export MAILBOX_PURGE_GRACE_DAYS=0 BACKUP_GPG_RECIPIENT=ID_KUNCI GPG_BIN="$tmp/bin/gpg"
req "retire budi@$DOM 1"; intake; MAILOPS_NOW=$((T0 + 10)) process
a=$(ls "$tmp/w/arch"); [[ "$a" == *.tar.gz.gpg ]] || fail "arsip gpg harus berakhiran .gpg: $a"
[[ "$(head -1 "$tmp/w/arch/$a")" == "FAKE-GPG-V1" ]] || fail "arsip harus melewati gpg"
grep -q "	gpg$" "$tmp/w/ops/out/archives.tsv" || fail "enc harus gpg"
unset BACKUP_GPG_RECIPIENT

# penerima diisi tetapi alat tidak ada: tetap arsip, ditandai plain dengan peringatan jelas
setup
export MAILBOX_PURGE_GRACE_DAYS=0 BACKUP_AGE_RECIPIENT=age1qqqqqqqq
req "retire budi@$DOM 1"; intake; MAILOPS_NOW=$((T0 + 10)) process
a=$(ls "$tmp/w/arch"); [[ "$a" == *.tar.gz ]] || fail "tanpa alat harus .tar.gz polos: $a"
grep -q "	plain$" "$tmp/w/ops/out/archives.tsv" || fail "enc harus plain"
grep -q 'TIDAK terenkripsi' "$tmp/w/ops/out/results.tsv" || fail "peringatan plain harus tercatat di hasil"
# ARCHIVE_ENCRYPTION=off: tidak mengenkripsi walau alat ada
setup
export AGE_BIN="$tmp/bin/age" ARCHIVE_ENCRYPTION=off
req "retire budi@$DOM 1"; intake; MAILOPS_NOW=$((T0 + 10)) process
a=$(ls "$tmp/w/arch"); [[ "$a" == *.tar.gz ]] || fail "ARCHIVE_ENCRYPTION=off harus polos: $a"
unset BACKUP_AGE_RECIPIENT ARCHIVE_ENCRYPTION MAILBOX_PURGE_GRACE_DAYS

# --- arsip gagal menahan penghapusan; percobaan ulang maks 3 dengan jeda 1 jam ---
setup
export MAILBOX_PURGE_GRACE_DAYS=0 BACKUP_AGE_RECIPIENT=age1qqqqqqqq AGE_BIN="$tmp/bin/age-rusak"
req "retire budi@$DOM 1"; intake
MAILOPS_NOW=$((T0 + 10)) process
[[ -d "$(mbox budi)" ]] || fail "arsip gagal tidak boleh menghapus data"
[[ $(jobval budi state) == failed && $(jobval budi archive_state) == failed ]] || fail "state harus failed"
[[ $(jobval budi attempts) == 1 ]] || fail "percobaan harus 1"
[[ -z "$(ls -A "$tmp/w/arch")" ]] || fail "arsip gagal tidak boleh meninggalkan berkas: $(ls -A "$tmp/w/arch")"
MAILOPS_NOW=$((T0 + 20)) process
[[ $(jobval budi attempts) == 1 ]] || fail "belum jeda 1 jam, tidak boleh dicoba lagi"
MAILOPS_NOW=$((T0 + 4000)) process
[[ $(jobval budi attempts) == 2 ]] || fail "percobaan kedua setelah 1 jam"
MAILOPS_NOW=$((T0 + 8000)) process
[[ $(jobval budi attempts) == 3 ]] || fail "percobaan ketiga"
MAILOPS_NOW=$((T0 + 20000)) process
[[ $(jobval budi attempts) == 3 ]] || fail "maks 3 percobaan"
[[ -d "$(mbox budi)" ]] || fail "data harus tetap utuh setelah arsip gagal 3 kali"
# permintaan ulang oleh admin (state failed boleh ditimpa) dengan alat yang benar berhasil
export AGE_BIN="$tmp/bin/age"
MAILOPS_NOW=$((T0 + 30000)) req "retire budi@$DOM 1"
MAILOPS_NOW=$((T0 + 30000)) intake
[[ $(jobval budi attempts) == 0 ]] || fail "permintaan ulang harus mengatur ulang percobaan"
MAILOPS_NOW=$((T0 + 30010)) process
[[ ! -e "$(mbox budi)" ]] || fail "setelah arsip berhasil data harus dihapus"
[[ "$(ls "$tmp/w/arch")" == *.age ]] || fail "arsip age harus ada"
unset BACKUP_AGE_RECIPIENT MAILBOX_PURGE_GRACE_DAYS

# --- ruang kosong kurang: gagal tanpa menghapus ---
setup
export MAILBOX_PURGE_GRACE_DAYS=0
req "retire budi@$DOM 1"; intake
MAILOPS_FREE_BYTES=10 MAILOPS_NOW=$((T0 + 10)) process
[[ -d "$(mbox budi)" ]] || fail "ruang kurang tidak boleh menghapus"
grep -q 'ruang kosong kurang' "$tmp/w/ops/out/results.tsv" || fail "pesan ruang kurang harus tercatat"
[[ -z "$(ls -A "$tmp/w/arch")" ]] || fail "tidak boleh ada arsip"
unset MAILBOX_PURGE_GRACE_DAYS

# --- arsip selesai tetapi berkas arsip hilang sebelum jatuh tempo: tidak menghapus ---
setup
req "retire budi@$DOM 1"; intake
MAILOPS_NOW=$((T0 + 10)) process
[[ $(jobval budi archive_state) == done ]] || fail "arsip harus selesai"
[[ -d "$(mbox budi)" ]] || fail "belum jatuh tempo, data harus ada"
rm -f "$tmp/w/arch/"*
MAILOPS_NOW=$((T0 + 31 * DAY)) process
[[ -d "$(mbox budi)" ]] || fail "arsip hilang harus menahan penghapusan"
[[ $(jobval budi state) == failed ]] || fail "state harus failed"

# --- masa tenggang 0 tanpa arsip: dihapus pada putaran process berikutnya ---
setup
MAILBOX_PURGE_GRACE_DAYS=0 req "retire budi@$DOM 0"
MAILBOX_PURGE_GRACE_DAYS=0 intake
MAILBOX_PURGE_GRACE_DAYS=0 process
[[ ! -e "$(mbox budi)" ]] || fail "tenggang 0 harus dihapus segera"
assert_intact siti sentinel2

# --- akun dibuat ulang saat menunggu: recreated, data utuh walau sudah lewat jatuh tempo ---
setup
req "retire budi@$DOM 0"; intake
printf 'budi@%s|{SHA512-CRYPT}z\n' "$DOM" >>"$ACCOUNTS_FILE"
MAILOPS_NOW=$((T0 + 60 * DAY)) process
[[ $(jobval budi state) == recreated ]] || fail "state harus recreated"
assert_intact budi siti sentinel2
# permintaan retire baru saat akun ada ditolak
req "retire budi@$DOM 0"; intake
grep -q 'akun masih ada' "$tmp/w/ops/out/results.tsv" || fail "retire akun yang dibuat ulang harus ditolak"

# --- cancel: data utuh ---
setup
req "retire budi@$DOM 0"; intake
req "cancel budi@$DOM"; intake
[[ $(jobval budi state) == cancelled ]] || fail "state harus cancelled"
MAILOPS_NOW=$((T0 + 60 * DAY)) process
assert_intact budi siti sentinel2
req "cancel siti@$DOM"; intake
[[ ! -e "$(job siti)" ]] || fail "cancel tanpa pekerjaan tidak boleh membuat catatan"
grep -q 'tidak ada pembersihan' "$tmp/w/ops/out/results.tsv" || fail "cancel tanpa pekerjaan harus gagal"
# setelah dibatalkan, retire baru boleh
req "retire budi@$DOM 0"; intake
[[ $(jobval budi state) == waiting ]] || fail "retire setelah cancel harus menjadi waiting"
# retire ganda saat sudah menunggu ditolak
req "retire budi@$DOM 0"; intake
grep -q 'sudah ada pekerjaan' "$tmp/w/ops/out/results.tsv" || fail "retire ganda harus ditolak"

# --- MAILBOX_PURGE_ENABLED=0: tidak menghapus, hanya arsip ---
setup
export MAILBOX_PURGE_ENABLED=0 MAILBOX_PURGE_GRACE_DAYS=0
req "retire budi@$DOM 0"; intake
no_jobs
grep -q 'pembersihan dimatikan' "$tmp/w/ops/out/results.tsv" || fail "retire tanpa arsip harus ditolak saat purge mati"
req "retire budi@$DOM 1"; intake
MAILOPS_NOW=$((T0 + 100 * DAY)) process
ls "$tmp/w/arch" | grep -q 'budi__' || fail "arsip tetap dibuat saat purge mati"
assert_intact budi siti
[[ $(jobval budi state) == archived ]] || fail "state harus archived"
# pekerjaan lama yang menunggu tidak dihapus bila purge dimatikan belakangan
setup
req "retire budi@$DOM 0"; intake
MAILBOX_PURGE_ENABLED=0 MAILOPS_NOW=$((T0 + 100 * DAY)) process
assert_intact budi
unset MAILBOX_PURGE_ENABLED MAILBOX_PURGE_GRACE_DAYS

# --- laporan: arsip berisi nama tidak valid diabaikan; simlink arsip diabaikan ---
setup
mkdir -p "$tmp/w/arch"
echo x >"$tmp/w/arch/bukan-arsip.txt"
echo x >"$tmp/w/arch/${DOM}__x__20260101-000000.tar.gz.partial"
ln -s "$tmp/w/outside/sentinel" "$tmp/w/arch/${DOM}__y__20260101-000000.tar.gz"
echo x >"$tmp/w/arch/${DOM}__z__20260101-000000.tar.gz"
req refresh; intake
a="$tmp/w/ops/out/archives.tsv"
[[ $(grep -vc '^#' "$a") == 1 ]] || fail "hanya arsip valid yang dilaporkan: $(cat "$a")"
grep -q "^${DOM}__z__20260101-000000.tar.gz	2	" "$a" || fail "arsip z tidak dilaporkan"

# --- pemangkasan pekerjaan selesai > 90 hari ---
setup
req "retire budi@$DOM 0"; intake
req "cancel budi@$DOM"; intake
MAILOPS_NOW=$((T0 + 91 * DAY)) process
[[ ! -e "$(job budi)" ]] || fail "pekerjaan selesai > 90 hari harus dipangkas"
assert_intact budi siti sentinel2

# --- catatan pekerjaan rusak/jahat tidak dieksekusi dan tidak membuat penghapusan ---
setup
mkdir -p "$tmp/w/ops/state/jobs"
printf 'email=../../outside@%s\nstate=waiting\npurge_after=0\n' "$DOM" >"$tmp/w/ops/state/jobs/${DOM}__budi.job"
printf 'email=siti@%s\nstate=waiting\npurge_after=0\narchive_file=../../x\n' "$DOM" >"$tmp/w/ops/state/jobs/${DOM}__siti.job"
printf 'email=budi@%s\nstate=waiting\npurge_after=0; touch %s/pwned\n' "$DOM" "$tmp/w" >"$tmp/w/ops/state/jobs/${DOM}__kotor.job"
MAILOPS_NOW=$((T0 + 100)) process
assert_intact budi siti sentinel2
[[ ! -e "$tmp/w/pwned" ]] || fail "isi catatan dieksekusi"

# --- daftar akun kosong atau tanpa baris akun = "tidak diketahui": tidak boleh menghapus ---
for content in "" "bukan-baris-akun" "|{SHA512-CRYPT}x"; do
  setup
  req "retire budi@$DOM 0"; intake
  printf '%s' "$content" >"$tmp/w/accounts.cf"
  MAILOPS_NOW=$((T0 + 31 * DAY)) process
  assert_intact budi siti sentinel2
  [[ $(jobval budi state) == waiting ]] || fail "daftar akun tak berguna ('$content') tidak boleh mengubah pekerjaan"
done
setup
printf '' >"$tmp/w/accounts.cf"
req "retire budi@$DOM 0"; intake
no_jobs
grep -q 'daftar akun tidak terbaca' "$tmp/w/ops/out/results.tsv" || fail "retire dengan daftar akun kosong harus ditolak"
setup
req "retire budi@$DOM 0"; intake
MAILOPS_NOW=$((T0 + 31 * DAY)) process
[[ ! -e "$(mbox budi)" ]] || fail "dengan daftar akun sehat, budi harus dihapus"
assert_intact siti sentinel2
ls -d "$tmp/w/mail/$DOM"/.purge-* 2>/dev/null && fail "sisa .purge-* tertinggal"

# --- pembatalan yang masuk tepat sebelum hapus (pekerjaan dimuat ulang di bawah kunci) ---
setup
req "retire budi@$DOM 0"; intake
mkdir -p "$tmp/fakeflock"
realflock=$(command -v flock)
cat >"$tmp/fakeflock/flock" <<EOS
#!/bin/bash
if [[ ! -e "$tmp/flock.done" && "\$1" == "-w" ]]; then
  : >"$tmp/flock.done"
  sed -i 's/^state=.*/state=cancelled/' "$(job budi)"
fi
exec "$realflock" "\$@"
EOS
chmod +x "$tmp/fakeflock/flock"
rm -f "$tmp/flock.done"
PATH="$tmp/fakeflock:$PATH" MAILOPS_NOW=$((T0 + 31 * DAY)) process
[[ -e "$tmp/flock.done" ]] || fail "pembatalan palsu tidak terpicu"
assert_intact budi siti sentinel2
[[ $(jobval budi state) == cancelled ]] || fail "pembatalan yang masuk sebelum hapus harus menang: $(jobval budi state)"

# --- kunci dilepas: intake menunggu kunci yang dipegang (tidak menimpa) ---
setup
req "retire budi@$DOM 0"; intake
exec 8>"$tmp/w/ops/state/.jobs.lock"; flock 8
req "cancel budi@$DOM"
( sleep 1; flock -u 8 ) &
bash "$W" intake 2>/dev/null
wait
exec 8>&-
[[ $(jobval budi state) == cancelled ]] || fail "cancel setelah kunci dilepas harus berhasil"

# --- tar: kode keluar lebih dari 1 gagal, kode 1 ditoleransi dan dicatat ---
realtar=$(command -v tar)
mkdir -p "$tmp/faketar"
printf '#!/bin/sh\ncat >/dev/null 2>&1 </dev/null; echo "tar: boom" >&2; exit 2\n' >"$tmp/faketar/tar"
chmod +x "$tmp/faketar/tar"
setup
req "retire budi@$DOM 1"; intake
PATH="$tmp/faketar:$PATH" MAILOPS_NOW=$((T0 + 31 * DAY)) process
assert_intact budi siti sentinel2
[[ $(jobval budi archive_state) == failed ]] || fail "tar kode 2 harus menggagalkan arsip"
[[ -z "$(ls "$tmp/w/arch" 2>/dev/null)" ]] || fail "arsip gagal tidak boleh tersisa: $(ls "$tmp/w/arch")"
printf '#!/bin/sh\n"%s" "$@"; rc=$?; case "$*" in *-cf*) [ $rc -eq 0 ] && exit 1;; esac; exit $rc\n' "$realtar" >"$tmp/faketar/tar"
setup
req "retire budi@$DOM 1"; intake
PATH="$tmp/faketar:$PATH" MAILOPS_NOW=$((T0 + 1)) process
[[ $(jobval budi archive_state) == done ]] || fail "tar kode 1 harus ditoleransi: $(jobval budi note)"
grep -q 'kode 1' "$(job budi)" || fail "tar kode 1 harus dicatat di catatan"
# arsip tanpa enkripsi yang rusak (bukan gzip) ditolak oleh pemeriksaan isi
printf '#!/bin/sh\ncase "$1" in -t) exec "%s" "$@";; esac\ncat >/dev/null; printf "bukan gzip"\n' "$(command -v gzip)" >"$tmp/faketar/gzip"
chmod +x "$tmp/faketar/gzip"
printf '#!/bin/sh\nexec "%s" "$@"\n' "$realtar" >"$tmp/faketar/tar"
setup
req "retire budi@$DOM 1"; intake
PATH="$tmp/faketar:$PATH" MAILOPS_NOW=$((T0 + 1)) process
[[ $(jobval budi archive_state) == failed ]] || fail "arsip rusak harus ditolak"
assert_intact budi

# --- archived dinilai ulang saat pembersihan dinyalakan: masa tenggang dimulai saat itu, lalu dihapus ---
setup
req "retire budi@$DOM 1"
MAILBOX_PURGE_ENABLED=0 intake
MAILBOX_PURGE_ENABLED=0 MAILOPS_NOW=$((T0 + 100 * DAY)) process
[[ $(jobval budi state) == archived ]] || fail "harus archived saat purge mati"
MAILOPS_NOW=$((T0 + 200 * DAY)) process
assert_intact budi
[[ $(jobval budi state) == waiting ]] || fail "archived harus menjadi waiting saat purge dinyalakan"
[[ $(jobval budi purge_after) == $((T0 + 230 * DAY)) ]] || fail "masa tenggang harus mulai saat dinyalakan: $(jobval budi purge_after)"
MAILOPS_NOW=$((T0 + 229 * DAY)) process
[[ -d "$(mbox budi)" ]] || fail "dihapus sebelum masa tenggang baru berakhir"
MAILOPS_NOW=$((T0 + 231 * DAY)) process
[[ ! -e "$(mbox budi)" ]] || fail "archived harus dihapus setelah masa tenggang baru"
assert_intact siti sentinel2
# archived tidak dipangkas oleh prune
setup
req "retire budi@$DOM 1"
MAILBOX_PURGE_ENABLED=0 intake
MAILBOX_PURGE_ENABLED=0 MAILOPS_NOW=$((T0 + 100 * DAY)) process
MAILBOX_PURGE_ENABLED=0 MAILOPS_NOW=$((T0 + 400 * DAY)) process
[[ -e "$(job budi)" ]] || fail "archived tidak boleh dipangkas"

echo "OK"
