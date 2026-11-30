#!/usr/bin/env bash
# Backup terenkripsi tanpa menghentikan layanan: data surel, state, konfigurasi, .env, DKIM, DB Roundcube, data panel admin (data/admin).
# Pemakaian: scripts/backup.sh   (hasil: backups/mail-AAAAMMDD-JJMMSS.tar.gz.age atau .tar.gz.gpg)
#
# Enkripsi memakai kunci PUBLIK, jadi server tidak menyimpan kunci pembuka backup:
#   BACKUP_AGE_RECIPIENT=age1...        (disarankan; pasang paket "age")
#   BACKUP_GPG_RECIPIENT=ID_KUNCI_GPG   (alternatif; kunci publik harus sudah diimpor ke keyring root)
# Kunci privat disimpan terpisah dan offline (lihat docs/PINDAH-SERVER.md).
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
trap 'rm -f "$tmp"' EXIT
# tar keluar dengan kode 1 jika ada file berubah saat dibaca. Itu wajar untuk backup tanpa henti.
# pipefail dimatikan sementara karena kode keluar tar dan enkripsi diperiksa terpisah.
# data/admin baru ada setelah panel admin dipasang; lewati bila belum ada
paths=(.env config data/mail-data data/mail-state data/roundcube data/caddy)
[[ -d data/admin ]] && paths+=(data/admin)
set +e
tar --warning=no-file-changed -czf - "${paths[@]}" | encrypt > "$tmp"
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
