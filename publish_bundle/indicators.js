/* Bharat Market Lab — Shared Technical Indicators & Saved Drawings (localStorage).
 * Pure client-side computations over OHLCV candles:
 *   - EMA (9, 20, 50, 200)
 *   - CPR (Central Pivot Range: Pivot, BC, TC from prior IST session H/L/C)
 *   - Supertrend (period=10, mult=3)
 *   - RSI (14, Wilder's smoothing) + compact SVG strip renderer
 *   - Saved horizontal S/R price lines + per-symbol trade notes in localStorage
 */
(function (global) {
  "use strict";

  var STORAGE_KEY = "bml_chart_drawings_v1";

  function ema(candles, period) {
    if (!candles || candles.length < period) return [];
    var k = 2 / (period + 1);
    var sum = 0;
    for (var i = 0; i < period; i++) sum += Number(candles[i].close);
    var prev = sum / period;
    var out = [{ time: candles[period - 1].time, value: Number(prev.toFixed(2)) }];
    for (var j = period; j < candles.length; j++) {
      prev = Number(candles[j].close) * k + prev * (1 - k);
      out.push({ time: candles[j].time, value: Number(prev.toFixed(2)) });
    }
    return out;
  }

  function istDayKey(epochSec) {
    // Shift UTC epoch by +05:30 to group candles into IST trading sessions
    var d = new Date((Number(epochSec) + 19800) * 1000);
    return d.getUTCFullYear() + "-" + String(d.getUTCMonth() + 1).padStart(2, "0") + "-" + String(d.getUTCDate()).padStart(2, "0");
  }

  function cpr(candles) {
    if (!candles || candles.length < 4) return null;
    var byDay = {};
    var days = [];
    for (var i = 0; i < candles.length; i++) {
      var c = candles[i];
      var dk = istDayKey(c.time);
      if (!byDay[dk]) {
        byDay[dk] = { high: Number(c.high), low: Number(c.low), close: Number(c.close) };
        days.push(dk);
      } else {
        if (Number(c.high) > byDay[dk].high) byDay[dk].high = Number(c.high);
        if (Number(c.low) < byDay[dk].low) byDay[dk].low = Number(c.low);
        byDay[dk].close = Number(c.close);
      }
    }
    if (days.length < 2) return null;
    var prev = byDay[days[days.length - 2]];
    var pivot = (prev.high + prev.low + prev.close) / 3;
    var bc = (prev.high + prev.low) / 2;
    var tc = (pivot - bc) + pivot;
    var hi = Math.max(bc, tc);
    var lo = Math.min(bc, tc);
    return {
      day: days[days.length - 2],
      pivot: Number(pivot.toFixed(2)),
      tc: Number(hi.toFixed(2)),
      bc: Number(lo.toFixed(2)),
      width_pct: pivot > 0 ? Number(((hi - lo) / pivot * 100).toFixed(3)) : null
    };
  }

  function supertrend(candles, period, mult) {
    period = period || 10;
    mult = mult || 3;
    if (!candles || candles.length < period + 2) return { up: [], down: [] };
    var tr = [];
    for (var i = 0; i < candles.length; i++) {
      var h = Number(candles[i].high), l = Number(candles[i].low);
      if (i === 0) {
        tr.push(h - l);
      } else {
        var pc = Number(candles[i - 1].close);
        tr.push(Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc)));
      }
    }
    var atr = new Array(candles.length).fill(null);
    var sum = 0;
    for (var j = 0; j < period; j++) sum += tr[j];
    atr[period - 1] = sum / period;
    for (var k = period; k < candles.length; k++) {
      atr[k] = (atr[k - 1] * (period - 1) + tr[k]) / period;
    }

    var upper = new Array(candles.length).fill(null);
    var lower = new Array(candles.length).fill(null);
    var dir = new Array(candles.length).fill(1); // 1 = bull (green), -1 = bear (red)
    var up = [], down = [];

    for (var n = period - 1; n < candles.length; n++) {
      var hl2 = (Number(candles[n].high) + Number(candles[n].low)) / 2;
      var bu = hl2 + mult * atr[n];
      var bl = hl2 - mult * atr[n];
      if (n === period - 1) {
        upper[n] = bu;
        lower[n] = bl;
        dir[n] = 1;
      } else {
        var prevClose = Number(candles[n - 1].close);
        upper[n] = (bu < upper[n - 1] || prevClose > upper[n - 1]) ? bu : upper[n - 1];
        lower[n] = (bl > lower[n - 1] || prevClose < lower[n - 1]) ? bl : lower[n - 1];
        var curClose = Number(candles[n].close);
        if (dir[n - 1] === 1) {
          dir[n] = curClose < lower[n] ? -1 : 1;
        } else {
          dir[n] = curClose > upper[n] ? 1 : -1;
        }
      }
      if (dir[n] === 1) {
        up.push({ time: candles[n].time, value: Number(lower[n].toFixed(2)) });
      } else {
        down.push({ time: candles[n].time, value: Number(upper[n].toFixed(2)) });
      }
    }
    return { up: up, down: down, lastDir: dir[candles.length - 1] };
  }

  function rsi(candles, period) {
    period = period || 14;
    if (!candles || candles.length <= period) return [];
    var gains = 0, losses = 0;
    for (var i = 1; i <= period; i++) {
      var diff = Number(candles[i].close) - Number(candles[i - 1].close);
      if (diff >= 0) gains += diff; else losses -= diff;
    }
    var avgG = gains / period;
    var avgL = losses / period;
    var out = [];
    var rs0 = avgL === 0 ? 100 : 100 - 100 / (1 + avgG / avgL);
    out.push({ time: candles[period].time, value: Number(rs0.toFixed(2)) });
    for (var j = period + 1; j < candles.length; j++) {
      var d = Number(candles[j].close) - Number(candles[j - 1].close);
      var g = d > 0 ? d : 0;
      var l = d < 0 ? -d : 0;
      avgG = (avgG * (period - 1) + g) / period;
      avgL = (avgL * (period - 1) + l) / period;
      var val = avgL === 0 ? 100 : 100 - 100 / (1 + avgG / avgL);
      out.push({ time: candles[j].time, value: Number(val.toFixed(2)) });
    }
    return out;
  }

  function renderRsiSvg(svgEl, rsiData) {
    if (!svgEl) return;
    if (!rsiData || rsiData.length < 2) {
      svgEl.innerHTML = '<text x="10" y="34" fill="#53635A" font-size="11" font-family="Inter,sans-serif">Not enough bars for RSI(14)</text>';
      return;
    }
    var slice = rsiData.slice(-120);
    var W = 560, H = 64, padL = 6, padR = 38, padT = 6, padB = 6;
    var plotW = W - padL - padR, plotH = H - padT - padB;
    var yOf = function (v) { return padT + (1 - Math.max(0, Math.min(100, v)) / 100) * plotH; };
    var xOf = function (i) { return padL + (i / (slice.length - 1)) * plotW; };
    var pts = slice.map(function (p, i) { return xOf(i).toFixed(1) + "," + yOf(p.value).toFixed(1); }).join(" ");
    var last = slice[slice.length - 1].value;
    var col = last >= 70 ? "#B4232C" : (last <= 30 ? "#146C43" : "#0B4D38");
    svgEl.setAttribute("viewBox", "0 0 " + W + " " + H);
    svgEl.innerHTML =
      '<rect x="' + padL + '" y="' + yOf(70).toFixed(1) + '" width="' + plotW + '" height="' + (yOf(30) - yOf(70)).toFixed(1) + '" fill="#0B4D38" fill-opacity="0.06"/>' +
      '<line x1="' + padL + '" y1="' + yOf(70).toFixed(1) + '" x2="' + (W - padR) + '" y2="' + yOf(70).toFixed(1) + '" stroke="#B4232C" stroke-dasharray="3,3" stroke-opacity="0.55"/>' +
      '<line x1="' + padL + '" y1="' + yOf(50).toFixed(1) + '" x2="' + (W - padR) + '" y2="' + yOf(50).toFixed(1) + '" stroke="#DFE5DA"/>' +
      '<line x1="' + padL + '" y1="' + yOf(30).toFixed(1) + '" x2="' + (W - padR) + '" y2="' + yOf(30).toFixed(1) + '" stroke="#146C43" stroke-dasharray="3,3" stroke-opacity="0.55"/>' +
      '<polyline fill="none" stroke="' + col + '" stroke-width="1.6" points="' + pts + '"/>' +
      '<text x="' + (W - padR + 4) + '" y="' + (yOf(70) + 3).toFixed(1) + '" fill="#53635A" font-size="9" font-family="JetBrains Mono,monospace">70</text>' +
      '<text x="' + (W - padR + 4) + '" y="' + (yOf(30) + 3).toFixed(1) + '" fill="#53635A" font-size="9" font-family="JetBrains Mono,monospace">30</text>' +
      '<text x="' + (W - padR + 4) + '" y="' + (yOf(last) + 3).toFixed(1) + '" fill="' + col + '" font-size="10" font-weight="700" font-family="JetBrains Mono,monospace">' + last.toFixed(1) + '</text>';
  }

  /* ---------- Saved Drawings & Per-Symbol Notes (localStorage) ---------- */
  function _readStore() {
    try {
      var raw = global.localStorage && global.localStorage.getItem(STORAGE_KEY);
      return raw ? JSON.parse(raw) : {};
    } catch (_) {
      return {};
    }
  }

  function _writeStore(obj) {
    try {
      if (global.localStorage) global.localStorage.setItem(STORAGE_KEY, JSON.stringify(obj));
    } catch (_) {}
  }

  function getDrawingState(sym) {
    sym = String(sym || "").toUpperCase();
    var all = _readStore();
    var st = all[sym] || { levels: [], note: "" };
    if (!Array.isArray(st.levels)) st.levels = [];
    if (typeof st.note !== "string") st.note = "";
    return st;
  }

  function addLevel(sym, price, label) {
    sym = String(sym || "").toUpperCase();
    var p = Number(price);
    if (!sym || !Number.isFinite(p) || p <= 0) return getDrawingState(sym);
    var all = _readStore();
    var st = all[sym] || { levels: [], note: "" };
    if (!Array.isArray(st.levels)) st.levels = [];
    st.levels.push({
      id: Date.now() + "-" + Math.random().toString(36).slice(2, 6),
      price: Number(p.toFixed(2)),
      label: String(label || "S/R").slice(0, 24)
    });
    all[sym] = st;
    _writeStore(all);
    return st;
  }

  function removeLevel(sym, id) {
    sym = String(sym || "").toUpperCase();
    var all = _readStore();
    var st = all[sym] || { levels: [], note: "" };
    st.levels = (st.levels || []).filter(function (lv) { return lv.id !== id; });
    all[sym] = st;
    _writeStore(all);
    return st;
  }

  function clearLevels(sym) {
    sym = String(sym || "").toUpperCase();
    var all = _readStore();
    var st = all[sym] || { levels: [], note: "" };
    st.levels = [];
    all[sym] = st;
    _writeStore(all);
    return st;
  }

  function saveNote(sym, note) {
    sym = String(sym || "").toUpperCase();
    var all = _readStore();
    var st = all[sym] || { levels: [], note: "" };
    st.note = String(note || "").slice(0, 500);
    all[sym] = st;
    _writeStore(all);
    return st;
  }

  /* Helper: apply enabled overlays onto a LightweightCharts instance and return cleanup fn */
  var EMA_COLORS = { 9: "#0B4D38", 20: "#B58A4A", 50: "#1D4ED8", 200: "#7C3AED" };

  function applyOverlays(chart, candleSeries, candles, opts, sym) {
    var addedSeries = [];
    var addedLines = [];
    opts = opts || {};

    [9, 20, 50, 200].forEach(function (p) {
      if (!opts["ema" + p]) return;
      var data = ema(candles, p);
      if (!data.length) return;
      var s = chart.addLineSeries({
        color: EMA_COLORS[p],
        lineWidth: p === 200 ? 2 : 1.5,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
        title: "EMA " + p
      });
      s.setData(data);
      addedSeries.push(s);
    });

    if (opts.cpr) {
      var c = cpr(candles);
      if (c) {
        [
          { price: c.tc, title: "CPR TC", color: "#0B4D38", style: 2 },
          { price: c.pivot, title: "CPR P", color: "#B58A4A", style: 0 },
          { price: c.bc, title: "CPR BC", color: "#0B4D38", style: 2 }
        ].forEach(function (ln) {
          addedLines.push(candleSeries.createPriceLine({
            price: ln.price,
            color: ln.color,
            lineWidth: 1,
            lineStyle: ln.style,
            axisLabelVisible: true,
            title: ln.title
          }));
        });
      }
    }

    if (opts.supertrend) {
      var st = supertrend(candles, 10, 3);
      if (st.up.length) {
        var su = chart.addLineSeries({
          color: "#146C43",
          lineWidth: 2,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
          title: "ST+"
        });
        su.setData(st.up);
        addedSeries.push(su);
      }
      if (st.down.length) {
        var sd = chart.addLineSeries({
          color: "#B4232C",
          lineWidth: 2,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
          title: "ST-"
        });
        sd.setData(st.down);
        addedSeries.push(sd);
      }
    }

    if (sym) {
      var saved = getDrawingState(sym);
      saved.levels.forEach(function (lv) {
        addedLines.push(candleSeries.createPriceLine({
          price: lv.price,
          color: "#9A6700",
          lineWidth: 1.5,
          lineStyle: 0,
          axisLabelVisible: true,
          title: lv.label || "S/R"
        }));
      });
    }

    return function cleanup() {
      addedSeries.forEach(function (s) { try { chart.removeSeries(s); } catch (_) {} });
      addedLines.forEach(function (l) { try { candleSeries.removePriceLine(l); } catch (_) {} });
    };
  }

  global.BMLIndicators = {
    ema: ema,
    cpr: cpr,
    supertrend: supertrend,
    rsi: rsi,
    renderRsiSvg: renderRsiSvg,
    getDrawingState: getDrawingState,
    addLevel: addLevel,
    removeLevel: removeLevel,
    clearLevels: clearLevels,
    saveNote: saveNote,
    applyOverlays: applyOverlays
  };
})(window);
