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
# TLS 1.1 harus ditolak server. Lulus hanya bila server membalas alert/penolakan protokol.
# Bila openssl lokal sendiri menolak TLS 1.1 (tanpa menghubungi server), hasilnya GAGAL, bukan lulus.
tls_old_rejected() {
  local out
  out=$(openssl s_client -connect 127.0.0.1:993 -servername "$MAIL_HOSTNAME" -tls1_1 -cipher 'DEFAULT:@SECLEVEL=0' </dev/null 2>&1) || true
  grep -q 'BEGIN CERTIFICATE' <<<"$out" && return 1
  grep -qiE 'alert protocol version|alert handshake failure|wrong version number|handshake failure' <<<"$out"
}
tls12_ok() { openssl s_client -connect 127.0.0.1:993 -servername "$MAIL_HOSTNAME" -tls1_2 </dev/null 2>&1 | grep -q 'BEGIN CERTIFICATE'; }
ADMIN_HOST=${ADMIN_HOSTNAME:-admin-mail.${DOMAIN}}
# Panel harus menjawab (200 pada /healthz, 403 bila ADMIN_ALLOW membatasi, 401 bila basic auth ADMIN_BASIC_HASH aktif)
admin_panel() { [[ $(curl -ks -o /dev/null -w '%{http_code}' --max-time 10 --resolve "${ADMIN_HOST}:443:127.0.0.1" "https://${ADMIN_HOST}/healthz") =~ ^(200|401|403)$ ]]; }
admin_noindex() { curl -ksI --max-time 10 --resolve "${ADMIN_HOST}:443:127.0.0.1" "https://${ADMIN_HOST}/" | grep -qi '^x-robots-tag:.*noindex'; }
disk_ok() { [[ $(df --output=pcent "$ROOT_DIR" | tail -1 | tr -dc 0-9) -lt 85 ]]; }
swap_on() { [[ $(awk '/SwapTotal/ {print $2}' /proc/meminfo) -gt 0 ]]; }
env_perm() { [[ $(stat -c %a "$ROOT_DIR/.env") =~ ^(600|400)$ ]]; }
cert_ok() { openssl x509 -checkend 1209600 -noout -in "$ROOT_DIR/data/certs/fullchain.pem"; }

for c in mailserver roundcube caddy admin-panel; do
  chk "kontainer $c berjalan" running "$c"
  chk "kontainer $c sehat" healthy "$c"
done
for p in 25 465 587 993 443; do chk "port $p terbuka" port_open "$p"; done
for p in 143 110 995 4190; do chk "port $p tidak terbuka dari host" port_closed "$p"; done
chk "webmail merespons" webmail
chk "panel admin merespons (host ${ADMIN_HOST})" admin_panel
chk "panel admin mengirim X-Robots-Tag noindex" admin_noindex
chk "HSTS aktif" hsts
chk "header Server tidak bocor" no_server_header
chk "/installer/ diblokir (404)" installer_blocked
chk "TLS 1.2 diterima di 993" tls12_ok
chk "TLS 1.1 ditolak di 993 (server membalas penolakan)" tls_old_rejected
chk "laporan pemakaian panel segar dan lengkap (scripts/check-usage-report.sh)" "$ROOT_DIR/scripts/check-usage-report.sh" --quiet
chk "izin .env 600" env_perm
chk "disk data < 85%" disk_ok
chk "swap aktif" swap_on
if [[ -f "$ROOT_DIR/data/certs/fullchain.pem" ]]; then
  chk "sertifikat berlaku > 14 hari" cert_ok
fi
exit "$bad"
