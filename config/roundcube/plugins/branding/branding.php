<?php
/**
 * Plugin kecil: memuat CSS dan JS kustom dari branding/custom.css dan branding/custom.js
 * (dipasang di plugins/branding_assets/custom.css, lihat docker-compose.yml)
 */
class branding extends rcube_plugin
{
    public $task = 'login|mail|settings|addressbook';

    public function init()
    {
        $this->add_hook('render_page', [$this, 'render_page']);
        $this->add_hook('template_object_loginform', [$this, 'login_form']);
    }

    /**
     * Teks halaman login sebagai HTML biasa (tanpa skrip, aman untuk CSP).
     * Penataan ada di branding/custom.css (.gm-login-title, .gm-login-sub, .gm-login-note).
     */
    public function login_form($args)
    {
        $head = '<h2 class="gm-login-title">Email Resmi Pemerintah <span class="gm-nowrap">Kabupaten&nbsp;Bengkayang</span></h2>'
            . '<p class="gm-login-sub">Masuk dengan alamat email dan kata sandi instansi Anda.</p>';
        $note = '<p class="gm-login-note">Lupa password? Silakan hubungi Diskominfo <span class="gm-nowrap">Kabupaten&nbsp;Bengkayang</span>.</p>';
        $args['content'] = $head . $args['content'] . $note;
        return $args;
    }

    public function render_page($args)
    {
        $rcmail = rcmail::get_instance();
        $rcmail->output->include_css('plugins/branding_assets/custom.css');
        // Pelengkap tema: tombol Tulis di sidebar, inisial pengguna, pilihan kepadatan (aman bila gagal dimuat)
        $rcmail->output->include_script('plugins/branding_assets/custom.js');
        // Warna bilah alamat di browser ponsel
        $rcmail->output->add_header('<meta name="theme-color" content="#0f5132" />');
        return $args;
    }
}
