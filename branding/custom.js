/*
 * Pelengkap tema (branding/custom.css). Tanpa pustaka dan tanpa permintaan jaringan.
 * Jika berkas ini gagal dimuat, webmail tetap berfungsi dan hanya kehilangan:
 *  - tombol Tulis besar di sidebar (tombol Tulis di rel menu tetap tampil)
 *  - lingkaran inisial pengguna
 *  - teks dan warna peringatan pada indikator kuota penyimpanan (batang bawaan Roundcube tetap tampil)
 *  - tombol pilihan kepadatan tampilan (Nyaman / Ringkas)
 *  - penyembunyian indikator fokus pada baris pertama daftar saat baru masuk (kelas gm-kbd)
 */
(function () {
  'use strict';

  var KEY = 'bkyg_density';
  var root = document.documentElement;

  function stored() {
    try { return window.localStorage.getItem(KEY); } catch (e) { return null; }
  }
  function store(v) {
    try { window.localStorage.setItem(KEY, v); } catch (e) { /* penyimpanan diblokir: abaikan */ }
  }
  function apply(v) {
    if (root.classList) { root.classList.toggle('gm-compact', v === 'compact'); }
  }

  // Terapkan sedini mungkin agar tidak berkedip. Berlaku juga di iframe pratinjau.
  apply(stored());

  function ready(fn) {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', fn);
    } else {
      fn();
    }
  }

  function initCompose() {
    var sidebar = document.getElementById('layout-sidebar');
    if (!sidebar || !document.getElementById('folderlist-content') || sidebar.querySelector('.gm-compose')) { return; }
    var header = sidebar.querySelector('.header');
    var label = document.querySelector('#taskmenu a.compose .inner');
    var a = document.createElement('a');
    a.className = 'gm-compose';
    a.href = './?_task=mail&_action=compose';
    a.setAttribute('role', 'button');
    a.textContent = (label && label.textContent.trim()) || 'Tulis';
    if (header && header.nextSibling) {
      sidebar.insertBefore(a, header.nextSibling);
    } else {
      sidebar.insertBefore(a, sidebar.firstChild);
    }
    root.classList.add('gm-has-compose');
  }

  // Indikator fokus daftar pesan hanya untuk pengguna keyboard: kelas gm-kbd pada <html> dipasang saat
  // tombol navigasi ditekan dan dilepas saat mouse atau sentuhan dipakai. Fokus lewat skrip (setelah masuk)
  // tidak memasangnya, jadi baris pertama tidak tampak terfokus.
  function initFocusMode() {
    var keys = { Tab: 1, ArrowUp: 1, ArrowDown: 1, ArrowLeft: 1, ArrowRight: 1, Home: 1, End: 1, PageUp: 1, PageDown: 1, Enter: 1, ' ': 1 };
    document.addEventListener('keydown', function (ev) {
      if (keys[ev.key] && !ev.ctrlKey && !ev.metaKey && !ev.altKey) { root.classList.add('gm-kbd'); }
    }, true);
    ['mousedown', 'pointerdown', 'touchstart'].forEach(function (name) {
      document.addEventListener(name, function () { root.classList.remove('gm-kbd'); }, true);
    });
  }

  function initAvatar() {
    var name = document.querySelector('#layout-sidebar .header .username');
    if (!name || name.parentNode.querySelector('.gm-avatar')) { return; }
    var text = (name.textContent || '').trim();
    if (!text) { return; }
    var av = document.createElement('span');
    av.className = 'gm-avatar';
    av.setAttribute('aria-hidden', 'true');
    av.textContent = text.charAt(0);
    name.parentNode.insertBefore(av, name);
  }

  // Rel menu hanya menampilkan ikon: label teks disembunyikan lewat CSS (tetap dibaca pembaca layar),
  // dan title dipasang di sini sebagai tooltip. Label tombol Mode terang/gelap berubah saat diklik,
  // jadi title disinkronkan lagi saat kursor atau fokus masuk.
  function initRailTitles() {
    var menu = document.getElementById('taskmenu');
    if (!menu) { return; }
    function sync(a) {
      var inner = a && a.querySelector && a.querySelector('.inner');
      var text = inner && inner.textContent.trim();
      if (text && a.getAttribute('title') !== text) { a.setAttribute('title', text); }
    }
    function all() { Array.prototype.forEach.call(menu.querySelectorAll('a'), sync); }
    function on(ev) { sync(ev.target.closest && ev.target.closest('a')); }
    all();
    menu.addEventListener('mouseover', on);
    menu.addEventListener('focusin', on);
  }

  function initDensity() {
    var box = document.querySelector('#taskmenu .special-buttons');
    if (!box || box.querySelector('.gm-density')) { return; }
    var a = document.createElement('a');
    var inner = document.createElement('span');
    a.className = 'gm-density';
    a.href = '#density';
    a.setAttribute('role', 'button');
    a.setAttribute('title', 'Ubah kepadatan daftar pesan');
    inner.className = 'inner';
    a.appendChild(inner);
    function refresh() {
      var compact = root.classList.contains('gm-compact');
      inner.textContent = compact ? 'Ringkas' : 'Nyaman';
      a.setAttribute('aria-pressed', compact ? 'true' : 'false');
    }
    a.addEventListener('click', function (ev) {
      ev.preventDefault();
      var next = root.classList.contains('gm-compact') ? 'comfortable' : 'compact';
      apply(next);
      store(next);
      refresh();
    });
    refresh();
    box.insertBefore(a, box.firstChild);
  }

  /* ---------- Kuota penyimpanan ---------- */
  // Fungsi murni (diuji dengan node, lihat admin/tests atau docs). Roundcube memberi used dan total dalam KB.
  function quotaLevel(percent) {
    var p = Number(percent);
    if (!isFinite(p)) { return 'ok'; }
    if (p >= 90) { return 'danger'; }
    if (p >= 80) { return 'warn'; }
    return 'ok';
  }
  function fmtSize(kb) {
    var units = ['KB', 'MB', 'GB', 'TB'], v = Number(kb), i = 0;
    if (!isFinite(v) || v < 0) { v = 0; }
    while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
    var n = (i === 0 || v >= 100) ? String(Math.round(v)) : (Math.round(v * 10) / 10).toFixed(1).replace(/\.0$/, '');
    return n.replace('.', ',') + ' ' + units[i];
  }
  function quotaText(used, total, percent) {
    var pct = Math.round(Number(percent) || 0);
    var text = fmtSize(used) + ' dari ' + fmtSize(total) + ' (' + pct + '%)';
    if (pct >= 100) { return text + '. Penyimpanan penuh, hapus surel agar dapat menerima surel baru.'; }
    if (pct >= 90) { return text + '. Hampir penuh, segera kosongkan Sampah dan Spam.'; }
    if (pct >= 80) { return text + '. Penyimpanan mulai penuh.'; }
    return text;
  }
  window.__bkygTheme = { quotaLevel: quotaLevel, quotaText: quotaText, fmtSize: fmtSize };

  function applyQuota(p) {
    var box = document.getElementById('quotadisplay');
    if (!box || !p || !p.total) { return; }
    var pct = Number(p.percent);
    if (!isFinite(pct)) { pct = Math.round((Number(p.used) || 0) * 100 / p.total); }
    var level = quotaLevel(pct);
    var text = quotaText(p.used, p.total, pct);
    box.setAttribute('data-gm-level', level);
    var line = box.querySelector('.gm-quota-text');
    if (!line) {
      line = document.createElement('span');
      line.className = 'gm-quota-text';
      box.appendChild(line);
    }
    line.textContent = text;
    box.setAttribute('aria-label', 'Penyimpanan: ' + text);
  }

  function initQuota() {
    var rc = window.rcmail;
    if (!rc || !rc.addEventListener || rc.__gmQuota) { return; }
    rc.__gmQuota = true;
    rc.addEventListener('setquota', applyQuota);
    if (rc.env && rc.env.quota_content) { applyQuota(rc.env.quota_content); }
  }

  // Pemberitahuan status akun (branding.php): tombol tutup menyembunyikannya sampai halaman dimuat ulang
  function initStatusBanner() {
    var box = document.getElementById('gm-status-banner');
    var btn = box && box.querySelector('.gm-status-close');
    if (!btn) { return; }
    btn.addEventListener('click', function () { box.hidden = true; });
  }

  ready(function () {
    var steps = [initFocusMode, initCompose, initAvatar, initDensity, initRailTitles, initQuota, initStatusBanner];
    for (var i = 0; i < steps.length; i++) {
      try { steps[i](); } catch (e) { /* satu langkah gagal tidak boleh menghentikan yang lain */ }
    }
  });
})();
