#!/usr/bin/env bash
# Menyalin sertifikat hasil Caddy ke data/certs agar dipakai docker-mailserver.
# Jalankan lewat cron mingguan (lihat docs/DNS-DAN-KEAMANAN.md).
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
load_env
base="$ROOT_DIR/data/caddy/caddy/certificates"
crt=$(find "$base" -type f -name "${MAIL_HOSTNAME}.crt" 2>/dev/null | head -1 || true)
[[ -n "$crt" ]] || { echo "Sertifikat untuk ${MAIL_HOSTNAME} belum ada." >&2; exit 1; }
key="${crt%.crt}.key"
mkdir -p "$ROOT_DIR/data/certs"
changed=0
if ! cmp -s "$crt" "$ROOT_DIR/data/certs/fullchain.pem"; then
  cp "$crt" "$ROOT_DIR/data/certs/fullchain.pem"; changed=1
fi
if ! cmp -s "$key" "$ROOT_DIR/data/certs/privkey.pem"; then
  install -m 600 "$key" "$ROOT_DIR/data/certs/privkey.pem"; changed=1
fi
if (( changed )); then
  log "Sertifikat diperbarui."
  if [[ "$(docker inspect -f '{{.State.Running}}' mailserver 2>/dev/null || true)" == "true" ]]; then
    docker exec mailserver supervisorctl restart postfix dovecot >/dev/null 2>&1 || true
  fi
else
  log "Sertifikat tidak berubah."
fi
