/* Bharat Market Lab — permanent warm cream light theme.
   Applied to <html data-theme="light"> synchronously in <head> so OS dark mode
   or prior localStorage values never switch the site away from the light theme.
   CSP-friendly: external script, no inline handlers, no eval.
   Accessible helper classes (such as .sr-only) are defined in palette.css. */
(function () {
  "use strict";

  var STORAGE_KEY = "bml-theme";
  var html = document.documentElement;
  var meta = document.querySelector('meta[name="color-scheme"]');

  html.setAttribute("data-theme", "light");
  if (meta) {
    meta.setAttribute("content", "light");
  }

  try {
    localStorage.setItem(STORAGE_KEY, "light");
  } catch (e) {
    // Storage unavailable — light theme still applies for the session.
  }

  /* Resolve a CSS custom property ("--green" or "var(--green)") for APIs such
     as Canvas 2D fillStyle/strokeStyle that cannot parse var() strings. */
  window.bmlCss = function (name, fallback) {
    if (!name) return fallback || "";
    var s = String(name).trim();
    var m = s.match(/^var\(\s*(--[a-zA-Z0-9_-]+)(?:\s*,\s*([^)]+))?\s*\)$/);
    var tok = m ? m[1] : s;
    if (tok.indexOf("--") !== 0) return name;
    var val = getComputedStyle(html).getPropertyValue(tok).trim();
    return val || (m && m[2] ? m[2].trim() : (fallback || ""));
  };

  /* Register lightweight PWA service worker (network-first HTML, uncached /api/). */
  if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost" || location.hostname === "127.0.0.1")) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js").catch(function () {});
    }, { once: true });
  }
})();
