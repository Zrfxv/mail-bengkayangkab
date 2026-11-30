#!/bin/bash
# Satu putaran sinkronisasi sertifikat: menyalin sertifikat hasil Caddy ke /certs (host: data/certs) yang dipakai
# Postfix dan Dovecot, lalu memuat ulang keduanya bila berubah. Dijalankan tiap 10 menit oleh loop di
# user-patches.sh (kontainer mailserver, root), jadi perpanjangan Let's Encrypt tidak butuh cron di host.
# scripts/sync-certs.sh (manual) tetap berfungsi dan menulis ke tempat yang sama.
#
# Aturan pemilihan sama dengan scripts/sync-certs.sh: utamakan sertifikat ACME; sertifikat "local" (self-signed)
# hanya dipakai bila CADDY_TLS=internal. Sertifikat dan kunci harus berpasangan (kunci publik sama) sebelum disalin,
# dan penyalinan memakai berkas sementara + rename agar Postfix/Dovecot tidak pernah membaca berkas setengah jadi.
# Pengaturan lewat lingkungan (untuk uji): CERTSYNC_BASE, CERTSYNC_DEST, CERTSYNC_RELOAD.
set -u
umask 077
BASE=${CERTSYNC_BASE:-/caddy-data/caddy/certificates}
DEST=${CERTSYNC_DEST:-/certs}
HOST=${MAIL_HOSTNAME:-${OVERRIDE_HOSTNAME:-}}
RELOAD=${CERTSYNC_RELOAD:-postfix reload; doveadm reload}
[[ "$HOST" =~ ^[A-Za-z0-9.-]+$ ]] || { echo "cert-sync: MAIL_HOSTNAME tidak valid atau kosong" >&2; exit 1; }
[[ -d "$BASE" ]] || { echo "cert-sync: $BASE belum ada (Caddy belum membuat sertifikat)" >&2; exit 1; }
[[ -d "$DEST" && -w "$DEST" ]] || { echo "cert-sync: $DEST tidak dapat ditulis" >&2; exit 1; }

crt=$(find "$BASE" -type f -path "*/acme-*/*" -name "$HOST.crt" 2>/dev/null | sort | head -1)
if [[ -z "$crt" ]]; then
  if [[ "${CADDY_TLS:-internal}" != "internal" ]]; then
    echo "cert-sync: sertifikat Let's Encrypt untuk $HOST belum ada, sertifikat self-signed tidak disalin" >&2
    exit 1
  fi
  crt=$(find "$BASE" -type f -name "$HOST.crt" 2>/dev/null | sort | head -1)
fi
[[ -n "$crt" ]] || { echo "cert-sync: sertifikat untuk $HOST belum ada" >&2; exit 1; }
key="${crt%.crt}.key"
[[ -f "$key" ]] || { echo "cert-sync: kunci $key tidak ada" >&2; exit 1; }

# Pasangan harus cocok dan sertifikat harus terbaca; jangan pernah menimpa sertifikat yang sedang dipakai dengan sampah
if command -v openssl >/dev/null 2>&1; then
  p1=$(openssl x509 -in "$crt" -noout -pubkey 2>/dev/null | openssl sha256 2>/dev/null)
  p2=$(openssl pkey -in "$key" -pubout 2>/dev/null | openssl sha256 2>/dev/null)
  if [[ -z "$p1" || "$p1" != "$p2" ]]; then
    echo "cert-sync: sertifikat tidak terbaca atau tidak berpasangan dengan kunci, dilewati" >&2
    exit 1
  fi
fi

changed=0
for pair in "$crt:fullchain.pem:644" "$key:privkey.pem:600"; do
  IFS=: read -r src name mode <<<"$pair"
  if ! cmp -s "$src" "$DEST/$name"; then
    tmp="$DEST/.$name.tmp.$$"
    if cp "$src" "$tmp" && chmod "$mode" "$tmp" && mv -f "$tmp" "$DEST/$name"; then
      changed=1
    else
      rm -f "$tmp"; echo "cert-sync: gagal menulis $DEST/$name" >&2; exit 1
    fi
  fi
done
if (( changed )); then
  echo "cert-sync: sertifikat diperbarui"
  bash -c "$RELOAD" >/dev/null 2>&1 || echo "cert-sync: reload layanan gagal, restart kontainer bila perlu" >&2
fi
exit 0
