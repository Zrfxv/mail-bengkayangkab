# Branding dan tema Roundcube

Folder ini dipasang ke Roundcube (hanya baca) di `/var/www/html/branding`. Tema adalah penyesuaian skin Elastic lewat CSS (`custom.css`), tanpa mengubah inti Roundcube dan tanpa memuat sumber daya dari internet.

## File yang dipakai

| File | Fungsi | Ukuran disarankan |
|------|--------|-------------------|
| `logo.png` | Logo di halaman login dan header. Jika ada, file ini dipakai lebih dulu. | PNG transparan, 512 x 512 px (rasio persegi) |
| `logo.svg` | Placeholder bawaan. Dipakai jika `logo.png` tidak ada. Boleh ditimpa dengan SVG logo resmi. | Vektor, rasio persegi |
| `favicon.ico` | Ikon tab browser. Dipasang menimpa favicon Elastic lewat `docker-compose.yml`. | ICO berisi 32 x 32 dan 16 x 16 px |
| `custom.css` | Palet warna, tipografi, halaman login, daftar pesan, mode gelap. | - |

## Mengganti dengan lambang resmi

Lambang Kabupaten Bengkayang belum ada di repositori; yang tersedia hanya placeholder abu-abu.

1. Simpan lambang sebagai `branding/logo.png` (atau timpa `branding/logo.svg`).
2. Simpan ikon tab sebagai `branding/favicon.ico` (menimpa placeholder).
3. Tidak ada konfigurasi yang perlu diubah. Terapkan: `docker compose up -d roundcube` (mount favicon baru butuh container dibuat ulang; untuk logo saja cukup `docker compose restart roundcube`).
4. Tekan Ctrl+F5 di browser agar cache logo dan CSS dibersihkan.

## Palet warna

Diambil dari lambang daerah. Ubah di blok `:root` pada `custom.css`.

| Variabel | Nilai | Pemakaian |
|----------|-------|-----------|
| `--brand` | `#0f5132` | Hijau tua: menu, tombol utama, tautan |
| `--accent` | `#f2b705` | Emas: garis aksen (jangan untuk teks di atas putih) |
| `--danger` | `#b42318` | Merah: peringatan, hapus, pesan bertanda |

Mode gelap otomatis mengikuti pengaturan perangkat (`prefers-color-scheme`). Kontras teks utama memenuhi WCAG AA.

## Pratinjau dan penyesuaian tema

`custom.css` dimuat langsung dari folder ini, jadi tidak perlu build ulang image.

1. Jalankan stack, lalu buka `https://mail.bengkayangkab.go.id` (atau alamat uji Anda).
2. Edit `branding/custom.css`, simpan, lalu muat ulang halaman dengan Ctrl+F5. Roundcube tidak perlu direstart untuk perubahan CSS.
3. Uji mode gelap lewat DevTools browser: Rendering, Emulate CSS `prefers-color-scheme`.
4. Uji tampilan ponsel lewat mode responsif DevTools (lebar 360, 768 dan 1024 px).
5. Teks di halaman login (nama instansi dan teks bantuan) ada di aturan `#login-form form::before` dan `::after` pada `custom.css`.

Selector Elastic dapat berbeda antarversi. Setelah menaikkan versi image Roundcube, periksa ulang halaman login, daftar pesan dan mode gelap.
