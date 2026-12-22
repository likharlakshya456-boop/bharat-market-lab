/* Bharat Market Lab — Live F&O Intraday Scanner controller */
(function () {
  "use strict";

  var curFilter = "all";
  var curSector = "";
  var curQuery = "";
  var sectorsPopulated = false;

  function fmtPct(v) {
    if (v == null || !Number.isFinite(Number(v))) return "—";
    var n = Number(v);
    return (n > 0 ? "+" : "") + n.toFixed(2) + "%";
  }

  function tagHtml(t) {
    var cls = (t === "ORB_HIGH" || t === "PDH_BREAK" || t === "GAP_UP" || t === "NEAR_52W") ? "bull"
      : (t === "ORB_LOW" || t === "PDL_BREAK" || t === "GAP_DOWN") ? "bear" : "amber";
    return '<span class="sc-tag ' + cls + '">' + t.replace("_", " ") + "</span>";
  }

  function load() {
    var qs = new URLSearchParams({ filter: curFilter, sector: curSector, q: curQuery, limit: "100" });
    fetch("/api/scanner?" + qs.toString())
      .then(function (r) { return r.json(); })
      .then(function (d) {
        var counts = d.counts || {};
        document.querySelectorAll("[data-c]").forEach(function (el) {
          var k = el.getAttribute("data-c");
          el.textContent = counts[k] != null ? counts[k] : 0;
        });
        document.getElementById("sc-banner").textContent =
          "Scanned " + (d.total_scanned || 0) + " priced stocks · Matched " + (d.matched || 0) +
          " · Market: " + String(d.market || "unknown").toUpperCase();
        var np = d.nifty_pct;
        var npEl = document.getElementById("sc-nifty-pill");
        npEl.textContent = "NIFTY " + fmtPct(np);
        npEl.style.color = (np || 0) >= 0 ? "var(--green-ink)" : "var(--crimson)";

        if (!sectorsPopulated && Array.isArray(d.sectors) && d.sectors.length) {
          sectorsPopulated = true;
          var sel = document.getElementById("sc-sector");
          sel.innerHTML = '<option value="">All sectors</option>' +
            d.sectors.map(function (s) { return '<option value="' + s + '">' + s + "</option>"; }).join("");
        }

        var rows = d.rows || [];
        var tbody = document.getElementById("sc-body");
        if (!rows.length) {
          tbody.innerHTML = '<tr><td colspan="9" style="text-align:center;padding:18px;color:var(--soft)">No stocks match this filter right now.</td></tr>';
          return;
        }
        tbody.innerHTML = rows.map(function (r) {
          var pctCol = (r.pct || 0) >= 0 ? "var(--green)" : "var(--red)";
          var rsCol = (r.rs_vs_nifty || 0) >= 0 ? "var(--green)" : "var(--red)";
          var tags = (r.tags || []).map(tagHtml).join("");
          return "<tr>" +
            '<td><a class="sc-sym-link" href="/charts.html?sym=' + encodeURIComponent(r.sym) + '">' + r.sym + "</a></td>" +
            '<td style="color:var(--soft);font-family:var(--sans,Inter,sans-serif)">' + r.sector + "</td>" +
            "<td>" + (r.ltp != null ? r.ltp.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : "—") + "</td>" +
            '<td style="color:' + pctCol + '">' + fmtPct(r.pct) + "</td>" +
            "<td>" + fmtPct(r.gap_pct) + "</td>" +
            '<td style="color:' + rsCol + '">' + fmtPct(r.rs_vs_nifty) + "</td>" +
            "<td>" + (r.vol_ratio != null ? r.vol_ratio.toFixed(2) + "×" : "—") + "</td>" +
            "<td>" + fmtPct(r.pct_from_52w) + "</td>" +
            "<td>" + (tags || '<span style="color:var(--soft)">—</span>') + "</td>" +
            "</tr>";
        }).join("");
      })
      .catch(function () {
        document.getElementById("sc-banner").textContent = "Scanner temporarily unavailable.";
      });
  }

  document.querySelectorAll(".sc-pill").forEach(function (btn) {
    btn.addEventListener("click", function () {
      curFilter = btn.getAttribute("data-filter") || "all";
      document.querySelectorAll(".sc-pill").forEach(function (b) { b.classList.toggle("on", b === btn); });
      load();
    });
  });
  document.getElementById("sc-sector").addEventListener("change", function (e) { curSector = e.target.value; load(); });
  document.getElementById("sc-q").addEventListener("input", function (e) { curQuery = e.target.value; load(); });
  document.getElementById("sc-refresh").addEventListener("click", load);

  load();
  setInterval(function () { if (!document.hidden) load(); }, 15000);
})();
