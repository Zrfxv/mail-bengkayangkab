<?php
// Penyesuaian Roundcube untuk bengkayangkab.go.id

// Logo: pakai branding/logo.png jika ada, jika tidak branding/logo.svg (placeholder).
// Cukup menaruh file di folder branding/, tanpa mengubah konfigurasi.
define('ROUNDCUBE_LOGO', file_exists('/var/www/html/branding/logo.png') ? 'branding/logo.png' : 'branding/logo.svg');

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
$config['des_key'] = getenv('ROUNDCUBE_DES_KEY');

// Sembunyikan versi, hanya domain instansi
$config['username_domain'] = getenv('ROUNDCUBE_DOMAIN');
$config['display_product_info'] = 0;

// Koneksi ke mailserver lewat jaringan Docker internal.
// Sertifikat tidak diverifikasi karena nama host internal ("mailserver").
$ctx = ['ssl' => ['verify_peer' => false, 'verify_peer_name' => false, 'allow_self_signed' => true]];
$config['imap_conn_options'] = $ctx;
$config['smtp_conn_options'] = $ctx;
$config['smtp_user'] = '%u';
$config['smtp_pass'] = '%p';

// Lampiran dan sesi
$config['max_message_size'] = '25M';
$config['session_lifetime'] = 60;
$config['ip_check'] = true;
$config['login_autocomplete'] = 0;

// Plugin
$config['managesieve_host'] = 'tls://mailserver';
$config['managesieve_port'] = 4190;
$config['managesieve_conn_options'] = $ctx;
$config['archive_type'] = 'year';
