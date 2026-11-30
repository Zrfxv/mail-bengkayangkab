#!/usr/bin/env bash
# Menguji config/dms/lastlogin-report.sh dengan mail.log palsu: Dovecot 2.3 dan 2.4, POP3, Postfix SASL,
# huruf besar, baris sampah dan injeksi, inkremental, log terpotong, penggabungan, #since, LASTLOGIN_COLLECT=0.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fail() { echo "GAGAL: $*" >&2; exit 1; }
export LASTLOGIN_LOG="$tmp/mail.log" USAGE_REPORT_DIR="$tmp/usage"
run() { LASTLOGIN_NOW=$1 bash "$here/config/dms/lastlogin-report.sh"; }
tsv="$tmp/usage/last-login.tsv"
val() { awk -F'\t' -v k="$1" '$1==k{print $2}' "$tsv"; }
ep() { date -d "$1" +%s; }
H="mail.x.go.id"

cat >"$LASTLOGIN_LOG" <<EOL
2026-11-01T08:00:00.100000+07:00 $H dovecot: imap-login: Login: user=<lama23@x.go.id>, method=PLAIN, rip=1.2.3.4, lip=5.6.7.8, TLS
2026-11-02T09:00:00.100000+07:00 $H dovecot: imap-login: Logged in: user=<baru24@x.go.id>, method=PLAIN, rip=1.2.3.4, lip=5.6.7.8, TLS
2026-11-03T09:00:00.100000+07:00 $H dovecot: pop3-login: Login: user=<pop@x.go.id>, method=PLAIN, rip=1.2.3.4
2026-11-04T09:00:00.100000+07:00 $H postfix/submission/smtpd[123]: ABC123: client=u[1.2.3.4], sasl_method=PLAIN, sasl_username=kirim@x.go.id
2026-11-05T09:00:00.100000+07:00 $H dovecot: imap-login: Logged in: user=<BESAR@X.Go.Id>, method=PLAIN, rip=1.2.3.4
2026-11-06T09:00:00.100000+07:00 $H dovecot: imap-login: Logged in: user=<a/../b@x.go.id>, method=PLAIN
2026-11-06T09:00:01.100000+07:00 $H dovecot: imap-login: Logged in: user=<spasi sini@x.go.id>, method=PLAIN
2026-11-06T09:00:02.100000+07:00 $H dovecot: imap-login: Logged in: user=<tanpa-domain>, method=PLAIN
2026-11-06T09:00:03.100000+07:00 $H dovecot: imap-login: Disconnected: user=<diskon@x.go.id>, rip=1.2.3.4
2026-11-06T09:00:04.100000+07:00 $H dovecot: auth-worker: Login: user=<salah@x.go.id>
2026-11-06T09:00:05.100000+07:00 $H postfix/smtpd[9]: connect from unknown HELO imap-login: Logged in: user=<injeksi@x.go.id>, x
2026-11-06T09:00:06.100000+07:00 $H postfix/smtpd[9]: NOQUEUE: client=u[1.2.3.4], helo=<sasl_username=suntik@x.go.id>
sampah tanpa stempel Logged in: user=<sampah@x.go.id>
2026-11-07T10:00:00.100000+07:00 $H dovecot: imap-login: Logged in: user=<baru24@x.go.id>, method=PLAIN, rip=1.2.3.4
EOL
T0=$(ep 2026-11-30T12:00:00+07:00)
run "$T0"
[[ "$(stat -c %a "$tsv")" == 644 ]] || fail "mode tsv"
head -n1 "$tsv" | grep -qx "#generated	$T0" || fail "#generated"
sed -n 2p "$tsv" | grep -qx "#since	$(ep 2026-11-01T08:00:00+07:00)" || fail "#since $(sed -n 2p "$tsv")"
[[ "$(val lama23@x.go.id)" == "$(ep 2026-11-01T08:00:00+07:00)" ]] || fail "Login: (2.3)"
[[ "$(val baru24@x.go.id)" == "$(ep 2026-11-07T10:00:00+07:00)" ]] || fail "Logged in: (2.4) terbaru menang"
[[ "$(val pop@x.go.id)" == "$(ep 2026-11-03T09:00:00+07:00)" ]] || fail "pop3"
[[ "$(val kirim@x.go.id)" == "$(ep 2026-11-04T09:00:00+07:00)" ]] || fail "sasl_username"
[[ "$(val besar@x.go.id)" == "$(ep 2026-11-05T09:00:00+07:00)" ]] || fail "huruf kecil"
for bad in diskon salah injeksi suntik sampah tanpa; do ! grep -q "$bad" "$tsv" || fail "memuat $bad"; done
! grep -q "spasi\|\.\./" "$tsv" || fail "email tak valid masuk"
# Hanya baris data dan dua penanda
bad=$(awk -F'\t' 'NR>2 && ($1 !~ /^[a-z0-9._%+-]+@[a-z0-9.-]+$/ || $2 !~ /^[0-9]+$/)' "$tsv" | wc -l)
[[ "$bad" == 0 ]] || fail "baris tak valid di tsv"
[[ "$(stat -c %a "$tmp/usage/.last-login.state")" == 600 ]] || fail "mode state"

