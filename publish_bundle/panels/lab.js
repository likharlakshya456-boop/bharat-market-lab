/* Bharat Market Lab — lab panel module (shared by standalone /lab.html
 * and embedded /terminal.html shadow root without unsafe-eval). */
window.BML_PANELS = window.BML_PANELS || {};
window.BML_PANELS["lab"] = function (document) {
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"})[c]);
const sg = v => v == null ? "–" : (v > 0 ? "+" : "") + v;
const show = (sym, strat) => window.labShow && window.labShow(sym, strat || "candidate", "1d");
let SWD = null, SWC = null, SWH = null, PREV = "";

async function load() {
  try { SWD = await (await fetch("/api/lab/swing")).json(); } catch (e) { $("verdict").textContent = "The lab is not answering."; return; }
  if (SWD.error) { $("verdict").textContent = SWD.error; return; }
  const c = SWD.candidate, m = c.metrics;
  $("badges").innerHTML = [["Stocks", SWD.stocks], ["Trades simulated", (SWD.trades / 1e5).toFixed(1) + " lakh"], ["Strategies tested", 23], ["Working", Object.keys(SWD.strategies).length], ["Cost / round trip", SWD.cost_pct + "%"]]
    .map(([k, v]) => `<span class="badge">${k} <b>${v}</b></span>`).join("");
  $("verdict").innerHTML = `<b>Your backtest on your own data:</b> ${esc(c.label)} made ${m["CAGR%"]}% a year with a worst drawdown of ${m["maxDD%"]}%, against ${c.ew["CAGR%"]}% for the equal-weight universe and ${c.nifty["CAGR%"]}% for Nifty, after delivery costs. A backtest is not a promise: survivorship bias (today's Nifty 500 list is used for the past) flatters every long test, and live results will differ.`;
  $("swcost").textContent = SWD.cost_pct; $("swname").textContent = c.label;
  $("swrules").innerHTML = c.rules.map(r => `<li>${esc(r)}</li>`).join("");
  const yrs = Object.keys(m["years%"]);
  const row = (n, x) => `<tr><td>${n}</td><td>${x["CAGR%"]}%</td><td class="down">${x["maxDD%"]}%</td><td>${x.Sharpe}</td>${yrs.map(y => { const v = x["years%"][y]; return `<td class="${v >= 0 ? "up" : "down"}">${v == null ? "–" : sg(v) + "%"}</td>`; }).join("")}</tr>`;
  $("swcmp").innerHTML = `<thead><tr><th></th><th>CAGR</th><th>Max DD</th><th>Sharpe</th>${yrs.map(y => `<th>${y}${y === "2022" ? "*" : y === "2026" ? " YTD" : ""}</th>`).join("")}</tr></thead><tbody>` + row("Swing system", m) + row("Equal-weight universe", c.ew) + row("Nifty 50", c.nifty) + "</tbody>";
  const off = c.regime.filter(r => !r[1]).length;
  $("why").innerHTML = `<b>Why the line goes flat:</b> those are cash periods, not missing data. When Nifty closes under its 200-day average the system stops buying and lets open trades finish, so the account sits in cash (grey bands: ${off} of ${c.regime.length} days, whenever Nifty was under its 200-day average). `
    + `The ${c.skipped.n} VCP breakouts it skipped in those periods averaged only ${sg(c.skipped.avg)}% each after costs, while the filter cut the worst drawdown from −29% to ${m["maxDD%"]}%. *2022 = Nov–Dec only.`;
  SWC = {lines: [c.curve, c.curve_ew, c.curve_nifty], regime: c.regime, t0: performance.now()};
  profile(); board(); robust(); radar();
  $("foot").textContent = `Research built ${SWD.built.replace("T", " ")} · Yahoo daily bars (5 years), NSE's Nifty 500 and F&O lists · entry at the next day's open, stop checked before target, gaps through the stop fill at the open · ₹10 lakh, 10 slots of 10% · a research tool, not investment advice.`;
}

async function sendPaperOrder(sym, entry, sl, target, btn) {
  const toast = $("sw-toast");
  if (btn) { btn.disabled = true; btn.textContent = "Sending…"; }
  const qty = entry > 0 ? Math.max(1, Math.floor(100000 / entry)) : 1;
  try {
    const r = await fetch("/api/paper/order", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({sym, side: "BUY", qty, entry: entry || null, sl: sl || null, target: target || null, reason: "Swing Lab Live VCP", instrument: "equity"})
    });
    const res = await r.json();
    if (res && res.ok) {
      if (toast) toast.textContent = `Paper BUY ${sym} × ${qty} @ ₹${res.position.entry} placed → /trades.html`;
      if (btn) btn.textContent = "In Paper Book ✓";
    } else {
      if (toast) toast.textContent = (res && res.error) || "Paper order rejected";
      if (btn) { btn.disabled = false; btn.textContent = "Paper BUY"; }
    }
  } catch (e) {
    if (toast) toast.textContent = "Network error placing paper order";
    if (btn) { btn.disabled = false; btn.textContent = "Paper BUY"; }
  }
}

