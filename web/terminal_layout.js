/* Dashboard panel arrangement — local-only, curated panels only. */
(function () {
  "use strict";
  var KEY = "bml_dashboard_layout_v1";
  var VERSION = 1;
  var PANELS = [
    { key: "global", label: "Global Markets", pinned: false },
    { key: "news", label: "News Pulse", pinned: false },
    { key: "signals", label: "Intraday BUY / SELL signals", pinned: false },
    { key: "smart", label: "Smart Money", pinned: false },
    { key: "option", label: "Option Lab", pinned: false },
    { key: "sector", label: "Sector Map", pinned: false },
    { key: "intraday", label: "Intraday Lab", pinned: false },
    { key: "lab", label: "Swing Lab", pinned: false },
    { key: "health", label: "Source Health", pinned: true }
  ];
  var DEFAULT_ORDER = PANELS.map(function (p) { return p.key; });
  var known = {};
  PANELS.forEach(function (p) { known[p.key] = p; });

  var main = document.querySelector("main");
  var panel = document.getElementById("layout-panel");
  var listHost = document.getElementById("layout-list");
  var statusEl = document.getElementById("layout-status");
  var openBtn = document.getElementById("layout-open");
  var state = { order: DEFAULT_ORDER.slice(), hidden: [] };
  var dragKey = null;
  var lastFocus = null;

  function elFor(key) { return document.getElementById(key + "-host"); }
  function isHideable(key) { return known[key] && !known[key].pinned; }
  function labelFor(key) { return known[key] ? known[key].label : key; }

  function sanitize(raw) {
    var order = [], seen = {};
    if (raw && Array.isArray(raw.order)) {
      raw.order.forEach(function (k) {
        if (typeof k === "string" && known[k] && !seen[k]) { seen[k] = true; order.push(k); }
      });
    }
    DEFAULT_ORDER.forEach(function (k) { if (!seen[k]) order.push(k); });
    var hidden = [];
    if (raw && Array.isArray(raw.hidden)) {
      raw.hidden.forEach(function (k) {
        if (typeof k === "string" && isHideable(k) && hidden.indexOf(k) < 0) hidden.push(k);
      });
    }
    return { version: VERSION, order: order, hidden: hidden };
  }

  function load() {
    var raw = null;
    try {
      raw = JSON.parse(window.localStorage.getItem(KEY));
    } catch (e) { raw = null; }
    if (raw != null && (typeof raw !== "object" || raw.version !== VERSION)) {
      try { window.localStorage.removeItem(KEY); } catch (e2) { /* ignore */ }
      raw = null;
    }
    state = sanitize(raw);
  }

  function save() {
    try {
      window.localStorage.setItem(KEY, JSON.stringify({
        version: VERSION, order: state.order, hidden: state.hidden
      }));
      return true;
    } catch (e) {
      return false;
    }
  }

  function apply() {
    if (!main) return;
    // Remove existing separators so a hidden panel cannot leave a stray rule.
    Array.prototype.slice.call(main.querySelectorAll(":scope > .divider")).forEach(function (d) {
      d.parentNode.removeChild(d);
    });
    state.order.forEach(function (key) {
      var sec = elFor(key);
      if (!sec) return;
      main.appendChild(sec);
      if (state.hidden.indexOf(key) >= 0) sec.style.setProperty("display", "none");
      else sec.style.removeProperty("display");
    });
    // One divider between each pair of visible panels, in current order.
    var visible = state.order.map(elFor).filter(Boolean).filter(function (s) {
      return s.style.display !== "none";
    });
    visible.forEach(function (sec, i) {
      if (i === 0) return;
      var div = document.createElement("div");
      div.className = "divider";
      main.insertBefore(div, sec);
    });
  }

  function announce(msg) {
    if (!statusEl) return;
    statusEl.textContent = msg;
  }

  function move(key, delta) {
    var i = state.order.indexOf(key);
    var to = i + delta;
    if (i < 0 || to < 0 || to >= state.order.length) return;
    state.order.splice(to, 0, state.order.splice(i, 1)[0]);
    if (!save()) announce("Order applied for this tab, but browser storage is blocked so it will not persist.");
    apply();
    render();
    announce(labelFor(key) + " moved to position " + (to + 1) + " of " + state.order.length + ".");
    var row = listHost.querySelector('[data-key="' + key + '"] [data-move="down"]');
    var back = listHost.querySelector('[data-key="' + key + '"] [data-move="up"]');
    if (row && !row.disabled) row.focus();
    else if (back && !back.disabled) back.focus();
  }

  function toggleHidden(key) {
    if (!isHideable(key)) return;
    var i = state.hidden.indexOf(key);
    if (i >= 0) state.hidden.splice(i, 1);
    else state.hidden.push(key);
    if (!save()) announce("Visibility applied for this tab, but browser storage is blocked so it will not persist.");
    apply();
    render();
    announce(labelFor(key) + (i >= 0 ? " shown." : " hidden. The status header and disclaimer are unaffected."));
    var btn = listHost.querySelector('[data-key="' + key + '"] [data-hide]');
    if (btn) btn.focus();
  }

  function render() {
    if (!listHost) return;
    listHost.innerHTML = state.order.map(function (key, i) {
      var p = known[key];
      var hidden = state.hidden.indexOf(key) >= 0;
      return '<div class="layout-row" draggable="true" data-key="' + key + '">' +
        '<span class="nm">' + p.label +
          (p.pinned ? ' <span class="pin">pinned</span>' : (hidden ? ' <span class="pin">hidden</span>' : "")) +
        "</span>" +
        '<button type="button" data-move="up" aria-label="Move ' + p.label + ' up"' + (i === 0 ? " disabled" : "") + ">↑</button>" +
        '<button type="button" data-move="down" aria-label="Move ' + p.label + ' down"' + (i === state.order.length - 1 ? " disabled" : "") + ">↓</button>" +
        (p.pinned
          ? '<button type="button" disabled aria-label="' + p.label + " cannot be hidden\">Always on</button>"
          : '<button type="button" class="hide" data-hide aria-pressed="' + hidden + '" aria-label="' + (hidden ? "Show " : "Hide ") + p.label + '">' + (hidden ? "Show" : "Hide") + "</button>") +
        "</div>";
    }).join("");

    Array.prototype.forEach.call(listHost.querySelectorAll("[data-move]"), function (btn) {
      btn.addEventListener("click", function () {
        var row = btn.closest(".layout-row");
        move(row.getAttribute("data-key"), btn.getAttribute("data-move") === "up" ? -1 : 1);
      });
    });
    Array.prototype.forEach.call(listHost.querySelectorAll("[data-hide]"), function (btn) {
      btn.addEventListener("click", function () {
        toggleHidden(btn.closest(".layout-row").getAttribute("data-key"));
      });
    });
    Array.prototype.forEach.call(listHost.querySelectorAll(".layout-row"), function (row) {
      row.addEventListener("dragstart", function (e) {
        dragKey = row.getAttribute("data-key");
        try { e.dataTransfer.setData("text/plain", dragKey); e.dataTransfer.effectAllowed = "move"; } catch (err) { /* ignore */ }
      });
      row.addEventListener("dragover", function (e) { if (dragKey) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; } });
      row.addEventListener("drop", function (e) {
        e.preventDefault();
        var target = row.getAttribute("data-key");
        if (!dragKey || !target || dragKey === target) return;
        var from = state.order.indexOf(dragKey), to = state.order.indexOf(target);
        if (from < 0 || to < 0) return;
        state.order.splice(to, 0, state.order.splice(from, 1)[0]);
        save();
        apply();
        render();
        announce(labelFor(dragKey) + " moved to position " + (to + 1) + " of " + state.order.length + ".");
        dragKey = null;
      });
      row.addEventListener("dragend", function () { dragKey = null; });
    });
  }

  function open() {
    lastFocus = document.activeElement;
    render();
    panel.classList.add("on");
    var close = document.getElementById("layout-close");
    if (close) close.focus();
  }
  function close() {
    panel.classList.remove("on");
    if (lastFocus && lastFocus.focus) lastFocus.focus();
    else if (openBtn) openBtn.focus();
  }
  function reset() {
    state = { order: DEFAULT_ORDER.slice(), hidden: [] };
    save();
    apply();
    render();
    announce("Dashboard restored to the default order; every panel is visible.");
  }

  if (!main || !panel) return;
  if (openBtn) openBtn.addEventListener("click", open);
  var closeBtn = document.getElementById("layout-close");
  if (closeBtn) closeBtn.addEventListener("click", close);
  var doneBtn = document.getElementById("layout-done");
  if (doneBtn) doneBtn.addEventListener("click", close);
  var resetBtn = document.getElementById("layout-reset");
  if (resetBtn) resetBtn.addEventListener("click", reset);
  panel.addEventListener("click", function (e) { if (e.target === panel) close(); });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && panel.classList.contains("on")) close();
  });

  load();
  apply();
  render();
  if (state.order.join(",") !== DEFAULT_ORDER.join(",") || state.hidden.length) {
    announce("Saved panel layout restored. Source Health and the status header remain visible.");
  }
})();
