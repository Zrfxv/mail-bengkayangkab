#!/usr/bin/env bash
# Pulihkan dari arsip backup. Pemakaian: scripts/restore.sh backups/mail-XXXX.tar.gz[.age|.gpg]
# Menimpa data saat ini. Stack dihentikan lalu dijalankan kembali. Wajib root (sudo), karena pemilik folder data dipulihkan
# lewat scripts/fix-permissions.sh. Berjalan juga di server baru yang repo-nya baru di-clone (folder data/ belum ada).
# Sebaiknya checkout versi yang sama dengan backup lebih dulu (versinya dicetak dari BACKUP-INFO.txt di dalam arsip),
# karena config/ dari backup menimpa config/ repo. Lihat docs/PINDAH-SERVER.md.
# Arsip .age memerlukan kunci privat: RESTORE_AGE_IDENTITY=/jalur/kunci-privat.txt
# Arsip .gpg memakai kunci privat di keyring gpg pengguna yang menjalankan skrip.
# Arsip .tar.gz biasa (backup lama atau BACKUP_ALLOW_PLAIN=1) tetap didukung.
set -euo pipefail
umask 077
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cd "$ROOT_DIR"
file=${1:-}
# FIX_PERMISSIONS_TEST=1 hanya untuk scripts/tests; jangan dipakai di produksi.
[[ $EUID -eq 0 || ${FIX_PERMISSIONS_TEST:-} == 1 ]] || { echo "ERROR: jalankan dengan sudo (pemilik folder data dipulihkan oleh fix-permissions.sh)." >&2; exit 1; }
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

# Versi backup (BACKUP-INFO.txt adalah entri pertama arsip; arsip lama tidak punya)
info=$(decrypt | tar -xzOf - --occurrence BACKUP-INFO.txt 2>/dev/null | head -c 2000 || true)
if [[ -n "$info" ]]; then
  echo "Isi BACKUP-INFO.txt:"; sed 's/^/  /' <<<"$info" | grep -E '^  (version|commit|created|host|include_archive)='
  bver=$(sed -n 's/^version=//p' <<<"$info" | head -1)
  cver=$(tr -d '[:space:]' < "$ROOT_DIR/VERSION" 2>/dev/null || true)
  if [[ -n "$bver" && "$bver" != "$cver" ]]; then
    echo "PERINGATAN: versi backup ($bver) berbeda dengan versi repo ini (${cver:-tidak diketahui}). config/ dari backup akan menimpa config/ repo." >&2
    echo "  Disarankan batalkan, lalu: git checkout v$bver, restore, baru upgrade (docs/PINDAH-SERVER.md)." >&2
  fi
else
  echo "Arsip tidak memuat BACKUP-INFO.txt (backup dibuat sebelum 1.1.3): versi tidak diketahui."
fi

if [[ "${FORCE:-0}" != "1" ]]; then
  read -r -p "Ini akan menimpa data dan config saat ini. Ketik YA untuk lanjut: " yn
  [[ "$yn" == "YA" ]] || { echo "Dibatalkan."; exit 1; }
fi
docker compose down 2>/dev/null || true
decrypt | tar -xzf - -C "$ROOT_DIR" --exclude=BACKUP-INFO.txt
chmod 600 .env 2>/dev/null || true
# ADMIN_UID/ADMIN_GID dari .env hasil pemulihan (lingkungan yang sudah diekspor tetap menang)
_uid=${ADMIN_UID:-}; _gid=${ADMIN_GID:-}
load_env 2>/dev/null || true
[[ -n "$_uid" ]] && ADMIN_UID=$_uid
[[ -n "$_gid" ]] && ADMIN_GID=$_gid
# Pemilik dan izin semua folder data (folder yang belum ada dibuat). Memakai ADMIN_UID/ADMIN_GID dari .env.
"$ROOT_DIR/scripts/fix-permissions.sh"
# Mailserver membutuhkan data/certs/fullchain.pem saat start. Salin dari data/caddy yang dipulihkan.
if "$ROOT_DIR/scripts/sync-certs.sh"; then
  docker compose up -d --build
  log "Pemulihan selesai. Jalankan scripts/healthcheck.sh."
else
  # Sertifikat tidak ada di backup: jalankan Caddy dahulu agar menerbitkannya, mailserver menyusul (sama seperti setup.sh)
  docker compose up -d --build --no-deps roundcube admin caddy
  log "Pemulihan selesai, tetapi sertifikat belum ada. Mailserver BELUM dijalankan."
  log "Setelah Caddy mendapat sertifikat (docker compose logs caddy): scripts/sync-certs.sh && docker compose up -d && scripts/healthcheck.sh"
fi
