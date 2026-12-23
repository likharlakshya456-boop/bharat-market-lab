(function () {
  "use strict";
  var inr = function (n) { return "₹" + Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 }); };
  var txt = function (v) { return String(v == null ? "—" : v); };
  var esc = function (s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  };
  function $(id) { return document.getElementById(id); }
  function set(id, v) { var e = $(id); if (e) e.textContent = v; }
  function cls(n) { return n > 0 ? "up" : (n < 0 ? "dn" : ""); }
  function typeOf(t) {
    if (t.instrument === "option") return '<span class="opt-chip">' + esc(t.opt_type) + "</span>";
    return '<span class="eq-chip">EQ</span>';
  }
  function strikeOf(t) { return t.instrument === "option" ? esc(t.strike) : "—"; }
  function qtyOf(t) { return esc(t.qty) + (t.instrument === "option" ? " × " + esc(t.lot_size) : ""); }

  var STATE = {
    mode: "equity",
    online: false,
    portfolio: null,
    eqQuote: null,
    optChain: null,
    lotSize: 75,
    resetArmed: false,
    refreshTimer: null,
  };

  function setMsg(text, kind) {
    var el = $("pt-msg");
    if (!el) return;
    el.textContent = text || "";
    el.className = "pt-msg" + (kind ? " " + kind : "");
  }

  function setConnBadge(online, detail) {
    STATE.online = online;
    var b = $("ld-conn-badge");
    if (b) {
      b.textContent = online ? "PAPER ENGINE ONLINE" : "OFFLINE SNAPSHOT";
      b.className = "chip " + (online ? "online" : "offline");
    }
    var submit = $("pt-submit");
    if (submit) submit.disabled = !online;
    var rebase = $("pt-rebase-btn");
    if (rebase) rebase.disabled = !online;
    var reset = $("pt-reset-btn");
    if (reset) reset.disabled = !online;
    var dailyBtn = $("pt-daily-btn");
    if (dailyBtn) dailyBtn.disabled = !online;
    if (online && detail) set("ld-source", detail);
  }

  function metrics(closed, initial) {
    var pnls = closed.map(function (t) { return Number(t.realised_pnl || 0); });
    var total = pnls.reduce(function (s, n) { return s + n; }, 0);
    var wins = pnls.filter(function (n) { return n > 0; });
    var losses = pnls.filter(function (n) { return n < 0; });
    var grossWin = wins.reduce(function (s, n) { return s + n; }, 0);
    var grossLoss = Math.abs(losses.reduce(function (s, n) { return s + n; }, 0));
    var avgWin = wins.length ? grossWin / wins.length : 0;
    var avgLoss = losses.length ? grossLoss / losses.length : 0;
    var pf = grossLoss > 0 ? (grossWin / grossLoss) : (grossWin > 0 ? Infinity : 0);
    var expectancy = closed.length ? total / closed.length : 0;
    var eq = Number(initial || 1000000);
    var peak = eq, maxDD = 0, curve = [eq];
    closed.slice().sort(function (a, b) {
      return String(a.closed_at || a.opened_at).localeCompare(String(b.closed_at || b.opened_at));
    }).forEach(function (t) {
      eq += Number(t.realised_pnl || 0);
      curve.push(eq);
      if (eq > peak) peak = eq;
      var dd = peak - eq;
      if (dd > maxDD) maxDD = dd;
    });
    var cur = 0, maxW = 0, maxL = 0;
    pnls.forEach(function (n) {
      if (n > 0) { cur = cur > 0 ? cur + 1 : 1; if (cur > maxW) maxW = cur; }
      else if (n < 0) { cur = cur < 0 ? cur - 1 : -1; if (-cur > maxL) maxL = -cur; }
      else { cur = 0; }
    });
    return {
      total: total, wins: wins.length, losses: losses.length, avgWin: avgWin, avgLoss: avgLoss,
      pf: pf, expectancy: expectancy, maxDD: maxDD,
      best: pnls.length ? Math.max.apply(null, pnls) : 0,
      worst: pnls.length ? Math.min.apply(null, pnls) : 0,
      maxW: maxW, maxL: maxL, curve: curve, finalEq: eq,
    };
  }

  function drawCurve(curve, initial) {
    var c = $("ld-curve"); if (!c || !curve.length) return;
    var ctx = c.getContext("2d"); if (!ctx) return;
    var dpr = window.devicePixelRatio || 1;
    var W = c.width = c.clientWidth * dpr;
    var H = c.height = c.clientHeight * dpr;
    ctx.clearRect(0, 0, W, H);
    var pad = 18 * dpr;
    var min = Math.min.apply(null, curve), max = Math.max.apply(null, curve);
    if (max === min) { max = min + 1; min = min - 1; }
    function x(i) { return pad + (i * (W - pad * 2) / Math.max(1, curve.length - 1)); }
    function y(v) { return H - pad - ((v - min) * (H - pad * 2) / (max - min)); }
    var by = y(Number(initial || curve[0]));
    ctx.strokeStyle = "rgba(148,163,184,0.5)"; ctx.lineWidth = 1; ctx.setLineDash([4, 4]);
    ctx.beginPath(); ctx.moveTo(pad, by); ctx.lineTo(W - pad, by); ctx.stroke(); ctx.setLineDash([]);
    var lineTok = curve[curve.length - 1] >= (initial || curve[0]) ? "var(--green)" : "var(--red)";
    ctx.strokeStyle = window.bmlCss ? window.bmlCss(lineTok) : lineTok;
    ctx.lineWidth = 2 * dpr; ctx.beginPath();
    curve.forEach(function (v, i) { if (i === 0) ctx.moveTo(x(i), y(v)); else ctx.lineTo(x(i), y(v)); });
    ctx.stroke();
    ctx.lineTo(x(curve.length - 1), by); ctx.lineTo(x(0), by); ctx.closePath();
    ctx.fillStyle = curve[curve.length - 1] >= (initial || curve[0]) ? "rgba(22,163,74,0.08)" : "rgba(220,38,38,0.08)";
    ctx.fill();
    ctx.fillStyle = ctx.strokeStyle; ctx.beginPath();
    ctx.arc(x(curve.length - 1), y(curve[curve.length - 1]), 3 * dpr, 0, Math.PI * 2); ctx.fill();
  }

  function hitBadge(t) {
    var ltp = Number(t.ltp || 0);
    if (!ltp) return "";
    var sl = t.sl != null ? Number(t.sl) : null;
    var tg = t.target != null ? Number(t.target) : null;
    if (t.side === "BUY") {
      if (tg && ltp >= tg) return '<span class="hit-chip tp">TARGET HIT</span>';
      if (sl && ltp <= sl) return '<span class="hit-chip sl">SL HIT</span>';
    } else {
      if (tg && ltp <= tg) return '<span class="hit-chip tp">TARGET HIT</span>';
      if (sl && ltp >= sl) return '<span class="hit-chip sl">SL HIT</span>';
    }
    return "";
  }

  function paint(d) {
    STATE.portfolio = d;
    var cap = Number(d.initial_capital || 0), cash = Number(d.cash || 0);
    var upnl = Number(d.unrealised_pnl || 0);
    var closed = d.closed_trades || [], open = d.positions || [];
    var m = metrics(closed, cap);
    var total = m.total;
    var winRate = closed.length ? Math.round(m.wins / closed.length * 100) : null;

    var deployed = d.deployed_capital != null ? Number(d.deployed_capital) : 0;
    var avail = d.available_capital != null ? Number(d.available_capital) : Math.max(0, cash - deployed);
    set("ld-cap", inr(cap));
    set("ld-eq", inr(d.equity != null ? d.equity : cash));
    set("ld-avail", inr(avail));
    set("ld-deployed", inr(deployed));
    set("ld-cash", inr(cash));
    var upEl = $("ld-upnl");
    if (upEl) {
      upEl.textContent = (upnl >= 0 ? "+" : "") + inr(upnl);
      upEl.className = "v " + cls(upnl);
    }
    var pnlEl = $("ld-pnl");
    if (pnlEl) {
      pnlEl.textContent = (total >= 0 ? "+" : "") + inr(total);
      pnlEl.className = "v " + cls(total);
    }
    set("ld-count", String(closed.length));
    set("ld-win", winRate == null ? "—" : winRate + "%");
    set("ld-open", String(open.length));

    set("ld-avgwin", m.wins ? inr(m.avgWin) : "—");
    set("ld-avgloss", m.losses ? inr(m.avgLoss) : "—");
    set("ld-pf", m.pf === Infinity ? "∞" : (closed.length ? m.pf.toFixed(2) : "—"));
    set("ld-exp", (m.expectancy >= 0 ? "+" : "") + inr(m.expectancy));
    set("ld-dd", inr(m.maxDD));
    set("ld-best", (m.best >= 0 ? "+" : "") + inr(m.best));
    set("ld-worst", (m.worst >= 0 ? "+" : "") + inr(m.worst));
    set("ld-streak", "W" + m.maxW + " / L" + m.maxL);
    drawCurve(m.curve, cap);
    paintDailyRule(d.daily_rule);
    paintLearning(d.learning);

    var ob = $("ld-open-body");
    if (ob) {
      ob.innerHTML = open.length ? open.map(function (t) {
        var u = Number(t.unrealised_pnl || 0);
        var closeBtn = STATE.online
          ? '<button type="button" class="pt-btn close-btn" data-close-id="' + esc(t.id) + '">Close @ LTP</button>'
          : '<span style="color:var(--soft)">Offline</span>';
        return "<tr><td><b>" + esc(t.underlying || t.sym) + "</b>" + hitBadge(t) + "</td><td>" + typeOf(t) +
          "</td><td>" + strikeOf(t) + "</td><td>" + esc(t.side) + "</td><td>" + qtyOf(t) +
          "</td><td>" + esc(t.entry) + "</td><td>" + esc(t.sl == null ? "—" : t.sl) +
          "</td><td>" + esc(t.target == null ? "—" : t.target) + "</td><td>" + esc(t.ltp) +
          "</td><td class='" + cls(u) + "'>" + (u >= 0 ? "+" : "") + inr(u) +
          "</td><td title='" + esc(t.reason) + "'>" + esc(txt(t.reason).slice(0, 60)) +
          "</td><td>" + closeBtn + "</td></tr>";
      }).join("") : '<tr><td colspan="12" style="color:var(--soft)">No open paper positions. Place an order above to start.</td></tr>';

      ob.querySelectorAll("[data-close-id]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          closePosition(btn.getAttribute("data-close-id"), btn);
        });
      });
    }

    var cb = $("ld-closed-body");
    if (cb) {
      cb.innerHTML = closed.length ? closed.slice().reverse().map(function (t) {
        var p = Number(t.realised_pnl || 0);
        var symRaw = String(t.underlying || t.sym || "").split(" ")[0].toUpperCase();
        var dtRaw = String(t.closed_at || t.opened_at || "").slice(0, 10);
        var reviewLinks = '<a href="/replay.html?sym=' + encodeURIComponent(symRaw) + '&date=' + encodeURIComponent(dtRaw) + '" style="color:var(--forest);font-weight:700;text-decoration:none;margin-right:6px">Replay</a>' +
          '<a href="/journal.html?sym=' + encodeURIComponent(symRaw) + '" style="color:var(--muted);text-decoration:none">Journal</a>';
        return "<tr><td>" + esc(t.opened_at) + "</td><td><b>" + esc(t.underlying || t.sym) + "</b></td><td>" +
          typeOf(t) + "</td><td>" + strikeOf(t) + "</td><td>" + esc(t.side) + "</td><td>" + qtyOf(t) +
          "</td><td>" + esc(t.entry) + "</td><td>" + esc(t.exit) + "</td><td class='" + cls(p) + "'>" +
          (p >= 0 ? "+" : "") + inr(p) + "</td><td>" + esc(t.closed_at) + "</td><td title='" + esc(t.reason) +
          "'>" + esc(txt(t.reason).slice(0, 80)) + "</td><td>" + reviewLinks + "</td></tr>";
      }).join("") : '<tr><td colspan="12" style="color:var(--soft)">No closed paper trades yet.</td></tr>';
    }
    updatePreview();
  }

  function offline() {
    setConnBadge(false);
    ["ld-cap", "ld-eq", "ld-avail", "ld-deployed", "ld-cash", "ld-upnl", "ld-pnl", "ld-count", "ld-win", "ld-open",
      "ld-avgwin", "ld-avgloss", "ld-pf", "ld-exp", "ld-dd", "ld-best", "ld-worst", "ld-streak"]
      .forEach(function (id) { set(id, "—"); });
    var ob = $("ld-open-body");
    if (ob) ob.innerHTML = '<tr><td colspan="12" style="color:var(--soft)">Paper book unreachable — no number shown rather than a guessed one.</td></tr>';
    var cb = $("ld-closed-body");
    if (cb) cb.innerHTML = '<tr><td colspan="12" style="color:var(--soft)">Paper book unreachable — no number shown rather than a guessed one.</td></tr>';
  }

  function loadPortfolio(silent) {
    return fetch("/api/paper/portfolio", { cache: "no-store" })
      .then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json().then(function (d) { return { d: d, live: true }; });
      })
      .catch(function () {
        if (silent) return null;
        return fetch("/paper-book.json", { cache: "no-store" })
          .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
          .then(function (s) { return { d: s.portfolio || s, live: false, at: s.generated_at }; });
      })
      .then(function (x) {
        if (!x) { if (!silent) offline(); return; }
        if (x.live) {
          var stamp = new Date().toLocaleTimeString("en-IN", { hour12: false });
          setConnBadge(true, "Connected to simulated paper engine (no broker orders) · Last synced " + stamp);
        } else {
          setConnBadge(false);
          set("ld-source", "Live paper engine unreachable — showing deploy-time snapshot" +
            (x.at ? " (" + x.at + " IST)" : "") + ". Order entry is disabled until online.");
        }
        paint(x.d);
      })
      .catch(function () { if (!silent) offline(); });
  }

  /* ---- Live symbols & quotes ---- */
  function loadSymbols() {
    fetch("/api/symbols?fno=1", { cache: "force-cache" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        var dl = $("pt-sym-list");
        if (!dl || !d || !d.symbols) return;
        dl.innerHTML = d.symbols.filter(function (s) { return s.kind === "equity" && s.fno !== false; }).map(function (s) {
          return '<option value="' + esc(s.symbol) + '">' + esc(s.name || s.symbol) + " (F&amp;O)</option>";
        }).join("");
      })
      .catch(function () {});
  }

  function fetchEquityQuote() {
    var sym = ($("pt-sym") && $("pt-sym").value || "").trim().toUpperCase();
    var qEl = $("pt-live-quote");
    if (!sym || !qEl) return;
    qEl.innerHTML = "Fetching live quote for <strong>" + esc(sym) + "</strong>…";
    fetch("/api/sm/quote?sym=" + encodeURIComponent(sym) + "&live=1", { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (q) {
        if (q && q.ltp != null) {
          STATE.eqQuote = q;
          var pct = q.pct != null ? " (" + (q.pct >= 0 ? "+" : "") + Number(q.pct).toFixed(2) + "%)" : "";
          qEl.innerHTML = "Live <strong>" + esc(sym) + "</strong>: <strong>" + inr(q.ltp) + "</strong>" +
            esc(pct) + " · <span style='text-transform:uppercase'>" + esc(q.status || "live") + "</span>";
        } else {
          STATE.eqQuote = null;
          qEl.innerHTML = "Live quote unavailable for <strong>" + esc(sym) + "</strong> — enter price manually.";
        }
        updatePreview();
      })
      .catch(function () {
        STATE.eqQuote = null;
        qEl.innerHTML = "Quote fetch failed — enter price manually.";
        updatePreview();
      });
  }

  function loadOptionChain() {
    var und = ($("pt-und") && $("pt-und").value) || "NIFTY";
    var optType = ($("pt-opt-type") && $("pt-opt-type").value) || "CE";
    var sel = $("pt-strike");
    var qEl = $("pt-live-quote");
    if (!sel || !qEl) return;
    qEl.innerHTML = "Loading live option chain for <strong>" + esc(und) + "</strong>…";
    fetch("/api/optionchain?sym=" + encodeURIComponent(und), { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (oc) {
        if (!oc || oc.error || !oc.chain || !oc.chain.length) {
          STATE.optChain = null;
          sel.innerHTML = '<option value="">Chain unavailable</option>';
          qEl.innerHTML = "Live option chain unavailable for <strong>" + esc(und) + "</strong>.";
          updatePreview();
          return;
        }
        STATE.optChain = oc;
        var fallbackLot = und === "BANKNIFTY" ? 30 : und === "SENSEX" ? 20 : und === "FINNIFTY" ? 65 : und === "MIDCPNIFTY" ? 120 : 75;
        STATE.lotSize = Number(oc.lot_size || fallbackLot);
        populateStrikes(optType);
      })
      .catch(function () {
        STATE.optChain = null;
        sel.innerHTML = '<option value="">Chain unavailable</option>';
        qEl.innerHTML = "Failed to load option chain.";
        updatePreview();
      });
  }

  function populateStrikes(optType) {
    var oc = STATE.optChain;
    var sel = $("pt-strike");
    if (!oc || !sel) return;
    var key = optType === "PE" ? "pe_ltp" : "ce_ltp";
    var spot = Number(oc.spot || 0);
    var prevStrike = sel.value;
    var bestAtm = null, bestDiff = Infinity;
    sel.innerHTML = oc.chain.map(function (row) {
      var st = Number(row.strike || 0);
      var ltp = row[key];
      var diff = Math.abs(st - spot);
      if (diff < bestDiff) { bestDiff = diff; bestAtm = String(st); }
      var ltpLabel = ltp != null ? "₹" + Number(ltp).toFixed(2) : "—";
      return '<option value="' + esc(st) + '" data-ltp="' + esc(ltp == null ? "" : ltp) + '">' +
        esc(st) + " " + esc(optType) + " · " + esc(ltpLabel) + "</option>";
    }).join("");
    if (prevStrike && Array.prototype.some.call(sel.options, function (o) { return o.value === prevStrike; })) {
      sel.value = prevStrike;
    } else if (bestAtm) {
      sel.value = bestAtm;
    }
    updateOptionQuoteBanner();
  }

  function selectedOptionLtp() {
    var sel = $("pt-strike");
    if (!sel || sel.selectedIndex < 0) return 0;
    var opt = sel.options[sel.selectedIndex];
    return Number(opt && opt.getAttribute("data-ltp") || 0);
  }

  function updateOptionQuoteBanner() {
    var oc = STATE.optChain;
    var qEl = $("pt-live-quote");
    if (!oc || !qEl) return;
    var und = ($("pt-und") && $("pt-und").value) || "NIFTY";
    var optType = ($("pt-opt-type") && $("pt-opt-type").value) || "CE";
    var strike = ($("pt-strike") && $("pt-strike").value) || "";
    var ltp = selectedOptionLtp();
    qEl.innerHTML = "<strong>" + esc(und) + "</strong> Spot <strong>" + inr(oc.spot) +
      "</strong> · Exp " + esc(oc.expiry || "—") + " · Lot <strong>" + esc(STATE.lotSize) +
      "</strong> · " + esc(strike) + " " + esc(optType) + " LTP: <strong>" +
      (ltp > 0 ? inr(ltp) : "—") + "</strong>";
    updatePreview();
  }

  function updateSubmitButton() {
    var btn = $("pt-submit");
    if (!btn) return;
    var side = STATE.mode === "option"
      ? ($("pt-opt-side") ? $("pt-opt-side").value : "BUY")
      : ($("pt-eq-side") ? $("pt-eq-side").value : "BUY");
    btn.textContent = "Place Paper " + side + " Order";
    btn.className = "pt-btn " + (side === "SHORT" ? "short" : "primary");
  }

  function updatePreview() {
    var prevEl = $("pt-preview");
    if (!prevEl) return;
    updateSubmitButton();
    var entry = 0, qty = 0, sl = 0, target = 0, mult = 1;
    if (STATE.mode === "option") {
      var lots = Math.max(0, Number($("pt-opt-lots").value || 0));
      mult = STATE.lotSize || 1;
      qty = lots;
      entry = Number($("pt-opt-entry").value || 0) || selectedOptionLtp();
      sl = Number($("pt-opt-sl").value || 0);
      target = Number($("pt-opt-target").value || 0);
    } else {
      qty = Math.max(0, Number($("pt-eq-qty").value || 0));
      entry = Number($("pt-eq-entry").value || 0) || Number(STATE.eqQuote && STATE.eqQuote.ltp || 0);
      sl = Number($("pt-eq-sl").value || 0);
      target = Number($("pt-eq-target").value || 0);
    }
    var notional = entry > 0 && qty > 0 ? entry * qty * mult : 0;
    var risk = entry > 0 && sl > 0 && qty > 0 ? Math.abs(entry - sl) * qty * mult : 0;
    var reward = entry > 0 && target > 0 && qty > 0 ? Math.abs(target - entry) * qty * mult : 0;
    var rr = risk > 0 && reward > 0 ? "1:" + (reward / risk).toFixed(2) : "—";
    prevEl.innerHTML = "Notional: <strong>" + (notional > 0 ? inr(notional) : "—") +
      "</strong> · Risk: <strong>" + (risk > 0 ? inr(risk) : "—") +
      "</strong> · R:R: <strong>" + esc(rr) + "</strong>";
  }

  function setMode(mode) {
    STATE.mode = mode;
    var isOpt = mode === "option";
    $("pt-eq-fields").classList.toggle("is-hidden", isOpt);
    $("pt-opt-fields").classList.toggle("is-hidden", !isOpt);
    $("pt-tab-eq").classList.toggle("active", !isOpt);
    $("pt-tab-opt").classList.toggle("active", isOpt);
    $("pt-tab-eq").setAttribute("aria-selected", String(!isOpt));
    $("pt-tab-opt").setAttribute("aria-selected", String(isOpt));
    $("pt-sym").required = !isOpt;
    $("pt-eq-qty").required = !isOpt;
    if (isOpt) {
      if (!STATE.optChain) loadOptionChain();
      else updateOptionQuoteBanner();
    } else {
      fetchEquityQuote();
    }
    updatePreview();
  }

  /* ---- Order actions ---- */
  function submitOrder(e) {
    e.preventDefault();
    if (!STATE.online) { setMsg("Paper engine is offline.", "err"); return; }
    var payload = {};
    var reason = ($("pt-reason").value || "").trim() || "Online Paper Desk";
    if (STATE.mode === "option") {
      var und = $("pt-und").value;
      var optType = $("pt-opt-type").value;
      var strike = Number($("pt-strike").value || 0);
      var lots = parseInt($("pt-opt-lots").value, 10) || 1;
      var oEntry = $("pt-opt-entry").value ? Number($("pt-opt-entry").value) : null;
      var oSl = $("pt-opt-sl").value ? Number($("pt-opt-sl").value) : null;
      var oTgt = $("pt-opt-target").value ? Number($("pt-opt-target").value) : null;
      if (!strike) { setMsg("Select an option strike first.", "err"); return; }
      payload = {
        sym: und + " " + strike + " " + optType,
        side: $("pt-opt-side").value,
        qty: lots,
        entry: oEntry,
        sl: oSl,
        target: oTgt,
        reason: reason,
        instrument: "option",
        underlying: und,
        opt_type: optType,
        strike: strike,
        lot_size: STATE.lotSize,
      };
    } else {
      var sym = ($("pt-sym").value || "").trim().toUpperCase();
      var qty = parseInt($("pt-eq-qty").value, 10) || 0;
      var eEntry = $("pt-eq-entry").value ? Number($("pt-eq-entry").value) : null;
      var eSl = $("pt-eq-sl").value ? Number($("pt-eq-sl").value) : null;
      var eTgt = $("pt-eq-target").value ? Number($("pt-eq-target").value) : null;
      if (!sym || qty <= 0) { setMsg("Enter a valid symbol and positive quantity.", "err"); return; }
      payload = {
        sym: sym,
        side: $("pt-eq-side").value,
        qty: qty,
        entry: eEntry,
        sl: eSl,
        target: eTgt,
        reason: reason,
        instrument: "equity",
      };
    }

    var btn = $("pt-submit");
    if (btn) btn.disabled = true;
    setMsg("Placing paper order…", "");
    fetch("/api/paper/order", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (btn) btn.disabled = !STATE.online;
        if (res && res.ok && res.position) {
          var p = res.position;
          setMsg("Filled " + p.side + " " + p.sym + " × " + p.qty + " @ " + inr(p.entry) +
            " (" + (p.fill_basis || "live") + ")", "ok");
          $("pt-reason").value = "";
          loadPortfolio(true);
        } else {
          setMsg((res && res.error) || "Order rejected.", "err");
        }
      })
      .catch(function () {
        if (btn) btn.disabled = !STATE.online;
        setMsg("Network error placing order.", "err");
      });
  }

  function closePosition(id, btn) {
    if (!id || !STATE.online) return;
    if (btn) { btn.disabled = true; btn.textContent = "Closing…"; }
    fetch("/api/paper/close", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: id }),
    })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (res && res.ok && res.closed) {
          var c = res.closed;
          var pnl = Number(c.realised_pnl || 0);
          setMsg("Closed " + c.sym + " @ " + inr(c.exit) + " · Realised " + (pnl >= 0 ? "+" : "") + inr(pnl),
            pnl >= 0 ? "ok" : "err");
          loadPortfolio(true);
        } else {
          if (btn) { btn.disabled = false; btn.textContent = "Close @ LTP"; }
          setMsg((res && res.error) || "Could not close position.", "err");
        }
      })
      .catch(function () {
        if (btn) { btn.disabled = false; btn.textContent = "Close @ LTP"; }
        setMsg("Network error closing position.", "err");
      });
  }

  function rebaseCapital() {
    var val = Number($("pt-cap-input").value || 0);
    if (val <= 0) { setMsg("Enter a positive capital amount.", "err"); return; }
    setMsg("Updating starting capital…", "");
    fetch("/api/paper/rebase", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ capital: val }),
    })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (res && res.ok) {
          setMsg("Paper capital updated to " + inr(res.initial_capital) + ".", "ok");
          loadPortfolio(true);
        } else {
          setMsg((res && res.error) || "Could not update capital (close open option positions first).", "err");
        }
      })
      .catch(function () { setMsg("Network error updating capital.", "err"); });
  }

  function resetBook() {
    var btn = $("pt-reset-btn");
    if (!STATE.resetArmed) {
      STATE.resetArmed = true;
      btn.textContent = "Click again to confirm reset";
      setTimeout(function () {
        STATE.resetArmed = false;
        if (btn) btn.textContent = "Reset Book (₹10L)";
      }, 4500);
      return;
    }
    STATE.resetArmed = false;
    btn.textContent = "Reset Book (₹10L)";
    fetch("/api/paper/reset", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (res && res.ok) {
          setMsg("Paper book reset to ₹10,00,000.", "ok");
          loadPortfolio(true);
        } else {
          setMsg((res && res.error) || "Reset failed.", "err");
        }
      })
      .catch(function () { setMsg("Network error resetting book.", "err"); });
  }

  function downloadFile(name, content, mime) {
    var blob = new Blob([content], { type: mime });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url; a.download = name;
    document.body.appendChild(a); a.click();
    document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  function exportCsv() {
    if (!STATE.portfolio) return;
    var rows = STATE.portfolio.closed_trades || [];
    var header = ["opened_at", "closed_at", "sym", "instrument", "opt_type", "strike", "side", "qty", "lot_size", "entry", "exit", "realised_pnl", "reason"];
    var lines = [header.join(",")].concat(rows.map(function (t) {
      return header.map(function (k) {
        var v = t[k] == null ? "" : String(t[k]).replace(/"/g, '""');
        return '"' + v + '"';
      }).join(",");
    }));
    downloadFile("bharat-market-lab-paper-trades.csv", lines.join("\n"), "text/csv;charset=utf-8");
  }

  function exportJson() {
    if (!STATE.portfolio) return;
    downloadFile("bharat-market-lab-paper-book.json", JSON.stringify(STATE.portfolio, null, 2), "application/json");
  }

  /* ---- Bind UI events ---- */
  $("pt-tab-eq").addEventListener("click", function () { setMode("equity"); });
  $("pt-tab-opt").addEventListener("click", function () { setMode("option"); });
  $("pt-order-form").addEventListener("submit", submitOrder);
  function applyMaxCapital() {
    var pf = STATE.portfolio;
    var avail = pf ? Number(pf.available_capital != null ? pf.available_capital : pf.cash || 0) : 0;
    if (avail <= 0) { setMsg("No available paper capital left to deploy.", "err"); return; }
    if (STATE.mode === "option") {
      var prem = Number($("pt-opt-entry").value || 0) || selectedOptionLtp();
      var lot = STATE.lotSize || 1;
      if (prem <= 0) { setMsg("Fetch live option LTP or enter premium first.", "err"); return; }
      var maxLots = Math.floor(avail / (prem * lot));
      if (maxLots < 1) { setMsg("Available capital " + inr(avail) + " cannot fund 1 lot (" + inr(prem * lot) + ").", "err"); return; }
      $("pt-opt-lots").value = String(maxLots);
      updatePreview();
      setMsg("Sized to 100% available capital: " + maxLots + " lot" + (maxLots === 1 ? "" : "s") + " (" + inr(maxLots * prem * lot) + ").", "ok");
    } else {
      var px = Number($("pt-eq-entry").value || 0) || Number(STATE.eqQuote && STATE.eqQuote.ltp || 0);
      if (px <= 0) { setMsg("Fetch live LTP or enter price first.", "err"); return; }
      var maxQty = Math.floor(avail / px);
      if (maxQty < 1) { setMsg("Available capital " + inr(avail) + " cannot fund 1 share at " + inr(px) + ".", "err"); return; }
      $("pt-eq-qty").value = String(maxQty);
      updatePreview();
      setMsg("Sized to 100% available capital: " + maxQty + " shares (" + inr(maxQty * px) + ").", "ok");
    }
  }

  $("pt-max-cap").addEventListener("click", applyMaxCapital);
  $("pt-fetch-quote").addEventListener("click", function () {
    if (STATE.mode === "option") loadOptionChain();
    else fetchEquityQuote();
  });
  $("pt-refresh-now").addEventListener("click", function () {
    loadPortfolio(false);
    if (STATE.mode === "option") loadOptionChain();
    else fetchEquityQuote();
  });
  $("pt-und").addEventListener("change", loadOptionChain);
  $("pt-opt-type").addEventListener("change", function () { populateStrikes($("pt-opt-type").value); });
  $("pt-strike").addEventListener("change", updateOptionQuoteBanner);
  $("pt-sym").addEventListener("change", fetchEquityQuote);
  ["pt-eq-side", "pt-eq-qty", "pt-eq-entry", "pt-eq-sl", "pt-eq-target",
    "pt-opt-side", "pt-opt-lots", "pt-opt-entry", "pt-opt-sl", "pt-opt-target"]
    .forEach(function (id) {
      var el = $(id);
      if (el) el.addEventListener("input", updatePreview);
      if (el) el.addEventListener("change", updatePreview);
    });
  function paintLearning(ln) {
    var sumEl = $("ld-learn-summary");
    var parEl = $("ld-learn-params");
    var rulEl = $("ld-learn-rules");
    var body = $("ld-learn-body");
    if (!ln || !sumEl) return;
    var rev = Number(ln.total_reviewed || 0);
    var blocks = (ln.active_blocks || []).length;
    var avoided = (ln.recent_avoided || []).length;
    sumEl.innerHTML = "Self-learning engine: <strong>Active</strong> · <strong>" + esc(rev) +
      "</strong> trades reviewed · <strong>" + esc(blocks) + "</strong> active block" + (blocks === 1 ? "" : "s") +
      " · <strong>" + esc(avoided) + "</strong> mistake" + (avoided === 1 ? "" : "s") + " avoided";
    if (parEl && ln.adaptive) {
      var ad = ln.adaptive;
      parEl.innerHTML = "Entry window: <strong>" + esc(ad.entry_start_ist || "09:25") + "–" +
        esc(ad.entry_end_ist || "15:10") + " IST</strong> · SL buffer: <strong>" +
        esc(ad.stop_pct || 0.8) + "%</strong> · Chase cap: <strong>±" + esc(ad.max_chase_pct || 4.5) + "%</strong>";
    }
    if (rulEl) {
      var rules = ln.blocked_rules || [];
      rulEl.innerHTML = rules.length
        ? "<strong>Active Guardrails:</strong> " + rules.map(function (r) { return '<span class="opt-chip" style="margin:2px 4px 2px 0">' + esc(r) + "</span>"; }).join("")
        : "No mistake blocks triggered yet — every losing trade automatically adds a cooldown &amp; adaptive rule so mistakes are not repeated.";
    }
    var mbEl = $("ld-mistake-bars");
    if (mbEl) {
      var mp = ln.mistake_pnl || {};
      var mc = ln.mistake_counts || {};
      var keys = Object.keys(mp).sort(function (a, b) { return Number(mp[b] || 0) - Number(mp[a] || 0); });
      if (!keys.length) {
        mbEl.innerHTML = "";
      } else {
        var maxLoss = Math.max.apply(null, keys.map(function (k) { return Number(mp[k] || 0); })) || 1;
        mbEl.innerHTML = '<div style="margin-bottom:4px;font-weight:700;color:var(--ink)">Mistake Cost Attribution (₹ lost by pattern):</div>' +
          keys.map(function (k) {
            var amt = Number(mp[k] || 0);
            var cnt = Number(mc[k] || 0);
            var pct = Math.max(4, Math.round((amt / maxLoss) * 100));
            return '<div style="display:grid;grid-template-columns:170px 1fr 110px;gap:8px;align-items:center;margin:3px 0">' +
              '<span style="font:700 10.5px var(--mono);color:var(--muted)">' + esc(k) + ' (' + esc(cnt) + ')</span>' +
              '<div style="height:8px;background:var(--panel-2);border-radius:999px;overflow:hidden"><div style="width:' + pct + '%;height:100%;background:var(--red)"></div></div>' +
              '<span style="font:700 11px var(--mono);color:var(--red-text);text-align:right">-' + inr(amt) + '</span></div>';
          }).join("");
      }
    }
    if (body) {
      var lessons = ln.recent_lessons || [];
      body.innerHTML = lessons.length ? lessons.map(function (l) {
        var p = Number(l.pnl || 0);
        var mTag = l.mistake
          ? '<span class="hit-chip sl" style="margin-left:0">' + esc(l.mistake) + "</span>"
          : '<span class="hit-chip tp" style="margin-left:0">VALIDATED</span>';
        return "<tr><td>" + esc(l.at) + "</td><td><b>" + esc(l.sym) + "</b></td><td>" + esc(l.side) +
          "</td><td class='" + cls(p) + "'>" + (p >= 0 ? "+" : "") + inr(p) +
          "</td><td>" + mTag + "</td><td>" + esc(l.lesson) + "</td></tr>";
      }).join("") : '<tr><td colspan="6" style="color:var(--soft)">No closed trades reviewed yet — lessons appear automatically as trades close.</td></tr>';
    }
  }

  function paintDailyRule(dr) {
    var banner = $("pt-daily-banner");
    var title = $("pt-daily-title");
    var sub = $("pt-daily-sub");
    var streak = $("pt-daily-streak");
    var btn = $("pt-daily-btn");
    if (!banner || !dr) return;
    if (streak) streak.textContent = "Practice days: " + (dr.streak_days || 0) + " day" + (dr.streak_days === 1 ? "" : "s");
    if (dr.traded_today) {
      banner.className = "daily-banner done";
      if (title) title.textContent = "PAPER ENGINE ACTIVE · " + dr.trades_today + " simulated trade" + (dr.trades_today === 1 ? "" : "s") + " logged today (" + dr.date_ist + ")";
      if (sub) sub.textContent = "Daily paper practice logged. Simulated SL/Target checks (30s) and 15:18 IST intraday square-off are active — paper only, no broker orders.";
      if (btn) btn.textContent = "Run Another Paper Setup";
    } else if (!dr.is_trading_day) {
      banner.className = "daily-banner done";
      if (title) title.textContent = "MARKET HOLIDAY / WEEKEND · Paper auto-setup resumes next NSE session (09:25 IST)";
      if (sub) sub.textContent = "Today (" + dr.date_ist + ") is not an NSE trading day. Manual paper orders are still available.";
      if (btn) btn.textContent = "Run Paper Setup Now";
    } else {
      banner.className = "daily-banner pending";
      if (title) title.textContent = "PAPER ENGINE ARMED · 0 paper trades today (" + dr.date_ist + ")";
      if (sub) sub.textContent = "Optional paper auto-setup runs during " + (dr.auto_entry_window_ist || "09:25–15:10 IST") + " with simulated SL/Target checks (30s) & 15:18 IST square-off.";
      if (btn) btn.textContent = "Run Paper Setup Now";
    }
  }

  function runCompulsoryDailyTrade() {
    if (!STATE.online) { setMsg("Paper engine is offline.", "err"); return; }
    var btn = $("pt-daily-btn");
    if (btn) { btn.disabled = true; btn.textContent = "Running…"; }
    setMsg("Selecting #1 simulated setup for today's paper practice…", "");
    fetch("/api/paper/daily-trade", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ force: true }),
    })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (btn) btn.disabled = !STATE.online;
        if (res && res.ok) {
          var pos = res.order && res.order.position;
          setMsg(pos ? ("Simulated paper setup filled: " + pos.side + " " + pos.sym + " × " + pos.qty + " @ " + inr(pos.entry)) : "Daily paper setup completed.", "ok");
          loadPortfolio(true);
        } else {
          setMsg((res && res.error) || "No live setup available right now — enter a manual paper trade below.", "err");
          if (res && res.daily_rule) paintDailyRule(res.daily_rule);
        }
      })
      .catch(function () {
        if (btn) btn.disabled = !STATE.online;
        setMsg("Network error running paper setup.", "err");
      });
  }

  $("pt-daily-btn").addEventListener("click", runCompulsoryDailyTrade);
  $("pt-rebase-btn").addEventListener("click", rebaseCapital);
  $("pt-reset-btn").addEventListener("click", resetBook);
  $("pt-export-csv").addEventListener("click", exportCsv);
  $("pt-export-json").addEventListener("click", exportJson);

  /* ---- Auto-refresh loop (hidden-tab safe) ---- */
  STATE.refreshTimer = setInterval(function () {
    var chk = $("pt-autorefresh");
    if (document.hidden || !chk || !chk.checked) return;
    loadPortfolio(true);
  }, 5000);

  /* ---- Render Option Lab paper spreads saved in localStorage ---- */
  var SPREAD_KEY = "bml_paper_spreads_v1";
  function renderSavedSpreads() {
    var sb = $("ld-spreads-body");
    if (!sb) return;
    var items = [];
    try { items = JSON.parse(localStorage.getItem(SPREAD_KEY) || "[]") || []; } catch (e) { items = []; }
    if (!items.length) {
      sb.innerHTML = '<tr><td colspan="10" style="color:var(--soft)">No saved spreads yet. Build one in <a href="/option.html">Option Lab →</a></td></tr>';
      return;
    }
    sb.innerHTML = items.slice().reverse().map(function (s) {
      return "<tr><td>" + esc(s.savedAt) + "</td><td><b>" + esc(s.sym) + "</b></td><td>" + esc(s.strategy) +
        "</td><td>" + esc(s.expiry) + "</td><td>" + esc(s.legsText) + "</td><td>" + esc(s.netText) +
        "</td><td class='up'>" + esc(s.maxProfit) + "</td><td class='dn'>" + esc(s.maxLoss) +
        "</td><td>" + esc(s.breakevens) + "</td><td><button type='button' data-del-spread='" + esc(s.id) +
        "' style='border:1px solid var(--line);background:var(--panel-2);color:var(--muted);border-radius:5px;padding:2px 7px;cursor:pointer;font-size:11px'>Remove</button></td></tr>";
    }).join("");
    sb.querySelectorAll("[data-del-spread]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var id = btn.getAttribute("data-del-spread");
        try {
          var cur = JSON.parse(localStorage.getItem(SPREAD_KEY) || "[]") || [];
          localStorage.setItem(SPREAD_KEY, JSON.stringify(cur.filter(function (x) { return String(x.id) !== String(id); })));
        } catch (e) {}
        renderSavedSpreads();
      });
    });
  }

  function loadReadiness() {
    var el = $("ld-ready-badge");
    if (!el) return;
    fetch("/api/paper/readiness", { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d) { el.textContent = "Readiness: —"; el.className = "chip"; return; }
        var ok = Boolean(d.ok);
        var fnoN = d.checks && d.checks.fno_universe ? d.checks.fno_universe.count : 0;
        el.textContent = ok ? ("READY · " + fnoN + " F&O") : "DEGRADED";
        el.className = "chip " + (ok ? "online" : "offline");
        var parts = [];
        if (d.checks) {
          Object.keys(d.checks).forEach(function (k) {
            parts.push(k + ": " + (d.checks[k].ok ? "OK" : "FAIL"));
          });
        }
        el.title = "Pre-market readiness (" + (d.checked_at || "") + "): " + parts.join(", ");
      })
      .catch(function () { el.textContent = "Readiness: offline"; el.className = "chip offline"; });
  }

  /* ---- Boot ---- */
  loadSymbols();
  loadPortfolio(false);
  loadReadiness();
  fetchEquityQuote();
  renderSavedSpreads();
})();
