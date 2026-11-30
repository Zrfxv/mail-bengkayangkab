#!/usr/bin/env bash
# Menguji config/dms/account-status.sh dengan berkas pembatasan palsu (tidak menyentuh Postfix).
# Pemakaian: bash scripts/tests/test-account-status.sh
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fail() { echo "GAGAL: $*" >&2; exit 1; }
mkdir -p "$tmp/out"
export STATUS_SEND_ACCESS="$tmp/send.cf" STATUS_RECV_ACCESS="$tmp/recv.cf" STATUS_OUT="$tmp/out" STATUS_SIG="$tmp/sig"
OUTF="$tmp/out/account-status.tsv"
run() { STATUS_NOW=$1 bash "$here/config/dms/account-status.sh"; }

printf '%s\n' \
  '# komentar' \
  'susp@x.go.id	550 5.7.1 Pengiriman surel dari akun ini ditangguhkan oleh administrator' \
  'Held@X.go.id	HOLD Ditahan menunggu pemeriksaan administrator' \
  'auto@x.go.id	HOLD Ditahan menunggu pemeriksaan administrator' \
  'bad;rm@x.go.id	550 x' \
  'lolos@x.go.id	OK' > "$tmp/send.cf"
printf '%s\n' 'recv@x.go.id	450 4.7.1 Kotak surel penerima ditangguhkan sementara, coba kirim lagi nanti' \
  'susp@x.go.id	450 4.7.1 x' > "$tmp/recv.cf"
printf '#generated\t100\n100\tauto@x.go.id\thold\t1\t2\t3\tjam\n100\tsusp@x.go.id\thold\t1\t2\t3\tjam\n' > "$tmp/out/autosuspend-events.tsv"

run 1000
[[ "$(head -n1 "$OUTF")" == $'#generated\t1000' ]] || fail "header"
grep -qx $'auto@x.go.id\thold\tallow\t1' "$OUTF" || fail "auto hold"
grep -qx $'held@x.go.id\thold\tallow\t0' "$OUTF" || fail "held (huruf kecil, manual)"
grep -qx $'recv@x.go.id\tallow\tsuspend\t0' "$OUTF" || fail "recv"
# susp: tabel kirim suspend, kejadian terakhir hold -> bukan otomatis
grep -qx $'susp@x.go.id\tsuspend\tsuspend\t0' "$OUTF" || fail "susp"
grep -q 'bad;rm' "$OUTF" && fail "alamat tidak valid lolos"
grep -q 'lolos' "$OUTF" && fail "OK tidak boleh tercatat"
[[ "$(grep -vc '^#' "$OUTF")" == 4 ]] || fail "jumlah baris"

# Tanpa perubahan dan < 30 detik: tidak ditulis ulang
run 1010; [[ "$(head -n1 "$OUTF")" == $'#generated\t1000' ]] || fail "tidak boleh ditulis ulang"
# Detak jantung setelah 30 detik
run 1031; [[ "$(head -n1 "$OUTF")" == $'#generated\t1031' ]] || fail "detak jantung"
# Perubahan berkas langsung ditulis ulang (pemulihan akun)
sleep 1.1; grep -v '^susp@' "$tmp/send.cf" > "$tmp/send2.cf"; mv "$tmp/send2.cf" "$tmp/send.cf"
run 1032
grep -qx $'susp@x.go.id\tallow\tsuspend\t0' "$OUTF" || fail "pemulihan kirim"
[[ "$(head -n1 "$OUTF")" == $'#generated\t1032' ]] || fail "perubahan harus segera ditulis"
# Semua dipulihkan: hanya header
sleep 1.1; : > "$tmp/send.cf"; : > "$tmp/recv.cf"; rm -f "$tmp/out/autosuspend-events.tsv"
run 1033
[[ "$(wc -l < "$OUTF")" == 1 ]] || fail "harus hanya header"
# Tidak ada berkas sementara tersisa
ls -A "$tmp/out" | grep -q '^\.account-status' && fail "sisa berkas sementara"
echo "OK: test-account-status"
