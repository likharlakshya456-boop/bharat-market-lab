/* Bharat Market Lab — shared site chrome for the marketing pages.
   Injects header + footer (single source of truth), highlights the active
   page, renders a live NIFTY pill from /api/tick, and enables the screenshot
   lightbox. Honest by design: if the API is unreachable the pill says so. */
(function () {
  "use strict";

  var NAV = [
    ["home", "/", "Home"],
    ["features", "/features", "Features"],
    ["tour", "/tour", "Tour"],
    ["automation", "/automation", "Automation"],
    ["tools", "/tools", "Tools"],
    ["trades", "/trades", "Paper Trade"],
    ["about", "/about", "About"],
    ["contact", "/contact", "Contact"]
  ];

  function el(html) {
    var t = document.createElement("template");
    t.innerHTML = html.trim();
    return t.content.firstElementChild;
  }

  var page = document.body.getAttribute("data-page") || "";
  var host = document.getElementById("site-header");
  if (host) {
    var nav = NAV.map(function (n) {
      return '<a data-nav="' + n[0] + '" class="' + (n[0] === page ? "on" : "") + '" href="' + n[1] + '">' + n[2] + "</a>";
    }).join("");
    host.appendChild(el(
      '<header class="site-top">' +
        '<div class="site-wrap">' +
          '<a class="site-brand" href="/landing" aria-label="Bharat Market Lab home">' +
            '<span class="mark">₹</span>' +
            '<span><b>BHARAT <span>MARKET LAB</span></b><small>NSE · BSE · India-first research</small></span>' +
          "</a>" +
          '<button class="site-burger" type="button" aria-controls="site-nav" aria-label="Menu" aria-expanded="false"><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true" focusable="false"><path d="M4 7h16M4 12h16M4 17h16"/></svg></button>' +
          '<nav class="site-nav" id="site-nav" aria-label="Site">' + nav + "</nav>" +
          '<span class="site-live" id="site-live" title="Live NIFTY 50 from this machine&#39;s feed"><span class="dot"></span><span id="site-live-txt">NIFTY ···</span></span>' +
          '<a class="btn primary sm" href="/terminal">Terminal <span class="arrow">→</span></a>' +
        "</div>" +
      "</header>"
    ));
    var burger = host.querySelector(".site-burger");
    var menu = host.querySelector(".site-nav");
    function setMenu(open) {
      menu.classList.toggle("open", open);
      burger.setAttribute("aria-expanded", open ? "true" : "false");
      burger.setAttribute("aria-label", open ? "Close menu" : "Open menu");
    }
    burger.addEventListener("click", function () {
      setMenu(!menu.classList.contains("open"));
    });
    menu.addEventListener("click", function (e) {
      if (e.target.closest("a")) setMenu(false);
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && menu.classList.contains("open")) { setMenu(false); burger.focus(); }
    });
  }

  var foot = document.getElementById("site-footer");
  if (foot) {
    foot.appendChild(el(
      '<footer class="site-foot" aria-label="Site information">' +
        '<div class="site-wrap">' +
          '<div class="cols">' +
            "<div>" +
              '<div class="brandline"><span class="mark">₹</span><b>BHARAT MARKET LAB</b></div>' +
              '<p class="disc">Educational market-research software, not investment advice. Paper trading is the default (MANUAL_ONLY); optional broker-API execution is disabled by default (BML_LIVE_TRADING=0) and never triggered automatically. Market data comes from public sources and may be delayed.</p>' +
            "</div>" +
            "<div><h3>Product</h3><ul>" +
              '<li><a href="/features">Features</a></li>' +
              '<li><a href="/tour">Screenshot tour</a></li>' +
              '<li><a href="/automation">Daily automation</a></li>' +
              '<li><a href="/terminal">Open terminal</a></li>' +
              '<li><a href="/trades">Paper trading</a></li>' +
              '<li><a href="/tools">Market tools</a></li>' +
              '<li><a href="/pricing">Pricing</a></li>' +
            "</ul></div>" +
            "<div><h3>Project</h3><ul>" +
              '<li><a href="/about">About the work</a></li>' +
              '<li><a href="/contact">Contact</a></li>' +
              '<li><a href="https://github.com/likharlakshya456-boop/bharat-market-lab" rel="noopener" target="_blank">GitHub</a></li>' +
              '<li><a href="/health">Source health</a></li>' +
            "</ul></div>" +
            "<div><h3>Honesty</h3><ul>" +
              '<li><a href="/about#limits">Limitations</a></li>' +
              '<li><a href="/automation#guardrails">Execution guardrails</a></li>' +
              '<li><a href="/tour#data">Data sources</a></li>' +
              '<li><a href="/privacy">Privacy</a></li>' +
            "</ul></div>" +
          "</div>" +
          '<div class="base"><span>© <span id="site-year">2026</span> Bharat Market Lab · India-first market research</span><span>Paper-first · MANUAL_ONLY by default · optional broker API off</span><button type="button" class="bml-calm-btn" data-calm-toggle aria-pressed="false" title="Calm mode — reduces motion and decorative transitions">Calm: off</button></div>' +
        "</div>" +
      "</footer>"
    ));
    var y = foot.querySelector("#site-year");
    if (y) y.textContent = new Date().getFullYear();
  }

  /* live NIFTY pill — reads the same /api/pulse the landing page uses */
  var pill = document.getElementById("site-live");
  var txt = document.getElementById("site-live-txt");
  if (pill && txt) {
    var fmt = function (n) { return Number(n).toLocaleString("en-IN", { maximumFractionDigits: 2 }); };
    var poll = function () {
      fetch("/api/pulse", { cache: "no-store" })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (d) {
          var n = ((d && d.indices) || {}).NIFTY || {};
          if (n.ltp == null) throw new Error("no data");
          var pct = n.pct;
          txt.innerHTML = "<b>NIFTY " + fmt(n.ltp) + "</b> " +
            (pct == null ? "" : '<span class="' + (pct >= 0 ? "up" : "dn") + '">' +
              (pct >= 0 ? "▲" : "▼") + " " + Math.abs(pct).toFixed(2) + "%</span>");
          var isFreshLive = d.market === "open" && (d.age == null || d.age < 180);
          pill.classList.toggle("live", isFreshLive);
          var ageNote = d.age == null ? "" : (d.market === "open" ? " · quote " + d.age + "s old" : " · market " + (d.market || "closed") + " · fetched " + d.age + "s ago");
          pill.title = "NIFTY 50 · " + (d.market || "unknown") + ageNote + " · the same number as the terminal";
        })
        .catch(function () {
          txt.textContent = "NIFTY · reconnecting…";
          pill.classList.remove("live");
          pill.title = "Live feed temporarily unreachable — retrying automatically";
          if (!pill._retryScheduled) {
            pill._retryScheduled = true;
            setTimeout(function () { pill._retryScheduled = false; if (!document.hidden) poll(); }, 5000);
          }
        });
    };
    poll();
    setInterval(poll, 15000);
  }

  /* screenshot lightbox */
  var dlg = document.getElementById("shot-lightbox");
  var imgs = document.querySelectorAll(".shot-card[data-full]");
  if (imgs.length) {
    imgs.forEach(function (card) {
      if (!card.hasAttribute("tabindex")) card.setAttribute("tabindex", "0");
      if (!card.hasAttribute("role")) card.setAttribute("role", "button");
    });
    if (!dlg) {
      dlg = el('<dialog class="lb" id="shot-lightbox" aria-label="Full-size screenshot"><button class="x" type="button" aria-label="Close screenshot">ESC ✕</button><img alt="Enlarged screenshot"></dialog>');
      document.body.appendChild(dlg);
    }
    var img = dlg.querySelector("img");
    function openShot(card) {
      img.src = card.getAttribute("data-full");
      var alt = card.querySelector("img");
      img.alt = alt ? alt.alt : "Screenshot";
      if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");
    }
    document.addEventListener("click", function (e) {
      var card = e.target.closest(".shot-card[data-full]");
      if (card) { openShot(card); return; }
      if (e.target === dlg) dlg.close ? dlg.close() : dlg.removeAttribute("open");
    });
    document.addEventListener("keydown", function (e) {
      if ((e.key === "Enter" || e.key === " ") && e.target.closest && e.target.closest(".shot-card[data-full]")) {
        e.preventDefault();
        openShot(e.target.closest(".shot-card[data-full]"));
      }
    });
    dlg.querySelector(".x").addEventListener("click", function () { dlg.close(); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && dlg.open) dlg.close(); });
  }

  /* Global ⌘K / Ctrl+K command palette on standalone/marketing pages */
  if (!document.getElementById("cmdk") && !document.getElementById("bml-global-cmdk")) {
    var cs = document.createElement("script");
    cs.src = "/cmdk.js?v=1";
    cs.defer = true;
    document.head.appendChild(cs);
  }
})();
