#!/usr/bin/env bash
# Memeriksa laporan pemakaian kotak surel untuk panel admin (data/usage/usage-report.tsv):
# ada, segar (< 30 menit), mencantumkan setiap akun di config/dms/postfix-accounts.cf,
# dan (bila docker tersedia) terbaca dari dalam kontainer admin-panel. Kode keluar 1 bila ada masalah.
# Pemakaian: scripts/check-usage-report.sh [--quiet]   (--quiet: hanya cetak yang gagal)
set -uo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
quiet=0; [[ "${1:-}" == "--quiet" ]] && quiet=1
MAX_AGE=${USAGE_REPORT_MAX_AGE:-1800}
REPORT="$ROOT_DIR/data/usage/usage-report.tsv"
ACCOUNTS="$ROOT_DIR/config/dms/postfix-accounts.cf"
bad=0
ok()   { [[ $quiet -eq 1 ]] || echo "OK    $1"; }
fail() { echo "GAGAL $1"; [[ -z "${2:-}" ]] || echo "      -> $2"; bad=1; }

if [[ ! -f "$REPORT" ]]; then
  fail "laporan $REPORT tidak ada" "Buat ulang mailserver agar user-patches.sh berjalan: docker compose up -d --force-recreate mailserver; lalu docker logs mailserver 2>&1 | grep user-patches"
else
  ok "laporan ada"
  age=$(( $(date +%s) - $(stat -c %Y "$REPORT") ))
  if (( age <= MAX_AGE )); then
    ok "laporan segar (${age} detik lalu)"
  else
    fail "laporan usang (${age} detik, batas ${MAX_AGE})" "Loop di mailserver mungkin mati. Baca data/usage/usage-report.err, lalu: docker compose up -d --force-recreate mailserver"
  fi
  if [[ $(stat -c %a "$REPORT") =~ ^[0-7][0-7][4-7]$ ]]; then
    ok "laporan dapat dibaca semua pengguna"
  else
    fail "izin laporan $(stat -c %a "$REPORT") tidak dapat dibaca panel" "chmod 644 $REPORT"
  fi
  if grep -q "du gagal" "$ROOT_DIR/data/usage/usage-report.err" 2>/dev/null; then
    fail "usage-report.err memuat galat du" "$(head -c 300 "$ROOT_DIR/data/usage/usage-report.err" | tr '\n' ' ')"
  fi
  if [[ -r "$ACCOUNTS" ]]; then
    missing=()
    while IFS='|' read -r email _; do
      [[ "$email" =~ ^[^@[:space:]]+@[^@[:space:]]+$ ]] || continue
      grep -qF -- "${email#*@}/${email%@*}"$'\t' "$REPORT" || missing+=("$email")
    done <"$ACCOUNTS"
    if ((${#missing[@]})); then
      fail "akun belum ada di laporan: ${missing[*]}" "Tunggu 5 menit atau jalankan: docker exec mailserver /usr/local/bin/usage-report"
    else
      ok "semua akun tercantum di laporan"
    fi
  fi
fi
if command -v docker >/dev/null 2>&1 && [[ $(docker inspect -f '{{.State.Running}}' admin-panel 2>/dev/null) == true ]]; then
  if docker exec admin-panel python -c "open('/var/usage/usage-report.tsv','rb').read(1)" >/dev/null 2>&1; then
    ok "laporan terbaca dari kontainer admin-panel"
  else
    fail "kontainer admin-panel tidak dapat membaca /var/usage/usage-report.tsv" "Pastikan mount ./data/usage ada di compose (docker compose up -d admin) dan data/usage berizin 755"
  fi
fi
exit "$bad"
