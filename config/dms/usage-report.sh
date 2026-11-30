#!/bin/bash
# Dijalankan cron di kontainer mailserver (dipasang user-patches.sh). Menulis ukuran tiap kotak surel
# ke /var/mail/usage-report.tsv, yang dibaca panel admin (mount ro, tanpa izin ke isi surel).
# Format: domain/lokal<TAB>byte. Berkas ditulis atomik dan dapat dibaca semua pengguna.
set -u
BASE=/var/mail
OUT="$BASE/usage-report.tsv"
TMP="$(mktemp "$BASE/.usage-report.XXXXXX")" || exit 1
trap 'rm -f "$TMP"' EXIT
for d in "$BASE"/*/*/; do
  [[ -d "$d" ]] || continue
  rel="${d#"$BASE"/}"; rel="${rel%/}"
  [[ "$rel" =~ ^[A-Za-z0-9.-]+/[A-Za-z0-9._%+-]+$ ]] || continue
  size="$(du -sb "$d" 2>/dev/null | cut -f1)"
  [[ "$size" =~ ^[0-9]+$ ]] && printf '%s\t%s\n' "$rel" "$size" >>"$TMP"
done
chmod 0644 "$TMP"
mv -f "$TMP" "$OUT"
trap - EXIT
