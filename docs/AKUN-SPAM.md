# Panduan: akun tiba-tiba mengirim spam

Akun yang kata sandinya bocor sering dipakai mengirim spam dalam jumlah besar. Panduan ini berisi cara mendeteksinya dan langkah menghentikannya dari panel admin. Pembatasan per akun dijelaskan di [ANTREAN-TAHAN.md](ANTREAN-TAHAN.md), yang juga memuat cara melepas atau menghapus surel yang ditahan.

## 1. Mendeteksi akun yang dibobol

Perintah di bawah dijalankan di server, di folder proyek.

**a. Log Rspamd (batas kirim per akun).** Rspamd membatasi kirim 200 penerima, lalu 100 per jam (`config/dms/rspamd/override.d/ratelimit.conf`). Akun yang menabrak batas itu tercatat:

```
docker exec mailserver grep -i ratelimit /var/log/mail/rspamd.log | tail -50
```

**b. Log surel Postfix.** Hitung pengirim terautentikasi terbanyak. Angka ratusan dari satu akun dalam waktu singkat patut dicurigai:

```
docker exec mailserver sh -c "grep 'sasl_username=' /var/log/mail/mail.log | sed 's/.*sasl_username=//' | sort | uniq -c | sort -rn | head"
```

Login dari IP asing, atau banyak login berhasil dari banyak IP berbeda untuk satu akun, juga tanda pembobolan:

```
docker exec mailserver grep 'Login:' /var/log/mail/mail.log | grep 'user=<budi@bengkayangkab.go.id>' | tail -50
```

**c. Ukuran antrean.** Antrean yang tiba-tiba membesar menandakan ada yang mengirim massal:

```
docker exec mailserver postqueue -p | tail -1
docker exec mailserver sh -c "postqueue -p | grep -c '^[0-9A-F]'"
```

Di panel, menu **Antrean tahan** menampilkan jumlah surel tertahan per akun pengirim.

## 2. Menghentikan penyalahgunaan (urutan disarankan)

Semua langkah di halaman **Akun**, tombol **Kelola** pada akun yang dicurigai (perlu peran superadmin untuk pembatasan).

1. **Tangguhkan pengiriman.** Bagian **Pembatasan**, **Mengirim surel**, pilih **Tangguhkan**, lalu **Simpan pembatasan**. Surel keluar dari akun itu langsung ditolak. Bila ingin memeriksa isinya dulu, pilih **Tahan**: surel ditahan di antrean dan tidak terkirim.
2. **Atur ulang kata sandi.** Bagian **Keamanan**, klik **Buat kata sandi**, catat, lalu **Simpan kata sandi**. Sampaikan kata sandi baru ke pemilik lewat jalur lain (telepon atau tatap muka). Kata sandi lama tidak lagi berlaku untuk login baru.
3. **Cabut sesi yang masih aktif.** Sesi webmail dan koneksi IMAP yang sudah terbuka tidak otomatis putus. Putuskan:
   ```
   docker exec mailserver doveadm kick budi@bengkayangkab.go.id
   ```
   Untuk menutup sepenuhnya selama penyelidikan, set **Login** ke **Tangguhkan** di panel, lalu jalankan perintah di atas.
4. **Periksa surel tertahan.** Menu **Antrean tahan**: lepas yang sah, hapus yang spam (ada konfirmasi). Surel spam yang sudah masuk antrean biasa (bukan tahan) bisa dilihat dengan `postqueue -p` dan dihapus dengan `postsuper -d ID`.
5. **Pulihkan akun.** Setelah pemilik mengganti kata sandi dan perangkatnya bersih, set **Mengirim surel** kembali ke **Izinkan**, dan **Login** ke **Izinkan** bila tadi ditutup.
6. **Tindak lanjut.** Cek apakah alamat server masuk daftar hitam (lihat [DNS-DAN-KEAMANAN.md](DNS-DAN-KEAMANAN.md)), dan minta pemilik memeriksa pengaturan penerusan atau aturan surel yang dipasang penyerang.

Semua perubahan dicatat di menu **Audit** (`batasi_send`, `batasi_receive`, `batasi_login`, `reset_password`).

## 3. Tanpa panel (baris perintah)

```
docker exec mailserver setup email restrict add send budi@bengkayangkab.go.id    # tangguhkan kirim
docker exec mailserver setup email update budi@bengkayangkab.go.id                 # atur ulang kata sandi (interaktif)
docker exec mailserver doveadm kick budi@bengkayangkab.go.id                       # putuskan sesi
docker exec mailserver postsuper -d ALL hold                                       # hapus semua surel tertahan
```

