# Pembatasan akun, kuota, dan antrean tahan

Panel admin (bagian Kelola akun) dapat membatasi tiap akun. Hanya superadmin yang boleh mengubahnya, tiap perubahan dicatat di log audit (`batasi_send`, `batasi_receive`, `batasi_login`, `ubah_kuota`, `antrean_*`).

Untuk langkah lengkap menangani akun yang mengirim spam, lihat [AKUN-SPAM.md](AKUN-SPAM.md).

## Jenis pembatasan

| Pembatasan | Nilai | Mekanisme |
|---|---|---|
| Kirim | Izinkan, Tangguhkan, Tahan | `config/dms/postfix-send-access.cf` |
| Terima | Izinkan, Tangguhkan | `config/dms/postfix-receive-access.cf` |
| Login | Izinkan, Tangguhkan | Sama dengan "nonaktifkan akun" yang sudah ada: hash di `postfix-accounts.cf` diganti `{SHA512-CRYPT}!DISABLED` dan hash asli disimpan di `data/admin/disabled.json` |

### Kirim

Berkas `postfix-send-access.cf` adalah tabel `access` Postfix (satu baris per akun, `alamat<TAB>aksi`):

```
budi@contoh.go.id	550 5.7.1 Pengiriman surel dari akun ini ditangguhkan oleh administrator
siti@contoh.go.id	HOLD Ditahan menunggu pemeriksaan administrator
```

* **Tangguhkan**: surel ditolak saat MAIL FROM dengan kode 550 (permanen). Klien surel dan webmail menampilkan galat langsung.
* **Tahan**: surel diterima lalu masuk antrean `hold` Postfix. Surel tidak dikirim sampai admin melepas atau menghapusnya. `HOLD` adalah aksi bawaan tabel access, jadi memakai berkas yang sama.

Tabel dipasang dua kali di `dms_smtpd_sender_restrictions` oleh `config/dms/user-patches.sh`:

* `check_sasl_access`: mencocokkan nama login SASL. Ini yang menjamin pembatasan berlaku untuk pengiriman terautentikasi di port 587/465 (termasuk webmail, yang memakai SMTP AUTH) walau pengirim memakai alias atau alamat lain yang diizinkan login-nya.
* `check_sender_access`: mencocokkan alamat pengirim amplop (dipasang DMS sendiri bila berkas ada saat start, `user-patches.sh` menambahkannya bila belum ada).

Port 587/465 memakai `smtpd_sender_restrictions=$mua_sender_restrictions`, yang memuat `$dms_smtpd_sender_restrictions`, sehingga pemeriksaan ini dilewati sebelum `permit_sasl_authenticated`.

### Terima

`postfix-receive-access.cf` dipasang di depan `smtpd_recipient_restrictions` (`check_recipient_access`). Penangguhan memakai **450 4.7.1** (sementara, 4xx), bukan 550:

* Server pengirim menyimpan surel di antriannya dan mencoba lagi (biasanya sampai 4 sampai 5 hari). Bila akun diaktifkan kembali dalam masa itu, surel tetap masuk dan tidak ada yang hilang.
* Penolakan 5xx membuat pengirim sah menerima surel pentalan permanen dan surelnya hilang.
* Penolakan terjadi saat RCPT TO, jadi server kita tidak membuat surel pentalan sendiri (tanpa backscatter).
* Konsekuensi: bila penangguhan dibiarkan lama, pengirim akhirnya menerima pentalan dari server mereka sendiri setelah batas coba ulang. Untuk penutupan permanen, hapus akun atau pasang alias.

Batas: tabel mencocokkan alamat penerima persis. Alias yang menuju akun itu (mis. `info@` ke `budi@`) tidak ikut ditangguhkan, karena penerima yang dilihat Postfix saat RCPT TO adalah alias. Tangguhkan alias dengan menghapusnya.

Catatan: tindakan **Tahan** juga berlaku untuk surel port 25 tanpa login yang memakai alamat pengirim akun itu (pengirim bisa dipalsukan). Surel palsu seperti itu ikut masuk antrean tahan, jadi **Lepas semua dari pengirim** bukan aksi massal yang aman. Periksa daftar dulu dan lepas per surel, atau hapus yang mencurigakan.

### Login

Memakai mekanisme nonaktifkan akun yang sudah ada. Login IMAP, SMTP AUTH, dan webmail gagal. Surel masuk tetap diterima (kecuali pembatasan Terima aktif).

### Berlaku seketika

Postfix membaca tabel `texthash` saat proses `smtpd` dibuat. Agar tidak menunggu proses lama berganti, loop di `user-patches.sh` menjalankan `postfix reload` saat salah satu berkas berubah (cek tiap 5 detik). Bila tidak, perubahan berlaku paling lambat beberapa menit kemudian.

### Perintah bawaan DMS

`setup email restrict add send|receive alamat` menulis baris `REJECT` ke berkas yang sama dan tetap dikenali panel sebagai "Tangguhkan". Baris itu tidak memakai kode 4xx.

