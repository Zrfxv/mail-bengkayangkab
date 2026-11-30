# Daftar uji setelah cutover

Daftar ini dijalankan sesudah rekaman DNS dipindahkan ke server baru ([DNS-PINDAH-RECORD.md](DNS-PINDAH-RECORD.md)). Persiapan yang aman dilakukan sebelumnya (SPF `ip4:`, DKIM, PTR) ada di bagian "Persiapan sebelum cutover" dokumen itu. Semua perintah memakai `bengkayangkab.go.id` dan `mail.bengkayangkab.go.id`. Ganti bila domain Anda berbeda.

Jalankan dari **komputer lain di luar server** (bukan dari server mail itu sendiri), kecuali disebut lain. Uji relay dari server itu sendiri tidak berarti karena alamat lokal diizinkan.

Alat: `swaks`, `dig` (`apt install swaks dnsutils`).

## 1. Autentikasi surel keluar

1. Kirim surel dari webmail (akun uji) ke akun Gmail pribadi. Di Gmail buka surel, **titik tiga > Show original**. Harus tampil:
   * `SPF: PASS` dengan IP `36.67.17.107`
   * `DKIM: PASS` dengan `d=bengkayangkab.go.id` dan `s=mail`
   * `DMARC: PASS`
2. Bila ada bounce `550-5.7.26`: rekaman SPF atau DKIM belum menyebar atau salah. Periksa:

   ```bash
   dig +short TXT bengkayangkab.go.id
   dig +short TXT mail._domainkey.bengkayangkab.go.id
   dig +short TXT _dmarc.bengkayangkab.go.id
   dig +short -x 36.67.17.107          # harus mail.bengkayangkab.go.id.
   dig +short A mail.bengkayangkab.go.id   # harus 36.67.17.107
   ```

