(function () {
  "use strict";
  var inr = function (n) { return "₹" + Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 }); };
  var txt = function (v) { return String(v == null ? "—" : v); };
  function set(id, v) { var e = document.getElementById(id); if (e) e.textContent = v; }
  function cls(n) { return n > 0 ? "up" : (n < 0 ? "dn" : ""); }
  function typeOf(t) {
    if (t.instrument === "option") return '<span class="opt-chip">' + txt(t.opt_type) + "</span>";
    return '<span class="eq-chip">EQ</span>';
  }
  function strikeOf(t) { return t.instrument === "option" ? txt(t.strike) : "—"; }
  function qtyOf(t) { return txt(t.qty) + (t.instrument === "option" ? " × " + txt(t.lot_size) : ""); }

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
    // equity curve + drawdown in chronological order
    var eq = Number(initial || 1000000);
    var peak = eq, maxDD = 0, curve = [eq];
    closed.slice().sort(function (a, b) { return String(a.closed_at || a.opened_at).localeCompare(String(b.closed_at || b.opened_at)); })
      .forEach(function (t) { eq += Number(t.realised_pnl || 0); curve.push(eq); if (eq > peak) peak = eq; var dd = peak - eq; if (dd > maxDD) maxDD = dd; });
    // streaks
    var cur = 0, maxW = 0, maxL = 0;
    pnls.forEach(function (n) {
      if (n > 0) { cur = cur > 0 ? cur + 1 : 1; if (cur > maxW) maxW = cur; }
      else if (n < 0) { cur = cur < 0 ? cur - 1 : -1; if (-cur > maxL) maxL = -cur; }
      else { cur = 0; }
    });
    return { total: total, wins: wins.length, losses: losses.length, avgWin: avgWin, avgLoss: avgLoss,
      pf: pf, expectancy: expectancy, maxDD: maxDD, best: pnls.length ? Math.max.apply(null, pnls) : 0,
      worst: pnls.length ? Math.min.apply(null, pnls) : 0, maxW: maxW, maxL: maxL, curve: curve, finalEq: eq };
  }

  function drawCurve(curve, initial) {
    var c = document.getElementById("ld-curve"); if (!c || !curve.length) return;
    var ctx = c.getContext("2d"); if (!ctx) return;
    var W = c.width = c.clientWidth * (window.devicePixelRatio || 1);
    var H = c.height = c.clientHeight * (window.devicePixelRatio || 1);
    ctx.clearRect(0, 0, W, H);
    var pad = 18 * (window.devicePixelRatio || 1);
    var min = Math.min.apply(null, curve), max = Math.max.apply(null, curve);
    if (max === min) { max = min + 1; min = min - 1; }
    function x(i) { return pad + (i * (W - pad * 2) / Math.max(1, curve.length - 1)); }
    function y(v) { return H - pad - ((v - min) * (H - pad * 2) / (max - min)); }
    // baseline (initial capital)
    var by = y(Number(initial || curve[0]));
    ctx.strokeStyle = "rgba(148,163,184,0.5)"; ctx.lineWidth = 1; ctx.setLineDash([4,4]);
    ctx.beginPath(); ctx.moveTo(pad, by); ctx.lineTo(W - pad, by); ctx.stroke(); ctx.setLineDash([]);
    // line
    var lineTok = curve[curve.length - 1] >= (initial || curve[0]) ? "var(--green)" : "var(--red)";
    ctx.strokeStyle = window.bmlCss ? window.bmlCss(lineTok) : lineTok;
    ctx.lineWidth = 2 * (window.devicePixelRatio || 1); ctx.beginPath();
    curve.forEach(function (v, i) { if (i === 0) ctx.moveTo(x(i), y(v)); else ctx.lineTo(x(i), y(v)); }); ctx.stroke();
    // fill
    ctx.lineTo(x(curve.length - 1), by); ctx.lineTo(x(0), by); ctx.closePath();
    ctx.fillStyle = curve[curve.length - 1] >= (initial || curve[0]) ? "rgba(22,163,74,0.08)" : "rgba(220,38,38,0.08)";
    ctx.fill();
    // end dot
    ctx.fillStyle = ctx.strokeStyle; ctx.beginPath(); ctx.arc(x(curve.length - 1), y(curve[curve.length - 1]), 3 * (window.devicePixelRatio || 1), 0, Math.PI * 2); ctx.fill();
  }

  function paint(d) {
    var cap = Number(d.initial_capital || 0), cash = Number(d.cash || 0);
    var closed = d.closed_trades || [], open = d.positions || [];
    var m = metrics(closed, cap);
    var total = m.total;
    var winRate = closed.length ? Math.round(m.wins / closed.length * 100) : null;
    set("ld-cap", inr(cap));
    set("ld-eq", inr(d.equity != null ? d.equity : cash));
    set("ld-pnl", (total >= 0 ? "+" : "") + inr(total));
    set("ld-count", String(closed.length));
    set("ld-win", winRate == null ? "—" : winRate + "%");
    set("ld-open", String(open.length));
    // extra metrics
    set("ld-avgwin", m.wins ? inr(m.avgWin) : "—");
    set("ld-avgloss", m.losses ? inr(m.avgLoss) : "—");
    set("ld-pf", m.pf === Infinity ? "∞" : (closed.length ? m.pf.toFixed(2) : "—"));
    set("ld-exp", (m.expectancy >= 0 ? "+" : "") + inr(m.expectancy));
    set("ld-dd", inr(m.maxDD));
    set("ld-best", (m.best >= 0 ? "+" : "") + inr(m.best));
    set("ld-worst", (m.worst >= 0 ? "+" : "") + inr(m.worst));
    set("ld-streak", "W" + m.maxW + " / L" + m.maxL);
    drawCurve(m.curve, cap);

    var ob = document.getElementById("ld-open-body");
    ob.innerHTML = open.length ? open.map(function (t) {
      var u = Number(t.unrealised_pnl || 0);
      return "<tr><td>" + txt(t.underlying || t.sym) + "</td><td>" + typeOf(t) + "</td><td>" + strikeOf(t) +
        "</td><td>" + txt(t.side) + "</td><td>" + qtyOf(t) + "</td><td>" + txt(t.entry) + "</td><td>" +
        txt(t.sl) + "</td><td>" + txt(t.target) + "</td><td>" + txt(t.ltp) + "</td><td class='" + cls(u) + "'>" +
        (u >= 0 ? "+" : "") + inr(u) + "</td><td title='" + txt(t.reason).replace(/'/g, "") + "'>" + txt(t.reason).slice(0, 70) + "</td></tr>";
    }).join("") : '<tr><td colspan="11" style="color:var(--soft)">No open paper positions.</td></tr>';

    var cb = document.getElementById("ld-closed-body");
    cb.innerHTML = closed.length ? closed.slice().reverse().map(function (t) {
      var p = Number(t.realised_pnl || 0);
      return "<tr><td>" + txt(t.opened_at) + "</td><td>" + txt(t.underlying || t.sym) + "</td><td>" + typeOf(t) +
        "</td><td>" + strikeOf(t) + "</td><td>" + txt(t.side) + "</td><td>" + qtyOf(t) + "</td><td>" +
        txt(t.entry) + "</td><td>" + txt(t.exit) + "</td><td class='" + cls(p) + "'>" + (p >= 0 ? "+" : "") +
        inr(p) + "</td><td>" + txt(t.closed_at) + "</td><td title='" + txt(t.reason).replace(/'/g, "") + "'>" + txt(t.reason).slice(0, 80) + "</td></tr>";
    }).join("") : '<tr><td colspan="11" style="color:var(--soft)">No closed paper trades yet.</td></tr>';
  }

  function offline() {
    ["ld-cap","ld-eq","ld-pnl","ld-count","ld-win","ld-open","ld-avgwin","ld-avgloss","ld-pf","ld-exp","ld-dd","ld-best","ld-worst","ld-streak"].forEach(function (id) { set(id, "—"); });
    document.getElementById("ld-open-body").innerHTML = '<tr><td colspan="11" style="color:var(--soft)">Paper book unreachable — no number shown rather than a guessed one.</td></tr>';
    document.getElementById("ld-closed-body").innerHTML = '<tr><td colspan="11" style="color:var(--soft)">Paper book unreachable — no number shown rather than a guessed one.</td></tr>';
  }

  function snapshotLabel(at) {
    set("ld-source", "Live paper book unreachable — showing the deploy-time snapshot" +
      (at ? " generated " + at + " IST" : "") + ". Refresh the site after a new deploy for newer trades.");
  }
  fetch("/api/paper/portfolio", { cache: "no-store" })
    .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json().then(function (d) { return { d: d, live: true }; }); })
    .catch(function () {
      return fetch("/paper-book.json", { cache: "no-store" })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (s) { return { d: s.portfolio || s, live: false, at: s.generated_at }; });
    })
    .then(function (x) {
      if (!x) { offline(); return; }
      paint(x.d);
      if (!x.live) snapshotLabel(x.at);
    })
    .catch(offline);

  /* Render Option Lab paper spreads saved in localStorage */
  var SPREAD_KEY = "bml_paper_spreads_v1";
  function renderSavedSpreads() {
    var sb = document.getElementById("ld-spreads-body");
    if (!sb) return;
    var items = [];
    try { items = JSON.parse(localStorage.getItem(SPREAD_KEY) || "[]") || []; } catch (e) { items = []; }
    if (!items.length) {
      sb.innerHTML = '<tr><td colspan="10" style="color:var(--soft)">No saved spreads yet. Build one in <a href="/option.html">Option Lab →</a></td></tr>';
      return;
    }
    sb.innerHTML = items.slice().reverse().map(function (s) {
      return "<tr><td>" + txt(s.savedAt) + "</td><td><b>" + txt(s.sym) + "</b></td><td>" + txt(s.strategy) +
        "</td><td>" + txt(s.expiry) + "</td><td>" + txt(s.legsText) + "</td><td>" + txt(s.netText) +
        "</td><td class='up'>" + txt(s.maxProfit) + "</td><td class='dn'>" + txt(s.maxLoss) +
        "</td><td>" + txt(s.breakevens) + "</td><td><button type='button' data-del-spread='" + txt(s.id) +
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
  renderSavedSpreads();
})();
