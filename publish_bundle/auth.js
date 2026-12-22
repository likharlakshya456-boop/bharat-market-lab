/* Bharat Market Lab — Google Sign-In widget (shared).
 *
 * Mounts into every [data-auth-slot] element:
 *  - signed in  -> avatar + first name + Sign out (POST /api/auth/logout)
 *  - signed out + GOOGLE_CLIENT_ID configured -> Google Identity Services button
 *    (POSTs the credential to /api/auth/google, which verifies it server-side
 *    and sets the session cookie; page reloads into the signed-in chip)
 *  - not configured -> slot hidden entirely; the site works without sign-in.
 * Credentials never touch this script; Google's GIS library is loaded from
 * accounts.google.com (allowed by the Content-Security-Policy in _headers).
 */
(function () {
  "use strict";
  var slots = document.querySelectorAll("[data-auth-slot]");
  if (!slots.length) return;

  var style = document.createElement("style");
  style.textContent =
    ".bml-auth{display:inline-flex;align-items:center;gap:8px}" +
    ".bml-auth img{width:26px;height:26px;border-radius:50%;object-fit:cover;border:1px solid var(--line)}" +
    ".bml-auth-name{font:600 12px var(--sans);color:var(--ink);white-space:nowrap}" +
    ".bml-auth-out{background:var(--panel);border:1px solid var(--line);color:var(--muted);" +
    "font:600 11px var(--sans);padding:5px 10px;border-radius:999px;cursor:pointer;white-space:nowrap}" +
    ".bml-auth-out:hover{color:var(--ink);border-color:var(--forest)}" +
    ".bml-auth-note{font-size:11px;color:var(--soft)}";
  document.head.appendChild(style);

  function hide() { slots.forEach(function (s) { s.style.display = "none"; }); }
  function note(msg) {
    slots.forEach(function (s) {
      s.innerHTML = "";
      var el = document.createElement("span");
      el.className = "bml-auth-note";
      el.textContent = msg;
      s.appendChild(el);
    });
  }

  function chip(user) {
    var first = String(user.name || user.email || "Account").trim().split(/\s+/)[0];
    slots.forEach(function (slot) {
      slot.innerHTML = "";
      var wrap = document.createElement("span");
      wrap.className = "bml-auth";
      if (user.picture) {
        var img = document.createElement("img");
        img.src = user.picture;
        img.alt = "";
        img.referrerPolicy = "no-referrer";
        wrap.appendChild(img);
      }
      var name = document.createElement("span");
      name.className = "bml-auth-name";
      name.textContent = first;
      name.title = user.email || "";
      wrap.appendChild(name);
      var out = document.createElement("button");
      out.type = "button";
      out.className = "bml-auth-out";
      out.textContent = "Sign out";
      out.addEventListener("click", function () {
        fetch("/api/auth/logout", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
          .then(function () { location.reload(); })
          .catch(function () { location.reload(); });
      });
      wrap.appendChild(out);
      slot.appendChild(wrap);
    });
  }

  function renderButtons(clientId) {
    function init() {
      try {
        google.accounts.id.initialize({
          client_id: clientId,
          ux_mode: "popup",
          callback: function (resp) {
            fetch("/api/auth/google", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ credential: resp.credential }),
            }).then(function (r) { return r.json(); }).then(function (d) {
              // Signed-out visitors get the landing page; after sign-in the
              // terminal is the workspace, so go straight there.
              if (d.ok) location.assign("/terminal.html"); else note("Sign-in failed.");
            }).catch(function () { note("Sign-in failed."); });
          },
        });
        slots.forEach(function (slot) {
          slot.innerHTML = "";
          google.accounts.id.renderButton(slot, {
            theme: "outline", size: "medium", shape: "pill", text: "signin", width: 170,
          });
        });
      } catch (e) { note("Sign-in unavailable."); }
    }
    if (window.google && google.accounts && google.accounts.id) { init(); return; }
    var sc = document.createElement("script");
    sc.src = "https://accounts.google.com/gsi/client";
    sc.async = true;
    sc.onload = init;
    sc.onerror = function () { note("Sign-in unavailable."); };
    document.head.appendChild(sc);
  }

  Promise.all([
    fetch("/api/auth/config").then(function (r) { return r.json(); }),
    fetch("/api/auth/me").then(function (r) { return r.json(); }),
  ]).then(function (res) {
    var cfg = res[0], me = res[1];
    if (me && me.user) { chip(me.user); return; }
    if (!cfg.google_configured || !cfg.google_client_id) { hide(); return; }
    renderButtons(cfg.google_client_id);
  }).catch(function () { hide(); });
})();
