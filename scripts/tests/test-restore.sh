#!/usr/bin/env bash
# Menguji scripts/restore.sh dengan docker palsu: pulang-pergi backup tanpa enkripsi, tolak jalur dan tautan berbahaya.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fail() { echo "GAGAL: $*" >&2; exit 1; }
proj="$tmp/proj"; mkdir -p "$proj/scripts" "$proj/bin" "$tmp/src/data/admin" "$tmp/src/config/dms"
cp "$here/scripts/lib.sh" "$here/scripts/restore.sh" "$here/scripts/fix-permissions.sh" "$here/scripts/sync-certs.sh" "$proj/scripts/"
echo 1.1.3 >"$proj/VERSION"
# chown dan setfacl palsu: pengujian tidak menjadi root. Dicatat untuk memastikan fix-permissions.sh dipanggil.
printf '#!/bin/sh\necho "chown $*" >>"%s/chown.log"\n' "$tmp" >"$proj/bin/chown"
printf '#!/bin/sh\nexit 1\n' >"$proj/bin/setfacl"; chmod +x "$proj/bin/chown" "$proj/bin/setfacl"
printf '#!/bin/sh\necho "docker $*" >>"%s/docker.log"\n' "$tmp" >"$proj/bin/docker"; chmod +x "$proj/bin/docker"
export PATH="$proj/bin:$PATH" FORCE=1 FIX_PERMISSIONS_TEST=1
printf 'DOMAIN=x.go.id\nMAIL_HOSTNAME=mail.x.go.id\nADMIN_UID=%s\n' "$(id -u)" >"$tmp/src/.env"
mkdir -p "$tmp/src/data/caddy/caddy/certificates/local/mail.x.go.id"
echo crt >"$tmp/src/data/caddy/caddy/certificates/local/mail.x.go.id/mail.x.go.id.crt"
echo key >"$tmp/src/data/caddy/caddy/certificates/local/mail.x.go.id/mail.x.go.id.key"
mkdir -p "$tmp/info"
printf 'version=1.1.2\ncommit=abc123\ncreated=2026-01-01\nhost=lama\ninclude_archive=1\npaths=.env\n' >"$tmp/info/BACKUP-INFO.txt"
echo '{"a":1}' >"$tmp/src/data/admin/admins.json"; echo 'a@x.go.id|{SHA512-CRYPT}$6$a$b' >"$tmp/src/config/dms/postfix-accounts.cf"
tar -czf "$tmp/ok.tar.gz" -C "$tmp/info" BACKUP-INFO.txt -C "$tmp/src" .env data config
[[ ! -e "$proj/data" ]] || fail "server baru: data/ seharusnya belum ada"
( cd "$proj" && bash scripts/restore.sh "$tmp/ok.tar.gz" >"$tmp/out" 2>"$tmp/err" ) || fail "pemulihan normal (server baru tanpa data/): $(cat "$tmp/err")"
grep -q 'version=1.1.2' "$tmp/out" || fail "versi backup harus dicetak"
grep -q 'berbeda dengan versi repo' "$tmp/err" || fail "peringatan beda versi"
[[ ! -e "$proj/BACKUP-INFO.txt" ]] || fail "BACKUP-INFO.txt tidak boleh diekstrak ke repo"
grep -qx 'chown -R 33:33 data/roundcube/db' "$tmp/chown.log" || fail "fix-permissions.sh harus dipanggil"
for d in mail-data mailops/state archive pensiun holdq/req certs; do [[ -d "$proj/data/$d" ]] || fail "data/$d harus dibuat"; done
[[ "$(cat "$proj/data/certs/fullchain.pem")" == crt ]] || fail "sertifikat harus disalin ke data/certs"
[[ "$(cat "$proj/data/admin/admins.json")" == '{"a":1}' ]] || fail "data admin"
[[ "$(stat -c %a "$proj/.env")" == 600 ]] || fail "izin .env"
grep -q 'compose up -d --build$' "$tmp/docker.log" || fail "stack tidak dijalankan"
# Tanpa sertifikat di backup: hanya caddy, roundcube, admin yang dijalankan, mailserver belum
rm -rf "$proj/data" ; : >"$tmp/docker.log"
mkdir -p "$tmp/nocert/config"; cp "$tmp/src/.env" "$tmp/nocert/.env"
tar -C "$tmp/nocert" -czf "$tmp/nocert.tar.gz" .env config
( cd "$proj" && bash scripts/restore.sh "$tmp/nocert.tar.gz" >/dev/null 2>&1 ) || fail "pemulihan tanpa sertifikat"
grep -q 'compose up -d --build --no-deps roundcube admin caddy' "$tmp/docker.log" || fail "tanpa sertifikat: hanya caddy dkk"
grep -q 'compose up -d --build$' "$tmp/docker.log" && fail "tanpa sertifikat: mailserver tidak boleh dijalankan"
# Non-root tanpa pengait uji: ditolak sebelum ada yang berubah
if [[ $EUID -ne 0 ]]; then
  ( cd "$proj" && FIX_PERMISSIONS_TEST=0 bash scripts/restore.sh "$tmp/ok.tar.gz" >/dev/null 2>&1 ) && fail "non-root harus ditolak"
fi
( cd "$proj" && bash scripts/restore.sh "$tmp/ok.tar.gz" >/dev/null 2>&1 ) || fail "pemulihan ulang"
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
