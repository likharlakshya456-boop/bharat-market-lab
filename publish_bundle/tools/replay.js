/* Historical replay: complete cached sessions only, rendered bar by bar. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var TF_MINUTES = { "5m": 5, "60m": 60 };
  var DRAFT_KEY = "bml_journal_draft_v1";
  var state = {
    tf: "5m", sym: "", sessions: null, session: null, bars: null,
    cursor: 0, playing: false, speed: 1, timer: null
  };

  function esc(s) { return BML.esc(s); }
  function banner(html, kind) {
    var b = $("rp-banner");
    b.className = "tool-banner" + (kind ? " " + kind : "");
    b.innerHTML = html;
  }
  function timeHM(iso) {
    if (!iso) return "—";
    try {
      return new Intl.DateTimeFormat("en-GB", {
        timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false
      }).format(new Date(iso));
    } catch (e) { return "—"; }
  }
  function dateLabel(iso) {
    try {
      return new Intl.DateTimeFormat("en-IN", {
        timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "numeric"
      }).format(new Date(iso + "T00:00:00+05:30"));
    } catch (e) { return iso; }
  }
  function n2(v) {
    var n = Number(v);
    return isFinite(n) ? n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : "—";
  }
  function volume(v) {
    var n = Number(v);
    if (!isFinite(n)) return "—";
    if (n >= 1e7) return (n / 1e7).toFixed(2) + "Cr";
    if (n >= 1e5) return (n / 1e5).toFixed(2) + "L";
    return Math.round(n).toLocaleString("en-IN");
  }

  function loadSymbols() {
    var sel = $("rp-symbol");
    sel.innerHTML = '<option value="">Loading cached symbols…</option>';
    $("rp-load").disabled = true;
    fetch("/api/replay/symbols?tf=" + encodeURIComponent(state.tf), { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (d) {
        if (!d || d.error) throw new Error((d && d.error) || "bad response");
        if (!d.symbols || !d.symbols.length) throw new Error("no cached symbols for this timeframe");
        var prev = state.sym;
        sel.innerHTML = d.symbols.map(function (s) {
          return '<option value="' + esc(s.sym) + '">' + esc(s.sym) + "</option>";
        }).join("");
        state.sym = d.symbols.some(function (s) { return s.sym === prev; }) ? prev :
          (d.symbols.some(function (s) { return s.sym === "NIFTY"; }) ? "NIFTY" : d.symbols[0].sym);
        sel.value = state.sym;
        $("rp-load").disabled = false;
        $("rp-dataset-note").textContent = d.count + " local symbol files · " + d.timeframe +
          " · source " + d.source + ". " + d.note;
        resetStage("Choose a symbol and load its sessions.");
      })
      .catch(function (e) {
        sel.innerHTML = '<option value="">No cached symbols</option>';
        banner("Replay data unavailable: " + esc(e.message) + ". No session is invented.", "bad");
      });
  }

  function loadSessions() {
    var sym = $("rp-symbol").value;
    if (!sym) return;
    state.sym = sym;
    state.sessions = null;
    state.session = null;
    state.bars = null;
    resetStage("Loading local sessions…");
    fetch("/api/replay/sessions?sym=" + encodeURIComponent(sym) + "&tf=" + encodeURIComponent(state.tf), { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (d) {
        if (!d || d.error) throw new Error((d && d.error) || "bad response");
        state.sessions = d;
        renderSessions(d);
        if (!d.available) {
          banner("<b>No replayable session for " + esc(sym) + " (" + esc(state.tf) + ").</b> " + esc(d.detail || d.error || "") +
            " Nothing is interpolated.", "bad");
        } else {
          banner("<b>Historical replay — not live.</b> " + d.coverage.valid_sessions + " complete session(s) available for " +
            esc(sym) + " · " + esc(state.tf) + ". Choose one; incomplete sessions stay disabled.", "ok");
        }
      })
      .catch(function (e) {
        banner("Could not load sessions: " + esc(e.message) + ". No replay data is guessed.", "bad");
        $("rp-session-list").innerHTML = '<div class="empty">Session load failed.</div>';
      });
  }

  function renderSessions(d) {
    var host = $("rp-session-list");
    var sub = $("rp-sessions-sub");
    var cov = d.coverage || {};
    sub.textContent = (d.available ? cov.valid_sessions + " complete · " + cov.excluded_sessions + " excluded · " +
      (cov.valid_from || "?") + " → " + (cov.valid_to || "?") + " · expected " + d.expected_bars + " bars/session" :
      "No complete sessions in this dataset.");
    var html = "";
    if (d.sessions && d.sessions.length) {
      html += '<div class="tchips" style="margin-bottom:8px"><span class="chip fresh">' + d.sessions.length + " REPLAYABLE</span>" +
        '<span class="chip unavailable">' + (d.excluded || []).length + " EXCLUDED</span></div>";
      html += d.sessions.map(function (s) {
        var on = state.session && state.session.date === s.date;
        return '<button type="button" class="tbtn' + (on ? " primary" : "") + '" data-session="' + esc(s.date) + '" style="width:100%;justify-content:space-between;margin-bottom:5px">' +
          "<span>" + esc(dateLabel(s.date)) + " · " + esc(s.weekday) + "</span>" +
          '<span class="mono">' + s.bars + " bars</span></button>";
      }).join("");
    }
    if (d.excluded && d.excluded.length) {
      html += '<h3 style="font:800 11px var(--mono);letter-spacing:.06em;text-transform:uppercase;color:var(--soft);margin:12px 0 6px">Disabled · incomplete</h3>';
      html += d.excluded.map(function (s) {
        var missing = (s.missing_slots || []).slice(0, 3).map(timeHM).join(", ");
        return '<div class="tool-list" style="margin-bottom:5px"><li style="display:block">' +
          '<div><b>' + esc(dateLabel(s.date)) + "</b> · " + esc(s.weekday) + ' <span class="chip unavailable">DISABLED</span></div>' +
          '<div class="tool-note" style="margin-top:3px">' + esc(s.reason || "incomplete") +
          (missing ? " · first missing " + esc(missing) : "") + "</div></li></div>";
      }).join("");
    }
    if (!html) html = '<div class="empty">No sessions in this dataset.</div>';
    host.innerHTML = html;
    Array.prototype.forEach.call(host.querySelectorAll("[data-session]"), function (btn) {
      btn.addEventListener("click", function () { loadSession(btn.getAttribute("data-session")); });
    });
  }

  function resetStage(message) {
    state.session = null;
    state.bars = null;
    state.cursor = 0;
    pause();
    $("rp-stage-title").textContent = "Replay stage";
    $("rp-stage-sub").textContent = message || "No session loaded.";
    $("rp-chart-empty").style.display = "grid";
    $("rp-chart-empty").textContent = message || "Load a complete session to draw it.";
    $("rp-bars").innerHTML = '<tr><td colspan="6" class="empty">No bars yet.</td></tr>';
    $("rp-clock").textContent = "—";
    $("rp-barcount").textContent = "0 / 0 bars";
    $("rp-slider").max = "0"; $("rp-slider").value = "0"; $("rp-slider").disabled = true;
    $("rp-play").disabled = true; $("rp-prev").disabled = true; $("rp-next").disabled = true;
    $("rp-journal").disabled = true;
    $("rp-provenance").innerHTML = '<div class="empty">No dataset loaded.</div>';
    draw();
  }

  function loadSession(date) {
    if (!state.sym) return;
    pause();
    fetch("/api/replay/bars?sym=" + encodeURIComponent(state.sym) + "&tf=" + encodeURIComponent(state.tf) + "&date=" + encodeURIComponent(date), { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (d) {
        if (!d || !d.available) throw new Error((d && (d.detail || d.error)) || "session unavailable");
        if (!d.bars || !d.bars.length) throw new Error("the session has no bars");
        state.session = d.session;
        state.bars = d;
        state.cursor = 0;
        state.playing = false;
        $("rp-stage-title").textContent = d.sym + " · " + dateLabel(d.session.date) + " · " + d.tf;
        $("rp-stage-sub").textContent = "Historical replay — not live · " + d.bars.length + " cached bars · source " + d.source;
        $("rp-chart-empty").style.display = "none";
        $("rp-play").disabled = false;
        $("rp-prev").disabled = false;
        $("rp-next").disabled = false;
        $("rp-journal").disabled = false;
        renderProvenance(d);
        updateControls();
        renderStage();
        banner("<b>Historical replay — not live.</b> " + esc(d.sym) + " · " + esc(dateLabel(d.session.date)) +
          " · " + d.bars.length + " bars from " + esc(d.source) + ". Press Play or step with the arrows.", "ok");
        renderSessions(state.sessions || {});
        $("rp-stage").focus();
      })
      .catch(function (e) {
        pause();
        banner("That session is disabled: " + esc(e.message) + ". No candle was interpolated or invented.", "bad");
      });
  }

  function renderProvenance(d) {
    var rows = [
      ["Symbol / timeframe", d.sym + " · " + d.tf + (d.timeframe ? " (" + d.timeframe + ")" : "")],
      ["Source", d.source + " · " + d.provider],
      ["Cache path", d.path],
      ["Cache file mtime", d.file_mtime ? BML.istStamp(d.file_mtime) : "unknown"],
      ["Expected bars", d.session.expected_bars + " (complete exchange grid)"],
      ["Loaded bars", d.bars.length],
      ["Missing slots", (d.missing_slots || []).length ? d.missing_slots.join(", ") : "none in this session"],
      ["Banner", d.banner],
      ["Server note", d.note || ""]
    ];
    $("rp-provenance").innerHTML = '<dl class="kv">' + rows.map(function (r) {
      return "<dt>" + esc(r[0]) + "</dt><dd>" + esc(r[1]) + "</dd>";
    }).join("") + "</dl>";
    $("rp-source").textContent = "LOCAL · " + String(d.source || "cache").toUpperCase();
  }

  function renderStage() {
    updateControls();
    draw();
    renderBarTable();
  }

  function updateControls() {
    var bars = state.bars && state.bars.bars ? state.bars.bars : [];
    var max = Math.max(0, bars.length - 1);
    var slider = $("rp-slider");
    slider.max = String(max);
    slider.value = String(Math.min(state.cursor, max));
    slider.disabled = !bars.length;
    $("rp-barcount").textContent = bars.length ? (state.cursor + 1) + " / " + bars.length + " bars" : "0 / 0 bars";
    var bar = bars[state.cursor];
    $("rp-clock").textContent = bar ? (bar.time ? BML.istStamp(bar.time) : "—") : "—";
    if (bar) slider.setAttribute("aria-valuetext", timeHM(bar.time) + ", close " + n2(bar.close));
    $("rp-play").textContent = state.playing ? "Pause" : "Play";
    $("rp-prev").disabled = !bars.length || state.cursor <= 0;
    $("rp-next").disabled = !bars.length || state.cursor >= max;
  }

  function renderBarTable() {
    var bars = state.bars && state.bars.bars ? state.bars.bars : [];
    var body = $("rp-bars");
    if (!bars.length) { body.innerHTML = '<tr><td colspan="6" class="empty">No bars yet.</td></tr>'; return; }
    var start = Math.max(0, state.cursor - 9);
    var rows = bars.slice(start, state.cursor + 1).map(function (b, i) {
      var current = start + i === state.cursor;
      return '<tr' + (current ? ' style="background:var(--forest-100)"' : "") + '>' +
        "<td class=\"mono\">" + esc(timeHM(b.time)) + (current ? " · cursor" : "") + "</td>" +
        '<td class="num">' + n2(b.open) + "</td><td class=\"num\">" + n2(b.high) + "</td>" +
        '<td class="num">' + n2(b.low) + "</td><td class=\"num\">" + n2(b.close) + "</td>" +
        '<td class="num">' + volume(b.volume) + "</td></tr>";
    }).join("");
    body.innerHTML = rows;
  }

  function draw() {
    var canvas = $("rp-chart");
    if (!canvas) return;
    var dpr = window.devicePixelRatio || 1;
    var cssW = canvas.clientWidth || canvas.parentElement.clientWidth || 600;
    var cssH = 270;
    canvas.width = Math.max(1, Math.round(cssW * dpr));
    canvas.height = Math.round(cssH * dpr);
    var ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssW, cssH);
    var bars = state.bars && state.bars.bars;
    var cc = window.bmlCss ? window.bmlCss : function (v) { return v; };
    if (!bars || !bars.length) {
      ctx.fillStyle = cc("var(--soft)");
      ctx.font = "12px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("Load a complete session to draw it.", cssW / 2, cssH / 2);
      return;
    }
    var left = 8, right = 64, top = 12, bottom = 26;
    var plotW = Math.max(10, cssW - left - right), plotH = Math.max(10, cssH - top - bottom);
    var lows = bars.map(function (b) { return Number(b.low); });
    var highs = bars.map(function (b) { return Number(b.high); });
    var min = Math.min.apply(null, lows), max = Math.max.apply(null, highs);
    if (!isFinite(min) || !isFinite(max)) { min = 0; max = 1; }
    if (min === max) { min -= 1; max += 1; }
    var pad = (max - min) * 0.04;
    min -= pad; max += pad;
    var start = new Date(bars[0].time).getTime();
    var stepMs = (TF_MINUTES[state.tf] || 5) * 60000;
    var end = new Date(bars[bars.length - 1].time).getTime() + stepMs;
    var tSpan = Math.max(1, end - start);
    function x(t) { return left + (t - start) / tSpan * plotW; }
    function y(v) { return top + (max - v) / (max - min) * plotH; }

    // grid + labels
    ctx.strokeStyle = cc("var(--line)"); ctx.lineWidth = 1;
    ctx.fillStyle = cc("var(--soft)"); ctx.font = "10px 'JetBrains Mono', monospace"; ctx.textAlign = "right";
    for (var g = 0; g <= 4; g++) {
      var v = min + (max - min) * g / 4;
      var yy = y(v);
      ctx.beginPath(); ctx.moveTo(left, yy); ctx.lineTo(left + plotW, yy); ctx.stroke();
      ctx.fillText(n2(v), cssW - 4, yy + 3);
    }
    ctx.textAlign = "center";
    var ticks = [start, start + tSpan / 3, start + 2 * tSpan / 3, end];
    ticks.forEach(function (t) {
      var xx = x(t);
      ctx.strokeStyle = cc("var(--line2)"); ctx.beginPath(); ctx.moveTo(xx, top); ctx.lineTo(xx, top + plotH); ctx.stroke();
      ctx.fillStyle = cc("var(--soft)");
      ctx.fillText(timeHM(new Date(t).toISOString()), xx, cssH - 7);
    });

    // candles up to the cursor only
    var bodyW = Math.max(1, Math.min(7, plotW / bars.length * 0.62));
    for (var i = 0; i <= state.cursor && i < bars.length; i++) {
      var b = bars[i], xx = x(new Date(b.time).getTime() + stepMs / 2);
      var up = Number(b.close) >= Number(b.open);
      ctx.strokeStyle = cc(up ? "var(--green)" : "var(--red)");
      ctx.fillStyle = cc(up ? "var(--green)" : "var(--red)");
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(xx, y(Number(b.high))); ctx.lineTo(xx, y(Number(b.low))); ctx.stroke();
      var yo = y(Number(b.open)), yc = y(Number(b.close));
      var bodyTop = Math.min(yo, yc), bodyH = Math.max(1, Math.abs(yc - yo));
      ctx.fillRect(xx - bodyW / 2, bodyTop, bodyW, bodyH);
    }
    // current cursor marker
    if (bars[state.cursor]) {
      var cx = x(new Date(bars[state.cursor].time).getTime() + stepMs / 2);
      ctx.strokeStyle = "rgba(11,95,68,.5)"; ctx.setLineDash([3, 3]);
      ctx.beginPath(); ctx.moveTo(cx, top); ctx.lineTo(cx, top + plotH); ctx.stroke();
      ctx.setLineDash([]);
    }
    ctx.fillStyle = cc("var(--ink)"); ctx.font = "700 10px 'JetBrains Mono', monospace"; ctx.textAlign = "left";
    ctx.fillText("HISTORICAL REPLAY — NOT LIVE", left + 2, top + 10);
  }

  function play() {
    var bars = state.bars && state.bars.bars;
    if (!bars || !bars.length) return;
    if (state.playing) { pause(); return; }
    if (state.cursor >= bars.length - 1) state.cursor = 0;
    state.playing = true;
    updateControls();
    tick();
  }
  function pause() {
    state.playing = false;
    if (state.timer) { clearTimeout(state.timer); state.timer = null; }
    if ($("rp-play")) updateControls();
  }
  function tick() {
    if (!state.playing) return;
    state.timer = setTimeout(function () {
      if (document.hidden) {
        pause();
        banner("<b>Historical replay — not live.</b> Paused because this tab was hidden. Press Play to continue.", "ok");
        return;
      }
      var bars = state.bars.bars;
      if (state.cursor >= bars.length - 1) { pause(); return; }
      state.cursor++;
      renderStage();
      if (state.cursor >= bars.length - 1) pause();
      else tick();
    }, Math.max(120, 900 / Math.max(0.5, state.speed)));
  }
  function step(delta) {
    if (!state.bars || !state.bars.bars) return;
    pause();
    state.cursor = Math.max(0, Math.min(state.bars.bars.length - 1, state.cursor + delta));
    renderStage();
  }

  function saveDraft() {
    if (!state.bars || !state.session) { banner("Load a replay session before attaching a note.", "bad"); return; }
    if (BML.storageInfo().mode === "none") {
      banner("Browser storage is blocked, so a journal draft would be lost on navigation. Enable storage or write the note elsewhere.", "bad");
      return;
    }
    var note = $("rp-note").value.trim();
    if (!note) { banner("Write a note first — even one line about what you saw.", "bad"); $("rp-note").focus(); return; }
    var payload = {
      symbol: state.bars.sym,
      date: state.session.date,
      setup: "Historical replay · " + state.bars.tf,
      notes: note,
      tf: state.bars.tf,
      session_date: state.session.date,
      replay: {
        symbol: state.bars.sym, tf: state.bars.tf, session_date: state.session.date,
        captured_at: new Date().toISOString(),
        note: "Historical replay — not live. " + state.session.bars + " cached bars from " + state.bars.source +
          "; file mtime " + (state.bars.file_mtime || "unknown") + ". No live quote was requested."
      }
    };
    if (!BML.writeJSON(DRAFT_KEY, payload)) {
      banner("Could not write the local draft (storage may be full). Nothing was navigated.", "bad");
      return;
    }
    location.href = "/journal.html";
  }

  // ---------- wiring ----------

  $("rp-tf").addEventListener("change", function () {
    state.tf = this.value;
    state.sym = "";
    state.sessions = null;
    resetStage("Timeframe changed. Load sessions for a symbol.");
    $("rp-session-list").innerHTML = '<div class="empty">Choose a symbol and load its sessions.</div>';
    $("rp-sessions-sub").textContent = "Choose a symbol and load its sessions.";
    loadSymbols();
  });
  $("rp-symbol").addEventListener("change", function () {
    state.sym = this.value;
    state.sessions = null;
    resetStage("Symbol changed. Press Load sessions.");
    $("rp-session-list").innerHTML = '<div class="empty">Press Load sessions to scan the local cache.</div>';
  });
  $("rp-load").addEventListener("click", loadSessions);
  $("rp-play").addEventListener("click", play);
  $("rp-prev").addEventListener("click", function () { step(-1); });
  $("rp-next").addEventListener("click", function () { step(1); });
  $("rp-slider").addEventListener("input", function () {
    pause();
    state.cursor = parseInt(this.value, 10) || 0;
    renderStage();
  });
  $("rp-speed").addEventListener("change", function () {
    state.speed = Number(this.value) || 1;
    if (state.playing) { pause(); play(); }
  });
  $("rp-journal").addEventListener("click", saveDraft);
  $("rp-stage").addEventListener("keydown", function (e) {
    if (e.target.closest("button, input, select, textarea")) return;
    if (e.key === " " || e.key === "Spacebar") { e.preventDefault(); play(); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); step(-1); }
    else if (e.key === "ArrowRight") { e.preventDefault(); step(1); }
    else if (e.key === "Home") { e.preventDefault(); pause(); state.cursor = 0; renderStage(); }
    else if (e.key === "End") { e.preventDefault(); pause(); state.cursor = Math.max(0, (state.bars && state.bars.bars ? state.bars.bars.length - 1 : 0)); renderStage(); }
  });
  document.addEventListener("visibilitychange", function () {
    if (document.hidden && state.playing) {
      pause();
      banner("<b>Historical replay — not live.</b> Paused because this tab was hidden. Press Play to continue.", "ok");
    }
  });
  window.addEventListener("resize", draw);

  state.tf = $("rp-tf").value;
  loadSymbols();
  draw();
})();
