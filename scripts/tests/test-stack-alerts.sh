#!/usr/bin/env bash
# Menguji config/dms/stack-alerts.sh: peringatan disk, backup kedaluwarsa, pengulangan, dan pemulihan.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fail() { echo "GAGAL: $*" >&2; exit 1; }
mkdir -p "$tmp/backups"
cat >"$tmp/fakemail" <<EOS
#!/usr/bin/env bash
cat >>"$tmp/outbox"; echo "=====" >>"$tmp/outbox"
EOS
chmod +x "$tmp/fakemail"
export SENDMAIL="$tmp/fakemail" ADMIN_EMAIL=admin@x.go.id MAIL_HOSTNAME=mail.x.go.id \
  ALERT_BACKUP_DIR="$tmp/backups" ALERT_STATE_DIR="$tmp/state" ALERT_CERT_FILE="$tmp/none.pem" ALERT_DISK_PCT_OVERRIDE=10
run() { ALERT_NOW=$1 bash "$here/config/dms/stack-alerts.sh"; }
count() { { grep -c "^Subject: $1" "$tmp/outbox" 2>/dev/null || true; } | head -n1; }
T=1000000

# Pemantauan baru mulai: belum ada backup tapi belum lewat batas, tidak ada surel
run $T; [[ ! -s "$tmp/outbox" ]] || fail "surel terlalu dini"
# Lewat 48 jam tanpa backup: satu peringatan
run $((T + 49*3600)); [[ "$(count '\[mail.x.go.id\] PERINGATAN: backup')" == 1 ]] || fail "peringatan backup"
grep -q '^To: admin@x.go.id' "$tmp/outbox" || fail "penerima"
# Diulang sebelum 24 jam: diam
run $((T + 60*3600)); [[ "$(count '\[mail.x.go.id\] PERINGATAN: backup')" == 1 ]] || fail "pengulangan terlalu cepat"
# Setelah 24 jam: diulang
run $((T + 74*3600)); [[ "$(count '\[mail.x.go.id\] PERINGATAN: backup')" == 2 ]] || fail "pengulangan setelah 24 jam"
# Backup baru muncul: surel pemulihan
now=$(date +%s); touch "$tmp/backups/mail-20990101-000000.tar.gz.age"
run "$now"; [[ "$(count '\[mail.x.go.id\] Pulih: backup')" == 1 ]] || fail "pemulihan backup"
# Berkas .partial tidak dihitung
rm "$tmp/backups/mail-"*; touch "$tmp/backups/mail-x.tar.gz.age.partial"
[[ -z "$(ls "$tmp/backups"/mail-*.tar.gz* | grep -v partial || true)" ]] || fail "setup"
run $((now + 200*3600)); [[ "$(count '\[mail.x.go.id\] PERINGATAN: backup')" == 3 ]] || fail "partial dihitung"
# Backup dimatikan
: >"$tmp/outbox"; rm -rf "$tmp/state"
ALERT_BACKUP_MAX_HOURS=0 run $((now + 900*3600)); [[ ! -s "$tmp/outbox" ]] || fail "backup=0 harus diam"

# Disk
: >"$tmp/outbox"; rm -rf "$tmp/state"
ALERT_BACKUP_MAX_HOURS=0 ALERT_DISK_PCT_OVERRIDE=91 run $T
[[ "$(count '\[mail.x.go.id\] PERINGATAN: disk')" == 1 ]] || fail "peringatan disk"
grep -q '91%' "$tmp/outbox" || fail "persen disk"
ALERT_BACKUP_MAX_HOURS=0 ALERT_DISK_PCT_OVERRIDE=50 run $((T + 60))
[[ "$(count '\[mail.x.go.id\] Pulih: disk')" == 1 ]] || fail "pemulihan disk"
# Nilai sampah memakai bawaan 85
: >"$tmp/outbox"
ALERT_BACKUP_MAX_HOURS=0 ALERT_DISK_PERCENT='abc;rm' ALERT_DISK_PCT_OVERRIDE=86 run $((T + 120))
[[ "$(count '\[mail.x.go.id\] PERINGATAN: disk')" == 1 ]] || fail "bawaan 85"
# Dimatikan
: >"$tmp/outbox"; rm -rf "$tmp/state"
ALERTS_ENABLED=0 ALERT_DISK_PCT_OVERRIDE=99 run $T; [[ ! -s "$tmp/outbox" ]] || fail "ALERTS_ENABLED=0"
# ADMIN_EMAIL tidak valid (injeksi header): tidak mengirim
ADMIN_EMAIL=$'a@x.go.id\nBcc: z@evil.com' ALERT_DISK_PCT_OVERRIDE=99 run $T 2>/dev/null; [[ ! -s "$tmp/outbox" ]] || fail "injeksi header"

# Sertifikat (hanya bila openssl ada)
if command -v openssl >/dev/null; then
  openssl req -x509 -newkey rsa:2048 -nodes -keyout "$tmp/k.pem" -out "$tmp/c.pem" -days 3 -subj /CN=x 2>/dev/null
  : >"$tmp/outbox"; rm -rf "$tmp/state"
  ALERT_CERT_FILE="$tmp/c.pem" ALERT_BACKUP_MAX_HOURS=0 run $T
  [[ "$(count '\[mail.x.go.id\] PERINGATAN: sertifikat')" == 1 ]] || fail "peringatan sertifikat"
else
  echo "LEWATI pemeriksaan sertifikat: openssl tidak ada"
fi
echo "OK test-stack-alerts"
