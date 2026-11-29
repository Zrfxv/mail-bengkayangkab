#!/usr/bin/env bash
# Membuat akun docker-mailserver dari CSV.
# Format: email,old_password,new_password,quota_mb  (baris pertama header)
# Pemakaian: scripts/add-accounts-from-csv.sh [--dry-run] [file.csv]
# Catatan: password tidak boleh mengandung koma (baris dengan kolom berlebih ditolak).
# Batasan: password baru diteruskan sebagai argumen "docker exec", sehingga
# terlihat di daftar proses host (ps) selama sepersekian detik. Jalankan hanya
# di server yang tidak dipakai pengguna lain.
set -euo pipefail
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
  quota=${quota:-1024}
  if [[ ! "$quota" =~ ^[0-9]+$ ]]; then
    echo "Baris $n: quota_mb tidak valid ($quota)" >&2; fail=$((fail+1)); continue
  fi
  if (( dry )); then
    echo "[dry-run] tambah $email kuota ${quota}M"
    ok=$((ok+1)); continue
  fi
  if docker exec mailserver setup email list 2>/dev/null | grep -q "^\* ${email} "; then
    log "Sudah ada, perbarui password: $email"
    docker exec mailserver setup email update "$email" "$new" >/dev/null
  else
    log "Menambah $email"
    docker exec mailserver setup email add "$email" "$new" >/dev/null
  fi
  docker exec mailserver setup quota set "$email" "${quota}M" >/dev/null
  ok=$((ok+1))
done < "$csv"
echo "Selesai. Berhasil: $ok, gagal: $fail"
(( fail == 0 ))
