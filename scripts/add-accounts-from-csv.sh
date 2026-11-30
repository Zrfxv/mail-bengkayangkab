#!/usr/bin/env bash
# Membuat atau memperbarui akun docker-mailserver dari CSV.
# Format: email,old_password,new_password,quota_mb  (baris pertama header)
# Pemakaian: scripts/add-accounts-from-csv.sh [--dry-run] [file.csv]
# Catatan: password tidak boleh mengandung koma (baris dengan kolom berlebih ditolak).
#
# Password TIDAK dikirim sebagai argumen proses. Hash SHA512-CRYPT dibuat di host oleh
# "openssl passwd -6 -stdin" (password lewat stdin), lalu ditulis ke
# config/dms/postfix-accounts.cf dengan format yang sama seperti "setup email add".
# DMS mendeteksi perubahan berkas itu dan membuat kotak surel secara otomatis.
# Kuota ditulis ke config/dms/dovecot-quotas.cf sebagai "email:<n>M", format yang sama dengan
# "setup quota set" dan panel admin, tanpa memanggil docker.
# Lokasi berkas dapat diganti lewat DMS_ACCOUNTS_FILE dan DMS_QUOTAS_FILE (dipakai untuk pengujian).
# quota_mb kosong memakai DEFAULT_QUOTA_MB dari .env (bawaan 50).
# Kotak surel yang dimigrasi dan lebih besar dari kuota akan kena batas kuota saat imapsync, jadi isi quota_mb lebih besar.
set -euo pipefail
umask 077
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

dry=0
csv="$ROOT_DIR/migration/accounts.csv"
for a in "$@"; do
  case "$a" in
    --dry-run) dry=1 ;;
    *) csv="$a" ;;
  esac
done
[[ -f "$csv" ]] || { echo "CSV tidak ditemukan: $csv" >&2; exit 1; }
accounts_file=${DMS_ACCOUNTS_FILE:-$ROOT_DIR/config/dms/postfix-accounts.cf}
quotas_file=${DMS_QUOTAS_FILE:-$(dirname "$accounts_file")/dovecot-quotas.cf}
default_quota=${DEFAULT_QUOTA_MB:-}
if [[ -z "$default_quota" && -f "$ROOT_DIR/.env" ]]; then
  default_quota=$(sed -n 's/^DEFAULT_QUOTA_MB=//p' "$ROOT_DIR/.env" | tail -n1 | tr -d "\"'\r ")
fi
default_quota=${default_quota:-50}
[[ "$default_quota" =~ ^[0-9]+$ ]] || { echo "DEFAULT_QUOTA_MB tidak valid: $default_quota" >&2; exit 1; }

if (( ! dry )); then
  command -v openssl >/dev/null || { echo "openssl diperlukan untuk membuat hash password." >&2; exit 1; }
  mkdir -p "$(dirname "$accounts_file")"
  touch "$accounts_file" "$quotas_file"
fi

# Panel admin memegang kunci flock data/admin/.dms.lock saat menulis berkas yang sama. Skrip ini memakai kunci itu
# juga (hanya bila berkasnya SUDAH ada: dibuat root, berkas baru tidak bisa dibuka panel UID 10001), agar penulisan
# bersamaan tidak saling menimpa. Lokasi dapat diganti lewat DMS_LOCK_FILE (uji).
lock_file=${DMS_LOCK_FILE:-$ROOT_DIR/data/admin/.dms.lock}
with_lock() { # with_lock fungsi args...
  if [[ -f "$lock_file" ]] && command -v flock >/dev/null 2>&1; then
    local rc=0
    exec 9<>"$lock_file"
    flock -w 60 9 || { exec 9>&-; echo "Gagal mendapat kunci $lock_file (60 detik)." >&2; return 1; }
    "$@" || rc=$?
    exec 9>&-
    return "$rc"
  fi
  "$@"
}

# Ganti atau tambah satu baris akun secara atomik (berkas sementara di folder yang sama)
write_account() { # write_account email hash
  local tmp
  tmp=$(mktemp "${accounts_file}.XXXXXX")
  awk -F'|' -v e="$1" '$1 != e' "$accounts_file" > "$tmp"
  printf '%s|%s\n' "$1" "$2" >> "$tmp"
  chmod 644 "$tmp"   # DMS membaca berkas ini, isinya hanya hash
  mv -f "$tmp" "$accounts_file"
}

# Ganti atau tambah satu baris kuota secara atomik, format email:<n>M (huruf kecil)
write_quota() { # write_quota email mb
  local tmp
  tmp=$(mktemp "${quotas_file}.XXXXXX")
  awk -F: -v e="${1,,}" 'tolower($1) != e' "$quotas_file" > "$tmp"
  printf '%s:%sM\n' "${1,,}" "$2" >> "$tmp"
  chmod 644 "$tmp"
  mv -f "$tmp" "$quotas_file"
}

ok=0; fail=0; n=0
while IFS=, read -r email _old new quota _rest || [[ -n "${email:-}" ]]; do
  n=$((n+1))
  email=${email//$'\r'/}; quota=${quota//$'\r'/}; new=${new//$'\r'/}
  (( n == 1 )) && continue
  [[ -z "$email" || "$email" == \#* ]] && continue
  if [[ -n "${_rest:-}" ]]; then
    echo "Baris $n dilewati (kolom lebih dari empat, password mengandung koma?): $email" >&2
    fail=$((fail+1)); continue
  fi
  if [[ ! "$email" =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+$ ]] || [[ -z "$new" ]]; then
    echo "Baris $n dilewati (email atau password baru tidak valid): $email" >&2
    fail=$((fail+1)); continue
  fi
  if (( ${#new} < 10 )); then
    echo "Baris $n dilewati (password baru kurang dari 10 karakter): $email" >&2
    fail=$((fail+1)); continue
  fi
  quota=${quota:-$default_quota}
  if [[ ! "$quota" =~ ^[0-9]+$ ]]; then
    echo "Baris $n: quota_mb tidak valid ($quota)" >&2; fail=$((fail+1)); continue
  fi
  if (( dry )); then
    echo "[dry-run] tambah/perbarui $email kuota ${quota}M"
    ok=$((ok+1)); continue
  fi
  hash=$(printf '%s' "$new" | openssl passwd -6 -stdin)
  if [[ ! "$hash" =~ ^\$6\$ ]]; then
    echo "Baris $n: gagal membuat hash untuk $email" >&2; fail=$((fail+1)); continue
  fi
  if grep -q -F -- "${email}|" "$accounts_file"; then
    log "Sudah ada, perbarui password: $email"
  else
    log "Menambah $email"
  fi
  with_lock write_account "$email" "{SHA512-CRYPT}$hash" || { fail=$((fail+1)); continue; }
  with_lock write_quota "$email" "$quota" || { fail=$((fail+1)); continue; }
  ok=$((ok+1))
done < "$csv"
echo "Selesai. Berhasil: $ok, gagal: $fail"
(( fail == 0 ))
