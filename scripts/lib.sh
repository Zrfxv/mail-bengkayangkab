#!/usr/bin/env bash
# Fungsi bersama. Di-source oleh skrip lain.
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export ROOT_DIR

load_env() {
  if [[ ! -f "$ROOT_DIR/.env" ]]; then
    echo "File .env tidak ditemukan. Jalankan scripts/setup.sh dahulu." >&2
    return 1
  fi
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/.env"
  set +a
}

log() { printf '[%s] %s\n' "$(date '+%F %T')" "$*"; }
