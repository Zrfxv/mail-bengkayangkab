#!/usr/bin/env bash
# Menguji scripts/admin-basic-auth.sh dengan caddy dan docker palsu (tanpa docker sungguhan).
# Pemakaian: bash scripts/tests/test-admin-basic-auth.sh
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fail() { echo "GAGAL: $*" >&2; exit 1; }
# Salinan repo minimal agar .env uji tidak menyentuh .env asli
mkdir -p "$tmp/repo/scripts" "$tmp/bin"
cp "$here/scripts/admin-basic-auth.sh" "$here/scripts/lib.sh" "$tmp/repo/scripts/"
cp "$here/docker-compose.yml" "$tmp/repo/"
H='$2a$14$abcdefghijklmnopqrstuuABCDEFGHIJKLMNOPQRSTUVWXYZ01234'  # 60 karakter, berbentuk bcrypt
[[ "$H" =~ ^\$2[aby]\$[0-9]{2}\$.{53}$ ]] || fail "hash uji tidak berbentuk bcrypt"
# caddy palsu: membaca SATU baris stdin; kosong = galat seperti caddy asli
cat > "$tmp/bin/caddy" <<EOS
#!/bin/sh
IFS= read -r pw || true
[ -n "\$pw" ] || { echo "Error: no password" >&2; exit 1; }
printf '%s\n' '$H'
EOS
chmod +x "$tmp/bin/caddy"
export PATH="$tmp/bin:$PATH"
run() { ADMIN_BASIC_STDIN=1 bash "$tmp/repo/scripts/admin-basic-auth.sh"; }
PW='kata-sandi-panjang-123'

printf 'OLD=1\nADMIN_BASIC_USER=lama\nADMIN_BASIC_HASH=salah\n' > "$tmp/repo/.env"; chmod 644 "$tmp/repo/.env"
printf 'budi\n%s\n%s\ny\n' "$PW" "$PW" | run > "$tmp/out" 2>"$tmp/err" || fail "skrip gagal: $(cat "$tmp/err")"
grep -qF "ADMIN_BASIC_HASH='$H'" "$tmp/out" || fail "hash tidak dicetak"
[[ $(grep -c '^ADMIN_BASIC_HASH=' "$tmp/repo/.env") == 1 ]] || fail "baris hash tergandakan"
grep -qxF "ADMIN_BASIC_HASH='$H'" "$tmp/repo/.env" || fail "hash di .env tidak dikutip"
grep -qx 'ADMIN_BASIC_USER=budi' "$tmp/repo/.env" || fail "user di .env"
grep -qx 'OLD=1' "$tmp/repo/.env" || fail "baris lain hilang"
[[ $(stat -c %a "$tmp/repo/.env") == 600 ]] || fail "izin .env harus 600"

# Tanpa konfirmasi: .env tidak berubah
cp "$tmp/repo/.env" "$tmp/before"
printf 'budi\n%s\n%s\nn\n' "$PW" "$PW" | run >/dev/null 2>&1 || fail "jawaban n harus sukses"
cmp -s "$tmp/before" "$tmp/repo/.env" || fail ".env berubah tanpa konfirmasi"

# Sandi tidak sama dan terlalu pendek ditolak
printf 'budi\n%s\nlain\n' "$PW" | run >/dev/null 2>&1 && fail "sandi beda harus ditolak"
printf 'budi\npendek\npendek\n' | run >/dev/null 2>&1 && fail "sandi pendek harus ditolak"

# caddy gagal dan docker palsu juga gagal: galat terlihat, exit non-nol
printf '#!/bin/sh\necho "caddy rusak" >&2\nexit 2\n' > "$tmp/bin/caddy"
printf '#!/bin/sh\necho "docker rusak" >&2\nexit 3\n' > "$tmp/bin/docker"; chmod +x "$tmp/bin/docker"
printf 'budi\n%s\n%s\ny\n' "$PW" "$PW" | run >/dev/null 2>"$tmp/err" && fail "harus gagal bila caddy dan docker gagal"
grep -q 'caddy rusak' "$tmp/err" || fail "stderr caddy disembunyikan"
grep -q 'docker rusak' "$tmp/err" || fail "stderr docker disembunyikan"

# caddy tidak ada, docker palsu berhasil
rm "$tmp/bin/caddy"
printf '#!/bin/sh\ncat >/dev/null\nprintf "%%s\\n" '"'%s'"'\n' "$H" > "$tmp/bin/docker"
PATH="$tmp/bin:/usr/bin:/bin" bash -c "printf 'budi\n%s\n%s\nn\n' '$PW' '$PW' | ADMIN_BASIC_STDIN=1 bash '$tmp/repo/scripts/admin-basic-auth.sh'" | grep -qF "ADMIN_BASIC_HASH='$H'" || fail "jalur docker"
echo "OK"
