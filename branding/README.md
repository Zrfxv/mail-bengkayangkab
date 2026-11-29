# Branding dan tema Roundcube

Folder ini dipasang ke Roundcube (hanya baca) di `/var/www/html/plugins/branding_assets`. Tema adalah penyesuaian skin Elastic lewat CSS (`custom.css`), tanpa mengubah inti Roundcube dan tanpa memuat sumber daya dari internet.

## File yang dipakai

| File | Fungsi | Keterangan |
|------|--------|------------|
| `Lambang_Kabupaten_Bengkayang.png` | Lambang resmi di halaman login dan header webmail. | PNG transparan 1145 x 1600 px (potret), sekitar 779 KB. Nama file ini dirujuk di `config/roundcube/custom.inc.php` dan `branding/custom.css`. |
| `favicon.ico` | Ikon tab browser. Dipasang menimpa favicon Elastic lewat `docker-compose.yml`. | Dibuat dari lambang, berisi 16, 32, dan 48 px. |
| `custom.css` | Palet warna, tipografi, halaman login, daftar pesan, mode gelap. | - |

Folder ini dipasang hanya-baca ke `/var/www/html/plugins/branding_assets` pada kontainer Roundcube (di bawah `plugins/` agar dapat dilayani Roundcube 1.6 maupun 1.7). Setelah mengubah file, cukup `docker compose restart roundcube` lalu Ctrl+F5 di browser. Perubahan `favicon.ico` memerlukan `docker compose up -d roundcube`.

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

Lambang berukuran 779 KB. Browser mengunduhnya sekali lalu menyimpannya di cache. Bila halaman login terasa lambat di jaringan lambat, buat salinan kecil (misalnya lebar 240 px) dengan nama berbeda, lalu ubah satu baris `ROUNDCUBE_LOGO` di `config/roundcube/custom.inc.php`. Berkas asli tetap disimpan di folder ini.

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
