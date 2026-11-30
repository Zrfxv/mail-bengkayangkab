(function () {
  "use strict";
  document.addEventListener("click", function (ev) {
    var t = ev.target;
    var menu = document.querySelector("details.user[open]");
    if (menu && !menu.contains(t)) { menu.removeAttribute("open"); }
    if (t.matches("[data-copy]")) {
      var el = document.getElementById(t.getAttribute("data-copy"));
      if (el && navigator.clipboard) {
        navigator.clipboard.writeText(el.textContent).then(function () { t.textContent = "Tersalin"; });
      }
    }
  });
  document.addEventListener("change", function (ev) {
    var t = ev.target;
    if (t.matches("[data-show-pw]")) {
      var box = t.closest("div");
      var inp = box && box.querySelector("input[name=password]");
      if (inp) { inp.type = t.checked ? "text" : "password"; }
    }
    if (t.matches("[data-check-all]")) {
      Array.prototype.forEach.call(document.querySelectorAll("[data-row-check]"), function (c) { c.checked = t.checked; });
    }
    if (t.matches("[data-toggle-off]")) {
      var target = document.getElementById(t.getAttribute("data-toggle-off"));
      if (target) { target.hidden = t.checked; }
    }
  });
  document.addEventListener("submit", function (ev) {
    var f = ev.target;
    var msg = f.getAttribute && f.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) { ev.preventDefault(); }
  });
  Array.prototype.forEach.call(document.querySelectorAll("[data-toggle-off]"), function (c) {
    var target = document.getElementById(c.getAttribute("data-toggle-off"));
    if (target) { target.hidden = c.checked; }
  });
  // ---- halaman Kelola akun: kata sandi, meter kekuatan, kuota ----
  function strength(pw) {
    if (!pw) { return [0, "belum diisi"]; }
    var score = 0;
    if (pw.length >= 12) { score++; }
    if (pw.length >= 16) { score++; }
    if (/[a-z]/.test(pw) && /[A-Z]/.test(pw)) { score++; }
    if (/\d/.test(pw) && /[^A-Za-z0-9]/.test(pw)) { score++; }
    if (pw.length < 12) { score = Math.min(score, 1); }
    if (/^(.)\1+$/.test(pw)) { score = 0; }
    var names = ["lemah", "lemah", "cukup", "kuat", "sangat kuat"];
    return [Math.max(score, 1), names[Math.max(score, 1)]];
  }
  function updateMeter(form) {
    var inp = form.querySelector("[data-pw-input]");
    var meter = form.querySelector("[data-pw-meter]");
    if (!inp || !meter) { return; }
    var r = strength(inp.value);
    meter.setAttribute("data-level", String(inp.value ? r[0] : 0));
    meter.querySelector(".meter-text").textContent = "Kekuatan: " + r[1];
  }
  document.addEventListener("input", function (ev) {
    var form = ev.target.closest && ev.target.closest("[data-pwform]");
    if (form && ev.target.matches("[data-pw-input]")) { updateMeter(form); }
  });
  document.addEventListener("click", function (ev) {
    var t = ev.target;
    var form = t.closest && t.closest("[data-pwform]");
    if (!form) { return; }
    var inp = form.querySelector("[data-pw-input]");
    if (t.matches("[data-pw-toggle]")) {
      var show = inp.type === "password";
      inp.type = show ? "text" : "password";
      t.textContent = show ? "Sembunyikan" : "Tampilkan";
      t.setAttribute("aria-pressed", show ? "true" : "false");
    }
    if (t.matches("[data-pw-copy]") && navigator.clipboard) {
      navigator.clipboard.writeText(inp.value).then(function () { t.textContent = "Tersalin"; });
    }
    if (t.matches("[data-pw-generate]")) {
      var csrf = form.querySelector("input[name=csrf]").value;
      t.disabled = true;
      fetch("/password/generate", {
        method: "POST", credentials: "same-origin", cache: "no-store",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: "csrf=" + encodeURIComponent(csrf)
      }).then(function (r) {
        if (!r.ok) { throw new Error("gagal"); }
        return r.json();
      }).then(function (j) {
        inp.value = j.password;
        inp.type = "text";
        var tg = form.querySelector("[data-pw-toggle]");
        if (tg) { tg.textContent = "Sembunyikan"; tg.setAttribute("aria-pressed", "true"); }
        var cp = form.querySelector("[data-pw-copy]");
        if (cp) { cp.hidden = false; cp.textContent = "Salin"; }
        updateMeter(form);
      }).catch(function () {
        window.alert("Gagal membuat kata sandi. Muat ulang halaman lalu coba lagi.");
      }).then(function () { t.disabled = false; });
    }
  });
  function quotaBelowUsage(value, unit, usedMb) {
    if (unit === "unlimited") { return false; }
    var v = parseFloat(value);
    if (!isFinite(v) || v <= 0 || !isFinite(usedMb)) { return false; }
    return (unit === "gb" ? v * 1024 : v) < usedMb;
  }
  window.__panelQuota = { quotaBelowUsage: quotaBelowUsage };
  function syncQuota(sel) {
    var form = sel.closest("[data-quota-form]");
    var num = form && form.querySelector("[data-quota-num]");
    if (num) { num.disabled = sel.value === "unlimited"; }
    var warn = form && form.querySelector("[data-quota-warn]");
    if (warn && num) {
      warn.hidden = !quotaBelowUsage(num.value, sel.value, parseFloat(form.getAttribute("data-used-mb")));
    }
  }
  document.addEventListener("change", function (ev) {
    if (ev.target.matches("[data-quota-unit]")) { syncQuota(ev.target); }
  });
  document.addEventListener("input", function (ev) {
    if (ev.target.matches("[data-quota-num]")) {
      var form = ev.target.closest("[data-quota-form]");
      var sel = form && form.querySelector("[data-quota-unit]");
      if (sel) { syncQuota(sel); }
    }
  });
  Array.prototype.forEach.call(document.querySelectorAll("[data-quota-unit]"), syncQuota);
  // ---- data pegawai: kemudahan isian (server tetap memvalidasi) ----
  function birthFromNip(nip) {
    if (!/^[0-9]{18}$/.test(nip)) { return ""; }
    var y = parseInt(nip.slice(0, 4), 10), m = parseInt(nip.slice(4, 6), 10), d = parseInt(nip.slice(6, 8), 10);
    var dt = new Date(Date.UTC(y, m - 1, d));
    if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== m - 1 || dt.getUTCDate() !== d) { return ""; }
    return nip.slice(0, 4) + "-" + nip.slice(4, 6) + "-" + nip.slice(6, 8);
  }
  window.__panelEmp = { birthFromNip: birthFromNip };
  document.addEventListener("input", function (ev) {
    var t = ev.target;
    if (!t.matches || !t.matches("[data-nip]")) { return; }
    var form = t.closest("form");
    var birth = form && form.querySelector("[data-birth]");
    var b = birthFromNip(t.value.trim());
    if (birth && b) { birth.value = b; }
  });
  function syncEmp(form) {
    var jenis = form.querySelector("[data-jenis]");
    var wrap = form.querySelector("[data-kontrak-wrap]");
    if (jenis && wrap) {
      var show = jenis.value === "pppk" || jenis.value === "nonasn";
      wrap.hidden = !show;
      var k = wrap.querySelector("[data-kontrak]");
      if (k) { k.disabled = !show; }
    }
    var tog = form.querySelector("[data-bup-toggle]");
    var bw = form.querySelector("[data-bup-wrap]");
    var kat = form.querySelector("[data-kategori]");
    var bup = form.querySelector("[data-bup]");
    if (tog && bw) {
      if (kat && kat.value === "lainnya") { tog.checked = true; }
      if (bup && bup.value) { tog.checked = true; }
      bw.hidden = !tog.checked;
      if (bup) { bup.disabled = !tog.checked; }
    }
  }
  document.addEventListener("change", function (ev) {
    var form = ev.target.closest && ev.target.closest("form");
    if (form && ev.target.matches("[data-jenis], [data-kategori], [data-bup-toggle]")) { syncEmp(form); }
  });
  Array.prototype.forEach.call(document.querySelectorAll("[data-jenis]"), function (el) { syncEmp(el.closest("form")); });
  // ---- laci menu di layar sempit ----
  var navBtn = document.querySelector("[data-nav-toggle]");
  var navDrawer = document.querySelector("[data-nav-drawer]");
  function setNav(open, returnFocus) {
    if (!navBtn || !navDrawer) { return; }
    navDrawer.classList.toggle("open", open);
    navBtn.setAttribute("aria-expanded", open ? "true" : "false");
    navBtn.setAttribute("aria-label", open ? "Tutup menu" : "Buka menu");
    if (open) {
      var first = navDrawer.querySelector("a, button, summary");
      if (first) { first.focus(); }
    } else if (returnFocus) { navBtn.focus(); }
  }
  if (navBtn && navDrawer) {
    navBtn.addEventListener("click", function () { setNav(navBtn.getAttribute("aria-expanded") !== "true", true); });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && navBtn.getAttribute("aria-expanded") === "true") { setNav(false, true); }
    });
    document.addEventListener("click", function (ev) {
      if (navBtn.getAttribute("aria-expanded") === "true" && !navDrawer.contains(ev.target) && !navBtn.contains(ev.target)) { setNav(false, false); }
    });
    if (window.matchMedia) {
      window.matchMedia("(min-width: 721px)").addEventListener("change", function (m) { if (m.matches) { setNav(false, false); } });
    }
  }
})();