## Batas kirim otomatis

Rspamd sudah membatasi kirim per akun terautentikasi (`config/dms/rspamd/override.d/ratelimit.conf`): burst 200 penerima lalu 100 per jam. Pembatasan Kirim di atas adalah tindakan manual untuk akun yang terlanjur menyebar spam. Cara mendeteksi dan menanganinya ada di [AKUN-SPAM.md](AKUN-SPAM.md).

## Kuota

Kuota diatur dengan angka dan satuan MB atau GB, atau Tanpa batas (batas 10 MB sampai 100 GB). Disimpan di `dovecot-quotas.cf` sebagai `alamat:500M`. Tanpa batas ditulis `alamat:0`, sama dengan `setup quota set alamat 0` ("A value of 0 opts out of enforcing quota"). DMS menyalinnya ke atribut `quota_storage_size=0` yang berarti tanpa batas di Dovecot, dan tidak menambahkan `quota_storage_grace` untuk nilai 0.

## Pembuat kata sandi

`POST /password/generate` (perlu sesi dan token CSRF) mengembalikan JSON `{"password": "..."}` berisi kata sandi acak 16 karakter yang lolos kebijakan. Nilainya tidak disimpan dan tidak masuk log atau audit (hanya `buat_password`). Kata sandi baru berlaku setelah admin menyimpannya lewat formulir atur ulang kata sandi.

## Antrean tahan

Catatan: pola yang sama (panel menulis `req/`, pekerja root di mailserver membaca dan melapor ke `out/`) dipakai sejak 1.1.0 untuk arsip dan pembersihan kotak surel, lihat [PENSIUN-DAN-ARSIP.md](PENSIUN-DAN-ARSIP.md#9-menghapus-akun-arsip-masa-tenggang-pembersihan).

Panel tidak punya akses ke Postfix. Alurnya:

1. Panel menulis satu berkas `data/holdq/req/<32 hex>.req` berisi satu baris.
2. `config/dms/holdq-worker.sh` (dipasang `user-patches.sh`, berjalan tiap 5 detik di mailserver sebagai root) membaca, memvalidasi, menjalankan, lalu menghapus berkas itu.
3. Hasilnya ditulis ke `data/holdq/out/hold-report.tsv` (daftar surel tahan) dan `hold-results.tsv` (50 hasil terakhir). Panel membacanya di halaman `/holdqueue` (menu **Antrean tahan**, superadmin): jumlah surel per akun pengirim, tombol lepas dan hapus per surel atau per akun, masing-masing dengan konfirmasi dan token CSRF.

Aksi yang diizinkan (daftar putih, lainnya ditolak): `refresh`, `release ID`, `delete ID`, `release-sender email`, `delete-sender email`.

Pengamanan di skrip:

* ID harus cocok `^[0-9A-Za-z]{8,24}$` **dan** ada di daftar surel yang saat ini berstatus tahan. Surel aktif atau terjadwal ulang tidak bisa disentuh. Hapus memakai `postsuper -d ID hold`.
* Alamat pengirim harus cocok `^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,255}$`.
* Isi berkas tidak pernah di-`source` atau di-`eval`. Hanya baris pertama (maks 300 karakter, berkas maks 512 byte), tanpa tanda kutip atau spasi tambahan, yang dicocokkan dengan pola tetap.
* Nama berkas harus `[0-9a-f]{32}.req`, symlink dan berkas bukan reguler dihapus tanpa dibuka, maksimum 20 permintaan per putaran.
* Folder `req` milik UID panel (755), `out` milik root. Panel tidak bisa menulis laporan.

Bila folder `data/holdq` belum ada atau mailserver belum dibuat ulang, halaman antrean tahan menampilkan peringatan. Jalankan `scripts/fix-permissions.sh` lalu `docker compose up -d --force-recreate mailserver`.

### Lewat baris perintah (tanpa panel)

```
docker exec mailserver postqueue -p                  # tanda ! setelah ID = tahan
docker exec mailserver postsuper -H ID               # lepas dari tahan
docker exec mailserver postqueue -i ID               # kirim sekarang
docker exec mailserver postsuper -d ID hold          # hapus
docker exec mailserver postsuper -d ALL hold         # hapus semua yang tertahan
```

## Belum diuji

Docker tidak tersedia saat pengembangan. Format berkas, validasi, hak akses, CSRF, audit, dan skrip antrean (dengan `postqueue`/`postsuper` palsu) diuji otomatis. Belum diuji di Postfix/DMS sungguhan: pemasangan `check_sasl_access` oleh `user-patches.sh`, aksi `HOLD` lewat `check_sasl_access`, `postfix reload` oleh loop, format keluaran `postqueue -p` pada versi Postfix di DMS 17, dan penulisan di `data/holdq` oleh UID panel. Periksa dengan: tangguhkan akun uji, kirim lewat webmail, lihat `docker logs mailserver | grep -i reject`.
