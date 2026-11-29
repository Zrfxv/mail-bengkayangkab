#!/usr/bin/env bash
# Pulihkan dari arsip backup. Pemakaian: scripts/restore.sh backups/mail-XXXX.tar.gz
# Menimpa data saat ini. Stack dihentikan lalu dijalankan kembali.
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cd "$ROOT_DIR"
file=${1:-}
[[ -f "$file" ]] || { echo "Pemakaian: $0 backups/mail-XXXX.tar.gz" >&2; exit 1; }
tar -tzf "$file" >/dev/null || { echo "Arsip rusak." >&2; exit 1; }

if [[ "${FORCE:-0}" != "1" ]]; then
  read -r -p "Ini akan menimpa data dan config saat ini. Ketik YA untuk lanjut: " yn
  [[ "$yn" == "YA" ]] || { echo "Dibatalkan."; exit 1; }
fi
docker compose down 2>/dev/null || true
tar -xzf "$file" -C "$ROOT_DIR"
mkdir -p data/certs
chown -R 33:33 data/roundcube/db 2>/dev/null || true
docker compose up -d
log "Pemulihan selesai. Jalankan scripts/sync-certs.sh jika sertifikat belum ada, lalu scripts/healthcheck.sh."
