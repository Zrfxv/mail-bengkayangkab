# Branding dan tema Roundcube

Folder ini dipasang ke Roundcube (hanya baca) di `/var/www/html/plugins/branding_assets`. Tema adalah penyesuaian skin Elastic lewat CSS (`custom.css`), tanpa mengubah inti Roundcube dan tanpa memuat sumber daya dari internet.

## File yang dipakai

| File | Fungsi | Keterangan |
|------|--------|------------|
| `Lambang_Kabupaten_Bengkayang.png` | Lambang resmi di halaman login dan header webmail. | PNG transparan 1145 x 1600 px (potret), sekitar 779 KB. Nama file ini dirujuk di `config/roundcube/custom.inc.php` dan `branding/custom.css`. |
| `Lambang_Kabupaten_Bengkayang_200.png` | Salinan web (200 x 279 px, sekitar 14 KB) yang benar-benar dimuat browser lewat `skin_logo`. | Turunan dari berkas asli di atas, yang tetap menjadi acuan (kanonik) dan arsip. Dibuat ulang dengan perintah di bagian "Ukuran file". |
| `favicon.ico` | Ikon tab browser. Dipasang menimpa favicon Elastic lewat `docker-compose.yml`. | Dibuat dari lambang, berisi 16, 32, dan 48 px. |
| `custom.css` | Tema: rel menu terang, sidebar, daftar pesan, halaman login, mode gelap, ponsel. | Dimuat oleh plugin `branding`. |
| `watermark.html` | Halaman kosong di panel pratinjau (saat tidak ada pesan dipilih): lambang pudar berbayang, mengikuti mode terang dan gelap. | Dipasang menimpa `skins/elastic/watermark.html` lewat `docker-compose.yml`. Panel pratinjau adalah iframe terpisah, jadi `custom.css` tidak berlaku di sana dan gayanya ada di berkas ini. Memuat lambang dari `../../plugins/branding_assets/Lambang_Kabupaten_Bengkayang_200.png`. Perlu `docker compose up -d roundcube` setelah diubah pertama kali. |
| `custom.js` | Pelengkap kecil: tombol Tulis besar di sidebar, lingkaran inisial pengguna, tombol kepadatan, teks dan warna peringatan kuota. | Dimuat oleh plugin `branding` dari asal yang sama (`script-src 'self'` di CSP). Tanpa pustaka dan tanpa permintaan jaringan. Bila gagal dimuat, webmail tetap berfungsi. |

Folder ini dipasang hanya-baca ke `/var/www/html/plugins/branding_assets` pada kontainer Roundcube (di bawah `plugins/` agar dapat dilayani Roundcube 1.6 maupun 1.7). Cara memuat ulang setelah mengubah file ada di bagian "Memuat ulang perubahan" di bawah. Perubahan `favicon.ico` memerlukan `docker compose up -d roundcube`.

## Membuat ulang favicon

Favicon dibuat dari lambang memakai Pillow (Python), dipotong persegi lalu diperkecil:

```bash
python3 -m venv /tmp/v && /tmp/v/bin/pip install pillow
/tmp/v/bin/python - <<'PY'
from PIL import Image
im = Image.open('branding/Lambang_Kabupaten_Bengkayang.png').convert('RGBA')
im = im.crop(im.getbbox())
s = max(im.size)
c = Image.new('RGBA', (s, s), (0, 0, 0, 0))
c.paste(im, ((s - im.width) // 2, (s - im.height) // 2))
c.resize((256, 256), Image.LANCZOS).save('branding/favicon.ico', sizes=[(16, 16), (32, 32), (48, 48)])
PY
```

## Ukuran file

Berkas asli `Lambang_Kabupaten_Bengkayang.png` (779 KB) tidak dimuat browser. `skin_logo` di `config/roundcube/custom.inc.php` memakai salinan `Lambang_Kabupaten_Bengkayang_200.png` (sekitar 14 KB). Jika berkas asli diganti, buat ulang salinannya:

