/* Bharat Market Lab — sector panel module (shared by standalone /sector.html
 * and embedded /terminal.html shadow root without unsafe-eval). */
window.BML_PANELS = window.BML_PANELS || {};
window.BML_PANELS["sector"] = function (document) {
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const pc = (x, d = 2) => {
  if (x == null || isNaN(x)) return "–";
  let v = Math.round(Number(x) * 1e6) / 1e6;
  if (v === 0) return "0.00%";
  if (Math.abs(v) < 0.01) { const bp = v * 100; return (bp > 0 ? "+" : "−") + Math.abs(bp).toFixed(2) + " bp"; }
  return (v > 0 ? "+" : "−") + Math.abs(v).toFixed(d) + "%";
};
const cls = x => x > 0 ? "up" : x < 0 ? "down" : "";
const rs = x => x == null ? "–" : "₹" + Number(x).toLocaleString("en-IN", {minimumFractionDigits: 2, maximumFractionDigits: 2});
const RL = {today: "Today", w1: "1 week", m1: "1 month", m3: "3 months"};
const IST = d => new Date(d).toLocaleDateString("en-IN", {timeZone: "Asia/Kolkata", day: "numeric"});
const BADQ = {stale: 1, invalid: 1, unavailable: 1, unverified: 1};
function ixStat(q, short) {
  const st = q && q.status;
  if (!st) return q && q.live ? "live" : "";
  const a = q.age_sec;
  const ago = a == null || !isFinite(a) ? "" : a < 60 ? Math.round(a) + "s" : a < 3600 ? Math.round(a / 60) + "m" : a < 86400 ? Math.round(a / 3600) + "h" : Math.round(a / 86400) + "d";
  if (st === "fresh") return q.is_live || q.live ? "live" : "fresh · not live";
  if (st === "closed") return "closed · official/last print";
  if (st === "delayed") return "delayed" + (ago ? " · " + ago + " old" : "");
  if (st === "stale") return "STALE" + (ago ? " · last data " + ago + " old" : "") + " — not current";
  if (st === "unavailable") return "unavailable";
  if (st === "invalid") return "invalid value — not shown";
  if (st === "unverified") return "unverified time — not current";
  return String(st).toUpperCase();
}
function nowLabel() {
  if (!DATA) return "Now";
  const st = DATA.status;
  if (DATA.market === "open" && st === "fresh") return "Now · live";
  if (st === "delayed") return "Now · delayed";
  if (st === "closed" || DATA.market === "closed" || DATA.market === "pre-open") return "Now · closed session";
  return "Now · not live";
}
let ST = {view: "horizon", range: "today", sector: null, stock: null}, DATA = null, AT = null, PLAY = null, SEEN = {};

// ---------- routing: #/ , #/sector/Energy , #/stock/RELIANCE ----------
function go(view, arg) {
  if (view === "horizon") location.hash = "#/";
  else location.hash = `#/${view}/${encodeURIComponent(arg)}`;
}
addEventListener("hashchange", route);
function route() {
  const [, v, a] = location.hash.split("/");
  ST.view = v === "sector" ? "sector" : v === "stock" ? "stock" : "horizon";
  ST.sector = v === "sector" ? decodeURIComponent(a) : ST.view === "stock" ? ST.sector : null;
  ST.stock = v === "stock" ? decodeURIComponent(a) : null;
  AT = null; load(true);
}
$("ranges").onclick = e => { const r = e.target.dataset.r; if (!r) return; ST.range = r; [...$("ranges").children].forEach(b => b.classList.toggle("on", b.dataset.r === r)); AT = null; load(true); };

// ---------- search ----------
let QT;
$("q").oninput = () => { clearTimeout(QT); QT = setTimeout(async () => {
  const q = $("q").value.trim(); if (!q) { $("results").style.display = "none"; return; }
  const r = await (await fetch("/api/search?q=" + encodeURIComponent(q))).json();
  $("results").innerHTML = r.map(x => x.type === "sector" ? `<div data-sec="${esc(x.name)}"><b>${esc(x.name)}</b><span class="muted">sector</span></div>`
    : `<div data-sym="${esc(x.sym)}"><span><b>${esc(x.sym)}</b> <span class="muted">${esc((x.name || "").slice(0, 26))}</span></span><span class="${cls(x.pct)} mono">${pc(x.pct)}</span></div>`).join("") || '<div class="muted">Nothing found</div>';
  $("results").style.display = "block"; }, 180); };
$("results").onclick = e => { const d = e.target.closest("div"); if (!d) return; $("results").style.display = "none"; $("q").value = "";
  if (d.dataset.sec) go("sector", d.dataset.sec); else if (d.dataset.sym) go("stock", d.dataset.sym); };
document.addEventListener("click", e => { if (!e.target.closest(".search")) $("results").style.display = "none"; });

// ---------- loading ----------
async function load(fresh) {
  if (fresh) $("view").insertAdjacentHTML("beforeend", '<div class="loading" id="ld">Loading…</div>');
  try {
    const st = await (await fetch("/api/status")).json();
    if (!st.classified) { $("view").innerHTML = `<div class="loading">Preparing the map: ${esc(st.progress || "starting")}…</div>`; setTimeout(() => load(true), 4000); return; }
    const url = ST.view === "horizon" ? `/api/horizon?range=${ST.range}` : ST.view === "sector" ? `/api/sector?name=${encodeURIComponent(ST.sector)}&range=${ST.range}` : `/api/stock?sym=${encodeURIComponent(ST.stock)}`;
    const d = await (await fetch(url)).json();
    if (d.error) throw new Error(d.error);
    DATA = d;
    crumbs();
    if (ST.view === "horizon") horizon(fresh); else if (ST.view === "sector") sector(fresh); else stock(fresh);
    flash();
  } catch (e) { $("view").innerHTML = `<div class="loading">Could not load (${esc(e.message)}). Retrying…</div>`; }
}
function crumbs() {
  const c = ['<a onclick="go(\'horizon\')">All sectors</a>'];
  if (ST.view === "horizon") c.push("");
  if (ST.view === "sector") c.push(`<span class="cur">${esc(DATA.name)}</span>`);
  if (ST.view === "stock") { if (DATA.sector) c.push(`<a onclick="go('sector','${esc(DATA.sector.name)}')">${esc(DATA.sector.name)}</a>`); c.push(`<span class="cur">${esc(DATA.sym)}</span>`); }
  $("crumbs").innerHTML = c.filter(Boolean).join(" &nbsp;›&nbsp; ");
}
function flash() {
  document.querySelectorAll("[data-k]").forEach(el => { const k = el.dataset.k, v = +el.dataset.v; if (isNaN(v)) return;
    if (k in SEEN && SEEN[k] !== v) { el.classList.remove("flash-up", "flash-down"); void el.offsetWidth; el.classList.add(v > SEEN[k] ? "flash-up" : "flash-down"); } SEEN[k] = v; });
}
const tip = $("tip");
function showTip(html, e) { tip.innerHTML = html; tip.style.display = "block"; tip.style.left = Math.min(innerWidth - 240, e.clientX + 16) + "px"; tip.style.top = Math.min(innerHeight - 180, e.clientY + 12) + "px"; }
function hideTip() { tip.style.display = "none"; }

// ================= HORIZON =================
const COLORS = v => { const a = Math.min(1, Math.abs(v || 0) / 3); return v >= 0 ? `rgb(${Math.round(160 - 120 * a)},${Math.round(215 - 55 * a)},${Math.round(175 - 85 * a)})` : `rgb(${Math.round(240 - 20 * a)},${Math.round(170 - 100 * a)},${Math.round(180 - 90 * a)})`; };
function hValues() {
  const d = DATA, secs = d.sectors.map(s => ({...s}));
  let nv = d.nifty.v;
  if (AT != null) {
    const at = (p, m) => { let v = null; for (const q of p) { if (q[0] <= m && q[1] != null) v = q[1]; } return v; };
    nv = at(d.snaps.map(s => [s.m, s.nifty]), AT);
    secs.forEach(s => { s.v = at(s.path, AT); s.trail = at(s.path, AT - 30); });
  }
  return {secs: secs.filter(s => s.v != null), nv};
}
function horizon(fresh) {
  const v = $("view");
  if (fresh || !$("hsvg")) {
    v.innerHTML = `<div class="vt"><b>Sector horizon · ${RL[ST.range]}</b><div>Higher = stronger · above the glowing NIFTY line = beating the market · click a sector to open it</div></div>
      ${ST.range === "today" ? `<div class="replay"><button id="play">▶ Replay today</button><span class="muted" id="at">${nowLabel()}</span><label class="sr-only" for="slider">Replay slider</label>
<input type="range" id="slider" min="0" max="375" value="375"></div>` : ""}
      <svg id="hsvg" class="fade-in" width="100%" height="100%"></svg>
      <div class="legend"><i style="background:var(--up)"></i>Up <i style="background:var(--down)"></i>Down &nbsp; Bigger bubble = bigger sector &nbsp; Light trail = where it was 30 minutes ago &nbsp; <span class="badge">RUNNING</span> = 1%+ ahead of NIFTY ${ST.range === "today" ? "today" : RL[ST.range]}</div>`;
    if (ST.range === "today") { $("slider").oninput = slide; $("play").onclick = play; }
  }
  drawHorizon(); hSide(); hBottom();
}
function drawHorizon() {
  const svg = $("hsvg"); if (!svg) return;
  const W = svg.clientWidth, H = svg.clientHeight, {secs, nv} = hValues();
  const L = 70, R = W - 24, T = 70, B = H - 86;
  const vals = secs.map(s => s.v).concat([nv || 0, 0]);
  const lo = Math.min(...vals) - .6, hi = Math.max(...vals) + .8;
  const Y = x => T + (hi - x) / (hi - lo) * (B - T);
  const groups = DATA.groups, gw = (R - L) / groups.length;
  const mx = Math.max(1, ...secs.map(s => s.size || 0));
  const rad = s => 17 + 24 * Math.sqrt((s.size || mx * .05) / mx);
  let g = `<defs><linearGradient id="bgud" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="rgba(11,138,75,.12)"/><stop offset="${Math.max(0, Math.min(1, (Y(nv || 0)) / H))}" stop-color="rgba(11,138,75,.06)"/><stop offset="${Math.max(0, Math.min(1, (Y(nv || 0)) / H))}" stop-color="rgba(220,38,69,.06)"/><stop offset="1" stop-color="rgba(220,38,69,.12)"/></linearGradient>
    <filter id="glow"><feGaussianBlur stdDeviation="3" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>
    <rect x="0" y="0" width="${W}" height="${H}" fill="url(#bgud)"/>`;
  const step = hi - lo > 8 ? 2 : hi - lo > 4 ? 1 : .5;
  for (let x = Math.ceil(lo / step) * step; x <= hi; x += step) g += `<line x1="${L}" x2="${R}" y1="${Y(x)}" y2="${Y(x)}" stroke="var(--line2)"/><text x="${L - 8}" y="${Y(x) + 4}" font-size="10.5" fill="var(--soft)" text-anchor="end">${x > 0 ? "+" : ""}${+x.toFixed(1)}%</text>`;
  if (nv != null) {
    g += `<line x1="${L}" x2="${R}" y1="${Y(nv + 1)}" y2="${Y(nv + 1)}" stroke="var(--green)" stroke-dasharray="5 5" opacity=".55"/><text x="${L + 6}" y="${Y(nv + 1) - 5}" font-size="10" font-weight="700" fill="var(--green)" letter-spacing=".8">RUNNING ZONE · 1%+ AHEAD OF NIFTY</text>`;
    g += `<line x1="${L - 40}" x2="${R}" y1="${Y(nv)}" y2="${Y(nv)}" stroke="var(--forest)" stroke-width="2.2" filter="url(#glow)"/>
      <g><rect x="6" y="${Y(nv) - 14}" width="92" height="28" rx="7" fill="var(--forest)"/><text x="52" y="${Y(nv) - 2}" fill="var(--on-brand)" font-size="10" font-weight="800" text-anchor="middle" letter-spacing=".5">NIFTY 50</text><text x="52" y="${Y(nv) + 10}" fill="var(--on-brand)" font-size="11" font-weight="700" text-anchor="middle">${pc(nv)}</text></g>
      <text x="8" y="${Y(nv) - 22}" font-size="9.5" font-weight="700" fill="var(--green)">▲ BEATING</text><text x="8" y="${Y(nv) + 30}" font-size="9.5" font-weight="700" fill="var(--red)">▼ TRAILING</text>`;
  }
  groups.forEach((grp, i) => {
    const gs = secs.filter(s => s.group === grp), avg = gs.length ? gs.reduce((a, s) => a + s.v, 0) / gs.length : null;
    g += `<text x="${L + gw * i + gw / 2}" y="${H - 52}" font-size="10.5" font-weight="800" fill="var(--muted)" text-anchor="middle" letter-spacing="1">${grp.toUpperCase()}</text>
      <text x="${L + gw * i + gw / 2}" y="${H - 36}" font-size="11" font-weight="600" text-anchor="middle" fill="${avg >= 0 ? "var(--green)" : "var(--red)"}">${avg == null ? "" : pc(avg)}</text>`;
    gs.sort((a, b) => b.v - a.v).forEach((s, j) => { s.x = L + gw * i + gw * (j + 1) / (gs.length + 1) + (j % 2 ? 8 : -8); s.y = Y(s.v); s.r = rad(s); });
  });
  // keep bubbles from sitting on each other: nudge sideways inside their column, height stays the truth
  for (let it = 0; it < 80; it++) {
    let moved = false;
    for (let i = 0; i < secs.length; i++) for (let j = i + 1; j < secs.length; j++) {
      const A = secs[i], Bb = secs[j], dx = Bb.x - A.x, dy = Bb.y - A.y, dist = Math.hypot(dx, dy), need = A.r + Bb.r + 4;
      if (dist < need) { const push = (need - dist) / 2 * (dx >= 0 ? 1 : -1) || 1; A.x -= push; Bb.x += push; moved = true; }
      // keep labels from overlapping: vertical separation when bubbles are close horizontally
      if (Math.abs(dx) < Math.max(A.r, Bb.r) + 26 && Math.abs(dy) < Math.max(A.r, Bb.r) + 30) {
        const pushV = (Math.max(A.r, Bb.r) + 30 - Math.abs(dy)) / 2 * (dy >= 0 ? 1 : -1) || 1;
        A.y -= pushV * 0.5; Bb.y += pushV * 0.5; moved = true;
      }
    }
    secs.forEach(s => { const i = groups.indexOf(s.group), lo = L + gw * i + s.r + 2, hi2 = L + gw * (i + 1) - s.r - 2; s.x = Math.max(lo, Math.min(hi2, s.x)); });
    if (!moved) break;
  }
  // tails and bubbles: kept as persistent nodes so they glide to new positions
  let tails = "", bubs = "";
  secs.forEach(s => {
    const run = nv != null && s.v - nv >= 1;
    if (s.trail != null && Math.abs(Y(s.trail) - s.y) > 2) tails += `<line x1="${s.x}" x2="${s.x}" y1="${Y(s.trail)}" y2="${s.y}" stroke="${s.v >= s.trail ? "var(--green)" : "var(--red)"}" stroke-opacity=".28" stroke-width="${Math.max(3, s.r * .5)}" stroke-linecap="round"/>`;
    bubs += `<g class="bub" data-s="${esc(s.name)}" style="transform:translate(${s.x}px,${s.y}px)">
      ${run ? `<circle class="run" r="${s.r + 6}" fill="none" stroke="var(--green)" stroke-width="2"/><circle r="${s.r + 10}" fill="none" stroke="var(--green)" stroke-opacity=".25"/>` : ""}
      <circle class="b" r="${s.r}" fill="${COLORS(s.v)}" stroke="${s.v >= 0 ? "var(--forest)" : "var(--red)"}" stroke-width="1.2" fill-opacity=".92"/>
      ${run ? `<g transform="translate(0,${-s.r - 16})"><rect x="-30" y="-8" width="60" height="15" rx="4" fill="var(--green)"/><text y="3" font-size="9" font-weight="800" fill="var(--on-brand)" text-anchor="middle" letter-spacing=".6">RUNNING</text></g>` : ""}
      <text y="-1" font-size="${s.r > 28 ? 12 : 10.5}" font-weight="800" fill="var(--forest-dark)" text-anchor="middle">${esc(s.name)}</text>
      <text y="13" font-size="${s.r > 28 ? 11.5 : 10}" font-weight="600" fill="var(--forest-dark)" text-anchor="middle" data-k="hs:${esc(s.name)}" data-v="${s.v}">${pc(s.v)}</text></g>`;
  });
  const keep = svg.querySelector("#bubs");
  if (keep && svg.dataset.range === ST.range) {
    svg.querySelector("#static").innerHTML = g; svg.querySelector("#tails").innerHTML = tails;
    // move existing bubbles (CSS transitions glide them), add new ones
    const tmp = document.createElementNS("http://www.w3.org/2000/svg", "g"); tmp.innerHTML = bubs;
    [...tmp.children].forEach(n => { const old = keep.querySelector(`[data-s="${CSS.escape(n.dataset.s)}"]`); if (old) { old.style.transform = n.style.transform; old.innerHTML = n.innerHTML; } else keep.appendChild(n); });
  } else { svg.dataset.range = ST.range; svg.innerHTML = `<g id="static">${g}</g><g id="tails">${tails}</g><g id="bubs">${bubs}</g>`; }
  svg.querySelectorAll(".bub").forEach(b => {
    b.onclick = () => go("sector", b.dataset.s);
    b.onmousemove = e => { const s = DATA.sectors.find(x => x.name === b.dataset.s); if (!s) return;
      showTip(`<b>${esc(s.name)}</b> <span class="muted">${esc(s.index)}</span><table><tr><td>${RL[ST.range]}</td><td class="${cls(s.v)}">${pc(s.v)}</td></tr><tr><td>Rank</td><td>#${s.rank} of 20</td></tr><tr><td>Stocks inside</td><td>${s.n}</td></tr>${s.rank_open ? `<tr><td>At the open</td><td>#${s.rank_open}</td></tr>` : ""}</table><div class="muted" style="margin-top:4px">Click to open</div>`, e); };
    b.onmouseleave = hideTip;
  });
}
function nowMin() { const s = DATA.snaps; return s.length ? s.at(-1).m : 0; }
function slide() { const v = +$("slider").value; AT = v >= nowMin() ? null : v; $("at").textContent = AT == null ? nowLabel() : "At " + hm(AT); drawHorizon(); }
function hm(m) { const t = 555 + m; return String(Math.floor(t / 60)).padStart(2, "0") + ":" + String(t % 60).padStart(2, "0"); }
function play() {
  if (PLAY) { clearInterval(PLAY); PLAY = null; $("play").textContent = "▶ Replay today"; return; }
  if (!DATA.snaps.length) return;
  AT = DATA.snaps[0].m; $("play").textContent = "⏸ Pause";
  PLAY = setInterval(() => { AT += 5; if (AT >= nowMin()) { AT = null; clearInterval(PLAY); PLAY = null; $("play").textContent = "▶ Replay today"; }
    $("slider").value = AT ?? 375; $("at").textContent = AT == null ? nowLabel() : "At " + hm(AT); drawHorizon(); }, 380);
}
function hSide() {
  const d = DATA, secs = d.sectors.filter(s => s.v != null).sort((a, b) => b.v - a.v), mx = Math.max(1, ...secs.map(s => Math.abs(s.v)));
  const cl = d.climb.map(c => ({...c, d: c.from - c.to}));
  let placed = false, list = "";
  secs.forEach((s, i) => { if (!placed && d.nifty.v != null && s.v < d.nifty.v) { list += `<div class="niftysep"><span>NIFTY 50</span><span>${pc(d.nifty.v)}</span></div>`; placed = true; }
    list += `<div class="row" onclick="go('sector','${esc(s.name)}')"><span class="muted">${i + 1}</span><span>${esc(s.name)}</span><div class="bar" style="width:${Math.abs(s.v) / mx * 100}%;background:${s.v >= 0 ? "var(--up)" : "var(--down)"}"></div><span class="mono ${cls(s.v)}" style="text-align:right;font-size:12px" data-k="hl:${esc(s.name)}" data-v="${s.v}">${pc(s.v)}</span></div>`; });
  const since = ST.range === "today" ? "Today · since the open" : `${RL[ST.range]} · vs last week`;
  $("side").innerHTML = (d.themes.length ? `<h3>Themes beating NIFTY <small>Today · middle stock</small></h3>` + d.themes.map(t => `<div class="kv"><span><b>${esc(t.name)}</b><div class="muted" style="font-size:11px">${esc(t.parent || "")}</div></span><span class="mono" style="text-align:right">${t.beat} of ${t.n}<br><span class="up">${pc(t.pct)}</span></span></div>`).join("") + `<div class="muted" style="font-size:11px;margin-top:4px">NSE has no index for these groups — each shows its middle stock (half its stocks did better, half worse), and how many of its stocks beat NIFTY.</div>` : "")
    + `<h3>Climbing the ranks <small>${since}</small></h3>` + (cl.filter(c => c.d > 0).sort((a, b) => b.d - a.d).slice(0, 4).map(c => `<div class="kv"><span>${esc(c.name)}</span><span class="mono">#${c.from} → #${c.to} <b class="up">▲${c.d}</b></span></div>`).join("") || '<div class="muted">Builds through the day.</div>')
    + `<h3>Slipping</h3>` + (cl.filter(c => c.d < 0).sort((a, b) => a.d - b.d).slice(0, 4).map(c => `<div class="kv"><span>${esc(c.name)}</span><span class="mono">#${c.from} → #${c.to} <b class="down">▼${-c.d}</b></span></div>`).join("") || '<div class="muted">–</div>')
    + `<h3>23 watched · 20 with priced constituents today · ${RL[ST.range]} <small>above the line = beating NIFTY</small></h3>${list}`
    + `<h3>News &amp; policy radar <small>last 30 days · headlines as published</small></h3>` + d.news.map(h => newsItem(h, h.sector)).join("")
    + `<h3>How to read the map</h3><div class="muted" style="font-size:12px">Every sector is a bubble. Its height is its move ${RL[ST.range].toLowerCase()}, and the glowing line is NIFTY 50: above it = beating the market. <span class="up">Green</span> / <span class="down">red</span> = up / down. A bigger bubble = a bigger sector (the market value of its stocks). The light trail shows where it was 30 minutes ago. Sector moves here are official NSE/BSE sector-index values (Yahoo/NSE), not the equal-weighted constituent breadth calculated on the landing pulse.</div>
      <div class="muted" style="font-size:11px;margin-top:10px">Screener output · not investment advice</div>`;
}
function newsItem(h, sec) {
  const d = new Date(h.time);
  return `<div class="newsi"><div class="d"><b>${IST(h.time)}</b>${d.toLocaleDateString("en-IN", {timeZone: "Asia/Kolkata", month: "short"})}</div><div><span class="tg ${h.tag[0]}">${h.tag}</span>
    <div style="font-weight:600;margin-top:3px"><a href="${esc(h.link)}" target="_blank" rel="noopener">${esc(h.title)}</a></div><div class="muted" style="font-size:11px">${esc(h.source)}</div>
    ${sec && h.since != null ? `<span class="chipx">${esc(sec)} since <b class="${cls(h.since)}">${pc(h.since)}</b></span>` : ""}</div></div>`;
}
// bottom: a line with headline pins
function lineChart(el, title, sub, ch, labels) {
  const box = $(el);
  if (!ch) { box.innerHTML = `<div class="btitle">${title}</div><div class="muted" style="margin-top:20px">The price history loads in the background on the first start (a few minutes)…</div>`; return; }
  box.innerHTML = `<div class="btitle">${title}<small>${sub}</small></div><svg></svg>`;
  const svg = box.querySelector("svg"), W = svg.clientWidth || 900, H = 118, L = 6, R = W - 46, T = 26, B = H - 16;
  const all = [...ch.a, ...(ch.b || [])].filter(x => x != null), lo = Math.min(...all), hi = Math.max(...all);
  const X = i => L + i / (ch.dates.length - 1) * (R - L), Y = v => T + (hi - v) / ((hi - lo) || 1) * (B - T);
  const pts = arr => arr.map((v, i) => v == null ? null : `${X(i)},${Y(v)}`).filter(Boolean).join(" ");
  let g = `<line x1="${L}" x2="${R}" y1="${Y(100)}" y2="${Y(100)}" stroke="var(--ink)" stroke-opacity=".1" stroke-dasharray="3 4"/>`;
  if (ch.b) {
    const poly = ch.a.map((v, i) => `${X(i)},${Y(v)}`).concat(ch.b.map((v, i) => `${X(i)},${Y(v)}`).reverse()).join(" ");
    g += `<polygon points="${poly}" fill="${ch.a.at(-1) >= ch.b.at(-1) ? "rgba(34,160,90,.13)" : "rgba(220,38,69,.13)"}"/>`;
    g += `<polyline fill="none" stroke="var(--soft)" stroke-width="1.5" points="${pts(ch.b)}"/>`;
  }
  g += `<polyline fill="none" stroke="${ch.b ? "var(--forest)" : "var(--muted)"}" stroke-width="1.8" points="${pts(ch.a)}" stroke-dasharray="2000" stroke-dashoffset="2000"><animate attributeName="stroke-dashoffset" to="0" dur="1.2s" fill="freeze"/></polyline>`;
  g += `<text x="${R + 4}" y="${Y(ch.a.at(-1)) + 4}" font-size="10" font-weight="700" fill="${ch.b ? "var(--forest)" : "var(--muted)"}">${ch.a.at(-1).toFixed(1)}</text>`;
  if (ch.b) g += `<text x="${R + 4}" y="${Y(ch.b.at(-1)) + (Math.abs(Y(ch.b.at(-1)) - Y(ch.a.at(-1))) < 10 ? 14 : 4)}" font-size="10" fill="var(--soft)">${ch.b.at(-1).toFixed(1)}</text>`;
  const months = {}; ch.dates.forEach((d, i) => { const m = d.slice(0, 7); if (!(m in months)) months[m] = i; });
  Object.entries(months).forEach(([m, i]) => { if (i > 0) g += `<line x1="${X(i)}" x2="${X(i)}" y1="${T}" y2="${B}" stroke="var(--ink)" stroke-opacity=".06"/>`; g += `<text x="${X(i) + 2}" y="${H - 2}" font-size="10" fill="var(--soft)">${new Date(m + "-01").toLocaleDateString("en-IN", {month: "short"})}</text>`; });
  Object.entries(ch.pins || {}).forEach(([d, ps]) => { const i = ch.dates.indexOf(d); if (i < 0) return;
    const y0 = Y(ch.a[i]); g += `<line x1="${X(i)}" x2="${X(i)}" y1="${8}" y2="${y0}" stroke="var(--ink)" stroke-opacity=".14" stroke-dasharray="2 2"/><circle cx="${X(i)}" cy="${y0}" r="2.5" fill="var(--muted)"/>`;
    ps.slice(0, 3).forEach((p, j) => { const c = p.tag === "R" ? "var(--forest)" : p.tag === "P" ? "var(--amber)" : "var(--muted)";
      g += `<g class="pin" data-t="${esc(p.title)}" data-s="${esc(p.source)}" data-l="${esc(p.link)}"><circle cx="${X(i)}" cy="${8 + j * 12}" r="6" fill="var(--panel)" stroke="${c}" stroke-width="1.3"/><text x="${X(i)}" y="${11 + j * 12}" font-size="7.5" font-weight="800" fill="${c}" text-anchor="middle">${p.tag}</text></g>`; });
    if (ps.length > 3) g += `<text x="${X(i)}" y="${8 + 3 * 12 + 3}" font-size="8" fill="var(--soft)" text-anchor="middle">+${ps.length - 3}</text>`; });
  svg.innerHTML = g;
  svg.querySelectorAll(".pin").forEach(p => { p.onmousemove = e => showTip(`<div style="max-width:300px"><b style="font-size:12.5px">${esc(p.dataset.t)}</b><div class="muted">${esc(p.dataset.s)}</div></div>`, e); p.onmouseleave = hideTip; p.onclick = () => window.open(p.dataset.l, "_blank"); });
}
function hBottom() { lineChart("bottom", "NIFTY 50 and the latest catalysts", "— NIFTY 50 · pins = news (N), results (R), policy (P) · hover a pin for the headline", DATA.chart); }

// ================= SECTOR =================
function sector(fresh) {
  const d = DATA, v = $("view");
  const W = v.clientWidth, H = v.clientHeight, cx = W * .52, cy = H * .5;
  const groups = d.groups, n = groups.length;
  const angles = n === 1 ? [-90] : groups.map((_, i) => -125 + i * (360 / n));
  const RG = Math.min(W * .21, H * .25);
  const hasCards = d.news.length > 0, minX = hasCards ? 285 : 30;
  let svg = `<defs><radialGradient id="halo"><stop offset="0" stop-color="${d.ix.pct >= 0 ? "var(--green)" : "var(--red)"}" stop-opacity=".16"/><stop offset="1" stop-color="var(--panel)" stop-opacity="0"/></radialGradient></defs>
    <circle cx="${cx}" cy="${cy}" r="${RG * 1.5}" fill="url(#halo)"/>`;
  [.55, .9, 1.25].forEach(k => svg += `<circle cx="${cx}" cy="${cy}" r="${RG * k}" fill="none" stroke="var(--ink)" stroke-opacity=".04"/>`);
  let nodes = "";
  const up = d.ix.pct >= 0, hubC = up ? "var(--green)" : "var(--red)";
  // first place every group and stock, then push apart anything that overlaps, then draw
  const G = groups.map((gp, i) => { const a = angles[i] * Math.PI / 180; return {gp, a, gx: cx + Math.cos(a) * RG, gy: cy + Math.sin(a) * RG * .92}; });
  const P = [];
  G.forEach(({gp, a, gx, gy}) => {
    const shown = gp.stocks.slice(0, 14), spread = Math.min(2.6, .4 + shown.length * .19);
    shown.forEach((s, j) => {
      const t = shown.length === 1 ? 0 : (j / (shown.length - 1) - .5) * spread, dist = 58 + (j % 3) * 22;
      P.push({s, gx, gy, a, t, x: gx + Math.cos(a + t) * dist, y: gy + Math.sin(a + t) * dist * .9, r: 6 + Math.min(10, Math.abs(s.pct || 0) * 2.2)});
    });
  });
  const fixed = [{x: cx, y: cy, r: 60}, ...G.map(g => ({x: g.gx, y: g.gy, r: 30}))];
  for (let it = 0; it < 120; it++) {
    for (let i = 0; i < P.length; i++) {
      const A = P[i];
      for (let j = i + 1; j < P.length; j++) { const B2 = P[j], dx = B2.x - A.x, dy = B2.y - A.y, dd = Math.hypot(dx, dy) || .1, need = A.r + B2.r + 26;
        if (dd < need) { const k = (need - dd) / dd / 2; A.x -= dx * k; A.y -= dy * k * .6; B2.x += dx * k; B2.y += dy * k * .6; } }
      for (const F of fixed) { const dx = A.x - F.x, dy = A.y - F.y, dd = Math.hypot(dx, dy) || .1, need = A.r + F.r; if (dd < need) { A.x += dx / dd * (need - dd); A.y += dy / dd * (need - dd); } }
      A.x = Math.max(minX + A.r, Math.min(W - 70, A.x)); A.y = Math.max(58 + A.r, Math.min(H - 40, A.y));
    }
  }
  G.forEach(({gp, a, gx, gy}, i) => {
    const gc = gp.mid >= 0 ? "var(--green)" : "var(--red)", busy = Math.max(.6, Math.min(4, 4 - (gp.stocks.reduce((s, r) => s + (r.vol_ratio || 1), 0) / gp.stocks.length)));
    svg += `<line x1="${cx}" y1="${cy}" x2="${gx}" y2="${gy}" stroke="${gc}" stroke-width="${3 + Math.min(5, gp.n / 8)}" stroke-opacity=".75" stroke-linecap="round"/>
      <line x1="${cx}" y1="${cy}" x2="${gx}" y2="${gy}" stroke="var(--panel)" stroke-width="2.4" class="flow" style="animation-duration:${busy}s" opacity=".9"/>`;
    // the group's stocks, where the layout settled them
    const shown = gp.stocks.slice(0, 14), extra = gp.stocks.length - shown.length, out = a;
    P.filter(q => q.gx === gx && q.gy === gy).forEach(q => {
      const s = q.s, sx = q.x, sy = q.y, r = q.r, t = Math.atan2(sy - gy, sx - gx) - out;
      const col = (s.pct || 0) >= 0 ? COLORS(Math.max(.4, s.pct)) : COLORS(Math.min(-.4, s.pct));
      svg += `<line x1="${gx}" y1="${gy}" x2="${sx}" y2="${sy}" stroke="${(s.pct || 0) >= 0 ? "var(--green)" : "var(--red)"}" stroke-opacity=".35" stroke-width="1"/>`;
      if ((s.vol_ratio || 0) > 1.2) svg += `<line x1="${gx}" y1="${gy}" x2="${sx}" y2="${sy}" stroke="${(s.pct || 0) >= 0 ? "var(--green)" : "var(--red)"}" stroke-width="2" class="flow" style="animation-duration:${Math.max(.5, 3 - s.vol_ratio)}s"/>`;
      const lx = sx + (Math.cos(out + t) >= 0 ? r + 4 : -r - 4), anc = Math.cos(out + t) >= 0 ? "start" : "end";
      nodes += `<g class="node" data-sym="${esc(s.sym)}"><circle class="b" cx="${sx}" cy="${sy}" r="${r}" fill="${col}" stroke="${(s.pct || 0) >= 0 ? "var(--forest)" : "var(--red)"}" stroke-width="1.2" ${s.above50 ? "" : 'stroke-dasharray="3 2"'}/>
        <text x="${lx}" y="${sy - 1}" font-size="10" font-weight="800" fill="var(--ink)" text-anchor="${anc}">${esc(s.sym)}</text><text x="${lx}" y="${sy + 10}" font-size="9.5" font-weight="600" fill="${(s.pct || 0) >= 0 ? "var(--green)" : "var(--red)"}" text-anchor="${anc}" data-k="ss:${esc(s.sym)}" data-v="${s.pct}">${pc(s.pct)}</text></g>`;
    });
    if (extra > 0) { const ex = gx + Math.cos(out) * 52, ey = gy + Math.sin(out) * 46; nodes += `<g><circle cx="${ex}" cy="${ey}" r="10" fill="var(--panel)" stroke="var(--muted)"/><text x="${ex}" y="${ey + 3}" font-size="8.5" font-weight="700" fill="var(--muted)" text-anchor="middle">+${extra}</text></g>`; }
    const known50 = gp.above50_known == null ? gp.n : gp.above50_known;
    const share = known50 ? gp.above50 / known50 : 0, rr = 17, circ = 2 * Math.PI * rr;
    const aboveTxt = known50 === gp.n ? `${gp.above50} above 50-DMA` : `${gp.above50} of ${known50} known above 50-DMA`;
    nodes += `<g class="node grp" data-g="${esc(gp.name)}"><circle class="b" cx="${gx}" cy="${gy}" r="${rr}" fill="var(--panel)" stroke="${gc}" stroke-width="2"/>
      <circle cx="${gx}" cy="${gy}" r="${rr + 4}" fill="none" stroke="${gc}" stroke-width="3" stroke-dasharray="${circ * 1.24 * share} ${circ * 2}" transform="rotate(-90 ${gx} ${gy})" opacity=".8"/>
      <text x="${gx}" y="${gy + 4}" font-size="11" font-weight="800" fill="${gc}" text-anchor="middle">${gp.mid > 0 ? "+" : ""}${gp.mid == null ? "–" : gp.mid.toFixed(1)}</text>
      <text x="${gx}" y="${gy + rr + 18}" font-size="11.5" font-weight="800" fill="var(--ink)" text-anchor="middle" letter-spacing=".6">${esc(gp.name.toUpperCase())}</text>
      <text x="${gx}" y="${gy + rr + 31}" font-size="10" fill="var(--soft)" text-anchor="middle">${gp.n} stocks · ${aboveTxt}</text></g>`;
  });
  nodes += `<g class="hub"><circle cx="${cx}" cy="${cy}" r="48" fill="${hubC}" stroke="var(--panel)" stroke-width="4"/><circle cx="${cx}" cy="${cy}" r="54" fill="none" stroke="${hubC}" stroke-opacity=".3" stroke-dasharray="3 4"/>
    <text x="${cx}" y="${cy - 6}" font-size="${d.name.length > 10 ? 14 : 19}" font-weight="800" fill="var(--panel)" text-anchor="middle">${esc(d.name)}</text>
    <text x="${cx}" y="${cy + 12}" font-size="13" font-weight="700" fill="var(--panel)" text-anchor="middle" data-k="hub:${esc(d.name)}" data-v="${d.ix.pct}">${pc(d.ix.pct)}</text><text x="${cx}" y="${cy + 26}" font-size="8.5" font-weight="700" fill="var(--panel-2)" fill-opacity=".8" text-anchor="middle" letter-spacing=".8">INDEX · TODAY</text></g>`;
  const news = d.news.filter(h => h.tag !== "POLICY").slice(0, 3), pol = d.news.filter(h => h.tag === "POLICY").slice(0, 2);
  const card = items => items.map(h => `<div class="fn"><span class="tg ${h.tag[0]}">${h.tag}</span> <span class="muted" style="font-size:11px">${new Date(h.time).toLocaleDateString("en-IN", {timeZone: "Asia/Kolkata", weekday: "short", day: "numeric", month: "short"})}</span>
    <div class="t"><a href="${esc(h.link)}" target="_blank" rel="noopener">${esc(h.title)}</a></div><div class="muted" style="font-size:11px;display:flex;justify-content:space-between"><span>${esc(h.source)}</span>${h.since != null ? `<span>${esc(d.name)} since <b class="${cls(h.since)}">${pc(h.since)}</b></span>` : ""}</div></div>`).join("");
  v.innerHTML = `<div class="vt"><b>Inside ${esc(d.name)} · ${d.n} stocks in ${groups.length} groups</b><div>Centre: ${esc(d.index)} index <b class="${cls(d.ix.pct)}">${pc(d.ix.pct)}</b> · the ${d.n} stocks here <b class="${cls(d.middle)}">${pc(d.middle)}</b> (middle stock) · click a stock</div></div>
    <svg width="100%" height="100%" class="fade-in" id="ssvg">${svg}${nodes}</svg>
    ${news.length ? `<div class="fcard" style="left:14px;top:60px;width:250px"><h4>✦ News &amp; results</h4>${card(news)}</div>` : ""}
    ${pol.length ? `<div class="fcard" style="left:14px;bottom:44px;width:250px"><h4 style="color:var(--gold)">⚖ Government &amp; policy</h4>${card(pol)}</div>` : ""}
    <div class="legend"><i style="background:var(--up)"></i>Up <i style="background:var(--down)"></i>Down &nbsp; Bigger dot = bigger move today &nbsp; ◯ Solid ring = above its 50-day average &nbsp; ◌ Dashed = below &nbsp; Moving dots = more shares traded than normal</div>`;
  const all = Object.fromEntries(groups.flatMap(g => g.stocks).map(s => [s.sym, s]));
  v.querySelectorAll(".node[data-sym]").forEach(n => {
    n.onclick = () => go("stock", n.dataset.sym);
    n.onmousemove = e => { const s = all[n.dataset.sym]; showTip(`<b>${esc(s.sym)}</b> <span class="muted">${esc(s.basic || s.group)}</span><table><tr><td>Price</td><td>${rs(s.ltp)}</td></tr><tr><td>Today</td><td class="${cls(s.pct)}">${pc(s.pct)}</td></tr><tr><td>Week</td><td class="${cls(s.w1)}">${pc(s.w1)}</td></tr><tr><td>Month</td><td class="${cls(s.m1)}">${pc(s.m1)}</td></tr><tr><td>Shares traded</td><td>${s.vol_ratio != null ? s.vol_ratio.toFixed(2) + "× normal" : "–"}</td></tr><tr><td>50-day average</td><td>${s.above50 == null ? "–" : s.above50 ? "above" : "below"}</td></tr></table>`, e); };
    n.onmouseleave = hideTip;
  });
  v.querySelectorAll(".grp").forEach(n => { n.onmousemove = e => { const gp = groups.find(g => g.name === n.dataset.g); showTip(`<b>${esc(gp.name)}</b><table><tr><td>Stocks</td><td>${gp.n}</td></tr><tr><td>Middle stock today</td><td class="${cls(gp.mid)}">${pc(gp.mid)}</td></tr><tr><td>Above 50-day average</td><td>${gp.above50} of ${gp.above50_known == null ? gp.n : gp.above50_known}${(gp.above50_known != null && gp.above50_known < gp.n) ? ` (${gp.n - gp.above50_known} without history)` : ""}</td></tr></table><div class="muted" style="margin-top:4px">${gp.stocks.slice(0, 6).map(s => s.sym).join(", ")}${gp.n > 6 ? "…" : ""}</div>`, e); }; n.onmouseleave = hideTip; });
  sSide(); lineChart("bottom", `${esc(d.name)} vs NIFTY 50`, `— ${esc(d.index)} — NIFTY 50 · both start at 100 · pins = news (N), results (R), policy (P)`, d.chart);
}
function sSide() {
  const d = DATA, ix = d.ix, nf = d.nifty, ins = d.inside;
  const moved = d.rank_open && d.rank ? d.rank_open - d.rank : null;
  const rh = d.rank_hist || [];
  let spark = "";
  if (rh.length > 1) { const W = 320, H = 54, X = i => i / (rh.length - 1) * W, Y = r => 4 + (r - 1) / 19 * (H - 8);
    spark = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:${H}px;background:var(--chip-bg);border-radius:8px"><polygon points="0,${H} ${rh.map((p, i) => `${X(i)},${Y(p.rank)}`).join(" ")} ${W},${H}" fill="rgba(37,99,235,.12)"/><polyline fill="none" stroke="var(--forest)" stroke-width="2" points="${rh.map((p, i) => `${X(i)},${Y(p.rank)}`).join(" ")}"/></svg>
      <div class="muted" style="font-size:11.5px">From <b>#${rh[0].rank}</b> on ${new Date(rh[0].date).toLocaleDateString("en-IN", {day: "numeric", month: "short"})} to <b>#${rh.at(-1).rank}</b> on ${new Date(rh.at(-1).date).toLocaleDateString("en-IN", {day: "numeric", month: "short"})}</div>`; }
  const bar = (lab, a, b, note) => `<div class="kv" style="margin-top:6px"><span>${lab}</span><b>${a} of ${b}</b></div><div class="prog"><i style="width:${b ? a / b * 100 : 0}%"></i></div>${note ? `<div class="muted" style="font-size:11px;margin-top:-6px">${note}</div>` : ""}`;
  const peOk = ix.pe && nf.pe;
  $("side").innerHTML = `<div class="scard"><div style="display:flex;justify-content:space-between;align-items:center"><b style="font-size:18px">${esc(d.name)}</b><span class="badge">#${d.rank} OF 20${moved ? ` · ${moved > 0 ? "▲" : "▼"}${Math.abs(moved)} SINCE THE OPEN` : ""}</span></div>
      <div style="margin-top:4px"><span class="muted">${esc(d.index)}</span> <b class="mono" data-k="ixl" data-v="${ix.last}">${ix.last == null ? "—" : Number(ix.last).toLocaleString("en-IN", {minimumFractionDigits: 2})}</b> <b class="${cls(ix.pct)}">${pc(ix.pct)}</b> <span class="muted">today · ${esc(ixStat(ix) || "status unknown")}</span></div>
      <div class="muted" style="font-size:10.5px;margin-top:3px">Official NSE/BSE sector index via ${esc(ix.source || "provider")} — not the equal-weighted breadth shown on the landing pulse.</div>
      <div class="box3"><div>WEEK<b class="${cls(ix.w1)}">${pc(ix.w1)}</b>NIFTY ${pc(nf.w1)}</div><div>1 MONTH<b class="${cls(ix.m1)}">${pc(ix.m1)}</b>NIFTY ${pc(nf.m1)}</div><div>3 MONTHS<b class="${cls(ix.m3)}">${pc(ix.m3)}</b>NIFTY ${pc(nf.m3)}</div></div></div>
    <h3>Index vs the stocks here <small>Today</small></h3><div class="box2"><div>${esc(d.index)} index<b class="${cls(ix.pct)}">${pc(ix.pct)}</b></div><div>The ${d.n} stocks here, middle stock<b class="${cls(d.middle)}">${pc(d.middle)}</b></div></div>
    ${d.others.length ? `<div class="muted" style="font-size:12px;margin:8px 0 4px">The index also holds ${d.others.length} stocks this map shows under other sectors:</div>` + d.others.map(o => `<div class="kv" style="cursor:pointer" onclick="go('stock','${esc(o.sym)}')"><span><b>${esc(o.sym)}</b><div class="muted" style="font-size:10.5px">${esc(o.sector)}</div></span><span class="mono">${rs(o.ltp)} <b class="${cls(o.pct)}">${pc(o.pct)}</b></span></div>`).join("") : ""}
    <h3>Rank among priced sectors <small>1 month · last 10 weeks</small></h3>${spark || '<div class="muted">Builds once the price history has loaded.</div>'}
    <h3>Inside the sector <small>${ins.n} stocks</small></h3>${bar("Above their 50-day average", ins.above50, ins.above50_known == null ? ins.n : ins.above50_known, `A week ago: ${ins.above50_wk} of ${ins.above50_known == null ? ins.n : ins.above50_known}${ins.above50_known != null && ins.above50_known < ins.n ? ` · ${ins.n - ins.above50_known} without 50-day history` : ""}`)}${bar("Rose this week", ins.rose_week, ins.n)}${bar("Within 5% of a 52-week high", ins.near_high, ins.n)}${bar("Trading 1.5× their normal volume today", ins.busy, ins.n)}
    ${peOk ? `<h3>Valuation <small>price ÷ earnings</small></h3><div class="kv"><span>${esc(d.index)}</span><b>${ix.pe}</b></div><div class="kv"><span>NIFTY 50</span><b>${nf.pe}</b></div><div class="muted" style="font-size:11.5px">${ix.pe > nf.pe ? "Priced above" : "Priced below"} the market by ${Math.abs((ix.pe / nf.pe - 1) * 100).toFixed(0)}%</div>` : ""}
    <h3>Moved most this week</h3>${d.movers.map(m => `<div class="kv" style="cursor:pointer" onclick="go('stock','${esc(m.sym)}')"><span><b>${esc(m.sym)}</b></span><span class="mono ${cls(m.w1)}">${pc(m.w1)}</span></div>`).join("")}
    <h3>Slowed lately</h3>${d.laggards.map(m => `<div class="kv" style="cursor:pointer" onclick="go('stock','${esc(m.sym)}')"><span><b>${esc(m.sym)}</b></span><span class="mono ${cls(m.w1)}">${pc(m.w1)}</span></div>`).join("")}
    <div class="muted" style="font-size:11px;margin-top:12px">Screener output · not investment advice</div>`;
}

// ================= STOCK =================
function stock(fresh) {
  const d = DATA, r = d.row, v = $("view"), W = v.clientWidth, H = v.clientHeight;
  const cx = W * .5, cy = H * .3, up = (r.pct || 0) >= 0, c = up ? "var(--green)" : "var(--red)";
  const below = r.high52 && r.ltp ? (1 - r.ltp / r.high52) * 100 : null;
  const peers = d.peers.filter(p => p.sym !== d.sym);
  const lines = d.lines;
  let price = "";
  if (lines) { const all = [...lines.stock, ...(lines.sector || []), ...(lines.nifty || [])].filter(x => x != null), lo = Math.min(...all), hi = Math.max(...all), PW = 220, PH = 70;
    const P = arr => arr.map((x, i) => `${i / (arr.length - 1) * PW},${PH - 4 - (x - lo) / ((hi - lo) || 1) * (PH - 8)}`).join(" ");
    price = `<svg viewBox="0 0 ${PW} ${PH}" style="width:100%;height:${PH}px">${lines.nifty ? `<polyline fill="none" stroke="var(--soft)" stroke-width="1.3" points="${P(lines.nifty)}"/>` : ""}${lines.sector ? `<polyline fill="none" stroke="var(--green)" stroke-width="1.3" points="${P(lines.sector)}"/>` : ""}<polyline fill="none" stroke="var(--forest)" stroke-width="1.8" points="${P(lines.stock)}"/></svg>
      <div style="font-size:11px"><span style="color:var(--forest)">— ${esc(d.sym)} <b>${pc(lines.m3.stock)}</b></span> &nbsp; ${lines.sector ? `<span style="color:var(--green)">— ${esc(d.sector.name)} <b>${pc(lines.m3.sector)}</b></span>` : ""}<br><span class="muted">— NIFTY 50 <b>${pc(lines.m3.nifty)}</b></span></div>`; }
  v.innerHTML = `<div class="vt"><b>${esc(d.sym)} · up close</b><div>${esc(d.cls.basic || "")} · ${esc(d.sector ? d.sector.name : d.cls.sector || "")} · everything about this one stock</div></div>
    <button class="close" onclick="${d.sector ? `go('sector','${esc(d.sector.name)}')` : "go('horizon')"}">✕</button>
    <svg width="100%" height="100%" class="fade-in" id="stsvg">
      ${[90, 140, 200, 270].map(k => `<circle cx="${cx}" cy="${cy}" r="${k}" fill="none" stroke="var(--ink)" stroke-opacity=".04"/>`).join("")}
      ${[[260, 150], [260, 330], [260, 470], [W - 260, 140], [W - 260, 330], [W - 260, 450]].map(([x, y], i) => `<path d="M${cx} ${cy} C ${(cx + x) / 2} ${cy}, ${(cx + x) / 2} ${y}, ${x} ${y}" fill="none" stroke="var(--soft)" stroke-width="1"/><path d="M${cx} ${cy} C ${(cx + x) / 2} ${cy}, ${(cx + x) / 2} ${y}, ${x} ${y}" fill="none" stroke="var(--forest)" stroke-width="2" class="flow" style="animation-duration:${2 + i * .3}s" opacity=".7"/>`).join("")}
      <g class="hub"><circle cx="${cx}" cy="${cy}" r="58" fill="${c}" stroke="var(--panel)" stroke-width="5"/>
      ${below != null ? `<circle cx="${cx}" cy="${cy}" r="66" fill="none" stroke="var(--forest)" stroke-width="3" stroke-dasharray="${2 * Math.PI * 66 * Math.max(.02, 1 - below / 100)} 999" transform="rotate(-90 ${cx} ${cy})"/>` : ""}
      <text x="${cx}" y="${cy - 10}" font-size="${d.sym.length > 9 ? 13 : 18}" font-weight="800" fill="var(--panel)" text-anchor="middle">${esc(d.sym)}</text>
      <text x="${cx}" y="${cy + 9}" font-size="13" font-weight="700" fill="var(--panel)" text-anchor="middle" data-k="sp:${esc(d.sym)}" data-v="${r.ltp}">${rs(r.ltp)}</text>
      <text x="${cx}" y="${cy + 26}" font-size="11.5" font-weight="700" fill="var(--panel)" text-anchor="middle">${pc(r.pct)} · Today</text></g>
      ${below != null ? `<text x="${cx}" y="${cy + 86}" font-size="10.5" fill="var(--forest)" text-anchor="middle">blue ring: ${below.toFixed(1)}% below its 52-week high</text>` : ""}
      <text x="${cx}" y="${cy + 112}" font-size="10.5" font-weight="800" fill="var(--muted)" text-anchor="middle" letter-spacing="1">PEERS · ${esc((d.row.group || "").toUpperCase())}</text>
      <text x="${cx}" y="${cy + 125}" font-size="10" fill="var(--soft)" text-anchor="middle">click one to switch</text></svg>
    <div class="peers" style="left:${cx - 320}px;width:640px;top:${cy + 134}px">${peers.slice(0, 11).map(p => `<div class="peer" onclick="go('stock','${esc(p.sym)}')">${esc(p.sym)}<span class="${cls(p.pct)}" data-k="pp:${esc(p.sym)}" data-v="${p.pct}">${pc(p.pct)}</span></div>`).join("")}${peers.length > 11 ? `<div class="peer" style="color:var(--blue)">+${peers.length - 11} more<span class="muted">in Peers</span></div>` : ""}</div>
    <div class="fcard" style="left:14px;top:60px;width:240px"><h4>✦ News &amp; policy <small>naming ${esc(d.sym)}</small></h4>${d.news.slice(0, 2).map(h => `<div class="fn"><span class="tg ${h.tag[0]}">${h.tag}</span> <span class="muted" style="font-size:11px">${new Date(h.time).toLocaleDateString("en-IN", {timeZone: "Asia/Kolkata", weekday: "short", day: "numeric", month: "short"})}</span><div class="t"><a href="${esc(h.link)}" target="_blank" rel="noopener">${esc(h.title)}</a></div><div class="muted" style="font-size:11px">${esc(h.source)}</div></div>`).join("") || '<div class="muted">No headlines in 60 days.</div>'}</div>
    <div class="fcard" style="left:14px;top:270px;width:240px"><h4>Price · last 3 months <small>all start at 100</small></h4>${price || '<div class="muted">History loading…</div>'}</div>
    <div class="fcard" style="left:14px;top:430px;width:240px"><h4>Where the price sits</h4><div class="kv"><span>52-week high</span><b>${below != null ? below.toFixed(1) + "% below" : "–"}</b></div><div class="mini"><i style="display:block;height:100%;width:${below != null ? 100 - below : 0}%;background:var(--forest)"></i></div>
      <div class="kv" style="margin-top:6px"><span>50-day average</span><b class="${r.above50 ? "up" : r.above50 === false ? "down" : ""}">${r.above50 == null ? "–" : r.above50 ? "Price above it" : "Price below it"}</b></div><div class="kv"><span>Today</span><b class="${cls(r.pct)}">${pc(r.pct)}</b></div></div>
    <div class="fcard" style="right:14px;top:60px;width:250px"><h4>Against its sector <small>vs ${esc(d.sector ? d.sector.index : "")}</small></h4><table class="ag"><tr><th></th><th>${esc(d.sym.slice(0, 9))}</th><th>SECTOR</th><th>GAP</th></tr>${d.against.map(a => `<tr><td>${a.label}</td><td class="${cls(a.stock)}">${pc(a.stock)}</td><td class="${cls(a.sector)}">${pc(a.sector)}</td><td class="${cls(a.gap)}">${pc(a.gap)}</td></tr>`).join("")}</table>
      ${d.rank && d.rank.pos ? `<div class="muted" style="font-size:11px;margin-top:4px">#${d.rank.pos} of ${d.rank.of} ${esc(d.sector.name)} stocks this week</div>` : ""}</div>
    <div class="fcard" style="right:14px;top:250px;width:250px"><h4>Delivery % <small>taken home · today</small></h4><b style="font-size:22px">${d.delivery != null ? d.delivery.toFixed(1) + "%" : "–"}</b><div class="muted" style="font-size:11px">of today's traded shares were taken delivery of</div><div class="mini"><i style="display:block;height:100%;width:${d.delivery || 0}%;background:var(--forest)"></i></div></div>
    <div class="fcard" style="right:14px;top:380px;width:250px"><h4>Shares traded <small>today</small></h4><b style="font-size:22px">${d.volume.ratio != null ? d.volume.ratio.toFixed(2) + "×" : "–"}</b><div class="muted" style="font-size:11px">its 60-day normal</div>
      <div class="mini" style="height:8px"><i style="display:block;height:100%;width:${Math.min(100, (d.volume.ratio || 0) / 3 * 100)}%;background:linear-gradient(90deg,var(--green),var(--forest))"></i></div><div class="muted" style="font-size:10px;display:flex;justify-content:space-around"><span>1×</span><span>2×</span><span>3×</span></div></div>`;
  const star = JSON.parse(localStorage.getItem("sm_watch") || "[]").includes(d.sym);
  $("side").innerHTML = `<div class="scard"><b style="font-size:19px">${esc(d.sym)}</b><div class="muted" style="font-size:12px">${esc(d.cls.basic || "")} · ${esc(d.sector ? d.sector.name : "")}${d.sector ? " · in its NSE sector index" : ""}</div>
      <div style="margin-top:6px"><b style="font-size:18px" class="mono" data-k="sr:${esc(d.sym)}" data-v="${r.ltp}">${rs(r.ltp)}</b> <b class="${cls(r.pct)}">${pc(r.pct)} today</b></div>
      <div class="box2"><div>THIS WEEK<b class="${cls(r.w1)}">${pc(r.w1)}</b></div><div>1 MONTH<b class="${cls(r.m1)}">${pc(r.m1)}</b></div><div>3 MONTHS<b class="${cls(r.m3)}">${pc(r.m3)}</b></div><div>52-WEEK HIGH<b>${below != null ? below.toFixed(1) + "%" : "–"}</b>below</div>
      <div>50-DAY AVERAGE<b>${r.above50 == null ? "–" : r.above50 ? "Above" : "Below"}</b></div><div>DELIVERY % (TODAY)<b>${d.delivery != null ? d.delivery.toFixed(1) + "%" : "–"}</b></div><div>SHARES TRADED<b>${d.volume.ratio != null ? d.volume.ratio.toFixed(2) + "×" : "–"}</b>its 60-day normal</div><div>IN THE SECTOR<b>${d.rank && d.rank.pos ? "#" + d.rank.pos + " of " + d.rank.of : "–"}</b>this week</div>
      ${d.cls.pe ? `<div>PE<b>${d.cls.pe}</b></div>` : ""}<div>MARKET VALUE<b>${d.cls.mcap ? "₹" + Math.round(d.cls.mcap / 1e7).toLocaleString("en-IN") + " cr" : "–"}</b></div></div>
      <div style="display:flex;gap:6px;align-items:center"><button class="btn" id="openc">Open chart</button><button class="mbtn" id="star" title="Add to watchlist" style="margin-top:8px;font-size:15px">${star ? "★" : "☆"}</button></div></div>
    <h3>Peers · ${peers.length} <small>${esc(d.row.group || "")} · Today · highest % first</small></h3>
    ${peers.map(p => `<div class="kv" style="cursor:pointer" onclick="go('stock','${esc(p.sym)}')"><b>${esc(p.sym)}</b><span class="mono">${rs(p.ltp)} <b class="${cls(p.pct)}" data-k="pl:${esc(p.sym)}" data-v="${p.pct}">${pc(p.pct)}</b></span></div>`).join("") || '<div class="muted">No peers in this group.</div>'}
    <div class="muted" style="font-size:11px;margin-top:12px;text-align:center">Screener output · not investment advice</div>`;
  $("openc").onclick = () => openChart(d.sym);
  $("star").onclick = () => { const w = JSON.parse(localStorage.getItem("sm_watch") || "[]"), i = w.indexOf(d.sym); i >= 0 ? w.splice(i, 1) : w.push(d.sym); localStorage.setItem("sm_watch", JSON.stringify(w)); $("star").textContent = i >= 0 ? "☆" : "★"; };
  lineChart("bottom", `${esc(d.sym)} vs NIFTY 50`, `— ${esc(d.sym)} — NIFTY 50 · both start at 100 · pins = news (N), results (R), policy (P)`, d.chart);
}

// ---------- live: the prices on screen every 3 seconds, the whole view every 30 ----------
function onScreen() {
  if (!DATA) return [];
  if (ST.view === "sector") return DATA.groups.flatMap(g => g.stocks.slice(0, 14).map(s => s.sym));
  if (ST.view === "stock") return [DATA.sym, ...DATA.peers.map(p => p.sym)];
  return [];
}
function tickPill(t) {
  const st = t.status || "unavailable";
  const market = t.market || "closed";
  const rows = Object.values(t.sectors || {});
  const stocks = Object.values(t.stocks || {});
  const bad = rows.filter(x => x && BADQ[x.status]).length;
  const badStocks = stocks.filter(x => x && BADQ[x.status]).length;
  const delayed = rows.filter(x => x && x.status === "delayed").length
    + stocks.filter(x => x && x.status === "delayed").length;
  const when = t.served_at ? new Date(t.served_at) : null;
  const tm = when && !isNaN(when) ? when.toLocaleTimeString("en-GB", {timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit"}) : "";
  let txt, live = false;
  if (market === "open") {
    if (st === "fresh") { txt = "Live · NSE sector indices"; live = true; }
    else if (st === "delayed") txt = "Delayed · NSE sector indices" + (delayed ? ` · ${delayed} delayed quote${delayed === 1 ? "" : "s"}` : "");
    else if (st === "stale") {
      const bits = [];
      if (bad) bits.push(bad + " of " + rows.length + " sector values");
      if (badStocks) bits.push(badStocks + " of " + stocks.length + " stock quotes");
      txt = bits.length ? "Not current · " + bits.join(" and ") + " stale/unavailable" : "Stale · data not current";
    }
    else if (st === "closed") txt = "Closed session · last print";
    else txt = "Sector data unavailable";
  } else if (market === "pre-open") {
    txt = "Pre-open · last print";
  } else {
    txt = st === "closed" ? "Market closed · official close" : "Market closed · last print";
  }
  if (tm) txt += " · checked " + tm + " IST";
  return `<span class="dot"${live ? "" : ' style="background:var(--soft);animation:none;box-shadow:none"'}></span>${esc(txt)}`;
}
async function tick() {
  if (!DATA || document.hidden) return;
  try {
    const syms = onScreen();
    const t = await (await fetch("/api/tick?syms=" + encodeURIComponent(syms.join(",")))).json();
    $("livep").innerHTML = tickPill(t);
    if (ST.view === "horizon" && ST.range === "today" && AT == null && !PLAY) {
      DATA.sectors.forEach(s => { const x = t.sectors[s.name]; if (x && x.v != null) s.v = x.v; });
      if (t.nifty.v != null) DATA.nifty.v = t.nifty.v;
      drawHorizon();
    }
    if (ST.view === "sector") {
      const x = t.sectors[DATA.name]; if (x && x.v != null) { const el = document.querySelector(`[data-k="hub:${CSS.escape(DATA.name)}"]`); if (el) { el.textContent = pc(x.v); el.dataset.v = x.v; } }
      Object.entries(t.stocks).forEach(([s, q]) => { const el = document.querySelector(`[data-k="ss:${CSS.escape(s)}"]`); if (el && q.pct != null) { el.textContent = pc(q.pct); el.dataset.v = q.pct; el.setAttribute("fill", q.pct >= 0 ? "var(--green)" : "var(--red)"); } });
    }
    if (ST.view === "stock") {
      const q = t.stocks[DATA.sym];
      if (q && q.ltp) [`sp:${DATA.sym}`, `sr:${DATA.sym}`].forEach(k => { const el = document.querySelector(`[data-k="${CSS.escape(k)}"]`); if (el) { el.textContent = rs(q.ltp); el.dataset.v = q.ltp; } });
      Object.entries(t.stocks).forEach(([s, q2]) => [`pp:${s}`, `pl:${s}`].forEach(k => { const el = document.querySelector(`[data-k="${CSS.escape(k)}"]`); if (el && q2.pct != null) { el.textContent = pc(q2.pct); el.dataset.v = q2.pct; el.className = cls(q2.pct); } }));
    }
    flash();
  } catch (e) {}
}
setInterval(tick, 1000);
PollGuard.register("sector-load", 5000, function () {
  if (!PLAY && AT == null && $("modal").style.display !== "flex") load(false);
});
new ResizeObserver(() => { if (DATA && ST.view === "horizon") drawHorizon(); }).observe($("view"));
route();

// ---------- chart pop-up ----------
let MC, MS, MV, MVOL, MD = null, MTF = "5m", MSYM = null, MQ = null, MPREV_LINE = null;
let SX_CANDLE_BUSY = false, SX_LAST_SYNC = 0, SX_SYNC_BUSY = false, SX_CHART_SEQ = 0;
const LAY = {ob: true, fvg: true, structure: true, liquidity: true, vwap: true, ema9: false, ema20: false, ema50: false, ema200: false, cpr: false, supertrend: false};
let IND_CLEANUP = null;
function openChart(sym) {
  MSYM = sym;
  MTF = (isIdx(sym) || (DATA && DATA.market === "open")) ? "5m" : "1d";
  $("modal").style.display = "flex";
  clearTimeout(MQ); MQ = null;
  mload();
}
function mclose() {
  $("modal").style.display = "none"; clearTimeout(MQ); MQ = null;
  if (IND_CLEANUP) { try { IND_CLEANUP(); } catch (e) {} IND_CLEANUP = null; }
}
$("mx").onclick = mclose; $("modal").onclick = e => { if (e.target.id === "modal") mclose(); }; addEventListener("keydown", e => { if (e.key === "Escape") mclose(); });
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && MSYM && $("modal").style.display === "flex") {
    clearTimeout(MQ);
    mlive();
  }
});
function mbar() {
  $("mtfs").innerHTML = [["1m", "1m"], ["5m", "5m"], ["15m", "15m"], ["60m", "1H"], ["1d", "D"]].map(([k, l]) => `<button class="mbtn ${k === MTF ? "on" : ""}" data-tf="${k}">${l}</button>`).join(" ");
  const indBtns = window.BMLIndicators ? [["ema9", "EMA 9"], ["ema20", "EMA 20"], ["ema50", "EMA 50"], ["ema200", "EMA 200"], ["cpr", "CPR"], ["supertrend", "Supertrend"]] : [];
  const cockpit = MSYM ? ` <a href="/charts.html?sym=${encodeURIComponent(MSYM)}" style="margin-left:6px;font-size:10.5px;font-weight:700;color:var(--forest);text-decoration:none;border:1px solid var(--line);border-radius:6px;padding:3px 7px">Multi-Chart ↗</a>` : "";
  $("mlay").innerHTML = [["ob", "Order block"], ["fvg", "Fair value gaps"], ["structure", "Structure"], ["liquidity", "Liquidity"], ["vwap", "VWAP"], ...indBtns, ["trades", "Trades"]].map(([k, l]) => `<button class="mbtn ${LAY[k] ? "on" : ""}" data-l="${k}">${l}</button>`).join(" ") + cockpit;
}
$("mtfs").onclick = e => { if (e.target.dataset.tf) { MTF = e.target.dataset.tf; mload(); } };
$("mlay").onclick = e => { const k = e.target.dataset.l; if (k) { LAY[k] = !LAY[k]; mbar(); mlayers(); if (k === "trades") tload(); } };
function colVal(v, fb) { const c = window.bmlCss ? window.bmlCss(v) : v; return c && !String(c).startsWith("var(") ? c : fb; }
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
  if (MD) { msetVolData(MD.candles); mlayers(); }
}
function msetVolData(candles) {
  if (!MVOL || !candles) return;
  const hasVol = candles.some(c => (c.volume || 0) > 0);
  if (!hasVol) { MVOL.setData([]); return; }
  MVOL.setData(candles.map(c => ({
    time: c.time,
    value: c.volume || 0,
    color: c.close >= c.open ? "rgba(20,108,67,.26)" : "rgba(180,35,44,.24)"
  })));
}
function msetPrevLine(prev) {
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
function mparseTs(q) {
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
function mliveBadge(meta) {
  if (!meta) return "";
  const srcMap = {nse: "NSE", upstox: "UPSTOX", dhan: "DHAN WS", yahoo: "YAHOO"};
  const src = srcMap[String(meta.source || "").toLowerCase()] || String(meta.source || "").toUpperCase();
  const sess = meta.session || (DATA && DATA.market) || "closed";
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
function mscheduleTick() {
  clearTimeout(MQ); MQ = null;
  if (!MSYM || $("modal").style.display !== "flex" || document.hidden) return;
  const sess = (MD && MD.session) || (DATA && DATA.market) || "closed";
  const delay = (sess === "open" || sess === "pre-open") ? 500 : 30000;
  MQ = setTimeout(() => mlive(), delay);
}
async function msyncSilent() {
  if (!MSYM || !MD || SX_SYNC_BUSY || $("modal").style.display !== "flex" || document.hidden) return;
  const sym = MSYM, tf = MTF;
  SX_SYNC_BUSY = true;
  try {
    const res = await fetch(`/api/chart?sym=${encodeURIComponent(sym)}&tf=${tf}`, {cache: "no-store"});
    if (!res.ok) return;
    const d = await res.json();
    if (!d || d.error || !d.candles || !d.candles.length || sym !== MSYM || tf !== MTF) return;
    const range = MC ? MC.timeScale().getVisibleLogicalRange() : null;
    MD = d;
    SX_LAST_SYNC = Date.now();
    MS.setData(d.candles.map(({volume, ...c}) => c));
    msetVolData(d.candles);
    msetPrevLine(d.prev);
    if (range) MC.timeScale().setVisibleLogicalRange(range);
    mprice(d.ltp, d.prev, d); mlayers(); mlevels();
  } catch (e) {}
  finally { SX_SYNC_BUSY = false; }
}
async function mload() {
  mbar();
  const seq = ++SX_CHART_SEQ, sym = MSYM, tf = MTF;
  $("mname").textContent = sym; $("msub").textContent = DATA && DATA.cls ? `${DATA.cls.basic || ""} · ${DATA.sector ? DATA.sector.name : ""}` : "";
  $("mlv").innerHTML = '<div class="muted">Loading…</div>';
  try {
    const res = await fetch(`/api/chart?sym=${encodeURIComponent(sym)}&tf=${tf}`, {cache: "no-store"});
    if (!res.ok) throw new Error("HTTP " + res.status);
    const d = await res.json();
    if (seq !== SX_CHART_SEQ || sym !== MSYM || tf !== MTF) return;
    if (d.error) { $("mlv").innerHTML = `<div class="down">${esc(d.error)}</div>`; return; }
    if (!d.candles || !d.candles.length) { $("mlv").innerHTML = '<div class="muted">No candles available for this timeframe.</div>'; return; }
    MD = d;
    SX_LAST_SYNC = Date.now();
    if (!MC) {
      const box = $("mc"), th = chartTheme();
      MC = LightweightCharts.createChart(box, {width: box.clientWidth || 640, height: box.clientHeight || 400, layout: {background: {color: th.panel}, textColor: th.soft, fontFamily: "Inter", fontSize: 11}, grid: {vertLines: {color: th.grid}, horzLines: {color: th.grid}},
        timeScale: {timeVisible: true, borderColor: th.line, rightOffset: 6}, rightPriceScale: {borderColor: th.line, scaleMargins: {top: 0.08, bottom: 0.2}}, crosshair: {mode: 0},
        localization: {timeFormatter: t => new Date(t * 1000).toLocaleString("en-IN", {timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit"})}});
      MS = MC.addCandlestickSeries({upColor: th.green, downColor: th.red, borderVisible: false, wickUpColor: th.green, wickDownColor: th.red});
      MVOL = MC.addHistogramSeries({priceFormat: {type: "volume"}, priceScaleId: "vol", lastValueVisible: false, priceLineVisible: false});
      MC.priceScale("vol").applyOptions({scaleMargins: {top: 0.82, bottom: 0}});
      MV = MC.addLineSeries({color: th.forest, lineWidth: 1, lineStyle: 2, priceLineVisible: false, lastValueVisible: false});
      new ResizeObserver(() => { const w = box.clientWidth, h = box.clientHeight; if (w > 0 && h > 0) MC.applyOptions({width: w, height: h}); }).observe(box);
      requestAnimationFrame(mover);
    }
    TR = null; SMK = []; MS.setMarkers([]);
    MS.setData(d.candles.map(({volume, ...c}) => c));
    msetVolData(d.candles);
    msetPrevLine(d.prev);
    MS.priceScale().applyOptions({autoScale: true}); MC.priceScale("right").applyOptions({autoScale: true});
    const n = d.candles.length; MC.timeScale().setVisibleLogicalRange({from: Math.max(0, n - ({"1m": 220, "5m": 150, "15m": 130, "60m": 120, "1d": 200}[tf] || 150)), to: n + 6});
    mprice(d.ltp, d.prev, d); mlayers(); mlevels(); tload(); rload();
    mscheduleTick();
  } catch (e) {
    $("mlv").innerHTML = `<div class="down">Chart unavailable (${esc(e && e.message ? e.message : "error")})</div>`;
  }
}
function mprice(l, p, meta) { if (l == null) return; const c = p ? (l / p - 1) * 100 : null; $("mprice").innerHTML = `${rs(l)} <span class="${cls(c)}">${pc(c)}</span>${mliveBadge(meta || MD)}`; }
window.addEventListener("rt", e => { const k = e.detail[MSYM]; if (k && MSYM && $("modal").style.display === "flex") mlive({ltp: k.ltp, prev: k.prev, time: Date.now() / 1000, session: "open", status: "fresh", source: "ws"}); });
async function mlive(given) {
  if (!MD || !MD.candles.length || document.hidden || $("modal").style.display !== "flex" || SX_CANDLE_BUSY) {
    if (!given) mscheduleTick();
    return;
  }
  if (!given && window.RT && RT[MSYM]) { mscheduleTick(); return; }
  SX_CANDLE_BUSY = true;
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
    const qt = mparseTs(q), last = MD.candles.at(-1);
    const isOpen = (q.session || MD.session || (DATA && DATA.market)) === "open";
    let rolled = false;
    if (isOpen) {
      let b;
      if (tf === "1d") {
        const day = s => new Date(s * 1000).toLocaleDateString("en-CA", {timeZone: "Asia/Kolkata"});
        b = day(qt) === day(last.time) ? last.time : Date.parse(day(qt) + "T03:45:00Z") / 1000;
      } else {
        const sec = {"1m": 60, "5m": 300, "15m": 900, "60m": 3600}[tf] || 300, off = 13500 % sec;
        b = Math.floor((qt - off) / sec) * sec + off;
      }
      if (b > last.time) {
        MD.candles.push({time: b, open: q.ltp, high: q.ltp, low: q.ltp, close: q.ltp, volume: 0});
        rolled = true;
      } else {
        last.high = Math.max(last.high, q.ltp); last.low = Math.min(last.low, q.ltp); last.close = q.ltp;
      }
    } else {
      last.high = Math.max(last.high, q.ltp); last.low = Math.min(last.low, q.ltp); last.close = q.ltp;
    }
    const c = MD.candles.at(-1);
    MS.update({time: c.time, open: c.open, high: c.high, low: c.low, close: c.close});
    mprice(q.ltp, q.prev != null ? q.prev : MD.prev, q);
    if (isOpen && (rolled || Date.now() - SX_LAST_SYNC > 60000)) {
      msyncSilent();
    }
  } catch (e) {}
  finally {
    if (killer) clearTimeout(killer);
    SX_CANDLE_BUSY = false;
    if (!given) mscheduleTick();
  }
}
let PL = [];
function mlayers() {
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
function mover() {
  const cv = $("mo"), w = $("mcw"), dpr = devicePixelRatio || 1, W = w.clientWidth, H = w.clientHeight;
  if (cv.width !== W * dpr || cv.height !== H * dpr) { cv.width = W * dpr; cv.height = H * dpr; cv.style.width = W + "px"; cv.style.height = H + "px"; }
  const x = cv.getContext("2d"); x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, W, H);
  if (MC && MS && MD && $("modal").style.display === "flex") { const ch = (MD.read || {}).chart || {}, pw = MC.timeScale().width(), th = chartTheme();
    x.save(); x.beginPath(); x.rect(0, 0, pw, H - 26); x.clip();
    const zone = (z, f, s, lab) => { let a = MC.timeScale().timeToCoordinate(z.time); if (a == null) a = 0; const y1 = MS.priceToCoordinate(z.hi), y2 = MS.priceToCoordinate(z.lo); if (y1 == null || y2 == null) return; x.fillStyle = f; x.fillRect(a, y1, pw - a, y2 - y1); x.strokeStyle = s; x.strokeRect(a + .5, y1 + .5, pw - a, y2 - y1); x.fillStyle = s; x.font = "600 10px Inter"; x.fillText(lab, Math.max(4, a + 4), y1 - 3); };
    if (LAY.ob) (ch.obs || []).forEach(z => zone(z, z.dir > 0 ? "rgba(34,160,90,.14)" : "rgba(220,38,69,.14)", z.dir > 0 ? th.green : th.red, `Order Block ${z.lo}–${z.hi}`));
    if (LAY.fvg) (ch.fvgs || []).forEach(z => zone(z, "rgba(124,92,230,.14)", th.ink, `FVG ${z.lo}–${z.hi} · ${z.status}`));
    tdraw(x, pw);
    x.restore(); }
  requestAnimationFrame(mover);
}
function mlevels() {
  const r = MD.read; if (!r) { $("mlv").innerHTML = '<div class="muted">Not enough bars for a read.</div>'; $("mev").innerHTML = ""; return; }
  const st = r.structure.last, lq = r.liquidity || {};
  const z = zs => zs.length ? zs.map(q => `<div>${q.dir > 0 ? "Bull" : "Bear"} ${q.lo}–${q.hi} <span class="muted">· ${q.tested != null ? (q.tested ? "tested" : "not revisited") : q.status} · ${Math.abs(q.dist_pct)}% ${q.dist_pct < 0 ? "below" : q.dist_pct > 0 ? "above" : "at price"}</span></div>`).join("") : '<div class="muted">none open</div>';
  $("mlv").innerHTML = `<h4>STRUCTURE</h4>${st ? `<div class="${st.dir === "bull" ? "up" : "down"}"><b>${st.type} ${st.dir === "bull" ? "up" : "down"} · ${st.time}</b></div><div class="muted">Closed ${st.dir === "bull" ? "above" : "below"} the ${st.level} swing · ${r.structure.breaks_today} today</div>` : '<div class="muted">no break yet</div>'}
    <h4>ORDER BLOCKS</h4>${z(r.order_blocks)}<h4>FAIR VALUE GAPS</h4>${z(r.fvgs)}<h4>LIQUIDITY</h4>${lq.pdh != null ? `<div>PDH ${lq.pdh} · PDL ${lq.pdl}</div>` : ""}<div class="muted">${lq.swept && lq.swept.length ? "Swept today: " + lq.swept.join(", ") : "Not swept today"}</div>${lq.or_hi != null ? `<div>Opening range ${lq.or_lo}–${lq.or_hi}</div>` : ""}
    <h4>ORDER FLOW</h4>${r.buyers_pct != null ? `<div>Buyers ${r.buyers_pct}% <span class="muted">(volume on up candles)</span></div>` : ""}${r.vwap ? `<div>VWAP ${r.vwap} · price ${r.price > r.vwap ? "above" : "below"}</div>` : ""}`;
  $("mev").innerHTML = '<span class="muted" style="border:none">TODAY</span>' + (r.events || []).map(e => `<span>${e.time} ${esc(e.text)}</span>`).join("");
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
PollGuard.register("sector-trades", 60000, function () {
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
      const cc = window.bmlCss ? window.bmlCss(col) : col;
      x.setLineDash([6, 4]); x.strokeStyle = cc; x.lineWidth = 1.2; x.beginPath(); x.moveTo(pw * .55, y); x.lineTo(pw, y); x.stroke(); x.setLineDash([]);
      x.font = "700 10px JetBrains Mono, monospace"; const w = x.measureText(lab).width + 10;
      x.globalAlpha = .6 + .4 * Math.abs(Math.sin(now / 500)); x.fillStyle = cc; x.fillRect(pw * .55, y - 15, w, 14); x.globalAlpha = 1;
      x.fillStyle = window.bmlCss ? window.bmlCss("var(--on-brand)") : col; x.textBaseline = "middle"; x.fillText(lab, pw * .55 + 5, y - 8);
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
    x.lineWidth = 1; x.setLineDash([]); x.strokeStyle = window.bmlCss ? window.bmlCss("var(--muted)") : "grey"; x.beginPath(); x.moveTo(a, Math.round(yE) + .5); x.lineTo(b, Math.round(yE) + .5); x.stroke();
    if (!open && t.p_out != null) {
      const yX = MS.priceToCoordinate(t.p_out);
      if (yX != null) { x.setLineDash([3, 3]); x.strokeStyle = window.bmlCss ? window.bmlCss(t.R > 0 ? "var(--green)" : "var(--red)") : "grey"; x.beginPath(); x.moveTo(a, yE); x.lineTo(b, yX); x.stroke(); x.setLineDash([]);
        x.fillStyle = x.strokeStyle; x.beginPath(); x.arc(b, yX, 3, 0, 7); x.fill(); }
    }
    const lab = open ? `${t.status === "SIGNAL" ? "SIGNAL" : "LIVE"} ${t.side > 0 ? "LONG" : "SHORT"} · SL ${t.stop}${t.target ? " · T " + t.target : ""}` : `${t.side > 0 ? "LONG" : "SHORT"} ${t.R > 0 ? "+" : ""}${t.R}R${t.pct != null ? " · " + (t.pct > 0 ? "+" : "") + t.pct + "%" : ""}`;
    x.font = "700 10px JetBrains Mono, monospace";
    const w = x.measureText(lab).width + 10, top = Math.max(16, Math.min(yE, yS, yT ?? yE) - 4), lx = Math.max(2, Math.min(a, pw - w - 4));
    x.fillStyle = window.bmlCss ? window.bmlCss(open ? "var(--forest)" : t.R > 0 ? "var(--green)" : "var(--red)") : "grey";
    x.beginPath(); x.roundRect ? x.roundRect(lx, top - 14, w, 14, 4) : x.rect(lx, top - 14, w, 14); x.fill();
    x.fillStyle = window.bmlCss ? window.bmlCss("var(--on-brand)") : "white"; x.textBaseline = "middle"; x.fillText(lab, lx + 5, top - 7);
    if (open) {                // price tags on the live box: target, entry, stop
      x.font = "700 9.5px JetBrains Mono, monospace";
      [[yT, "T " + t.target, "var(--green)"], [yE, "E " + t.p_in, "var(--muted)"], [yS, "SL " + t.stop, "var(--red)"]].forEach(([y, s, col]) => {
        if (y == null) return; const tw = x.measureText(s).width + 8, tx = Math.max(a + 2, b - tw - 2);
        x.fillStyle = window.bmlCss ? window.bmlCss("var(--panel)") : "white"; x.fillRect(tx, y - 7, tw, 13); x.fillStyle = window.bmlCss ? window.bmlCss(col) : col; x.fillText(s, tx + 4, y); });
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

window.go = go;     // links in the panels call it from their HTML
window.addEventListener("bml-themechange", () => { applyChartTheme(); });
};
