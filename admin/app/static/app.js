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
})();
