#!/usr/bin/env bash
# Setup awal stack email. Aman dijalankan ulang.
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cd "$ROOT_DIR"

die() { echo "ERROR: $*" >&2; exit 1; }

# Tunggu kontainer berstatus healthy (maks $2 detik, bawaan 180)
wait_healthy() {
  local name=$1 max=${2:-180} waited=0 st
  while (( waited < max )); do
    st=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$name" 2>/dev/null || echo none)
    [[ "$st" == "healthy" ]] && return 0
    sleep 5; waited=$((waited+5))
  done
  die "Kontainer $name belum healthy setelah ${max} detik. Lihat: docker compose logs $name"
}

command -v docker >/dev/null || die "Docker belum terpasang."
docker compose version >/dev/null 2>&1 || die "Plugin docker compose belum terpasang."

# Peringatan sumber daya
mem_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
swap_mb=$(awk '/SwapTotal/ {print int($2/1024)}' /proc/meminfo)
log "RAM ${mem_mb} MB, swap ${swap_mb} MB"
if (( swap_mb < 1024 )); then
  echo "PERINGATAN: swap kurang dari 1 GB. Disarankan 2 GB (lihat docs/KELAYAKAN-2GB.md)."
  echo "  Di LXC, swap diatur dari host Proxmox (Resources > Swap)."
fi

# Buat .env dengan rahasia acak jika belum ada
if [[ ! -f .env ]]; then
  cp .env.example .env
  key=$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 24 || true)
  sed -i "s|^ROUNDCUBE_DES_KEY=.*|ROUNDCUBE_DES_KEY=${key}|" .env
  chmod 600 .env
  log ".env dibuat. Periksa dan sesuaikan OLD_IMAP_HOST dan ADMIN_EMAIL."
fi
load_env

mkdir -p data/{mail-data,mail-state,mail-logs,certs,caddy,roundcube/db} backups migration/logs
# Roundcube berjalan sebagai www-data (uid 33)
chown -R 33:33 data/roundcube/db 2>/dev/null || chmod 777 data/roundcube/db

docker compose --env-file .env config -q
log "Menjalankan Caddy dan Roundcube dahulu untuk menghasilkan sertifikat..."
# --no-deps: mailserver belum boleh jalan karena sertifikat belum ada
docker compose up -d --no-deps roundcube
docker compose up -d --no-deps caddy

log "Menunggu sertifikat Caddy (maks 90 detik)..."
for _ in $(seq 1 18); do
  if "$ROOT_DIR/scripts/sync-certs.sh" >/dev/null 2>&1; then break; fi
  sleep 5
done
[[ -f data/certs/fullchain.pem ]] || die "Sertifikat belum tersedia. Lihat: docker compose logs caddy"

log "Menjalankan mailserver..."
docker compose up -d mailserver
wait_healthy mailserver

if [[ -z "$(find config/dms/rspamd/dkim config/dms/opendkim/keys -type f 2>/dev/null | head -1)" ]]; then
  log "Membuat kunci DKIM..."
  docker exec mailserver setup config dkim domain "$DOMAIN" keysize 2048 selector mail
  # Rspamd membaca konfigurasi DKIM saat start, jadi mailserver dimulai ulang
  log "Memulai ulang mailserver agar kunci DKIM aktif..."
  docker restart mailserver >/dev/null
  wait_healthy mailserver
fi

# Alias postmaster ke admin (hanya jika akun admin ada)
if docker exec mailserver setup email list 2>/dev/null | grep -q "${ADMIN_EMAIL}"; then
  :
else
  echo "Catatan: akun ${ADMIN_EMAIL} belum ada. Buat lewat scripts/add-accounts-from-csv.sh."
fi

IP=$(curl -fsS --max-time 5 https://api.ipify.org 2>/dev/null || echo "IP_PUBLIK_SERVER")
dkim_file=$(find config/dms/rspamd/dkim config/dms/opendkim/keys -type f \( -name "*public.dns.txt" -o -name mail.txt \) 2>/dev/null | head -1 || true)

cat <<TXT

=== Rekaman DNS yang perlu ditambahkan (cPanel Zone Editor) ===
JANGAN ubah rekaman yang ada sebelum hari pengalihan (lihat docs/MIGRASI-CUTOVER.md).

A      ${MAIL_HOSTNAME}.                 ${IP}
MX     ${DOMAIN}.   10  ${MAIL_HOSTNAME}.
TXT    ${DOMAIN}.   "v=spf1 mx a:${MAIL_HOSTNAME} ~all"
TXT    _dmarc.${DOMAIN}.  "v=DMARC1; p=none; rua=mailto:${ADMIN_EMAIL}"
TXT    mail._domainkey.${DOMAIN}.  (isi dari: ${dkim_file:-config/dms, lihat docs/DNS-DAN-KEAMANAN.md})
PTR    ${IP} -> ${MAIL_HOSTNAME}  (minta ke penyedia IP/ISP)

Tes webmail: https://${MAIL_HOSTNAME} (gunakan file hosts sebelum DNS dialihkan)
TXT
