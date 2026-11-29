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
        return $args;
    }
}
