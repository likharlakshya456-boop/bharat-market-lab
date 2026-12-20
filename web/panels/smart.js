/* Bharat Market Lab — smart panel module (shared by standalone /smart.html
 * and embedded /terminal.html shadow root without unsafe-eval). */
window.BML_PANELS = window.BML_PANELS || {};
window.BML_PANELS["smart"] = function (document) {
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const pc = (x, d = 2) => x == null ? "–" : (x > 0 ? "+" : "") + Number(x).toFixed(d) + "%";
const cssCol = v => (window.bmlCss ? window.bmlCss(v) : v);
const C = {
  get up() { return cssCol("var(--green)"); },
  get down() { return cssCol("var(--red)"); },
  get upL() { return cssCol("var(--green)"); },
  get downL() { return cssCol("var(--red)"); },
  get ink() { return cssCol("var(--ink)"); },
  get blue() { return cssCol("var(--forest)"); },
  get grid() { return cssCol("var(--panel-2)"); }
};
const NAMES = {NIFTY: "NIFTY", BANKNIFTY: "BANKNIFTY", SENSEX: "SENSEX"};
let D = null, BY = {}, PATHS = {}, IPATHS = {}, H = null, G = null;
const SM_REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const nowMin = () => Math.max(1, Math.min(375, Math.floor((Date.now() / 1000 + 19800) % 86400 / 60) - 555));

// ---------- ladder chart: each bar a column of short dashes up to its close ----------
function ladder(cv, bars, opt = {}) {
  const dpr = devicePixelRatio || 1, W = cv.clientWidth, Hh = cv.clientHeight;
  if (!W || !Hh) return;
  cv.width = W * dpr; cv.height = Hh * dpr;
  const x = cv.getContext("2d"); x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, W, Hh);
  if (!bars || bars.length < 2) return;
  const lo = Math.min(...bars.map(b => b[2])), hi = Math.max(...bars.map(b => b[1])), pad = (hi - lo) * .08 || 1;
  const Y = v => Hh - 3 - (v - (lo - pad)) / ((hi + pad) - (lo - pad)) * (Hh - 6);
  const n = bars.length, w = W / n, step = opt.step || 3, base = bars[0][0];
  bars.forEach((b, i) => {
    const up = b[3] >= base, top = Y(b[3]);
    x.fillStyle = up ? (b[3] >= b[0] ? C.up : cssCol("var(--green-100)")) : (b[3] < b[0] ? C.down : cssCol("var(--red)"));
    for (let y = Hh - 2; y > top; y -= step) x.fillRect(i * w + .5, y, Math.max(1, w - 1.2), 1.1);
  });
  const last = bars.at(-1)[3], ly = Y(last);
  x.strokeStyle = C.ink; x.setLineDash([2, 2]); x.lineWidth = 1; x.beginPath(); x.moveTo(0, ly); x.lineTo(W, ly); x.stroke(); x.setLineDash([]);
  return ly;
}

// ---------- index cards ----------
const IX_BAD = {stale: 1, invalid: 1, unavailable: 1, unverified: 1};
function ixNote(x) {
  const st = x && x.status;
  if (!st) return null;
  const a = x.age_sec != null ? x.age_sec : x.delay;
  const ago = a == null || !isFinite(a) ? "" : a < 60 ? Math.round(a) + "s" : a < 3600 ? Math.round(a / 60) + "m" : a < 86400 ? Math.round(a / 3600) + "h" : Math.round(a / 86400) + "d";
  if (st === "fresh") return (x.is_live || D.market !== "open") ? null : "not live";
  if (st === "closed") return "closed · last print";
  if (st === "delayed") return "delayed" + (ago ? " " + ago + " old" : "");
  if (st === "stale") return "STALE" + (ago ? " · " + ago + " old" : "") + " — not current";
  if (st === "unavailable") return "unavailable — no value";
  if (st === "invalid") return "invalid value — not shown";
  if (st === "unverified") return "unverified time";
  return String(st).toUpperCase();
}
function cards() {
  $("cards").innerHTML = ["NIFTY", "BANKNIFTY", "SENSEX"].map(k => {
    const x = (D.indices || {})[k];
    if (!x || x.ltp == null || IX_BAD[x.status]) {
      const why = x ? (ixNote(x) || "no value in this cycle") : "no data for this index";
      return `<div class="icard stale" data-k="i:${k}" data-v="" aria-label="${NAMES[k]} index: ${esc(why)}"><canvas id="ic_${k}"></canvas>
        <div class="lab"><b>${NAMES[k]} INDEX</b><br><span class="istat bad">${esc(why)}</span></div>
        <div class="px" style="opacity:.65">—</div></div>`;
    }
    const r = x.read || {}, st = r.struct, ob = r.ob, liq = r.liq || {};
    const exp = x.expiry ? new Date(x.expiry + "T00:00:00").toLocaleDateString("en-GB", {day: "2-digit", month: "short"}).toUpperCase() : "–";
    const note = ixNote(x);
    const bad = !!IX_BAD[x.status];
    return `<div class="icard ${x.pct < 0 ? "neg" : ""}${bad ? " stale" : ""}" data-k="i:${k}" data-v="${x.ltp}" tabindex="0" role="button" aria-label="${NAMES[k]} index chart" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();openChart('${k}',this)}" onclick="openChart('${k}',this)"><canvas id="ic_${k}"></canvas>
      <div class="lab"><b>${NAMES[k]} INDEX</b><span class="${x.pct >= 0 ? "up" : "down"}">${pc(x.pct)}</span>${note ? ` <span class="istat${bad ? " bad" : ""}">· ${esc(note)}</span>` : ""}<br>${st ? `<span class="tag ${st.dir} ${st.type === "CHoCH" ? "choch" : ""}">${st.type} ${st.dir === "bull" ? "↑" : "↓"}</span>` : ""}</div>
      <div class="px" style="position:absolute;right:0;top:22px;background:var(--ink);color:var(--bg);font-size:10.5px;font-weight:700;padding:1px 5px;z-index:2">${Number(x.ltp).toLocaleString("en-IN", {minimumFractionDigits: 2})} ◂</div>
      <div class="foot"><span><span class="muted">OB</span> <b>${ob ? Math.abs(ob.dist_pct) + "% " + (ob.dist_pct < 0 ? "below" : "above") : "–"}</b><br><span class="muted">LIQ</span> <b>${liq.swept && liq.swept.length ? liq.swept.join(", ") + " swept" : "not swept"}</b></span><span class="exp">${exp}</span></div></div>`;
  }).join("");
  ["NIFTY", "BANKNIFTY", "SENSEX"].forEach(k => { const x = (D.indices || {})[k]; if (x && !IX_BAD[x.status] && x.ltp != null && x.bars) ladder($("ic_" + k), x.bars, {step: 3}); });
}

// ---------- geometry of the stage ----------
const yScale = v => Math.sign(v) * Math.log1p(Math.abs(v) / .12);
function geometry() {
  const st = $("stage"), W = st.clientWidth, Hs = st.clientHeight;
  const tilesW = Math.round(W * .37), wfW = Math.round(W * .065), gap = Math.round(W * .07);
  const chartR = W - tilesW - gap - wfW, beadsH = 84;
  const CH = 118, L = CH + 34, T = beadsH + 16, B = Hs - 18;      // sector chips get their own column on the left
  // the axis follows the day: as far up and down as the stocks went (outliers clipped), zero where it falls
  const vals = D.stocks.map(s => s.from_open).sort((a, b) => a - b), q = f => vals[Math.floor(f * (vals.length - 1))];
  const hiV = Math.max(.4, Math.min(8, q(.985))), loV = Math.min(-.4, Math.max(-8, q(.015)));
  const tTop = yScale(hiV), tBot = yScale(loV), lim = Math.max(hiV, -loV);
  const Y = v => T + (tTop - yScale(Math.max(loV, Math.min(hiV, v)))) / (tTop - tBot) * (B - T);
  const nm = nowMin(), X = m => L + m / nm * (chartR - L);
  return {W, Hs, L, CH, T, B, chartR, wfL: chartR, wfR: chartR + wfW, tilesL: W - tilesW, tilesW, beadsH, Y, X, lim, hiV, loV, nm};
}

// ---------- tiles ----------
const COLS = [[13, 20], [8, 12], [4, 7], [1, 3]];
function tileHTML(s, big) {
  if (!s) return `<div class="tile" style="visibility:hidden"></div>`;
  const r = s.read || {}, st = r.struct, side = s.side;
  const stars = Math.max(1, Math.min(5, Math.ceil(Math.abs(s.disp) / 0.8)));
  const tag = st ? `<span class="tag ${st.dir} ${st.type === "CHoCH" ? "choch" : ""}">${st.type} ${st.dir === "bull" ? "↑" : "↓"}</span>` : "";
  const det = big ? `<div class="det">ST ${st ? `<b class="${st.dir === "bull" ? "up" : "down"}">${st.type} ${st.dir === "bull" ? "↑" : "↓"}</b> ${st.time}` : "–"}${r.ob ? `<br>OB ${Math.abs(r.ob.dist_pct)}% ${r.ob.dist_pct < 0 ? "below" : "above"}` : ""}${r.fvg ? `<br>FVG ${Math.abs(r.fvg.dist_pct)}% ${r.fvg.dist_pct < 0 ? "below" : "above"}` : ""}<br>LIQ ${s.liq && s.liq.length ? `<span style="color:var(--gold)">${s.liq.join(" + ")} swept</span>` : "not swept"}</div>` : "";
  return `<div class="tile ${side} ${big ? "big" : ""}" data-s="${s.sym}" data-k="t:${s.sym}" data-v="${s.ltp}" tabindex="0" role="button" aria-label="${esc(s.sym)}, ${side === "bull" ? "bullish" : "bearish"} rank ${s.rank}, ${pc(s.pct)}. Press Enter to open chart.">
    <canvas></canvas><div class="lab">${big ? `<span class="logo" style="color:${side === "bull" ? "var(--up)" : "var(--down)"}">${esc(s.sym[0])}</span>` : ""}<b style="display:inline">${esc(s.sym)}</b><br><span class="${s.pct >= 0 ? "up" : "down"}">${pc(s.pct)}</span>${big ? `<br><span class="stars ${side === "bull" ? "up" : "down"}">${"●".repeat(stars)}<span style="opacity:.25">${"●".repeat(5 - stars)}</span></span>` : `<br>${tag}`}</div>
    <span class="rk ${side === "bull" ? "up" : "down"}">${String(s.rank).padStart(2, "0")}</span>${big || s.rank <= 7 ? `<span class="px" ${big ? 'style="bottom:46%"' : ""}>${s.ltp.toLocaleString("en-IN", {minimumFractionDigits: 2})}</span>` : ""}${det}</div>`;
}
function tiles() {
  const g = G, half = (g.Hs - 6) / 2;
  $("tiles").style.width = g.tilesW + "px";
  const widths = [1, 1.05, 1.25, 1.6], tot = widths.reduce((a, b) => a + b);
  for (const [side, el, list] of [["bull", $("hbull"), D.bull], ["bear", $("hbear"), D.bear]]) {
    el.style.top = (side === "bull" ? 0 : half + 6) + "px"; el.style.height = half + "px";
    el.innerHTML = COLS.map(([a, b], i) => {
      let ranks = []; for (let r = a; r <= b; r++) ranks.push(r);
      if (side === "bear") ranks.reverse();       // the weakest sit at the bottom, mirroring the strongest at the top
      return `<div class="col" style="width:${widths[i] / tot * 100}%">${ranks.map(r => tileHTML(BY[list[r - 1]], i === 3)).join("")}</div>`;
    }).join("");
  }
  document.querySelectorAll(".tile[data-s]").forEach(t => {
    const s = BY[t.dataset.s];
    ladder(t.querySelector("canvas"), s && s.bars ? s.bars.slice(-36) : null, {step: t.classList.contains("big") ? 3 : 2.5});
    t.onmouseenter = e => setH({type: "stock", key: t.dataset.s}, e);
    t.onmousemove = e => tip(BY[t.dataset.s], e);
    t.onmouseleave = () => setH(null);
    t.onclick = () => openChart(t.dataset.s, t);
    t.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openChart(t.dataset.s, t); } };
  });
}

// ---------- sector chips ----------
function chips() {
  const g = G;
  $("chips").style.left = "0px"; $("chips").style.top = g.T + "px"; $("chips").style.height = (g.B - g.T) + "px"; $("chips").style.width = g.CH + "px";
  const secs = D.sectors, room = Math.max(4, Math.floor((g.B - g.T + 2) / 21));
  $("chips").innerHTML = secs.slice(0, room).map(s => `<div class="chip" data-sec="${esc(s.name)}"><div class="h"><span>${esc(s.name)}</span><span class="${s.pct >= 0 ? "up" : "down"}">${pc(s.pct)}</span></div>
    <div class="seg">${"<i></i>".repeat(Math.min(s.up, 24))}${'<i class="d"></i>'.repeat(Math.min(s.down, 24))}</div></div>`).join("");
  document.querySelectorAll(".chip").forEach(c => {
    c.onmouseenter = () => setH({type: "sector", key: c.dataset.sec});
    c.onmouseleave = () => setH(null);
  });
}

