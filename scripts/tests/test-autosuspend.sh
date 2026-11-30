#!/usr/bin/env bash
# Menguji config/dms/autosuspend.sh dengan mail.log palsu dan sendmail palsu (tidak menyentuh Postfix).
# Pemakaian: bash scripts/tests/test-autosuspend.sh
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fail() { echo "GAGAL: $*" >&2; exit 1; }
mkdir -p "$tmp/out"
NOW=1764400000   # titik waktu tetap, supaya hasil tidak bergantung jam mesin
LOG="$tmp/mail.log"; : > "$LOG"
D=bengkayangkab.go.id
n=0
# msg <akun> <detik-lalu> <jumlah-penerima> [offset-zona]: satu surel terautentikasi (baris smtpd lalu qmgr)
msg() {
  local ts qid off=${4:-+00:00}
  n=$((n + 1)); qid=$(printf '4dXQ%06X' "$n")
  ts=$(date -u -d "@$((NOW - $2))" +%Y-%m-%dT%H:%M:%S.123456)
  if [[ "$off" != "+00:00" ]]; then   # tulis ulang jam dinding di zona lain (instan sama)
    local sign=${off:0:1} hh=${off:1:2} mm=${off:4:2} sec
    sec=$((10#$hh * 3600 + 10#$mm * 60)); [[ $sign == "-" ]] && sec=$((-sec))
    ts=$(date -u -d "@$((NOW - $2 + sec))" +%Y-%m-%dT%H:%M:%S.123456)
  fi
  printf '%s%s mail postfix/submission/smtpd[123]: %s: client=unknown[203.0.113.5], sasl_method=PLAIN, sasl_username=%s\n' "$ts" "$off" "$qid" "$1" >> "$LOG"
  printf '%s%s mail postfix/cleanup[124]: %s: message-id=<x%s@%s>\n' "$ts" "$off" "$qid" "$n" "$D" >> "$LOG"
  printf '%s%s mail postfix/qmgr[125]: %s: from=<%s>, size=1234, nrcpt=%s (queue active)\n' "$ts" "$off" "$qid" "$1" "$3" >> "$LOG"
}
# heavy: 150 penerima dalam sejam (15 surel x 10) -> jam
for i in $(seq 1 15); do msg "heavy@$D" $((i * 100)) 10; done
# daily: 12 surel x 50 penerima, satu per jam, total 600 > 500 -> hari
for h in 2 3 4 5 6 7 8 9 10 11 12 13; do msg "daily@$D" $((h * 3600)) 50; done
# exempt, held, cool: melebihi batas jam
for u in exempt held cool; do for i in $(seq 1 15); do msg "$u@$D" $((i * 100)) 10; done; done
# old: 1000 penerima 25 jam lalu (di luar jendela 24 jam)
msg "old@$D" $((25 * 3600)) 1000
# ok: wajar
for i in 1 2 3 4 5; do msg "ok@$D" $((i * 100)) 10; done
# bigmsg: satu surel dengan 60 penerima (hanya terdeteksi bila AUTO_SUSPEND_MAX_RCPT_PER_MSG=50)
msg "bigmsg@$D" 300 60
# zona waktu: 150 penerima di +07:00 (jam dinding bergeser tetapi instan sama) -> tetap terhitung
for i in $(seq 1 15); do msg "tz@$D" $((i * 100)) 10 +07:00; done
# bukan terautentikasi: baris qmgr tanpa baris smtpd sasl tidak dihitung
printf '%s mail postfix/qmgr[125]: ZZZZ9999AA: from=<ext@example.org>, size=10, nrcpt=900 (queue active)\n' "$(date -u -d "@$((NOW - 60))" +%Y-%m-%dT%H:%M:%S.000000+00:00)" >> "$LOG"
# masukan berbahaya: nama akun bukan alamat sah tidak boleh lolos ke berkas atau surel
ts=$(date -u -d "@$((NOW - 50))" +%Y-%m-%dT%H:%M:%S.000000+00:00)
for i in $(seq 1 3); do
  printf '%s mail postfix/submission/smtpd[1]: EVIL000%s: client=x[1.1.1.1], sasl_method=PLAIN, sasl_username=a$(id)@x.id\n' "$ts" "$i" >> "$LOG"
  printf '%s mail postfix/qmgr[1]: EVIL000%s: from=<a>, size=1, nrcpt=900 (queue active)\n' "$ts" "$i" >> "$LOG"
done
# baris dengan cap waktu bukan ISO dilewati
printf 'Nov 29 10:00:00 mail postfix/qmgr[1]: 4dXQ000001: from=<x>, size=1, nrcpt=9000 (queue active)\n' >> "$LOG"

# Tabel kirim palsu: held sudah dibatasi, komentar dan akun lain diabaikan
printf '# komentar\nheld@%s\tHOLD Pengiriman ditahan\nlain@%s\t550 5.7.1 x\n' "$D" "$D" > "$tmp/send-access.cf"
# cool dipulihkan setelah surelnya dikirim (30 detik lalu): hitungan dimulai dari nol
printf '%s\tcool@%s\n' "$((NOW - 30))" "$D" > "$tmp/out/autosuspend-clear.tsv"

# sendmail palsu: simpan tiap surel ke berkas bernomor
mkdir -p "$tmp/bin" "$tmp/mails"
cat > "$tmp/bin/fakesendmail" <<EOF
#!/bin/sh
cat > "$tmp/mails/\$(date +%s%N).eml"
EOF
chmod +x "$tmp/bin/fakesendmail"

export AUTOSUSPEND_LOG="$LOG" AUTOSUSPEND_OUT="$tmp/out" AUTOSUSPEND_SEND_ACCESS="$tmp/send-access.cf" AUTOSUSPEND_NOW=$NOW
export SENDMAIL="$tmp/bin/fakesendmail" ADMIN_EMAIL="postmaster@$D"
export AUTO_SUSPEND_PER_HOUR=100 AUTO_SUSPEND_PER_DAY=500 AUTO_SUSPEND_ACTION=hold AUTO_SUSPEND_EXEMPT="Exempt@$D, nobody@$D"
unset AUTO_SUSPEND_MAX_RCPT_PER_MSG
run() { bash "$here/config/dms/autosuspend.sh" 2>"$tmp/err" || fail "skrip keluar dengan galat: $(cat "$tmp/err")"; }
ev="$tmp/out/autosuspend-events.tsv"
users() { grep -v '^#' "$ev" | cut -f2 | sort | tr '\n' ' '; }

run
head -1 "$ev" | grep -q '^#generated	[0-9]*$' || fail "baris #generated hilang"
got=$(users)
[[ "$got" == "daily@$D heavy@$D tz@$D " ]] || fail "akun yang dilaporkan salah: '$got'"
grep -qF $'\t'"heavy@$D"$'\thold\t150\t150\t10\tjam' "$ev" || fail "kejadian heavy salah: $(cat "$ev")"
grep -F "daily@$D" "$ev" | grep -q $'\thold\t[0-9]*\t600\t50\thari$' || fail "kejadian daily salah: $(cat "$ev")"
grep -qE "^$NOW"$'\t' "$ev" || fail "kolom epoch hilang"
[[ $(stat -c %a "$ev") == 644 ]] || fail "berkas kejadian harus 644"
[[ $(ls "$tmp/mails" | wc -l) == 3 ]] || fail "harus tepat 3 surel pemberitahuan: $(ls "$tmp/mails")"
grep -q '^To: postmaster@' "$tmp"/mails/*.eml || fail "surel harus ke ADMIN_EMAIL"
grep -l "heavy@$D" "$tmp"/mails/*.eml >/dev/null || fail "surel heavy tidak ada"
grep -q 'a\$(id)' "$tmp/out/autosuspend-events.tsv" "$tmp"/mails/*.eml && fail "nama akun berbahaya lolos"

# Putaran kedua: tidak ada kejadian baru dan tidak ada surel tambahan (titik awal per akun)
run
[[ $(grep -vc '^#' "$ev") == 3 ]] || fail "putaran kedua tidak boleh menambah kejadian: $(cat "$ev")"
[[ $(ls "$tmp/mails" | wc -l) == 3 ]] || fail "putaran kedua tidak boleh mengirim surel lagi"

# Pulihkan heavy: autoclear di waktu NOW, lalu akun mengirim lagi sedikit: tidak memicu ulang
printf '%s\theavy@%s\n' "$NOW" "$D" >> "$tmp/out/autosuspend-clear.tsv"
rm -f "$tmp"/mails/*
run
[[ $(grep -vc '^#' "$ev") == 3 ]] || fail "pemulihan tidak boleh memicu kejadian baru"
# Setelah pemulihan akun mengirim 120 penerima lagi (lewat batas): dilaporkan sekali lagi
AUTOSUSPEND_NOW=$((NOW + 600))
export AUTOSUSPEND_NOW
for i in $(seq 1 12); do msg "heavy@$D" $((i * 10 - 600)) 10; done
run
[[ $(grep -c "heavy@$D" "$ev") == 2 ]] || fail "heavy harus dilaporkan lagi setelah melampaui batas baru: $(cat "$ev")"
[[ $(ls "$tmp/mails" | wc -l) == 1 ]] || fail "harus ada satu surel baru untuk heavy"

# Aksi suspend, batas per jam dimatikan, per surel 50 penerima, tanpa ADMIN_EMAIL
rm -f "$tmp"/mails/* "$tmp"/out/autosuspend-*.tsv
printf '%s\tcool@%s\n' "$((NOW - 30))" "$D" > "$tmp/out/autosuspend-clear.tsv"
export AUTOSUSPEND_NOW=$NOW AUTO_SUSPEND_ACTION=suspend AUTO_SUSPEND_PER_HOUR=0 AUTO_SUSPEND_PER_DAY=0 AUTO_SUSPEND_MAX_RCPT_PER_MSG=50
unset ADMIN_EMAIL
run
[[ "$(users)" == "bigmsg@$D " ]] || fail "hanya bigmsg yang boleh terdeteksi per surel: '$(users)'"
grep -qF $'\tsuspend\t' "$ev" || fail "aksi suspend tidak tercatat"
grep -qF $'\tpesan' "$ev" || fail "alasan pesan tidak tercatat"
[[ -z "$(ls "$tmp/mails")" ]] || fail "tanpa ADMIN_EMAIL tidak ada surel"

# Dimatikan, nilai ngawur memakai bawaan, log tidak ada
rm -f "$tmp"/out/autosuspend-*.tsv
AUTO_SUSPEND_ENABLED=0 run
[[ ! -e "$ev" ]] || fail "AUTO_SUSPEND_ENABLED=0 tidak boleh menulis apa pun"
export ADMIN_EMAIL="postmaster@$D" AUTO_SUSPEND_PER_HOUR=abc AUTO_SUSPEND_PER_DAY=-5 AUTO_SUSPEND_ACTION='x;y' AUTO_SUSPEND_MAX_RCPT_PER_MSG=
run
grep -qF $'\thold\t' "$ev" || fail "aksi tak valid harus kembali ke hold"
[[ "$(users)" == "cool@$D daily@$D heavy@$D tz@$D " ]] || fail "angka tak valid harus memakai bawaan: '$(users)'"
AUTOSUSPEND_LOG="$tmp/tidak-ada.log" run
echo "OK: autosuspend"
