#!/usr/bin/env bash
# Menguji scripts/print-dns.sh pada salinan sementara: SPF memuat ip4 server, DKIM disambung dari berkas Rspamd DMS 17.
# Pemakaian: bash scripts/tests/test-print-dns.sh
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fail() { echo "GAGAL: $*" >&2; exit 1; }
mkdir -p "$tmp/scripts" "$tmp/config/dms/rspamd/dkim" "$tmp/config/caddy"
cp "$here/scripts/print-dns.sh" "$here/scripts/lib.sh" "$tmp/scripts/"
printf 'DOMAIN=example.go.id\nMAIL_HOSTNAME=mail.example.go.id\nADMIN_EMAIL=admin@example.go.id\n' > "$tmp/.env"
chmod 600 "$tmp/.env"
printf 'mail._domainkey\tIN\tTXT\t( "v=DKIM1; k=rsa; "\n\t  "p=AAAABBBB" )  ; ----- DKIM key mail for example.go.id\n' \
  > "$tmp/config/dms/rspamd/dkim/example.go.id-mail.public.dns.txt"
printf 'version: STSv1\nmode: testing\nmx: mail.example.go.id\nmax_age: 86400\n' > "$tmp/config/caddy/mta-sts.txt"
out=$(bash "$tmp/scripts/print-dns.sh" --ip 36.67.17.107)
grep -q 'v=spf1 mx a:mail.example.go.id ip4:36.67.17.107 ~all' <<<"$out" || fail "SPF harus memuat ip4 server"
[[ $(grep -c 'v=spf1' <<<"$out") == 1 ]] || fail "hanya satu rekaman SPF"
grep -q 'mail._domainkey.example.go.id.*v=DKIM1; k=rsa; p=AAAABBBB' <<<"$out" || fail "nilai DKIM harus tersambung"
grep -q '36.67.17.107  ->  mail.example.go.id' <<<"$out" || fail "baris PTR"
out6=$(bash "$tmp/scripts/print-dns.sh" --ip 2001:db8::1)
grep -q 'ip6:2001:db8::1 ~all' <<<"$out6" || fail "IPv6 memakai ip6:"
echo "OK: print-dns"
