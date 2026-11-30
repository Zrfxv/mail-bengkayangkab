#!/usr/bin/env bash
# Menguji config/dms/holdq-worker.sh dengan postqueue dan postsuper palsu (tidak menyentuh Postfix).
# Pemakaian: bash scripts/tests/test-holdq-worker.sh
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fail() { echo "GAGAL: $*" >&2; exit 1; }
mkdir -p "$tmp/bin" "$tmp/q/req" "$tmp/q/out"
# Antrean palsu: A1B2C3D4E5 dan F6A7B8C9D0 (tahan, spam@), 0123456789AB (tahan, lain@), 99AABBCCDD (aktif, spam@)
cat > "$tmp/queue" <<'Q'
-Queue ID-  --Size-- ----Arrival Time---- -Sender/Recipient-------
A1B2C3D4E5!     1000 Sun Nov 29 10:00:00  spam@bengkayangkab.go.id
                                         x@example.com

F6A7B8C9D0!     2000 Sun Nov 29 10:01:00  SPAM@bengkayangkab.go.id
                                         y@example.com

0123456789AB!    300 Sun Nov 29 10:02:00  lain@bengkayangkab.go.id
                                         z@example.com

99AABBCCDD*      400 Sun Nov 29 10:03:00  spam@bengkayangkab.go.id
                                         w@example.com

-- 3 Kbytes in 4 Requests.
Q
cat > "$tmp/bin/postqueue" <<EOF2
#!/bin/sh
if [ "\$1" = "-p" ]; then cat "$tmp/queue"; else echo "postqueue \$*" >> "$tmp/calls"; fi
EOF2
cat > "$tmp/bin/postsuper" <<EOF2
#!/bin/sh
echo "postsuper \$*" >> "$tmp/calls"
EOF2
chmod +x "$tmp/bin/postqueue" "$tmp/bin/postsuper"
export PATH="$tmp/bin:$PATH" HOLDQ_DIR="$tmp/q" HOLDQ_REPORT_MAX_AGE=0
: > "$tmp/calls"
run() { bash "$here/config/dms/holdq-worker.sh" 2>"$tmp/err" || fail "worker keluar dengan galat: $(cat "$tmp/err")"; }
req() { printf '%s\n' "$2" > "$tmp/q/req/$1.req"; }
id() { printf '%032x' "$1"; }

# Laporan: hanya surel tahan, pengirim huruf kecil
run
rep="$tmp/q/out/hold-report.tsv"
head -1 "$rep" | grep -q '^#generated	[0-9]*$' || fail "baris #generated hilang"
[[ $(grep -c '' "$rep") == 4 ]] || fail "harus 3 surel tahan: $(cat "$rep")"
grep -qx $'A1B2C3D4E5\t1000\tspam@bengkayangkab.go.id' "$rep" || fail "baris A1B2C3D4E5 salah"
grep -qx $'F6A7B8C9D0\t2000\tspam@bengkayangkab.go.id' "$rep" || fail "pengirim harus huruf kecil"
grep -q '99AABBCCDD' "$rep" && fail "surel aktif (bukan tahan) tidak boleh ada di laporan"
[[ $(stat -c %a "$rep") == 644 ]] || fail "laporan harus 644"

# release satu ID
req "$(id 1)" "release A1B2C3D4E5"
run
grep -qx 'postsuper -H A1B2C3D4E5' "$tmp/calls" || fail "release harus memanggil postsuper -H"
grep -qx 'postqueue -i A1B2C3D4E5' "$tmp/calls" || fail "release harus memicu pengiriman"
[[ -e "$tmp/q/req/$(id 1).req" ]] && fail "berkas permintaan harus dihapus"
grep -q $'\t'"$(id 1)"$'\tok\t' "$tmp/q/out/hold-results.tsv" || fail "hasil ok tidak dicatat"

# delete satu ID: dibatasi ke antrean hold
: > "$tmp/calls"
req "$(id 2)" "delete 0123456789AB"
run
grep -qx 'postsuper -d 0123456789AB hold' "$tmp/calls" || fail "delete harus memakai antrean hold: $(cat "$tmp/calls")"

# ID tidak ada di antrean tahan (surel aktif) ditolak
: > "$tmp/calls"
req "$(id 3)" "delete 99AABBCCDD"
run
[[ ! -s "$tmp/calls" ]] || fail "surel yang tidak ditahan tidak boleh disentuh: $(cat "$tmp/calls")"
grep -q $'\t'"$(id 3)"$'\tgagal\t' "$tmp/q/out/hold-results.tsv" || fail "penolakan harus dicatat"