```bash
python3 -m venv /tmp/v && /tmp/v/bin/pip install pillow
/tmp/v/bin/python - <<'PY'
from PIL import Image
im = Image.open('branding/Lambang_Kabupaten_Bengkayang.png').convert('RGBA')
w = 200
r = im.resize((w, round(im.height * w / im.width)), Image.LANCZOS)
r.quantize(256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE).save('branding/Lambang_Kabupaten_Bengkayang_200.png', optimize=True)
PY
```

## Palet warna

Diambil dari lambang daerah. Ubah di blok `:root` pada `custom.css`. Warna tombol Tulis dan kuota punya nilai sendiri di `:root` (terang) dan `html.dark-mode` (gelap).

| Variabel | Nilai | Pemakaian |
|----------|-------|-----------|
| `--brand` | `#0f5132` | Hijau tua: menu, tombol utama, tautan |
| `--accent` | `#f2b705` | Emas: hanya garis aksen dekoratif di tepi atas halaman login (bukan untuk fokus, bayangan, atau tombol Tulis) |
| `--danger` | `#b42318` | Merah: peringatan, hapus, pesan bertanda |

Mode gelap diatur lewat kelas `dark-mode` pada `<html>` yang dipasang Elastic. Kelas itu mengikuti pengaturan perangkat (`prefers-color-scheme`) sampai pengguna menekan tombol Mode gelap di rel menu (disimpan di cookie `colorMode`). Karena itu variabel gelap di `custom.css` ada di `html.dark-mode`, bukan di `@media (prefers-color-scheme)`. Kontras teks utama dihitung di atas 4,5:1 (WCAG AA), tetapi belum diperiksa dengan alat ukur di browser.

## Tampilan sebelum dan sesudah

Sebelum (commit sebelumnya): skin Elastic bawaan dengan rel menu hijau tua tegas, warna hijau di tombol dan item terpilih, login berlatar gradasi hijau. Struktur dan bentuk masih bawaan Elastic (sudut kecil, garis pemisah, daftar tiga kolom rata).

Sesudah:

| Area | Perubahan |
|---|---|
| Login | Latar terang berlapis cahaya hijau, kartu bersudut 28 px dengan bayangan lembut, judul "Email Resmi Pemerintah Kabupaten Bengkayang" dan catatan "Lupa password? Silakan hubungi Diskominfo Kabupaten Bengkayang." (HTML dari plugin `branding`, hook `template_object_loginform`), tombol masuk berbentuk pil. Garis hijau-emas di tepi atas. |
| Rel menu kiri | Latar menyatu dengan halaman, ikon dalam "pil" yang terisi hijau muda saat dipilih (gaya Gmail). Label kecil di bawah ikon. Lambang di atas. |
| Tombol Tulis | Pil besar di atas daftar folder (dibuat `custom.js`). Warnanya mengikuti mode: terang = putih dengan ikon hijau tua (kontras 9:1) dan bayangan lembut, gelap = hijau gelap dengan ikon dan garis tepi putih. Tanpa warna emas. Warna diatur variabel `--compose-*` di `:root` dan `html.dark-mode`. Di layar di bawah 1201 px, atau bila JS gagal, tombol berbentuk kotak di rel menu. Di ponsel berupa tombol melayang. |
| Kuota | Batang penyimpanan di dasar sidebar dengan teks `1,2 GB dari 2 GB (60%)`. Hijau, kuning tua mulai 80%, merah mulai 90% (`--quota-*`, terang dan gelap). Tampil hanya bila server melaporkan kuota (lihat docs/MENGELOLA-AKUN.md bagian 5a). |
| Sidebar folder | Tanpa latar dan garis, folder berbentuk pil, folder terpilih berlatar hijau muda dan tulisan hijau tebal, jumlah belum dibaca berupa angka polos. Lingkaran inisial dan nama pengguna di atas. |
| Daftar pesan | Disajikan sebagai kartu putih bersudut 18 px dengan bayangan. Baris belum dibaca: putih dan tebal. Baris sudah dibaca: abu-abu sangat muda. Baris tinggi 60 sampai 70 px (nyaman). |
| Kotak cari | Pil abu-hijau muda di atas daftar, berbayang dan berbingkai hijau saat fokus. |
| Panel baca | Kartu putih bersudut, subjek besar tipis, foto kontak bulat. |
| Halaman login | Kolom tengah bisa digulir (tidak lagi terdorong turun oleh `top: 16vh` bawaan Elastic), logo lebih besar (96 sampai 160 px, mengikuti tinggi layar) dengan jarak dekat ke kartu, kartu selebar 560 px agar judul muat satu baris. Bila harus dua baris, "Kabupaten Bengkayang" tetap utuh (`.gm-nowrap` di `branding.php`). |
| Rel menu | Semua item (Tulis, E-mail, Kontak, Pengaturan, Mode terang, Informasi, Keluar) memakai ubin yang sama dengan tombol Tulis: ukuran, sudut 18 px, jarak, ikon di atas label, keadaan terpilih, hover, dan `:focus-visible`, di mode terang dan gelap. Di layar pendek ubin dimampatkan (tinggi di bawah 700 px), menjadi hanya ikon (di bawah 520 px), dan rel bisa digulir. |
| Fokus daftar pesan | Baris pertama tidak tampak terfokus saat baru masuk atau memakai mouse. Indikator fokus baru tampil setelah tombol keyboard dipakai (kelas `gm-kbd` pada `<html>`, diatur `custom.js`). Bila `custom.js` gagal dimuat, indikator pada daftar pesan tetap tersembunyi. |
| Tombol pemberitahuan | Tombol dalam kotak "konten jarak jauh diblokir" (`#message-objects .boxbuttons .btn`), kotak `.boxwarning`/`.boxinformation`, dan tautan header pesan (`.header-links a`) berbentuk pil hijau lambang (terisi untuk aksi utama, bergaris untuk aksi kedua), terang dan gelap. |
| Tulis surel | Kartu dengan bayangan lebih dalam dan jarak dari tepi, tombol Kirim berbentuk pil. |
| Mode gelap | Hijau kehitaman, kartu sedikit lebih terang dari latar, tombol Tulis hijau gelap berikon dan garis tepi putih. |
| Ponsel | Satu kolom penuh, tanpa kartu melayang, tombol sentuh minimal 44 px. |

