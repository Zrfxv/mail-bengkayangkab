<?php
/**
 * Plugin kecil: memuat CSS dan JS kustom dari branding/custom.css dan branding/custom.js
 * (dipasang di plugins/branding_assets/custom.css, lihat docker-compose.yml).
 * Juga menampilkan pemberitahuan bila akun yang masuk sedang dibatasi (kirim ditahan/ditangguhkan, terima
 * ditangguhkan) atau kotak surel hampir/sudah penuh. Status dibaca HANYA-BACA dari
 * /var/holdq/status/account-status.tsv (mount ro data/holdq/status, ditulis config/dms/account-status.sh).
 */
class branding extends rcube_plugin
{
    public $task = 'login|mail|settings|addressbook';

    public function init()
    {
        $this->add_hook('render_page', [$this, 'render_page']);
        $this->add_hook('template_object_loginform', [$this, 'login_form']);
        // Pesan kesalahan kirim yang mudah dibaca untuk akun yang dibatasi
        $this->add_hook('message_before_send', [$this, 'before_send']);
        $this->add_hook('message_send_error', [$this, 'send_error']);
    }

    const CONTACT = 'Silakan hubungi Diskominfo Kabupaten Bengkayang.';
    const STATUS_MAX_AGE = 300;   // detik; berkas lebih tua dianggap basi (penulis di mailserver mati)
    const QUOTA_WARN = 90;        // persen

    /**
     * Teks halaman login sebagai HTML biasa (tanpa skrip, aman untuk CSP).
     * Penataan ada di branding/custom.css (.gm-login-title, .gm-login-sub, .gm-login-note).
     */
    public function login_form($args)
    {
        $head = '<h2 class="gm-login-title">Email Resmi Pemerintah <span class="gm-nowrap">Kabupaten&nbsp;Bengkayang</span></h2>'
            . '<p class="gm-login-sub">Masuk dengan alamat email dan kata sandi instansi Anda.</p>';
        // Dovecot memberi jawaban gagal yang sama untuk kata sandi salah dan akun dinonaktifkan, jadi keduanya tidak
        // dapat dibedakan di sini. Catatan ini mencakup kedua kemungkinan (batas percobaan login tidak diubah).
        $note = '<p class="gm-login-note">Lupa password, atau tidak bisa masuk padahal kata sandi benar (akun mungkin sedang ditangguhkan)? '
            . 'Silakan hubungi Diskominfo <span class="gm-nowrap">Kabupaten&nbsp;Bengkayang</span>.</p>';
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
        // Pemberitahuan hanya di jendela utama (bukan iframe pratinjau/tulis) pada tugas mail dan settings
        if (in_array($rcmail->task, ['mail', 'settings'], true) && empty($_REQUEST['_framed']) && empty($_REQUEST['_extwin'])) {
            $banner = $this->banner_html($rcmail);
            if ($banner !== '') {
                $rcmail->output->add_footer($banner);
            }
        }
        return $args;
    }

    /**
     * Status pembatasan akun yang sedang masuk dari berkas tsv yang ditulis mailserver (mount ro).
     * Parsing ketat; berkas hilang, basi, rusak, atau akun tidak terdaftar menghasilkan null (diam).
     * Baris: email, kirim (allow|hold|suspend), terima (allow|suspend), otomatis (0|1).
     *
     * @return array|null ['send' => ..., 'receive' => ...]
     */
    private function account_status($rcmail)
    {
        $user = strtolower((string) $rcmail->user->get_username());
        if ($user === '' || strpos($user, '@') === false) {
            return null;
        }
        $file = $rcmail->config->get('branding_status_file', '/var/holdq/status/account-status.tsv');
        if (!is_string($file) || !is_file($file) || !is_readable($file)) {
            return null;
        }
        $raw = @file_get_contents($file, false, null, 0, 1048576);
        if (!is_string($raw) || $raw === '') {
            return null;
        }
        $lines = explode("\n", $raw);
        $head = explode("\t", rtrim((string) array_shift($lines), "\r"));
        if (count($head) !== 2 || $head[0] !== '#generated' || !ctype_digit($head[1])
            || abs(time() - (int) $head[1]) > self::STATUS_MAX_AGE) {
            return null;
        }
        foreach ($lines as $line) {
            $f = explode("\t", rtrim($line, "\r"));
            if (count($f) !== 3 || strtolower($f[0]) !== $user) {
                continue;
            }
            if (!in_array($f[1], ['allow', 'hold', 'suspend'], true) || !in_array($f[2], ['allow', 'suspend'], true)) {
                return null;
            }
            return ['send' => $f[1], 'receive' => $f[2]];
        }
        return null;
    }

