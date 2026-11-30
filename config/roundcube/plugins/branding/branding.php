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