# Inkremental: baris baru dibaca, baris setengah (tanpa newline) ditunda
printf '%s\n' "2026-11-20T08:00:00+07:00 $H dovecot: imap-login: Logged in: user=<lama23@x.go.id>, method=PLAIN" >>"$LASTLOGIN_LOG"
printf '%s' "2026-11-21T08:00:00+07:00 $H dovecot: imap-login: Logged in: user=<setengah@x.go.id>, meth" >>"$LASTLOGIN_LOG"
run $((T0 + 300))
[[ "$(val lama23@x.go.id)" == "$(ep 2026-11-20T08:00:00+07:00)" ]] || fail "inkremental"
[[ -z "$(val setengah@x.go.id)" ]] || fail "baris setengah diproses"
printf '%s\n' "od=PLAIN" >>"$LASTLOGIN_LOG"
run $((T0 + 600))
[[ "$(val setengah@x.go.id)" == "$(ep 2026-11-21T08:00:00+07:00)" ]] || fail "baris setengah dilengkapi"
sed -n 2p "$tsv" | grep -qx "#since	$(ep 2026-11-01T08:00:00+07:00)" || fail "#since berubah"

# logrotate copytruncate: mail.log.1 menyimpan salinan lama, mail.log mulai kosong; hasil lama bertahan
cp "$LASTLOGIN_LOG" "$LASTLOGIN_LOG.1"
printf '%s\n' "2026-11-25T08:00:00+07:00 $H dovecot: imap-login: Logged in: user=<barusetelah@x.go.id>, method=PLAIN" >"$LASTLOGIN_LOG"
run $((T0 + 900))
[[ "$(val barusetelah@x.go.id)" == "$(ep 2026-11-25T08:00:00+07:00)" ]] || fail "setelah terpotong"
[[ "$(val pop@x.go.id)" == "$(ep 2026-11-03T09:00:00+07:00)" ]] || fail "hasil lama hilang setelah rotasi"
# Terpotong tetapi sudah lebih panjang dari offset lama: tanda awal berkas berubah
{ for i in $(seq 1 40); do echo "2026-12-0$((i % 9 + 1))T08:00:00+07:00 $H dovecot: imap-login: Logged in: user=<ramai@x.go.id>, method=PLAIN, rip=1.2.3.4, lip=5.6.7.8, TLS, session=<abcdef$i>"; done; } >"$LASTLOGIN_LOG"
run $((T0 + 1200))
[[ -n "$(val ramai@x.go.id)" ]] || fail "log berganti lebih panjang dari offset"

# Putaran pertama membaca arsip .gz dan mail.log.1
rm -rf "$tmp/usage"
rm -f "$LASTLOGIN_LOG.1"
printf '%s\n' "2026-10-01T08:00:00+07:00 $H dovecot: imap-login: Login: user=<arsip@x.go.id>, method=PLAIN" | gzip >"$LASTLOGIN_LOG.2.gz"
printf '%s\n' "2026-11-10T08:00:00+07:00 $H dovecot: imap-login: Logged in: user=<satu@x.go.id>, method=PLAIN" >"$LASTLOGIN_LOG.1"
run "$T0"
[[ "$(val arsip@x.go.id)" == "$(ep 2026-10-01T08:00:00+07:00)" ]] || fail ".gz"
[[ "$(val satu@x.go.id)" == "$(ep 2026-11-10T08:00:00+07:00)" ]] || fail ".1"
sed -n 2p "$tsv" | grep -qx "#since	$(ep 2026-10-01T08:00:00+07:00)" || fail "#since arsip"

# Log tidak terbaca: hasil lama dipertahankan, tidak gagal
mv "$LASTLOGIN_LOG" "$LASTLOGIN_LOG.hilang"
run $((T0 + 60))
[[ "$(val satu@x.go.id)" == "$(ep 2026-11-10T08:00:00+07:00)" ]] || fail "hasil lama hilang bila log tak ada"
head -n1 "$tsv" | grep -qx "#generated	$((T0 + 60))" || fail "#generated tidak diperbarui"

# Tanpa log sama sekali dan tanpa hasil lama: #since = sekarang
rm -rf "$tmp/usage" "$LASTLOGIN_LOG.1" "$LASTLOGIN_LOG".*.gz
run "$T0"
sed -n 2p "$tsv" | grep -qx "#since	$T0" || fail "#since tanpa log"

# LASTLOGIN_COLLECT=0 tidak menulis apa pun
rm -rf "$tmp/usage"
LASTLOGIN_COLLECT=0 LASTLOGIN_NOW=$T0 bash "$here/config/dms/lastlogin-report.sh"
[[ ! -e "$tmp/usage" ]] || fail "COLLECT=0 masih menulis"
echo "OK: lastlogin-report"