    /** Persen pemakaian kotak surel (cache sesi 2 menit supaya tidak menambah panggilan IMAP tiap halaman), atau null. */
    private function quota_percent($rcmail)
    {
        $c = $_SESSION['gm_quota'] ?? null;
        if (is_array($c) && isset($c['t'], $c['p']) && time() - (int) $c['t'] < 120) {
            return $c['p'] === null ? null : (int) $c['p'];
        }
        $pct = null;
        try {
            $q = $rcmail->get_storage()->get_quota();
            if (is_array($q) && !empty($q['total']) && isset($q['used'])) {
                $pct = (int) floor(((float) $q['used'] / (float) $q['total']) * 100);
            }
        } catch (Throwable $e) {
            $pct = null;
        }
        $_SESSION['gm_quota'] = ['t' => time(), 'p' => $pct];
        return $pct;
    }

    /** HTML pemberitahuan (kosong bila tidak ada yang perlu). Semua teks lewat htmlspecialchars. */
    private function banner_html($rcmail)
    {
        $items = [];   // [tingkat, teks]
        $st = $this->account_status($rcmail);
        if ($st) {
            if ($st['send'] === 'suspend') {
                $items[] = ['error', 'Pengiriman email dari akun Anda sedang ditangguhkan.'];
            } elseif ($st['send'] === 'hold') {
                $items[] = ['warn', 'Email yang Anda kirim sedang ditahan untuk diperiksa. Email belum sampai ke penerima sebelum pemeriksaan selesai.'];
            }
            if ($st['receive'] === 'suspend') {
                $items[] = ['error', 'Penerimaan email ke akun Anda sedang ditangguhkan. Pengirim akan diminta mencoba lagi nanti.'];
            }
        }
        $pct = $this->quota_percent($rcmail);
        if ($pct !== null && $pct >= 100) {
            $items[] = ['error', 'Kotak surel Anda penuh (' . $pct . '%). Email baru dapat ditolak. Hapus email yang tidak diperlukan.'];
        } elseif ($pct !== null && $pct >= self::QUOTA_WARN) {
            $items[] = ['warn', 'Kotak surel Anda hampir penuh (' . $pct . '%). Hapus email yang tidak diperlukan.'];
        }
        if (!$items) {
            return '';
        }
        $html = '<div id="gm-status-banner" class="gm-status-banner" role="status">';
        foreach ($items as $it) {
            $html .= '<p class="gm-status-' . $it[0] . '">' . htmlspecialchars($it[1] . ' ' . self::CONTACT, ENT_QUOTES, 'UTF-8') . '</p>';
        }
        $html .= '<button type="button" class="gm-status-close" aria-label="Tutup pemberitahuan">&times;</button></div>';
        return $html;
    }

    /** Akun yang ditangguhkan tidak perlu mencoba SMTP: beri pesan jelas, bukan galat SMTP mentah. */
    public function before_send($args)
    {
        $rcmail = rcmail::get_instance();
        $st = $this->account_status($rcmail);
        if ($st && $st['send'] === 'suspend') {
            $args['abort'] = true;
            $args['result'] = false;
            $args['error'] = 'Pengiriman email dari akun Anda sedang ditangguhkan. ' . self::CONTACT;
        }
        return $args;
    }

    /** Ubah galat SMTP penolakan pembatasan (550 5.7.1) menjadi pesan yang mudah dibaca. */
    public function send_error($args)
    {
        $err = isset($args['error']) && is_string($args['error']) ? $args['error'] : '';
        if ($err !== '' && stripos($err, 'ditangguhkan oleh administrator') !== false) {
            $args['error'] = 'Pengiriman email dari akun Anda sedang ditangguhkan. ' . self::CONTACT;
        }
        return $args;
    }
}
