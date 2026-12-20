/* Bharat Market Lab — health panel module (shared by standalone /health.html
 * and embedded /terminal.html shadow root without unsafe-eval). */
window.BML_PANELS = window.BML_PANELS || {};
window.BML_PANELS["health"] = function (document) {
(function () {
  var state = { data: null };
  var ORDER = ["ok", "slow", "backoff", "down", "off", "manual"];
  var LABEL = { ok: "LIVE", slow: "SLOW", down: "DOWN", off: "OFF", manual: "MANUAL", backoff: "BACKOFF" };
  var FRESH_LABEL = { fresh: "FRESH", delayed: "DELAYED", closed: "CLOSED", stale: "STALE",
                      unavailable: "UNAVAILABLE", invalid: "INVALID", unverified: "UNVERIFIED", unknown: "UNKNOWN" };
  var BREAKER_LABEL = { closed: "CLOSED", open: "OPEN", half_open: "HALF-OPEN" };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  function stamp(d) {
    if (!d || !d.as_of) return "…";
    var t = new Date(d.as_of * 1000);
    function p(n) { return String(n).padStart(2, "0"); }
    return "probed " + p(t.getHours()) + ":" + p(t.getMinutes()) + ":" + p(t.getSeconds()) + " IST" + (d.cached ? " · cached" : "");
  }
  function ageText(sec) {
    if (sec == null || !isFinite(sec)) return "age unknown";
    if (sec < 90) return Math.round(sec) + "s old";
    if (sec < 5400) return Math.round(sec / 60) + "m old";
    if (sec < 172800) return (sec / 3600).toFixed(1) + "h old";
    return Math.round(sec / 86400) + "d old";
  }

  function renderSummary(s) {
    var el = document.getElementById("sh-summary");
    var parts = [];
    ORDER.forEach(function (k) {
      var n = s[k] || 0;
      if (!n) return;
      parts.push('<div class="sh-stat ' + k + '"><b>' + n + '</b><span>' + LABEL[k] + '</span></div>');
    });
    parts.push('<div class="sh-stat"><b>' + (s.total || 0) + '</b><span>TOTAL</span></div>');
    el.innerHTML = parts.join("");
  }

  function renderGroups(items) {
    var host = document.getElementById("sh-groups");
    if (!items || !items.length) { host.innerHTML = '<div class="sh-empty">No sources reported.</div>'; return; }
    var groups = [];
    items.forEach(function (it) { if (groups.indexOf(it.group) < 0) groups.push(it.group); });
    var html = "";
    groups.forEach(function (g) {
      var rows = items.filter(function (i) { return i.group === g; });
      html += '<div class="sh-group"><div class="sh-group-t">' + esc(g) + '</div><div class="sh-grid">';
      rows.forEach(function (it) {
        var st = it.status || "down";
        html += '<div class="sh-row ' + st + '">' +
          '<span class="sh-dot ' + st + '"></span>' +
          '<div class="sh-body">' +
            '<div class="sh-top"><span class="sh-name">' + esc(it.label) + '</span>' +
              '<span class="sh-ms">' + (it.ms == null ? (LABEL[st] || String(st).toUpperCase()) : (LABEL[st] || String(st).toUpperCase()) + " · " + it.ms + " ms") + '</span></div>' +
            '<div class="sh-detail">' + esc(it.detail || "") + '</div>' +
            '<div class="sh-affects"><b>Affects:</b> ' + esc(it.affects || "—") + '</div>' +
          '</div></div>';
      });
      html += '</div></div>';
    });
    host.innerHTML = html;
  }

  function renderFreshness(f) {
    var host = document.getElementById("sh-freshness");
    var note = document.getElementById("sh-fnote");
    if (!f || !f.checks) {
      host.innerHTML = '<div class="sh-empty">No freshness data in this snapshot.</div>';
      note.textContent = "";
      return;
    }
    note.textContent = (f.note || "") + (f.all_current ? " All tracked values are within their current window." : " At least one tracked value is not current — see the rows below.");
    host.innerHTML = f.checks.map(function (c) {
      var st = c.status || "unknown";
      var bits = [];
      if (c.age_sec != null) bits.push(ageText(c.age_sec));
      if (c.source) bits.push("source " + c.source);
      if (c.basis) bits.push("basis " + c.basis);
      return '<div class="sh-row ' + (["stale", "invalid", "unavailable", "unverified"].indexOf(st) >= 0 ? "down" : "") + '" style="border-radius:9px">' +
        '<span class="fbadge ' + esc(st) + '">' + (FRESH_LABEL[st] || String(st).toUpperCase()) + '</span>' +
        '<div class="sh-body">' +
          '<div class="sh-top"><span class="sh-name">' + esc(c.label || c.key) + '</span>' +
            '<span class="sh-ms">' + esc(c.age_sec != null ? ageText(c.age_sec) : "age unknown") + '</span></div>' +
          '<div class="sh-detail">' + esc(c.detail || "") + '</div>' +
          (bits.length ? '<div class="sh-affects">' + esc(bits.join(" · ")) + '</div>' : "") +
        '</div></div>';
    }).join("");
  }

  function renderProviders(list) {
    var host = document.getElementById("sh-providers");
    if (!list || !list.length) {
      host.innerHTML = '<div class="sh-empty">No provider calls have been recorded by a breaker yet since server start.</div>';
      return;
    }
    host.innerHTML = list.map(function (p) {
      var st = p.state || "closed";
      var bits = [];
      if (st === "open" && p.retry_after_sec) bits.push("retry allowed in " + Math.round(p.retry_after_sec) + "s");
      if (st === "open") bits.push("last cooldown " + Math.round(p.cooldown_sec || 0) + "s");
      bits.push("failures " + (p.failures || 0) + " (total " + (p.total_failures || 0) + ")");
      bits.push("successes " + (p.total_successes || 0));
      var err = p.last_error ? '<div class="sh-detail">Last error: ' + esc(p.last_error) + '</div>' : "";
      return '<div class="sh-row ' + (st === "closed" ? "" : st === "open" ? "down" : "slow") + '">' +
        '<span class="pstate ' + esc(st) + '">' + (BREAKER_LABEL[st] || String(st).toUpperCase()) + '</span>' +
        '<div class="sh-body">' +
          '<div class="sh-top"><span class="sh-name">' + esc(p.provider || "provider") + '</span>' +
            '<span class="sh-ms">' + (st === "closed" ? "requests allowed" : st === "open" ? "requests paused" : "one probe allowed") + '</span></div>' +
          '<div class="sh-detail">' + esc(bits.join(" · ")) + '</div>' + err +
        '</div></div>';
    }).join("");
  }

  async function load(force) {
    var btn = document.getElementById("sh-refresh");
    btn.classList.add("busy"); btn.textContent = "Probing…";
    try {
      var r = await fetch("/api/health" + (force ? "?refresh=1" : ""), { cache: "no-store" });
      var d = await r.json();
      if (!d || d.error) throw new Error((d && d.error) || "bad response");
      state.data = d;
      var v = document.getElementById("sh-verdict");
      var verdict = (d.summary && d.summary.verdict) || "UNKNOWN";
      v.textContent = verdict;
      v.className = "sh-verdict " + (verdict.indexOf("OUTAGE") >= 0 ? "outage" : verdict === "DEGRADED" ? "degraded" : "ok");
      document.getElementById("sh-asof").textContent = stamp(d);
      renderSummary(d.summary || {});
      renderGroups(d.items);
      renderFreshness(d.data_freshness);
      renderProviders(d.providers);
    } catch (e) {
      document.getElementById("sh-asof").textContent = "offline — retrying";
      document.getElementById("sh-groups").innerHTML = '<div class="sh-empty">Could not reach /api/health: ' + esc(e.message) + '</div>';
    }
    btn.classList.remove("busy"); btn.textContent = "Refresh";
  }

  document.getElementById("sh-refresh").addEventListener("click", function () { load(true); });
  load(false);
  setInterval(function () { if (!document.hidden) load(false); }, 60000);
})();
};
