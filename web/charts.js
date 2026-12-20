/* Bharat Market Lab — Multi-Chart Cockpit controller (1-up / 2-up / 4-up) */
(function () {
  "use strict";

  var STORAGE_LAYOUT = "bml_multichart_v1";
  var DEFAULT_PANES = [
    { sym: "NIFTY", tf: "5m" },
    { sym: "BANKNIFTY", tf: "5m" },
    { sym: "HDFCBANK", tf: "5m" },
    { sym: "RELIANCE", tf: "5m" }
  ];

  var urlSym = (new URLSearchParams(location.search).get("sym") || "").trim().toUpperCase();
  var savedCfg = null;
  try { savedCfg = JSON.parse(localStorage.getItem(STORAGE_LAYOUT) || "null"); } catch (_) {}

  var state = {
    layout: urlSym ? 1 : (savedCfg && savedCfg.layout ? savedCfg.layout : 4),
    panes: (savedCfg && Array.isArray(savedCfg.panes) && savedCfg.panes.length === 4)
      ? savedCfg.panes.map(function (p) { return { sym: p.sym || "NIFTY", tf: p.tf || "5m" }; })
      : DEFAULT_PANES.map(function (p) { return { sym: p.sym, tf: p.tf }; }),
    ind: (savedCfg && savedCfg.ind) ? savedCfg.ind : {
      ema9: true, ema20: true, ema50: false, ema200: false, cpr: false, supertrend: false, rsi: false
    }
  };
  if (urlSym) state.panes[0].sym = urlSym;

  function persist() {
    try { localStorage.setItem(STORAGE_LAYOUT, JSON.stringify(state)); } catch (_) {}
  }

  var instances = [];

  function destroyAll() {
    instances.forEach(function (inst) {
      if (inst.timer) clearTimeout(inst.timer);
      if (inst.ro) try { inst.ro.disconnect(); } catch (_) {}
      if (inst.chart) try { inst.chart.remove(); } catch (_) {}
    });
    instances = [];
  }

  function tfSec(tf) {
    return { "1m": 60, "5m": 300, "15m": 900, "60m": 3600, "1d": 86400 }[tf] || 300;
  }

  function mountPane(idx) {
    var cfg = state.panes[idx];
    var grid = document.getElementById("mc-grid");
    var el = document.createElement("article");
    el.className = "mc-pane";
    el.innerHTML =
      '<div class="mc-pane-hd">' +
        '<div class="mc-sym-grp">' +
          '<input class="mc-sym-in" value="' + cfg.sym + '" aria-label="Symbol" list="mc-sym-list">' +
          '<select class="mc-tf-sel" aria-label="Timeframe">' +
            '<option value="1m">1m</option><option value="5m">5m</option><option value="15m">15m</option><option value="60m">60m</option><option value="1d">1D</option>' +
          '</select>' +
          '<span class="mc-px">—</span><span class="mc-chg"></span>' +
        '</div>' +
        '<span class="mc-live-pill">Loading…</span>' +
      '</div>' +
      '<div class="mc-canvas"></div>' +
      '<div class="mc-rsi-box' + (state.ind.rsi ? " on" : "") + '">' +
        '<div class="mc-rsi-lbl">RSI (14)</div><svg class="mc-rsi-svg"></svg>' +
      '</div>' +
      '<div class="mc-chips"></div>' +
      '<div class="mc-draw">' +
        '<input type="number" step="0.05" class="mc-draw-lvl" placeholder="S/R Price">' +
        '<input type="text" class="mc-draw-lbl" placeholder="Label (Sup)">' +
        '<button type="button" class="mc-btn mc-add-lvl">+ Line</button>' +
        '<input type="text" class="mc-note-in" placeholder="Quick trade note for ' + cfg.sym + '…">' +
      '</div>';
    grid.appendChild(el);

    var symIn = el.querySelector(".mc-sym-in");
    var tfSel = el.querySelector(".mc-tf-sel");
    var pxEl = el.querySelector(".mc-px");
    var chgEl = el.querySelector(".mc-chg");
    var pillEl = el.querySelector(".mc-live-pill");
    var canvasEl = el.querySelector(".mc-canvas");
    var rsiBox = el.querySelector(".mc-rsi-box");
    var rsiSvg = el.querySelector(".mc-rsi-svg");
    var chipsEl = el.querySelector(".mc-chips");
    var lvlIn = el.querySelector(".mc-draw-lvl");
    var lblIn = el.querySelector(".mc-draw-lbl");
    var addBtn = el.querySelector(".mc-add-lvl");
    var noteIn = el.querySelector(".mc-note-in");
    tfSel.value = cfg.tf;

    var inst = {
      idx: idx, el: el, chart: null, cs: null, vs: null, prevLine: null,
      cleanupOverlays: null, candles: [], lastBar: null, timer: null, ro: null, alive: true, inflight: false
    };
    instances.push(inst);

    function renderSavedUi() {
      var st = window.BMLIndicators.getDrawingState(cfg.sym);
      noteIn.value = st.note || "";
      noteIn.placeholder = "Quick trade note for " + cfg.sym + "…";
      chipsEl.innerHTML = st.levels.map(function (lv) {
        return '<span class="mc-chip">' + (lv.label || "S/R") + " ₹" + lv.price +
          '<button type="button" data-id="' + lv.id + '" aria-label="Remove level">×</button></span>';
      }).join("");
      chipsEl.querySelectorAll("button[data-id]").forEach(function (b) {
        b.addEventListener("click", function () {
          window.BMLIndicators.removeLevel(cfg.sym, b.getAttribute("data-id"));
          redrawOverlays();
          renderSavedUi();
        });
      });
    }

    function redrawOverlays() {
      if (inst.cleanupOverlays) { inst.cleanupOverlays(); inst.cleanupOverlays = null; }
      if (inst.chart && inst.cs && inst.candles.length) {
        inst.cleanupOverlays = window.BMLIndicators.applyOverlays(inst.chart, inst.cs, inst.candles, state.ind, cfg.sym);
      }
      rsiBox.classList.toggle("on", !!state.ind.rsi);
      if (state.ind.rsi && inst.candles.length) {
        window.BMLIndicators.renderRsiSvg(rsiSvg, window.BMLIndicators.rsi(inst.candles, 14));
      }
    }
    inst.redrawOverlays = redrawOverlays;

    function updateHeader(ltp, prev, src, status, isLive) {
      if (ltp != null) {
        pxEl.textContent = "₹" + Number(ltp).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      }
      if (ltp != null && prev) {
        var pct = (ltp / prev - 1) * 100;
        chgEl.textContent = (pct >= 0 ? "+" : "") + pct.toFixed(2) + "%";
        chgEl.className = "mc-chg " + (pct >= 0 ? "up" : "dn");
      } else {
        chgEl.textContent = "";
      }
      var tag = isLive ? ("LIVE · " + String(src || "").toUpperCase()) : (String(status || "CLOSED").toUpperCase() + " · " + String(src || "").toUpperCase());
      pillEl.textContent = tag;
      pillEl.className = "mc-live-pill" + (isLive ? " live" : "");
    }

    function tickLoop() {
      if (!inst.alive) return;
      if (document.hidden || inst.inflight) {
        inst.timer = setTimeout(tickLoop, 1500);
        return;
      }
      inst.inflight = true;
      fetch("/api/sm/quote?sym=" + encodeURIComponent(cfg.sym) + "&live=1")
        .then(function (r) { return r.json(); })
        .then(function (q) {
          inst.inflight = false;
          if (!inst.alive || !q || q.ltp == null) return;
          updateHeader(q.ltp, q.prev || q.prev_close, q.source, q.status, q.is_live);
          if (inst.cs && inst.lastBar) {
            var p = Number(q.ltp);
            var sec = tfSec(cfg.tf);
            var tNow = Number(q.time) || Math.floor(Date.now() / 1000);
            var off = 13500 % sec;
            var bucket = cfg.tf === "1d" ? inst.lastBar.time : (Math.floor((tNow - off) / sec) * sec + off);
            if (q.is_live && cfg.tf !== "1d" && bucket > inst.lastBar.time) {
              inst.lastBar = { time: bucket, open: p, high: p, low: p, close: p };
              inst.candles.push(inst.lastBar);
            } else {
              inst.lastBar = {
                time: inst.lastBar.time,
                open: inst.lastBar.open,
                high: Math.max(inst.lastBar.high, p),
                low: Math.min(inst.lastBar.low, p),
                close: p
              };
              inst.candles[inst.candles.length - 1] = inst.lastBar;
            }
            inst.cs.update(inst.lastBar);
          }
          var nextMs = q.is_live ? (state.layout === 4 ? 1000 : 500) : 12000;
          inst.timer = setTimeout(tickLoop, nextMs);
        })
        .catch(function () {
          inst.inflight = false;
          if (inst.alive) inst.timer = setTimeout(tickLoop, 5000);
        });
    }

    function loadChart() {
      if (inst.timer) { clearTimeout(inst.timer); inst.timer = null; }
      pillEl.textContent = "Loading…";
      pillEl.className = "mc-live-pill";
      renderSavedUi();
      fetch("/api/sm/chart?sym=" + encodeURIComponent(cfg.sym) + "&tf=" + encodeURIComponent(cfg.tf))
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (!inst.alive) return;
          if (d.error || !d.candles || !d.candles.length) {
            pillEl.textContent = "UNAVAILABLE";
            canvasEl.innerHTML = '<div style="padding:24px;color:var(--soft);font-size:12px">' + (d.error || "No bars available for " + cfg.sym) + "</div>";
            return;
          }
          canvasEl.innerHTML = "";
          if (inst.chart) { try { inst.chart.remove(); } catch (_) {} }
          var chart = window.LightweightCharts.createChart(canvasEl, {
            width: canvasEl.clientWidth || 480,
            height: canvasEl.clientHeight || 320,
            layout: { background: { color: "#FFFEFA" }, textColor: "#3D4E46", fontFamily: "JetBrains Mono, monospace", fontSize: 11 },
            grid: { vertLines: { color: "#ECEAE2" }, horzLines: { color: "#ECEAE2" } },
            rightPriceScale: { borderColor: "#DFE5DA" },
            timeScale: { borderColor: "#DFE5DA", timeVisible: cfg.tf !== "1d", secondsVisible: false },
            crosshair: { mode: 0 }
          });
          var cs = chart.addCandlestickSeries({
            upColor: "#146C43", downColor: "#B4232C", borderVisible: false,
            wickUpColor: "#146C43", wickDownColor: "#B4232C"
          });
          var bars = d.candles.map(function (c) {
            return { time: c.time, open: c.open, high: c.high, low: c.low, close: c.close };
          });
          cs.setData(bars);
          var hasVol = d.candles.some(function (c) { return (c.volume || 0) > 0; });
          if (hasVol) {
            var vs = chart.addHistogramSeries({
              priceFormat: { type: "volume" }, priceScaleId: "",
              scaleMargins: { top: 0.82, bottom: 0 }
            });
            vs.setData(d.candles.map(function (c) {
              return { time: c.time, value: c.volume || 0, color: c.close >= c.open ? "rgba(20,108,67,0.22)" : "rgba(180,35,44,0.22)" };
            }));
            inst.vs = vs;
          }
          if (d.prev) {
            inst.prevLine = cs.createPriceLine({
              price: Number(d.prev), color: "#8C9A91", lineWidth: 1, lineStyle: 2,
              axisLabelVisible: true, title: "Prev"
            });
          }
          inst.chart = chart;
          inst.cs = cs;
          inst.candles = bars;
          inst.lastBar = bars[bars.length - 1];
          redrawOverlays();
          chart.timeScale().fitContent();
          updateHeader(d.ltp, d.prev, d.source, d.status, d.is_live);

          if (inst.ro) try { inst.ro.disconnect(); } catch (_) {}
          if (window.ResizeObserver) {
            inst.ro = new ResizeObserver(function () {
              if (inst.chart && canvasEl.clientWidth > 0) {
                inst.chart.applyOptions({ width: canvasEl.clientWidth, height: canvasEl.clientHeight });
              }
            });
            inst.ro.observe(canvasEl);
          }
          inst.timer = setTimeout(tickLoop, d.is_live ? 1000 : 12000);
        })
        .catch(function () {
          pillEl.textContent = "ERROR";
        });
    }

    symIn.addEventListener("change", function () {
      var v = symIn.value.trim().toUpperCase();
      if (!v) return;
      cfg.sym = v;
      symIn.value = v;
      persist();
      loadChart();
    });
    tfSel.addEventListener("change", function () {
      cfg.tf = tfSel.value;
      persist();
      loadChart();
    });
    addBtn.addEventListener("click", function () {
      var price = parseFloat(lvlIn.value);
      if (!Number.isFinite(price) || price <= 0) return;
      window.BMLIndicators.addLevel(cfg.sym, price, lblIn.value.trim() || "S/R");
      lvlIn.value = "";
      lblIn.value = "";
      redrawOverlays();
      renderSavedUi();
    });
    noteIn.addEventListener("change", function () {
      window.BMLIndicators.saveNote(cfg.sym, noteIn.value);
    });

    loadChart();
  }

  function rebuildGrid() {
    instances.forEach(function (inst) { inst.alive = false; });
    destroyAll();
    var grid = document.getElementById("mc-grid");
    grid.className = "mc-grid layout-" + state.layout;
    grid.innerHTML = "";
    for (var i = 0; i < state.layout; i++) mountPane(i);
    document.querySelectorAll("[data-layout]").forEach(function (b) {
      b.classList.toggle("on", Number(b.getAttribute("data-layout")) === state.layout);
    });
    document.querySelectorAll("[data-ind]").forEach(function (b) {
      b.classList.toggle("on", !!state.ind[b.getAttribute("data-ind")]);
    });
  }

  document.querySelectorAll("[data-layout]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      state.layout = Number(btn.getAttribute("data-layout")) || 4;
      persist();
      rebuildGrid();
    });
  });

  document.querySelectorAll("[data-ind]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var key = btn.getAttribute("data-ind");
      state.ind[key] = !state.ind[key];
      btn.classList.toggle("on", !!state.ind[key]);
      persist();
      instances.forEach(function (inst) { if (inst.redrawOverlays) inst.redrawOverlays(); });
    });
  });

  // Populate symbol datalist from /api/symbols
  var dl = document.createElement("datalist");
  dl.id = "mc-sym-list";
  document.body.appendChild(dl);
  fetch("/api/symbols").then(function (r) { return r.json(); }).then(function (d) {
    if (d && Array.isArray(d.symbols)) {
      dl.innerHTML = d.symbols.slice(0, 400).map(function (s) {
        return '<option value="' + s.symbol + '">' + (s.name || s.symbol) + "</option>";
      }).join("");
    }
  }).catch(function () {});

  rebuildGrid();
})();
