/* Bharat Market Lab — theme: dark / light / system.
   Applied to <html data-theme="..."> synchronously in <head> so there is no
   flash of the wrong theme. The choice persists in localStorage
   (key: bml-theme) and honours the OS preference until the user picks one.
   CSP-friendly: external script, no inline handlers, no eval. */
(function () {
  "use strict";

  var STORAGE_KEY = "bml-theme";
  var MODES = { light: "light", dark: "dark", system: "system" };
  var html = document.documentElement;
  var meta = document.querySelector('meta[name="color-scheme"]');
  var darkMq = window.matchMedia("(prefers-color-scheme: dark)");

  function resolved(pref) {
    if (pref === MODES.system) {
      return darkMq.matches ? "dark" : "light";
    }
    return pref === MODES.dark ? "dark" : "light";
  }

  function apply(theme) {
    html.setAttribute("data-theme", theme);
    if (meta) {
      meta.setAttribute("content", theme);
    }
    try {
      window.dispatchEvent(new CustomEvent("bml-themechange", {
        detail: { theme: theme }
      }));
    } catch (e) {
      // CustomEvent not supported — theme still applied.
    }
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

  function saved() {
    try {
      return localStorage.getItem(STORAGE_KEY);
    } catch (e) {
      return null;
    }
  }

  function persist(theme) {
    try {
      localStorage.setItem(STORAGE_KEY, theme);
    } catch (e) {
      // Storage unavailable — theme still applies for the session.
    }
  }

  var pref = saved();
  if (!pref || !(pref in MODES)) {
    pref = MODES.system;
  }
  apply(resolved(pref));

  /* React to OS theme changes only when the user has not made a choice. */
  if (darkMq.addEventListener) {
    darkMq.addEventListener("change", function () {
      if (saved() !== null) {
        return;
      }
      apply(resolved(MODES.system));
    });
  }

  /* ---------- toggle button ---------- */
  var SUN =
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' +
    '<circle cx="12" cy="12" r="5"></circle>' +
    '<path d="M12 1v2M12 21v2M4.22 4.22l1.42 1.42M18.36 18.36l1.42 1.42M1 12h2M21 12h2M4.22 19.78l1.42-1.42M18.36 5.64l1.42-1.42"></path>' +
    "</svg>";
  var MOON =
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' +
    '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79"></path>' +
    "</svg>";

  function mount() {
    if (document.getElementById("bml-theme-toggle")) {
      return;
    }
    var toggle = document.createElement("button");
    toggle.type = "button";
    toggle.id = "bml-theme-toggle";
    toggle.className = "theme-toggle";
    toggle.setAttribute("aria-pressed", "false");
    toggle.innerHTML = '<span class="theme-icon" aria-hidden="true"></span>' +
      '<span class="sr-only">Switch theme</span>';

    function render() {
      var dark = html.getAttribute("data-theme") === "dark";
      toggle.setAttribute("aria-pressed", dark ? "true" : "false");
      toggle.setAttribute("aria-label", dark
        ? "Switch to light mode"
        : "Switch to dark mode");
      toggle.title = dark ? "Switch to light mode" : "Switch to dark mode";
      toggle.querySelector(".theme-icon").innerHTML = dark ? SUN : MOON;
    }

    toggle.addEventListener("click", function () {
      var dark = html.getAttribute("data-theme") === "dark";
      var next = dark ? MODES.light : MODES.dark;
      persist(next);
      apply(next);
      render();
    });

    render();
    document.body.appendChild(toggle);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount);
  } else {
    mount();
  }
})();
