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

## Lihat juga

* [ANTREAN-TAHAN.md](ANTREAN-TAHAN.md): pembatasan, antrean tahan, kuota.
* [MENGELOLA-AKUN.md](MENGELOLA-AKUN.md): tugas harian di panel.
* [KEAMANAN.md](KEAMANAN.md): rancangan keamanan panel.
