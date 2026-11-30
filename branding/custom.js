/*
 * Pelengkap tema (branding/custom.css). Tanpa pustaka dan tanpa permintaan jaringan.
 * Jika berkas ini gagal dimuat, webmail tetap berfungsi dan hanya kehilangan:
 *  - tombol Tulis besar di sidebar (tombol Tulis di rel menu tetap tampil)
 *  - lingkaran inisial pengguna
 *  - tombol pilihan kepadatan tampilan (Nyaman / Ringkas)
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

  ready(function () {
    var steps = [initCompose, initAvatar, initDensity];
    for (var i = 0; i < steps.length; i++) {
      try { steps[i](); } catch (e) { /* satu langkah gagal tidak boleh menghentikan yang lain */ }
    }
  });
})();
