# Mengelola akun email

Saat ini **tidak ada panel admin web**. Akun dikelola lewat terminal di server (container Proxmox tempat Docker berjalan), memakai skrip repo ini dan perintah `setup` bawaan docker-mailserver (DMS). Pengguna biasa hanya memakai webmail untuk membaca dan mengirim surel, mengatur filter, dan balasan otomatis. Mengganti password sendiri lewat webmail belum tersedia (alasan di [bagian 8](#8-mengapa-pengguna-belum-bisa-ganti-password-sendiri-di-webmail)).

Semua perintah di bawah dijalankan di folder repo (contoh `/opt/mail`) dan memakai nama kontainer `mailserver` seperti di `docker-compose.yml`. Perintah `docker exec` dengan `-it` diperlukan bila perintah menanyakan password.

## Ringkasan

| Tugas | Perintah |
|---|---|
| Tambah banyak akun dari CSV | `scripts/add-accounts-from-csv.sh [--dry-run] [file.csv]` |
| Tambah satu akun | `docker exec -it mailserver setup email add user@bengkayangkab.go.id` |
| Ganti password | `docker exec -it mailserver setup email update user@bengkayangkab.go.id` |
| Hapus akun | `docker exec -it mailserver setup email del user@bengkayangkab.go.id` |
| Daftar akun | `docker exec mailserver setup email list` |
| Atur kuota | `docker exec mailserver setup quota set user@bengkayangkab.go.id 2G` |
| Alias | `docker exec mailserver setup alias add\|del\|list ...` |
| DKIM | `docker exec mailserver setup config dkim domain bengkayangkab.go.id keysize 2048 selector mail` |

Daftar semua perintah dan opsinya: `docker exec mailserver setup help`.

## 1. Menambah akun

### Banyak akun sekaligus (disarankan)

1. Isi `migration/accounts.csv` (salin dari `migration/accounts.csv.example`, lalu `chmod 600`):

   ```
   email,old_password,new_password,quota_mb
   nama@bengkayangkab.go.id,PASSWORD_LAMA,PASSWORD_BARU_MIN_10_KARAKTER,1024
   ```

   `old_password` hanya dipakai untuk migrasi dari cPanel. Bila bukan untuk migrasi, isi sembarang teks tanpa koma. Password baru minimal 10 karakter dan tidak boleh mengandung koma. `quota_mb` bawaan 1024 bila kosong.

2. Uji, lalu jalankan:

   ```bash
   sudo scripts/add-accounts-from-csv.sh --dry-run
   sudo scripts/add-accounts-from-csv.sh
   sudo docker exec mailserver setup email list
   ```

   Skrip membuat hash SHA512-CRYPT di host (`openssl passwd -6 -stdin`), menulisnya ke `config/dms/postfix-accounts.cf`, lalu memanggil `setup quota set`. Akun aktif beberapa detik kemudian. Bila akun sudah ada, password dan kuotanya diperbarui sesuai CSV.

3. Hapus CSV bila tidak dipakai lagi: `shred -u migration/accounts.csv`.

### Satu akun

```bash
sudo docker exec -it mailserver setup email add nama@bengkayangkab.go.id
```

Perintah meminta password secara interaktif. Hindari menulis password sebagai argumen (`... add user pass`), karena tampil di riwayat shell dan daftar proses.

## 2. Mengganti password

```bash
sudo docker exec -it mailserver setup email update nama@bengkayangkab.go.id
```

Alternatif: ubah kolom `new_password` di CSV, lalu jalankan `scripts/add-accounts-from-csv.sh` (akun yang sudah ada diperbarui). Password baru berlaku untuk webmail dan semua aplikasi surel (IMAP/SMTP). Sesi webmail yang sedang terbuka tetap berjalan sampai habis (30 menit tanpa aktivitas).

## 3. Menghapus akun

```bash
sudo docker exec -it mailserver setup email del nama@bengkayangkab.go.id
```

Perintah ini dapat menanyakan apakah data kotak surel ikut dihapus. Data yang sudah terhapus tidak dapat dipulihkan kecuali dari backup (`scripts/backup.sh`). Cek opsinya lebih dulu dengan `docker exec mailserver setup help`. Bila hanya ingin menonaktifkan sementara, ganti password dengan nilai acak panjang lewat `setup email update`.

## 4. Melihat akun dan kuota

```bash
sudo docker exec mailserver setup email list
sudo docker exec mailserver doveadm quota get -u nama@bengkayangkab.go.id
```

Kuota dipakai karena `ENABLE_QUOTAS: 1` di `docker-compose.yml`. Pengguna juga melihat pemakaian kuota di kiri bawah webmail.

## 5. Mengatur kuota

```bash
sudo docker exec mailserver setup quota set nama@bengkayangkab.go.id 2G
sudo docker exec mailserver setup quota del nama@bengkayangkab.go.id    # tanpa batas
```

Satuan umum: `500M`, `2G`. Bila surel masuk ditolak atau imapsync berhenti dengan "Disk quota exceeded", naikkan kuota akun yang bersangkutan.

## 6. Alias dan penerusan

Alias adalah alamat tambahan yang menerima surel lalu mengantarkannya ke kotak surel lain.

```bash
sudo docker exec mailserver setup alias list
sudo docker exec mailserver setup alias add info@bengkayangkab.go.id nama@bengkayangkab.go.id
sudo docker exec mailserver setup alias del info@bengkayangkab.go.id nama@bengkayangkab.go.id
```

Penerusan ke alamat di luar domain memakai perintah yang sama dengan tujuan eksternal:

```bash
sudo docker exec mailserver setup alias add nama@bengkayangkab.go.id nama.pribadi@gmail.com
```

Catatan penerusan eksternal:

- Surel yang diteruskan ke penyedia lain (mis. Gmail) dapat gagal SPF di tujuan karena pengirim aslinya bukan server ini. Bila banyak yang masuk spam atau ditolak, pertimbangkan tidak meneruskan.
- Pengguna dapat membuat aturan penerusan sendiri dan balasan otomatis (cuti) di webmail: **Pengaturan > Filter** dan **Pengaturan > Balasan otomatis** (plugin `managesieve` aktif, terhubung ke port 4190 di mailserver).

## 7. Akun postmaster/admin

Tidak ada akun "admin" khusus. `POSTMASTER_ADDRESS` di `docker-compose.yml` diisi dari `ADMIN_EMAIL` di `.env` (bawaan `postmaster@bengkayangkab.go.id`). Alamat itu menerima laporan DMARC dan TLS-RPT serta pemberitahuan sistem, jadi akunnya harus ada. Buat dengan CSV atau `setup email add` seperti di atas. Pengelolaan akun tetap lewat terminal server, bukan lewat akun ini.

`scripts/setup.sh` hanya mencetak catatan bila akun `ADMIN_EMAIL` belum ada.

## 8. Mengapa pengguna belum bisa ganti password sendiri di webmail

Plugin `password` bawaan Roundcube tidak diaktifkan. Alasannya:

- DMS menyimpan akun di `config/dms/postfix-accounts.cf` dengan format `email|{SHA512-CRYPT}hash`. Driver bawaan plugin yang paling mendekati (`dovecot_passwdfile`) membaca baris berformat `pengguna:hash` yang dipisah titik dua, sehingga tidak cocok dengan berkas ini (dibaca dari kode Roundcube 1.7.7).
- Agar plugin dapat menulis password, kontainer Roundcube harus diberi akses tulis ke berkas yang berisi hash semua akun. Roundcube adalah aplikasi yang terbuka ke internet. Bila ia diretas, penyerang dapat mengganti password akun mana pun. Itu menambah risiko besar untuk fitur kecil.
- Hasil tulis ke berkas itu juga harus tetap berformat dan berizin yang dibaca DMS. Itu belum diuji di server ini.

Karena itu penggantian password dilakukan administrator (bagian 2). Bila kelak diperlukan, jalur yang lebih aman adalah driver khusus yang memanggil layanan kecil terpisah dengan hak terbatas, bukan memberi Roundcube akses tulis langsung. Itu belum dibuat.

## 9. DKIM

DKIM dibuat oleh `scripts/setup.sh` (selector `mail`, 2048 bit). Kunci berada di `config/dms/rspamd/dkim/` dan kunci publiknya di berkas `*public.dns.txt`. Untuk membuat ulang (mis. kunci bocor):

```bash
sudo docker exec mailserver setup config dkim domain bengkayangkab.go.id keysize 2048 selector mail
sudo docker restart mailserver
sudo cat config/dms/rspamd/dkim/*public.dns.txt
```

Perbarui TXT `mail._domainkey.bengkayangkab.go.id` di DNS dengan isi baru. Detail DNS ada di [DNS-DAN-KEAMANAN.md](DNS-DAN-KEAMANAN.md) dan [PANDUAN-DEPLOY.md](PANDUAN-DEPLOY.md#11-rekaman-dns-spf-dkim-dmarc). Bila sudah ada kunci untuk selector yang sama, perintah di atas dapat menolak menimpa. Gunakan selector baru (mis. `mail2`) lalu perbarui DNS dengan nama selector itu.

## 10. Panel admin web: perlu atau tidak?

Ada beberapa proyek komunitas untuk mengelola DMS lewat web. Tabel berikut dibuat dari halaman GitHub proyek (dibaca November 2026). Pemakaian memori tidak diukur di server ini.

| Pilihan | Keadaan | Catatan |
|---|---|---|
| CLI dan CSV (yang dipakai sekarang) | Tidak ada tambahan | 0 MB tambahan. Tidak ada permukaan serangan baru. Perlu akses SSH ke server. |
| [docker-mailserver/docker-mailserver-admin](https://github.com/docker-mailserver/docker-mailserver-admin) | Repo di organisasi DMS, README menyebut "in development", commit terakhir Oktober 2021 | Tidak dipakai: tidak terawat. |
| [audioscavenger/dms-gui](https://github.com/audioscavenger/dms-gui) | Aktif (commit Oktober 2026), 7 bintang | Membuat akun lewat `setup` di DMS memakai `docker.sock` dan menyisipkan REST API ke kontainer DMS yang menjalankan perintah sistem (dari README proyek). Kata sandi ikut disimpan di basis data GUI. |
| [dunaj-dev/docker-mailserver-GUI](https://github.com/dunaj-dev/docker-mailserver-GUI) | Aktif (commit Oktober 2025), 38 bintang | Aplikasi Node.js dan React. Belum diperiksa lebih jauh. |
| Mailcow, Mailu, dan sejenisnya | Suite email lengkap, bukan tambahan untuk DMS | Mengganti seluruh stack. Di luar lingkup dan memakan RAM jauh lebih besar. |

Risiko memasang panel admin:

- **Hak istimewa tinggi.** Panel yang memanggil `docker exec` lewat `docker.sock` setara akses root ke host. Kebocoran panel berarti seluruh server dan semua surel terambil.
- **Permukaan serangan baru** di internet: login, sesi, dan dependensi Node.js yang harus diperbarui rutin. Proyeknya kecil dan jarang diaudit.
- **Memori.** Satu proses Node.js biasanya puluhan sampai ratusan MB. Untuk host 4 GB, `.env.example` menyarankan batas mailserver 2048m, Roundcube 384m, Caddy 128m (total 2,6 GB, sisanya untuk sistem dan cache), jadi ruangnya sempit.
- **Beban kerja.** Jumlah akun puluhan sampai ratusan dan jarang berubah, sehingga CLI atau CSV cukup.

**Rekomendasi:** tetap pakai CLI dan CSV. Tidak ada GUI yang aman dan kecil secara jelas, jadi tidak ada yang dipasang. Bila instansi ingin pengelolaan lewat web, jalankan panel hanya di jaringan internal atau lewat VPN, jangan ditempatkan di belakang `mail.bengkayangkab.go.id` yang terbuka ke internet, tambahkan autentikasi di proxy, dan uji dulu di server terpisah.
