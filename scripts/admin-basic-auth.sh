#!/usr/bin/env bash
# Membuat hash bcrypt untuk lapisan basic auth opsional di host panel admin (ADMIN_BASIC_HASH di .env).
# Kata sandi dibaca dari terminal (tidak tampil dan tidak masuk riwayat shell atau daftar proses).
# Memakai biner `caddy` bila ada, selain itu `docker run` dengan image Caddy yang sama dengan docker-compose.yml.
# Pemakaian: scripts/admin-basic-auth.sh
# Hasil: dua baris untuk .env; skrip menawarkan menulisnya ke .env (konfirmasi y). Lalu: docker compose up -d caddy
# ADMIN_BASIC_STDIN=1 membaca semua isian dari stdin (untuk uji otomatis), tanpa syarat terminal.
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

if [[ "${ADMIN_BASIC_STDIN:-}" != 1 ]]; then
  [[ -t 0 ]] || { echo "Skrip ini interaktif: jalankan dari terminal." >&2; exit 1; }
fi
image=$(sed -n 's/^[[:space:]]*image:[[:space:]]*\(caddy:[^[:space:]]*\).*/\1/p' "$ROOT_DIR/docker-compose.yml" | head -n1)
image=${image:-caddy:2-alpine}

read -r -p "Nama pengguna basic auth [admin]: " user
user=${user:-admin}
[[ "$user" =~ ^[A-Za-z0-9._-]{1,32}$ ]] || { echo "Nama pengguna: huruf, angka, titik, garis bawah, strip (maks 32)." >&2; exit 1; }
read -r -s -p "Kata sandi basic auth (min 14 karakter): " pw; echo
read -r -s -p "Ulangi: " pw2; echo
[[ "$pw" == "$pw2" ]] || { echo "Kata sandi tidak sama." >&2; exit 1; }
(( ${#pw} >= 14 )) || { echo "Kata sandi minimal 14 karakter." >&2; exit 1; }

# `caddy hash-password` tanpa --plaintext membaca SATU baris dari stdin bila stdin bukan terminal
# (konfirmasi hanya diminta saat terminal), jadi sandi cukup dikirim sekali dan tidak muncul di argumen proses.
# stderr sengaja tidak disembunyikan agar galat caddy atau docker terlihat.
hash=""
if command -v caddy >/dev/null 2>&1; then
  hash=$(printf '%s\n' "$pw" | caddy hash-password --algorithm bcrypt) || hash=""
  [[ -n "$hash" ]] || echo "Biner caddy gagal membuat hash, mencoba lewat docker." >&2
fi
if [[ -z "$hash" ]]; then
  command -v docker >/dev/null 2>&1 || { echo "Perlu biner caddy atau docker." >&2; exit 1; }
  hash=$(printf '%s\n' "$pw" | docker run --rm -i "$image" caddy hash-password --algorithm bcrypt) \
    || { echo "docker run gagal (lihat pesan di atas)." >&2; exit 1; }
fi
unset pw pw2
hash=${hash//[$'\r\n']/}
[[ -n "$hash" ]] || { echo "caddy hash-password tidak menghasilkan keluaran." >&2; exit 1; }
[[ "$hash" =~ ^\$2[aby]\$[0-9]{2}\$.{53}$ ]] || { echo "Hash tidak valid (bukan bcrypt): $hash" >&2; exit 1; }

echo
echo "Tempel ke .env (kutip tunggal wajib, jangan diubah):"
echo "ADMIN_BASIC_USER=$user"
echo "ADMIN_BASIC_HASH='$hash'"
echo
read -r -p "Tulis dua baris ini ke $ROOT_DIR/.env sekarang (baris lama diganti)? [y/N] " yn || yn=""
if [[ "$yn" =~ ^[yY]$ ]]; then
  env_file="$ROOT_DIR/.env"
  [[ -f "$env_file" ]] || { echo ".env tidak ada. Jalankan scripts/setup.sh dahulu." >&2; exit 1; }
  tmp=$(mktemp "$env_file.XXXXXX")
  trap 'rm -f "$tmp"' EXIT
  grep -v -e '^ADMIN_BASIC_USER=' -e '^ADMIN_BASIC_HASH=' "$env_file" > "$tmp" || true
  printf 'ADMIN_BASIC_USER=%s\nADMIN_BASIC_HASH='"'"'%s'"'"'\n' "$user" "$hash" >> "$tmp"
  chmod 600 "$tmp"
  mv "$tmp" "$env_file"
  trap - EXIT
  echo ".env diperbarui (izin 600)."
fi
echo "Lalu: docker compose up -d caddy"
echo "Panel tetap meminta login dan 2FA sendiri. Menonaktifkan: kosongkan ADMIN_BASIC_HASH."