// ---------- smooth moves between refreshes: values glide from the old reading to the new one ----------
let PREV = {}, ANIM = {t0: 0, from: {}};
const ease = t => 1 - Math.pow(1 - t, 3);
function animK() { return Math.min(1, (performance.now() - ANIM.t0) / 650); }
function FO(s) { const f = ANIM.from[s.sym]; if (!f) return s.from_open; const k = ease(animK()); return f[0] + (s.from_open - f[0]) * k; }
function DP(s) { const f = ANIM.from[s.sym]; if (!f) return s.disp; const k = ease(animK()); return f[1] + (s.disp - f[1]) * k; }
function animate() {
  if (SM_REDUCED) { PREV = Object.fromEntries(D.stocks.map(x => [x.sym, [x.from_open, x.disp]])); ANIM.from = {}; draw(); beads(); return; }
  ANIM.t0 = performance.now(); ANIM.from = PREV;
  const step = () => { draw(); beads(); if (animK() < 1) requestAnimationFrame(step); };
  requestAnimationFrame(step);
}
// ---------- the big canvas: lines, waterfall, connectors, zero line ----------
const matches = s => !H || (H.type === "stock" ? s.sym === H.key : s.sector === H.key);
let PTS = {}, ROWS = [], CONN = [];
function smoothPath(x, pts) {
  if (pts.length < 2) return;
  x.moveTo(pts[0][0], pts[0][1]);
  for (let i = 1; i < pts.length - 1; i++) { const mx = (pts[i][0] + pts[i + 1][0]) / 2, my = (pts[i][1] + pts[i + 1][1]) / 2; x.quadraticCurveTo(pts[i][0], pts[i][1], mx, my); }
  x.lineTo(pts.at(-1)[0], pts.at(-1)[1]);
}
function draw() {
  if (!D || !G) return;
  const g = G, cv = $("bg"), dpr = devicePixelRatio || 1;
  cv.width = g.W * dpr; cv.height = g.Hs * dpr;
  const x = cv.getContext("2d"); x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, g.W, g.Hs);
  const y0 = g.Y(0);
  // axis and grid
  x.font = "10px JetBrains Mono"; x.fillStyle = cssCol("var(--soft)"); x.strokeStyle = C.grid; x.lineWidth = 1;
  [5, 3, 2, 1, .5, .2, 0, -.2, -.5, -.75, -1, -1.5, -2, -3, -5].filter(v => v <= g.hiV + 1e-9 && v >= g.loV - 1e-9).forEach(v => {
    const y = g.Y(v); x.beginPath(); x.moveTo(g.L, y); x.lineTo(g.chartR, y); x.stroke(); x.fillText((v > 0 ? "+" : "") + v, g.CH + 6, y + 3);
  });
  for (let m = 45; m < g.nm; m += 60) { const xx = g.X(m); x.beginPath(); x.moveTo(xx, g.T); x.lineTo(xx, g.B); x.stroke(); }
  [["09:15", 0], ["10:00", 45], ["11:00", 105], ["12:00", 165], ["13:00", 225], ["14:00", 285], ["15:00", 345]].forEach(([t, m]) => { if (m < g.nm - 20) x.fillText(t, g.X(m) - 14, g.Hs - 4); });
  const tnow = new Date().toLocaleTimeString("en-GB", {timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit"});
  if (Math.abs(g.chartR - 16 - (g.X(345) - 14)) > 48) { x.fillStyle = C.ink; x.fillText(tnow, g.chartR - 16, g.Hs - 4); }
  // side bar: green above zero, red below
  x.fillStyle = C.up; x.fillRect(g.L - 6, g.T, 2, y0 - g.T); x.fillStyle = C.down; x.fillRect(g.L - 6, y0, 2, g.B - y0);
  // stock lines
  PTS = {};
  const ordered = D.stocks.slice().sort((a, b) => (matches(a) ? 1 : 0) - (matches(b) ? 1 : 0));
  for (const s of ordered) {
    const p = s.path || [];
    if (p.length < 2) continue;
    const pts = []; for (let i = 0; i < p.length; i += 3) pts.push([g.X(p[i][0]), g.Y(p[i][1])]);
    pts.push([g.X(p.at(-1)[0]), g.Y(FO(s))]);
    PTS[s.sym] = pts;
    const strong = s.rank <= 20, up = FO(s) >= 0, m = matches(s);
    if (H && !m) { x.strokeStyle = up ? "rgba(47,158,95,.08)" : "rgba(214,69,93,.08)"; x.lineWidth = 1; }
    else if (H && H.type === "stock") { x.strokeStyle = C.ink; x.lineWidth = 2.6; }
    else if (H) { x.strokeStyle = up ? C.up : C.down; x.lineWidth = 1.8; }
    else { x.strokeStyle = up ? (strong ? "rgba(47,158,95,.9)" : "rgba(47,158,95,.28)") : (strong ? "rgba(214,69,93,.9)" : "rgba(214,69,93,.28)"); x.lineWidth = strong ? 1.4 : 1; }
    x.beginPath(); smoothPath(x, pts); x.stroke();
    if ((strong && !H) || (H && m)) {
      x.fillStyle = H && H.type === "stock" ? C.ink : up ? C.up : C.down;
      ((s.read || {}).ev || []).forEach(([mm]) => { if (mm <= g.nm) { const yy = g.Y(valAt(p, mm)); x.beginPath(); x.arc(g.X(mm), yy, 2.4, 0, 7); x.fill(); } });
    }
  }
  // indices, dashed
  x.setLineDash([5, 4]); x.lineWidth = 1.5;
  for (const k of ["SENSEX", "NIFTY", "BANKNIFTY"]) {
    const i = D.indices[k]; if (!i || !i.path || i.path.length < 2) continue;
    const pts = []; for (let j = 0; j < i.path.length; j += 3) pts.push([g.X(i.path[j][0]), g.Y(i.path[j][1])]);
    x.strokeStyle = H ? "rgba(59,91,219,.25)" : C.blue; x.beginPath(); smoothPath(x, pts); x.stroke();
    const lp = pts.at(-1); x.setLineDash([]); x.font = "700 9.5px JetBrains Mono"; const tw = x.measureText(k).width;
    x.fillStyle = cssCol("var(--panel)"); x.fillRect(lp[0] - tw - 10, lp[1] - 7, tw + 6, 13); x.fillStyle = C.blue; x.fillText(k, lp[0] - tw - 7, lp[1] + 3); x.setLineDash([5, 4]);
  }
  x.setLineDash([]);
  // waterfall: every stock now, strongest at the top; positives fill down to the zero line
  const bull = D.bull.map(s => BY[s]).filter(Boolean), bear = D.bear.map(s => BY[s]).filter(Boolean).reverse();
  const rows = [], wfW = g.wfR - g.wfL - 4;
  const mxd = Math.max(1, ...D.stocks.map(s => Math.abs(DP(s))));
  bull.forEach((s, i) => rows.push({s, y: g.T + (i + .5) * (y0 - g.T) / bull.length, h: (y0 - g.T) / bull.length}));
  bear.forEach((s, i) => rows.push({s, y: y0 + (i + .5) * (g.B - y0) / bear.length, h: (g.B - y0) / bear.length}));
  ROWS = rows;
  for (const r of rows) {
    const s = r.s, up = s.side === "bull", strong = s.rank <= 20, m = matches(s);
    const len = Math.max(3, Math.abs(DP(s)) / mxd * wfW);
    x.fillStyle = H && H.type === "stock" && m ? C.ink : H && !m ? (up ? "rgba(47,158,95,.12)" : "rgba(214,69,93,.12)") : up ? (strong ? C.up : C.upL) : (strong ? C.down : C.downL);
    x.fillRect(g.wfL + 2, r.y - Math.max(.6, r.h * .35), len, Math.max(1.2, r.h * .7));
  }
  // brackets round the 20 strongest and the 20 weakest
  const brk = (a, b) => { const yA = a.y - a.h / 2 - 2, yB = b.y + b.h / 2 + 2; x.strokeStyle = C.ink; x.lineWidth = 1.5;
    [[g.wfL, 1], [g.wfR, -1]].forEach(([xx, d]) => { x.beginPath(); x.moveTo(xx + d * 6, yA); x.lineTo(xx, yA); x.lineTo(xx, yB); x.lineTo(xx + d * 6, yB); x.stroke(); }); };
  if (bull.length) brk(rows[0], rows[Math.min(19, bull.length - 1)]);
  if (bear.length) brk(rows[rows.length - Math.min(20, bear.length)], rows[rows.length - 1]);
  x.font = "9.5px JetBrains Mono"; x.fillStyle = cssCol("var(--soft)");
  x.textAlign = "right"; x.fillText(String(bull.length), g.wfL - 6, g.T - 4);
  x.textAlign = "left"; x.fillText(String(bear.length), g.wfL + 2, g.B + 11);
  // connectors: only draw when hovering/filtering so the default view stays clean and uncrossed
  CONN = [];
  const st = $("stage").getBoundingClientRect();
  for (const r of rows) {
    if (r.s.rank > 20) continue;
    const t = document.querySelector(`.tile[data-s="${CSS.escape(r.s.sym)}"]`); if (!t) continue;
    const b = t.getBoundingClientRect(), tx = g.tilesL - 2, ty = b.top - st.top + b.height / 2;
    const m = matches(r.s), sel = H && H.type === "stock" && m;
    const sx = g.wfR, cx = (sx + tx) / 2;
    CONN.push({sym: r.s.sym, side: r.s.side, rank: r.s.rank, sx, sy: r.y, cx, tx, ty});
    if (!H || !m) continue;
    x.strokeStyle = sel ? C.ink : r.s.side === "bull" ? C.up : C.down; x.lineWidth = sel ? 2 : 1.2;
    x.setLineDash(sel ? [] : [4, 3]);
    x.beginPath(); x.moveTo(sx, r.y); x.bezierCurveTo(cx, r.y, cx, ty, tx, ty); x.stroke();
  }
  x.setLineDash([]);
  // the zero line: across the chart, then an S-curve to the gap between the bullish and bearish tiles
  const divY = (g.Hs) / 2;
  x.strokeStyle = cssCol("var(--forest)"); x.lineWidth = 1.6; x.beginPath(); x.moveTo(g.L, y0); x.lineTo(g.wfR, y0);
  const cx = (g.wfR + g.tilesL) / 2; x.bezierCurveTo(cx, y0, cx, divY, g.tilesL, divY); x.lineTo(g.W, divY); x.stroke();
  [[g.X(Math.min(g.nm * .55, 200)), y0], [g.wfL, y0], [g.wfR, y0], [g.tilesL, divY]].forEach(([a, b]) => { x.fillStyle = cssCol("var(--forest)"); x.beginPath(); x.arc(a, b, 3, 0, 7); x.fill(); });
  // the hovered stock's own connector, even when it is not in the top 20
  if (H && H.type === "stock") {
    const r = rows.find(r => r.s.sym === H.key);
    if (r) { x.fillStyle = C.ink; x.fillRect(g.wfL + 2, r.y - 1.5, Math.max(4, Math.abs(DP(r.s)) / mxd * wfW), 3); }
  }
}
function valAt(p, m) { let v = 0; for (const q of p) { if (q[0] <= m) v = q[1]; else break; } return v; }

// ---------- beads ----------
let BEADS = [];
function beads() {
  const g = G, cv = $("beads"), W = g.wfR, Hb = g.beadsH, dpr = devicePixelRatio || 1;
  cv.style.width = W + "px"; cv.width = W * dpr; cv.height = Hb * dpr;
  const x = cv.getContext("2d"); x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, W, Hb);
  const L = 20, R = W - 22, ax = Hb - 26, lim = 4;
  const X = v => { const c = Math.max(-lim, Math.min(lim, v)); return L + (c + lim) / (2 * lim) * (R - L); };
  x.strokeStyle = cssCol("var(--input-border)"); x.lineWidth = 1; x.beginPath(); x.moveTo(L, ax); x.lineTo(R, ax); x.stroke();
  x.beginPath(); x.moveTo(X(0), 4); x.lineTo(X(0), Hb); x.stroke();
  x.fillStyle = cssCol("var(--soft)"); x.font = "9px JetBrains Mono"; x.fillText("-4%", 0, ax + 3); x.fillText("+4%", R + 3, ax + 3);
  for (let v = -3; v <= 3; v++) if (v) { x.beginPath(); x.moveTo(X(v), ax - 3); x.lineTo(X(v), ax + 3); x.stroke(); }
  BEADS = [];
  const stack = {};
  const list = D.stocks.slice().sort((a, b) => Math.abs(FO(a)) - Math.abs(FO(b)));
  for (const s of list) {
    const bx = Math.round(X(FO(s)) / 6) * 6, k = stack[bx] = (stack[bx] || 0) + 1, up = FO(s) >= 0;
    const by = up ? ax - 6 - (k - 1) * 6 : ax + 6 + (k - 1) * 6;
    if (by < 2 || by > Hb - 2) continue;
    const m = matches(s);
    if (s.trail != null && Math.abs(s.trail - FO(s)) > .15 && (!H || m)) {
      const tx = X(s.trail), gr = x.createLinearGradient(tx, 0, bx, 0);
      gr.addColorStop(0, up ? "rgba(47,158,95,0)" : "rgba(214,69,93,0)"); gr.addColorStop(1, up ? "rgba(47,158,95,.35)" : "rgba(214,69,93,.35)");
      x.strokeStyle = gr; x.lineWidth = 3; x.beginPath(); x.moveTo(tx, by); x.lineTo(bx, by); x.stroke();
    }
    x.fillStyle = H && !m ? (up ? "rgba(47,158,95,.15)" : "rgba(214,69,93,.15)") : H && H.type === "stock" ? C.ink : up ? C.up : C.down;
    x.beginPath(); x.arc(bx, by, H && H.type === "stock" && m ? 4.5 : 2.6, 0, 7); x.fill();
    BEADS.push({s, x: bx, y: by});
    if (H && H.type === "stock" && m) { x.font = "700 10px JetBrains Mono"; x.fillStyle = C.ink; const t = `${s.sym} ${pc(FO(s))}`; x.fillText(t, Math.min(R - 90, bx - 30), up ? by - 8 : by + 16); }
  }
  // extremes circled, indices as dots, leading / lagging sector as diamonds
  const ext = [BY[D.bull[0]], BY[D.bear[0]]].filter(Boolean);
  ext.forEach(s => { const b = BEADS.find(q => q.s === s); if (b) { x.strokeStyle = s.side === "bull" ? C.up : C.down; x.lineWidth = 2; x.beginPath(); x.arc(b.x, b.y, 6, 0, 7); x.stroke(); } });
  ["NIFTY", "BANKNIFTY", "SENSEX"].forEach(k => { const i = D.indices[k]; if (i) { x.fillStyle = C.ink; x.beginPath(); x.arc(X(i.from_open), ax, 3, 0, 7); x.fill(); } });
  const real = D.sectors.filter(s => s.name !== "OTHERS" && s.n >= 3), lead = real[0], lag = real.at(-1);
  const dia = (s, el, txt, arrow) => {
    if (!s) return; const xx = X(s.pct);
    x.fillStyle = C.ink; x.beginPath(); x.moveTo(xx, ax - 5); x.lineTo(xx + 5, ax); x.lineTo(xx, ax + 5); x.lineTo(xx - 5, ax); x.fill();
    x.setLineDash([2, 2]); x.strokeStyle = cssCol("var(--soft)"); x.beginPath(); x.moveTo(xx, ax - 6); x.lineTo(xx, 14); x.stroke(); x.setLineDash([]);
    el.style.left = Math.max(0, Math.min(W - 250, xx - 120)) + "px"; el.style.top = "0px";
    el.innerHTML = `${txt} <b>${esc(s.name)}</b> <span class="${s.pct >= 0 ? "up" : "down"}">${pc(s.pct)}</span> ${arrow}`;
  };
  dia(lag, $("lagl"), "LAGGING SECTOR", '<span class="down">↘</span>'); dia(lead, $("leadl"), '<span class="up">↗</span> LEADING SECTOR', "");
  $("counts").style.left = (W + 6) + "px";
}

