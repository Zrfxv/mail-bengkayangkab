#!/usr/bin/env bash
# Fungsi bersama. Di-source oleh skrip lain.
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export ROOT_DIR

# Memuat .env tanpa mengeksekusinya sebagai kode shell (hanya baris KEY=VALUE).
# Tanda kutip pembungkus dibuang, sama seperti docker compose.
load_env() {
  local f="$ROOT_DIR/.env" line key val mode
  if [[ ! -f "$f" ]]; then
    echo "File .env tidak ditemukan. Jalankan scripts/setup.sh dahulu." >&2
    return 1
  fi
  mode=$(stat -c %a "$f" 2>/dev/null || echo 600)
  if [[ "$mode" != "600" && "$mode" != "400" ]]; then
    echo "PERINGATAN: izin .env adalah $mode, seharusnya 600. Perbaiki: chmod 600 .env" >&2
  fi
  while IFS= read -r line || [[ -n "$line" ]]; do
    line=${line%$'\r'}
    [[ "$line" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]] || continue
    key=${line%%=*}
    val=${line#*=}
    if [[ "$val" =~ ^\"(.*)\"$ || "$val" =~ ^\'(.*)\'$ ]]; then val=${BASH_REMATCH[1]}; fi
    export "$key=$val"
  done < "$f"
}

log() { printf '[%s] %s\n' "$(date '+%F %T')" "$*"; }