function radar() {
  const L = SWD.live;
  const pill = $("sw-live-pill");
  const scanBtn = $("sw-scan-now");
  if (scanBtn) scanBtn.disabled = !!SWD.scanning;
  if (!L) {
    $("swmk").innerHTML = '<div class="empty">Scanning live NSE daily charts… this takes ~10 seconds on a fresh boot.</div>';
    if (pill) pill.textContent = SWD.scanning ? "SCANNING LIVE…" : "BOOTSTRAPPING LIVE…";
    return;
  }
  if (pill) pill.innerHTML = `LIVE · <b>${L.universe || SWD.universe_count || "—"}</b> stocks scanned${SWD.scanning ? " (refreshing…)" : ""}`;
  $("swmk").innerHTML = `<div class="mk ${L.mkt_up ? "on" : "off"}"><span class="d"></span><span><b>Market filter ${L.mkt_up ? "ON: new buys allowed" : "OFF: no new buys"}</b><br>Nifty ${L.nifty.toLocaleString("en-IN")} vs 200-DMA ${L.nifty_200.toLocaleString("en-IN")} (${sg(+((L.nifty / L.nifty_200 - 1) * 100).toFixed(1))}%)</span></div>`;
  $("radt").textContent = "· scanned " + new Date(L.time * 1000).toLocaleString("en-IN", {timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit"}) + " IST · auto-refreshes live every 15m";
  const filt = L.mkt_up ? "" : '<span class="pill r">FILTER OFF</span>';
  const maxd = Math.max(5, ...L.forming.map(x => x.dist_pct));
  $("nform").textContent = L.forming.length;
  $("form").innerHTML = L.forming.map(x => `<div class="row" data-s="${esc(x.sym)}"><span class="s">${esc(x.sym)} <span class="pill b">READY</span>${filt}<button type="button" class="pt-mini" data-pt-sym="${esc(x.sym)}" data-pt-e="${x.close}" data-pt-sl="${x.stop}" data-pt-t="${x.target}">Paper BUY</button></span><span class="r">buy &gt; ₹${x.trigger}</span>
    <span class="m">now ₹${x.close} · ${x.dist_pct}% to trigger · SL ₹${x.stop} · T ₹${x.target} · risk ${x.risk_pct}% · 1:3 · RS ${sg(x.rs63)}</span><div class="dist"><i style="width:${Math.max(4, 100 - x.dist_pct / maxd * 100)}%"></i></div></div>`).join("")
    || '<div class="empty">No stock is in a ready VCP base right now. In a weak market (Nifty under its 200-DMA) very few stocks hold near their highs.</div>';
  const tm = t => new Date(t * 1000).toLocaleDateString("en-IN", {timeZone: "Asia/Kolkata", day: "2-digit", month: "short"});
  const trig = L.signals.map(x => `<div class="row live" data-s="${esc(x.sym)}"><span class="s">${esc(x.sym)} <span class="pill b">TRIGGERED</span>${filt}<button type="button" class="pt-mini" data-pt-sym="${esc(x.sym)}" data-pt-e="${x.p_in}" data-pt-sl="${x.stop}" data-pt-t="${x.target || ""}">Paper BUY</button></span><span class="r">buy ~₹${x.p_in}</span>
      <span class="m">at the next open · SL ₹${x.stop} · T ₹${x.target} · RS ${sg(x.rs63)}</span></div>`)
    .concat(L.open.map(x => `<div class="row" data-s="${esc(x.sym)}"><span class="s">${esc(x.sym)} <span class="pill g">OPEN</span></span><span class="r ${x.p_out >= x.p_in ? "up" : "down"}">${sg(+((x.p_out / x.p_in - 1) * 100).toFixed(1))}%</span>
      <span class="m">since ${tm(x.t_in)} · in ₹${x.p_in} · now ₹${x.p_out} · SL ₹${x.stop} · T ₹${x.target}</span></div>`))
    .concat((L.recent || []).map(x => `<div class="row" data-s="${esc(x.sym)}"><span class="s">${esc(x.sym)} <span class="pill n">CLOSED</span></span><span class="r ${x.pct >= 0 ? "up" : "down"}">${sg(x.pct)}%</span>
      <span class="m">${tm(x.t_in)} → ${tm(x.t_out)} · ₹${x.p_in} → ₹${x.p_out} · ${sg(x.R)}R</span></div>`)).join("");
  $("ntrig").textContent = `${L.signals.length} triggered · ${L.open.length} open`;
  $("trig").innerHTML = trig || '<div class="empty">Nothing triggered or open. With the market filter off the system is in cash.</div>';
  const B = SWD.best_stocks || [], mx = Math.max(...B.map(x => x.avg), 1);
  $("nbest").textContent = B.length;
  $("best").innerHTML = B.map(x => `<div class="row" data-s="${esc(x.sym)}"><span class="s">${esc(x.sym)} <span class="muted" style="font-weight:500;font-size:10.5px">${esc(x.sector)}</span></span><span class="r up">${sg(x.avg)}% / trade</span>
    <span class="m">${x.n} trades · ${x.win}% won · total ${sg(x.tot)}%</span><div class="dist"><i style="width:${x.avg / mx * 100}%;background:var(--up)"></i></div></div>`).join("");
  document.querySelectorAll("#form .row, #trig .row, #best .row").forEach(r => r.onclick = e => {
    if (e.target && e.target.closest(".pt-mini")) return;
    show(r.dataset.s);
  });
  document.querySelectorAll(".pt-mini").forEach(btn => btn.onclick = e => {
    e.stopPropagation();
    sendPaperOrder(btn.dataset.ptSym, Number(btn.dataset.ptE || 0), Number(btn.dataset.ptSl || 0), Number(btn.dataset.ptT || 0), btn);
  });
}

function profile() {
  const P = SWD.profile || {};
  $("prof").innerHTML = Object.entries(P).map(([t, rows], j) => {
    const mx = Math.max(...rows.map(r => Math.abs(r.avg)), 1);
    return `<div class="card" style="animation-delay:${.05 * j}s"><div class="h">${esc(t)}</div>${rows.slice(0, 8).map((r, i) => `<div class="pb"><span class="k" title="${esc(r.k)}">${esc(r.k)}</span><span class="v ${r.avg >= 0 ? "up" : "down"}">${sg(r.avg)}%</span>
      <div class="bar"><i style="width:${Math.abs(r.avg) / mx * 100}%;background:${i === 0 ? "var(--up)" : r.avg >= 0 ? "var(--green-100)" : "var(--down)"};animation-delay:${.04 * i}s"></i></div><span class="n">${r.n} trades · ${r.win}% won</span></div>`).join("")}</div>`;
  }).join("");
  const top = k => (P[k] || [])[0];
  const parts = ["Sector", "Company size", "Strength vs Nifty (3 months)", "Base width"].map(top).filter(Boolean).map(r => r.k);
  $("profnote").innerHTML = `<b>Stock selection, in short:</b> it worked best in ${parts.map(esc).join(" · ")}. Mid caps beat large caps, leaders beating Nifty beat laggards, and wider bases (a deeper 10-day range, so a wider stop) paid more than very tight ones. The lowest-turnover stocks look best on paper, but real fills there are worse than this test assumes: prefer ₹10 crore+ traded a day.`;
}

function board() {
  const c = SWD.candidate, rows = Object.entries(SWD.strategies).map(([k, v]) => ({k, ...v})).sort((a, b) => b.excess - a.excess);
  const mx = Math.max(.3, ...rows.map(r => Math.abs(r.excess)), ...rows.map(r => Math.abs(r.OOS_exc)));
  const bb = v => `<span class="bar" style="width:${Math.abs(v) / mx * 50}px;background:${v >= 0 ? "var(--up)" : "var(--down)"}"></span><span class="${v >= 0 ? "up" : "down"}">${sg(v)}%</span>`;
  $("swlb").innerHTML = `<thead><tr><th>Strategy</th><th>Exit</th><th>Trades</th><th>Win %</th><th>Avg hold</th><th>Net / trade</th><th>Edge vs universe</th><th>Out-of-sample edge</th><th>Years</th></tr></thead><tbody>` +
    rows.map(r => `<tr data-s="${esc(r.k)}"><td>${r.k === c.strat ? "★ " : ""}${esc(r.k)}</td><td>${esc(r.exit_name)}</td><td>${r.n.toLocaleString("en-IN")}</td><td>${r.win}</td><td>${r.days}d</td>
      <td class="${r.net >= 0 ? "up" : "down"}">${sg(r.net)}%</td><td>${bb(r.excess)}</td><td>${bb(r.OOS_exc)}</td>
      <td><span class="yb">${Object.entries(r.years).map(([y, v]) => `<i title="${y}: ${sg(v)}% a trade" style="background:${v >= 0 ? "var(--up)" : "var(--down)"};opacity:${.35 + Math.min(.65, Math.abs(v) / 4)}"></i>`).join("")}</span></td></tr>`).join("") + "</tbody>";
  $("swlb").querySelectorAll("tbody tr").forEach(tr => tr.onclick = () => show("RELIANCE", tr.dataset.s));
  $("removed").innerHTML = `★ = the system. "Edge vs universe" = the trade's return minus the equal-weight universe over the same days, which strips out the bull run and the survivorship bias. Out-of-sample = trades from July 2024 on. Click a row to see its trades on a chart.<br>
    <b>Removed</b> (no edge over the universe, or it vanished out of sample): ${SWD.removed.map(esc).join(", ")}.`;
}

function robust() {
  $("swrob").innerHTML = SWD.robust.map(([t, p], i) => `<div class="f" style="animation-delay:${.05 * i}s"><span class="n">${String(i + 1).padStart(2, "0")}</span><b>${esc(t)}</b><p>${esc(p)}</p></div>`).join("");
}

function draw() {
  const cv = $("swcv"), w = $("swc"), dpr = devicePixelRatio || 1, W = w.clientWidth, H = w.clientHeight;
  if (W && (cv.width !== W * dpr || cv.height !== H * dpr)) { cv.width = W * dpr; cv.height = H * dpr; }
  const x = cv.getContext("2d"); x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, W, H);
  if (SWC && SWC.lines[0].length > 1) {
    const Lp = 40, R = 8, T = 8, B = 20, all = SWC.lines.flat().map(p => p[1]), lo = Math.min(...all), hi = Math.max(...all);
    const n = SWC.lines[0].length, X = i => Lp + (W - Lp - R) * i / (n - 1), Y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo || 1));
    let s0 = null;                          // grey bands where the market filter kept the system in cash
    SWC.regime.forEach((r, i) => {
      if (!r[1] && s0 == null) s0 = i;
      if ((r[1] || i === n - 1) && s0 != null) {
        const e = r[1] ? i : n - 1, w0 = X(e) - X(s0);
        x.fillStyle = window.bmlCss ? window.bmlCss("var(--chip-bg)") : "rgba(148,163,184,.18)"; x.fillRect(X(s0), T, w0, H - T - B);
        if (w0 > 40) { x.fillStyle = window.bmlCss ? window.bmlCss("var(--muted)") : "grey"; x.font = "600 9.5px Inter"; x.fillText("CASH", X(s0) + 4, T + 11); }
        s0 = null;
      }
    });
    x.font = "10px JetBrains Mono"; x.lineWidth = 1;
    const softC = window.bmlCss ? window.bmlCss("var(--soft)") : "grey";
    for (let k = 0; k <= 4; k++) { const v = lo + (hi - lo) * k / 4, y = Y(v); x.strokeStyle = "rgba(148,163,184,.45)"; x.beginPath(); x.moveTo(Lp, y); x.lineTo(W - R, y); x.stroke(); x.fillStyle = softC; x.fillText(v.toFixed(0), 4, y + 3); }
    let ly = ""; SWC.lines[0].forEach((p, i) => { const y = p[0].slice(0, 4); if (y !== ly && i) { x.fillStyle = softC; x.fillText(y, X(i) - 12, H - 5); } ly = y; });
    const k = Math.max(2, Math.floor(n * Math.min(1, (performance.now() - SWC.t0) / 1500)));
    [[SWC.lines[2], "var(--amber)", 1.3], [SWC.lines[1], "var(--soft)", 1.3], [SWC.lines[0], "var(--forest)", 2.2]].forEach(([c, col, lw]) => {
      x.beginPath(); for (let i = 0; i < Math.min(k, c.length); i++) i ? x.lineTo(X(i), Y(c[i][1])) : x.moveTo(X(i), Y(c[i][1])); x.strokeStyle = window.bmlCss ? window.bmlCss(col) : col; x.lineWidth = lw; x.stroke(); });
    const j = Math.min(k, n) - 1, e = SWC.lines[0][j]; x.fillStyle = window.bmlCss ? window.bmlCss("var(--forest)") : "green"; x.beginPath(); x.arc(X(j), Y(e[1]), 3.5, 0, 7); x.fill();
    if (SWH != null && SWH < k) { x.strokeStyle = window.bmlCss ? window.bmlCss("var(--ink)") : "black"; x.lineWidth = 1; x.beginPath(); x.moveTo(X(SWH), T); x.lineTo(X(SWH), H - B); x.stroke(); }
    draw.g = [Lp, R, W, n];
  }
  requestAnimationFrame(draw);
}
$("swcv").onmousemove = e => {
  if (!SWC || !draw.g) return;
  const [Lp, R, W, n] = draw.g, r = $("swcv").getBoundingClientRect(), mx = e.clientX - r.left, i = Math.max(0, Math.min(n - 1, Math.round((mx - Lp) / (W - Lp - R) * (n - 1))));
  SWH = i; const t = $("swtip"), v = j => SWC.lines[j][Math.min(i, SWC.lines[j].length - 1)][1], cash = SWC.regime[i] && !SWC.regime[i][1];
  t.style.display = "block"; t.innerHTML = `${SWC.lines[0][i][0]} · system ${v(0).toFixed(0)} · universe ${v(1).toFixed(0)} · Nifty ${v(2).toFixed(0)}${cash ? " · filter off" : ""}`;
  t.style.left = Math.max(0, Math.min(r.width - t.offsetWidth - 4, mx + 10)) + "px"; t.style.top = "4px";
};
$("swcv").onmouseleave = () => { SWH = null; $("swtip").style.display = "none"; };
const scanBtn = $("sw-scan-now");
if (scanBtn) scanBtn.onclick = async () => {
  scanBtn.disabled = true;
  const pill = $("sw-live-pill");
  if (pill) pill.textContent = "SCANNING LIVE…";
  try { const s = await (await fetch("/api/lab/swing?refresh=1")).json(); if (SWD) { SWD.scanning = s.scanning; SWD.live = s.live || SWD.live; radar(); } } catch (e) {}
};
requestAnimationFrame(draw);
load();
setInterval(async () => {
  try { const s = await (await fetch("/api/lab/swing")).json(); if (!SWD) return;
    SWD.scanning = s.scanning; SWD.universe_count = s.universe_count;
    if (!s.live) { radar(); return; }
    const key = JSON.stringify(s.live); if (key !== PREV) { const first = !PREV; PREV = key; SWD.live = s.live; radar();
      if (!first) document.querySelectorAll(".list").forEach(l => { l.classList.add("flash"); setTimeout(() => l.classList.remove("flash"), 1000); }); } else if (!s.scanning && $("sw-scan-now")) { $("sw-scan-now").disabled = false; } } catch (e) {}
}, 8000);
};
