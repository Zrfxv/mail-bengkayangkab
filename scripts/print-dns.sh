#!/usr/bin/env bash
# Mencetak semua rekaman DNS yang perlu dibuat di cPanel Zone Editor, lengkap dengan sumber nilainya.
# HANYA MEMBACA: tidak menulis berkas, tidak memanggil docker, tidak mengubah apa pun.
# Satu-satunya akses jaringan: mengambil IP publik lewat curl (dilewati bila memakai --ip).
# Pemakaian: scripts/print-dns.sh [--ip IP_PUBLIK] [--ttl DETIK]
#   --ip   pakai IP ini, tanpa curl (mis. saat server belum memakai IP publiknya)
#   --ttl  TTL yang dicetak (bawaan 300; naikkan ke 3600 setelah stabil)
# Panduan: docs/DNS-PINDAH-RECORD.md
set -uo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

IP=""
TTL=300
while [[ $# -gt 0 ]]; do
  case "$1" in
    --ip)  IP="${2:-}"; shift 2 || true ;;
    --ttl) TTL="${2:-}"; shift 2 || true ;;
    -h|--help) sed -n '2,8p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Opsi tidak dikenal: $1 (lihat --help)" >&2; exit 2 ;;
  esac
done
[[ "$TTL" =~ ^[0-9]+$ ]] || { echo "--ttl harus angka." >&2; exit 2; }
if [[ -n "$IP" && ! "$IP" =~ ^[0-9A-Fa-f:.]+$ ]]; then echo "--ip tidak valid." >&2; exit 2; fi

load_env || exit 1
: "${DOMAIN:?DOMAIN kosong di .env}"
: "${MAIL_HOSTNAME:?MAIL_HOSTNAME kosong di .env}"
ADMIN_HOST="${ADMIN_HOSTNAME:-admin-mail.${DOMAIN}}"
RUA="${ADMIN_EMAIL:-postmaster@${DOMAIN}}"
STS_FILE="$ROOT_DIR/config/caddy/mta-sts.txt"

