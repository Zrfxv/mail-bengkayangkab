# Branding Roundcube

Folder ini dipasang ke Roundcube di `/var/www/html/branding`.

## Memasang logo instansi

1. Siapkan logo (disarankan PNG transparan atau SVG, tinggi sekitar 56 sampai 80 px).
2. Simpan sebagai `branding/logo.svg` (menimpa placeholder) atau `branding/logo.png`.
3. Jika memakai PNG, ubah `ROUNDCUBE_LOGO` di `config/roundcube/custom.inc.php` menjadi `branding/logo.png`.
4. Muat ulang: `docker compose restart roundcube`, lalu tekan Ctrl+F5 di browser.

Warna utama diubah di `branding/custom.css` (variabel `--brand-color`).
