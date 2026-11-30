#!/usr/bin/env bash
# Menyalin sertifikat hasil Caddy ke data/certs agar dipakai docker-mailserver.
# Sejak 1.0 sinkronisasi berjalan otomatis di dalam kontainer mailserver (config/dms/cert-sync.sh, tiap 10 menit),
# jadi cron tidak diperlukan. Skrip ini tetap dipakai setup.sh untuk sertifikat pertama dan untuk sinkronisasi manual.
set -euo pipefail
umask 077
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
load_env
base="$ROOT_DIR/data/caddy/caddy/certificates"
# Utamakan sertifikat ACME (Let's Encrypt); sertifikat "local" hanya untuk mode internal
crt=$(find "$base" -type f -path "*/acme-*/*" -name "${MAIL_HOSTNAME}.crt" 2>/dev/null | sort | head -1 || true)
if [[ -z "$crt" ]]; then
  if [[ "${CADDY_TLS:-internal}" != "internal" ]]; then
    echo "Sertifikat Let's Encrypt untuk ${MAIL_HOSTNAME} belum ada (CADDY_TLS bukan internal); sertifikat self-signed tidak disalin." >&2
    exit 1
  fi
  crt=$(find "$base" -type f -name "${MAIL_HOSTNAME}.crt" 2>/dev/null | sort | head -1 || true)
fi
[[ -n "$crt" ]] || { echo "Sertifikat untuk ${MAIL_HOSTNAME} belum ada." >&2; exit 1; }
key="${crt%.crt}.key"
mkdir -p "$ROOT_DIR/data/certs"
changed=0
# Salin lewat berkas sementara lalu rename agar Postfix/Dovecot tidak pernah membaca berkas setengah jadi
put() { # put sumber nama mode
  local tmp="$ROOT_DIR/data/certs/.$2.tmp.$$"
  install -m "$3" "$1" "$tmp" && mv -f "$tmp" "$ROOT_DIR/data/certs/$2" || { rm -f "$tmp"; return 1; }
}
if ! cmp -s "$crt" "$ROOT_DIR/data/certs/fullchain.pem"; then
  put "$crt" fullchain.pem 644; changed=1
fi
if ! cmp -s "$key" "$ROOT_DIR/data/certs/privkey.pem"; then
  put "$key" privkey.pem 600; changed=1
fi
if (( changed )); then
  log "Sertifikat diperbarui."
  if [[ "$(docker inspect -f '{{.State.Running}}' mailserver 2>/dev/null || true)" == "true" ]]; then
    docker exec mailserver supervisorctl restart postfix dovecot >/dev/null 2>&1 || true
  fi
else
  log "Sertifikat tidak berubah."
fi
