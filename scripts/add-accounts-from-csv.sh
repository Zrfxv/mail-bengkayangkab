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
# Lokasi berkas dapat diganti lewat DMS_ACCOUNTS_FILE (dipakai untuk pengujian).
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
cmd_docker=${DOCKER_BIN:-docker}

if (( ! dry )); then
  command -v openssl >/dev/null || { echo "openssl diperlukan untuk membuat hash password." >&2; exit 1; }
  mkdir -p "$(dirname "$accounts_file")"
  touch "$accounts_file"
fi

# Ganti atau tambah satu baris akun secara atomik (berkas sementara di folder yang sama)
write_account() { # write_account email hash
  local tmp
  tmp=$(mktemp "${accounts_file}.XXXXXX")
  awk -F'|' -v e="$1" '$1 != e' "$accounts_file" > "$tmp"
  printf '%s|%s\n' "$1" "$2" >> "$tmp"
  chmod 644 "$tmp"   # DMS membaca berkas ini, isinya hanya hash
  mv -f "$tmp" "$accounts_file"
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
  quota=${quota:-1024}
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
  write_account "$email" "{SHA512-CRYPT}$hash"
  # Argumen berikut bukan rahasia
  "$cmd_docker" exec mailserver setup quota set "$email" "${quota}M" >/dev/null
  ok=$((ok+1))
done < "$csv"
echo "Selesai. Berhasil: $ok, gagal: $fail"
(( fail == 0 ))