### Keterbatasan yang jujur

- **Belum dilihat di browser.** CSS ditulis dengan membaca kode sumber skin Elastic 1.7.7 (struktur HTML dan LESS), dan diperiksa kurung kurawalnya. Alat uji browser tidak tersedia saat ini, jadi tampilan belum dicek visual. Setelah deploy, periksa semua halaman di bagian "Pratinjau". Jika ada yang janggal, laporkan beserta tangkapan layar.
- **Daftar pesan tetap dua baris** (pengirim di atas, subjek di bawah) dan ada di kolom sendiri di sebelah panel baca. Elastic hanya mendukung tata letak "widescreen" (`supported_layouts` di `skins/elastic/meta.json`). Daftar satu baris selebar layar seperti Gmail memerlukan skin lain atau perubahan templat, dan itu di luar pendekatan CSS ini.
- **Kotak cari berada di kolom daftar**, bukan di bilah atas penuh. Memindahkannya memerlukan perubahan templat Elastic.
- **Ikon** memakai Font Awesome 5 yang sudah dibawa Elastic (font lokal), bukan ikon Material. Bentuknya mirip dan tidak ada panggilan ke luar.
- **Tombol aksi saat kursor di atas baris** (arsip, hapus, tandai baca) tidak ada di Elastic dan tidak dapat ditambah lewat CSS. Hanya ikon bendera yang muncul saat kursor di atas baris.
- **Lingkaran inisial dan tombol Tulis di sidebar** dibuat oleh `custom.js`. Tombol Tulis berupa tautan biasa ke `?_task=mail&_action=compose`, tidak memanggil fungsi internal Roundcube.

## Kepadatan: nyaman dan ringkas

Tombol "Nyaman" atau "Ringkas" ada di rel menu bagian bawah. Pilihan disimpan di browser pengguna (`localStorage`, kunci `bkyg_density`), tidak di server. "Ringkas" memperkecil jarak antarbaris daftar pesan. Pengguna dapat mengubahnya sendiri. Bila JS diblokir, tampilan tetap "Nyaman".