// ---------- hover: one stock or one sector ----------
function setH(h, e) {
  const same = JSON.stringify(h) === JSON.stringify(H);
  H = h;
  if (!h) $("tip").style.display = "none";
  if (same) return;
  document.querySelectorAll(".tile[data-s]").forEach(t => { const s = BY[t.dataset.s]; t.classList.toggle("dim", !!h && !(s && matches(s))); t.classList.toggle("hl", !!h && h.type === "stock" && s && s.sym === h.key); });
  document.querySelectorAll(".chip").forEach(c => { c.classList.toggle("on", !!h && h.type === "sector" && c.dataset.sec === h.key); c.classList.toggle("dim", !!h && h.type === "sector" && c.dataset.sec !== h.key); });
  draw(); beads();
}
function tip(s, e) {
  if (!s) return;
  const t = $("tip"); t.style.display = "block";
  t.style.left = Math.min(innerWidth - 240, e.clientX + 14) + "px"; t.style.top = Math.min(innerHeight - 120, e.clientY + 14) + "px";
  const st = (s.read || {}).struct;
  t.innerHTML = `<b>${esc(s.sym)}</b> <span class="muted">· ${esc(s.sector)}</span><br>₹${s.ltp.toLocaleString("en-IN", {minimumFractionDigits: 2})} · <span class="${s.pct >= 0 ? "up" : "down"}">${pc(s.pct)}</span><br>
    DISPLACEMENT ${s.disp > 0 ? "+" : ""}${s.disp.toFixed(2)} · ${s.side === "bull" ? "BULLISH" : "BEARISH"} #${s.rank}<br>FROM THE OPEN ${pc(s.from_open)}<br>STRUCTURE ${st ? `<b class="${st.dir === "bull" ? "up" : "down"}" style="font:700 10.5px JetBrains Mono">${st.type} ${st.dir === "bull" ? "↑" : "↓"} ${st.time}</b>` : "–"}`;
}
function nearestLine(mx, my) {
  let best = null, bd = 9;
  for (const [sym, pts] of Object.entries(PTS)) for (const p of pts) { if (Math.abs(p[0] - mx) > 7) continue; const d = Math.abs(p[1] - my); if (d < bd) { bd = d; best = sym; } }
  return best;
}
$("stage").addEventListener("mousemove", e => {
  if (e.target.closest(".tile") || e.target.closest(".chip")) return;
  const st = $("stage").getBoundingClientRect(), mx = e.clientX - st.left, my = e.clientY - st.top, g = G; if (!g) return;
  let sym = null;
  if (my < g.beadsH && mx < g.wfR) { let bd = 8; BEADS.forEach(b => { const d = Math.hypot(b.x - mx, b.y - my); if (d < bd) { bd = d; sym = b.s.sym; } }); }
  else if (mx >= g.wfL && mx <= g.wfR) { const r = ROWS.find(r => Math.abs(r.y - my) <= Math.max(2, r.h / 2)); sym = r && r.s.sym; }
  else if (mx < g.chartR && mx > g.L) sym = nearestLine(mx, my);
  if (sym) { setH({type: "stock", key: sym}); tip(BY[sym], e); } else if (H && H.type === "stock") setH(null);
});
$("stage").addEventListener("mouseleave", () => setH(null));
$("stage").addEventListener("click", e => { if (e.target.closest(".tile") || e.target.closest(".chip")) return; if (H && H.type === "stock") openChart(H.key); });

// ---------- data ----------
const SEEN = {};
function flash() {
  document.querySelectorAll("[data-k]").forEach(el => { const k = el.dataset.k, v = +el.dataset.v; if (k in SEEN && SEEN[k] !== v) { el.classList.remove("flash-up", "flash-down"); void el.offsetWidth; el.classList.add(v > SEEN[k] ? "flash-up" : "flash-down"); } SEEN[k] = v; });
}
function render() {
  if (!D || !D.stocks || !D.stocks.length) return;
  G = geometry(); BY = Object.fromEntries(D.stocks.map(s => [s.sym, s]));
  $("nb").textContent = D.bull.length; $("nr").textContent = D.bear.length;
  cards(); tiles(); chips(); flash();
  animate();
  PREV = Object.fromEntries(D.stocks.map(x => [x.sym, [x.from_open, x.disp]]));
  if (H && H.type === "stock") setH({...H});
}
// ---------- polling: compact routine refresh, paths resync every 5 min ----------
// Routine polls use /api/sm/live?smart=1&paths=0 (~155 KB raw / ~49 KB gzipped
// for the full universe, vs ~5.3 MB before). Only the top tiles and indices
// carry downsampled intraday paths, and only on the resync request. Symbol
// chart/history detail is fetched lazily by loadChart() when a chart opens.
// Hidden tabs make no requests; failures back off 12s -> 24s -> ... capped at
// 120s and reset on success. One request is ever in flight (AbortController).
const SM_POLL_OPEN_MS = 12000, SM_POLL_CLOSED_MS = 60000, SM_PATHS_RESYNC_MS = 300000, SM_BACKOFF_MAX_MS = 120000;
let SM_TIMER = null, SM_BUSY = false, SM_FAIL = 0, SM_LAST_PATHS = 0, SM_FOCUS_EL = null;
function normalizeSmart(nd) {
  if (!nd || !nd.smart || !Array.isArray(nd.stocks) || !nd.stocks.length || Array.isArray(nd.stocks[0])) {
    if (!nd || !nd.smart) return nd;
  }
  const names = nd.sector_names || [], reads = nd.reads || {};
  const stocks = nd.stocks.map(r => ({sym: r[0], sector: names[r[1]] || "OTHERS", ltp: r[2], pct: r[3],
    from_open: r[4], disp: r[5], side: r[6] === 1 ? "bull" : r[6] === -1 ? "bear" : "",
    rank: r[7], trail: r[8], liq: r[9] || [], read: reads[r[0]] || null, path: null}));
  nd.stocks = stocks;
  nd.bull = stocks.filter(s => s.side === "bull").sort((a, b) => a.rank - b.rank).map(s => s.sym);
  nd.bear = stocks.filter(s => s.side === "bear").sort((a, b) => a.rank - b.rank).map(s => s.sym);
  return nd;
}
function smIstTime(iso) {
  const d = new Date(iso);   // server stamps carry an explicit UTC offset; format in IST, never relabel
  return isNaN(d) ? "–" : d.toLocaleTimeString("en-GB", {timeZone: "Asia/Kolkata", hour12: false});
}
function smStatus(kind, text) {
  const live = $("live"), retry = $("sm-retry");
  const pulsing = kind === "live";
  live.innerHTML = `<span class="dot${pulsing ? "" : " off"}" aria-hidden="true"></span>${esc(text)}`;
  if (retry) retry.hidden = !(kind === "unavailable" || kind === "warming");
}
function smRetry() { SM_FAIL = 0; SM_LAST_PATHS = 0; clearTimeout(SM_TIMER); load(); }
function smBaseDelay() { return D && D.market === "open" ? SM_POLL_OPEN_MS : SM_POLL_CLOSED_MS; }
function smSchedule() {
  clearTimeout(SM_TIMER);
  if (document.hidden) return;
  const delay = SM_FAIL ? Math.min(SM_BACKOFF_MAX_MS, smBaseDelay() * Math.pow(2, SM_FAIL)) : smBaseDelay();
  SM_TIMER = setTimeout(load, delay);
}
async function load() {
  if (SM_BUSY) return;
  if (document.hidden) { smSchedule(); return; }
  SM_BUSY = true;
  const ctl = ("AbortController" in window) ? new AbortController() : null;
  const killer = ctl ? setTimeout(() => ctl.abort(), 20000) : null;
  try {
    const wantPaths = !SM_LAST_PATHS || Date.now() - SM_LAST_PATHS > SM_PATHS_RESYNC_MS;
    const url = wantPaths ? "/api/sm/live?smart=1&paths=1" : "/api/sm/live?smart=1&paths=0";
    const res = await fetch(url, {cache: "no-store", signal: ctl ? ctl.signal : undefined});
    if (!res.ok) throw new Error("HTTP " + res.status);
    let nd = await res.json();
    if (!nd || !nd.stocks || !nd.stocks.length) {
      $("sm-empty").hidden = false;
      smStatus("warming", D ? "UNAVAILABLE · no data in the latest refresh" : "WARMING UP · waiting for the first feed cycle");
      return;
    }
    SM_FAIL = 0;
    if (wantPaths) SM_LAST_PATHS = Date.now();
    nd = normalizeSmart(nd);
    if (nd.paths) for (const k of Object.keys(nd.paths)) {
      if (nd.indices && nd.indices[k]) IPATHS[k] = nd.paths[k]; else PATHS[k] = nd.paths[k];
    }
    const m = nowMin();
    nd.stocks.forEach(s => { const p = (PATHS[s.sym] = PATHS[s.sym] || []); if (p.length && p.at(-1)[0] >= m) p[p.length - 1] = [p.at(-1)[0], s.from_open]; else p.push([m, s.from_open]); s.path = p; });
    Object.entries(nd.indices || {}).forEach(([k, ix]) => { const p = (IPATHS[k] = IPATHS[k] || ix.path || []); if (p.length && p.at(-1)[0] >= m) p[p.length - 1] = [p.at(-1)[0], ix.from_open]; else if (ix.from_open != null) p.push([m, ix.from_open]); ix.path = p; });
    D = nd;
    $("sm-empty").hidden = true;
    const when = smIstTime(D.time);
    const slow = D.errors ? " · some feeds retrying" : "";
    if (D.market === "open" && D.age_state === "fresh") smStatus("live", `LIVE · updated ${when} IST${slow}`);
    else if (D.market === "open" && D.age_state === "delayed") smStatus("delayed", `DELAYED · last update ${when} IST (${D.age}s ago)${slow}`);
    else if (D.market === "open") smStatus("stale", `STALE · showing last data from ${when} IST${slow}`);
    else smStatus("closed", `MARKET ${String(D.market || "closed").toUpperCase()} · last print ${when} IST${slow}`);
    if (!document.querySelector("#modal[style*=flex]")) render();
  } catch (e) {
    SM_FAIL++;
    const delayS = Math.round(Math.min(SM_BACKOFF_MAX_MS, smBaseDelay() * Math.pow(2, SM_FAIL)) / 1000);
    smStatus("unavailable", `UNAVAILABLE · server not reachable — retrying in ${delayS}s`);
    if (!D) $("sm-empty").hidden = false;
  } finally {
    if (killer) clearTimeout(killer);
    SM_BUSY = false;
    smSchedule();
  }
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) { clearTimeout(SM_TIMER); load(); } });
// ---------- the 40 stocks in the tiles: one slow light travels each thread from 09:15 to now, then on along its connector into its tile ----------
const FX = {t0: performance.now(), last: 0};
function fxPoint(pts, f) {
  const i = Math.min(pts.length - 2, Math.max(0, Math.floor(f))), t = Math.min(1, Math.max(0, f - i));
  return [pts[i][0] + (pts[i + 1][0] - pts[i][0]) * t, pts[i][1] + (pts[i + 1][1] - pts[i][1]) * t];
}
function bez(c, t) {                    // a point on a connector's curve
  const u = 1 - t;
  return [u * u * u * c.sx + 3 * u * u * t * c.cx + 3 * u * t * t * c.cx + t * t * t * c.tx, u * u * u * c.sy + 3 * u * u * t * c.sy + 3 * u * t * t * c.ty + t * t * t * c.ty];
}
function fxLoop(now) {
  requestAnimationFrame(fxLoop);
  if (document.hidden || !D || !G || now - FX.last < 66) return;          // ~15 frames a second is enough for a slow dot
  FX.last = now;
  const g = G, cv = $("fx"), dpr = Math.min(2, devicePixelRatio || 1), W = g.W, Hh = g.Hs;
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(Hh * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(Hh * dpr); cv.style.width = W + "px"; cv.style.height = Hh + "px"; }
  const x = cv.getContext("2d"); x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, W, Hh);
  if (SM_REDUCED || D.market !== "open" || D.age_state === "stale") return;   // no fake-live motion on a closed/stale tape
  if (document.querySelector("#modal[style*=flex]")) return;
  const T = (now - FX.t0) / 1000 * .18;                      // slow, calm motion
  const dot = (p, rgb) => { x.fillStyle = `rgba(${rgb},.18)`; x.beginPath(); x.arc(p[0], p[1], 5, 0, 7); x.fill(); x.fillStyle = `rgb(${rgb})`; x.beginPath(); x.arc(p[0], p[1], 2.2, 0, 7); x.fill(); };
  // each light spends 4 time units on the thread, then 1 on the connector; ranks are staggered
  const phase = rank => (T / 4 + rank * .05) % 1.25;
  // the threads themselves are already drawn on the background canvas: here only the 40 small lights move
  for (const c of CONN) {
    const s = BY[c.sym], pts = PTS[c.sym];
    if (!s || !pts || pts.length < 2 || (H && !matches(s))) continue;
    const rgb = c.side === "bull" ? "22,163,74" : "220,38,38", f = phase(c.rank);
    dot(f < 1 ? fxPoint(pts, f * (pts.length - 1)) : bez(c, (f - 1) / .25), rgb);
  }
}
requestAnimationFrame(fxLoop);

