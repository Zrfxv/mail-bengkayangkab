#!/usr/bin/env bash
# Menguji penulisan kuota oleh scripts/add-accounts-from-csv.sh ke berkas sementara (tanpa docker).
# Pemakaian: bash scripts/tests/test-add-accounts-quota.sh
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
export DMS_ACCOUNTS_FILE="$tmp/postfix-accounts.cf" DMS_QUOTAS_FILE="$tmp/dovecot-quotas.cf"
# openssl palsu agar uji tidak bergantung pada host (hanya mencetak hash berformat $6$)
mkdir -p "$tmp/bin"
printf '#!/bin/sh\ncat >/dev/null\necho '"'"'$6$garam$hashpalsu'"'"'\n' > "$tmp/bin/openssl"
chmod +x "$tmp/bin/openssl"
export PATH="$tmp/bin:$PATH"
fail() { echo "GAGAL: $*" >&2; exit 1; }

cat > "$tmp/a.csv" <<'C'
email,old_password,new_password,quota_mb
Budi@Contoh.go.id,x,passwordbaru123,2048
siti@contoh.go.id,x,passwordbaru456,
bad@contoh.go.id,x,pendek,100
C
# Kuota bawaan 512 dari lingkungan untuk kolom kosong; baris ketiga ditolak (password pendek)
DEFAULT_QUOTA_MB=512 bash "$here/scripts/add-accounts-from-csv.sh" "$tmp/a.csv" >/dev/null 2>&1 && fail "baris tidak valid harus membuat exit non-nol"
grep -qx 'budi@contoh.go.id:2048M' "$DMS_QUOTAS_FILE" || fail "kuota budi"
grep -qx 'siti@contoh.go.id:512M' "$DMS_QUOTAS_FILE" || fail "kuota bawaan siti"
grep -q 'bad@' "$DMS_QUOTAS_FILE" && fail "akun ditolak tidak boleh punya kuota"
grep -q '^Budi@Contoh.go.id|{SHA512-CRYPT}\$6\$' "$DMS_ACCOUNTS_FILE" || fail "akun budi"

# Tanpa DEFAULT_QUOTA_MB (dan tanpa .env) kuota bawaan 50
printf 'email,old_password,new_password,quota_mb\nbaru@contoh.go.id,x,passwordbaru000,\n' > "$tmp/c.csv"
mkdir -p "$tmp/d"
env -u DEFAULT_QUOTA_MB DMS_ACCOUNTS_FILE="$tmp/d/a.cf" DMS_QUOTAS_FILE="$tmp/d/q.cf" bash "$here/scripts/add-accounts-from-csv.sh" "$tmp/c.csv" >/dev/null 2>&1 || true
if [[ ! -f "$here/.env" ]]; then grep -qx 'baru@contoh.go.id:50M' "$tmp/d/q.cf" || fail "kuota bawaan harus 50"; fi

# Menjalankan ulang mengganti baris, tidak menggandakan
printf 'email,old_password,new_password,quota_mb\nbudi@contoh.go.id,x,passwordbaru789,4096\n' > "$tmp/b.csv"
bash "$here/scripts/add-accounts-from-csv.sh" "$tmp/b.csv" >/dev/null 2>&1
[[ $(grep -c '^budi@contoh.go.id:' "$DMS_QUOTAS_FILE") == 1 ]] || fail "baris kuota ganda"
grep -qx 'budi@contoh.go.id:4096M' "$DMS_QUOTAS_FILE" || fail "kuota tidak diperbarui"
grep -qx 'siti@contoh.go.id:512M' "$DMS_QUOTAS_FILE" || fail "kuota siti hilang"
[[ $(stat -c %a "$DMS_QUOTAS_FILE") == 644 ]] || fail "izin berkas kuota"
# Format harus cocok dengan pembaca DMS: dua kolom dipisah titik dua
[[ $(awk -F: 'NF != 2' "$DMS_QUOTAS_FILE" | wc -l) == 0 ]] || fail "format bukan email:<n>M"

# Kunci bersama panel (flock): skrip menunggu bila kunci dipegang
if command -v flock >/dev/null 2>&1; then
  : >"$tmp/dms.lock"
  ( flock 8; sleep 2 ) 8>>"$tmp/dms.lock" &
  sleep 0.3
  t0=$(date +%s)
  DMS_LOCK_FILE="$tmp/dms.lock" bash "$here/scripts/add-accounts-from-csv.sh" "$tmp/b.csv" >/dev/null 2>&1
  (( $(date +%s) - t0 >= 1 )) || fail "skrip tidak menunggu kunci panel"
  wait
fi
echo "OK"
