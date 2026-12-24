/* Bharat Market Lab — global panel module (shared by standalone /global.html
 * and embedded /terminal.html shadow root without unsafe-eval). */
window.BML_PANELS = window.BML_PANELS || {};
window.BML_PANELS["global"] = function (document) {
(function () {
  var state = { data: null, filter: "All", timer: null };
  var GROUPS = ["US futures", "US close", "Asia", "Europe", "Commodities", "Rates & FX", "Risk"];

  function fmt(n, dp) {
    if (n === null || n === undefined || !isFinite(n)) return "—";
    return n.toLocaleString("en-IN", { minimumFractionDigits: dp, maximumFractionDigits: dp });
  }
  function pctValue(v) {
    if (v === null || v === undefined || !isFinite(v)) return "—";
    v = Math.round(v * 1e6) / 1e6;
    if (v === 0) return "0.00%";
    if (Math.abs(v) < 0.01) {
      var bp = v * 100;
      return (bp > 0 ? "+" : "−") + Math.abs(bp).toFixed(2) + " bp";
    }
    return (v > 0 ? "+" : "−") + Math.abs(v).toFixed(2) + "%";
  }
  function chgText(it) {
    if (it.kind === "pct") {
      if (it.chg === null || it.chg === undefined || !isFinite(it.chg)) return "—";
      var bp = Math.round(it.chg * 100);
      return (bp > 0 ? "+" : bp < 0 ? "−" : "") + Math.abs(bp) + " bp";
    }
    if (it.sym === "USDINR=X") {
      if (it.chg === null || it.chg === undefined || !isFinite(it.chg)) return "—";
      var p = Math.round(it.chg * 100);
      return (p > 0 ? "+" : p < 0 ? "−" : "") + Math.abs(p) + " paise";
    }
    return pctValue(it.chg_pct);
  }
  function tone(v) { return v > 0 ? "pos" : v < 0 ? "neg" : "flat"; }
  function statusLabel(it) {
    var s = it.status || (it.last == null ? "unavailable" : "unknown");
    if (s === "fresh") return it.is_live ? "LIVE" : "FRESH";
    if (s === "closed") return "CLOSED";
    if (s === "delayed") return "DELAYED";
    if (s === "stale") return "STALE";
    if (s === "invalid") return "INVALID";
    if (s === "unavailable") return "UNAVAILABLE";
    if (s === "unverified") return "UNVERIFIED";
    return "UNKNOWN";
  }
  function ageText(sec) {
    if (sec == null || !isFinite(sec)) return "";
    if (sec < 90) return sec + "s";
    if (sec < 5400) return Math.round(sec / 60) + "m";
    if (sec < 172800) return (sec / 3600).toFixed(1) + "h";
    return (sec / 86400).toFixed(1) + "d";
  }
  function timeText(it) {
    var src = it.source_time_ist || it.source_time;
    if (src) return "quote " + String(src).slice(11, 19) + " IST";
    var ft = it.fetch_time_ist || it.fetch_time;
    return ft ? "fetched " + String(ft).slice(11, 19) + " IST" : "";
  }
  function istClock(ms) {
    try {
      return new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }).format(new Date(ms)) + " IST";
    } catch (e) { return "—"; }
  }
  function driverChg(x) {
    if (x.kind === "pct") {
      if (x.chg === null || x.chg === undefined || !isFinite(x.chg)) return "—";
      var bp = Math.round(x.chg * 100);
      return (bp > 0 ? "+" : bp < 0 ? "−" : "") + Math.abs(bp) + " bp";
    }
    if (x.sym === "USDINR=X") {
      if (x.chg === null || x.chg === undefined || !isFinite(x.chg)) return "—";
      var p = Math.round(x.chg * 100);
      return (p > 0 ? "+" : p < 0 ? "−" : "") + Math.abs(p) + " paise";
    }
    return pctValue(x.chg_pct);
  }

  function renderImpact(d) {
    var imp = d.impact || {};
    var available = imp.available !== false && imp.score !== null && imp.score !== undefined;
    var score = available ? Number(imp.score) : null;
    var scoreEl = document.getElementById("gw-score");
    scoreEl.textContent = available ? (score > 0 ? "+" : "") + score.toFixed(1) : "—";
    scoreEl.style.color = available ? (score >= 15 ? "var(--green)" : score <= -15 ? "var(--red)" : "var(--ink)") : "var(--soft)";
    var lbl = document.getElementById("gw-label");
    lbl.textContent = imp.label || (available ? "—" : "UNAVAILABLE");
    lbl.style.color = available ? (score >= 15 ? "var(--green)" : score <= -15 ? "var(--red)" : "var(--amber)") : "var(--crimson)";
    document.getElementById("gw-meaning").textContent = imp.meaning || "";
    var pin = document.getElementById("gw-gauge-pin");
    pin.style.display = available ? "" : "none";
    if (available) pin.style.left = Math.max(0, Math.min(100, (score + 100) / 2)) + "%";

    function list(el, arr, cls) {
      if (!available) {
        el.innerHTML = '<div class="gw-empty">Score withheld — not enough current, valid inputs.</div>';
        return;
      }
      if (!arr || !arr.length) { el.innerHTML = '<div class="gw-empty">None material right now.</div>'; return; }
      el.innerHTML = arr.map(function (x) {
        var st = statusLabel(x);
        var pts = x.score_contribution;
        var ptsTxt = (pts === null || pts === undefined || !isFinite(pts)) ? "" :
          (pts > 0 ? "+" : pts < 0 ? "−" : "") + Math.abs(pts).toFixed(1) + " pts";
        return '<div class="gw-item ' + cls + '"><b>' + x.label +
          '<i class="' + tone(x.chg_pct) + '">' + driverChg(x) + '</i></b>' +
          '<p>' + (x.why || "") + ' <span class="st ' + (x.status || "") + '">' + st + '</span>' +
          (ptsTxt ? ' <span class="gw-pts">' + ptsTxt + ' to score</span>' : '') + '</p></div>';
      }).join("");
    }
    list(document.getElementById("gw-headwinds"), imp.headwinds, "bad");
    list(document.getElementById("gw-tailwinds"), imp.tailwinds, "good");

    var note = imp.note || "";
    if (imp.excluded && imp.excluded.length) {
      note += " Excluded as not current/valid: " + imp.excluded.map(function (x) {
        return (x.label || x.sym) + " [" + (x.status || "unknown") + (x.age_sec != null ? ", " + ageText(x.age_sec) + " old" : "") + "]";
      }).join("; ") + ".";
    }
    document.getElementById("gw-note").textContent = note;
  }

  function renderTabs() {
    var el = document.getElementById("gw-tabs");
    var all = ["All"].concat(GROUPS);
    el.innerHTML = all.map(function (g) {
      return '<button type="button" class="gw-tab' + (g === state.filter ? " on" : "") + '" data-g="' + g + '">' + g + '</button>';
    }).join("");
    Array.prototype.forEach.call(el.querySelectorAll(".gw-tab"), function (b) {
      b.addEventListener("click", function () {
        state.filter = b.getAttribute("data-g");
        renderTabs(); renderGroups();
      });
    });
  }

  function renderGroups() {
    var items = (state.data && state.data.items) || [];
    var host = document.getElementById("gw-groups");
    if (!items.length) { host.innerHTML = '<div class="gw-empty">No global data yet.</div>'; return; }
    var html = "";
    GROUPS.forEach(function (g) {
      if (state.filter !== "All" && state.filter !== g) return;
      var rows = items.filter(function (x) { return x.group === g; });
      if (!rows.length) return;
      html += '<div class="gw-group"><div class="gw-group-t">' + g + '</div><div class="gw-grid">';
      rows.forEach(function (it) {
        var st = statusLabel(it);
        var stCls = it.status || (it.error ? "unavailable" : "");
        var tm = timeText(it);
        var age = ageText(it.age_sec);
        var meta = [tm, age ? age + " old" : "", it.freshness_basis === "fetch_time_only" ? "fetch-time basis" : ""].filter(Boolean).join(" · ");
        if (it.error || it.last == null || it.chg_pct == null) {
          html += '<div class="gw-card err"><div class="r1"><span class="sh">' + it.short + '</span>' +
            '<span class="ch flat">n/a</span></div><div class="v">—</div><div class="nm">' + it.label + '</div>' +
            '<div class="st ' + stCls + '">' + st + '</div>' +
            (meta ? '<div class="tm">' + meta + '</div>' : '') +
            (it.error ? '<div class="gw-warn" title="' + String(it.error).replace(/"/g, '&quot;') + '">Source unavailable</div>' : '') +
            '<div class="bar"><i style="width:0;background:var(--soft)"></i></div></div>';
          return;
        }
        var dp = it.dp || 2;
        var val = fmt(it.last, dp) + (it.kind === "pct" ? "%" : "");
        var usable = (it.status === "fresh" || it.status === "delayed" || it.status === "closed");
        var z = it.typ ? Math.max(-2, Math.min(2, it.chg_pct / it.typ)) : 0;
        var w = usable ? Math.min(100, Math.abs(z) / 2 * 100) : 0;
        var good = it.w ? (it.sig * it.chg_pct > 0) : (it.chg_pct > 0);
        var col = it.chg_pct === 0 ? "var(--soft)" : (good ? "var(--green)" : "var(--red)");
        html += '<div class="gw-card"><div class="r1"><span class="sh">' + it.short + '</span>' +
          '<span class="ch ' + tone(it.chg_pct) + '">' + chgText(it) + '</span></div>' +
          '<div class="v">' + val + '</div><div class="nm" title="' + it.label + '">' + it.label + '</div>' +
          '<div class="st ' + stCls + '">' + st + '</div>' +
          (meta ? '<div class="tm">' + meta + '</div>' : '') +
          (!usable ? '<div class="gw-warn">Not current — excluded from the score</div>' : '') +
          '<div class="bar"><i style="width:' + w.toFixed(0) + '%;background:' + col + '"></i></div></div>';
      });
      html += '</div></div>';
    });
    host.innerHTML = html || '<div class="gw-empty">Nothing in this group.</div>';
  }

  function stamp(d) {
    if (!d || !d.as_of) return "—";
    var fr = d.freshness || {};
    var counts = fr.counts || {};
    var badge = d.stale ? " · some inputs stale/unavailable" : " · check each card's status";
    var fetched = d.served_at ? istClock(d.served_at * 1000) : istClock(d.as_of * 1000);
    var details = Object.keys(counts).filter(function (k) { return counts[k] > 0; })
      .map(function (k) { return counts[k] + " " + k; }).join(", ");
    return "served " + fetched + (details ? " · " + details : "") + badge;
  }

  async function load(force) {
    var btn = document.getElementById("gw-refresh");
    btn.classList.add("busy"); btn.textContent = "Refreshing…";
    try {
      var r = await fetch("/api/global" + (force ? "?refresh=1" : ""), { cache: "no-store" });
      var d = await r.json();
      if (!d || d.error) throw new Error((d && d.error) || "bad response");
      state.data = d;
      renderImpact(d); renderTabs(); renderGroups();
      document.getElementById("gw-asof").textContent = stamp(d);
    } catch (e) {
      document.getElementById("gw-asof").textContent = "offline — retrying";
      document.getElementById("gw-groups").innerHTML = '<div class="gw-empty">Global Markets feed is currently unavailable (' + e.message + ')</div>';
    }
    btn.classList.remove("busy"); btn.textContent = "Refresh";
  }

  document.getElementById("gw-refresh").addEventListener("click", function () { load(true); });
  load(false);
  PollGuard.register("global", 60000, function () { load(false); });
})();
};
