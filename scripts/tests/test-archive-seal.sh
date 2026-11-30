#!/usr/bin/env bash
# Menguji scripts/archive-seal.sh dengan age dan gpg palsu.
# Pemakaian: bash scripts/tests/test-archive-seal.sh
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fail() { echo "GAGAL: $*" >&2; exit 1; }
mkdir -p "$tmp/repo/scripts" "$tmp/repo/data/archive" "$tmp/bin"
cp "$here/scripts/archive-seal.sh" "$here/scripts/lib.sh" "$tmp/repo/scripts/"
printf '#!/bin/sh\nprintf "FAKE-AGE\\n"; cat\n' >"$tmp/bin/age"
printf '#!/bin/sh\ncat >/dev/null; exit 1\n' >"$tmp/bin/age-rusak"
printf '#!/bin/sh\nprintf "FAKE-GPG\\n"; cat\n' >"$tmp/bin/gpg"
chmod +x "$tmp/bin/"*
A="$tmp/repo/data/archive"
D=bengkayangkab.go.id
run() { (cd "$tmp/repo" && bash scripts/archive-seal.sh) ; }
new() { rm -f "$A"/*; echo isi >"$A/${D}__budi__20260101-000000.tar.gz"; echo isi2 >"$A/${D}__siti__20260101-000001.tar.gz"; echo x >"$A/catatan.tar.gz"; }

# Tanpa penerima: ditolak, berkas polos utuh
new
printf 'DOMAIN=%s\n' "$D" >"$tmp/repo/.env"; chmod 600 "$tmp/repo/.env"
run >/dev/null 2>&1 && fail "tanpa penerima harus ditolak"
[[ -f "$A/${D}__budi__20260101-000000.tar.gz" ]] || fail "berkas polos harus utuh"

# age: terenkripsi, polos dihapus, mode 0600, berkas bernama bebas dibiarkan
printf 'BACKUP_AGE_RECIPIENT=age1qqqq\n' >>"$tmp/repo/.env"
AGE_BIN="$tmp/bin/age" run >/dev/null 2>&1 || fail "age gagal"
for u in budi siti; do
  f=$(ls "$A"/${D}__${u}__*.tar.gz.age)
  [[ "$(head -1 "$f")" == FAKE-AGE ]] || fail "isi tidak melewati age"
  [[ $(stat -c %a "$f") == 600 ]] || fail "harus 0600"
done
ls "$A"/*.tar.gz 2>/dev/null | grep -v catatan && fail "berkas polos harus dihapus"
[[ -f "$A/catatan.tar.gz" ]] || fail "berkas dengan nama di luar pola tidak boleh disentuh"
ls "$A" | grep -q partial && fail "tidak boleh ada .partial"

# enkripsi gagal: berkas polos dipertahankan
new
AGE_BIN="$tmp/bin/age-rusak" run >/dev/null 2>&1 && fail "enkripsi gagal harus keluar dengan galat"
[[ -f "$A/${D}__budi__20260101-000000.tar.gz" ]] || fail "polos tidak boleh dihapus bila enkripsi gagal"
ls "$A" | grep -q 'partial\|\.age' && fail "tidak boleh ada sisa hasil gagal"

# age tidak ada
AGE_BIN="$tmp/bin/tidak-ada" run >/dev/null 2>&1 && fail "age tidak ada harus ditolak"

# gpg
new
sed -i '/BACKUP_AGE_RECIPIENT/d' "$tmp/repo/.env"; echo 'BACKUP_GPG_RECIPIENT=ID_KUNCI' >>"$tmp/repo/.env"
GPG_BIN="$tmp/bin/gpg" run >/dev/null 2>&1 || fail "gpg gagal"
[[ "$(head -1 "$(ls "$A"/${D}__budi__*.gpg)")" == FAKE-GPG ]] || fail "isi tidak melewati gpg"
echo "OK"
