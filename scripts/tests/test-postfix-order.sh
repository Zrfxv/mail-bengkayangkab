#!/usr/bin/env bash
# Menguji suntingan sed di config/dms/user-patches.sh pada salinan main.cf gaya DMS: urutan dan idempotensi.
# Pemakaian: bash scripts/tests/test-postfix-order.sh
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fail() { echo "GAGAL: $*" >&2; exit 1; }
SEND_ACC=/tmp/docker-mailserver/postfix-send-access.cf
RECV_ACC=/tmp/docker-mailserver/postfix-receive-access.cf
cat > "$tmp/main.cf" <<'M'
dms_smtpd_sender_restrictions = permit_sasl_authenticated, permit_mynetworks, reject_unknown_sender_domain
smtpd_recipient_restrictions = permit_sasl_authenticated, permit_mynetworks, reject_unauth_destination
M
# Ambil blok pemasangan dari user-patches.sh, arahkan main.cf ke salinan uji
blk=$(sed -n '/^  for chk in check_sasl_access/,/^    || sed -i.*smtpd_recipient/p' "$here/config/dms/user-patches.sh" | sed "s|/etc/postfix/main.cf|$tmp/main.cf|g")
[[ -n "$blk" ]] || fail "blok sed tidak ditemukan di user-patches.sh"
for _ in 1 2; do eval "$blk"; done   # dua kali: harus idempoten
[[ $(grep -c 'check_sasl_access' "$tmp/main.cf") == 1 ]] || fail "check_sasl_access harus tepat satu"
[[ $(grep -c 'check_sender_access' "$tmp/main.cf") == 1 ]] || fail "check_sender_access harus tepat satu"
[[ $(grep -c 'check_recipient_access' "$tmp/main.cf") == 1 ]] || fail "check_recipient_access harus tepat satu"
send=$(grep '^dms_smtpd_sender_restrictions' "$tmp/main.cf")
recv=$(grep '^smtpd_recipient_restrictions' "$tmp/main.cf")
for k in check_sasl_access check_sender_access; do
  [[ "${send%%$k*}" != *permit_sasl_authenticated* ]] || fail "$k harus sebelum permit_sasl_authenticated"
done
[[ "${recv%%check_recipient_access*}" != *permit_sasl_authenticated* ]] || fail "check_recipient_access harus sebelum permit_sasl_authenticated"
echo "OK: urutan restriksi Postfix"
