#!/usr/bin/env bash
# Menguji scripts/backup.sh dengan age palsu (hanya meneruskan data): isi arsip, BACKUP-INFO.txt, BACKUP_INCLUDE_ARCHIVE, penolakan tanpa penerima.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fail() { echo "GAGAL: $*" >&2; exit 1; }
proj="$tmp/proj"; mkdir -p "$proj/scripts" "$proj/bin"
cp "$here/scripts/lib.sh" "$here/scripts/backup.sh" "$proj/scripts/"
echo 1.1.3 >"$proj/VERSION"
printf '#!/bin/sh\ncat\n' >"$proj/bin/age"; chmod +x "$proj/bin/age"
export PATH="$proj/bin:$PATH"
cd "$proj"
printf 'DOMAIN=x.go.id\nBACKUP_AGE_RECIPIENT=age1abcdef\n' >.env; chmod 600 .env
for d in config/dms data/mail-data data/mail-state/spool-postfix data/roundcube/db data/caddy data/admin data/mailops/state data/pensiun \
         data/archive data/certs data/usage data/mail-logs data/holdq/req data/holdq/out; do
  mkdir -p "$d"; echo x >"$d/f"
done

list() { tar -tzf "$1"; }
bash scripts/backup.sh >/dev/null 2>"$tmp/err" || fail "backup normal: $(cat "$tmp/err")"
f=$(ls backups/mail-*.tar.gz.age); [[ $(stat -c %a "$f") == 600 ]] || fail "izin arsip"
[[ "$(list "$f" | head -1)" == BACKUP-INFO.txt ]] || fail "BACKUP-INFO.txt harus entri pertama"
l=$(list "$f")
for want in .env config/dms/f data/mail-data/f data/mail-state/spool-postfix/f data/roundcube/db/f data/caddy/f \
            data/admin/f data/mailops/state/f data/pensiun/f data/archive/f; do
  grep -qx "$want" <<<"$l" || fail "arsip harus memuat $want"
done
for no in data/certs data/usage data/mail-logs data/holdq backups; do
  grep -q "^$no" <<<"$l" && fail "arsip tidak boleh memuat $no"
done
info=$(tar -xzOf "$f" BACKUP-INFO.txt)
grep -qx 'version=1.1.3' <<<"$info" || fail "versi di BACKUP-INFO"
grep -qx 'include_archive=1' <<<"$info" || fail "include_archive di BACKUP-INFO"
grep -q '^commit=' <<<"$info" || fail "commit di BACKUP-INFO"

# Tanpa arsip
rm -f backups/*; sleep 1
BACKUP_INCLUDE_ARCHIVE=0 bash scripts/backup.sh >/dev/null 2>"$tmp/err" || fail "backup tanpa arsip"
grep -q PERINGATAN "$tmp/err" || fail "peringatan tanpa arsip"
f=$(ls backups/mail-*.tar.gz.age); l=$(list "$f")
grep -q '^data/archive' <<<"$l" && fail "data/archive harus dilewati"
grep -qx 'data/mailops/state/f' <<<"$l" || fail "mailops tetap ikut"
# Nilai tidak valid
BACKUP_INCLUDE_ARCHIVE=2 bash scripts/backup.sh >/dev/null 2>&1 && fail "BACKUP_INCLUDE_ARCHIVE=2 harus ditolak"
# Folder baru (1.1) belum ada: dilewati tanpa gagal
rm -rf data/mailops data/pensiun data/archive data/admin backups/*; sleep 1
bash scripts/backup.sh >/dev/null 2>&1 || fail "backup tanpa folder 1.1"
# Tanpa penerima: ditolak
printf 'DOMAIN=x.go.id\n' >.env; chmod 600 .env; rm -f backups/*
bash scripts/backup.sh >/dev/null 2>&1 && fail "tanpa penerima harus ditolak"
[[ -z "$(ls backups)" ]] || fail "tidak boleh ada arsip"
echo "OK test-backup"