Baris yang ditulis `setup email restrict` dikenali panel sebagai **Tangguhkan**.

## 4. Penangguhan otomatis

Akun yang mengirim jauh di atas kewajaran ditangguhkan sendiri, tanpa menunggu admin melihat. Fitur ini aktif secara bawaan.

### Pengaturan (`.env`)

| Variabel | Bawaan | Arti |
| --- | --- | --- |
| `AUTO_SUSPEND_ENABLED` | `1` | `0` mematikan seluruh fitur |
| `AUTO_SUSPEND_PER_HOUR` | `100` | batas **penerima** per akun dalam 1 jam terakhir (0 = batas ini mati) |
| `AUTO_SUSPEND_PER_DAY` | `500` | batas penerima per akun dalam 24 jam terakhir (0 = mati) |
| `AUTO_SUSPEND_MAX_RCPT_PER_MSG` | `0` | batas penerima dalam satu surel (0 = mati) |
| `AUTO_SUSPEND_ACTION` | `hold` | `hold` atau `suspend`, lihat di bawah |
| `AUTO_SUSPEND_EXEMPT` | kosong | alamat lengkap yang dikecualikan, dipisah koma |

Satu surel ke 30 penerima dihitung 30. Penerima dihitung setelah alias diperluas (angka `nrcpt` Postfix), jadi satu surel ke alias grup internal beranggota 120 orang dihitung 120 dan dapat memicu batas. Masukkan pengirim yang rutin menulis ke alias besar ke `AUTO_SUSPEND_EXEMPT`, atau naikkan batasnya. Yang dihitung hanya surel yang dikirim lewat login SMTP (port 587/465, termasuk webmail). Setelah mengubah `.env`, jalankan `docker compose up -d --force-recreate mailserver admin`.

* **hold** (disarankan): surel baru dari akun itu diterima server lalu ditahan di antrean untuk diperiksa (menu **Antrean tahan**). Bila ternyata salah deteksi, surel bisa dilepas dan tidak hilang.
* **suspend**: pengiriman ditolak dengan galat 550. Lebih tegas, tetapi surel yang sah pada saat itu gagal terkirim.

Akun di `AUTO_SUSPEND_EXEMPT` (mis. akun surat massal resmi seperti `buletin@bengkayangkab.go.id`) tidak pernah dideteksi. Akun yang sudah dibatasi kirim secara manual juga dilewati.

### Yang terjadi saat batas terlampaui

1. Skrip `config/dms/autosuspend.sh` di mailserver (jalan tiap 60 detik) menghitung penerima dari `mail.log` dan menulis satu kejadian ke `data/holdq/out/autosuspend-events.tsv`.
2. Skrip yang sama mengirim **satu surel** ke `ADMIN_EMAIL` berisi akun, angka, dan tindakan.
3. Panel membaca kejadian itu (dicek tiap 15 detik dan setiap halaman akun dibuka), menerapkan `hold` atau `suspend` ke akun, dan menulis **audit** `tangguhkan_otomatis`.
4. Di panel, akun tampil dengan lencana **Ditangguhkan otomatis**. Halaman akunnya menampilkan alasan, waktu, batas yang berlaku, dan tombol **Pulihkan**.

### Memulihkan

Buka **Kelola** akun lalu klik **Pulihkan** (hanya superadmin). Pengiriman diizinkan lagi dan perhitungan dimulai dari nol, jadi akun tidak langsung ditangguhkan lagi karena surel lama. Mengubah Mengirim surel menjadi Izinkan lewat form Pembatasan memberi hasil yang sama. Surel yang sudah ditahan tetap di antrean sampai dilepas atau dihapus di menu Antrean tahan. Bila akun dibobol, ganti kata sandinya sebelum memulihkan.

### Siapa yang menulis berkas pembatasan, dan mengapa

Hanya **panel** yang menulis `config/dms/postfix-send-access.cf`. Panel memakai kunci berkas (`data/admin/.dms.lock`) agar penulisan dari beberapa permintaan tidak saling menimpa. Folder kunci itu tidak terlihat dari kontainer mailserver, jadi bila skrip di mailserver ikut menulis berkas yang sama, dua penulis tanpa kunci bersama bisa menghilangkan perubahan satu sama lain. Karena itu skrip di mailserver hanya mendeteksi dan melapor, panel yang menerapkan. Tidak ada `docker.sock` yang dipakai. Tombol Pulihkan meminta mailserver mencatat titik awal hitungan lewat berkas permintaan `autoclear` (daftar putih di `holdq-worker.sh`).

### Batasan yang perlu diketahui

