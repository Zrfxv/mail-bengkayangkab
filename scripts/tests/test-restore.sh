#!/usr/bin/env bash
# Menguji scripts/restore.sh dengan docker palsu: pulang-pergi backup tanpa enkripsi, tolak jalur dan tautan berbahaya.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fail() { echo "GAGAL: $*" >&2; exit 1; }
proj="$tmp/proj"; mkdir -p "$proj/scripts" "$proj/bin" "$tmp/src/data/admin" "$tmp/src/config/dms"
cp "$here/scripts/lib.sh" "$here/scripts/restore.sh" "$proj/scripts/"
printf '#!/bin/sh\necho "docker $*" >>"%s/docker.log"\n' "$tmp" >"$proj/bin/docker"; chmod +x "$proj/bin/docker"
export PATH="$proj/bin:$PATH" FORCE=1
printf 'DOMAIN=x.go.id\nADMIN_UID=%s\n' "$(id -u)" >"$tmp/src/.env"
echo '{"a":1}' >"$tmp/src/data/admin/admins.json"; echo 'a@x.go.id|{SHA512-CRYPT}$6$a$b' >"$tmp/src/config/dms/postfix-accounts.cf"
tar -C "$tmp/src" -czf "$tmp/ok.tar.gz" .env data config
( cd "$proj" && bash scripts/restore.sh "$tmp/ok.tar.gz" >/dev/null 2>&1 ) || fail "pemulihan normal"
[[ "$(cat "$proj/data/admin/admins.json")" == '{"a":1}' ]] || fail "data admin"
[[ "$(stat -c %a "$proj/.env")" == 600 ]] || fail "izin .env"
grep -q 'compose up -d' "$tmp/docker.log" || fail "stack tidak dijalankan"
# Tautan relatif biasa diizinkan
ln -s postfix-accounts.cf "$tmp/src/config/dms/alias.cf"
tar -C "$tmp/src" -czf "$tmp/rel.tar.gz" .env config
( cd "$proj" && bash scripts/restore.sh "$tmp/rel.tar.gz" >/dev/null 2>&1 ) || fail "tautan relatif ditolak"
# Tautan ke luar ditolak dan tidak ada yang diekstrak
mkdir -p "$tmp/evil"; ln -s /etc "$tmp/evil/data"; echo x >"$tmp/evil/.env"
tar -C "$tmp/evil" -czf "$tmp/evil.tar.gz" .env data
rm -f "$proj/data/admin/admins.json"
( cd "$proj" && bash scripts/restore.sh "$tmp/evil.tar.gz" >/dev/null 2>&1 ) && fail "tautan mutlak lolos"
[[ ! -e "$proj/data/admin/admins.json" ]] || fail "ada yang diekstrak"
# Jalur mutlak / .. ditolak
mkdir -p "$tmp/p/sub"; echo x >"$tmp/p/sub/f"
tar -C "$tmp/p/sub" -czf "$tmp/dots.tar.gz" --transform 's|^f|../f|' f
( cd "$proj" && bash scripts/restore.sh "$tmp/dots.tar.gz" >/dev/null 2>&1 ) && fail "jalur .. lolos"
echo "OK test-restore"