// ---------- real-time: Angel One ticks every 250 ms move prices, ranks, sectors and the open chart ----------
let RTD = false;
window.addEventListener("rt", e => {
  const ch = e.detail;
  if (D && D.stocks) {
    const m = nowMin();
    for (const s of D.stocks) {
      const k = ch[s.sym]; if (!k || !k.ltp || !k.prev || !k.open) continue;
      const fo = (k.ltp / k.open - 1) * 100, scale = s.from_open ? s.disp / s.from_open : .5;
      s.ltp = +k.ltp.toFixed(2); s.pct = +((k.ltp / k.prev - 1) * 100).toFixed(2); s.disp = +(fo * (isFinite(scale) ? scale : .5)).toFixed(2); s.from_open = +fo.toFixed(2);
      const p = s.path; if (p && p.length && m >= 0) { if (p.at(-1)[0] >= m) p[p.length - 1] = [p.at(-1)[0], s.from_open]; else p.push([m, s.from_open]); }
      RTD = true;
    }
    for (const key of Object.keys(D.indices || {})) {
      const k = ch[key], i = D.indices[key]; if (!k || !k.ltp || !k.prev) continue;
      i.ltp = +k.ltp.toFixed(2); i.pct = +((k.ltp / k.prev - 1) * 100).toFixed(2); if (k.open) i.from_open = +((k.ltp / k.open - 1) * 100).toFixed(2); RTD = true;
    }
  }
  if (MSYM && ch[MSYM] && $("modal").style.display === "flex") candleTick(ch[MSYM].ltp, Date.now() / 1000, ch[MSYM].prev);
});
function relist() {
  const bull = D.stocks.filter(s => s.from_open > 0).sort((a, b) => b.disp - a.disp), bear = D.stocks.filter(s => s.from_open <= 0).sort((a, b) => a.disp - b.disp);
  bull.forEach((s, i) => { s.side = "bull"; s.rank = i + 1; }); bear.forEach((s, i) => { s.side = "bear"; s.rank = i + 1; });
  D.bull = bull.map(s => s.sym); D.bear = bear.map(s => s.sym);
  const by = {}; D.stocks.forEach(s => (by[s.sector] = by[s.sector] || []).push(s));
  D.sectors = Object.entries(by).map(([name, v]) => ({name, pct: +(v.reduce((a, s) => a + s.pct, 0) / v.length).toFixed(2), up: v.filter(s => s.pct > 0).length, down: v.filter(s => s.pct < 0).length, n: v.length})).sort((a, b) => b.pct - a.pct);
}
// a tick only changes numbers: rebuild the tiles only when the top-20 line-up changes, otherwise patch them in place
let SIG = "";
function fastRender() {
  G = geometry(); BY = Object.fromEntries(D.stocks.map(s => [s.sym, s]));
  const sig = D.bull.slice(0, 20).join() + "|" + D.bear.slice(0, 20).join();
  if (sig !== SIG) { SIG = sig; render(); return; }
  $("nb").textContent = D.bull.length; $("nr").textContent = D.bear.length;
  cards(); chips();
  document.querySelectorAll(".tile[data-s]").forEach(t => {
    const s = BY[t.dataset.s]; if (!s) return;
    t.dataset.v = s.ltp;
    const sp = t.querySelector(".lab > span.up:not(.stars), .lab > span.down:not(.stars)");
    if (sp) { sp.textContent = pc(s.pct); sp.className = s.pct >= 0 ? "up" : "down"; }
    const px = t.querySelector(".px"); if (px) px.textContent = s.ltp.toLocaleString("en-IN", {minimumFractionDigits: 2});
  });
  flash(); ANIM.from = {}; draw(); beads();          // ticks arrive 4x a second: one redraw each, no tween in between
  PREV = Object.fromEntries(D.stocks.map(x => [x.sym, [x.from_open, x.disp]]));
  if (H && H.type === "stock") setH({...H});
}
PollGuard.register("smart-render", 1000, function () {
  if (!RTD || !D) return;
  RTD = false;
  relist();
  if (!document.querySelector("#modal[style*=flex]")) fastRender();
});
new ResizeObserver(() => render()).observe($("stage"));
load();     // the page's #hash belongs to the Sector Map below (polling is scheduled inside load())
$("sm-retry").onclick = smRetry;
$("sm-empty-retry").onclick = smRetry;