3. Buka [mail-tester.com](https://www.mail-tester.com/), kirim surel ke alamat acak yang ditampilkan, lalu lihat skornya. Target 9 dari 10 atau lebih. Perhatikan catatan SPF, DKIM, DMARC, PTR, dan daftar hitam.
4. Surel masuk: kirim dari Gmail ke akun uji, pastikan sampai di Kotak Masuk webmail dan tidak masuk Spam.
5. Kirim juga surel dari akun uji ke akun uji lain di server yang sama.

## 2. Server tidak menjadi open relay

Dari komputer di luar server:

```bash
# a. Tanpa login, ke alamat luar, port 25: HARUS DITOLAK (554 5.7.1 Relay access denied)
swaks --server mail.bengkayangkab.go.id:25 --from siapa@gmail.com --to korban@contoh.org --quit-after RCPT

# b. Pengirim memakai domain sendiri, tanpa login, ke alamat luar: HARUS DITOLAK
swaks --server mail.bengkayangkab.go.id:25 --from akun@bengkayangkab.go.id --to korban@contoh.org --quit-after RCPT

# c. Tanpa login ke akun lokal: DITERIMA (ini surel masuk biasa, 250)
swaks --server mail.bengkayangkab.go.id:25 --from siapa@gmail.com --to akun-uji@bengkayangkab.go.id --quit-after RCPT

# d. Login dengan kata sandi salah di 587: HARUS DITOLAK (535 5.7.8)
swaks --server mail.bengkayangkab.go.id:587 --tls --auth LOGIN --auth-user akun-uji@bengkayangkab.go.id --auth-password SALAH --from akun-uji@bengkayangkab.go.id --to korban@contoh.org --quit-after AUTH

# e. AUTH di port 25 tanpa TLS: tidak boleh ditawarkan
swaks --server mail.bengkayangkab.go.id:25 --auth LOGIN --auth-user akun-uji@bengkayangkab.go.id --auth-password X --quit-after AUTH

# f. Port 587 tanpa STARTTLS dan tanpa login: HARUS DITOLAK
swaks --server mail.bengkayangkab.go.id:587 --from a@bengkayangkab.go.id --to korban@contoh.org --quit-after RCPT

# g. Login benar tetapi From milik akun lain: HARUS DITOLAK (553 5.7.1 sender address rejected: not owned by user)
swaks --server mail.bengkayangkab.go.id:587 --tls --auth LOGIN --auth-user akun-uji@bengkayangkab.go.id --auth-password 'KATA_SANDI' --from lain@bengkayangkab.go.id --to korban@contoh.org --quit-after RCPT

# h. Login benar, From sendiri, ke alamat luar: DITERIMA (250)
swaks --server mail.bengkayangkab.go.id:587 --tls --auth LOGIN --auth-user akun-uji@bengkayangkab.go.id --auth-password 'KATA_SANDI' --from akun-uji@bengkayangkab.go.id --to alamat-anda@gmail.com
```

Hasil a, b, d, e, f, g harus ditolak. Tangkap hasilnya dan simpan. Catatan: beberapa kali percobaan kata sandi salah dapat memicu pembatasan Postfix (`smtpd_client_auth_rate_limit`) dan fail2ban untuk IP uji Anda. Bila IP Anda terblokir, buka blokirnya: `docker exec mailserver setup fail2ban unban IP`.

Periksa juga port yang terbuka dari luar: `nmap -Pn -p 25,110,143,465,587,993,995,4190 mail.bengkayangkab.go.id`. Hanya 25, 465, 587, 993 yang boleh terbuka.

## 3. Pembatasan akun (satu akun uji)

Pakai **satu akun uji** saja, mis. `uji-batas@bengkayangkab.go.id`, bukan akun pegawai. Buka panel admin sebagai superadmin, halaman akun itu, bagian **Pembatasan**. Setelah mengubah, tunggu sekitar 5 detik (Postfix dimuat ulang otomatis). Untuk memantau: `docker logs -f mailserver` dan `docker exec mailserver tail -f /var/log/mail/mail.log`.

| Uji | Langkah | Hasil yang diharapkan |
|---|---|---|
| Kirim: Tangguhkan | Set **Mengirim surel** = Tangguhkan. Kirim dari webmail atau `swaks` (h di atas) | Ditolak saat MAIL FROM: `550 5.7.1 Pengiriman surel dari akun ini ditangguhkan oleh administrator`. Webmail menampilkan galat dan kartu pemberitahuan "Pengiriman email dari akun Anda sedang ditangguhkan" |
| Kirim: Tahan | Set **Mengirim surel** = Tahan, kirim surel ke Gmail | Diterima server (250), tidak sampai di Gmail. Menu **Antrean tahan** menampilkan 1 surel untuk akun itu. `docker exec mailserver postqueue -p` menunjukkan tanda `!` |
| Lepas dari antrean tahan | Di **Antrean tahan**, lepas surel itu. Set **Mengirim surel** = Izinkan lebih dulu | Surel keluar dan sampai di Gmail (periksa Show original). Jumlah tahan kembali 0. Bila akun masih berstatus Tahan saat dilepas, surel baru akan ditahan lagi |
| Terima: Tangguhkan | Set **Menerima surel** = Tangguhkan. Dari Gmail kirim ke akun uji | Gmail menerima penundaan `450 4.7.1 Kotak surel penerima ditangguhkan sementara`. Surel tidak hilang: setelah dipulihkan, Gmail mencoba kirim ulang dan surel masuk |
| Login: Tangguhkan | Set **Login** = Tangguhkan. Coba login webmail dan `swaks` 587 | Login ditolak (535). Set kembali ke Izinkan: login pulih dengan kata sandi yang sama |
| Pulihkan semua | Set tiga pembatasan ke Izinkan | Kartu pemberitahuan hilang di webmail dalam sekitar 30 detik, kirim dan terima normal |

Periksa juga di log audit panel: `batasi_send`, `batasi_receive`, `batasi_login`.

## 4. Penangguhan otomatis (batas rendah)

Lihat juga [AKUN-SPAM.md](AKUN-SPAM.md#mencoba-dengan-batas-rendah).

1. Di `.env`: `AUTO_SUSPEND_PER_HOUR=3` (tambahan opsional: `AUTO_SUSPEND_ACTION=hold`).
2. `docker compose up -d --force-recreate mailserver admin`.
3. Dari akun uji, kirim satu surel ke 4 alamat penerima milik Anda (atau 4 surel ke satu alamat):

   ```bash
   for i in 1 2 3 4; do swaks --server mail.bengkayangkab.go.id:587 --tls --auth LOGIN --auth-user uji-batas@bengkayangkab.go.id --auth-password 'KATA_SANDI' --from uji-batas@bengkayangkab.go.id --to alamat-anda@gmail.com --header "Subject: uji $i" --suppress-data; done
   ```

4. Dalam sekitar 1 sampai 2 menit: surel pemberitahuan masuk ke `ADMIN_EMAIL`, akun tampil **Ditangguhkan otomatis** (atau Tahan menurut `AUTO_SUSPEND_ACTION`), audit memuat `tangguhkan_otomatis`. Log deteksi: `docker logs mailserver 2>&1 | grep autosuspend`.
5. Klik **Pulihkan** (superadmin), lalu **kembalikan** `AUTO_SUSPEND_PER_HOUR` ke nilai semula (`100`) dan recreate lagi.

## 5. Banner Roundcube

1. Login webmail sebagai akun uji saat Kirim = Tangguhkan: kartu pemberitahuan tampil di kiri bawah (halaman Mail dan Settings), bahasa Indonesia.
2. Saat Kirim = Tahan dan saat Menerima = Tangguhkan: teks masing-masing berbeda.
3. Kartu tidak tampil di jendela tulis surel atau pratinjau.
4. Setelah dipulihkan, kartu hilang tanpa login ulang (maksimal sekitar 30 detik).

## 6. Sertifikat dan layanan

```bash
openssl s_client -connect mail.bengkayangkab.go.id:465 -servername mail.bengkayangkab.go.id </dev/null 2>/dev/null | openssl x509 -noout -issuer -dates -subject
openssl s_client -starttls smtp -connect mail.bengkayangkab.go.id:587 -servername mail.bengkayangkab.go.id </dev/null 2>/dev/null | openssl x509 -noout -issuer -dates
openssl s_client -connect mail.bengkayangkab.go.id:993 -servername mail.bengkayangkab.go.id </dev/null 2>/dev/null | openssl x509 -noout -issuer -dates
```

Penerbit harus Let's Encrypt (bukan Caddy Local Authority), setelah `scripts/sync-certs.sh`. Sinkronisasi sertifikat berjalan otomatis tiap 10 menit di dalam mailserver (`config/dms/cert-sync.sh`), tanpa cron. Jalankan `sudo scripts/healthcheck.sh`.

## 7. Yang tidak dapat diverifikasi tanpa server hidup

Tinjauan kode dan konfigurasi sudah dilakukan terhadap sumber docker-mailserver 17.0.0, tetapi hal berikut hanya bisa dipastikan pada server yang berjalan dengan DNS yang sudah dialihkan:

* Urutan akhir `smtpd_recipient_restrictions` dan `dms_smtpd_sender_restrictions` di `/etc/postfix/main.cf` setelah `user-patches.sh` berjalan. Periksa: `docker exec mailserver postconf dms_smtpd_sender_restrictions smtpd_recipient_restrictions smtpd_relay_restrictions`. `check_sasl_access`, `check_sender_access`, dan `check_recipient_access` harus berada paling depan. Log start memuat baris `pembatasan kirim/terima per akun dipasang`.
* Tanda tangan DKIM nyata oleh Rspamd (butuh `config/dms/rspamd/override.d/dkim_signing.conf` hasil `setup config dkim` dan kunci terbaca oleh `_rspamd`). Periksa `docker exec mailserver grep -i dkim /var/log/mail/rspamd.log | tail`. Surel yang dikirim lewat `sendmail` lokal (mis. pemberitahuan penangguhan otomatis ke `ADMIN_EMAIL`) mungkin tidak ditandatangani, karena bawaan DMS `sign_local = false`. Surel itu tetap lulus SPF setelah `ip4:` terpasang, dan dari webmail (login SMTP) selalu ditandatangani.
* Penerimaan Gmail, reputasi IP `36.67.17.107`, PTR, dan apakah IP masuk daftar hitam.
* Aksi `HOLD` pada pengiriman terautentikasi lewat Roundcube serta pelepasan lewat `postsuper -H` (diuji hanya dengan `postqueue` dan `postsuper` palsu).
* Pemulihan setelah restart kontainer: loop latar (`holdq-worker`, deteksi otomatis, status akun, muat ulang tabel) dimulai ulang oleh `user-patches.sh`. Uji: `docker compose restart mailserver`, lalu ulangi satu uji pembatasan.
* Perilaku fail2ban terhadap IP uji dan IP Docker (`172.28.0.0/24` dikecualikan).
* Tampilan di perangkat nyata (ponsel, mode gelap) dan Roundcube pada peramban asli.
* `sync-certs.sh` pada Let's Encrypt asli (hanya jalur `CADDY_TLS=internal` yang sempat dibaca kodenya).
* Rate limit Rspamd (`config/dms/rspamd/override.d/ratelimit.conf`) pada beban nyata.
