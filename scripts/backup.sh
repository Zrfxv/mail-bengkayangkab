#!/usr/bin/env bash
# Backup tanpa menghentikan layanan: data surel, state, konfigurasi, .env, DKIM, DB Roundcube.
# Pemakaian: scripts/backup.sh   (hasil: backups/mail-AAAAMMDD-JJMMSS.tar.gz)
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cd "$ROOT_DIR"
load_env
keep=${BACKUP_RETENTION_DAYS:-14}
mkdir -p backups
out="backups/mail-$(date +%Y%m%d-%H%M%S).tar.gz"

# tar keluar dengan kode 1 jika ada file berubah saat dibaca. Itu wajar untuk backup tanpa henti.
set +e
tar --warning=no-file-changed -czf "$out" \
  .env config data/mail-data data/mail-state data/roundcube data/caddy
rc=$?
set -e
if (( rc > 1 )); then echo "Backup gagal (tar rc=$rc)" >&2; rm -f "$out"; exit "$rc"; fi
chmod 600 "$out"
log "Backup selesai: $out ($(du -h "$out" | cut -f1))"

find backups -name 'mail-*.tar.gz' -mtime +"$keep" -print -delete