## Plugin Roundcube yang diaktifkan

Dipasang lewat `ROUNDCUBEMAIL_PLUGINS` di `docker-compose.yml` dan diatur di `config/roundcube/custom.inc.php`. Semuanya sudah ada di image `roundcube/roundcubemail:1.7.7-apache`, tidak perlu build image khusus.

| Plugin | Fungsi | Catatan dengan docker-mailserver |
|---|---|---|
| `archive` | Tombol Arsip (folder per tahun) | Sudah aktif sebelumnya. |
| `zipdownload` | Unduh semua lampiran sebagai ZIP | Sudah aktif sebelumnya. |
| `managesieve` | Filter surel, penerusan, dan balasan otomatis (cuti) | Terhubung ke ManageSieve DMS (port 4190, `ENABLE_MANAGESIEVE: 1`). Menu Balasan otomatis diaktifkan lewat `managesieve_vacation`. |
| `newmail_notifier` | Penanda surel baru di judul tab dan notifikasi desktop | Bawaan diaktifkan. Browser meminta izin sekali. Pengguna bisa mengubahnya di Pengaturan > Preferensi. |
| `emoticons` | Mengubah emotikon teks (misalnya `:)`) di surel teks biasa menjadi emoji | Memakai karakter emoji Unicode, tanpa gambar dan tanpa sumber luar. Bukan pemilih emoji di editor. |
| `markasjunk` | Tombol "Spam" memindahkan surel ke folder Junk | Tanpa driver pembelajar. Rspamd di DMS belajar dari folder Junk (`RSPAMD_LEARN: 1`) sesuai dokumentasi DMS. Belum diuji di sini. |

