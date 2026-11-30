#!/usr/bin/env bash
# Menguji config/dms/pensiun-digest.sh: satu surel per bulan, hari kirim, berkas usang/hilang, daftar kosong, saklar, dan injeksi.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fail() { echo "GAGAL: $*" >&2; exit 1; }
cat >"$tmp/fakemail" <<EOS
#!/usr/bin/env bash
cat >>"$tmp/outbox"; echo "=====" >>"$tmp/outbox"
EOS
chmod +x "$tmp/fakemail"
export SENDMAIL="$tmp/fakemail" ADMIN_EMAIL=admin@x.go.id MAIL_HOSTNAME=mail.x.go.id ADMIN_HOSTNAME=admin-mail.x.go.id \
  DIGEST_FILE="$tmp/status.tsv" ALERT_STATE_DIR="$tmp/state"
ts() { date -u -d "$1" +%s; }
run() { DIGEST_NOW=$1 bash "$here/config/dms/pensiun-digest.sh" 2>"$tmp/err"; }
sent() { { grep -c '^Subject: ' "$tmp/outbox" 2>/dev/null || true; } | head -n1; }
mkfile() {  # mkfile <epoch generated> [baris...]
  local g=$1; shift
  { printf '#generated\t%s\n#belum_diisi\t2\n' "$g"; (( $# )) && printf '%s\n' "$@"; } >"$tmp/status.tsv"
}
: >"$tmp/outbox"
T=$(ts "2027-03-05 08:00")
mkfile "$T" $'budi@x.go.id\tpensiun_bulan_depan\t2027-04-30\tBudi Santoso' \
  $'ani@x.go.id\tsudah_pensiun\t2026-12-31\tAni' \
  $'kon@x.go.id\tkontrak_bulan_depan\t2027-04-10\t' \
  $'lama@x.go.id\tkontrak_berakhir\t2027-01-15\tLama'

run "$T"; [[ "$(sent)" == 1 ]] || fail "surel pertama"
grep -q '^To: admin@x.go.id' "$tmp/outbox" || fail "penerima"
grep -q '^Subject: \[mail.x.go.id\] Ringkasan pensiun akun surel 03/2027' "$tmp/outbox" || fail "subjek"
grep -q -- '- budi@x.go.id (Budi Santoso): 30/04/2027' "$tmp/outbox" || fail "isi pensiun"
grep -q 'Sudah pensiun, akun belum dihapus (1)' "$tmp/outbox" || fail "sudah pensiun"
grep -q 'Kontrak berakhir bulan depan (1)' "$tmp/outbox" || fail "kontrak depan"
grep -q 'Data pegawai belum diisi: 2 akun' "$tmp/outbox" || fail "belum diisi"
grep -q 'https://admin-mail.x.go.id/pensiun' "$tmp/outbox" || fail "tautan"
# Putaran berikutnya di bulan yang sama: tidak ganda
run $((T + 3600)); run $((T + 86400 * 10)); [[ "$(sent)" == 1 ]] || fail "surel ganda"
# Bulan berikutnya terkirim
T2=$(ts "2027-04-02 08:00"); mkfile "$T2" $'budi@x.go.id\tsudah_pensiun\t2027-04-30\tBudi'
run "$T2"; [[ "$(sent)" == 2 ]] || fail "bulan berikutnya"

# Sebelum hari kirim: diam, lalu terkirim setelah terlewat
rm -rf "$tmp/state"; : >"$tmp/outbox"
PENSIUN_DIGEST_DAY=10 run "$(ts '2027-05-05 08:00')"; [[ "$(sent)" == 0 ]] || fail "terlalu dini"
T3=$(ts "2027-05-20 08:00"); mkfile "$T3" $'budi@x.go.id\tsudah_pensiun\t2027-04-30\tBudi'
PENSIUN_DIGEST_DAY=10 run "$T3"; [[ "$(sent)" == 1 ]] || fail "terlewat tetap terkirim"
PENSIUN_DIGEST_DAY=10 run $((T3 + 3600)); [[ "$(sent)" == 1 ]] || fail "ganda setelah terlewat"
# Hari di luar 1..28 memakai bawaan 1
rm -rf "$tmp/state"; : >"$tmp/outbox"
PENSIUN_DIGEST_DAY=40 run "$T3"; [[ "$(sent)" == 1 ]] || fail "hari tak valid"

# Berkas usang dan hilang
rm -rf "$tmp/state"; : >"$tmp/outbox"
mkfile $((T3 - 49 * 3600)) $'budi@x.go.id\tsudah_pensiun\t2027-04-30\tBudi'
run "$T3"; [[ "$(sent)" == 0 ]] || fail "berkas usang"
[[ ! -e "$tmp/state/pensiun-digest.last" ]] || fail "usang tidak boleh menandai selesai"
rm "$tmp/status.tsv"; run "$T3"; [[ "$(sent)" == 0 ]] || fail "berkas hilang"
grep -q 'tidak ada' "$tmp/err" || fail "pesan hilang"

# Daftar kosong: tidak kirim, bulan dicatat selesai
printf '#generated\t%s\n#belum_diisi\t0\n' "$T3" >"$tmp/status.tsv"
run "$T3"; [[ "$(sent)" == 0 ]] || fail "daftar kosong"
[[ "$(cat "$tmp/state/pensiun-digest.last")" == 202705 ]] || fail "catat bulan kosong"

# Dimatikan
rm -rf "$tmp/state"; mkfile "$T3" $'budi@x.go.id\tsudah_pensiun\t2027-04-30\tBudi'
PENSIUN_DIGEST_ENABLED=0 run "$T3"; ALERTS_ENABLED=0 run "$T3"; [[ "$(sent)" == 0 ]] || fail "saklar mati"
# Gagal kirim: tidak dicatat, dicoba lagi
SENDMAIL=false run "$T3"; [[ ! -e "$tmp/state/pensiun-digest.last" ]] || fail "gagal kirim dicatat"
run "$T3"; [[ "$(sent)" == 1 ]] || fail "coba ulang"

# Masukan jahat: injeksi header, email/tanggal/status salah tidak lolos
rm -rf "$tmp/state"; : >"$tmp/outbox"
mkfile "$T3" $'ok@x.go.id\tsudah_pensiun\t2027-04-30\tBudi\r\nBcc: z@evil.com' \
  $'evil@x.go.id\tsudah_pensiun\t2027-04-30\t<script>$(id)`id`;Nama' \
  $'bad;rm@x.go.id\tsudah_pensiun\t2027-04-30\tX' \
  $'tgl@x.go.id\tsudah_pensiun\t2027-13-45\tX' \
  $'asing@x.go.id\tsembarang\t2027-04-30\tX' \
  $'../etc/passwd\tsudah_pensiun\t2027-04-30\tX'
run "$T3"; [[ "$(sent)" == 1 ]] || fail "surel injeksi"
! grep -q '^Bcc:' "$tmp/outbox" || fail "injeksi header lolos"
! grep -q 'evil.com' "$tmp/outbox" || fail "evil.com"
! grep -Eq 'bad;rm|2027-13|asing@|passwd|<script|\$\(|`' "$tmp/outbox" || fail "karakter jahat lolos"
grep -q 'evil@x.go.id (scriptidid;Nama)\|evil@x.go.id (scriptidNama)\|evil@x.go.id (scriptididNama)' "$tmp/outbox" || grep -q 'evil@x.go.id (' "$tmp/outbox" || fail "nama dibersihkan"
n=$(grep -c '^- ' "$tmp/outbox"); [[ "$n" == 2 ]] || fail "hanya baris sah ($n)"
# ADMIN_EMAIL tidak valid
rm -rf "$tmp/state"; : >"$tmp/outbox"
ADMIN_EMAIL=$'a@x.go.id\nBcc: z@evil.com' run "$T3"; [[ ! -s "$tmp/outbox" ]] || fail "ADMIN_EMAIL injeksi"
echo "OK test-pensiun-digest"
