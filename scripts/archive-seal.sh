#!/usr/bin/env bash
# Mengenkripsi arsip kotak surel yang masih polos (.tar.gz) di data/archive, lalu menghapus berkas polosnya.
# Dipakai bila arsip dibuat saat age/gpg belum ada di mailserver (ditandai "plain" di halaman Arsip & pembersihan).
# Pemakaian: sudo scripts/archive-seal.sh
#
# Penerima dibaca dari .env, sama seperti scripts/backup.sh (kunci PUBLIK, kunci privat tidak ada di server):
#   BACKUP_AGE_RECIPIENT=age1...        (disarankan; pasang paket "age")
#   BACKUP_GPG_RECIPIENT=ID_KUNCI_GPG   (alternatif)
# Berkas polos dihapus HANYA bila enkripsi berhasil dan hasilnya tidak kosong. Hasil ditulis ke .partial lalu
# di-mv, mode 0600. Aman dijalankan berulang kali.
# Untuk uji: ARCHIVE_SEAL_DIR (folder arsip), AGE_BIN, GPG_BIN.
set -euo pipefail
umask 077
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cd "$ROOT_DIR"
load_env
dir=${ARCHIVE_SEAL_DIR:-data/archive}
age_bin=${AGE_BIN:-age}
gpg_bin=${GPG_BIN:-gpg}
[[ -d "$dir" && ! -L "$dir" ]] || { echo "Folder arsip $dir tidak ada." >&2; exit 1; }

if [[ -n "${BACKUP_AGE_RECIPIENT:-}" ]]; then
  command -v "$age_bin" >/dev/null || { echo "Perintah age tidak ditemukan (apt install age)." >&2; exit 1; }
  [[ "$BACKUP_AGE_RECIPIENT" =~ ^age1[a-z0-9]+$ ]] || { echo "BACKUP_AGE_RECIPIENT bukan kunci publik age." >&2; exit 1; }
  ext=age
  encrypt() { "$age_bin" -r "$BACKUP_AGE_RECIPIENT"; }
elif [[ -n "${BACKUP_GPG_RECIPIENT:-}" ]]; then
  command -v "$gpg_bin" >/dev/null || { echo "Perintah gpg tidak ditemukan." >&2; exit 1; }
  [[ "$BACKUP_GPG_RECIPIENT" =~ ^[A-Za-z0-9@._+][A-Za-z0-9@._+-]{0,127}$ ]] || { echo "BACKUP_GPG_RECIPIENT tidak valid." >&2; exit 1; }
  ext=gpg
  encrypt() { "$gpg_bin" --batch --yes --trust-model always --encrypt --recipient "$BACKUP_GPG_RECIPIENT"; }
else
  echo "Isi BACKUP_AGE_RECIPIENT atau BACKUP_GPG_RECIPIENT di .env dahulu (lihat docs/PINDAH-SERVER.md)." >&2
  exit 1
fi

name_re='^[a-z0-9][a-z0-9.-]*__[a-z0-9][a-z0-9._-]*__[0-9]{8}-[0-9]{6}\.tar\.gz$'
done_n=0 fail_n=0
for f in "$dir"/*.tar.gz; do
  [[ -e "$f" || -L "$f" ]] || continue
  name=${f##*/}
  [[ "$name" =~ $name_re && -f "$f" && ! -L "$f" ]] || continue
  out="$f.$ext"
  [[ -e "$out" ]] && { echo "Dilewati (hasil sudah ada): $name.$ext" >&2; continue; }
  tmp="$out.partial"
  rm -f -- "$tmp"
  if encrypt <"$f" >"$tmp" && [[ -s "$tmp" ]]; then
    chmod 600 "$tmp"
    mv -f "$tmp" "$out"
    rm -f -- "$f"
    done_n=$((done_n + 1))
    log "Terenkripsi: $name.$ext"
  else
    rm -f -- "$tmp"
    fail_n=$((fail_n + 1))
    echo "GAGAL mengenkripsi $name, berkas polos dipertahankan." >&2
  fi
done
log "Selesai: $done_n dienkripsi, $fail_n gagal."
(( fail_n == 0 ))
