#!/usr/bin/env bash
# Pemeriksaan cepat kesehatan dan keamanan dasar stack. Kode keluar 1 jika ada masalah.
# shellcheck disable=SC2329
set -uo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
load_env || exit 1
bad=0
# Fungsi di bawah dipanggil secara tidak langsung lewat chk()
# chk "deskripsi" perintah args...  (perintah dijalankan langsung, tanpa eval)
chk() {
  local desc=$1; shift
  if "$@" >/dev/null 2>&1; then echo "OK    $desc"; else echo "GAGAL $desc"; bad=1; fi
}
running()  { [[ $(docker inspect -f '{{.State.Running}}' "$1") == true ]]; }
healthy()  { [[ $(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}healthy{{end}}' "$1") == healthy ]]; }
port_open() { timeout 3 bash -c "exec 3<>/dev/tcp/127.0.0.1/$1"; }
port_closed() { ! port_open "$1"; }
webmail() { curl -ksf -o /dev/null --max-time 10 --resolve "${MAIL_HOSTNAME}:443:127.0.0.1" "https://${MAIL_HOSTNAME}/"; }
hsts() { curl -ksI --max-time 10 --resolve "${MAIL_HOSTNAME}:443:127.0.0.1" "https://${MAIL_HOSTNAME}/" | grep -qi '^strict-transport-security:'; }
no_server_header() { ! curl -ksI --max-time 10 --resolve "${MAIL_HOSTNAME}:443:127.0.0.1" "https://${MAIL_HOSTNAME}/" | grep -qi '^server:'; }
installer_blocked() { [[ $(curl -ks -o /dev/null -w '%{http_code}' --max-time 10 --resolve "${MAIL_HOSTNAME}:443:127.0.0.1" "https://${MAIL_HOSTNAME}/installer/") == 404 ]]; }
tls_old_rejected() { ! openssl s_client -connect 127.0.0.1:993 -servername "$MAIL_HOSTNAME" -tls1_1 </dev/null 2>&1 | grep -q 'BEGIN CERTIFICATE'; }
disk_ok() { [[ $(df --output=pcent "$ROOT_DIR" | tail -1 | tr -dc 0-9) -lt 85 ]]; }
swap_on() { [[ $(awk '/SwapTotal/ {print $2}' /proc/meminfo) -gt 0 ]]; }
env_perm() { [[ $(stat -c %a "$ROOT_DIR/.env") =~ ^(600|400)$ ]]; }
cert_ok() { openssl x509 -checkend 1209600 -noout -in "$ROOT_DIR/data/certs/fullchain.pem"; }

for c in mailserver roundcube caddy; do
  chk "kontainer $c berjalan" running "$c"
  chk "kontainer $c sehat" healthy "$c"
done
for p in 25 465 587 993 443; do chk "port $p terbuka" port_open "$p"; done
for p in 143 110 995 4190; do chk "port $p tidak terbuka dari host" port_closed "$p"; done
chk "webmail merespons" webmail
chk "HSTS aktif" hsts
chk "header Server tidak bocor" no_server_header
chk "/installer/ diblokir (404)" installer_blocked
chk "TLS 1.1 ditolak di 993" tls_old_rejected
chk "izin .env 600" env_perm
chk "disk data < 85%" disk_ok
chk "swap aktif" swap_on
if [[ -f "$ROOT_DIR/data/certs/fullchain.pem" ]]; then
  chk "sertifikat berlaku > 14 hari" cert_ok
fi
exit "$bad"