Plugin `password` tidak diaktifkan, alasannya di [docs/MENGELOLA-AKUN.md](../docs/MENGELOLA-AKUN.md#8-mengapa-pengguna-belum-bisa-ganti-password-sendiri-di-webmail).

Aplikasikan plugin baru dengan `docker compose up -d roundcube` (variabel lingkungan berubah, sehingga kontainer dibuat ulang). Memori: plugin-plugin ini kecil. Batas `mem_limit` Roundcube tidak diubah.

## Memuat ulang perubahan

Perubahan hanya pada `custom.css` atau `custom.js` (berkas dipasang hanya-baca dari folder ini):

1. Simpan berkas.
2. Browser: hard refresh (Ctrl+F5, atau Ctrl+Shift+R). Roundcube menambahkan stempel waktu berkas ke URL CSS dan JS, sehingga biasanya cukup muat ulang biasa. Bila tampilan lama masih muncul, hapus cache browser untuk situs ini.
3. Bila tidak berubah: `docker compose restart roundcube`.

Perubahan `docker-compose.yml` (daftar plugin, mount) atau `config/roundcube/custom.inc.php`:

```bash
docker compose up -d roundcube      # membuat ulang kontainer bila compose berubah
docker compose restart roundcube    # cukup untuk perubahan custom.inc.php
```

Cache sisi server Roundcube (templat yang dikompilasi dan pengaturan) tersimpan di dalam kontainer. `restart` atau `up -d` mengosongkan cache sementara, dan tidak menghapus surel atau data pengguna (`data/roundcube/db`).

Bila CSP memblokir sesuatu setelah perubahan, lihat konsol browser (F12) dan [docs/KEAMANAN.md](../docs/KEAMANAN.md). Tema ini tidak memuat sumber dari luar, jadi CSP di `config/caddy/Caddyfile` tidak diubah.

## Pratinjau dan penyesuaian tema

`custom.css` dimuat langsung dari folder ini, jadi tidak perlu build ulang image.

1. Jalankan stack, lalu buka `https://mail.bengkayangkab.go.id` (atau alamat uji Anda).
2. Edit `branding/custom.css` (atau `custom.js`), simpan, lalu muat ulang halaman dengan Ctrl+F5. Roundcube tidak perlu direstart untuk perubahan CSS.
   Halaman yang diperiksa: login, kotak masuk (daftar dan panel baca), tulis surel, pengaturan, kontak, mode gelap (tombol di rel menu), dan lebar 360 px.
3. Uji mode gelap dengan tombol Mode gelap di rel menu, atau lewat DevTools: Rendering, Emulate CSS `prefers-color-scheme`.
4. Uji tampilan ponsel lewat mode responsif DevTools (lebar 360, 768 dan 1024 px).
5. Teks di halaman login (nama instansi dan teks bantuan) ada di aturan `#login-form form::before` dan `::after` pada `custom.css`.

Selector disusun dari kode Elastic 1.7.7 (`templates/*.html`, `styles/*.less`). Selector Elastic dapat berbeda antarversi. Setelah menaikkan versi image Roundcube, periksa ulang halaman login, daftar pesan dan mode gelap.

## Perbaikan login dan tombol Tulis

Selektor yang diubah di `custom.css`:

- `--focus` dan `--focus-ring` kini hijau (terang `#0f5132`, gelap `#5fcf97`), bukan biru. Aturan fokus global untuk `input` dan `textarea` tidak lagi memakai `outline`, sehingga kotak biru pada kolom Username (fokus otomatis saat halaman dibuka) hilang. Gantinya border hijau dan cincin tipis.
- `#login-form .form-control:focus`, `#login-form input:focus`: fokus kolom login.
- `#rcmloginsubmit`, `.btn.btn-primary`, `.button.mainaction` (normal, hover, aktif, fokus): hijau di mode terang dan gelap.
- `--compose-*`, `a.gm-compose`, `#layout-menu #taskmenu .action-buttons a.compose`, `.floating-action-buttons a.button`: tanpa emas. Terang putih berikon hijau tua, gelap hijau gelap berikon dan bergaris putih.
- Cahaya emas pada latar login diganti hijau lembut. Emas tersisa hanya di `--accent` (garis tipis atas login) dan warna peringatan kuota 80% (batang kuota, bukan kontrol interaktif).

## Rel menu hanya ikon dan fokus kolom Penerima

**Rel menu kiri.** Ubin (Tulis, E-mail, Kontak, Pengaturan, Mode gelap, Informasi, Keluar) kini hanya menampilkan ikon, persegi 44 px dengan jarak 8 px, tanpa garis tepi (sebelumnya garis putih di mode gelap). Ubin berisi warna tipis (`--tile-bg`), hover sedikit lebih pekat, ubin aktif terisi penuh hijau (`--tile-sel-bg`). Garis fokus hanya muncul untuk keyboard (`:focus-visible`). Rel dipersempit menjadi 60 px (`--rail-w`). Label teks (`.inner`) disembunyikan dengan teknik visually-hidden sehingga tetap dibaca pembaca layar. `custom.js` (`initRailTitles`) memasang `title` dari label sebagai tooltip, dan menyinkronkannya saat kursor atau fokus masuk karena label Mode terang/gelap berubah saat diklik.

**Kolom Penerima (Kepada, Cc, Bcc, Balas-ke).** Roundcube mengganti input dengan `<ul class="form-control recipient-input">` berisi pil `li.recipient` dan `li.input > input`. Aturan umum `input:focus` (cincin hijau, `!important`) ikut mengenai input kecil di dalamnya, sehingga tampak kotak dalam kotak. Kini hanya `ul` yang memiliki garis tepi dan cincin fokus (`.focus` atau `:focus-within`, warna sama dengan kolom Judul), input kecil polos, dan pil alamat bulat tanpa garis tepi. Berlaku di mode terang dan gelap, juga untuk Cc dan Bcc. Kolom Dari (`select`) memakai radius yang sama dan sisi kanannya menyatu dengan tombol di sebelahnya.

**Belum diuji.** Diperiksa dengan Chromium headless pada tiruan HTML dan CSS Elastic 1.7.7 hasil kompilasi (rel menu, kolom Penerima dan Judul, terang dan gelap). Belum diuji di Roundcube sungguhan: tata letak formulir tulis surel asli (tiruan tidak memuat grid Elastic penuh), perilaku tooltip, tampilan Cc/Bcc setelah ditambahkan lewat menu, dan layar ponsel (di bawah 481 px tidak diubah).
