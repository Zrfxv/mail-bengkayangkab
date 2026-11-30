#!/bin/bash
# Pengganti /usr/local/bin/quota-warning bawaan DMS 17 (yang berbahasa Inggris).
# Dipanggil Dovecot saat pemakaian melewati 80% dan 95%, dan saat kembali di bawah batas.
# Argumen: <80|95|below> <alamat-surel>. Dipasang oleh user-patches.sh.
# Pesan dikirim ke kotak masuk pengguna lewat dovecot-lda (tanpa menghitung kuota).
PERCENT="${1:-}"
USER="${2:-}"
# Hanya terima bentuk yang diharapkan, karena nilai ini masuk ke isi surel dan argumen perintah
[[ "$PERCENT" =~ ^(80|95|below)$ ]] || exit 0
[[ "$USER" =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+$ ]] || exit 0
DOMAIN="${USER#*@}"

case "$PERCENT" in
  below)
    SUBJECT="Penyimpanan surel Anda sudah kembali normal"
    BODY="Pemakaian penyimpanan kotak surel Anda sudah di bawah batas. Surel baru dapat diterima kembali."
    ;;
  95)
    SUBJECT="Penyimpanan surel Anda hampir penuh (95%)"
    BODY="Kotak surel Anda sudah terisi 95%. Segera hapus surel lama, kosongkan folder Sampah dan Spam, atau minta admin menambah kuota. Bila penuh, surel baru akan ditolak."
    ;;
  *)
    SUBJECT="Penyimpanan surel Anda mulai penuh (80%)"
    BODY="Kotak surel Anda sudah terisi 80%. Hapus surel yang tidak perlu dan kosongkan folder Sampah dan Spam agar tidak penuh."
    ;;
esac

# quota_enforce=no: surel peringatan tetap masuk walau kotak sudah penuh
# (pengaturan ini ada di dokumentasi resmi Dovecot 2.4, bagian quota_enforce; belum dijalankan di DMS 17)
LDA=/usr/lib/dovecot/dovecot-lda
[[ -x "$LDA" ]] || LDA="$(command -v dovecot-lda || true)"
if [[ -z "$LDA" ]]; then
  logger -t quota-warning -p mail.err "dovecot-lda tidak ditemukan, peringatan untuk $USER tidak terkirim"
  exit 0
fi
if ! {
  printf 'From: postmaster@%s\n' "$DOMAIN"
  printf 'To: %s\n' "$USER"
  printf 'Subject: %s\n' "$SUBJECT"
  printf 'Date: %s\n' "$(date -R)"
  printf 'MIME-Version: 1.0\nContent-Type: text/plain; charset=UTF-8\n\n'
  printf '%s\n' "$BODY"
} | "$LDA" -d "$USER" -o quota_enforce=no; then
  logger -t quota-warning -p mail.err "gagal mengirim peringatan $PERCENT untuk $USER lewat dovecot-lda"
fi
exit 0
