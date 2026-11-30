<?php
// Penyesuaian dan penguatan keamanan Roundcube untuk bengkayangkab.go.id
// Dimuat oleh entrypoint image setelah konfigurasi bawaan (nilai di sini yang berlaku).

// ---------- Tampilan ----------
// Lambang resmi: branding/Lambang_Kabupaten_Bengkayang.png.
// Folder branding/ dipasang di plugins/branding_assets agar dapat dilayani Roundcube 1.6 dan 1.7.
// Salinan web 200 px (sekitar 14 KB) dibuat dari berkas asli Lambang_Kabupaten_Bengkayang.png, yang tetap disimpan utuh.
define('ROUNDCUBE_LOGO', 'plugins/branding_assets/Lambang_Kabupaten_Bengkayang_200.png');

$config['product_name'] = 'Webmail Pemerintah Kabupaten Bengkayang';
$config['skin'] = 'elastic';
$config['skin_logo'] = [
    'elastic:*'     => ROUNDCUBE_LOGO,
    'elastic:login' => ROUNDCUBE_LOGO,
];
$config['language'] = 'id_ID';
$config['timezone'] = 'Asia/Pontianak';
$config['date_format'] = 'd/m/Y';
$config['time_format'] = 'H:i';
$config['username_domain'] = getenv('ROUNDCUBE_DOMAIN');
$config['display_product_info'] = 0;   // sembunyikan versi dan info produk
$config['login_autocomplete'] = 0;

// ---------- Rahasia ----------
// Dibuat acak oleh scripts/setup.sh (24 karakter alfanumerik, sekitar 143 bit) dan disimpan di .env.
$config['des_key'] = getenv('ROUNDCUBE_DES_KEY');

// ---------- Instalasi dan debug ----------
$config['enable_installer'] = false;
$config['devel_mode'] = false;
$config['debug_level'] = 0;
$config['sql_debug'] = false;
$config['imap_debug'] = false;
$config['smtp_debug'] = false;
$config['ldap_debug'] = false;
$config['imap_log_session'] = false;   // sesi IMAP memuat kata sandi
$config['smtp_log'] = false;
$config['log_driver'] = 'stdout';      // ke docker logs (berotasi), bukan file di kontainer
$config['log_logins'] = true;          // catat login (pengguna dan IP, tanpa kata sandi)
$config['log_date_format'] = 'Y-m-d H:i:s O';
$config['per_user_logging'] = false;

// ---------- HTTPS, proxy, dan sesi ----------
// Caddy (172.28.0.0/24) menghentikan TLS. Header X-Forwarded-* hanya dipercaya dari jaringan ini.
$config['proxy_whitelist'] = ['172.28.0.0/24'];
$config['use_https'] = true;
// force_https sengaja tidak diaktifkan: saling eksklusif dengan use_https. Caddy yang mengalihkan HTTP ke HTTPS.
$config['trusted_host_patterns'] = [preg_quote((string) getenv('MAIL_HOSTNAME'), '/')];
$config['session_lifetime'] = 30;      // menit tanpa aktivitas
$config['session_samesite'] = 'Lax';  // Strict memutus tautan dari surel lain ke webmail
$config['session_name'] = 'bkyg_sess';
$config['ip_check'] = true;            // aman karena IP klien nyata dibaca dari proxy_whitelist
$config['login_rate_limit'] = 3;       // batas percobaan login gagal per menit (dicatat per IP klien nyata)
$config['x_frame_options'] = 'sameorigin';

// ---------- Privasi dan isi surel ----------
$config['show_images'] = 0;            // gambar jarak jauh diblokir sampai pengguna mengizinkan
$config['mdn_requests'] = 0;           // jangan kirim tanda baca otomatis
$config['enable_spellcheck'] = false;  // pemeriksa ejaan eksternal/aspell dimatikan, pakai ejaan browser
$config['identities_level'] = 1;
$config['max_message_size'] = '25M';
$config['message_show_email'] = true;  // tampilkan alamat asli pengirim, bukan hanya nama

// ---------- Koneksi ke mailserver ----------
// Alamat memakai nama publik (alias jaringan Docker), sehingga sertifikat dapat diverifikasi.
// Mode uji (CADDY_TLS=internal) memakai sertifikat self-signed, jadi verifikasi dimatikan hanya pada mode itu.
$verify = (getenv('CADDY_TLS') ?: 'internal') !== 'internal';
$ctx = ['ssl' => [
    'verify_peer'       => $verify,
    'verify_peer_name'  => $verify,
    'allow_self_signed' => !$verify,
    'peer_name'         => getenv('MAIL_HOSTNAME'),
]];
$config['imap_conn_options'] = $ctx;
$config['smtp_conn_options'] = $ctx;
$config['managesieve_conn_options'] = $ctx;
$config['smtp_user'] = '%u';
$config['smtp_pass'] = '%p';

// ---------- Plugin ----------
// Aktif (diatur lewat ROUNDCUBEMAIL_PLUGINS di docker-compose.yml): archive, zipdownload, managesieve,
// newmail_notifier, emoticons, markasjunk, dan branding (tema). Semuanya bawaan image Roundcube.
// Plugin password tidak dipakai: format akun docker-mailserver tidak cocok dengan driver bawaannya
// dan Roundcube harus diberi hak tulis ke seluruh hash password (lihat docs/MENGELOLA-AKUN.md).
$config['managesieve_host'] = 'tls://' . getenv('MAIL_HOSTNAME');
$config['managesieve_port'] = 4190;
$config['managesieve_vacation'] = 1;   // menu "Balasan otomatis" (cuti) di Pengaturan
$config['archive_type'] = 'year';

// Notifikasi surel baru: judul tab dan notifikasi desktop (browser meminta izin sekali). Tanpa suara.
// Nilai ini hanya bawaan, tiap pengguna dapat mengubahnya di Pengaturan > Preferensi.
$config['newmail_notifier_basic'] = true;
$config['newmail_notifier_desktop'] = true;
$config['newmail_notifier_sound'] = false;

// markasjunk: tombol "Spam" memindahkan surel ke folder Junk. Tanpa driver pembelajar di Roundcube
// karena Rspamd di mailserver belajar sendiri dari folder Junk (RSPAMD_LEARN=1).
$config['markasjunk_learning_driver'] = null;
$config['markasjunk_read_spam'] = true;
