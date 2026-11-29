#!/usr/bin/env bash
# Pemeriksaan cepat kesehatan stack. Kode keluar 1 jika ada masalah.
set -uo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
load_env || exit 1
bad=0
chk() { if eval "$2" >/dev/null 2>&1; then echo "OK    $1"; else echo "GAGAL $1"; bad=1; fi; }

for c in mailserver roundcube caddy; do
  chk "kontainer $c berjalan" "[[ \$(docker inspect -f '{{.State.Running}}' $c) == true ]]"
done
for p in 25 465 587 993 443; do
  chk "port $p terbuka" "timeout 3 bash -c '</dev/tcp/127.0.0.1/$p'"
done
chk "webmail merespons" "curl -ksf -o /dev/null --resolve ${MAIL_HOSTNAME}:443:127.0.0.1 https://${MAIL_HOSTNAME}/"
chk "disk data < 85%" "[[ \$(df --output=pcent '$ROOT_DIR' | tail -1 | tr -dc 0-9) -lt 85 ]]"
chk "swap aktif" "[[ \$(awk '/SwapTotal/ {print \$2}' /proc/meminfo) -gt 0 ]]"
if [[ -f "$ROOT_DIR/data/certs/fullchain.pem" ]]; then
  chk "sertifikat berlaku > 14 hari" "openssl x509 -checkend 1209600 -noout -in '$ROOT_DIR/data/certs/fullchain.pem'"
fi
exit $bad
