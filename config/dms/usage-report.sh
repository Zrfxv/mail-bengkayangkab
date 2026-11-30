#!/bin/bash
# Dijalankan berkala oleh user-patches.sh di kontainer mailserver. Menulis ukuran tiap kotak surel ke
# /var/usage/usage-report.tsv, yang dibaca panel admin (mount ro, tanpa izin ke isi surel).
# Folder /var/usage (host: data/usage) sengaja terpisah dari /var/mail: izin dan pemilik /var/mail
# diatur DMS/Dovecot (vmail), sehingga panel (UID 10001) bisa gagal membaca berkas di sana.
# Format: baris awal "#generated<TAB>epoch", lalu "domain/lokal<TAB>byte" per kotak surel.
# Akun di postfix-accounts.cf yang belum punya folder surel ditulis 0 (belum pernah menerima surel).
# Berkas ditulis atomik dan dapat dibaca semua pengguna. Galat terakhir ada di usage-report.err.
set -u
BASE=${USAGE_MAIL_DIR:-/var/mail}
OUT_DIR=${USAGE_REPORT_DIR:-/var/usage}
ACCOUNTS=${USAGE_ACCOUNTS_FILE:-/tmp/docker-mailserver/postfix-accounts.cf}
OUT="$OUT_DIR/usage-report.tsv"
mkdir -p "$OUT_DIR" && chmod 0755 "$OUT_DIR" || exit 1
exec 2>"$OUT_DIR/usage-report.err"
chmod 0644 "$OUT_DIR/usage-report.err"
TMP="$(mktemp "$OUT_DIR/.usage-report.XXXXXX")" || exit 1
trap 'rm -f "$TMP"' EXIT
declare -A seen=()
printf '#generated\t%s\n' "$(date +%s)" >"$TMP"
for d in "$BASE"/*/*/; do
  [[ -d "$d" ]] || continue
  rel="${d#"$BASE"/}"; rel="${rel%/}"
  [[ "$rel" =~ ^[A-Za-z0-9.-]+/[A-Za-z0-9._%+-]+$ ]] || continue
  size="$(du -sb "$d" 2>/dev/null | cut -f1)"  # galat du (berkas hilang saat dipindai) wajar di Maildir hidup
  if [[ "$size" =~ ^[0-9]+$ ]]; then
    printf '%s\t%s\n' "$rel" "$size" >>"$TMP"
    seen["$rel"]=1
  else
    echo "du gagal untuk $rel" >&2
  fi
done
if [[ -r "$ACCOUNTS" ]]; then
  while IFS='|' read -r email _; do
    [[ "$email" =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+$ ]] || continue
    rel="${email#*@}/${email%@*}"
    [[ -n "${seen[$rel]:-}" ]] || printf '%s\t0\n' "$rel" >>"$TMP"
  done <"$ACCOUNTS"
fi
chmod 0644 "$TMP"
mv -f "$TMP" "$OUT"
trap - EXIT