// ---------- pop-up chart with the smart-money layers, live last candle ----------
let MC, MS, MV, MVOL, MD = null, MTF = "5m", MSYM = null, MQ = null, MPREV_LINE = null;
let SM_LAST_SYNC = 0, SM_SYNC_BUSY = false, SM_CHART_SEQ = 0;
const LAY = {ob: true, fvg: true, structure: true, liquidity: true, vwap: true, ema9: false, ema20: false, ema50: false, ema200: false, cpr: false, supertrend: false};
let SM_FOCUS_KEY = null, IND_CLEANUP = null;
function openChart(sym, returnEl) {
  SM_FOCUS_EL = returnEl && returnEl.isConnected ? returnEl : (document.activeElement && document.activeElement !== document.body ? document.activeElement : null);
  // render() rebuilds tiles/cards on close, detaching the invoking node;
  // remember how to find its replacement so focus can genuinely return.
  SM_FOCUS_KEY = returnEl && returnEl.dataset && returnEl.dataset.s ? "tile:" + returnEl.dataset.s
    : returnEl && returnEl.dataset && returnEl.dataset.k ? "card:" + returnEl.dataset.k : null;
  MSYM = sym;
  MTF = (isIdx(sym) || (D && D.market === "open")) ? "5m" : "1d";
  $("modal").style.display = "flex"; $("tip").style.display = "none";
  $("msum").textContent = `Loading chart for ${sym}.`;
  clearTimeout(MQ); MQ = null;
  loadChart();
  $("mx").focus();
}
function closeChart() {
  if ($("modal").style.display !== "flex") return;
  $("modal").style.display = "none"; clearTimeout(MQ); MQ = null;
  if (IND_CLEANUP) { try { IND_CLEANUP(); } catch (e) {} IND_CLEANUP = null; }
  render();
  let target = SM_FOCUS_EL && SM_FOCUS_EL.isConnected ? SM_FOCUS_EL : null;
  if (!target && SM_FOCUS_KEY) {
    const [kind, val] = SM_FOCUS_KEY.split(/:(.*)/s).filter((v, i) => i < 2);
    target = kind === "tile" ? document.querySelector(`.tile[data-s="${CSS.escape(val)}"]`)
      : document.querySelector(`.icard[data-k="${CSS.escape(val)}"]`);
  }
  if (target) target.focus();
}
$("mx").onclick = closeChart; $("modal").onclick = e => { if (e.target.id === "modal") closeChart(); };
addEventListener("keydown", e => { if (e.key === "Escape") closeChart(); });
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && MSYM && $("modal").style.display === "flex") {
    clearTimeout(MQ);
    liveCandle();
  }
});
function bar() {
  $("mtfs").innerHTML = [["1m", "1m"], ["5m", "5m"], ["15m", "15m"], ["60m", "1H"], ["1d", "D"]].map(([k, l]) => `<button data-tf="${k}" class="${k === MTF ? "on" : ""}">${l}</button>`).join(" ");
  const indBtns = window.BMLIndicators ? [["ema9", "EMA 9"], ["ema20", "EMA 20"], ["ema50", "EMA 50"], ["ema200", "EMA 200"], ["cpr", "CPR"], ["supertrend", "Supertrend"]] : [];
  const cockpit = MSYM ? ` <a href="/charts.html?sym=${encodeURIComponent(MSYM)}" style="margin-left:6px;font-size:10.5px;font-weight:700;color:var(--forest);text-decoration:none;border:1px solid var(--line);border-radius:6px;padding:3px 7px">Multi-Chart ↗</a>` : "";
  $("mlay").innerHTML = [["ob", "Order block"], ["fvg", "Fair value gaps"], ["structure", "Structure"], ["liquidity", "Liquidity"], ["vwap", "VWAP"], ...indBtns, ["trades", "Trades"]].map(([k, l]) => `<button data-l="${k}" class="${LAY[k] ? "on" : ""}">${l}</button>`).join(" ") + cockpit;
}
$("mtfs").onclick = e => { if (e.target.dataset.tf) { MTF = e.target.dataset.tf; loadChart(); } };
$("mlay").onclick = e => { const k = e.target.dataset.l; if (k) { LAY[k] = !LAY[k]; bar(); layers(); if (k === "trades") tload(); } };
function colVal(v, fb) { const c = cssCol(v); return c && !String(c).startsWith("var(") ? c : fb; }
function chartTheme() {
  return {
    panel: colVal("var(--panel)", "#ffffff"),
    soft: colVal("var(--soft)", "#6b7280"),
    grid: colVal("var(--chip-bg)", "#f3f4f6"),
    line: colVal("var(--line)", "#e5e7eb"),
    green: colVal("var(--green)", "#16a34a"),
    red: colVal("var(--red)", "#dc2626"),
    forest: colVal("var(--forest)", "#0b5f44"),
    amber: colVal("var(--amber)", "#d97706"),
    ink: colVal("var(--ink)", "#111827")
  };
}
function applyChartTheme() {
  if (!MC) return;
  const th = chartTheme();
  MC.applyOptions({layout: {background: {color: th.panel}, textColor: th.soft}, grid: {vertLines: {color: th.grid}, horzLines: {color: th.grid}}, timeScale: {borderColor: th.line}, rightPriceScale: {borderColor: th.line}});
  if (MS) MS.applyOptions({upColor: th.green, downColor: th.red, wickUpColor: th.green, wickDownColor: th.red});
  if (MV) MV.applyOptions({color: th.forest});
  if (MD) { setVolData(MD.candles); layers(); }
}
function setVolData(candles) {
  if (!MVOL || !candles) return;
  const hasVol = candles.some(c => (c.volume || 0) > 0);
  if (!hasVol) { MVOL.setData([]); return; }
  MVOL.setData(candles.map(c => ({
    time: c.time,
    value: c.volume || 0,
    color: c.close >= c.open ? "rgba(20,108,67,.26)" : "rgba(180,35,44,.24)"
  })));
}
function setPrevLine(prev) {
  if (!MS) return;
  if (MPREV_LINE) { try { MS.removePriceLine(MPREV_LINE); } catch (e) {} MPREV_LINE = null; }
  if (prev != null && isFinite(prev)) {
    MPREV_LINE = MS.createPriceLine({
      price: Number(prev),
      color: chartTheme().soft,
      lineWidth: 1,
      lineStyle: 3,
      axisLabelVisible: true,
      title: "Prev close"
    });
  }
}
function parseQuoteTs(q) {
  if (!q) return Date.now() / 1000;
  if (typeof q.time === "number" && isFinite(q.time)) return q.time > 1e12 ? q.time / 1000 : q.time;
  if (typeof q.time === "string") {
    const n = Number(q.time);
    if (isFinite(n) && n > 0) return n > 1e12 ? n / 1000 : n;
    const p = Date.parse(q.time);
    if (!isNaN(p)) return p / 1000;
  }
  if (q.fetch_time) {
    const p = Date.parse(q.fetch_time);
    if (!isNaN(p)) return p / 1000;
  }
  return Date.now() / 1000;
}
function liveBadgeHtml(meta) {
  if (!meta) return "";
  const srcMap = {nse: "NSE", upstox: "UPSTOX", dhan: "DHAN WS", yahoo: "YAHOO"};
  const src = srcMap[String(meta.source || "").toLowerCase()] || String(meta.source || "").toUpperCase();
  const sess = meta.session || (D && D.market) || "closed";
  const st = meta.status || (sess === "closed" ? "closed" : "fresh");
  const age = meta.age_sec != null && isFinite(meta.age_sec) ? Math.round(meta.age_sec) : null;
  let dot = "var(--soft)", label = "";
  if (sess === "open" && st === "fresh") {
    dot = "var(--green)";
    label = `LIVE${src ? " · " + src : ""}${age != null && age > 2 ? " · " + age + "s" : ""}`;
  } else if (sess === "open" && st === "delayed") {
    dot = "var(--amber)";
    label = `DELAYED${src ? " · " + src : ""}${age != null ? " · " + age + "s" : ""}`;
  } else if (sess === "pre-open") {
    label = `PRE-OPEN${src ? " · " + src : ""}`;
  } else if (sess === "closed") {
    label = `CLOSED${src ? " · " + src : ""}`;
  } else {
    label = `${String(st).toUpperCase()}${src ? " · " + src : ""}`;
  }
  return `<span style="display:inline-flex;align-items:center;gap:4px;margin-left:8px;padding:1px 6px;border-radius:999px;border:1px solid var(--line);font-size:9.5px;font-weight:700;color:var(--soft);letter-spacing:.3px;vertical-align:middle"><i style="width:6px;height:6px;border-radius:50%;background:${dot};display:inline-block"></i>${esc(label)}</span>`;
}
function scheduleLiveTick() {
  clearTimeout(MQ); MQ = null;
  if (!MSYM || $("modal").style.display !== "flex" || document.hidden) return;
  const sess = (MD && MD.session) || (D && D.market) || "closed";
  const delay = (sess === "open" || sess === "pre-open") ? 500 : 30000;
  MQ = setTimeout(() => liveCandle(), delay);
}
async function syncChartSilent() {
  if (!MSYM || !MD || SM_SYNC_BUSY || $("modal").style.display !== "flex" || document.hidden) return;
  const sym = MSYM, tf = MTF;
  SM_SYNC_BUSY = true;
  try {
    const res = await fetch(`/api/sm/chart?sym=${encodeURIComponent(sym)}&tf=${tf}`, {cache: "no-store"});
    if (!res.ok) return;
    const d = await res.json();
    if (!d || d.error || !d.candles || !d.candles.length || sym !== MSYM || tf !== MTF) return;
    const range = MC ? MC.timeScale().getVisibleLogicalRange() : null;
    MD = d;
    SM_LAST_SYNC = Date.now();
    MS.setData(d.candles.map(({volume, ...c}) => c));
    setVolData(d.candles);
    setPrevLine(d.prev);
    if (range) MC.timeScale().setVisibleLogicalRange(range);
    price(d.ltp, d.prev, d); layers(); levels();
  } catch (e) {}
  finally { SM_SYNC_BUSY = false; }
}
async function loadChart() {
  bar();
  const seq = ++SM_CHART_SEQ, sym = MSYM, tf = MTF;
  const s = BY[sym], ix = D && D.indices[sym];
  $("mname").textContent = sym;
  $("msub").textContent = s ? `${s.sector} · ${s.side === "bull" ? "BULLISH" : "BEARISH"} #${s.rank} OF ${s.side === "bull" ? D.bull.length : D.bear.length}` : ix ? "INDEX" : "";
  $("mbox").style.borderLeftColor = (s ? s.pct : ix ? ix.pct : 0) >= 0 ? "var(--up)" : "var(--down)";
  $("mlv").innerHTML = '<div class="muted">Loading…</div>';
  try {
    const res = await fetch(`/api/sm/chart?sym=${encodeURIComponent(sym)}&tf=${tf}`, {cache: "no-store"});
    if (!res.ok) throw new Error("HTTP " + res.status);
    const d = await res.json();
    if (seq !== SM_CHART_SEQ || sym !== MSYM || tf !== MTF) return;
    if (d.error) { $("mlv").innerHTML = `<div class="down">${esc(d.error)}</div>`; return; }
    if (!d.candles || !d.candles.length) { $("mlv").innerHTML = '<div class="muted">No candles available for this timeframe.</div>'; return; }
    MD = d;
    SM_LAST_SYNC = Date.now();
    if (!MC) {
      const box = $("mc"), th = chartTheme();
      MC = LightweightCharts.createChart(box, {width: box.clientWidth || 640, height: box.clientHeight || 400, layout: {background: {color: th.panel}, textColor: th.soft, fontFamily: "JetBrains Mono", fontSize: 11},
        grid: {vertLines: {color: th.grid}, horzLines: {color: th.grid}}, timeScale: {timeVisible: true, borderColor: th.line, rightOffset: 6},
        rightPriceScale: {borderColor: th.line, scaleMargins: {top: 0.08, bottom: 0.2}}, crosshair: {mode: 0},
        localization: {timeFormatter: t => new Date(t * 1000).toLocaleString("en-IN", {timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit"})}});
      MS = MC.addCandlestickSeries({upColor: th.green, downColor: th.red, borderVisible: false, wickUpColor: th.green, wickDownColor: th.red});
      MVOL = MC.addHistogramSeries({priceFormat: {type: "volume"}, priceScaleId: "vol", lastValueVisible: false, priceLineVisible: false});
      MC.priceScale("vol").applyOptions({scaleMargins: {top: 0.82, bottom: 0}});
      MV = MC.addLineSeries({color: th.forest, lineWidth: 1, lineStyle: 2, priceLineVisible: false, lastValueVisible: false});
      new ResizeObserver(() => { const w = box.clientWidth, h = box.clientHeight; if (w > 0 && h > 0) MC.applyOptions({width: w, height: h}); }).observe(box);
      requestAnimationFrame(over);
    }
    TR = null; SMK = []; MS.setMarkers([]);
    MS.setData(d.candles.map(({volume, ...c}) => c));
    setVolData(d.candles);
    setPrevLine(d.prev);
    MS.priceScale().applyOptions({autoScale: true}); MC.priceScale("right").applyOptions({autoScale: true});
    const n = d.candles.length; MC.timeScale().setVisibleLogicalRange({from: Math.max(0, n - ({"1m": 220, "5m": 150, "15m": 130, "60m": 120, "1d": 200}[tf] || 150)), to: n + 6});
    price(d.ltp, d.prev, d); layers(); levels(); tload(); rload();
    scheduleLiveTick();
  } catch (e) {
    $("mlv").innerHTML = `<div class="down">Chart unavailable (${esc(e && e.message ? e.message : "error")})</div>`;
  }
}
function price(ltp, prev, meta) {
  if (ltp == null) return;
  const p = prev ? (ltp / prev - 1) * 100 : null;
  $("mprice").innerHTML = `₹${Number(ltp).toLocaleString("en-IN", {minimumFractionDigits: 2})} · <span class="${p >= 0 ? "up" : "down"}">${pc(p)}</span>${liveBadgeHtml(meta || MD)}`;
}
function candleTick(ltp, time, prev) { liveCandle({ltp, time, prev, session: "open", status: "fresh", source: "ws"}); }
let SM_CANDLE_BUSY = false;
async function liveCandle(given) {
  if (!MD || !MD.candles.length || document.hidden || $("modal").style.display !== "flex" || SM_CANDLE_BUSY) {
    if (!given) scheduleLiveTick();
    return;
  }
  if (!given && window.RT && RT[MSYM]) { scheduleLiveTick(); return; }
  SM_CANDLE_BUSY = true;
  const sym = MSYM, tf = MTF;
  const ctl = (!given && "AbortController" in window) ? new AbortController() : null;
  const killer = ctl ? setTimeout(() => ctl.abort(), 4000) : null;
  try {
    let q = given;
    if (!q) {
      const res = await fetch(`/api/sm/quote?sym=${encodeURIComponent(sym)}&live=1`, {cache: "no-store", signal: ctl ? ctl.signal : undefined});
      if (!res.ok) return;
      q = await res.json();
    }
    if (!q || !q.ltp || sym !== MSYM || tf !== MTF) return;
    if (q.session) MD.session = q.session;
    if (q.source) MD.source = q.source;
    if (q.status) MD.status = q.status;
    if (q.age_sec != null) MD.age_sec = q.age_sec;
    const qt = parseQuoteTs(q);
    const last = MD.candles.at(-1);
    const isOpen = (q.session || MD.session || (D && D.market)) === "open";
    let rolled = false;
    if (isOpen) {
      let t;
      if (tf === "1d") {
        const day = s => new Date(s * 1000).toLocaleDateString("en-CA", {timeZone: "Asia/Kolkata"});
        t = day(qt) === day(last.time) ? last.time : Date.parse(day(qt) + "T03:45:00Z") / 1000;
      } else {
        const sec = {"1m": 60, "5m": 300, "15m": 900, "60m": 3600}[tf] || 300, off = 13500 % sec;
        t = Math.floor((qt - off) / sec) * sec + off;
      }
      if (t > last.time) {
        MD.candles.push({time: t, open: q.ltp, high: q.ltp, low: q.ltp, close: q.ltp, volume: 0});
        rolled = true;
      } else {
        last.high = Math.max(last.high, q.ltp); last.low = Math.min(last.low, q.ltp); last.close = q.ltp;
      }
    } else {
      last.high = Math.max(last.high, q.ltp); last.low = Math.min(last.low, q.ltp); last.close = q.ltp;
    }
    const c = MD.candles.at(-1);
    MS.update({time: c.time, open: c.open, high: c.high, low: c.low, close: c.close});
    price(q.ltp, q.prev != null ? q.prev : MD.prev, q);
    if (isOpen && (rolled || Date.now() - SM_LAST_SYNC > 60000)) {
      syncChartSilent();
    }
  } catch (e) { /* next tick retries; the chart keeps its last honest candle */ }
  finally {
    if (killer) clearTimeout(killer);
    SM_CANDLE_BUSY = false;
    if (!given) scheduleLiveTick();
  }
}
let PL = [];
function layers() {
  const r = MD.read || {}, ch = r.chart || {}, th = chartTheme();
  MV.setData(LAY.vwap ? (ch.vwap || []) : []);
  SMK = (LAY.structure ? (ch.events || []).map(e => ({time: e.time, position: e.dir === "bull" ? "belowBar" : "aboveBar", color: e.dir === "bull" ? th.green : th.red, shape: e.dir === "bull" ? "arrowUp" : "arrowDown", text: e.type})) : []); tmarks();
  PL.forEach(l => MS.removePriceLine(l)); PL = [];
  const lq = r.liquidity || {};
  if (LAY.liquidity) [["pdh", "PDH", th.amber], ["pdl", "PDL", th.amber], ["or_hi", "Opening range", th.soft], ["or_lo", "", th.soft]].forEach(([k, t, c]) => { if (lq[k] != null) PL.push(MS.createPriceLine({price: lq[k], color: c, lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: t})); });
  if (IND_CLEANUP) { try { IND_CLEANUP(); } catch (e) {} IND_CLEANUP = null; }
  if (window.BMLIndicators && MC && MS && MD && MD.candles) {
    IND_CLEANUP = window.BMLIndicators.applyOverlays(MC, MS, MD.candles, LAY, MSYM);
  }
}
function over() {
  const cv = $("mo"), w = $("mcw"), dpr = devicePixelRatio || 1, W = w.clientWidth, Hh = w.clientHeight;
  if (cv.width !== W * dpr || cv.height !== Hh * dpr) { cv.width = W * dpr; cv.height = Hh * dpr; cv.style.width = W + "px"; cv.style.height = Hh + "px"; }
  const x = cv.getContext("2d"); x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, W, Hh);
  if (MC && MS && MD && $("modal").style.display === "flex") {
    const ch = (MD.read || {}).chart || {}, pw = MC.timeScale().width(), th = chartTheme();
    x.save(); x.beginPath(); x.rect(0, 0, pw, Hh - 26); x.clip();
    const zone = (z, fill, stroke, label) => { let a = MC.timeScale().timeToCoordinate(z.time); if (a == null) a = 0; const y1 = MS.priceToCoordinate(z.hi), y2 = MS.priceToCoordinate(z.lo); if (y1 == null || y2 == null) return;
      x.fillStyle = fill; x.fillRect(a, y1, pw - a, y2 - y1); x.strokeStyle = stroke; x.strokeRect(a + .5, y1 + .5, pw - a, y2 - y1); x.fillStyle = stroke; x.font = "600 10px JetBrains Mono"; x.fillText(label, Math.max(4, a + 4), y1 - 3); };
    if (LAY.ob) (ch.obs || []).forEach(z => zone(z, z.dir > 0 ? "rgba(47,158,95,.14)" : "rgba(214,69,93,.14)", z.dir > 0 ? th.green : th.red, `Order Block ${z.lo}–${z.hi}`));
    if (LAY.fvg) (ch.fvgs || []).forEach(z => zone(z, "rgba(124,92,230,.14)", th.ink, `FVG ${z.lo}–${z.hi} · ${z.status}`));
    tdraw(x, pw);
    x.restore();
  }
  requestAnimationFrame(over);
}
function levels() {
  const r = MD.read;
  if (!r) { $("mlv").innerHTML = '<div class="muted">Not enough bars for a read.</div>'; $("mev").innerHTML = ""; $("msum").textContent = `Chart for ${MSYM}: not enough bars for a structure read.`; return; }
  const stS = r.structure && r.structure.last;
  const obS = (r.order_blocks || [])[0], fvgS = (r.fvgs || [])[0];
  $("msum").textContent = `Chart for ${MSYM}, ${MTF}. Last price ${MD.ltp != null ? "₹" + MD.ltp : "unavailable"}. ` +
    (stS ? `Latest structure: ${stS.type} ${stS.dir} at ${stS.time}. ` : "No structure break yet. ") +
    (obS ? `Nearest order block ${obS.lo} to ${obS.hi}, ${Math.abs(obS.dist_pct)}% ${obS.dist_pct < 0 ? "below" : "above"} price. ` : "No open order block. ") +
    (fvgS ? `Nearest fair value gap ${fvgS.lo} to ${fvgS.hi}. ` : "No open fair value gap. ") +
    `Full zone list is in the panel beside the chart.`;
  const st = r.structure.last, lq = r.liquidity || {};
  const z = zs => zs.length ? zs.map(q => `<div>${q.dir > 0 ? "Bull" : "Bear"} ${q.lo}–${q.hi} <span class="muted">· ${q.tested != null ? (q.tested ? "tested" : "price hasn't come back yet") : q.status} · ${Math.abs(q.dist_pct)}% ${q.dist_pct < 0 ? "below" : q.dist_pct > 0 ? "above" : "at price"}</span></div>`).join("") : '<div class="muted">none open</div>';
  $("mlv").innerHTML = `<h4>STRUCTURE</h4>${st ? `<div class="${st.dir === "bull" ? "up" : "down"}"><b>${st.type} ${st.dir === "bull" ? "up" : "down"} · ${st.time}</b></div><div class="muted">Closed ${st.dir === "bull" ? "above" : "below"} the ${st.level} swing ${st.dir === "bull" ? "high" : "low"} · ${r.structure.breaks_today} break${r.structure.breaks_today === 1 ? "" : "s"} today</div>` : '<div class="muted">no break yet</div>'}
    <h4>ZONES · ORDER BLOCKS</h4>${z(r.order_blocks)}<h4>ZONES · FAIR VALUE GAPS</h4>${z(r.fvgs)}
    <h4>LIQUIDITY</h4>${lq.pdh != null ? `<div>PDH ${lq.pdh} · PDL ${lq.pdl}</div>` : ""}<div class="muted">${lq.swept && lq.swept.length ? "Swept today: " + lq.swept.join(", ") : "Not swept today"}</div>${lq.or_hi != null ? `<div>Opening range ${lq.or_lo}–${lq.or_hi}</div>` : ""}
    <h4>ORDER FLOW</h4>${r.buyers_pct != null ? `<div>Buyers ${r.buyers_pct}% <span class="muted">(volume on up candles today)</span></div>` : '<div class="muted">no volume for an index</div>'}${r.vwap ? `<div>VWAP ${r.vwap} · price ${r.price > r.vwap ? "above" : "below"}</div>` : ""}`;
  $("mev").innerHTML = '<span style="border:none;padding-left:0" class="muted">TODAY</span>' + (r.events || []).map(e => `<span>${e.time} ${esc(e.text)}</span>`).join("");
}

// ---------- trades on the chart: the swing system on stocks, the intraday system on Nifty / indices ----------
const IDX = new Set(["NIFTY", "BANKNIFTY", "SENSEX", "FINNIFTY", "MIDCPNIFTY"]);
const isIdx = s => IDX.has(s) || String(s || "").startsWith("^");
let SLIST = null, SEXITS = {}, TLIST = null, TR = null, TSTRAT = "candidate", TEXIT = "", TH = null, TT0 = 0, SMK = [], TSEQ = 0;
LAY.trades = false;            // off when a chart opens from Smart Money / Sector Map; the Trades button (or the Lab) turns it on
function tbtn(on) { const b = document.querySelector('#mlay [data-l="trades"]'); if (b) b.classList.toggle("on", on); $("tstrat").parentElement.style.display = on ? "" : "none"; }
function tlevels() {
  if (!LAY.trades || !TR || TR.sym !== MSYM) return [];
  const lv = [];
  (TR.trades || []).filter(t => t.status !== "CLOSED").forEach(t => lv.push(t.stop, t.target ?? t.p_in, t.p_in));
  if (TR.state && TR.state.state === "FORMING") lv.push(TR.state.stop, TR.state.target);
  return lv.filter(v => v != null && isFinite(v));
}
let TSC = false;
function tscale() {        // keep a live trade's stop and target inside the price scale
  if (TSC || !MS) return; TSC = true;
  MS.applyOptions({autoscaleInfoProvider: original => { const r = original(), lv = tlevels();
    if (r && r.priceRange && lv.length) { r.priceRange.minValue = Math.min(r.priceRange.minValue, ...lv); r.priceRange.maxValue = Math.max(r.priceRange.maxValue, ...lv); }
    return r; }});
}
async function tload() {
  if (!MSYM) return;
  tscale(); tbtn(LAY.trades);
  if (!LAY.trades) { TSEQ++; TR = null; tpanel(); tmarks(); return; }
  const seq = ++TSEQ, sym = MSYM, tf = MTF, idx = isIdx(sym);
  try {
    if (idx && !TLIST) TLIST = (await (await fetch("/api/lab/summary")).json()).list || [];
    if (!idx && !SLIST) { const s = await (await fetch("/api/lab/swing")).json(); SLIST = s.list || []; SEXITS = s.exits || {}; }
    const list = (idx ? TLIST : SLIST) || [];
    if (TSTRAT !== "candidate" && !list.includes(TSTRAT)) TSTRAT = "candidate";
    if (TEXIT && !(idx ? ["rr15", "rr2", "rr3", "trail", "eod"].includes(TEXIT) : SEXITS[TEXIT])) TEXIT = "";
    tsel(idx);
    const q = new URLSearchParams({sym, tf, strat: TSTRAT === "candidate" ? "" : TSTRAT, exit: TEXIT});
    const r = await (await fetch("/api/lab/trades?" + q)).json();
    if (seq !== TSEQ || sym !== MSYM) return;            // a newer chart was opened meanwhile
    if (!TR || TR.sym !== r.sym || TR.strat !== r.strat || TR.exit !== r.exit) TT0 = performance.now();
    TR = r;
  } catch (e) { if (seq === TSEQ) TR = {trades: [], note: "Strategy lab is not answering."}; }
  tpanel(); tmarks();
  // room on the right so a triggered / open trade's risk:reward box is not squeezed against the price axis
  if (MC) MC.timeScale().applyOptions({rightOffset: LAY.trades && TR && (TR.trades || []).some(t => t.status !== "CLOSED") ? 18 : 6});
}
function tsel(idx) {
  const list = (idx ? TLIST : SLIST) || [];
  $("tstrat").innerHTML = (idx ? `<option value="candidate">★ Nifty intraday · Index ORB</option>` : `<option value="candidate">★ Swing system · VCP</option>`) +
    list.map(s => `<option value="${esc(s)}">${idx ? "Intraday · " : "Swing · "}${esc(s)}</option>`).join("");
  $("texit").innerHTML = '<option value="">Default exit</option>' + (idx ? [["rr15", "Target 1.5R"], ["rr2", "Target 2R"], ["rr3", "Target 3R"], ["trail", "Trailing stop"], ["eod", "Hold to 15:15"]] : Object.entries(SEXITS))
    .map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join("");
  $("tstrat").value = TSTRAT; $("texit").value = TEXIT;
}
$("tstrat").onchange = e => { TSTRAT = e.target.value; tload(); };
$("texit").onchange = e => { TEXIT = e.target.value; tload(); };
PollGuard.register("smart-trades", 60000, function () {
  if ($("modal").style.display === "flex") tload();
});
function tmarks() {
  if (!MS || !MD) return;
  const th = chartTheme(), have = new Set(MD.candles.map(c => c.time)), m = SMK.filter(k => have.has(k.time));
  if (LAY.trades && TR && TR.trades && TR.sym === MSYM) TR.trades.forEach(t => {
    if (have.has(t.t_in)) m.push({time: t.t_in, position: t.side > 0 ? "belowBar" : "aboveBar", color: th.forest, shape: t.side > 0 ? "arrowUp" : "arrowDown", text: t.side > 0 ? "BUY" : "SELL"});
    if (t.status === "CLOSED" && have.has(t.t_out)) m.push({time: t.t_out, position: t.side > 0 ? "aboveBar" : "belowBar", color: t.R > 0 ? th.green : th.red, shape: "circle", text: (t.R > 0 ? "+" : "") + t.R + "R"});
  });
  m.sort((a, b) => a.time - b.time);
  MS.setMarkers(m);
}
function tdraw(x, pw) {
  if (!LAY.trades || !TR || !TR.trades || !MS || TR.sym !== MSYM) return;
  const ts = MC.timeScale(), now = performance.now(), grow = Math.min(1, (now - TT0) / 520), ease = 1 - Math.pow(1 - grow, 3);
  const st = TR.state;
  if (st && st.state === "FORMING") {          // the setup is ready: show where it would trigger
    [[st.trigger, "var(--forest)", `BUY ABOVE ${st.trigger} · ${st.dist_pct}% away`], [st.stop, "var(--red)", `STOP ${st.stop}`], [st.target, "var(--green)", `TARGET ${st.target} (3R)`]].forEach(([p, col, lab]) => {
      const y = MS.priceToCoordinate(p); if (y == null) return;
      const cc = cssCol(col);
      x.setLineDash([6, 4]); x.strokeStyle = cc; x.lineWidth = 1.2; x.beginPath(); x.moveTo(pw * .55, y); x.lineTo(pw, y); x.stroke(); x.setLineDash([]);
      x.font = "700 10px JetBrains Mono, monospace"; const w = x.measureText(lab).width + 10;
      x.globalAlpha = .6 + .4 * Math.abs(Math.sin(now / 500)); x.fillStyle = cc; x.fillRect(pw * .55, y - 15, w, 14); x.globalAlpha = 1;
      x.fillStyle = cssCol("var(--on-brand)"); x.textBaseline = "middle"; x.fillText(lab, pw * .55 + 5, y - 8);
    });
  }
  TR.trades.forEach(t => {
    const open = t.status !== "CLOSED";
    let a = ts.timeToCoordinate(t.t_in), b = open ? pw - 2 : ts.timeToCoordinate(t.t_out);
    if (t.status === "SIGNAL") { const xl = ts.timeToCoordinate(MD.candles.at(-1).time); a = xl != null ? Math.min(xl + 6, pw - 70) : pw - 70; }
    if (a == null || b == null) return;
    b = a + Math.max(open ? 60 : 16, b - a) * ease;
    const yE = MS.priceToCoordinate(t.p_in), yS = MS.priceToCoordinate(t.stop), yT = t.target != null ? MS.priceToCoordinate(t.target) : null;
    if (yE == null || yS == null) return;
    const hot = TH === t;
    x.globalAlpha = open ? .6 + .4 * Math.abs(Math.sin(now / 420)) : hot ? 1 : .82;
    if (yT != null) { x.fillStyle = hot ? "rgba(34,160,90,.30)" : "rgba(34,160,90,.17)"; x.fillRect(a, Math.min(yE, yT), b - a, Math.abs(yT - yE)); }
    x.fillStyle = hot ? "rgba(220,38,69,.30)" : "rgba(220,38,69,.17)"; x.fillRect(a, Math.min(yE, yS), b - a, Math.abs(yS - yE));
    x.lineWidth = 1; x.setLineDash([]); x.strokeStyle = cssCol("var(--muted)"); x.beginPath(); x.moveTo(a, Math.round(yE) + .5); x.lineTo(b, Math.round(yE) + .5); x.stroke();
    if (!open && t.p_out != null) {
      const yX = MS.priceToCoordinate(t.p_out);
      if (yX != null) { x.setLineDash([3, 3]); x.strokeStyle = cssCol(t.R > 0 ? "var(--green)" : "var(--red)"); x.beginPath(); x.moveTo(a, yE); x.lineTo(b, yX); x.stroke(); x.setLineDash([]);
        x.fillStyle = x.strokeStyle; x.beginPath(); x.arc(b, yX, 3, 0, 7); x.fill(); }
    }
    const lab = open ? `${t.status === "SIGNAL" ? "SIGNAL" : "LIVE"} ${t.side > 0 ? "LONG" : "SHORT"} · SL ${t.stop}${t.target ? " · T " + t.target : ""}` : `${t.side > 0 ? "LONG" : "SHORT"} ${t.R > 0 ? "+" : ""}${t.R}R${t.pct != null ? " · " + (t.pct > 0 ? "+" : "") + t.pct + "%" : ""}`;
    x.font = "700 10px JetBrains Mono, monospace";
    const w = x.measureText(lab).width + 10, top = Math.max(16, Math.min(yE, yS, yT ?? yE) - 4), lx = Math.max(2, Math.min(a, pw - w - 4));
    x.fillStyle = cssCol(open ? "var(--forest)" : t.R > 0 ? "var(--green)" : "var(--red)");
    x.beginPath(); x.roundRect ? x.roundRect(lx, top - 14, w, 14, 4) : x.rect(lx, top - 14, w, 14); x.fill();
    x.fillStyle = cssCol("var(--on-brand)"); x.textBaseline = "middle"; x.fillText(lab, lx + 5, top - 7);
    if (open) {                // price tags on the live box: target, entry, stop
      x.font = "700 9.5px JetBrains Mono, monospace";
      [[yT, "T " + t.target, "var(--green)"], [yE, "E " + t.p_in, "var(--muted)"], [yS, "SL " + t.stop, "var(--red)"]].forEach(([y, s, col]) => {
        if (y == null) return; const tw = x.measureText(s).width + 8, tx = Math.max(a + 2, b - tw - 2);
        x.fillStyle = cssCol("var(--panel)"); x.fillRect(tx, y - 7, tw, 13); x.fillStyle = cssCol(col); x.fillText(s, tx + 4, y); });
    }
    x.globalAlpha = 1;
  });
}
function rrbar(entry, stop, target) {
  const risk = Math.abs(entry - stop), rew = target != null ? Math.abs(target - entry) : null;
  if (!rew) return "";
  const tot = risk + rew;
  return `<div class="rr"><i style="width:${risk / tot * 100}%;background:var(--red)"></i><i style="width:${rew / tot * 100}%;background:var(--green)"></i></div>
    <div class="rrl"><span class="down">Risk ₹${risk.toFixed(2)} (${(risk / entry * 100).toFixed(1)}%)</span><b>1 : ${(rew / risk).toFixed(1)}</b><span class="up">Reward ₹${rew.toFixed(2)} (${(rew / entry * 100).toFixed(1)}%)</span></div>`;
}
function tstate(st) {
  if (!st) return "";
  const ok = (b, t) => `<span class="${b ? "up" : "down"}">${b ? "✓" : "✗"} ${t}</span>`;
  const mk = st.mkt_up ? '<span class="up">Market filter ON</span>' : '<span class="down">Market filter OFF (Nifty under 200-DMA): wait</span>';
  if (st.state === "FORMING") return `<div class="st forming"><b>SETUP READY · waiting for the trigger</b><div>Buy above <b>₹${st.trigger}</b> (${st.dist_pct}% away) on volume ≥ 1.3× average</div>
    <div>Stop ₹${st.stop} · Target ₹${st.target}</div>${rrbar(st.trigger, st.stop, st.target)}<div style="margin-top:3px">${mk}</div></div>`;
  if (st.state === "SIGNAL") return `<div class="st sig"><b>TRIGGERED at the last close · buy at the next open</b><div>~₹${st.p_in} · Stop ₹${st.stop} · Target ₹${st.target}</div>${rrbar(st.p_in, st.stop, st.target)}<div style="margin-top:3px">${mk}</div></div>`;
  if (st.state === "OPEN") return `<div class="st open"><b>OPEN TRADE</b><div>Entry ₹${st.p_in} · Stop ₹${st.stop} · Target ₹${st.target}</div>${rrbar(st.p_in, st.stop, st.target)}</div>`;
  return `<div class="st none"><b>No setup right now</b><div class="chk">${ok(st.trend, "Uptrend (200/50/20)")}${ok(st.near_high, `Near 52-week high (${st.from_high}%)`)}${ok(st.tight, "Tight 10-day base")}</div><div>${mk}</div></div>`;
}
function tpanel() {
  const el = $("tpanel"); if (!el) return;
  if (!LAY.trades) {
    el.innerHTML = `<div class="tt"><span>${isIdx(MSYM) ? "NIFTY INTRADAY" : "SWING SYSTEM"}</span><span>off</span></div>
      <button class="ton">▶ Show ${isIdx(MSYM) ? "intraday" : "swing"} trades &amp; risk:reward</button>`;
    el.querySelector(".ton").onclick = () => { LAY.trades = true; tload(); };
    return;
  }
  if (!TR || TR.sym !== MSYM) { el.innerHTML = '<div class="tt"><span>TRADES</span></div><div class="muted" style="font-size:11px;margin-top:4px">Loading…</div>'; return; }
  const head = `<div class="tt"><span>${TR.swing ? "SWING SYSTEM" : "NIFTY INTRADAY"}</span><span>${TR.cost_pct ? "after " + TR.cost_pct + "% costs" : ""}</span></div>`;
  if (TR.note || TR.error) { el.innerHTML = head + `<div class="muted" style="font-size:11px;margin-top:4px">${esc(TR.note || TR.error)}</div>`; return; }
  const s = TR.summary || {}, list = TR.trades.map((t, i) => [t, i]).reverse();
  const tm = t => new Date(t * 1000).toLocaleString("en-IN", TR.swing ? {timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "2-digit"} : {timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit"});
  const hold = TR.days_held && TR.days_held.length ? Math.round(TR.days_held.reduce((a, b) => a + b, 0) / TR.days_held.length) : null;
  el.innerHTML = head + `<div class="tn">${TR.candidate ? "★ " : ""}${esc(TR.strat)} <span class="muted">· ${TR.swing ? "exit " + esc(TR.exit_name) : ({rr15: "target 1.5R", rr2: "target 2R", rr3: "target 3R", trail: "trailing stop", eod: "hold to 15:15"})[TR.exit]}</span></div>
    ${TR.swing ? tstate(TR.state) : ""}
    <div class="ts"><div>Trades<b>${s.n || 0}</b></div><div>Win rate<b>${s.win != null ? s.win + "%" : "–"}</b></div><div>Net<b class="${(s.totR || 0) >= 0 ? "up" : "down"}">${(s.totR || 0) > 0 ? "+" : ""}${s.totR || 0}R</b></div>
      ${TR.swing ? `<div>Sum of trades<b class="${(s.pct || 0) >= 0 ? "up" : "down"}">${(s.pct || 0) > 0 ? "+" : ""}${s.pct || 0}%</b></div><div>Avg / trade<b class="${(s.avgR || 0) >= 0 ? "up" : "down"}">${s.avgR != null ? (s.avgR > 0 ? "+" : "") + s.avgR + "R" : "–"}</b></div><div>Avg hold<b>${hold != null ? hold + "d" : "–"}</b></div>` : ""}</div>
    <div class="tl">${list.map(([t, i]) => `<div class="tr ${t.status !== "CLOSED" ? "live" : ""}" data-i="${i}"><span>${tm(t.t_in)} <b class="${t.side > 0 ? "up" : "down"}">${t.side > 0 ? "LONG" : "SHORT"}</b></span><span>${t.status === "CLOSED" ? `${t.p_in} → ${t.p_out} <b class="${t.R > 0 ? "up" : "down"}">${t.R > 0 ? "+" : ""}${t.R}R${t.pct != null ? ` ${t.pct > 0 ? "+" : ""}${t.pct}%` : ""}</b>` : `<b style="color:var(--forest)">${t.status}</b> ${t.p_in} · SL ${t.stop}`}</span></div>`).join("") || '<div class="muted" style="font-size:11px;margin:4px 0">No trades for this strategy in the history.</div>'}</div>
    ${TR.swing ? `<div class="warn" style="background:rgba(11,138,75,.10);color:var(--green)">Backtest of fixed rules on your own data, after delivery costs. Past results do not predict future returns. Not a recommendation: decide for yourself.</div>` : `<div class="warn">Nifty intraday: paper trading only. It was about break-even over 3 years after costs.</div>`}`;
  el.querySelectorAll(".tr").forEach(r => {
    const t = TR.trades[+r.dataset.i];
    if (MD && MD.candles.length && t.t_in < MD.candles[0].time) { r.style.opacity = .55; r.title = "Older than this chart's history"; }
    r.onmouseenter = () => { TH = t; }; r.onmouseleave = () => { TH = null; };
    r.onclick = () => { if (!MD || t.t_in < MD.candles[0].time) return; const k = MD.candles.findIndex(c => c.time >= t.t_in); if (k >= 0) MC.timeScale().setVisibleLogicalRange({from: k - 60, to: k + 60}); };
  });
}

// ---------- research note under the chart: business, results, finances, valuation, industry, economy, SWOT, score ----------
let RPT = null, RSEQ = 0;
const rf = (v, d = 0) => v == null || !isFinite(v) ? "–" : Number(v).toLocaleString("en-IN", {maximumFractionDigits: d, minimumFractionDigits: d});
const rsg = (v, d = 0) => v == null ? "–" : (v > 0 ? "+" : "") + rf(v, d);
async function rload() {
  const el = $("rpt"); if (!el) return;
  if (!MSYM || isIdx(MSYM)) { el.innerHTML = ""; RPT = null; return; }
  if (RPT && RPT.sym === MSYM) return;
  const seq = ++RSEQ, sym = MSYM;
  el.innerHTML = `<div class="rp"><div class="rp-load"><span class="rp-spin"></span>Building the research note for <b>${esc(sym)}</b> from NSE filings… (first time takes up to 20 s)</div></div>`;
  try {
    const r = await (await fetch("/api/research?sym=" + encodeURIComponent(sym))).json();
    if (seq !== RSEQ || sym !== MSYM) return;
    if (r.error) { el.innerHTML = ""; return; }
    RPT = r; rdraw();
  } catch (e) { if (seq === RSEQ) el.innerHTML = '<div class="rp"><div class="muted">Research note unavailable right now.</div></div>'; }
}
function ring(score, grade) {
  const c = 2 * Math.PI * 34, col = score >= 75 ? "var(--green)" : score >= 62 ? "var(--amber)" : score >= 48 ? "var(--amber)" : score >= 35 ? "var(--amber)" : "var(--red)";
  return `<svg viewBox="0 0 84 84" class="rp-ring"><circle cx="42" cy="42" r="34" fill="none" stroke="var(--bg)" stroke-width="8"/>
    <circle cx="42" cy="42" r="34" fill="none" stroke="${col}" stroke-width="8" stroke-linecap="round" stroke-dasharray="${c}" stroke-dashoffset="${c}" transform="rotate(-90 42 42)" style="--to:${c * (1 - (score || 0) / 100)}" class="rp-arc"/>
    <text x="42" y="44" text-anchor="middle" font-size="22" font-weight="800" fill="${col}" font-family="Inter">${score ?? "–"}</text>
    <text x="42" y="58" text-anchor="middle" font-size="8.5" font-weight="700" fill="var(--soft)" font-family="Inter">OUT OF 100</text></svg>
    <div class="rp-grade" style="color:${col}">${esc(grade || "")}</div>`;
}
function qchart(rs) {
  if (!rs.length) return '<div class="muted">No quarterly results filed with NSE.</div>';
  const W = 320, H = 120, n = rs.length, bw = W / n, mx = Math.max(...rs.map(x => x.income || 0), 1), pm = Math.max(...rs.map(x => Math.abs(x.profit || 0)), 1);
  const bars = rs.map((x, i) => { const h = (x.income || 0) / mx * (H - 38); return `<rect x="${i * bw + bw * .16}" y="${H - 18 - h}" width="${bw * .68}" height="${h}" rx="2" fill="rgba(11,95,68,.14)" class="rp-bar" style="animation-delay:${i * .05}s"><title>${x.label}: income ₹${rf(x.income)} cr</title></rect>`; }).join("");
  const pts = rs.map((x, i) => x.profit == null ? null : [i * bw + bw / 2, H - 18 - (x.profit > 0 ? x.profit / pm * (H - 46) : 0) - 4, x]).filter(Boolean);
  const line = pts.length > 1 ? `<polyline points="${pts.map(p => p[0] + "," + p[1]).join(" ")}" fill="none" stroke="var(--green)" stroke-width="2" class="rp-line"/>` : "";
  const dots = pts.map(([x, y, r]) => `<circle cx="${x}" cy="${y}" r="3.2" fill="${r.profit >= 0 ? "var(--green)" : "var(--red)"}"><title>${r.label}: profit ₹${rf(r.profit)} cr</title></circle>`).join("");
  const labs = rs.map((x, i) => `<text x="${i * bw + bw / 2}" y="${H - 5}" text-anchor="middle" font-size="9" fill="var(--soft)">${x.label}</text>`).join("");
  return `<svg viewBox="0 0 ${W} ${H}" class="rp-q">${bars}${line}${dots}${labs}</svg><div class="rp-leg"><i style="background:rgba(11,95,68,.14)"></i>Income (bars) <i style="background:var(--green);height:3px"></i>Profit (line) · ₹ crore, from NSE filings</div>`;
}
function rdraw() {
  const r = RPT, el = $("rpt"), t = r.ttm || {}, sec = r.sector_strength || {}, tech = r.tech || {};
  const sc = Object.entries(r.scores || {}).filter(([, v]) => v != null);
  const bar = v => `<div class="rp-sb"><i style="width:${v * 10}%;background:${v >= 7 ? "var(--green)" : v >= 5 ? "var(--amber)" : "var(--red)"}"></i></div>`;
  const lo = r.low52, hi = r.high52, pos = lo && hi && r.ltp ? Math.max(0, Math.min(100, (r.ltp - lo) / (hi - lo) * 100)) : null;
  const peVs = r.pe && r.sector_pe ? r.pe / r.sector_pe : null;
  const push = e => e.push === 1 ? '<b class="up">▲ helping now</b>' : e.push === -1 ? '<b class="down">▼ hurting now</b>' : e.push === 0 ? '<b style="color:var(--amber-ink)">⚠ big swing</b>' : '<span class="muted">steady</span>';
  const eff = e => e.effect > 0 ? "helps when it rises" : e.effect < 0 ? "hurts when it rises" : "matters both ways";
  const effInr = e => e.factor === "inr" ? (e.effect > 0 ? "helps when the rupee weakens" : e.effect < 0 ? "hurts when the rupee weakens" : "matters both ways") : e.factor === "rates" ? (e.effect > 0 ? "helps when rates fall" : "matters both ways") : eff(e);
  const sw = r.swot || {};
  el.innerHTML = `<div class="rp">
    <div class="rp-top">
      <div class="rp-id"><div class="h">RESEARCH NOTE · ${esc(new Date(r.built * 1000).toLocaleDateString("en-IN", {day: "2-digit", month: "short", year: "numeric"}))}</div>
        <div class="rp-name">${esc(r.name || r.sym)}</div>
        <div class="rp-tags">${[r.macro, r.sector, r.industry, r.basic].filter(Boolean).map(x => `<span>${esc(x)}</span>`).join("<em>›</em>")}${r.index ? `<span class="b">${esc(r.index)}</span>` : ""}</div></div>
      <div class="rp-score">${ring(r.total, r.grade)}</div>
      <div class="rp-sc">${sc.map(([k, v]) => `<div class="rp-sr"><span>${esc(k)}</span>${bar(v)}<b>${v.toFixed(1)}</b></div>`).join("")}</div>
    </div>

    <div class="rp-sec"><div class="h">IN SIMPLE WORDS</div>
      ${r.summary.map(l => `<p>${esc(l)}</p>`).join("")}
      ${r.wiki ? `<p class="rp-wiki">${esc(r.wiki.text)} ${r.wiki.url ? `<a href="${esc(r.wiki.url)}" target="_blank" rel="noopener">Wikipedia ↗</a>` : ""}</p>` : ""}</div>

    <div class="rp-grid">
      <div class="rp-card"><div class="h">RESULTS · LAST ${r.results.length} QUARTERS</div>${qchart(r.results)}
        <div class="rp-kv"><div>12-month income<b>₹${rf(t.income)} cr</b></div><div>12-month profit<b class="${(t.profit || 0) >= 0 ? "up" : "down"}">₹${rf(t.profit)} cr</b></div>
          <div>Profit on ₹100 sales<b>₹${rf(t.margin, 1)}</b><span>typical ~₹${t.norm}</span></div><div>Income growth<b class="${(t.g_inc || 0) >= 0 ? "up" : "down"}">${rsg(t.g_inc)}%</b><span>vs a year ago</span></div>
          <div>Profit growth<b class="${(t.g_pat || 0) >= 0 ? "up" : "down"}">${rsg(t.g_pat)}%</b><span>vs a year ago</span></div><div>Profitable quarters<b>${t.profit_q} of ${t.n_q}</b></div></div></div>

      <div class="rp-card"><div class="h">FINANCES & VALUATION</div>
        <div class="rp-kv"><div>Market value<b>₹${rf(r.mcap_cr)} cr</b></div><div>Price ÷ yearly profit (P/E)<b>${rf(r.pe, 1)}×</b><span>sector ~${rf(r.sector_pe, 1)}×</span></div>
          ${r.financial ? `<div>Debt check<b>n/a</b><span>banks & lenders borrow by design</span></div>` : `<div>Debt ÷ own capital<b class="${(r.balance.de ?? 0) < 1 ? "up" : "down"}">${rf(r.balance.de, 2)}×</b><span>last detailed filing ${esc(r.balance.as_of || "–")} · own business</span></div>`}
          <div>Delivery today<b>${rf(r.delivery, 1)}%</b><span>shares actually taken home</span></div></div>
        ${peVs ? `<div class="rp-gl"><span>Cheaper than sector</span><span>Same</span><span>Costlier</span></div><div class="rp-g"><i style="left:${Math.max(2, Math.min(98, (peVs - .4) / 1.6 * 100))}%"></i></div>` : ""}
        ${pos != null ? `<div class="h" style="margin-top:10px">52-WEEK RANGE</div><div class="rp-rg"><span>₹${rf(lo, 1)}</span><div><i style="left:${pos}%"></i></div><span>₹${rf(hi, 1)}</span></div>` : ""}
        <div class="rp-kv" style="margin-top:6px"><div>1-year return<b class="${(tech.ret1y || 0) >= 0 ? "up" : "down"}">${rsg(tech.ret1y, 1)}%</b></div><div>vs Nifty (3 months)<b class="${(tech.rs63 || 0) >= 0 ? "up" : "down"}">${rsg(tech.rs63, 1)}</b></div></div></div>

      <div class="rp-card"><div class="h">INDUSTRY · ${esc(r.basic || r.industry || "")}</div>
        <p class="rp-p">${esc(r.what)}</p>
        <div class="rp-kv"><div>${esc(sec.sector || "Sector")} · 3 months<b class="${(sec.sector_3m || 0) >= 0 ? "up" : "down"}">${rsg(sec.sector_3m, 1)}%</b></div><div>Nifty · 3 months<b class="${(sec.nifty_3m || 0) >= 0 ? "up" : "down"}">${rsg(sec.nifty_3m, 1)}%</b></div></div>
        ${r.peers.length ? `<table class="rp-t"><tr><th>Peers</th><th>Value ₹ cr</th><th>P/E</th></tr>${r.peers.map(p => `<tr data-s="${esc(p.sym)}"><td><b>${esc(p.sym)}</b> <span class="muted">${esc(p.name)}</span></td><td>${rf(p.mcap_cr)}</td><td>${rf(p.pe, 1)}</td></tr>`).join("")}</table>` : ""}</div>

      <div class="rp-card"><div class="h">ECONOMY · WHAT MOVES THIS BUSINESS</div>
        ${r.economy.map(e => `<div class="rp-ec"><div><b>${esc(e.name)}</b> <span class="muted">· ${effInr(e)}</span><div class="muted">${esc(e.why)}</div></div>
          <div class="rp-ecr">${e.reading ? `<span class="mono">${rsg(e.reading.chg3m, 1)}% <span class="muted">3 mo</span></span><br>` : ""}${push(e)}</div></div>`).join("") || '<div class="muted">No specific drivers.</div>'}</div>
    </div>

    <div class="rp-swot">${[["Strengths", "s"], ["Weaknesses", "w"], ["Opportunities", "o"], ["Threats", "t"]].map(([k, c]) => `<div class="rp-sw ${c}"><div class="h">${k.toUpperCase()}</div><ul>${(sw[k] || []).map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>`).join("")}</div>
    <div class="rp-foot">Rules-based note built from ${esc(r.sources.join(" · "))}. The score weighs business ${r.weights.Business}, growth ${r.weights.Growth}, profitability ${r.weights.Profitability}, financial health ${r.weights["Financial health"]}, valuation ${r.weights.Valuation}, industry & economy ${r.weights["Industry & economy"]}, momentum ${r.weights.Momentum}. Debt figures come from NSE's older detailed filing (date shown). Not investment advice.</div>
  </div>`;
  el.querySelectorAll(".rp-t tr[data-s]").forEach(tr => tr.onclick = () => { MSYM = tr.dataset.s; typeof loadChart === "function" ? loadChart() : mload(); });
}

window.labShow = (sym, strat, tf) => { TSTRAT = strat || "candidate"; TEXIT = ""; LAY.trades = true; MSYM = sym; MTF = tf || (isIdx(sym) ? "5m" : "1d"); $("modal").style.display = "flex"; $("tip").style.display = "none"; $("msum").textContent = `Loading chart for ${sym}.`; clearTimeout(MQ); MQ = null; loadChart(); $("mx").focus(); };
window.openChart = openChart;     // tiles and cards call it from their HTML
window.addEventListener("bml-themechange", () => { if (typeof D !== "undefined" && D) { draw(); beads(); if (typeof cards === "function") cards(); } applyChartTheme(); });
};
