/* Bharat Market Lab — intraday panel module (shared by standalone /intraday.html
 * and embedded /terminal.html shadow root without unsafe-eval). */
window.BML_PANELS = window.BML_PANELS || {};
window.BML_PANELS["intraday"] = function (document) {
async function refreshIntradayLab() {
  try {
    const r = await fetch('/api/engines/pipeline');
    const d = await r.json();
    const s1 = d.stage_1_intelligence || {};
    const s2 = d.stage_2_quant || {};
    const s3 = d.stage_3_execution || {};
    const reg = s1.regime || 'NEUTRAL';
    const b = s1.breadth || {};
    const mk = String(s1.market || 'unknown').toUpperCase();
    const asof = s1.time ? new Date(s1.time).toLocaleTimeString('en-IN', {hour12:false, timeZone:'Asia/Kolkata'}) : '—';
    const warm = !s1.time;
    document.getElementById('ilab-regime').innerHTML = warm
      ? `<span style="color:var(--amber-ink);">Feed warming · ${mk} · waiting for first full scan…</span>`
      : `Regime: <b style="color:${reg==='BULLISH'?'var(--green)':'var(--red)'};">${reg}</b> (${b.bullish||0}B / ${b.bearish||0}S)`
        + ` <span style="color:var(--soft);">· ${mk} · ${asof} IST</span>`;
    document.getElementById('ilab-s1').textContent = warm ? 'Waiting for first full scan…' : `${reg} · ${(b.bullish||0)+(b.bearish||0)} stocks`;
    document.getElementById('ilab-s2').textContent = `${s2.approved||0} / ${s2.evaluated||0} approved`;
    const port = s3.portfolio || {};
    document.getElementById('ilab-s3').textContent = '₹' + Number(port.equity || 100000).toLocaleString('en-IN');
    const dhan = s3.dhan || {};
    const dhanNote = String(dhan.note || dhan.error || '').replace(/"/g, '');
    const dhanMissing = /missing|not set|not configured/i.test(dhanNote);
    document.getElementById('ilab-s4').innerHTML = dhan.live_data
      ? '<span style="color:var(--green);" title="' + dhanNote + '">Connected · Live</span>'
      : dhan.authenticated
        ? '<span style="color:var(--amber-ink);" title="' + dhanNote + '">Connected · Data API inactive</span>'
        : dhanMissing
          ? '<span style="color:var(--amber-ink);" title="' + dhanNote + '">Not configured · NSE/Upstox active</span>'
          : '<span style="color:var(--red-text);" title="' + dhanNote + '">Offline</span>';

    const qBody = document.getElementById('ilab-quant-body');
    const ranked = s2.top_ranked || [];
    qBody.innerHTML = ranked.length ? ranked.map(x => `
      <tr style="border-bottom:1px solid var(--line);">
        <td style="padding:6px;font-weight:600;">${x.sym}</td>
        <td style="padding:6px;font-weight:700;color:var(--forest-2);">${x.score_120}/120</td>
        <td style="padding:6px;">${x.edge}</td>
        <td style="padding:6px;">${x.setup}</td>
        <td style="padding:6px;color:var(--green);">APPROVED</td>
      </tr>`).join('') : '<tr><td colspan="5" style="padding:8px;color:var(--soft);">Waiting for live setups...</td></tr>';

    const pBody = document.getElementById('ilab-pos-body');
    const pos = port.positions || [];
    pBody.innerHTML = pos.length ? pos.map(p => `
      <tr style="border-bottom:1px solid var(--line);">
        <td style="padding:6px;font-weight:600;">${p.sym}</td>
        <td style="padding:6px;color:${p.side==='BUY'?'var(--green)':'var(--red)'};">${p.side}</td>
        <td style="padding:6px;">${p.qty}</td>
        <td style="padding:6px;">₹${p.entry}</td>
        <td style="padding:6px;">₹${p.ltp}</td>
        <td style="padding:6px;color:${p.unrealised_pnl>=0?'var(--green)':'var(--red)'};">₹${p.unrealised_pnl}</td>
        <td style="padding:6px;color:var(--soft);">${p.opened_at}</td>
      </tr>`).join('') : '<tr><td colspan="7" style="padding:8px;color:var(--soft);">No open intraday paper positions.</td></tr>';

    const sr = await fetch('/api/agent/suggestions?capital=100000&risk=1');
    const sd = await sr.json();
    const watch = [...(sd.bullish || []).slice(0, 4), ...(sd.bearish || []).slice(0, 4)];
    const wBox = document.getElementById('ilab-watch');
    if (wBox) {
      wBox.innerHTML = watch.length ? watch.map(w => `
        <div style="background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:8px;">
          <div style="display:flex;justify-content:space-between;font-weight:700;">
            <span>${w.sym}</span>
            <span style="color:${w.side==='BUY'?'var(--green)':'var(--red)'};">${w.side==='BUY'?'BUY':'SELL'} (${w.chg_pct}%)</span>
          </div>
          <div style="font-size:11px;color:var(--soft);margin-top:3px;">Entry ₹${w.entry} · SL ₹${w.sl} · T2 ₹${w.t2}</div>
          <div style="font-size:10px;color:${w.news_driven?'var(--amber-ink)':'var(--soft)'};margin-top:2px;">${w.news_driven?'📰 ':''}${w.factor || 'Order Block'}</div>
        </div>`).join('') : '<div style="color:var(--soft);">Waiting for live feed...</div>';
    }
  } catch (e) {}
}

async function loadBacktestLab() {
  const el = document.getElementById('ilab-backtest');
  if (!el) return;
  try {
    const r = await fetch('/api/backtest/sweep-choch');
    if (!r.ok) { el.textContent = 'Backtest available after the next full data build.'; return; }
    const d = await r.json();
    if (d.available === false || d.error) { el.textContent = d.message || 'Backtest available after the next full data build.'; return; }
    const f = (d.variants && d.variants.dashboard_filter) || null;
    const neg = (d.avg_r || 0) < 0;
    const cur = (d.equity_curve || []).slice(-40);
    const spark = cur.length ? (() => {
      const vals = cur.map(x => x.r), lo = Math.min(0, ...vals), hi = Math.max(0.01, ...vals);
      const w = 260, h = 46;
      const pts = vals.map((v, i) => `${(i / Math.max(1, vals.length - 1)) * w},${h - ((v - lo) / (hi - lo)) * h}`).join(' ');
      return `<svg viewBox="0 0 ${w} ${h}" style="width:100%;height:46px;margin-top:6px;"><polyline fill="none" stroke="${neg ? 'var(--red)' : 'var(--green)'}" stroke-width="1.5" points="${pts}"/></svg>`;
    })() : '';
    const rows = `
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:8px;margin-bottom:8px;">
        ${[['Trades', d.trades], ['Win rate', d.win_pct + '%'], ['Avg / trade', `<b style="color:${neg ? 'var(--red)' : 'var(--green)'}">${d.avg_r}R</b>`],
           ['Profit factor', d.profit_factor ?? '∞'], ['Total', d.total_r + 'R'], ['Max drawdown', d.max_dd_r + 'R']]
          .map(([k, v]) => `<div style="background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:8px;">
            <div style="font-size:10px;color:var(--soft);">${k}</div><div style="font-size:15px;font-weight:700;margin-top:2px;">${v}</div></div>`).join('')}
      </div>
      <div style="color:var(--soft);font-size:11px;">${d.period_from} → ${d.period_to} · ${d.trading_days} sessions · ${d.trades_per_day}/day · gross ${d.gross_avg_r}R, costs ${d.avg_cost_r}R per trade · ${d.universe}</div>
      <div style="color:var(--soft);font-size:11px;margin-top:3px;">${d.rules}</div>
      <div style="color:var(--soft);font-size:11px;margin-top:2px;">The live table and email run these exact rules on the last closed 5m bar (real OHLC). The 120-point score is a filter/context, not part of the backtest; max is 110 while order-flow data is unavailable.</div>
      ${f ? `<div style="color:var(--amber-ink);font-size:11px;margin-top:3px;">Backtest slice |day move| ≥ 1%: ${f.trades} trades · ${f.win_pct}% win · ${f.avg_r}R avg · ${f.total_r}R total</div>` : ''}
      ${(d.variants && d.variants.movers_short) ? (() => { const q = d.variants.movers_short; return `<div style="color:${q.avg_r >= 0 ? 'var(--soft)' : 'var(--amber-ink)'};font-size:11px;margin-top:2px;">Of those, shorts only: ${q.trades} trades · ${q.win_pct}% win · ${q.avg_r}R avg · ${q.total_r}R total (small sample, not statistically strong).</div>`; })() : ''}
      ${spark}
      <div style="color:${neg ? 'var(--amber-ink)' : 'var(--soft)'};font-size:11px;margin-top:6px;">${neg
        ? '⚠ After full Indian round-trip costs the raw rule set has negative expectancy. Use it as a discretionary filter and keep risk tiny; it is not a mechanical system yet.'
        : 'Positive in this sample — still validate on your own data before risking capital.'}</div>
      <div style="color:var(--soft);font-size:10px;margin-top:4px;">${(d.caveats || []).join(' ')}</div>`;
    el.innerHTML = rows;
  } catch (e) { el.textContent = 'Backtest unavailable.'; }
}

async function emailEntryReadyLab() {
  const btn = document.getElementById('ilab-email-btn');
  const st = document.getElementById('ilab-email-status');
  if (btn) { btn.disabled = true; btn.textContent = '✉ Sending…'; }
  if (st) st.textContent = '';
  try {
    const d = await (await fetch('/api/alerts/entry-ready', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'})).json();
    if (st) {
      st.textContent = d.ok ? `Sent ${d.count} setup(s) via ${d.via} → ${d.to}` : `Failed: ${d.error || 'unknown'}`;
      st.style.color = d.ok ? 'var(--green)' : 'var(--red)';
    }
  } catch (e) {
    if (st) { st.textContent = 'Send failed: ' + e.message; st.style.color = 'var(--red)'; }
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = '✉ Email entry-ready now'; }
  }
}

async function loadIntradayNews(isSearch) {
  const box = document.getElementById('ilab-news');
  if (!box) return;
  try {
    const q = (document.getElementById('ilab-news-q')?.value || '').trim();
    const url = isSearch && q ? `/api/news/search?q=${encodeURIComponent(q)}` : '/api/news/market';
    const r = await fetch(url);
    const d = await r.json();
    const items = d.items || [];
    box.innerHTML = items.length ? items.slice(0, 9).map(n => `
      <a href="${n.link || '#'}" target="_blank" style="display:block;background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:8px;text-decoration:none;color:var(--muted);">
        <div style="font-weight:600;line-height:1.35;margin-bottom:3px;">${n.title || ''}</div>
        <div style="font-size:10px;color:var(--soft);">${n.source || ''} · ${n.age || n.published || ''}</div>
      </a>`).join('') : '<div style="color:var(--soft);">No news found.</div>';
  } catch (e) { box.innerHTML = '<div style="color:var(--red-text);">Failed to load news.</div>'; }
}

let _ilabBusy = false;
async function safeRefreshIntradayLab() {
  if (_ilabBusy || document.hidden) return;
  _ilabBusy = true;
  try { await refreshIntradayLab(); }
  finally { _ilabBusy = false; }
}
loadIntradayNews(false);
loadBacktestLab();
safeRefreshIntradayLab();
setInterval(safeRefreshIntradayLab, 20000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) safeRefreshIntradayLab(); });
};
