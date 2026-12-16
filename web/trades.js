(function () {
  "use strict";
  var inr = function (n) { return "₹" + Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 }); };
  var txt = function (v) { return String(v == null ? "—" : v); };
  function set(id, v) { var e = document.getElementById(id); if (e) e.textContent = v; }
  function cls(n) { return n > 0 ? "up" : (n < 0 ? "dn" : ""); }
  function typeOf(t) {
    if (t.instrument === "option") {
      return '<span class="opt-chip">' + txt(t.opt_type) + "</span>";
    }
    return '<span class="eq-chip">EQ</span>';
  }
  function strikeOf(t) { return t.instrument === "option" ? txt(t.strike) : "—"; }
  function qtyOf(t) { return txt(t.qty) + (t.instrument === "option" ? " × " + txt(t.lot_size) : ""); }

  function paint(d) {
    var cap = Number(d.initial_capital || 0), cash = Number(d.cash || 0);
    var closed = d.closed_trades || [], open = d.positions || [];
    var pnl = closed.reduce(function (s, t) { return s + Number(t.realised_pnl || 0); }, 0);
    var wins = closed.filter(function (t) { return Number(t.realised_pnl || 0) > 0; }).length;
    set("ld-cap", inr(cap));
    set("ld-eq", inr(d.equity != null ? d.equity : cash));
    set("ld-pnl", (pnl >= 0 ? "+" : "") + inr(pnl));
    set("ld-count", String(closed.length));
    set("ld-win", closed.length ? Math.round(wins / closed.length * 100) + "%" : "—");
    set("ld-open", String(open.length));

    var ob = document.getElementById("ld-open-body");
    ob.innerHTML = open.length ? open.map(function (t) {
      var u = Number(t.unrealised_pnl || 0);
      return "<tr><td>" + txt(t.underlying || t.sym) + "</td><td>" + typeOf(t) + "</td><td>" + strikeOf(t) +
        "</td><td>" + txt(t.side) + "</td><td>" + qtyOf(t) + "</td><td>" + txt(t.entry) + "</td><td>" +
        txt(t.sl) + "</td><td>" + txt(t.target) + "</td><td>" + txt(t.ltp) + "</td><td class='" + cls(u) + "'>" +
        (u >= 0 ? "+" : "") + inr(u) + "</td></tr>";
    }).join("") : '<tr><td colspan="10" style="color:var(--soft)">No open paper positions.</td></tr>';

    var cb = document.getElementById("ld-closed-body");
    cb.innerHTML = closed.length ? closed.slice().reverse().map(function (t) {
      var p = Number(t.realised_pnl || 0);
      return "<tr><td>" + txt(t.opened_at) + "</td><td>" + txt(t.underlying || t.sym) + "</td><td>" + typeOf(t) +
        "</td><td>" + strikeOf(t) + "</td><td>" + txt(t.side) + "</td><td>" + qtyOf(t) + "</td><td>" +
        txt(t.entry) + "</td><td>" + txt(t.exit) + "</td><td class='" + cls(p) + "'>" + (p >= 0 ? "+" : "") +
        inr(p) + "</td><td title='" + txt(t.reason).replace(/'/g, "") + "'>" + txt(t.reason).slice(0, 60) + "</td></tr>";
    }).join("") : '<tr><td colspan="10" style="color:var(--soft)">No closed paper trades yet.</td></tr>';
  }

  function offline() {
    ["ld-cap", "ld-eq", "ld-pnl", "ld-count", "ld-win", "ld-open"].forEach(function (id) { set(id, "—"); });
    document.getElementById("ld-open-body").innerHTML = '<tr><td colspan="10" style="color:var(--soft)">Paper book unreachable — no number shown rather than a guessed one.</td></tr>';
    document.getElementById("ld-closed-body").innerHTML = '<tr><td colspan="10" style="color:var(--soft)">Paper book unreachable — no number shown rather than a guessed one.</td></tr>';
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
})();
