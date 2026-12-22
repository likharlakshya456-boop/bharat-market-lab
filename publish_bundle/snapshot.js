/* Bharat Market Lab — One-Click Market Snapshot PNG Exporter.
 * Reads ONLY the actual values currently rendered in the terminal or Option Lab
 * (never invents prices), draws a crisp 1200x675 warm-cream research card,
 * and downloads it as a PNG ready for LinkedIn / X / personal notes.
 */
(function () {
  "use strict";

  function txt(el) {
    return el ? String(el.textContent || "").replace(/\s+/g, " ").trim() : "";
  }

  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  function readPulseCards() {
    var cards = [];
    document.querySelectorAll(".pulse-card").forEach(function (c) {
      var k = txt(c.querySelector(".k"));
      var ltp = txt(c.querySelector(".ltp-num")) || txt(c.querySelector(".v"));
      var pct = txt(c.querySelector(".pct-num"));
      var note = txt(c.querySelector(".card-note"));
      var pos = !!c.querySelector(".pct-num.pos");
      var neg = !!c.querySelector(".pct-num.neg");
      cards.push({ k: k || "INDEX", ltp: ltp || "—", pct: pct || "", note: note || "", pos: pos, neg: neg });
    });
    return cards;
  }

  function readOptionContext() {
    // Works on both standalone /option.html and embedded terminal Option Chain card
    var spot = txt(document.getElementById("olab-spot"));
    var pcr = txt(document.getElementById("olab-pcr"));
    var sup = txt(document.getElementById("olab-sup"));
    var res = txt(document.getElementById("olab-res"));
    var pain = txt(document.getElementById("olab-pain"));
    var exp = txt(document.getElementById("olab-expiry"));
    var expMove = txt(document.getElementById("olab-prob-move"));
    if (spot && spot !== "—") {
      return { spot: spot, pcr: pcr || "—", sup: sup || "—", res: res || "—", pain: pain || "—", expiry: exp || "—", move: expMove || "" };
    }
    var meta = txt(document.getElementById("oc-meta"));
    if (meta) {
      var mPcr = meta.match(/PCR:\s*([0-9.]+)/i);
      var mSup = meta.match(/Support:\s*([0-9,]+)/i);
      var mRes = meta.match(/Resistance:\s*([0-9,]+)/i);
      var mPain = meta.match(/Max Pain:\s*([0-9,]+)/i);
      var mExp = meta.match(/Expiry\s+([0-9A-Za-z\- ]+?)(?:\s*·|$)/i);
      return {
        spot: "",
        pcr: mPcr ? mPcr[1] : "—",
        sup: mSup ? mSup[1] : "—",
        res: mRes ? mRes[1] : "—",
        pain: mPain ? mPain[1] : "—",
        expiry: mExp ? mExp[1].trim() : "—",
        move: ""
      };
    }
    return null;
  }

  function readVolumeTop() {
    var out = [];
    document.querySelectorAll("#vol-body tr").forEach(function (tr) {
      var tds = tr.querySelectorAll("td");
      if (tds.length >= 5) {
        out.push({
          sym: txt(tds[1]),
          val: txt(tds[2]),
          chg: txt(tds[3]),
          ltp: txt(tds[4])
        });
      }
    });
    return out.slice(0, 5);
  }

  function exportMarketSnapshot() {
    var W = 1200, H = 675, DPR = 2;
    var canvas = document.createElement("canvas");
    canvas.width = W * DPR;
    canvas.height = H * DPR;
    var ctx = canvas.getContext("2d");
    ctx.scale(DPR, DPR);

    // Warm ivory background
    ctx.fillStyle = "#F8F6F0";
    ctx.fillRect(0, 0, W, H);

    // Subtle grid texture
    ctx.strokeStyle = "rgba(11, 77, 56, 0.045)";
    ctx.lineWidth = 1;
    for (var gx = 40; gx < W; gx += 40) {
      ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, H); ctx.stroke();
    }
    for (var gy = 40; gy < H; gy += 40) {
      ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(W, gy); ctx.stroke();
    }

    // Top forest-green accent strip
    ctx.fillStyle = "#0B4D38";
    ctx.fillRect(0, 0, W, 6);

    // Brand mark
    roundRect(ctx, 48, 36, 46, 46, 11);
    ctx.fillStyle = "#0B4D38";
    ctx.fill();
    ctx.fillStyle = "#B58A4A";
    ctx.fillRect(48, 78, 46, 4);
    ctx.fillStyle = "#FFFFFF";
    ctx.font = "800 22px 'JetBrains Mono', monospace";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("₹", 71, 59);

    ctx.textAlign = "left";
    ctx.fillStyle = "#17251F";
    ctx.font = "800 24px Inter, system-ui, sans-serif";
    ctx.fillText("BHARAT MARKET LAB", 110, 52);
    ctx.fillStyle = "#53635A";
    ctx.font = "600 12px 'JetBrains Mono', monospace";
    ctx.fillText("INDIA-FIRST MARKET RESEARCH SNAPSHOT · NSE & BSE", 110, 74);

    // Session status & IST clock
    var now = new Date();
    var istStr = new Intl.DateTimeFormat("en-IN", {
      timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "numeric",
      hour: "2-digit", minute: "2-digit", hour12: false
    }).format(now) + " IST";
    var stateText = txt(document.querySelector("#market-state span")) || "STATIC SNAPSHOT";

    ctx.textAlign = "right";
    ctx.fillStyle = "#0B4D38";
    ctx.font = "700 12px 'JetBrains Mono', monospace";
    ctx.fillText(stateText.slice(0, 40), W - 48, 48);
    ctx.fillStyle = "#53635A";
    ctx.font = "600 13px 'JetBrains Mono', monospace";
    ctx.fillText("Captured " + istStr, W - 48, 72);
    ctx.textAlign = "left";

    // Section 1: Index Pulse Cards
    var pulse = readPulseCards();
    var y = 114;
    if (pulse.length) {
      var cw = (W - 96 - 28) / 3;
      pulse.slice(0, 3).forEach(function (c, i) {
        var cx = 48 + i * (cw + 14);
        roundRect(ctx, cx, y, cw, 114, 12);
        ctx.fillStyle = "#FFFEFA";
        ctx.fill();
        ctx.strokeStyle = "#DFE5DA";
        ctx.lineWidth = 1.2;
        ctx.stroke();

        ctx.fillStyle = "#53635A";
        ctx.font = "700 12px 'JetBrains Mono', monospace";
        ctx.fillText(c.k, cx + 20, y + 26);

        ctx.fillStyle = "#17251F";
        ctx.font = "800 28px 'JetBrains Mono', monospace";
        ctx.fillText(c.ltp.slice(0, 14), cx + 20, y + 62);

        if (c.pct) {
          ctx.fillStyle = c.pos ? "#0E5835" : (c.neg ? "#991B22" : "#53635A");
          ctx.font = "700 15px 'JetBrains Mono', monospace";
          ctx.fillText(c.pct, cx + 20, y + 88);
        }
        if (c.note) {
          ctx.fillStyle = "#53635A";
          ctx.font = "500 11px 'JetBrains Mono', monospace";
          ctx.fillText(c.note.slice(0, 34), cx + 110, y + 88);
        }
      });
      y += 136;
    }

    // Section 2: Option Chain & Derivatives Structure Card
    var oc = readOptionContext();
    var leftW = 540, rightW = W - 96 - leftW - 18;
    roundRect(ctx, 48, y, leftW, 326, 12);
    ctx.fillStyle = "#FFFEFA";
    ctx.fill();
    ctx.strokeStyle = "#DFE5DA";
    ctx.lineWidth = 1.2;
    ctx.stroke();

    ctx.fillStyle = "#0B4D38";
    ctx.font = "700 12px 'JetBrains Mono', monospace";
    ctx.fillText("OPTION CHAIN & EXPIRY STRUCTURE", 68, y + 28);
    ctx.fillStyle = "#53635A";
    ctx.font = "500 11px 'JetBrains Mono', monospace";
    ctx.fillText("Expiry: " + (oc ? oc.expiry : "—"), 68, y + 48);

    var metrics = [
      ["PCR (OI)", oc ? oc.pcr : "—", "#17251F"],
      ["MAX PAIN", oc ? oc.pain : "—", "#805C24"],
      ["SUPPORT (PUT OI)", oc ? oc.sup : "—", "#0E5835"],
      ["RESISTANCE (CALL OI)", oc ? oc.res : "—", "#991B22"]
    ];
    metrics.forEach(function (m, idx) {
      var col = idx % 2, row = Math.floor(idx / 2);
      var mx = 68 + col * 252, my = y + 72 + row * 92;
      roundRect(ctx, mx, my, 236, 76, 9);
      ctx.fillStyle = "#F8F6F0";
      ctx.fill();
      ctx.strokeStyle = "#EAECE4";
      ctx.stroke();
      ctx.fillStyle = "#53635A";
      ctx.font = "700 11px 'JetBrains Mono', monospace";
      ctx.fillText(m[0], mx + 14, my + 24);
      ctx.fillStyle = m[2];
      ctx.font = "800 22px 'JetBrains Mono', monospace";
      ctx.fillText(String(m[1]).slice(0, 14), mx + 14, my + 54);
    });

    if (oc && oc.move) {
      ctx.fillStyle = "#43524A";
      ctx.font = "600 12px 'JetBrains Mono', monospace";
      ctx.fillText("1-SD / Straddle Range: " + oc.move.slice(0, 44), 68, y + 286);
    } else {
      ctx.fillStyle = "#53635A";
      ctx.font = "500 11.5px Inter, system-ui, sans-serif";
      ctx.fillText("Values reflect the current on-screen provider snapshot.", 68, y + 286);
    }

    // Section 3: Active Turnover / Terminal Highlights Card
    var rx = 48 + leftW + 18;
    roundRect(ctx, rx, y, rightW, 326, 12);
    ctx.fillStyle = "#FFFEFA";
    ctx.fill();
    ctx.strokeStyle = "#DFE5DA";
    ctx.stroke();

    ctx.fillStyle = "#0B4D38";
    ctx.font = "700 12px 'JetBrains Mono', monospace";
    ctx.fillText("MOST ACTIVE BY TURNOVER (LIVE FEED)", rx + 20, y + 28);

    var vols = readVolumeTop();
    if (vols.length) {
      vols.forEach(function (v, idx) {
        var ry = y + 66 + idx * 48;
        ctx.fillStyle = "#17251F";
        ctx.font = "700 14px 'JetBrains Mono', monospace";
        ctx.fillText(v.sym.slice(0, 14), rx + 20, ry);
        ctx.fillStyle = "#53635A";
        ctx.font = "600 13px 'JetBrains Mono', monospace";
        ctx.fillText(v.val, rx + 185, ry);
        ctx.fillStyle = v.chg.indexOf("+") === 0 ? "#0E5835" : (v.chg.indexOf("-") === 0 || v.chg.indexOf("−") === 0 ? "#991B22" : "#53635A");
        ctx.fillText(v.chg, rx + 325, ry);
        ctx.fillStyle = "#17251F";
        ctx.textAlign = "right";
        ctx.fillText(v.ltp, rx + rightW - 20, ry);
        ctx.textAlign = "left";
        if (idx < vols.length - 1) {
          ctx.strokeStyle = "#EAECE4";
          ctx.beginPath(); ctx.moveTo(rx + 20, ry + 18); ctx.lineTo(rx + rightW - 20, ry + 18); ctx.stroke();
        }
      });
    } else {
      ctx.fillStyle = "#53635A";
      ctx.font = "500 13px Inter, system-ui, sans-serif";
      ctx.fillText("Open the Live Terminal during market hours or load", rx + 20, y + 84);
      ctx.fillText("Option Lab to populate real-time turnover leaders.", rx + 20, y + 106);
      ctx.fillStyle = "#0B4D38";
      ctx.font = "700 12px 'JetBrains Mono', monospace";
      ctx.fillText("SAFEGUARDS ACTIVE", rx + 20, y + 162);
      ctx.fillStyle = "#43524A";
      ctx.font = "500 12.5px Inter, system-ui, sans-serif";
      ctx.fillText("• Paper-first research (MANUAL_ONLY default)", rx + 20, y + 188);
      ctx.fillText("• Optional broker API off (BML_LIVE_TRADING=0)", rx + 20, y + 212);
      ctx.fillText("• No fabricated quotes or simulated ticks", rx + 20, y + 236);
    }

    // Footer bar
    ctx.strokeStyle = "#DFE5DA";
    ctx.beginPath(); ctx.moveTo(48, H - 56); ctx.lineTo(W - 48, H - 56); ctx.stroke();
    ctx.fillStyle = "#53635A";
    ctx.font = "600 11.5px 'JetBrains Mono', monospace";
    ctx.fillText("bharat-market-lab.pages.dev · Static captured snapshot · Educational research only, not investment advice", 48, H - 30);
    ctx.textAlign = "right";
    ctx.fillStyle = "#805C24";
    ctx.font = "700 11.5px 'JetBrains Mono', monospace";
    ctx.fillText("PAPER-FIRST · MANUAL_ONLY", W - 48, H - 30);

    var stamp = now.toISOString().slice(0, 10);
    var a = document.createElement("a");
    a.download = "bharat-market-lab-snapshot-" + stamp + ".png";
    a.href = canvas.toDataURL("image/png");
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  window.bmlExportSnapshot = exportMarketSnapshot;
})();
