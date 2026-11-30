#!/usr/bin/env bash
# Membuat hash bcrypt untuk lapisan basic auth opsional di host panel admin (ADMIN_BASIC_HASH di .env).
# Kata sandi dibaca dari terminal (tidak tampil dan tidak masuk riwayat shell atau daftar proses).
# Memakai biner `caddy` bila ada, selain itu `docker run` dengan image Caddy yang sama dengan docker-compose.yml.
# Pemakaian: scripts/admin-basic-auth.sh
# Hasil: dua baris untuk ditempel ke .env. Lalu: docker compose up -d caddy
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[[ -t 0 ]] || { echo "Skrip ini interaktif: jalankan dari terminal." >&2; exit 1; }
image=$(sed -n 's/^[[:space:]]*image:[[:space:]]*\(caddy:[^[:space:]]*\).*/\1/p' "$ROOT_DIR/docker-compose.yml" | head -n1)
image=${image:-caddy:2-alpine}

read -r -p "Nama pengguna basic auth [admin]: " user
user=${user:-admin}
[[ "$user" =~ ^[A-Za-z0-9._-]{1,32}$ ]] || { echo "Nama pengguna: huruf, angka, titik, garis bawah, strip (maks 32)." >&2; exit 1; }
read -r -s -p "Kata sandi basic auth (min 14 karakter): " pw; echo
read -r -s -p "Ulangi: " pw2; echo
[[ "$pw" == "$pw2" ]] || { echo "Kata sandi tidak sama." >&2; exit 1; }
(( ${#pw} >= 14 )) || { echo "Kata sandi minimal 14 karakter." >&2; exit 1; }

# `caddy hash-password` membaca dari stdin bila bukan terminal, jadi sandi tidak muncul di argumen proses.
if command -v caddy >/dev/null 2>&1; then
  hash=$(printf '%s\n%s\n' "$pw" "$pw" | caddy hash-password --algorithm bcrypt 2>/dev/null) || hash=""
fi
if [[ -z "${hash:-}" ]]; then
  command -v docker >/dev/null 2>&1 || { echo "Perlu biner caddy atau docker." >&2; exit 1; }
  hash=$(printf '%s\n%s\n' "$pw" "$pw" | docker run --rm -i "$image" caddy hash-password --algorithm bcrypt)
fi
unset pw pw2
[[ "$hash" =~ ^\$2[aby]\$[0-9]{2}\$.{53}$ ]] || { echo "Hash tidak valid: $hash" >&2; exit 1; }

echo
echo "Tempel ke .env (kutip tunggal wajib, jangan diubah):"
echo "ADMIN_BASIC_USER=$user"
echo "ADMIN_BASIC_HASH='$hash'"
echo
echo "Lalu: docker compose up -d caddy"
echo "Panel tetap meminta login dan 2FA sendiri. Menonaktifkan: kosongkan ADMIN_BASIC_HASH."
