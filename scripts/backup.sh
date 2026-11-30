#!/usr/bin/env bash
# Backup terenkripsi tanpa menghentikan layanan. Isi arsip (daftar lengkap dan alasannya: docs/PINDAH-SERVER.md):
#   .env, config/ (termasuk kunci DKIM), data/mail-data, data/mail-state (antrean Postfix termasuk antrean tahan,
#   state Rspamd dan ClamAV), data/roundcube, data/caddy (sertifikat), data/admin (panel), data/mailops (catatan
#   pembersihan dan masa tenggang), data/pensiun, dan data/archive (arsip kotak surel akun terhapus).
# Tidak disimpan karena dibuat ulang atau sementara: data/certs, data/usage, data/mail-logs, data/holdq.
# Pemakaian: scripts/backup.sh   (hasil: backups/mail-AAAAMMDD-JJMMSS.tar.gz.age atau .tar.gz.gpg)
# BACKUP_INCLUDE_ARCHIVE=0 di .env melewatkan data/archive (bawaan 1 = ikut). Arsip bisa besar, lihat docs/PINDAH-SERVER.md.
#
# Enkripsi memakai kunci PUBLIK, jadi server tidak menyimpan kunci pembuka backup:
#   BACKUP_AGE_RECIPIENT=age1...        (disarankan; pasang paket "age")
#   BACKUP_GPG_RECIPIENT=ID_KUNCI_GPG   (alternatif; kunci publik harus sudah diimpor ke keyring root)
# Kunci privat disimpan terpisah dan offline (lihat docs/PINDAH-SERVER.md).
# Arsip memuat BACKUP-INFO.txt (versi, commit git, tanggal) sebagai entri pertama; scripts/restore.sh menampilkannya.
# Tanpa penerima, backup ditolak. Untuk tetap membuat arsip tidak terenkripsi (tidak disarankan):
#   BACKUP_ALLOW_PLAIN=1
set -euo pipefail
umask 077
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cd "$ROOT_DIR"
load_env
keep=${BACKUP_RETENTION_DAYS:-14}
[[ "$keep" =~ ^[0-9]+$ ]] || { echo "BACKUP_RETENTION_DAYS harus angka." >&2; exit 1; }
incl_archive=${BACKUP_INCLUDE_ARCHIVE:-1}
[[ "$incl_archive" =~ ^[01]$ ]] || { echo "BACKUP_INCLUDE_ARCHIVE harus 0 atau 1." >&2; exit 1; }
mkdir -p backups
chmod 700 backups
stamp=$(date +%Y%m%d-%H%M%S)

if [[ -n "${BACKUP_AGE_RECIPIENT:-}" ]]; then
  command -v age >/dev/null || { echo "Perintah age tidak ditemukan (apt install age)." >&2; exit 1; }
  [[ "$BACKUP_AGE_RECIPIENT" =~ ^age1[a-z0-9]+$ ]] || { echo "BACKUP_AGE_RECIPIENT bukan kunci publik age." >&2; exit 1; }
  out="backups/mail-$stamp.tar.gz.age"
  encrypt() { age -r "$BACKUP_AGE_RECIPIENT"; }
elif [[ -n "${BACKUP_GPG_RECIPIENT:-}" ]]; then
  command -v gpg >/dev/null || { echo "Perintah gpg tidak ditemukan." >&2; exit 1; }
  out="backups/mail-$stamp.tar.gz.gpg"
  encrypt() { gpg --batch --yes --trust-model always --encrypt --recipient "$BACKUP_GPG_RECIPIENT"; }
elif [[ "${BACKUP_ALLOW_PLAIN:-0}" == "1" ]]; then
  echo "PERINGATAN: backup TIDAK terenkripsi (BACKUP_ALLOW_PLAIN=1). Berisi .env dan seluruh surel." >&2
  out="backups/mail-$stamp.tar.gz"
  encrypt() { cat; }
else
  echo "Backup ditolak: isi BACKUP_AGE_RECIPIENT atau BACKUP_GPG_RECIPIENT di .env (lihat docs/PINDAH-SERVER.md)." >&2
  exit 1
fi

# Tulis ke berkas sementara lalu ganti nama, agar backup setengah jadi tidak dianggap valid
tmp="$out.partial"
infodir=$(mktemp -d)
trap 'rm -f "$tmp"; rm -rf "$infodir"' EXIT
# tar keluar dengan kode 1 jika ada file berubah saat dibaca. Itu wajar untuk backup tanpa henti.
# pipefail dimatikan sementara karena kode keluar tar dan enkripsi diperiksa terpisah.
# data/admin baru ada setelah panel admin dipasang; lewati bila belum ada
# data/mailops (catatan pekerjaan dan masa tenggang pembersihan) dan data/pensiun ada sejak 1.1; lewati bila belum ada
paths=(.env config data/mail-data data/mail-state data/roundcube data/caddy)
for d in data/admin data/mailops data/pensiun; do [[ -d $d ]] && paths+=("$d"); done
if [[ "$incl_archive" == "1" ]]; then
  [[ -d data/archive ]] && paths+=(data/archive)
else
  echo "PERINGATAN: data/archive TIDAK ikut backup (BACKUP_INCLUDE_ARCHIVE=0). Arsip kotak surel akun terhapus tidak akan pulih." >&2
fi
# Catatan versi: entri pertama arsip, agar restore.sh dapat membacanya tanpa membaca seluruh arsip
commit=$(git -C "$ROOT_DIR" rev-parse HEAD 2>/dev/null || echo tidak-diketahui)
{
  echo "version=$(tr -d '[:space:]' < "$ROOT_DIR/VERSION" 2>/dev/null || echo tidak-diketahui)"
  echo "commit=$commit"
  echo "created=$(date -Is)"
  echo "host=$(uname -n)"
  echo "include_archive=$incl_archive"
  echo "paths=${paths[*]}"
} > "$infodir/BACKUP-INFO.txt"
set +e
tar --warning=no-file-changed -czf - -C "$infodir" BACKUP-INFO.txt -C "$ROOT_DIR" "${paths[@]}" | encrypt > "$tmp"
rc=("${PIPESTATUS[@]}")
set -e
if (( rc[0] > 1 || rc[1] != 0 )); then
  echo "Backup gagal (tar rc=${rc[0]}, enkripsi rc=${rc[1]})" >&2
  exit 1
fi
chmod 600 "$tmp"
mv -f "$tmp" "$out"
trap - EXIT
log "Backup selesai: $out ($(du -h "$out" | cut -f1))"

find backups -maxdepth 1 -name 'mail-*.tar.gz*' -mtime +"$keep" -print -delete
