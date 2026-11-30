#!/usr/bin/env bash
# Setup awal stack email. Aman dijalankan ulang.
set -euo pipefail
umask 077   # file baru (.env, kunci) hanya dapat dibaca pemilik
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
set_env() { # set_env KEY VALUE (nilai hanya berisi karakter aman, tanpa karakter khusus sed)
  sed -i "s|^$1=.*|$1=$2|" .env
}
if [[ ! -f .env ]]; then
  cp .env.example .env
  log ".env dibuat. Periksa dan sesuaikan OLD_IMAP_HOST dan ADMIN_EMAIL."
  fresh_env=1
else
  fresh_env=0
fi
chmod 600 .env
# Kunci enkripsi sesi Roundcube: 24 karakter alfanumerik acak dari /dev/urandom (sekitar 143 bit)
if grep -q '^ROUNDCUBE_DES_KEY=\(CHANGE_ME\)\?$' .env; then
  key=$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 24 || true)
  [[ ${#key} -eq 24 ]] || die "Gagal membuat ROUNDCUBE_DES_KEY."
  set_env ROUNDCUBE_DES_KEY "$key"
  log "ROUNDCUBE_DES_KEY dibuat."
fi
# Sesuaikan ClamAV dan batas memori dengan RAM host, hanya saat .env baru dibuat
if (( fresh_env )) && (( mem_mb >= 3500 )); then
  set_env ENABLE_CLAMAV 1
  set_env MEM_MAILSERVER 2048m
  set_env MEM_ROUNDCUBE 384m
  set_env MEM_CADDY 128m
  log "RAM >= 3,5 GB: ClamAV dihidupkan (ENABLE_CLAMAV=1) dan batas memori dinaikkan."
fi
load_env

mkdir -p data/{mail-data,mail-state,mail-logs,usage,holdq/req,holdq/out,holdq/status,mailops/req,mailops/out,mailops/state,archive,pensiun,certs,caddy,roundcube/db} backups migration/logs
# Pemilik dan izin semua folder data (rekursif, idempoten): lihat scripts/fix-permissions.sh
"$ROOT_DIR/scripts/fix-permissions.sh" || die "Gagal mengatur izin data (jalankan dengan sudo)."

docker compose --env-file .env config -q
log "Menjalankan Caddy dan Roundcube dahulu untuk menghasilkan sertifikat..."
# --no-deps: mailserver belum boleh jalan karena sertifikat belum ada
docker compose up -d --no-deps roundcube
docker compose up -d --no-deps --build admin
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
if docker exec mailserver setup email list 2>/dev/null | grep -qF -- "${ADMIN_EMAIL}"; then
  :
else
  echo "Catatan: akun ${ADMIN_EMAIL} belum ada. Buat lewat scripts/add-accounts-from-csv.sh."
fi

IP=$(curl -fsS --max-time 5 https://api.ipify.org 2>/dev/null || echo "IP_PUBLIK_SERVER")
dkim_file=$(find config/dms/rspamd/dkim config/dms/opendkim/keys -type f \( -name "*public.dns.txt" -o -name mail.txt \) 2>/dev/null | head -1 || true)

SPF_IP=""
if [[ "$IP" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then SPF_IP=" ip4:${IP}"
elif [[ "$IP" == *:* && "$IP" =~ ^[0-9A-Fa-f:.]+$ ]]; then SPF_IP=" ip6:${IP}"; fi

cat <<EOF_DNS

=== Rekaman DNS yang perlu ditambahkan (cPanel Zone Editor) ===
JANGAN ubah rekaman yang ada sebelum hari pengalihan (lihat docs/MIGRASI-CUTOVER.md).

A      ${MAIL_HOSTNAME}.                 ${IP}
MX     ${DOMAIN}.   10  ${MAIL_HOSTNAME}.
TXT    ${DOMAIN}.   "v=spf1 mx a:${MAIL_HOSTNAME}${SPF_IP} ~all"
TXT    _dmarc.${DOMAIN}.  "v=DMARC1; p=none; rua=mailto:${ADMIN_EMAIL}"
A      mta-sts.${DOMAIN}.                ${IP}
A      ${ADMIN_HOSTNAME:-admin-mail.${DOMAIN}}.   ${IP}   (panel admin akun)
TXT    _mta-sts.${DOMAIN}.  "v=STSv1; id=$(date +%Y%m%d%H%M%S)"
TXT    _smtp._tls.${DOMAIN}.  "v=TLSRPTv1; rua=mailto:${ADMIN_EMAIL}"
CAA    ${DOMAIN}.   0 issue "letsencrypt.org"
TXT    mail._domainkey.${DOMAIN}.  (isi dari: ${dkim_file:-config/dms, lihat docs/DNS-DAN-KEAMANAN.md})
PTR    ${IP} -> ${MAIL_HOSTNAME}  (minta ke penyedia IP/ISP)

Tes webmail: https://${MAIL_HOSTNAME} (gunakan file hosts sebelum DNS dialihkan)

Admin pertama panel (lihat docs/MENGELOLA-AKUN.md):
  docker compose exec admin python -m app.cli create-admin NAMA --role superadmin
EOF_DNS
