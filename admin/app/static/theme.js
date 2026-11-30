(function () {
  "use strict";
  var KEY = "panel-theme", root = document.documentElement;
  root.classList.add("js");
  function stored() {
    try { var v = window.localStorage.getItem(KEY); return v === "dark" || v === "light" ? v : null; } catch (e) { return null; }
  }
  function current() {
    return stored() || (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  }
  function apply(t) { root.setAttribute("data-theme", t); }
  apply(current());
  document.addEventListener("click", function (ev) {
    var b = ev.target.closest && ev.target.closest("[data-theme-toggle]");
    if (!b) { return; }
    var next = current() === "dark" ? "light" : "dark";
    try { window.localStorage.setItem(KEY, next); } catch (e) { /* penyimpanan dinonaktifkan */ }
    apply(next);
  });
})();
