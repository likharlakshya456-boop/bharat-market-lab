/* Bharat Market Lab — Global ⌘K / Ctrl+K Command Palette for standalone pages.
 * Skips initialization if the page already defines its own #cmdk (terminal.html).
 */
(function () {
  "use strict";
  if (document.getElementById("cmdk")) return;

  var ITEMS = [
    { label: "Live Terminal — full command centre", url: "/terminal.html", tag: "Core", keys: "terminal dashboard live home" },
    { label: "Multi-Chart Cockpit — 1/2/4-up live charts, EMA, CPR, Supertrend & notes", url: "/charts.html", tag: "Charts", keys: "charts multi split ema cpr supertrend rsi drawings notes" },
    { label: "Live F&O Scanner — ORB, PDH/PDL, volume surge, gaps & RS leaders", url: "/scanner.html", tag: "Scanner", keys: "scanner screener orb breakout gap volume surge rs 52w" },
    { label: "FII / DII Institutional Flow Desk — cash flows & F&O OI", url: "/fii.html", tag: "Flows", keys: "fii dii institutional cash flow participant oi futures" },
    { label: "Option Lab — PCR, Max Pain, Intraday OI & Spreads", url: "/option.html", tag: "Options", keys: "option chain pcr max pain payoff spread straddle intraday oi" },
    { label: "Sector Map — breadth & rotation", url: "/sector.html", tag: "Market", keys: "sector map breadth heatmap rotation" },
    { label: "Smart Money — structure & order blocks", url: "/smart.html", tag: "Structure", keys: "smart money smc fvg order blocks" },
    { label: "Global Markets — US, crude, yields & FX", url: "/global.html", tag: "Macro", keys: "global cues us nasdaq crude brent usd inr" },
    { label: "Paper Trades — virtual ledger & spreads", url: "/trades.html", tag: "Paper", keys: "paper trades portfolio ledger pnl" },
    { label: "Trade Journal — notes & review", url: "/journal.html", tag: "Paper", keys: "journal notes review" },
    { label: "Watchlists — custom symbol lists", url: "/watchlists.html", tag: "Tools", keys: "watchlist symbols alerts" },
    { label: "Market Calendar & Tools", url: "/tools.html", tag: "Tools", keys: "tools calendar calculator holidays" },
    { label: "Intraday Lab — 5m structure setups", url: "/intraday.html", tag: "Structure", keys: "intraday 5m setups" },
    { label: "Swing Lab — multi-day scans", url: "/lab.html", tag: "Structure", keys: "swing lab backtest" },
    { label: "News Pulse — market headlines & tone", url: "/news.html", tag: "Market", keys: "news pulse headlines tone" },
    { label: "Source Health — live feed diagnostics", url: "/health.html", tag: "System", keys: "health status sources latency" },
    { label: "Features & Capabilities", url: "/features.html", tag: "Docs", keys: "features capabilities" },
    { label: "Screenshot Tour", url: "/tour.html", tag: "Docs", keys: "tour screenshots walkthrough" },
    { label: "Daily Automation & Safeguards", url: "/automation.html", tag: "Docs", keys: "automation safeguards manual only" },
    { label: "Glossary — Indian market & F&O terms", url: "/glossary.html", tag: "Docs", keys: "glossary terms pcr max pain iv" },
    { label: "About Bharat Market Lab", url: "/about.html", tag: "Docs", keys: "about limits methodology" }
  ];

  var style = document.createElement("style");
  style.textContent =
    ".bml-cmdk{display:none;position:fixed;inset:0;background:rgba(15,31,24,.48);z-index:200;align-items:flex-start;justify-content:center;padding:64px 16px 16px}" +
    ".bml-cmdk.on{display:flex}" +
    ".bml-cmdk-box{width:min(540px,100%);background:var(--panel,#FFFEFA);border:1px solid var(--line,#DFE5DA);border-radius:12px;box-shadow:0 24px 64px rgba(15,31,24,.28);overflow:hidden}" +
    ".bml-cmdk-box input{width:100%;border:0;border-bottom:1px solid var(--line,#DFE5DA);padding:14px 16px;font:600 15px Inter,system-ui,sans-serif;outline:none;color:var(--ink,#17251F);background:var(--panel,#FFFEFA)}" +
    ".bml-cmdk-list{max-height:340px;overflow-y:auto;padding:6px}" +
    ".bml-cmdk-row{display:flex;justify-content:space-between;align-items:center;gap:10px;width:100%;text-align:left;background:none;border:0;border-radius:8px;padding:9px 11px;cursor:pointer;font:600 13px Inter,system-ui,sans-serif;color:var(--ink,#17251F)}" +
    ".bml-cmdk-row.sel,.bml-cmdk-row:hover{background:var(--forest-100,#DCE9DF);color:var(--forest-ink,#073B2B)}" +
    ".bml-cmdk-row .tag{font:700 10px 'JetBrains Mono',monospace;letter-spacing:.05em;text-transform:uppercase;color:var(--forest,#0B4D38)}" +
    ".bml-cmdk-foot{padding:8px 14px;border-top:1px solid var(--line,#DFE5DA);font:500 11px Inter,system-ui,sans-serif;color:var(--soft,#53635A);display:flex;justify-content:space-between}";
  document.head.appendChild(style);

  var wrap = document.createElement("div");
  wrap.className = "bml-cmdk";
  wrap.id = "bml-global-cmdk";
  wrap.setAttribute("role", "dialog");
  wrap.setAttribute("aria-modal", "true");
  wrap.setAttribute("aria-label", "Quick navigation palette");
  wrap.innerHTML =
    '<div class="bml-cmdk-box">' +
      '<input type="text" id="bml-cmdk-input" placeholder="Jump to any lab, tool, or page… (Option, Sector, Trades)" autocomplete="off">' +
      '<div class="bml-cmdk-list" id="bml-cmdk-list" role="listbox"></div>' +
      '<div class="bml-cmdk-foot"><span>↑↓ navigate · Enter open · Esc close</span><span>⌘K / Ctrl+K</span></div>' +
    "</div>";
  document.body.appendChild(wrap);

  var inp = wrap.querySelector("#bml-cmdk-input");
  var list = wrap.querySelector("#bml-cmdk-list");
  var matches = ITEMS.slice(), sel = 0;

  function render(q) {
    var needle = String(q || "").trim().toLowerCase();
    matches = ITEMS.filter(function (it) {
      return !needle || (it.label + " " + it.keys + " " + it.tag).toLowerCase().indexOf(needle) >= 0;
    });
    sel = matches.length ? 0 : -1;
    list.innerHTML = matches.length
      ? matches.map(function (it, i) {
          return '<button type="button" class="bml-cmdk-row' + (i === sel ? " sel" : "") + '" data-i="' + i + '">' +
            "<span>" + it.label + '</span><span class="tag">' + it.tag + "</span></button>";
        }).join("")
      : '<div style="padding:14px;font-size:12.5px;color:var(--soft,#53635A)">No matching pages.</div>';
  }

  function open() {
    wrap.classList.add("on");
    inp.value = "";
    render("");
    inp.focus();
  }
  function close() { wrap.classList.remove("on"); }
  function go(idx) {
    var it = matches[idx];
    if (!it) return;
    close();
    location.href = it.url;
  }

  inp.addEventListener("input", function () { render(inp.value); });
  inp.addEventListener("keydown", function (e) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!matches.length) return;
      sel = (sel + (e.key === "ArrowDown" ? 1 : -1) + matches.length) % matches.length;
      list.querySelectorAll(".bml-cmdk-row").forEach(function (r, i) { r.classList.toggle("sel", i === sel); });
    } else if (e.key === "Enter") {
      e.preventDefault();
      go(sel);
    } else if (e.key === "Escape") {
      close();
    }
  });
  list.addEventListener("click", function (e) {
    var btn = e.target.closest(".bml-cmdk-row");
    if (btn) go(+btn.getAttribute("data-i"));
  });
  wrap.addEventListener("click", function (e) { if (e.target === wrap) close(); });

  document.addEventListener("keydown", function (e) {
    if ((e.metaKey || e.ctrlKey) && (e.key === "k" || e.key === "K")) {
      e.preventDefault();
      if (wrap.classList.contains("on")) close(); else open();
    } else if (e.key === "Escape" && wrap.classList.contains("on")) {
      close();
    }
  });
  window.bmlOpenCmdk = open;
})();