# Masukan berbahaya: tidak ada panggilan sama sekali
: > "$tmp/calls"
n=10
for bad in "release ../../etc/passwd" "release A1B2C3D4E5;id" 'release $(id)' "release A1B2" "delete -- -d" "release A1B2C3D4E5 extra" \
           "postsuper -d ALL" "flush" "release-sender nobody" "delete-sender a b@x.id" "release-sender \$x@y.id" "delete ALL" "" "refresh x"; do
  n=$((n + 1)); req "$(id "$n")" "$bad"
done
printf 'release A1B2C3D4E5\nrelease 0123456789AB\n' > "$tmp/q/req/$(id 50).req"      # baris kedua diabaikan
ln -s /etc/passwd "$tmp/q/req/$(id 51).req"                                            # symlink
printf 'delete A1B2C3D4E5\n' > "$tmp/q/req/nama-salah.req"                             # nama tidak sah
head -c 2000 /dev/zero | tr '\0' 'a' > "$tmp/q/req/$(id 52).req"                       # terlalu besar
run
grep -q 'postsuper -d' "$tmp/calls" && fail "tidak boleh ada delete dari masukan berbahaya: $(cat "$tmp/calls")"
grep -vqx 'postsuper -H A1B2C3D4E5\|postqueue -i A1B2C3D4E5' "$tmp/calls" && fail "panggilan tak terduga: $(cat "$tmp/calls")"
[[ -z "$(ls -A "$tmp/q/req")" ]] || fail "semua berkas permintaan harus dibersihkan: $(ls "$tmp/q/req")"
[[ -e /etc/passwd ]] || fail "symlink tidak boleh menghapus target"

# release-sender: semua surel tahan dari pengirim (tanpa memedulikan huruf besar)
: > "$tmp/calls"
req "$(id 60)" "release-sender Spam@bengkayangkab.go.id"
run
[[ $(grep -c '^postsuper -H' "$tmp/calls") == 2 ]] || fail "release-sender harus melepas 2 surel: $(cat "$tmp/calls")"
grep -q 'postsuper -H 0123456789AB' "$tmp/calls" && fail "surel pengirim lain tidak boleh dilepas"

# delete-sender
: > "$tmp/calls"
req "$(id 61)" "delete-sender lain@bengkayangkab.go.id"
run
[[ $(cat "$tmp/calls") == 'postsuper -d 0123456789AB hold' ]] || fail "delete-sender salah: $(cat "$tmp/calls")"

# refresh tanpa panggilan postsuper, hasil dibatasi 50 baris
: > "$tmp/calls"
for i in $(seq 100 170); do req "$(id "$i")" "refresh"; done
for _ in 1 2 3 4; do run; done
[[ ! -s "$tmp/calls" ]] || fail "refresh tidak boleh memanggil apa pun"
[[ $(grep -c '' "$tmp/q/out/hold-results.tsv") -le 50 ]] || fail "hold-results.tsv harus dipangkas 50 baris"
# autoclear: hanya alamat valid, ditulis ke autosuspend-clear.tsv, tanpa memanggil postsuper
: > "$tmp/calls"
req "$(id 200)" "autoclear Budi@bengkayangkab.go.id"
req "$(id 201)" "autoclear bad;id"
req "$(id 202)" "autoclear"
req "$(id 203)" "autoclear a@b.id extra"
run
clr="$tmp/q/out/autosuspend-clear.tsv"
[[ $(grep -c '' "$clr") == 1 ]] || fail "autoclear harus menulis tepat satu baris: $(cat "$clr")"
grep -qE $'^[0-9]+\tbudi@bengkayangkab.go.id$' "$clr" || fail "format autosuspend-clear.tsv salah: $(cat "$clr")"
[[ ! -s "$tmp/calls" ]] || fail "autoclear tidak boleh memanggil postsuper/postqueue"
grep -q $'\t'"$(id 201)"$'\tgagal\t' "$tmp/q/out/hold-results.tsv" || fail "autoclear tidak valid harus dicatat gagal"
[[ $(stat -c %a "$clr") == 644 ]] || fail "autosuspend-clear.tsv harus 644"
# FIFO yang menggantikan berkas permintaan tidak boleh menggantung pekerja
if command -v timeout >/dev/null; then
  rm -f "$tmp/q/req/"*; : > "$tmp/calls"
  mkfifo "$tmp/q/req/$(id 80).req"
  timeout 20 bash "$here/config/dms/holdq-worker.sh" >/dev/null 2>&1 || fail "pekerja menggantung atau gagal pada FIFO"
fi
echo "OK: holdq-worker"