* **Panel harus berjalan.** Bila panel mati, kejadian menunggu di berkas dan diterapkan begitu panel hidup lagi (kejadian lebih tua dari 24 jam diabaikan). Selama itu, batas laju Rspamd (`config/dms/rspamd/override.d/ratelimit.conf`, sekitar 100 surel per jam per pengirim) tetap membatasi volume, tetapi tidak menangguhkan akun. Email pemberitahuan ke `ADMIN_EMAIL` tetap terkirim karena dikirim oleh mailserver.
* **Berbasis log.** Perhitungan memakai `mail.log` (64 MB terakhir). Setelah rotasi log, kejadian lama di berkas yang sudah dirotasi tidak terhitung, dan jendela 24 jam bisa lebih pendek.
* **Jeda sampai berlaku.** Deteksi tiap 60 detik ditambah panel tiap 15 detik, jadi sampai sekitar 75 detik surel tambahan masih bisa keluar. Batas Rspamd menahan sisanya.
* Panel menampilkan peringatan di halaman akun bila skrip deteksi tidak terlihat aktif (cap `#generated` di berkas kejadian lebih tua dari 5 menit).
* Hanya surel dari login SMTP yang dihitung. Surel yang dikirim lewat alias atau diteruskan oleh server lain tidak.

### Mencoba dengan batas rendah

1. Di `.env` isi `AUTO_SUSPEND_PER_HOUR=5`, lalu `docker compose up -d --force-recreate mailserver admin`.
2. Dari akun uji, kirim satu surel ke 6 alamat (atau 6 surel ke satu alamat).
3. Dalam sekitar 1 sampai 2 menit: surel pemberitahuan masuk ke `ADMIN_EMAIL`, akun tampil **Ditangguhkan otomatis**, dan audit memuat `tangguhkan_otomatis`.
4. Klik **Pulihkan**, lalu kembalikan nilai `.env`. Log deteksi: `docker logs mailserver 2>&1 | grep autosuspend`.

Uji otomatis tanpa server: `bash scripts/tests/test-autosuspend.sh` (log palsu dan `sendmail` palsu) dan `python3 -m unittest discover -s admin/tests`.

## Pemberitahuan di Roundcube

Pemilik akun melihat kartu pemberitahuan di kiri bawah webmail (mail dan settings) bila:

* pengiriman **ditangguhkan**: "Pengiriman email dari akun Anda sedang ditangguhkan. Silakan hubungi Diskominfo Kabupaten Bengkayang."
* pengiriman **ditahan** untuk diperiksa (surel tetap diterima server, tetapi belum diteruskan),
* penerimaan ke akun ditangguhkan,
* kotak surel hampir penuh (90% ke atas) atau penuh (100%). Pemakaian diambil dari kuota IMAP dan disimpan di sesi selama 2 menit.

Saat mengirim dari akun yang ditangguhkan, Roundcube menampilkan pesan yang sama, bukan galat SMTP mentah. Kartu dapat ditutup dengan tanda silang dan muncul lagi saat halaman dimuat ulang.

Cara kerjanya: `config/dms/account-status.sh` (dijalankan `user-patches.sh` tiap 2 detik sebagai root di mailserver) membaca `postfix-send-access.cf`, `postfix-receive-access.cf`, lalu menulis `data/holdq/status/account-status.tsv` secara atomik (folder `status` khusus; Roundcube hanya memasang folder ini, bukan `out`): baris `#generated<TAB>epoch`, lalu satu baris per akun yang dibatasi (`email`, kirim `allow|hold|suspend`, terima `allow|suspend`). Berkas ditulis ulang dalam sekitar 2 detik setelah berkas pembatasan berubah, dan tiap 30 detik sebagai detak jantung. Plugin `branding` membacanya dengan parsing ketat dan **diam** bila berkas hilang, rusak, atau lebih tua dari 5 menit, jadi kegagalan penulis status tidak mengganggu webmail.

Batasan: Dovecot memberi jawaban gagal yang sama untuk kata sandi salah dan akun yang dinonaktifkan, jadi Roundcube tidak bisa membedakannya saat login. Halaman login hanya menambahkan catatan agar menghubungi Diskominfo bila kata sandi benar tetapi tidak bisa masuk. Tes: `bash scripts/tests/test-account-status.sh`.

## Lihat juga

* [ANTREAN-TAHAN.md](ANTREAN-TAHAN.md): pembatasan, antrean tahan, kuota.
* [MENGELOLA-AKUN.md](MENGELOLA-AKUN.md): tugas harian di panel.
* [KEAMANAN.md](KEAMANAN.md): rancangan keamanan panel.