if [[ -z "$IP" ]]; then
  IP=$(curl -fsS --max-time 5 https://api.ipify.org 2>/dev/null || true)
  [[ -n "$IP" ]] || { IP="IP_PUBLIK_SERVER"; echo "PERINGATAN: IP publik tidak terdeteksi. Pakai --ip IP_PUBLIK." >&2; }
fi

# Kunci DKIM: rspamd (DMS 17) atau opendkim. Isi berkas berupa potongan string dalam tanda kutip,
# disambung menjadi satu nilai TXT.
dkim_file=$(find "$ROOT_DIR/config/dms/rspamd/dkim" "$ROOT_DIR/config/dms/opendkim/keys" -type f \
  \( -name "*public.dns.txt" -o -name mail.txt \) 2>/dev/null | sort | head -1 || true)
dkim_val=""
if [[ -n "$dkim_file" && -r "$dkim_file" ]]; then
  dkim_val=$(grep -o '"[^"]*"' "$dkim_file" | tr -d '"\n' | sed 's/[[:space:]]\+$//')
  [[ -n "$dkim_val" ]] || dkim_val=$(tr -d '\n"' < "$dkim_file")
  dkim_src="${dkim_file#"$ROOT_DIR"/}"
elif [[ -n "$dkim_file" ]]; then
  dkim_src="${dkim_file#"$ROOT_DIR"/} (tidak terbaca, ulangi dengan sudo)"
else
  dkim_src="belum ada. Jalankan scripts/setup.sh atau: docker exec mailserver setup config dkim domain $DOMAIN keysize 2048 selector mail"
fi

# id MTA-STS stabil: dari isi kebijakan, jadi berubah hanya bila config/caddy/mta-sts.txt berubah
if [[ -f "$STS_FILE" ]]; then
  sts_id="$(cksum < "$STS_FILE" | cut -d' ' -f1)"
  sts_mx=$(sed -n 's/^mx:[[:space:]]*//p' "$STS_FILE" | head -1)
  sts_mode=$(sed -n 's/^mode:[[:space:]]*//p' "$STS_FILE" | head -1)
else
  sts_id="1"; sts_mx=""; sts_mode=""
fi

# SPF memuat IP server secara eksplisit: "mx" baru menunjuk server ini setelah MX dialihkan, sedangkan
# ip4 membuat surel keluar lulus SPF sebelum itu (mis. uji kirim ke Gmail saat MX masih di cPanel).
spf_ip=""
if [[ "$IP" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then spf_ip=" ip4:${IP}"
elif [[ "$IP" == *:* && "$IP" =~ ^[0-9A-Fa-f:.]+$ ]]; then spf_ip=" ip6:${IP}"; fi

row() { printf '%-6s %-34s %-5s %s\n' "$1" "$2" "$TTL" "$3"; }

cat <<EOF
=== Rekaman DNS untuk ${DOMAIN} (cPanel Zone Editor) ===
Hanya membaca .env dan berkas repo. Tidak ada yang diubah. TTL dicetak: ${TTL} detik.
Penjelasan tiap baris dan cara verifikasi: docs/DNS-PINDAH-RECORD.md

TIPE   NAMA                               TTL   NILAI
EOF
row A     "${MAIL_HOSTNAME}."       "${IP}"
row A     "${ADMIN_HOST}."          "${IP}"
row A     "mta-sts.${DOMAIN}."      "${IP}"
row MX    "${DOMAIN}."              "10 ${MAIL_HOSTNAME}."
row TXT   "${DOMAIN}."              "\"v=spf1 mx a:${MAIL_HOSTNAME}${spf_ip} ~all\""
if [[ -n "$dkim_val" ]]; then
  row TXT "mail._domainkey.${DOMAIN}." "\"${dkim_val}\""
else
  row TXT "mail._domainkey.${DOMAIN}." "(kunci DKIM: ${dkim_src})"
fi
row TXT   "_dmarc.${DOMAIN}."       "\"v=DMARC1; p=none; rua=mailto:${RUA}\""
row TXT   "_mta-sts.${DOMAIN}."     "\"v=STSv1; id=${sts_id}\""
row TXT   "_smtp._tls.${DOMAIN}."   "\"v=TLSRPTv1; rua=mailto:${RUA}\""
row CAA   "${DOMAIN}."              "0 issue \"letsencrypt.org\""
row CAA   "${DOMAIN}."              "0 iodef \"mailto:${RUA}\"  (opsional)"

cat <<EOF

PTR (rDNS), diminta ke penyedia IP atau ISP, bukan di cPanel:
  ${IP}  ->  ${MAIL_HOSTNAME}

Kebijakan MTA-STS (disajikan Caddy, bukan rekaman DNS):
  URL     : https://mta-sts.${DOMAIN}/.well-known/mta-sts.txt
  Sumber  : config/caddy/mta-sts.txt (mode: ${sts_mode:-?}, mx: ${sts_mx:-?})
EOF
if [[ -n "$sts_mx" && "$sts_mx" != "$MAIL_HOSTNAME" ]]; then
  echo "  PERINGATAN: mx pada berkas ($sts_mx) tidak sama dengan MAIL_HOSTNAME ($MAIL_HOSTNAME)."
fi
cat <<EOF

Autoconfig dan autodiscover: tidak disajikan stack ini (tidak ada di config/caddy/Caddyfile),
jadi tidak ada rekaman untuk itu. Pengguna mengisi IMAP ${MAIL_HOSTNAME}:993 dan SMTP :587 atau :465 secara manual.

Sumber DKIM: ${dkim_src}
Catatan: jangan buat rekaman SPF kedua. Bila zona sudah punya SPF cPanel, GABUNGKAN: pertahankan mekanisme lama
(mis. include:, +a, +mx, ip4: server cPanel) dan tambahkan ip4 server ini. DKIM (selector mail) dan ip4 aman dipasang
SEBELUM pengalihan MX; jangan ubah MX untuk itu. Lihat bagian "Persiapan sebelum cutover" di docs/DNS-PINDAH-RECORD.md.
EOF
