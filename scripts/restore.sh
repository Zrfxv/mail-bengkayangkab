#!/usr/bin/env bash
# Pulihkan dari arsip backup. Pemakaian: scripts/restore.sh backups/mail-XXXX.tar.gz[.age|.gpg]
# Menimpa data saat ini. Stack dihentikan lalu dijalankan kembali.
# Arsip .age memerlukan kunci privat: RESTORE_AGE_IDENTITY=/jalur/kunci-privat.txt
# Arsip .gpg memakai kunci privat di keyring gpg pengguna yang menjalankan skrip.
# Arsip .tar.gz biasa (backup lama atau BACKUP_ALLOW_PLAIN=1) tetap didukung.
set -euo pipefail
umask 077
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cd "$ROOT_DIR"
file=${1:-}
[[ -f "$file" ]] || { echo "Pemakaian: $0 backups/mail-XXXX.tar.gz[.age|.gpg]" >&2; exit 1; }

case "$file" in
  *.tar.gz.age)
    command -v age >/dev/null || { echo "Perintah age tidak ditemukan." >&2; exit 1; }
    ident=${RESTORE_AGE_IDENTITY:-}
    [[ -n "$ident" && -f "$ident" ]] || { echo "Set RESTORE_AGE_IDENTITY ke berkas kunci privat age." >&2; exit 1; }
    decrypt() { age -d -i "$ident" "$file"; }
    ;;
  *.tar.gz.gpg)
    command -v gpg >/dev/null || { echo "Perintah gpg tidak ditemukan." >&2; exit 1; }
    decrypt() { gpg --batch --quiet --decrypt "$file"; }
    ;;
  *.tar.gz)
    decrypt() { cat "$file"; }
    ;;
  *) echo "Format arsip tidak dikenal: $file" >&2; exit 1 ;;
esac

# Periksa isi arsip dan tolak jalur berbahaya (mutlak atau mengandung "..") sebelum mengekstrak
listing=$(decrypt | tar -tzf -) || { echo "Arsip rusak atau tidak dapat didekripsi." >&2; exit 1; }
if grep -Eq '(^/|(^|/)\.\.(/|$))' <<<"$listing"; then
  echo "Arsip berisi jalur berbahaya. Dibatalkan." >&2; exit 1
fi
# Tautan simbolik atau keras yang menunjuk ke jalur mutlak atau memakai ".." dapat dipakai untuk menulis di luar
# folder proyek lewat entri berikutnya. Tautan relatif biasa tetap diizinkan.
verbose=$(decrypt | tar -tvzf -) || { echo "Arsip rusak atau tidak dapat didekripsi." >&2; exit 1; }
if grep -Eq '^[lh].* (->|link to) (/|.*\.\.)' <<<"$verbose"; then
  echo "Arsip berisi tautan berbahaya. Dibatalkan." >&2; exit 1
fi

if [[ "${FORCE:-0}" != "1" ]]; then
  read -r -p "Ini akan menimpa data dan config saat ini. Ketik YA untuk lanjut: " yn
  [[ "$yn" == "YA" ]] || { echo "Dibatalkan."; exit 1; }
fi
docker compose down 2>/dev/null || true
decrypt | tar -xzf - -C "$ROOT_DIR"
chmod 600 .env 2>/dev/null || true
# ADMIN_UID/ADMIN_GID dari .env hasil pemulihan (lingkungan yang sudah diekspor tetap menang)
_uid=${ADMIN_UID:-}; _gid=${ADMIN_GID:-}
load_env 2>/dev/null || true
[[ -n "$_uid" ]] && ADMIN_UID=$_uid
[[ -n "$_gid" ]] && ADMIN_GID=$_gid
mkdir -p data/certs
chmod 700 data/certs
chown -R 33:33 data/roundcube/db 2>/dev/null || true
# Panel admin: data/admin hanya untuk UID panel (nilai sama dengan scripts/setup.sh)
if [[ -d data/admin ]]; then
  chmod 700 data/admin
  chown -R "${ADMIN_UID:-10001}:${ADMIN_GID:-10001}" data/admin 2>/dev/null || true
fi
docker compose up -d
log "Pemulihan selesai. Jalankan scripts/sync-certs.sh jika sertifikat belum ada, lalu scripts/healthcheck.sh."
