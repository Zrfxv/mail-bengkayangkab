#!/usr/bin/env bash
# Menguji config/dms/cert-sync.sh (loop sinkronisasi sertifikat dalam mailserver) dengan folder Caddy palsu.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fail() { echo "GAGAL: $*" >&2; exit 1; }
base="$tmp/certificates"; dest="$tmp/certs"; mkdir -p "$dest"
export CERTSYNC_BASE="$base" CERTSYNC_DEST="$dest" MAIL_HOSTNAME=mail.x.go.id CERTSYNC_RELOAD="echo x >>$tmp/reloads"
run() { bash "$here/config/dms/cert-sync.sh"; }
reloads() { [[ -f "$tmp/reloads" ]] && wc -l <"$tmp/reloads" || echo 0; }

# Belum ada folder Caddy
rm -rf "$base"; run 2>/dev/null && fail "harus gagal tanpa folder Caddy"
mkdir -p "$base/local" "$base/acme-v02.api.letsencrypt.org-directory/mail.x.go.id"
# Mode internal: sertifikat local dipakai
echo LOCALCERT >"$base/local/mail.x.go.id.crt"; echo LOCALKEY >"$base/local/mail.x.go.id.key"
CADDY_TLS=internal run
[[ "$(cat "$dest/fullchain.pem")" == LOCALCERT ]] || fail "salinan local"
[[ "$(stat -c %a "$dest/privkey.pem")" == 600 ]] || fail "mode privkey"
[[ "$(reloads)" == 1 ]] || fail "reload setelah perubahan pertama"
# Tanpa perubahan: tidak reload
CADDY_TLS=internal run; [[ "$(reloads)" == 1 ]] || fail "reload tanpa perubahan"
# Mode ACME tanpa sertifikat ACME: self-signed tidak boleh disalin
if CADDY_TLS=admin@x.go.id run 2>/dev/null; then fail "ACME mode harus menolak sertifikat local"; fi
[[ "$(cat "$dest/fullchain.pem")" == LOCALCERT ]] || fail "berkas lama tertimpa"
# ACME tersedia: diutamakan dan menggantikan
a="$base/acme-v02.api.letsencrypt.org-directory/mail.x.go.id"
echo ACMECERT >"$a/mail.x.go.id.crt"; echo ACMEKEY >"$a/mail.x.go.id.key"
CADDY_TLS=admin@x.go.id run
[[ "$(cat "$dest/fullchain.pem")" == ACMECERT && "$(cat "$dest/privkey.pem")" == ACMEKEY ]] || fail "salinan ACME"
[[ "$(reloads)" == 2 ]] || fail "reload setelah perpanjangan"
[[ -z "$(ls -A "$dest" | grep '^\.' || true)" ]] || fail "berkas sementara tertinggal"
# Hostname berbahaya ditolak
MAIL_HOSTNAME='a/../b' run 2>/dev/null && fail "hostname tidak valid lolos"
echo "OK test-cert-sync"
