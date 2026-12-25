(function () {
  "use strict";
  var LOT_FALLBACK = {
    NIFTY: 75,
    BANKNIFTY: 35,
    FINNIFTY: 65,
    MIDCPNIFTY: 120,
    SENSEX: 20,
    BANKEX: 30,
  };

  var inr = function (n) {
    var num = Number(n || 0);
    return (num < 0 ? "-₹" : "₹") + Math.abs(num).toLocaleString("en-IN", { maximumFractionDigits: 2 });
  };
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
    return '<span class="eq-chip">IDX</span>';
  }
  function strikeOf(t) { return t.instrument === "option" ? esc(t.strike) : "—"; }
  function qtyOf(t) { return esc(t.qty) + (t.instrument === "option" ? " × " + esc(t.lot_size) : ""); }

  var STATE = {
    mode: "option",
    online: false,
    portfolio: null,
    optChain: null,
    spreadLegs: [],
    lotSize: 75,
    atmIdx: 0,
    resetArmed: false,
    refreshTimer: null,
    modPosId: null,
    setups: [],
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
      b.textContent = online ? "INDEX ENGINE ONLINE" : "OFFLINE SNAPSHOT";
      b.className = "chip " + (online ? "online" : "offline");
    }
    ["pt-submit", "pt-rebase-btn", "pt-reset-btn", "pt-daily-btn", "pt-analyze-btn", "pt-best-btn"].forEach(function (id) {
      var el = $(id);
      if (el) el.disabled = !online;
    });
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
    var out = "";
    var stage = Number(t.trail_stage || 0);
    if (stage >= 2) out += '<span class="trail-chip" title="Step-trailing SL locked +1R profit">LOCK +1R</span>';
    else if (stage === 1 || t.sl_trailed) out += '<span class="trail-chip" title="Step-trailing SL moved to breakeven">BE @ +1R</span>';
    var ltp = Number(t.ltp || 0);
    if (!ltp) return out;
    var sl = t.sl != null ? Number(t.sl) : null;
    var tg = t.target != null ? Number(t.target) : null;
    if (t.side === "BUY") {
      if (tg && ltp >= tg) out += '<span class="hit-chip tp">TARGET HIT</span>';
      else if (sl && ltp <= sl) out += '<span class="hit-chip sl">SL HIT</span>';
    } else {
      if (tg && ltp <= tg) out += '<span class="hit-chip tp">TARGET HIT</span>';
      else if (sl && ltp >= sl) out += '<span class="hit-chip sl">SL HIT</span>';
    }
    return out;
  }

  function paintGuardrail(rg) {
    var el = $("ld-guard-badge");
    if (!el || !rg) return;
    var dailyPnl = Number(rg.daily_pnl || 0);
    var cap = Number(rg.limit_rs || rg.max_daily_loss || 0);
    var limitPct = rg.max_daily_loss_pct != null ? rg.max_daily_loss_pct : 3;
    if (rg.tripped) {
      el.textContent = "GUARD TRIPPED (" + inr(dailyPnl) + ")";
      el.className = "chip offline";
    } else if (dailyPnl < 0 && cap > 0 && Math.abs(dailyPnl) >= cap * 0.6) {
      el.textContent = "Daily P&L: " + inr(dailyPnl) + " (Warn)";
      el.className = "chip warn";
    } else {
      el.textContent = "Daily P&L: " + (dailyPnl >= 0 ? "+" : "") + inr(dailyPnl);
      el.className = "chip online";
    }
    el.title = "Daily max-loss guardrail: -" + limitPct + "% (" + inr(-cap) + "). Auto-entries pause if tripped.";
  }

  function paintIndexAnalytics(ia) {
    var ib = $("ld-idx-body");
    var tb = $("ld-type-body");
    if (!ia) return;
    if (ib) {
      var idxRows = Array.isArray(ia.by_index) ? ia.by_index : [];
      ib.innerHTML = idxRows.length ? idxRows.map(function (r) {
        var p = Number(r.pnl || 0);
        return "<tr><td><b>" + esc(r.index) + "</b></td><td>" + esc(r.trades) + "</td><td>" + esc(r.wins) +
          "</td><td>" + esc(r.win_rate) + "%</td><td class='" + cls(p) + "'>" + (p >= 0 ? "+" : "") + inr(p) + "</td></tr>";
      }).join("") : '<tr><td colspan="5" style="color:var(--soft)">No closed index trades yet.</td></tr>';
    }
    if (tb) {
      var byType = ia.by_opt_type || {};
      var tKeys = Object.keys(byType).filter(function (k) { return (byType[k].trades || 0) > 0; });
      tb.innerHTML = tKeys.length ? tKeys.map(function (k) {
        var r = byType[k];
        var p = Number(r.pnl || 0);
        return "<tr><td><span class='opt-chip'>" + esc(k) + "</span></td><td>" + esc(r.trades) + "</td><td>" + esc(r.wins) +
          "</td><td>" + esc(r.win_rate) + "%</td><td class='" + cls(p) + "'>" + (p >= 0 ? "+" : "") + inr(p) + "</td></tr>";
      }).join("") : '<tr><td colspan="5" style="color:var(--soft)">No closed option trades yet.</td></tr>';
    }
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
    var utilPct = d.capital_utilization_pct != null ? Number(d.capital_utilization_pct) : (cap > 0 ? Math.round(deployed / cap * 1000) / 10 : 0);
    set("ld-util", utilPct.toFixed(1) + "%");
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
    paintGuardrail(d.risk_guardrail);
    paintDailyRule(d.daily_rule);
    paintLearning(d.learning);
    paintIndexAnalytics(d.index_analytics);

    var ob = $("ld-open-body");
    if (ob) {
      ob.innerHTML = open.length ? open.map(function (t) {
        var u = Number(t.unrealised_pnl || 0);
        var grpTag = t.strategy_group
          ? '<span class="grp-chip" title="Multi-leg spread group">' + esc(t.strategy_name || t.strategy_group) + "</span>"
          : "";
        var actions = '<span style="color:var(--soft)">Offline</span>';
        if (STATE.online) {
          actions = '<div class="pt-bar-grp" style="gap:4px">' +
            '<button type="button" class="pt-btn sm" data-mod-id="' + esc(t.id) + '">Modify</button>' +
            '<button type="button" class="pt-btn close-btn" data-close-id="' + esc(t.id) + '">Close @ LTP</button>' +
            (t.strategy_group ? '<button type="button" class="pt-btn close-btn" data-close-grp="' + esc(t.strategy_group) + '">Close Spread</button>' : "") +
            "</div>";
        }
        return "<tr><td><b>" + esc(t.underlying || t.sym) + "</b>" + hitBadge(t) + "</td><td>" + typeOf(t) +
          "</td><td>" + strikeOf(t) + "</td><td>" + esc(t.side) + "</td><td>" + qtyOf(t) +
          "</td><td>" + esc(t.entry) + "</td><td>" + esc(t.sl == null ? "—" : t.sl) +
          "</td><td>" + esc(t.target == null ? "—" : t.target) + "</td><td>" + esc(t.ltp) +
          "</td><td class='" + cls(u) + "'>" + (u >= 0 ? "+" : "") + inr(u) +
          "</td><td title='" + esc(t.reason) + "'>" + esc(txt(t.reason).slice(0, 48)) + grpTag +
          "</td><td>" + actions + "</td></tr>";
      }).join("") : '<tr><td colspan="12" style="color:var(--soft)">No open index positions. Place a single-leg or spread order above.</td></tr>';

      ob.querySelectorAll("[data-close-id]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          closePosition(btn.getAttribute("data-close-id"), btn);
        });
      });
      ob.querySelectorAll("[data-close-grp]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          closeSpreadGroup(btn.getAttribute("data-close-grp"), btn);
        });
      });
      ob.querySelectorAll("[data-mod-id]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          openModifyPanel(btn.getAttribute("data-mod-id"));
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
          setConnBadge(true, "Connected to Index-Only simulated paper engine (no stocks, no broker orders) · Last synced " + stamp);
        } else {
          setConnBadge(false);
          set("ld-source", "Live paper engine unreachable — showing deploy-time snapshot" +
            (x.at ? " (" + x.at + " IST)" : "") + ". Order entry is disabled until online.");
        }
        paint(x.d);
      })
      .catch(function () { if (!silent) offline(); });
  }

  /* ---- Live Index Context & Option Chain ---- */
  function activeIndex() {
    return STATE.mode === "spread"
      ? (($("sp-und") && $("sp-und").value) || "NIFTY")
      : (($("pt-und") && $("pt-und").value) || "NIFTY");
  }

  function paintIndexContext(oc, und) {
    if (!oc) {
      ["ctx-spot", "ctx-chg", "ctx-pcr", "ctx-mp", "ctx-sup", "ctx-res", "ctx-atm", "ctx-exp"].forEach(function (id) {
        set(id, "—");
      });
      return;
    }
    var spot = Number(oc.spot || 0);
    var chg = oc.chg_pct != null ? Number(oc.chg_pct) : (oc.pct != null ? Number(oc.pct) : null);
    var pcr = oc.pcr_oi != null ? Number(oc.pcr_oi) : (oc.pcr != null ? Number(oc.pcr) : null);
    var atm = oc.atm || (oc.chain && oc.chain[STATE.atmIdx] ? oc.chain[STATE.atmIdx].strike : null);
    set("ctx-spot", spot > 0 ? spot.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : "—");
    var chgEl = $("ctx-chg");
    if (chgEl) {
      chgEl.textContent = chg != null ? ((chg >= 0 ? "+" : "") + chg.toFixed(2) + "%") : "—";
      chgEl.className = "iv " + (chg != null ? cls(chg) : "");
    }
    var pcrEl = $("ctx-pcr");
    if (pcrEl) {
      pcrEl.textContent = pcr != null ? pcr.toFixed(2) : "—";
      pcrEl.className = "iv " + (pcr != null ? (pcr >= 1.05 ? "up" : (pcr <= 0.85 ? "dn" : "")) : "");
    }
    set("ctx-mp", oc.max_pain ? String(oc.max_pain) : "—");
    set("ctx-sup", oc.support ? String(oc.support) : "—");
    set("ctx-res", oc.resistance ? String(oc.resistance) : "—");
    set("ctx-atm", (atm ? String(atm) : "—") + " / " + STATE.lotSize);
    set("ctx-exp", oc.expiry || "—");
  }

  function loadOptionChain(targetUnd) {
    var und = targetUnd || activeIndex();
    if ($("pt-und") && $("pt-und").value !== und) $("pt-und").value = und;
    if ($("sp-und") && $("sp-und").value !== und) $("sp-und").value = und;
    var optType = ($("pt-opt-type") && $("pt-opt-type").value) || "CE";
    var sel = $("pt-strike");
    var qEl = $("pt-live-quote");
    if (qEl) qEl.innerHTML = "Loading live option chain for <strong>" + esc(und) + "</strong>…";
    return fetch("/api/optionchain?sym=" + encodeURIComponent(und), { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (oc) {
        if (!oc || oc.error || !oc.chain || !oc.chain.length) {
          STATE.optChain = null;
          STATE.lotSize = LOT_FALLBACK[und] || 75;
          paintIndexContext(null, und);
          if (sel) sel.innerHTML = '<option value="">Chain unavailable</option>';
          if (qEl) qEl.innerHTML = "Live option chain unavailable for <strong>" + esc(und) + "</strong>.";
          renderSpreadBuilder();
          updatePreview();
          return null;
        }
        STATE.optChain = oc;
        STATE.lotSize = Number(oc.lot_size || LOT_FALLBACK[und] || 75);
        var spot = Number(oc.spot || 0);
        var bestIdx = 0, bestDiff = Infinity;
        oc.chain.forEach(function (row, idx) {
          var diff = Math.abs(Number(row.strike || 0) - spot);
          if (diff < bestDiff) { bestDiff = diff; bestIdx = idx; }
        });
        STATE.atmIdx = bestIdx;
        paintIndexContext(oc, und);
        populateStrikes(optType);
        renderSpreadBuilder();
        return oc;
      })
      .catch(function () {
        STATE.optChain = null;
        paintIndexContext(null, und);
        if (sel) sel.innerHTML = '<option value="">Chain unavailable</option>';
        if (qEl) qEl.innerHTML = "Failed to load option chain.";
        renderSpreadBuilder();
        updatePreview();
        return null;
      });
  }

  function populateStrikes(optType, forcedStrike) {
    var oc = STATE.optChain;
    var sel = $("pt-strike");
    if (!oc || !sel) return;
    var key = optType === "PE" ? "pe_ltp" : "ce_ltp";
    var prevStrike = forcedStrike ? String(forcedStrike) : sel.value;
    var atmStrike = oc.chain[STATE.atmIdx] ? String(oc.chain[STATE.atmIdx].strike) : "";
    sel.innerHTML = oc.chain.map(function (row, idx) {
      var st = Number(row.strike || 0);
      var ltp = row[key];
      var tag = idx === STATE.atmIdx ? " [ATM]" : "";
      var ltpLabel = ltp != null ? "₹" + Number(ltp).toFixed(2) : "—";
      return '<option value="' + esc(st) + '" data-ltp="' + esc(ltp == null ? "" : ltp) + '">' +
        esc(st) + " " + esc(optType) + tag + " · " + esc(ltpLabel) + "</option>";
    }).join("");
    if (prevStrike && Array.prototype.some.call(sel.options, function (o) { return o.value === prevStrike; })) {
      sel.value = prevStrike;
    } else if (atmStrike) {
      sel.value = atmStrike;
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
    var und = activeIndex();
    if (STATE.mode === "spread") {
      qEl.innerHTML = "<strong>" + esc(und) + "</strong> Spot <strong>" + inr(oc.spot) +
        "</strong> · Exp " + esc(oc.expiry || "—") + " · Lot <strong>" + esc(STATE.lotSize) +
        "</strong> · Atomic Multi-Leg Spread";
      updatePreview();
      return;
    }
    var optType = ($("pt-opt-type") && $("pt-opt-type").value) || "CE";
    var strike = ($("pt-strike") && $("pt-strike").value) || "";
    var ltp = selectedOptionLtp();
    qEl.innerHTML = "<strong>" + esc(und) + "</strong> Spot <strong>" + inr(oc.spot) +
      "</strong> · Exp " + esc(oc.expiry || "—") + " · Lot <strong>" + esc(STATE.lotSize) +
      "</strong> · " + esc(strike) + " " + esc(optType) + " LTP: <strong>" +
      (ltp > 0 ? inr(ltp) : "—") + "</strong>";
    autoSizeFullCapitalSilent();
    updatePreview();
  }

  /* ---- Quick Strike Offset, SL/Tgt Presets & Risk Auto-Sizer ---- */
  function applyStrikeOffset(offset) {
    var oc = STATE.optChain;
    var sel = $("pt-strike");
    if (!oc || !oc.chain || !oc.chain.length || !sel) return;
    var optType = ($("pt-opt-type") && $("pt-opt-type").value) || "CE";
    // For CE: +offset = higher strike (OTM), -offset = lower strike (ITM).
    // For PE: +offset = lower strike (OTM), -offset = higher strike (ITM).
    var dir = optType === "PE" ? -offset : offset;
    var idx = Math.max(0, Math.min(oc.chain.length - 1, STATE.atmIdx + dir));
    sel.value = String(oc.chain[idx].strike);
    $("pt-strike-pills").querySelectorAll(".pt-pill").forEach(function (b) {
      b.classList.toggle("active", Number(b.getAttribute("data-offset")) === offset);
    });
    updateOptionQuoteBanner();
  }

  function applySlTargetPreset(slPct, tgtPct) {
    var ltp = Number($("pt-opt-entry").value || 0) || selectedOptionLtp();
    if (ltp <= 0) { setMsg("Load live chain or enter premium before applying SL/Target %.", "err"); return; }
    var side = ($("pt-opt-side") && $("pt-opt-side").value) || "BUY";
    var sl, tgt;
    if (side === "BUY") {
      sl = Math.max(0.05, +(ltp * (1 - slPct / 100)).toFixed(2));
      tgt = +(ltp * (1 + tgtPct / 100)).toFixed(2);
    } else {
      sl = +(ltp * (1 + slPct / 100)).toFixed(2);
      tgt = Math.max(0.05, +(ltp * (1 - tgtPct / 100)).toFixed(2));
    }
    $("pt-opt-sl").value = String(sl);
    $("pt-opt-target").value = String(tgt);
    updatePreview();
    setMsg("Applied " + side + " preset: SL " + inr(sl) + " (-" + slPct + "%) · Target " + inr(tgt) + " (+" + tgtPct + "%).", "ok");
  }

  function applyRiskSizing(riskPct) {
    var pf = STATE.portfolio;
    var eq = pf ? Number(pf.equity || pf.initial_capital || 1000000) : 1000000;
    var avail = pf ? Number(pf.available_capital != null ? pf.available_capital : pf.cash || eq) : eq;
    var entry = Number($("pt-opt-entry").value || 0) || selectedOptionLtp();
    var sl = Number($("pt-opt-sl").value || 0);
    var lot = STATE.lotSize || 1;
    if (entry <= 0) { setMsg("Fetch live option LTP or enter premium first.", "err"); return; }
    if (sl <= 0 || Math.abs(entry - sl) < 0.05) {
      setMsg("Set a Stop-Loss (or click an SL/Tgt preset) to auto-size by risk %.", "err");
      return;
    }
    var riskBudget = eq * (riskPct / 100);
    var riskPerLot = Math.abs(entry - sl) * lot;
    var lotsByRisk = Math.max(1, Math.floor(riskBudget / riskPerLot));
    var maxAffordable = Math.max(1, Math.floor(avail / (entry * lot)));
    var lots = Math.min(lotsByRisk, maxAffordable);
    $("pt-opt-lots").value = String(lots);
    updatePreview();
    setMsg("Auto-sized for " + riskPct + "% equity risk (" + inr(riskBudget) + "): " + lots + " lot" + (lots === 1 ? "" : "s") + ".", "ok");
  }

  function autoSizeFullCapitalSilent() {
    var chk = $("pt-full-cap");
    if (!chk || !chk.checked || STATE.mode !== "option") return;
    var pf = STATE.portfolio;
    var avail = pf ? Number(pf.available_capital != null ? pf.available_capital : pf.cash || 0) : 0;
    var prem = Number($("pt-opt-entry").value || 0) || selectedOptionLtp();
    var lot = STATE.lotSize || 1;
    if (avail > 0 && prem > 0 && lot > 0) {
      var maxLots = Math.floor(avail / (prem * lot));
      if (maxLots >= 1) $("pt-opt-lots").value = String(maxLots);
    }
  }

  function applyMaxCapital() {
    var pf = STATE.portfolio;
    var avail = pf ? Number(pf.available_capital != null ? pf.available_capital : pf.cash || 0) : 0;
    if (avail <= 0) { setMsg("No available paper capital left to deploy.", "err"); return; }
    var prem = Number($("pt-opt-entry").value || 0) || selectedOptionLtp();
    var lot = STATE.lotSize || 1;
    if (prem <= 0) { setMsg("Fetch live option LTP or enter premium first.", "err"); return; }
    var maxLots = Math.floor(avail / (prem * lot));
    if (maxLots < 1) { setMsg("Available capital " + inr(avail) + " cannot fund 1 lot (" + inr(prem * lot) + ").", "err"); return; }
    $("pt-opt-lots").value = String(maxLots);
    updatePreview();
    setMsg("Sized to 100% available capital: " + maxLots + " lot" + (maxLots === 1 ? "" : "s") + " (" + inr(maxLots * prem * lot) + ").", "ok");
  }

  function paintAnalysisGate(an) {
    var vEl = $("an-verdict");
    var sEl = $("an-score");
    var rEl = $("an-rec");
    var gEl = $("an-checks");
    if (!an || !gEl) return;
    var verdict = String(an.verdict || "PENDING").toUpperCase();
    if (vEl) {
      vEl.textContent = verdict;
      vEl.className = "chip " + (verdict === "APPROVED" ? "online" : (verdict === "BLOCKED" ? "offline" : "warn"));
    }
    if (sEl) sEl.textContent = "Confidence: " + (an.confidence_score != null ? an.confidence_score + "/100" : "—");
    if (rEl) {
      var ro = an.recommended_order || {};
      if (verdict === "BLOCKED" && an.blocking_reasons && an.blocking_reasons.length) {
        rEl.textContent = "Blocked: " + an.blocking_reasons[0];
      } else if (ro.qty && ro.entry) {
        rEl.textContent = (ro.sym || an.contract || "") + " · " + ro.qty + " lot(s) (" + (ro.capital_utilization_pct || 0) + "% cap) · SL " + inr(ro.sl) + " (-" + (ro.option_sl_pct || 25) + "%) · Tgt " + inr(ro.target);
      } else {
        rEl.textContent = "Analyzed " + (an.contract || an.underlying || "") + " at " + (an.analyzed_at || "");
      }
    }
    var checks = Array.isArray(an.checks) ? an.checks : [];
    gEl.innerHTML = checks.length ? checks.map(function (c) {
      var st = String(c.status || "WARN").toUpperCase();
      var tagCls = st === "PASS" ? "pass" : (st === "BLOCK" ? "block" : "warn");
      return '<div class="an-item"><div class="an-top"><span>' + esc(c.name) + '</span><span class="an-tag ' + tagCls + '">' + esc(st) + '</span></div><div class="an-det">' + esc(c.detail) + '</div></div>';
    }).join("") : '<div class="an-item"><div class="an-top"><span>No checks returned</span><span class="an-tag warn">WARN</span></div><div class="an-det">Check backend connectivity.</div></div>';
  }

  function runPreTradeAnalysis() {
    var und = activeIndex();
    var optType = ($("pt-opt-type") && $("pt-opt-type").value) || "CE";
    var strike = ($("pt-strike") && $("pt-strike").value) || "";
    var side = ($("pt-opt-side") && $("pt-opt-side").value) || "BUY";
    var fullCap = $("pt-full-cap") && $("pt-full-cap").checked ? "1" : "0";
    setMsg("Running 8-factor pre-trade analysis for " + und + " " + strike + " " + optType + "…", "");
    var url = "/api/paper/analyze?sym=" + encodeURIComponent(und) + "&opt_type=" + encodeURIComponent(optType) +
      (strike ? "&strike=" + encodeURIComponent(strike) : "") + "&side=" + encodeURIComponent(side) + "&full_capital=" + fullCap;
    return fetch(url, { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (an) {
        paintAnalysisGate(an);
        var ro = an && an.recommended_order;
        if (ro && ro.qty && $("pt-full-cap") && $("pt-full-cap").checked) {
          $("pt-opt-lots").value = String(ro.qty);
          if (ro.sl && !$("pt-opt-sl").value) $("pt-opt-sl").value = String(ro.sl);
          if (ro.target && !$("pt-opt-target").value) $("pt-opt-target").value = String(ro.target);
          updatePreview();
        }
        setMsg("8-Factor Analysis: " + (an.verdict || "DONE") + " (" + (an.confidence_score || 0) + "/100).", an.verdict === "BLOCKED" ? "err" : "ok");
        return an;
      })
      .catch(function () { setMsg("Could not reach /api/paper/analyze.", "err"); return null; });
  }

  function analyzeAllAndTakeBest() {
    if (!STATE.online) { setMsg("Paper engine is offline.", "err"); return; }
    var btn = $("pt-best-btn");
    if (btn) { btn.disabled = true; btn.textContent = "Analyzing all 6 indices…"; }
    setMsg("Scanning all 6 indices, enforcing self-learning guardrails & sizing 100% capital…", "");
    fetch("/api/agent/execute", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ full_capital: true }),
    })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (btn) { btn.disabled = !STATE.online; btn.textContent = "Analyze All & Take Best Trade (100% Cap)"; }
        if (res && res.analysis) paintAnalysisGate(res.analysis);
        if (res && res.order && res.order.ok && res.order.position) {
          var p = res.order.position;
          setMsg("Executed #1 Best Index Option (100% Cap): " + p.side + " " + p.sym + " × " + p.qty + " @ " + inr(p.entry) + " (SL " + inr(p.sl) + ", Tgt " + inr(p.target) + ")", "ok");
          loadPortfolio(true);
        } else {
          setMsg((res && res.error) || "No approved Index Option setup passed all 8 checks & learning guardrails.", "err");
        }
      })
      .catch(function () {
        if (btn) { btn.disabled = !STATE.online; btn.textContent = "Analyze All & Take Best Trade (100% Cap)"; }
        setMsg("Network error running best-trade analysis.", "err");
      });
  }

  /* ---- Multi-Leg Index Spread Builder ---- */
  function legAt(chain, idx, optType, side, lots, und) {
    var clamped = Math.max(0, Math.min(chain.length - 1, idx));
    var row = chain[clamped];
    var ltp = Number(row[optType === "PE" ? "pe_ltp" : "ce_ltp"] || 0);
    return {
      underlying: und,
      strike: Number(row.strike),
      opt_type: optType,
      side: side,
      qty: lots,
      entry: ltp > 0 ? ltp : null,
      ltp: ltp,
      lot_size: STATE.lotSize,
    };
  }

  function renderSpreadBuilder() {
    var tbody = $("sp-legs-body");
    if (!tbody) return;
    var oc = STATE.optChain;
    var und = ($("sp-und") && $("sp-und").value) || "NIFTY";
    var tpl = ($("sp-template") && $("sp-template").value) || "BULL_CALL_SPREAD";
    var width = parseInt(($("sp-width") && $("sp-width").value) || "2", 10) || 2;
    var lots = Math.max(1, parseInt(($("sp-lots") && $("sp-lots").value) || "1", 10) || 1);
    if (!oc || !oc.chain || oc.chain.length < 3) {
      STATE.spreadLegs = [];
      tbody.innerHTML = '<tr><td colspan="6" style="color:var(--soft)">Live option chain unavailable for ' + esc(und) + '.</td></tr>';
      ["sp-net", "sp-maxp", "sp-maxl", "sp-be"].forEach(function (id) { set(id, "—"); });
      return;
    }
    var chain = oc.chain;
    var atm = STATE.atmIdx;
    var legs = [];
    if (tpl === "BULL_CALL_SPREAD") {
      legs = [
        legAt(chain, atm, "CE", "BUY", lots, und),
        legAt(chain, atm + width, "CE", "SHORT", lots, und),
      ];
    } else if (tpl === "BEAR_PUT_SPREAD") {
      legs = [
        legAt(chain, atm, "PE", "BUY", lots, und),
        legAt(chain, atm - width, "PE", "SHORT", lots, und),
      ];
    } else if (tpl === "LONG_STRADDLE") {
      legs = [
        legAt(chain, atm, "CE", "BUY", lots, und),
        legAt(chain, atm, "PE", "BUY", lots, und),
      ];
    } else if (tpl === "SHORT_STRADDLE") {
      legs = [
        legAt(chain, atm, "CE", "SHORT", lots, und),
        legAt(chain, atm, "PE", "SHORT", lots, und),
      ];
    } else if (tpl === "IRON_CONDOR") {
      legs = [
        legAt(chain, atm + width, "CE", "SHORT", lots, und),
        legAt(chain, atm + width * 2, "CE", "BUY", lots, und),
        legAt(chain, atm - width, "PE", "SHORT", lots, und),
        legAt(chain, atm - width * 2, "PE", "BUY", lots, und),
      ];
    }
    STATE.spreadLegs = legs;

    tbody.innerHTML = legs.map(function (lg, i) {
      var notional = lg.ltp * lg.qty * lg.lot_size;
      return "<tr><td>#" + (i + 1) + "</td><td><b>" + esc(lg.underlying + " " + lg.strike + " " + lg.opt_type) +
        "</b></td><td class='" + (lg.side === "BUY" ? "up" : "dn") + "'>" + esc(lg.side) +
        "</td><td>" + esc(lg.qty) + " × " + esc(lg.lot_size) + "</td><td>" +
        (lg.ltp > 0 ? inr(lg.ltp) : "—") + "</td><td>" + (notional > 0 ? inr(notional) : "—") + "</td></tr>";
    }).join("");

    // Payoff summary
    var mult = lots * STATE.lotSize;
    var netPts = legs.reduce(function (s, lg) { return s + (lg.side === "BUY" ? lg.ltp : -lg.ltp); }, 0);
    var netRs = netPts * mult;
    set("sp-net", (netRs >= 0 ? "Debit " : "Credit ") + inr(Math.abs(netRs)) + " (" + Math.abs(netPts).toFixed(1) + " pts)");

    if (tpl === "BULL_CALL_SPREAD" || tpl === "BEAR_PUT_SPREAD") {
      var spreadW = Math.abs(legs[1].strike - legs[0].strike);
      var maxLoss = Math.max(0, netPts) * mult;
      var maxProf = Math.max(0, spreadW - netPts) * mult;
      var be = tpl === "BULL_CALL_SPREAD" ? (legs[0].strike + netPts) : (legs[0].strike - netPts);
      set("sp-maxp", inr(maxProf));
      set("sp-maxl", inr(-maxLoss));
      set("sp-be", be.toFixed(1));
    } else if (tpl === "LONG_STRADDLE") {
      set("sp-maxp", "Unlimited");
      set("sp-maxl", inr(-Math.abs(netRs)));
      set("sp-be", (legs[0].strike - netPts).toFixed(0) + " / " + (legs[0].strike + netPts).toFixed(0));
    } else if (tpl === "SHORT_STRADDLE") {
      var credit = Math.abs(netPts);
      set("sp-maxp", inr(credit * mult));
      set("sp-maxl", "Unlimited (use SL)");
      set("sp-be", (legs[0].strike - credit).toFixed(0) + " / " + (legs[0].strike + credit).toFixed(0));
    } else if (tpl === "IRON_CONDOR") {
      var creditIc = Math.max(0, -netPts);
      var wingW = Math.max(Math.abs(legs[1].strike - legs[0].strike), Math.abs(legs[2].strike - legs[3].strike));
      set("sp-maxp", inr(creditIc * mult));
      set("sp-maxl", inr(-Math.max(0, wingW - creditIc) * mult));
      set("sp-be", (legs[2].strike - creditIc).toFixed(0) + " / " + (legs[0].strike + creditIc).toFixed(0));
    }
    updatePreview();
  }

  function updateSubmitButton() {
    var btn = $("pt-submit");
    if (!btn) return;
    if (STATE.mode === "spread") {
      var tpl = ($("sp-template") && $("sp-template").value || "SPREAD").replace(/_/g, " ");
      btn.textContent = "Execute " + tpl + " (" + STATE.spreadLegs.length + " Legs)";
      btn.className = "pt-btn primary";
      return;
    }
    var side = $("pt-opt-side") ? $("pt-opt-side").value : "BUY";
    btn.textContent = "Place Index Paper " + side;
    btn.className = "pt-btn " + (side === "SHORT" ? "short" : "primary");
  }

  function updatePreview() {
    var prevEl = $("pt-preview");
    if (!prevEl) return;
    updateSubmitButton();
    if (STATE.mode === "spread") {
      var totalNotional = STATE.spreadLegs.reduce(function (s, lg) { return s + lg.ltp * lg.qty * lg.lot_size; }, 0);
      prevEl.innerHTML = "Legs: <strong>" + STATE.spreadLegs.length +
        "</strong> · Gross Notional: <strong>" + (totalNotional > 0 ? inr(totalNotional) : "—") +
        "</strong> · Atomic Fill: <strong>All-or-Nothing</strong>";
      return;
    }
    var lots = Math.max(0, Number($("pt-opt-lots").value || 0));
    var mult = STATE.lotSize || 1;
    var entry = Number($("pt-opt-entry").value || 0) || selectedOptionLtp();
    var sl = Number($("pt-opt-sl").value || 0);
    var target = Number($("pt-opt-target").value || 0);
    var notional = entry > 0 && lots > 0 ? entry * lots * mult : 0;
    var risk = entry > 0 && sl > 0 && lots > 0 ? Math.abs(entry - sl) * lots * mult : 0;
    var reward = entry > 0 && target > 0 && lots > 0 ? Math.abs(target - entry) * lots * mult : 0;
    var rr = risk > 0 && reward > 0 ? "1:" + (reward / risk).toFixed(2) : "—";
    prevEl.innerHTML = "Notional: <strong>" + (notional > 0 ? inr(notional) : "—") +
      "</strong> · Risk: <strong>" + (risk > 0 ? inr(risk) : "—") +
      "</strong> · R:R: <strong>" + esc(rr) + "</strong>";
  }

  function setMode(mode) {
    STATE.mode = mode;
    var isSpread = mode === "spread";
    $("pt-opt-panel").classList.toggle("is-hidden", isSpread);
    $("pt-spread-panel").classList.toggle("is-hidden", !isSpread);
    $("pt-tab-opt").classList.toggle("active", !isSpread);
    $("pt-tab-spread").classList.toggle("active", isSpread);
    $("pt-tab-opt").setAttribute("aria-selected", String(!isSpread));
    $("pt-tab-spread").setAttribute("aria-selected", String(isSpread));
    if (isSpread) renderSpreadBuilder();
    updateOptionQuoteBanner();
    updatePreview();
  }

  /* ---- Live Index Setup Scanner ---- */
  function loadIndexSetups() {
    var sb = $("sc-body");
    var sum = $("sc-summary");
    if (!sb) return;
    if (sum) sum.textContent = "Scanning live index option chains…";
    fetch("/api/paper/index-setups", { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        var rows = (d && d.setups) || [];
        STATE.setups = rows;
        if (sum) {
          sum.textContent = rows.length
            ? ("Found " + rows.length + " live index option setup" + (rows.length === 1 ? "" : "s") + " across supported indices.")
            : "No live index option setups available right now (option chain may be closed or offline).";
        }
        if (!rows.length) {
          sb.innerHTML = '<tr><td colspan="10" style="color:var(--soft)">No live index option setups right now.</td></tr>';
          return;
        }
        sb.innerHTML = rows.map(function (s, idx) {
          var und = s.underlying || "NIFTY";
          var strike = s.strike || "";
          var optType = s.opt_type || "CE";
          var entry = Number(s.entry || s.ltp || 0);
          var sl = Number(s.sl || 0);
          var tgt = Number(s.target || 0);
          var risk = Math.abs(entry - sl);
          var rr = risk > 0 && tgt > 0 ? "1:" + (Math.abs(tgt - entry) / risk).toFixed(1) : "—";
          return "<tr><td><b>" + esc(und) + "</b></td><td><span class='opt-chip'>" + esc(strike + " " + optType) +
            "</span></td><td class='" + (s.side === "BUY" ? "up" : "dn") + "'>" + esc(s.side || "BUY") +
            "</td><td>" + inr(entry) + "</td><td>" + (sl ? inr(sl) : "—") + "</td><td>" + (tgt ? inr(tgt) : "—") +
            "</td><td>" + esc(rr) + "</td><td><b>" + esc(s.score != null ? s.score : "—") +
            "</b></td><td title='" + esc(s.reason || s.rationale || "") + "'>" + esc(txt(s.reason || s.rationale || "Live chain setup").slice(0, 56)) +
            "</td><td><div class='pt-bar-grp' style='gap:4px'>" +
            "<button type='button' class='pt-btn sm' data-load-setup='" + idx + "'>Load</button>" +
            "<button type='button' class='pt-btn sm primary' data-fill-setup='" + idx + "'>Quick Fill</button>" +
            "</div></td></tr>";
        }).join("");

        sb.querySelectorAll("[data-load-setup]").forEach(function (btn) {
          btn.addEventListener("click", function () {
            var s = STATE.setups[Number(btn.getAttribute("data-load-setup"))];
            if (!s) return;
            setMode("option");
            $("pt-opt-type").value = s.opt_type || "CE";
            $("pt-opt-side").value = s.side || "BUY";
            $("pt-opt-lots").value = String(s.qty || 1);
            $("pt-opt-entry").value = s.entry ? String(s.entry) : "";
            $("pt-opt-sl").value = s.sl ? String(s.sl) : "";
            $("pt-opt-target").value = s.target ? String(s.target) : "";
            $("pt-reason").value = s.reason || s.rationale || "Index Setup Scanner";
            loadOptionChain(s.underlying || "NIFTY").then(function () {
              if (s.strike) populateStrikes(s.opt_type || "CE", s.strike);
              updatePreview();
              setMsg("Loaded " + (s.underlying || "NIFTY") + " " + s.strike + " " + s.opt_type + " into ticket.", "ok");
              $("pt-order-form").scrollIntoView({ behavior: "smooth", block: "center" });
            });
          });
        });

        sb.querySelectorAll("[data-fill-setup]").forEach(function (btn) {
          btn.addEventListener("click", function () {
            var s = STATE.setups[Number(btn.getAttribute("data-fill-setup"))];
            if (!s || !STATE.online) return;
            btn.disabled = true;
            btn.textContent = "Filling…";
            fetch("/api/paper/order", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                instrument: "option",
                underlying: s.underlying,
                strike: Number(s.strike),
                opt_type: s.opt_type,
                sym: s.underlying + " " + s.strike + " " + s.opt_type,
                side: s.side || "BUY",
                qty: Number(s.qty || 1),
                entry: s.entry ? Number(s.entry) : null,
                sl: s.sl ? Number(s.sl) : null,
                target: s.target ? Number(s.target) : null,
                lot_size: s.lot_size || LOT_FALLBACK[s.underlying] || 75,
                reason: "Scanner Quick Fill: " + (s.reason || s.rationale || ""),
              }),
            })
              .then(function (r) { return r.json(); })
              .then(function (res) {
                btn.disabled = false;
                btn.textContent = "Quick Fill";
                if (res && res.ok && res.position) {
                  setMsg("Filled " + res.position.side + " " + res.position.sym + " × " + res.position.qty + " @ " + inr(res.position.entry), "ok");
                  loadPortfolio(true);
                } else {
                  setMsg((res && res.error) || "Quick fill rejected.", "err");
                }
              })
              .catch(function () {
                btn.disabled = false;
                btn.textContent = "Quick Fill";
                setMsg("Network error on Quick Fill.", "err");
              });
          });
        });
      })
      .catch(function () {
        if (sum) sum.textContent = "Setup scanner unreachable.";
        sb.innerHTML = '<tr><td colspan="10" style="color:var(--soft)">Index setup scanner unreachable.</td></tr>';
      });
  }

  /* ---- Order Submission (Single-Leg & Atomic Multi-Leg Spread) ---- */
  function submitOrder(e) {
    e.preventDefault();
    if (!STATE.online) { setMsg("Paper engine is offline.", "err"); return; }
    var reason = ($("pt-reason").value || "").trim() || "Index Paper Desk";
    var btn = $("pt-submit");

    if (STATE.mode === "spread") {
      if (!STATE.spreadLegs.length) { setMsg("Load live option chain before executing a spread.", "err"); return; }
      var tpl = ($("sp-template") && $("sp-template").value) || "INDEX_SPREAD";
      if (btn) btn.disabled = true;
      setMsg("Executing atomic " + tpl.replace(/_/g, " ") + "…", "");
      fetch("/api/paper/strategy-order", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          underlying: ($("sp-und") && $("sp-und").value) || "NIFTY",
          strategy_name: tpl,
          reason: reason,
          legs: STATE.spreadLegs.map(function (lg) {
            return {
              underlying: lg.underlying,
              strike: lg.strike,
              opt_type: lg.opt_type,
              side: lg.side,
              qty: lg.qty,
              entry: lg.entry,
              lot_size: lg.lot_size,
            };
          }),
        }),
      })
        .then(function (r) { return r.json(); })
        .then(function (res) {
          if (btn) btn.disabled = !STATE.online;
          if (res && res.ok) {
            setMsg("Executed " + tpl.replace(/_/g, " ") + " (" + (res.positions ? res.positions.length : STATE.spreadLegs.length) + " legs filled atomically).", "ok");
            $("pt-reason").value = "";
            loadPortfolio(true);
          } else {
            setMsg((res && res.error) || "Spread order rejected.", "err");
          }
        })
        .catch(function () {
          if (btn) btn.disabled = !STATE.online;
          setMsg("Network error executing spread.", "err");
        });
      return;
    }

    var und = $("pt-und").value;
    var optType = $("pt-opt-type").value;
    var strike = Number($("pt-strike").value || 0);
    var lots = parseInt($("pt-opt-lots").value, 10) || 1;
    var oEntry = $("pt-opt-entry").value ? Number($("pt-opt-entry").value) : null;
    var oSl = $("pt-opt-sl").value ? Number($("pt-opt-sl").value) : null;
    var oTgt = $("pt-opt-target").value ? Number($("pt-opt-target").value) : null;
    if (!strike) { setMsg("Select an index option strike first.", "err"); return; }
    var payload = {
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

    if (btn) btn.disabled = true;
    setMsg("Placing index paper order…", "");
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

  /* ---- Modify SL/Target, Close Leg, Close Spread ---- */
  function openModifyPanel(id) {
    if (!STATE.portfolio) return;
    var pos = (STATE.portfolio.positions || []).find(function (p) { return String(p.id) === String(id); });
    if (!pos) return;
    STATE.modPosId = pos.id;
    set("mod-title", pos.side + " " + pos.sym + " (LTP " + inr(pos.ltp) + ")");
    $("mod-sl").value = pos.sl != null ? String(pos.sl) : "";
    $("mod-tgt").value = pos.target != null ? String(pos.target) : "";
    $("mod-panel").classList.remove("is-hidden");
    $("mod-panel").scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function saveModifyPanel() {
    if (!STATE.modPosId || !STATE.online) return;
    var sl = $("mod-sl").value ? Number($("mod-sl").value) : null;
    var tgt = $("mod-tgt").value ? Number($("mod-tgt").value) : null;
    fetch("/api/paper/modify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: STATE.modPosId, sl: sl, target: tgt }),
    })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (res && res.ok) {
          $("mod-panel").classList.add("is-hidden");
          STATE.modPosId = null;
          setMsg("Updated SL / Target for position.", "ok");
          loadPortfolio(true);
        } else {
          setMsg((res && res.error) || "Failed to update SL / Target.", "err");
        }
      })
      .catch(function () { setMsg("Network error updating SL / Target.", "err"); });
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

  function closeSpreadGroup(groupId, btn) {
    if (!groupId || !STATE.online) return;
    if (btn) { btn.disabled = true; btn.textContent = "Closing…"; }
    fetch("/api/paper/close-group", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ strategy_group: groupId }),
    })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (res && res.ok) {
          var pnl = Number(res.total_realised_pnl || 0);
          setMsg("Closed spread (" + (res.closed ? res.closed.length : 0) + " legs) · Net Realised " +
            (pnl >= 0 ? "+" : "") + inr(pnl), pnl >= 0 ? "ok" : "err");
          loadPortfolio(true);
        } else {
          if (btn) { btn.disabled = false; btn.textContent = "Close Spread"; }
          setMsg((res && res.error) || "Could not close spread.", "err");
        }
      })
      .catch(function () {
        if (btn) { btn.disabled = false; btn.textContent = "Close Spread"; }
        setMsg("Network error closing spread.", "err");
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
    downloadFile("bharat-market-lab-index-paper-trades.csv", lines.join("\n"), "text/csv;charset=utf-8");
  }

  function exportJson() {
    if (!STATE.portfolio) return;
    downloadFile("bharat-market-lab-index-paper-book.json", JSON.stringify(STATE.portfolio, null, 2), "application/json");
  }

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
        esc(ad.entry_end_ist || "15:10") + " IST</strong> · Option SL: <strong>" +
        esc(ad.option_sl_pct || 25) + "%</strong> · Min Quant: <strong>" + esc(ad.min_quant_score || 70) + "/120</strong> · Counter-PCR: <strong>" + (ad.block_counter_pcr ? "Blocked" : "Monitor") + "</strong>";
    }
    if (rulEl) {
      var rules = ln.blocked_rules || [];
      rulEl.innerHTML = rules.length
        ? "<strong>Active Guardrails:</strong> " + rules.map(function (r) { return '<span class="opt-chip" style="margin:2px 4px 2px 0">' + esc(r) + "</span>"; }).join("")
        : "No mistake blocks triggered yet — every losing index trade automatically adds a cooldown &amp; adaptive rule so mistakes are not repeated.";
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
      if (title) title.textContent = "INDEX PAPER ENGINE ACTIVE · " + dr.trades_today + " simulated index trade" + (dr.trades_today === 1 ? "" : "s") + " logged today (" + dr.date_ist + ")";
      if (sub) sub.textContent = "Daily index practice logged. 2-stage step-trailing SL (+1R breakeven, +2R lock +1R), 3% daily loss guardrail, and 15:18 IST square-off active.";
      if (btn) btn.textContent = "Run Another Index Setup";
    } else if (!dr.is_trading_day) {
      banner.className = "daily-banner done";
      if (title) title.textContent = "MARKET HOLIDAY / WEEKEND · Index auto-setup resumes next NSE session (09:25 IST)";
      if (sub) sub.textContent = "Today (" + dr.date_ist + ") is not an NSE trading day. Manual index option & spread orders are still available.";
      if (btn) btn.textContent = "Run Index Setup Now";
    } else {
      banner.className = "daily-banner pending";
      if (title) title.textContent = "INDEX PAPER ENGINE ARMED · 0 index trades today (" + dr.date_ist + ")";
      if (sub) sub.textContent = "Optional Index-Only auto-setup runs during " + (dr.auto_entry_window_ist || "09:25–15:10 IST") + " with step-trailing SL & 15:18 IST square-off.";
      if (btn) btn.textContent = "Run Index Setup Now";
    }
  }

  function runCompulsoryDailyTrade() {
    if (!STATE.online) { setMsg("Paper engine is offline.", "err"); return; }
    var btn = $("pt-daily-btn");
    if (btn) { btn.disabled = true; btn.textContent = "Running…"; }
    setMsg("Selecting #1 simulated index option setup…", "");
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
          setMsg(pos ? ("Simulated index setup filled: " + pos.side + " " + pos.sym + " × " + pos.qty + " @ " + inr(pos.entry)) : "Daily index setup completed.", "ok");
          loadPortfolio(true);
        } else {
          setMsg((res && res.error) || "No live index setup available right now — enter a manual index trade below.", "err");
          if (res && res.daily_rule) paintDailyRule(res.daily_rule);
        }
      })
      .catch(function () {
        if (btn) btn.disabled = !STATE.online;
        setMsg("Network error running index setup.", "err");
      });
  }

  /* ---- Saved Option Lab Paper Spreads (localStorage) ---- */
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
        var idxN = d.checks && d.checks.index_universe ? d.checks.index_universe.count : 6;
        el.textContent = ok ? ("READY · " + idxN + " INDICES") : "DEGRADED";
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

  /* ---- Bind UI Events ---- */
  $("pt-tab-opt").addEventListener("click", function () { setMode("option"); });
  $("pt-tab-spread").addEventListener("click", function () { setMode("spread"); });
  $("pt-order-form").addEventListener("submit", submitOrder);
  $("pt-max-cap").addEventListener("click", applyMaxCapital);
  $("pt-analyze-btn").addEventListener("click", runPreTradeAnalysis);
  $("pt-best-btn").addEventListener("click", analyzeAllAndTakeBest);
  $("pt-full-cap").addEventListener("change", function () { autoSizeFullCapitalSilent(); updatePreview(); });
  $("pt-fetch-quote").addEventListener("click", function () { loadOptionChain(); });
  $("pt-refresh-now").addEventListener("click", function () {
    loadPortfolio(false);
    loadOptionChain();
    loadIndexSetups();
  });
  $("sc-refresh").addEventListener("click", loadIndexSetups);
  $("pt-und").addEventListener("change", function () { loadOptionChain($("pt-und").value); });
  $("sp-und").addEventListener("change", function () { loadOptionChain($("sp-und").value); });
  $("pt-opt-type").addEventListener("change", function () { populateStrikes($("pt-opt-type").value); });
  $("pt-strike").addEventListener("change", updateOptionQuoteBanner);
  ["sp-template", "sp-width", "sp-lots"].forEach(function (id) {
    var el = $(id);
    if (el) {
      el.addEventListener("change", renderSpreadBuilder);
      el.addEventListener("input", renderSpreadBuilder);
    }
  });
  ["pt-opt-side", "pt-opt-lots", "pt-opt-entry", "pt-opt-sl", "pt-opt-target"].forEach(function (id) {
    var el = $(id);
    if (el) {
      el.addEventListener("input", updatePreview);
      el.addEventListener("change", updatePreview);
    }
  });
  $("pt-strike-pills").querySelectorAll("[data-offset]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      applyStrikeOffset(Number(btn.getAttribute("data-offset")));
    });
  });
  $("pt-sl-pills").querySelectorAll("[data-sl]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      applySlTargetPreset(Number(btn.getAttribute("data-sl")), Number(btn.getAttribute("data-tgt")));
    });
  });
  $("pt-risk-pills").querySelectorAll("[data-risk]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      applyRiskSizing(Number(btn.getAttribute("data-risk")));
    });
  });
  $("mod-save").addEventListener("click", saveModifyPanel);
  $("mod-cancel").addEventListener("click", function () {
    $("mod-panel").classList.add("is-hidden");
    STATE.modPosId = null;
  });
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

  /* ---- Boot ---- */
  loadPortfolio(false);
  loadReadiness();
  loadOptionChain("NIFTY");
  loadIndexSetups();
  renderSavedSpreads();
})();
