/* Market calendar page: session status, next transition, month evidence. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var state = { data: null, month: "", loading: false, seq: 0 };

  function statusWord(s) {
    return ({
      open: "OPEN", "pre-open": "PRE-OPEN", closed: "CLOSED", unknown: "UNKNOWN",
      weekend: "WEEKEND", holiday: "HOLIDAY", trading_day: "TRADING DAY",
      verified: "VERIFIED", stale: "STALE", unavailable: "UNAVAILABLE"
    })[s] || String(s || "unknown").toUpperCase();
  }
  function chipFor(s) {
    var cls = ({ open: "fresh", "pre-open": "delayed", closed: "closed", unknown: "unknown",
      weekend: "closed", holiday: "holiday", trading_day: "fresh",
      verified: "verified", stale: "stale", unavailable: "unavailable" })[s] || "unknown";
    return '<span class="chip ' + cls + '">' + BML.esc(statusWord(s)) + "</span>";
  }
  function inWords(iso) {
    if (!iso) return "—";
    var t = new Date(iso).getTime();
    if (isNaN(t)) return "—";
    var d = Math.round((t - Date.now()) / 1000);
    if (d <= 0) return "now";
    if (d < 90) return "in " + d + "s";
    if (d < 5400) return "in " + Math.round(d / 60) + "m";
    if (d < 172800) return "in " + (d / 3600).toFixed(1) + "h";
    return "in " + Math.round(d / 86400) + "d";
  }
  function stamp(iso) {
    return iso ? BML.istStamp(iso) : "—";
  }

  function renderBanner(d) {
    var b = $("cal-banner");
    if (!d) {
      b.className = "tool-banner bad";
      b.textContent = "Calendar unavailable — no payload was returned.";
      return;
    }
    var t = d.today || {};
    var h = d.holidays || {};
    var parts = [];
    var cls = "tool-banner";
    if (t.status === "open" || t.status === "pre-open") {
      cls += " ok";
      parts.push("NSE equity is " + statusWord(t.status).toLowerCase() + " · " + (t.reason || ""));
    } else if (t.status === "closed") {
      parts.push("NSE equity is closed · " + (t.reason || ""));
    } else {
      cls += " bad";
      parts.push("NSE equity session is unknown · " + (t.reason || "holiday calendar unavailable"));
    }
    parts.push("as of " + stamp(d.as_of));
    if (h.status && h.status !== "verified") {
      parts.push("holiday list " + statusWord(h.status).toLowerCase() + (h.age_days != null ? " (" + h.age_days + "d old)" : ""));
    }
    b.className = cls;
    b.innerHTML = "<span>" + parts.map(BML.esc).join(" · ") + '</span><span class="mono">' +
      BML.esc(d.timezone || "Asia/Kolkata") + "</span>";
  }

  function renderToday(d) {
    var t = d.today || {};
    var hol = t.holiday || {};
    var ses = t.session;
    var html = "";
    html += '<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px">' +
      chipFor(t.status) + '<span class="mono" style="font-size:11px;color:var(--soft)">' + BML.esc(t.date || "") + "</span></div>";
    html += '<dl class="kv">';
    html += "<dt>Reason</dt><dd>" + BML.esc(t.reason || "—") + "</dd>";
    html += "<dt>Session</dt><dd>" + (ses ? BML.esc(ses.label + " · " + ses.start_ist + "–" + ses.end_ist + " IST") : "No current session") + "</dd>";
    html += "<dt>Next transition</dt><dd>" + (t.next_transition
      ? BML.esc(t.next_transition.label) + " · " + BML.esc(t.next_transition.at_ist || "") + " · " + BML.esc(inWords(t.next_transition.at))
      : "—") + "</dd>";
    html += "<dt>Next open</dt><dd>" + (t.next_open
      ? BML.esc(t.next_open.at_ist || "") + " · " + BML.esc(inWords(t.next_open.at))
      : "—") + "</dd>";
    html += "<dt>Holiday basis</dt><dd>" + BML.esc(hol.reason || "—") + "</dd>";
    html += "</dl>";
    $("today-body").innerHTML = html;
    $("today-sub").textContent = (d.primary_venue === "NSE_CM" ? "NSE equity (CM) · " : "") +
      "All times IST. Certainty is attached to every transition.";
  }

  function renderNext(d) {
    var t = d.today || {};
    var rows = [];
    if (t.next_transition) {
      rows.push(["Next transition", t.next_transition.label + " · " + t.next_transition.at_ist + " (" + inWords(t.next_transition.at) + ")"]);
      rows.push(["Certainty", t.next_transition.certainty === "verified" ? "Verified by the cached holiday list" : "Holiday calendar unverified for this date"]);
    }
    if (t.next_open) rows.push(["Next open", t.next_open.at_ist + " (" + inWords(t.next_open.at) + ")"]);
    var hol = t.holiday || {};
    rows.push(["Holiday status", hol.weekend ? "Weekend (structural)" : hol.status === "trading_day" ? "Not a listed NSE holiday" : (hol.reason || "Unknown")]);
    $("next-body").innerHTML = rows.length
      ? '<dl class="kv">' + rows.map(function (r) {
          return "<dt>" + BML.esc(r[0]) + "</dt><dd>" + BML.esc(r[1]) + "</dd>";
        }).join("") + "</dl>"
      : '<div class="empty">No future transition is verifiable from the current data.</div>';
  }

  function renderVenues(d) {
    var host = $("venues");
    var venues = d.venues || [];
    if (!venues.length) { host.innerHTML = '<div class="empty">No venue data.</div>'; return; }
    host.innerHTML = venues.map(function (v) {
      var hr = v.holiday || {};
      var sessionRows = (v.sessions || []).map(function (s) {
        return '<div class="session-row ' + (s.state === "current" ? "current" : "") + '">' +
          "<span>" + BML.esc(s.label) + (s.state === "current" ? " · current" : s.state === "past" ? " · past" : " · upcoming") + "</span>" +
          '<span class="mono">' + BML.esc(s.start_ist + "–" + s.end_ist) + "</span></div>";
      }).join("");
      return '<article class="tool-card">' +
        '<div style="display:flex;justify-content:space-between;gap:8px;align-items:center;flex-wrap:wrap">' +
          "<h3>" + BML.esc(v.label) + "</h3>" + chipFor(v.status) + "</div>" +
        '<p class="sub">' + BML.esc(v.reason || "") + "</p>" +
        sessionRows +
        '<p class="tool-note">' + (hr.status === "trading_day"
          ? "Holiday calendar: verified for " + BML.esc(v.exchange) + " on this date. " + BML.esc(hr.reason || "")
          : "Holiday calendar: " + BML.esc(String(hr.reason || "unknown").replace(/\.$/, "")) + ".") + "</p>" +
        "</article>";
    }).join("");
  }

  function dayClass(day) {
    var c = ["cal-day"];
    if (day.weekend) c.push("weekend");
    if (day.holiday_status === "holiday") c.push("holiday");
    if (day.holiday_status === "unknown") c.push("unknown");
    if (day.is_today) c.push("today");
    return c.join(" ");
  }

  function renderMonth(d) {
    var m = d.month || {};
    var days = m.days || [];
    $("cal-month-label").textContent = m.label || "—";
    var first = m.first_weekday == null ? 0 : m.first_weekday;
    var html = '<div class="cal-grid" role="grid" aria-label="' + BML.esc(m.label || "Month") + '">';
    ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].forEach(function (dow) {
      html += '<div class="cal-dow" role="columnheader">' + dow + "</div>";
    });
    for (var i = 0; i < first; i++) html += '<div class="cal-day blank" aria-hidden="true"></div>';
    days.forEach(function (day) {
      var tag = day.holiday_status === "holiday" ? "NSE holiday" :
        day.holiday_status === "weekend" ? "Weekend" :
        day.holiday_status === "trading_day" ? "Trading day" : "Unknown";
      var label = day.date + " · " + tag;
      html += '<div class="' + dayClass(day) + '" role="gridcell" aria-label="' + BML.esc(label) + '" title="' + BML.esc(label) + '">' +
        '<span class="d">' + day.day + "</span><span class=\"tag\">" + BML.esc(tag) + "</span></div>";
    });
    html += "</div>";
    html += '<div class="cal-legend"><span><i></i>Trading day</span><span><i class="weekend"></i>Weekend</span>' +
      '<span><i class="holiday"></i>NSE holiday</span><span><i class="unknown"></i>Not covered / unknown</span></div>';
    $("month-body").innerHTML = html;
    $("month-sub").textContent = (m.label || "Month") + " · NSE equity evidence. " +
      (m.holiday_source && m.holiday_source.status ? "Holiday list " + statusWord(m.holiday_source.status).toLowerCase() + "." : "");
  }

  function renderHoliday(d) {
    var h = d.holidays || {};
    var upcoming = h.upcoming || [];
    var html = '<dl class="kv">' +
      "<dt>Source</dt><dd>" + BML.esc(h.source || "—") + "</dd>" +
      "<dt>Fetched</dt><dd>" + BML.esc(h.fetched_at_ist ? stamp(h.fetched_at_ist) : "—") +
        (h.age_days != null ? " · " + BML.esc(h.age_days + " days old") : "") + "</dd>" +
      "<dt>Status</dt><dd>" + chipFor(h.status) + (h.stale ? " <b>stale</b>" : "") + "</dd>" +
      "<dt>Covered years</dt><dd>" + BML.esc((h.covered_years || []).join(", ") || "—") + "</dd>" +
      "<dt>Cache file</dt><dd class=\"mono\">" + BML.esc(h.cache_file || "—") + "</dd>" +
      "</dl>";
    html += '<p class="tool-note">' + BML.esc(h.note || "") + "</p>";
    html += '<h3 style="font:800 12px var(--sans);margin:14px 0 6px;color:var(--ink)">Upcoming listed holidays</h3>';
    html += upcoming.length
      ? '<ul class="tool-list">' + upcoming.map(function (x) {
          return '<li><span class="grow"><b>' + BML.esc(x.date) + "</b> · " + BML.esc(x.weekday) + "</span>" +
            '<span class="mono">' + (x.days_until === 0 ? "today" : "in " + x.days_until + "d") + "</span></li>";
        }).join("") + "</ul>"
      : '<div class="empty">No listed holiday falls in the next 120 days of covered data.</div>';
    html += '<p class="tool-note"><b>BSE:</b> no verified holiday feed is configured, so a BSE weekday holiday stays unknown here rather than being copied from NSE.</p>';
    $("holiday-body").innerHTML = html;
  }

  function render(d) {
    state.data = d;
    renderBanner(d);
    renderToday(d);
    renderNext(d);
    renderVenues(d);
    renderMonth(d);
    renderHoliday(d);
  }

  function shiftMonth(delta) {
    if (!state.data || !state.data.month) return;
    var y = state.data.month.year, m = state.data.month.month + delta;
    if (m < 1) { m = 12; y--; }
    if (m > 12) { m = 1; y++; }
    state.month = y + "-" + String(m).padStart(2, "0");
    load();
  }

  function load() {
    if (state.loading) return;
    state.loading = true;
    var seq = ++state.seq;
    var qs = state.month ? "?month=" + encodeURIComponent(state.month) : "";
    fetch("/api/calendar" + qs, { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (d) {
        if (seq !== state.seq) return;
        if (!d || d.error) throw new Error((d && d.error) || "bad response");
        state.month = d.month ? d.month.year + "-" + String(d.month.month).padStart(2, "0") : state.month;
        render(d);
      })
      .catch(function (e) {
        $("cal-banner").className = "tool-banner bad";
        $("cal-banner").textContent = "Calendar unavailable: " + e.message + " — no session status is guessed.";
      })
      .then(function () { state.loading = false; });
  }

  function loadExpiries() {
    var btn = $("expiry-load"), host = $("expiry-body"), st = $("expiry-state");
    btn.disabled = true;
    st.textContent = "LOADING";
    st.className = "chip delayed";
    host.innerHTML = '<div class="empty">Requesting the expiry list from Upstox…</div>';
    fetch("/api/optionchain/expiries?sym=NIFTY", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d.error) throw new Error(d.error);
        st.textContent = "LOADED";
        st.className = "chip fresh";
        var rows = (d.expiries || []).map(function (e) {
          return '<li><span class="grow mono">' + BML.esc(e) + "</span></li>";
        }).join("");
        host.innerHTML = '<div class="chips" style="margin-bottom:8px">' + BML.chip("local", "SOURCE " + String(d.source || "upstox").toUpperCase()) +
          BML.chip("unknown", "FETCHED " + (d.fetched_at_ist ? stamp(d.fetched_at_ist) : "unknown")) +
          BML.chip(d.cache_age_sec != null && d.cache_age_sec < 60 ? "fresh" : "delayed", "CACHE " + BML.ageText(d.cache_age_sec)) + "</div>" +
          '<ul class="tool-list">' + rows + "</ul>" +
          '<p class="tool-note">' + BML.esc(d.note || "") + " Scope: " + BML.esc(d.scope || "") + ". Expiries are calendar metadata, not a live quote.</p>";
      })
      .catch(function (e) {
        st.textContent = "UNAVAILABLE";
        st.className = "chip unavailable";
        host.innerHTML = '<div class="empty">Expiry lookup failed: ' + BML.esc(e.message) + ". Nothing is predicted; the rest of the calendar still works.</div>";
      })
      .then(function () { btn.disabled = false; });
  }

  function renderMacroRadar(d) {
    var vixChip = $("vix-regime-chip"), vixBody = $("vix-radar-body");
    var evChip = $("events-status-chip"), evBody = $("events-radar-body");
    if (!vixBody || !evBody) return;
    var v = (d && d.vix) || {};
    if (v.current != null) {
      var rCls = v.regime === "LOW_VOL" ? "fresh" : (v.regime === "HIGH_VOL" ? "stale" : "delayed");
      vixChip.className = "chip " + rCls;
      vixChip.textContent = v.regime === "LOW_VOL" ? "BUYER REGIME" : (v.regime === "HIGH_VOL" ? "SELLER REGIME" : "BALANCED");
      var rank = v.iv_rank != null ? Math.max(0, Math.min(100, Number(v.iv_rank))) : 50;
      vixBody.innerHTML =
        '<dl class="kv">' +
          '<dt>India VIX</dt><dd class="mono"><b>' + BML.esc(Number(v.current).toFixed(2)) + '</b> <span style="color:var(--soft)">(' + BML.esc(v.source || "—") + ")</span></dd>" +
          '<dt>IV Rank (1Y)</dt><dd class="mono"><b>' + (v.iv_rank != null ? BML.esc(v.iv_rank + "%") : "—") + '</b> · IV Percentile: ' + (v.iv_percentile != null ? BML.esc(v.iv_percentile + "%") : "—") + "</dd>" +
          '<dt>52W Range</dt><dd class="mono">' + BML.esc(v.low_52w != null ? Number(v.low_52w).toFixed(2) : "—") + " – " + BML.esc(v.high_52w != null ? Number(v.high_52w).toFixed(2) : "—") + " (" + BML.esc(String(v.sample_days || 0)) + " sessions)</dd>" +
          '<dt>Regime</dt><dd><b>' + BML.esc(v.regime_label || "—") + "</b></dd>" +
        "</dl>" +
        '<div style="height:8px;background:var(--bg-2,#F1EEE5);border-radius:999px;overflow:hidden;margin:10px 0 8px"><div style="height:100%;width:' + rank.toFixed(0) + '%;background:' + (v.regime === "HIGH_VOL" ? "var(--red,#B4232C)" : (v.regime === "LOW_VOL" ? "var(--green,#146C43)" : "var(--forest,#0B4D38)")) + '"></div></div>' +
        '<p class="tool-note">' + BML.esc(v.strategy_bias || "") + "</p>";
    } else {
      vixChip.className = "chip unavailable";
      vixChip.textContent = "UNAVAILABLE";
      vixBody.innerHTML = '<div class="empty">India VIX data is currently unavailable. Nothing is fabricated.</div>';
    }

    var evs = (d && d.events) || [];
    var portals = (d && d.macro_portals) || [];
    evChip.className = "chip " + (d && d.events_status === "fresh" ? "fresh" : (d && d.events_status === "cached" ? "delayed" : "unavailable"));
    evChip.textContent = (d && d.events_status ? String(d.events_status).toUpperCase() : "UNAVAILABLE") + (evs.length ? " · " + evs.length : "");
    var evHtml = "";
    if (evs.length) {
      evHtml += '<ul class="tool-list" style="max-height:220px;overflow-y:auto">' + evs.slice(0, 15).map(function (e) {
        return '<li><span class="grow"><a href="/charts.html?sym=' + encodeURIComponent(e.sym) + '" style="font-weight:700;color:var(--forest);text-decoration:none">' + BML.esc(e.sym) + '</a> · ' + BML.esc(e.category || e.purpose || "") + ' <span style="color:var(--soft);font-size:11px">' + BML.esc(e.purpose || "") + '</span></span><span class="mono">' + BML.esc(e.date || "") + "</span></li>";
      }).join("") + "</ul>";
    } else {
      evHtml += '<div class="empty">No upcoming NSE F&amp;O corporate events returned right now.</div>';
    }
    if (portals.length) {
      evHtml += '<h3 style="font:800 12px var(--sans);margin:14px 0 6px;color:var(--ink)">Official Macro Schedules</h3><ul class="tool-list">' +
        portals.map(function (p) {
          return '<li><span class="grow"><a href="' + BML.esc(p.url) + '" target="_blank" rel="noopener" style="font-weight:700;color:var(--forest);text-decoration:none">' + BML.esc(p.institution) + ' ↗</a><br><span style="font-size:11px;color:var(--soft)">' + BML.esc(p.impact || "") + '</span></span><span class="chip">' + BML.esc(p.category || "") + "</span></li>";
        }).join("") + "</ul>";
    }
    evBody.innerHTML = evHtml;
  }

  function loadMacroRadar() {
    if (!$("vix-radar-body")) return;
    fetch("/api/macro-radar", { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(renderMacroRadar)
      .catch(function () {
        if ($("vix-regime-chip")) { $("vix-regime-chip").className = "chip unavailable"; $("vix-regime-chip").textContent = "UNAVAILABLE"; }
        if ($("events-status-chip")) { $("events-status-chip").className = "chip unavailable"; $("events-status-chip").textContent = "UNAVAILABLE"; }
      });
  }

  $("cal-refresh").addEventListener("click", function () { load(); loadMacroRadar(); });
  $("cal-prev").addEventListener("click", function () { shiftMonth(-1); });
  $("cal-next").addEventListener("click", function () { shiftMonth(1); });
  $("expiry-load").addEventListener("click", loadExpiries);
  load();
  loadMacroRadar();
  setInterval(function () { if (!document.hidden) load(); }, 60000);
  document.addEventListener("visibilitychange", function () { if (!document.hidden) load(); });
})();
