/* Bharat Market Lab — FII / DII Institutional Flow Desk controller */
(function () {
  "use strict";

  function fmtCr(v) {
    if (v == null || !Number.isFinite(Number(v))) return "—";
    var n = Number(v);
    return (n > 0 ? "+" : "") + "₹" + n.toLocaleString("en-IN", { maximumFractionDigits: 1 }) + " Cr";
  }

  function fmtInt(v) {
    if (v == null || !Number.isFinite(Number(v))) return "—";
    var n = Number(v);
    return (n > 0 ? "+" : "") + Math.round(n).toLocaleString("en-IN");
  }

  function renderChart(history) {
    var svg = document.getElementById("fii-chart");
    if (!svg) return;
    if (!history || !history.length) {
      svg.innerHTML = '<text x="20" y="105" fill="#53635A" font-size="12" font-family="Inter,sans-serif">No NSE FII/DII cash sessions cached yet. Click "Refresh from NSE" when online.</text>';
      return;
    }
    var W = 540, H = 210, padL = 44, padR = 16, padT = 18, padB = 30;
    var plotW = W - padL - padR, plotH = H - padT - padB;
    var maxAbs = 1000;
    history.forEach(function (r) {
      maxAbs = Math.max(maxAbs, Math.abs(Number(r.fii_net) || 0), Math.abs(Number(r.dii_net) || 0));
    });
    var zeroY = padT + plotH / 2;
    var scaleY = (plotH / 2 - 6) / maxAbs;
    var slotW = plotW / Math.max(1, history.length);
    var barW = Math.min(18, Math.max(6, slotW * 0.32));

    var out = [
      '<line x1="' + padL + '" y1="' + zeroY.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + zeroY.toFixed(1) + '" stroke="#9EB0A4" stroke-width="1"/>',
      '<text x="4" y="' + (padT + 8) + '" fill="#53635A" font-size="9.5" font-family="JetBrains Mono,monospace">+' + Math.round(maxAbs) + '</text>',
      '<text x="4" y="' + (H - padB) + '" fill="#53635A" font-size="9.5" font-family="JetBrains Mono,monospace">-' + Math.round(maxAbs) + '</text>'
    ];
    history.forEach(function (r, i) {
      var cx = padL + slotW * (i + 0.5);
      var fii = Number(r.fii_net) || 0;
      var dii = Number(r.dii_net) || 0;
      var fh = Math.abs(fii) * scaleY;
      var dh = Math.abs(dii) * scaleY;
      var fy = fii >= 0 ? zeroY - fh : zeroY;
      var dy = dii >= 0 ? zeroY - dh : zeroY;
      out.push('<rect x="' + (cx - barW - 1).toFixed(1) + '" y="' + fy.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + Math.max(1, fh).toFixed(1) + '" rx="2" fill="' + (fii >= 0 ? "#146C43" : "#B4232C") + '"><title>' + r.date + ' FII: ' + fmtCr(fii) + '</title></rect>');
      out.push('<rect x="' + (cx + 1).toFixed(1) + '" y="' + dy.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + Math.max(1, dh).toFixed(1) + '" rx="2" fill="#B58A4A"><title>' + r.date + ' DII: ' + fmtCr(dii) + '</title></rect>');
      out.push('<text x="' + cx.toFixed(1) + '" y="' + (H - 10) + '" text-anchor="middle" fill="#53635A" font-size="9" font-family="JetBrains Mono,monospace">' + String(r.date || "").slice(5) + '</text>');
    });
    svg.innerHTML = out.join("");
  }

  function load(force) {
    var banner = document.getElementById("fii-banner");
    banner.textContent = force ? "Refreshing institutional flow data from NSE…" : "Loading institutional flows…";
    fetch("/api/fii-dii" + (force ? "?refresh=1" : ""))
      .then(function (r) { return r.json(); })
      .then(function (d) {
        var c = d.cash;
        banner.textContent = "Status: " + String(d.status || "unavailable").toUpperCase() +
          (c ? (" · Latest NSE cash date: " + (c.display_date || c.date)) : " · No cash flow row available yet") +
          " · Checked " + String(d.fetched_at || "").replace("T", " ").slice(0, 19) + " UTC";

        var fiiEl = document.getElementById("fii-net");
        var diiEl = document.getElementById("dii-net");
        if (c) {
          fiiEl.textContent = fmtCr(c.fii_net);
          fiiEl.className = "fii-v " + ((c.fii_net || 0) >= 0 ? "up" : "dn");
          document.getElementById("fii-bs").textContent = "Buy ₹" + (c.fii_buy || 0).toLocaleString("en-IN") + " Cr · Sell ₹" + (c.fii_sell || 0).toLocaleString("en-IN") + " Cr";
          diiEl.textContent = fmtCr(c.dii_net);
          diiEl.className = "fii-v " + ((c.dii_net || 0) >= 0 ? "up" : "dn");
          document.getElementById("dii-bs").textContent = "Buy ₹" + (c.dii_buy || 0).toLocaleString("en-IN") + " Cr · Sell ₹" + (c.dii_sell || 0).toLocaleString("en-IN") + " Cr";
        } else {
          fiiEl.textContent = "—";
          diiEl.textContent = "—";
          document.getElementById("fii-bs").textContent = "Unavailable from NSE right now";
          document.getElementById("dii-bs").textContent = "Unavailable from NSE right now";
        }

        var roll = d.rolling || {};
        var rollEl = document.getElementById("fii-roll");
        rollEl.textContent = fmtCr(roll.fii_net_sum);
        rollEl.className = "fii-v " + ((roll.fii_net_sum || 0) >= 0 ? "up" : "dn");
        document.getElementById("fii-roll-sub").textContent = (roll.days || 0) + " session(s) · DII sum " + fmtCr(roll.dii_net_sum);

        var hist = d.history || [];
        renderChart(hist);
        var hb = document.getElementById("fii-hist-body");
        if (!hist.length) {
          hb.innerHTML = '<tr><td colspan="4" style="text-align:center;color:var(--soft)">No sessions recorded yet.</td></tr>';
        } else {
          hb.innerHTML = hist.slice().reverse().map(function (r) {
            var comb = (Number(r.fii_net) || 0) + (Number(r.dii_net) || 0);
            return "<tr><td>" + r.date + "</td>" +
              '<td style="color:' + ((r.fii_net || 0) >= 0 ? "var(--green)" : "var(--red)") + '">' + fmtCr(r.fii_net) + "</td>" +
              '<td style="color:' + ((r.dii_net || 0) >= 0 ? "var(--green)" : "var(--red)") + '">' + fmtCr(r.dii_net) + "</td>" +
              "<td>" + fmtCr(comb) + "</td></tr>";
          }).join("");
        }

        var fao = d.fao_oi;
        var faoBody = document.getElementById("fii-fao-body");
        if (fao && Array.isArray(fao.participants) && fao.participants.length) {
          var lp = fao.fii_long_pct;
          document.getElementById("fii-long-pct").textContent = lp != null ? (lp.toFixed(1) + "%") : "—";
          document.getElementById("fii-long-bar").style.width = (lp != null ? Math.max(0, Math.min(100, lp)) : 0) + "%";
          document.getElementById("fii-long-sub").textContent = "As of " + fao.date + " · Net " + fmtInt(fao.fii_idx_fut_net) + " contracts";
          document.getElementById("fii-fao-sub").textContent = "Participant-wise F&O Open Interest as of " + fao.date + " (" + fao.source + ").";
          faoBody.innerHTML = fao.participants.map(function (p) {
            return "<tr><td><b>" + p.client_type + "</b></td>" +
              "<td>" + (p.idx_fut_long != null ? p.idx_fut_long.toLocaleString("en-IN") : "—") + "</td>" +
              "<td>" + (p.idx_fut_short != null ? p.idx_fut_short.toLocaleString("en-IN") : "—") + "</td>" +
              '<td style="color:' + ((p.idx_fut_net || 0) >= 0 ? "var(--green)" : "var(--red)") + '">' + fmtInt(p.idx_fut_net) + "</td>" +
              "<td>" + (p.idx_fut_long_pct != null ? p.idx_fut_long_pct.toFixed(1) + "%" : "—") + "</td>" +
              "<td>" + fmtInt(p.idx_call_net) + "</td>" +
              "<td>" + fmtInt(p.idx_put_net) + "</td></tr>";
          }).join("");
        } else {
          document.getElementById("fii-long-pct").textContent = "—";
          document.getElementById("fii-long-bar").style.width = "0%";
          faoBody.innerHTML = '<tr><td colspan="7" style="text-align:center;color:var(--soft)">Participant-wise F&amp;O OI snapshot not cached yet (data/fii_fao_oi.json).</td></tr>';
        }
      })
      .catch(function () {
        banner.textContent = "Could not load /api/fii-dii right now.";
      });
  }

  document.getElementById("fii-refresh").addEventListener("click", function () { load(true); });
  load(false);
})();
