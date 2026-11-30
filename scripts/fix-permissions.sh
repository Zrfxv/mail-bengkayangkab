#!/usr/bin/env bash
# Memulihkan pemilik dan izin folder data. Hanya mengatur izin, tidak menyentuh docker.
# Aman dijalankan berulang kali (idempoten), rekursif setiap kali (di mailstore besar `chown -R data/mail-data` bisa lama). Wajib root: sudo scripts/fix-permissions.sh
# Dipakai setelah `chown -R` atau `chmod -R` yang salah, dan dipanggil oleh setup.sh.
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
cd "$ROOT_DIR"

# FIX_PERMISSIONS_TEST=1 hanya untuk scripts/tests (chown palsu di PATH); jangan dipakai di produksi.
[[ $EUID -eq 0 || ${FIX_PERMISSIONS_TEST:-} == 1 ]] || { echo "ERROR: jalankan dengan sudo: sudo scripts/fix-permissions.sh" >&2; exit 1; }

# Ambil ADMIN_UID/ADMIN_GID dari .env bila ada (lingkungan yang sudah diekspor tetap menang)
if [[ -f .env ]]; then
  _uid=${ADMIN_UID:-}; _gid=${ADMIN_GID:-}
  load_env 2>/dev/null || true
  [[ -n "$_uid" ]] && ADMIN_UID=$_uid
  [[ -n "$_gid" ]] && ADMIN_GID=$_gid
fi
admin_uid=${ADMIN_UID:-10001}
admin_gid=${ADMIN_GID:-10001}
# docker-mailserver v17: pengguna `docker` (vmail) memakai UID:GID 5000:5000
vmail_ids=${VMAIL_UID_GID:-5000:5000}
fail() { echo "ERROR: $*" >&2; exit 1; }

mkdir -p data/{mail-data,mail-state,mail-logs,usage,holdq/req,holdq/out,holdq/status,mailops/req,mailops/out,mailops/state,archive,pensiun,certs,caddy,roundcube/db,admin} backups migration/logs

# Panel admin: data/admin (admins.json, audit.log) hanya untuk UID panel. Folder 700, berkas 600.
chown -R "$admin_uid:$admin_gid" data/admin || fail "Gagal chown data/admin."
find data/admin -type d -exec chmod 700 {} +
find data/admin -type f -exec chmod 600 {} +

# Roundcube berjalan sebagai www-data (uid 33). Jangan pernah membuka izin ke semua pengguna.
chown -R 33:33 data/roundcube/db || fail "Gagal chown data/roundcube/db ke 33:33."

# Data yang dimiliki root: pemilik dipulihkan, mode yang sudah ada dipertahankan.
for d in data/caddy data/certs data/usage data/mail-logs backups migration/logs; do
  chown -R root:root "$d" || fail "Gagal chown $d."
done
chmod 700 data/certs backups migration/logs
# Laporan pemakaian ditulis mailserver (root), dibaca panel (UID lain), jadi folder harus 755.
chmod 755 data/usage

# Antrean tahan: panel menaruh permintaan di data/holdq/req (milik UID panel), mailserver (root) memprosesnya
# dan menulis laporan ke data/holdq/out (root, dibaca panel ro). Lihat config/dms/holdq-worker.sh.
chown root:root data/holdq data/holdq/out data/holdq/status || fail "Gagal chown data/holdq."
chown "$admin_uid:$admin_gid" data/holdq/req || fail "Gagal chown data/holdq/req."
chmod 755 data/holdq data/holdq/req data/holdq/out data/holdq/status

# Arsip dan pembersihan kotak surel: panel menaruh permintaan di data/mailops/req (milik UID panel) dan membaca laporan
# di data/mailops/out (root). data/mailops/state (catatan pekerjaan) dan data/archive (arsip surel) hanya root, 700,
# dan tidak dipasang ke panel. data/pensiun: status.tsv ditulis panel (mode 0600, tanpa NIP dan tanggal lahir utuh), dibaca root di mailserver.
# Lihat config/dms/mailops-worker.sh.
chown root:root data/mailops data/mailops/out data/mailops/state data/archive || fail "Gagal chown data/mailops."
chown "$admin_uid:$admin_gid" data/mailops/req data/pensiun || fail "Gagal chown data/mailops/req dan data/pensiun."
chmod 755 data/mailops data/mailops/req data/mailops/out data/pensiun
chmod 700 data/mailops/state data/archive

# Surel pengguna: dimiliki vmail (5000:5000). Mode tidak diubah (Dovecot mengaturnya).
chown -R "$vmail_ids" data/mail-data || fail "Gagal chown data/mail-data ke $vmail_ids."
# data/mail-state sengaja tidak diubah: DMS mengatur pemilik per-layanan sendiri saat start.

# Panel menulis postfix-accounts.cf, dovecot-quotas.cf, dan postfix-virtual.cf lewat berkas sementara
# di folder yang sama lalu rename. Itu butuh izin tulis pada FOLDER config/dms (bukan seluruh isinya).
# Bila setfacl ada, beri ACL khusus UID panel agar pemilik folder tidak berubah; bila tidak, chown folder
# (tanpa -R) ke UID panel. Isi folder, termasuk kunci DKIM, tidak diubah izinnya.
if command -v setfacl >/dev/null 2>&1 && setfacl -m "u:${admin_uid}:rwx" config/dms 2>/dev/null; then
  :
else
  chown "$admin_uid:$admin_gid" config/dms || fail "Gagal mengatur izin config/dms untuk panel admin."
fi

echo "Izin data dipulihkan (panel ${admin_uid}:${admin_gid}, vmail ${vmail_ids})."
