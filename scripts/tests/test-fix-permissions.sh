#!/usr/bin/env bash
# Menguji scripts/fix-permissions.sh dengan chown dan setfacl palsu (tidak mengubah pemilik apa pun).
# Pemakaian: bash scripts/tests/test-fix-permissions.sh
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fail() { echo "GAGAL: $*" >&2; exit 1; }
mkdir -p "$tmp/repo/scripts" "$tmp/repo/config/dms" "$tmp/bin"
cp "$here/scripts/fix-permissions.sh" "$here/scripts/lib.sh" "$tmp/repo/scripts/"
printf '#!/bin/sh\necho "chown $*" >> "%s/log"\n' "$tmp" > "$tmp/bin/chown"
printf '#!/bin/sh\nexit 1\n' > "$tmp/bin/setfacl"
chmod +x "$tmp/bin/chown" "$tmp/bin/setfacl"
export PATH="$tmp/bin:$PATH" FIX_PERMISSIONS_TEST=1
run() { (cd "$tmp/repo" && bash scripts/fix-permissions.sh); }

# Tanpa root dan tanpa pengait uji: ditolak
if [[ $EUID -ne 0 ]]; then
  (cd "$tmp/repo" && FIX_PERMISSIONS_TEST=0 bash scripts/fix-permissions.sh) >/dev/null 2>&1 && fail "non-root harus ditolak"
fi

: > "$tmp/log"
run >"$tmp/out" 2>"$tmp/err" || fail "skrip gagal: $(cat "$tmp/err")"
grep -qx 'chown -R 10001:10001 data/admin' "$tmp/log" || fail "data/admin harus 10001:10001"
grep -qx 'chown -R 33:33 data/roundcube/db' "$tmp/log" || fail "roundcube/db harus 33:33"
grep -qx 'chown -R 5000:5000 data/mail-data' "$tmp/log" || fail "mail-data harus 5000:5000"
grep -qx 'chown -R root:root data/certs' "$tmp/log" || fail "certs harus root"
grep -qx 'chown 10001:10001 config/dms' "$tmp/log" || fail "config/dms (tanpa ACL) harus di-chown tanpa -R"
grep -q 'data/mail-state' "$tmp/log" && fail "mail-state tidak boleh disentuh"
[[ $(stat -c %a "$tmp/repo/data/certs") == 700 ]] || fail "data/certs harus 700"
[[ $(stat -c %a "$tmp/repo/data/usage") == 755 ]] || fail "data/usage harus 755"
grep -qx 'chown 10001:10001 data/holdq/req' "$tmp/log" || fail "data/holdq/req harus milik panel"
grep -qx 'chown root:root data/holdq data/holdq/out data/holdq/status' "$tmp/log" || fail "data/holdq dan out harus root"
[[ $(stat -c %a "$tmp/repo/data/holdq/req") == 755 ]] || fail "data/holdq/req harus 755"
grep -qx 'chown 10001:10001 data/mailops/req data/pensiun' "$tmp/log" || fail "data/mailops/req dan data/pensiun harus milik panel"
grep -qx 'chown root:root data/mailops data/mailops/out data/mailops/state data/archive' "$tmp/log" || fail "mailops, out, state, archive harus root"
[[ $(stat -c %a "$tmp/repo/data/mailops/req") == 755 ]] || fail "data/mailops/req harus 755"
[[ $(stat -c %a "$tmp/repo/data/mailops/out") == 755 ]] || fail "data/mailops/out harus 755"
[[ $(stat -c %a "$tmp/repo/data/pensiun") == 755 ]] || fail "data/pensiun harus 755"
[[ $(stat -c %a "$tmp/repo/data/mailops/state") == 700 ]] || fail "data/mailops/state harus 700"
[[ $(stat -c %a "$tmp/repo/data/archive") == 700 ]] || fail "data/archive harus 700"

# UID dari lingkungan dipakai; idempoten
: > "$tmp/log"
ADMIN_UID=2000 ADMIN_GID=2001 run >/dev/null 2>&1 || fail "putaran kedua gagal"
grep -qx 'chown -R 2000:2001 data/admin' "$tmp/log" || fail "ADMIN_UID/GID diabaikan"

# chown gagal: skrip berhenti dengan galat
printf '#!/bin/sh\nexit 1\n' > "$tmp/bin/chown"
run >/dev/null 2>"$tmp/err" && fail "harus gagal bila chown gagal"
grep -q 'Gagal chown' "$tmp/err" || fail "pesan galat chown"
echo "OK"
