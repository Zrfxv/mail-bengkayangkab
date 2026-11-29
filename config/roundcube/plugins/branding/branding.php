<?php
/**
 * Plugin kecil: memuat CSS kustom dari /branding/custom.css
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
        $rcmail->output->include_css('branding/custom.css');
        // Warna bilah alamat di browser ponsel
        $rcmail->output->add_header('<meta name="theme-color" content="#0f5132" />');
        return $args;
    }
}
