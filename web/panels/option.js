/* Bharat Market Lab — option panel module (shared by standalone /option.html
 * and embedded /terminal.html shadow root without unsafe-eval). */
window.BML_PANELS = window.BML_PANELS || {};
window.BML_PANELS["option"] = function (document) {
let _olabSym = 'NIFTY';
let _olabExpiry = '';
const OL_USABLE = ['fresh', 'delayed', 'closed'];
const OL_LABEL = {fresh: 'FRESH', delayed: 'DELAYED', stale: 'STALE', closed: 'CLOSED',
                  unavailable: 'UNAVAILABLE', invalid: 'INVALID', unverified: 'UNVERIFIED'};
function olNum(n, dp) {
  if (n === null || n === undefined || !isFinite(n)) return '—';
  return Number(n).toLocaleString('en-IN', {minimumFractionDigits: dp, maximumFractionDigits: dp});
}
function olInt(n) { return olNum(n, 0); }
function olAge(sec) {
  if (sec === null || sec === undefined || !isFinite(sec)) return 'age unknown';
  if (sec < 60) return sec + 's ago';
  if (sec < 3600) return Math.round(sec / 60) + 'm ago';
  if (sec < 86400) return Math.round(sec / 3600) + 'h ago';
  return Math.round(sec / 86400) + 'd ago';
}
function olTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (isNaN(d)) return '—';
  return d.toLocaleTimeString('en-IN', {hour12: false, timeZone: 'Asia/Kolkata'}) + ' IST';
}
function olBadge(status) {
  const s = status || 'unavailable';
  return '<span class="olab-badge ' + s + '">' + (OL_LABEL[s] || String(s).toUpperCase()) + '</span>';
}
function syncSymButtons(sym) {
  const bar = document.getElementById('olab-sym-bar');
  if (!bar) return;
  bar.querySelectorAll('.olab-sym-btn[data-sym]').forEach(btn => {
    const active = btn.getAttribute('data-sym') === sym;
    btn.classList.toggle('is-active', active);
    btn.setAttribute('aria-pressed', active ? 'true' : 'false');
  });
}
async function loadExpiries(sym) {
  const sel = document.getElementById('olab-expiry-sel');
  if (!sel || sel.dataset.sym === sym) return;
  try {
    const d = await (await fetch('/api/optionchain/expiries?sym=' + encodeURIComponent(sym))).json();
    if (d.error || !d.expiries) return;
    sel.dataset.sym = sym;
    sel.innerHTML = '<option value="">Auto (nearest live)</option>' +
      d.expiries.map(e => `<option value="${e}">${e}</option>`).join('');
    sel.value = _olabExpiry;
  } catch (e) {}
}
function olLtp(v, below, intrinsic, ivInvalid, ivRaw) {
  const price = v == null ? '—' : '₹' + olNum(v, 2);
  let flags = '';
  if (below) {
    flags += ' <span class="olab-flag" title="Provider premium is below intrinsic value ₹' +
      olNum(intrinsic, 2) + ' — flagged, not adjusted. Do not trade off an impossible print.">⚠</span>';
  }
  if (ivInvalid) {
    flags += ' <span class="olab-flag" title="Provider IV missing/zero (raw: ' +
      String(ivRaw) + ') — Greeks not computed">⚠</span>';
  }
  return price + flags;
}
async function loadOptionLab(sym) {
  const switched = !!(sym && sym !== _olabSym);
  if (switched) _olabExpiry = '';
  if (sym) _olabSym = sym;
  syncSymButtons(_olabSym);
  const strat = document.getElementById('olab-strat');
  const body = document.getElementById('olab-body');
  const statusEl = document.getElementById('olab-status');
  const warnEl = document.getElementById('olab-warn');
  await loadExpiries(_olabSym);
  const sel = document.getElementById('olab-expiry-sel');
  if (sel) _olabExpiry = sel.value;
  try {
    const qs = '/api/optionchain?sym=' + encodeURIComponent(_olabSym) + (_olabExpiry ? '&expiry=' + encodeURIComponent(_olabExpiry) : '');
    const r = await fetch(qs);
    const d = await r.json();
    if (d.error) {
      if (statusEl) statusEl.innerHTML = '<b>Option chain unavailable</b> · ' + d.error;
      if (warnEl) { warnEl.hidden = true; }
      if (strat) strat.innerHTML = `<span style="color:var(--red-text);">Option Chain unavailable: ${d.error}</span>`;
      if (body) body.innerHTML = `<tr><td colspan="7" style="padding:12px;text-align:center;color:var(--soft);">${d.error}</td></tr>`;
      if (document.getElementById('olab-flags')) document.getElementById('olab-flags').textContent = '';
      return;
    }

    const snapStatus = d.snapshot_status || 'unavailable';
    const spotStatus = d.spot_status || 'unavailable';
    const usableSnap = OL_USABLE.indexOf(snapStatus) >= 0;
    const usableSpot = OL_USABLE.indexOf(spotStatus) >= 0;
    const snapTime = d.snapshot_time_ist || d.updated || null;

    if (statusEl) {
      statusEl.innerHTML = olBadge(snapStatus) +
        ' <span>Snapshot <b>' + olTime(snapTime) + '</b> · ' + olAge(d.snapshot_age_sec) +
        ' · source <b>' + (d.source || '—') + '</b> · fetched ' + olTime(d.fetched_at) + '</span>' +
        '<span style="flex-basis:100%;font-size:10.5px;">Basis: ' +
        (d.snapshot_freshness_basis === 'source_time' ? 'provider snapshot timestamp' : 'server receipt time only') +
        ' · per-contract rows: ' + (d.row_time_basis === 'chain_snapshot' ? 'no provider timestamp, chain snapshot applies' : d.row_time_basis || '—') +
        '</span>';
    }

    const warnings = [];
    if (!usableSnap) {
      warnings.push('<b>Snapshot is ' + (OL_LABEL[snapStatus] || snapStatus) + '.</b> The values below are the last provider snapshot (' +
        olAge(d.snapshot_age_sec) + '), not current market data. No bias or setup is generated from it.');
    }
    if (!usableSpot) {
      warnings.push('<b>Underlying spot is ' + (OL_LABEL[spotStatus] || spotStatus) + '.</b> Premium/OI context may not correspond to the current market.');
    }
    const flagCounts = d.flags || {};
    if (flagCounts.below_intrinsic_rows || flagCounts.invalid_or_missing_iv_rows) {
      const bits = [];
      if (flagCounts.below_intrinsic_rows) bits.push(flagCounts.below_intrinsic_rows + ' full-chain row(s) print below intrinsic value');
      if (flagCounts.invalid_or_missing_iv_rows) bits.push(flagCounts.invalid_or_missing_iv_rows + ' full-chain row(s) have missing/zero IV');
      warnings.push('<b>Provider data flags:</b> ' + bits.join('; ') + '. These prints are flagged row by row, never adjusted or replaced.');
    }
    if (warnEl) {
      warnEl.innerHTML = warnings.join('<br>');
      warnEl.hidden = !warnings.length;
    }

    const spotEl = document.getElementById('olab-spot');
    spotEl.textContent = `${d.sym} ${olNum(d.spot, 2)}`;
    spotEl.style.color = usableSpot ? 'var(--ink)' : 'var(--crimson)';
    document.getElementById('olab-spot-sub').innerHTML =
      olBadge(spotStatus) + ' · ' + olTime(d.spot_time_ist) + ' · ' + olAge(d.spot_age_sec) +
      '<br>Source: ' + (d.spot_source === 'quote_endpoint' ? 'separate quote endpoint' : 'chain asset print') +
      ' · ' + (d.spot_time_quality === 'provider' ? 'provider time' : 'provider time unavailable');

    const pcr = d.pcr;
    const pcrEl = document.getElementById('olab-pcr');
    const pcrSub = document.getElementById('olab-pcr-sub');
    if (pcr === null || pcr === undefined || !isFinite(pcr)) {
      pcrEl.textContent = '—';
      pcrEl.style.color = 'var(--muted)';
      pcrSub.textContent = 'PCR undefined — provider call OI is zero in the selected totals.';
    } else {
      pcrEl.textContent = Number(pcr).toFixed(2);
      pcrEl.style.color = pcr >= 1 ? 'var(--green)' : 'var(--red)';
      const scope = d.pcr_scope === 'provider_full_chain' ? 'full provider chain' : 'sum of provider strike rows';
      pcrSub.textContent = 'Scope: ' + scope +
        ' · returned window: ' + (d.pcr_returned == null ? '—' : Number(d.pcr_returned).toFixed(2)) +
        ' (' + (d.pcr_returned_scope || 'returned strikes') + ')';
    }

    const supEl = document.getElementById('olab-sup'), resEl = document.getElementById('olab-res');
    supEl.textContent = d.support == null ? '—' : olInt(d.support);
    supEl.style.color = d.support == null ? 'var(--muted)' : 'var(--green)';
    document.getElementById('olab-sup-sub').textContent = d.support == null
      ? 'No put OI at or below spot in the provider strike map.'
      : 'Highest put OI at/below spot · full strike map';
    resEl.textContent = d.resistance == null ? '—' : olInt(d.resistance);
    resEl.style.color = d.resistance == null ? 'var(--muted)' : 'var(--red)';
    document.getElementById('olab-res-sub').textContent = d.resistance == null
      ? 'No call OI at or above spot in the provider strike map.'
      : 'Highest call OI at/above spot · full strike map';

    const painEl = document.getElementById('olab-pain');
    painEl.textContent = d.max_pain == null ? '—' : olInt(d.max_pain);
    const painParts = ['Full provider strike map'];
    if (d.max_pain_returned != null && d.max_pain_returned !== d.max_pain) {
      painParts.push('returned window: ' + olInt(d.max_pain_returned));
    }
    document.getElementById('olab-pain-sub').textContent = d.max_pain == null
      ? 'No open interest in the provider strike map.'
      : painParts.join(' · ');

    document.getElementById('olab-expiry').textContent = d.expiry || '—';
    document.getElementById('olab-updated').textContent =
      (d.expiry_iso || '') + (d.lot_size ? ' · lot ' + d.lot_size + ' (static config)' : '');

    if (strat) {
      const pcrOk = pcr !== null && pcr !== undefined && isFinite(pcr);
      if (!usableSnap || !usableSpot || !pcrOk) {
        const why = !usableSnap
          ? 'the option chain snapshot is ' + (OL_LABEL[snapStatus] || snapStatus).toLowerCase()
          : !usableSpot
            ? 'the underlying spot is ' + (OL_LABEL[spotStatus] || spotStatus).toLowerCase()
            : 'PCR is undefined (zero call OI)';
        strat.innerHTML = '<b>No option bias or suggested setup is shown.</b> ' +
          '<span style="color:var(--soft);">Reason: ' + why + '. The raw chain is displayed above with its flags; it is not converted into a trade idea.</span>';
      } else {
        const bias = pcr >= 1.1 ? 'BULLISH (put writers dominant)' : (pcr <= 0.85 ? 'BEARISH (call writers dominant)' : 'RANGE-BOUND');
        let rec;
        if (pcr >= 1.1) {
          rec = d.resistance == null
            ? 'Buy ' + d.atm + ' CE (no call-OI resistance level above spot is available)'
            : 'Buy ' + d.atm + ' CE or a bull call spread (' + d.atm + '/' + d.resistance + ')';
        } else if (pcr <= 0.85) {
          rec = d.support == null
            ? 'Buy ' + d.atm + ' PE (no put-OI support level below spot is available)'
            : 'Buy ' + d.atm + ' PE or a bear put spread (' + d.atm + '/' + d.support + ')';
        } else {
          rec = (d.support != null && d.resistance != null)
            ? 'Iron condor / strangle between ' + d.support + ' PE and ' + d.resistance + ' CE'
            : 'No range trade: both support and resistance levels are required, and one is unavailable';
        }
        const closedNote = snapStatus === 'closed'
          ? ' · Market closed — this is an official close snapshot for review, not a live entry.'
          : (snapStatus === 'delayed' ? ' · Snapshot is delayed; check the age before acting.' : '');
        strat.innerHTML = `<b>${d.sym} option bias (heuristic):</b> ${bias} · <b>Suggested paper-review setup:</b> ${rec}`
          + `<br><span style="color:var(--soft);">Spot ${olNum(d.spot, 2)} · Max pain ${d.max_pain == null ? '—' : olInt(d.max_pain)} · Expiry ${d.expiry || '—'} · OI ${olInt(d.total_ce_oi)} CE / ${olInt(d.total_pe_oi)} PE · PCR scope: ${d.pcr_scope === 'provider_full_chain' ? 'full chain' : 'returned rows'}${closedNote} · Heuristic only, not advice.</span>`;
      }
    }

    const w = d.window || {};
    const scope = document.getElementById('olab-scope');
    if (scope) {
      scope.textContent = (w.lo != null && w.hi != null)
        ? 'Window ' + olInt(w.lo) + '–' + olInt(w.hi) + ' · ' + (w.n || 0) + ' displayed of ' + (d.strike_rows_total || 0) + ' provider strikes'
        : '';
    }

    const chain = d.chain || [];
    const maxOi = Math.max(1, ...chain.map(x => Math.max(Number(x.ce_oi) || 0, Number(x.pe_oi) || 0)));
    body.innerHTML = chain.map(x => {
      const ceW = Math.min(96, Math.round(((Number(x.ce_oi) || 0) / maxOi) * 92));
      const peW = Math.min(96, Math.round(((Number(x.pe_oi) || 0) / maxOi) * 92));
      const isAtm = x.strike === d.atm;
      return `<tr class="${isAtm ? 'is-atm' : ''}">
        <td class="olab-oi-cell"><span class="olab-oi-bar ce" style="width:${ceW}%"></span><span class="olab-oi-val">${olInt(x.ce_oi)}</span></td>
        <td style="color:${x.ce_chg_oi>=0?'var(--green)':'var(--red)'};">${x.ce_chg_oi>0?'+':''}${olInt(x.ce_chg_oi)}</td>
        <td title="${x.ce_iv_invalid ? 'Provider IV unavailable; raw ' + x.ce_iv_raw : 'IV ' + x.ce_iv}">${olLtp(x.ce_ltp, x.ce_below_intrinsic, x.ce_intrinsic, x.ce_iv_invalid, x.ce_iv_raw)}</td>
        <td class="col-strike" title="Row time basis: ${x.time_basis || 'chain_snapshot'}">${x.strike}${isAtm ? ' ·' : ''}</td>
        <td title="${x.pe_iv_invalid ? 'Provider IV unavailable; raw ' + x.pe_iv_raw : 'IV ' + x.pe_iv}">${olLtp(x.pe_ltp, x.pe_below_intrinsic, x.pe_intrinsic, x.pe_iv_invalid, x.pe_iv_raw)}</td>
        <td style="color:${x.pe_chg_oi>=0?'var(--green)':'var(--red)'};">${x.pe_chg_oi>0?'+':''}${olInt(x.pe_chg_oi)}</td>
        <td class="olab-oi-cell"><span class="olab-oi-bar pe" style="width:${peW}%"></span><span class="olab-oi-val">${olInt(x.pe_oi)}</span></td>
      </tr>`;
    }).join('');
    if (switched && body) {
      body.classList.remove('bml-crossfade');
      void body.offsetWidth;
      body.classList.add('bml-crossfade');
    }

    const flagsEl = document.getElementById('olab-flags');
    if (flagsEl) {
      const f = d.flags || {};
      const parts = [];
      if (f.below_intrinsic_rows) parts.push(f.below_intrinsic_rows + ' full-chain row(s) print below intrinsic value and are flagged “below intrinsic”.');
      if (f.invalid_or_missing_iv_rows) parts.push(f.invalid_or_missing_iv_rows + ' full-chain row(s) have missing/zero IV and are flagged “IV n/a”.');
      if (d.india_vix != null) parts.push('India VIX print: ' + olNum(d.india_vix, 2) + '.');
      parts.push('Rows carry no provider timestamp; time basis is the chain snapshot above.');
      flagsEl.textContent = parts.join(' ');
    }

    _olabLastData = d;
    renderProbabilityDesk(d);
    renderPayoffBuilder(d, _olabPreset);
    loadIntradayOi(_olabSym);
  } catch (e) {
    if (statusEl) statusEl.innerHTML = '<b>Option chain failed to load</b> · network or server error. No cached values are substituted.';
    if (strat) strat.innerHTML = '<span style="color:var(--red-text);">Option chain failed to load.</span>';
    if (body) body.innerHTML = '<tr><td colspan="7" style="padding:12px;text-align:center;color:var(--soft);">Option chain failed to load.</td></tr>';
  }
}

/* ===== Expiry & Probability Desk + Interactive Spread Payoff Builder ===== */
let _olabLastData = null;
let _olabPreset = 'bull_call';
let _olabBuiltSpread = null;

function olFmtLakh(n) {
  if (n == null || !isFinite(n)) return '—';
  if (n >= 10000000) return (n / 10000000).toFixed(2) + ' Cr';
  if (n >= 100000) return (n / 100000).toFixed(1) + ' L';
  return olInt(n);
}

function renderProbabilityDesk(d) {
  const badge = document.getElementById('olab-prob-badge');
  const moveEl = document.getElementById('olab-prob-move');
  const moveSub = document.getElementById('olab-prob-move-sub');
  const strEl = document.getElementById('olab-prob-straddle');
  const strSub = document.getElementById('olab-prob-straddle-sub');
  const pinEl = document.getElementById('olab-prob-pin');
  const pinSub = document.getElementById('olab-prob-pin-sub');
  const putWalls = document.getElementById('olab-put-walls');
  const callWalls = document.getElementById('olab-call-walls');
  if (!moveEl) return;

  const chain = d.chain || [];
  const spot = Number(d.spot);
  const atmRow = chain.find(x => x.strike === d.atm) || chain[Math.floor(chain.length / 2)];
  const ceLtp = atmRow && atmRow.ce_ltp != null ? Number(atmRow.ce_ltp) : null;
  const peLtp = atmRow && atmRow.pe_ltp != null ? Number(atmRow.pe_ltp) : null;
  const straddle = (ceLtp != null && peLtp != null) ? (ceLtp + peLtp) : null;

  if (straddle != null && isFinite(spot)) {
    const lo = Math.round(d.atm - straddle);
    const hi = Math.round(d.atm + straddle);
    moveEl.textContent = olInt(lo) + ' – ' + olInt(hi);
    const pct = ((straddle / spot) * 100).toFixed(2);
    moveSub.textContent = '±' + olNum(straddle, 1) + ' pts (±' + pct + '%) ATM straddle band';
    strEl.textContent = '₹' + olNum(straddle, 2);
    strSub.textContent = olInt(d.atm) + ' CE ₹' + olNum(ceLtp, 1) + ' + PE ₹' + olNum(peLtp, 1);
  } else {
    moveEl.textContent = '—';
    moveSub.textContent = 'ATM straddle unavailable';
    strEl.textContent = '—';
    strSub.textContent = 'CE + PE LTP required';
  }

  if (d.max_pain != null && isFinite(spot)) {
    const diff = d.max_pain - spot;
    pinEl.textContent = olInt(d.max_pain);
    pinSub.textContent = (diff >= 0 ? '+' : '') + olNum(diff, 0) + ' pts (' + ((diff / spot) * 100).toFixed(2) + '%) vs spot';
  } else {
    pinEl.textContent = '—';
    pinSub.textContent = 'Max Pain unavailable';
  }

  if (badge) {
    const pcr = d.pcr;
    if (pcr == null || !isFinite(pcr)) badge.textContent = 'PCR unavailable';
    else if (pcr >= 1.1) badge.textContent = 'Mild Upside Tilt · PCR ' + Number(pcr).toFixed(2);
    else if (pcr <= 0.85) badge.textContent = 'Mild Downside Tilt · PCR ' + Number(pcr).toFixed(2);
    else badge.textContent = 'Range / Pin Zone · PCR ' + Number(pcr).toFixed(2);
  }

  const topPuts = chain.filter(x => x.strike <= spot && (x.pe_oi || 0) > 0)
    .sort((a, b) => (b.pe_oi || 0) - (a.pe_oi || 0)).slice(0, 3);
  const topCalls = chain.filter(x => x.strike >= spot && (x.ce_oi || 0) > 0)
    .sort((a, b) => (b.ce_oi || 0) - (a.ce_oi || 0)).slice(0, 3);
  const maxWall = Math.max(1,
    ...(topPuts.map(x => Number(x.pe_oi) || 0)),
    ...(topCalls.map(x => Number(x.ce_oi) || 0))
  );

  if (putWalls) {
    putWalls.innerHTML = topPuts.length ? topPuts.map(x => {
      const w = Math.max(8, Math.round((Number(x.pe_oi) / maxWall) * 100));
      return `<div class="olab-wall-row"><span>${x.strike}</span><div class="olab-wall-track"><div class="olab-wall-fill pe" style="width:${w}%"></div></div><span style="text-align:right;color:var(--green-ink)">${olFmtLakh(x.pe_oi)}</span></div>`;
    }).join('') : '<div class="olab-pm-s">No put OI walls below spot</div>';
  }
  if (callWalls) {
    callWalls.innerHTML = topCalls.length ? topCalls.map(x => {
      const w = Math.max(8, Math.round((Number(x.ce_oi) / maxWall) * 100));
      return `<div class="olab-wall-row"><span>${x.strike}</span><div class="olab-wall-track"><div class="olab-wall-fill ce" style="width:${w}%"></div></div><span style="text-align:right;color:var(--red-ink)">${olFmtLakh(x.ce_oi)}</span></div>`;
    }).join('') : '<div class="olab-pm-s">No call OI walls above spot</div>';
  }
}

function buildSpreadLegs(d, preset) {
  const chain = (d && d.chain) ? d.chain.slice().sort((a, b) => a.strike - b.strike) : [];
  if (chain.length < 3) return null;
  const atmIdx = Math.max(1, Math.min(chain.length - 2, chain.findIndex(x => x.strike === d.atm)));
  const atm = chain[atmIdx];
  const stepUp = chain[Math.min(chain.length - 1, atmIdx + 2)] || chain[chain.length - 1];
  const stepDn = chain[Math.max(0, atmIdx - 2)] || chain[0];
  const wingUp = chain[Math.min(chain.length - 1, atmIdx + 4)] || stepUp;
  const wingDn = chain[Math.max(0, atmIdx - 4)] || stepDn;
  const lot = Number(d.lot_size || 1);

  if (preset === 'bull_call') {
    if (atm.ce_ltp == null || stepUp.ce_ltp == null) return null;
    return { name: 'Bull Call Spread', lot: lot, legs: [
      { side: 'BUY', type: 'CE', strike: atm.strike, prem: Number(atm.ce_ltp) },
      { side: 'SELL', type: 'CE', strike: stepUp.strike, prem: Number(stepUp.ce_ltp) }
    ]};
  }
  if (preset === 'bear_put') {
    if (atm.pe_ltp == null || stepDn.pe_ltp == null) return null;
    return { name: 'Bear Put Spread', lot: lot, legs: [
      { side: 'BUY', type: 'PE', strike: atm.strike, prem: Number(atm.pe_ltp) },
      { side: 'SELL', type: 'PE', strike: stepDn.strike, prem: Number(stepDn.pe_ltp) }
    ]};
  }
  if (preset === 'iron_condor') {
    if (stepUp.ce_ltp == null || wingUp.ce_ltp == null || stepDn.pe_ltp == null || wingDn.pe_ltp == null) return null;
    return { name: 'Iron Condor', lot: lot, legs: [
      { side: 'SELL', type: 'PE', strike: stepDn.strike, prem: Number(stepDn.pe_ltp) },
      { side: 'BUY', type: 'PE', strike: wingDn.strike, prem: Number(wingDn.pe_ltp) },
      { side: 'SELL', type: 'CE', strike: stepUp.strike, prem: Number(stepUp.ce_ltp) },
      { side: 'BUY', type: 'CE', strike: wingUp.strike, prem: Number(wingUp.ce_ltp) }
    ]};
  }
  if (preset === 'long_straddle') {
    if (atm.ce_ltp == null || atm.pe_ltp == null) return null;
    return { name: 'Long Straddle', lot: lot, legs: [
      { side: 'BUY', type: 'CE', strike: atm.strike, prem: Number(atm.ce_ltp) },
      { side: 'BUY', type: 'PE', strike: atm.strike, prem: Number(atm.pe_ltp) }
    ]};
  }
  return null;
}

function evalPayoff(legs, lot, px) {
  let pnl = 0;
  legs.forEach(l => {
    const intr = l.type === 'CE' ? Math.max(0, px - l.strike) : Math.max(0, l.strike - px);
    pnl += (l.side === 'BUY' ? (intr - l.prem) : (l.prem - intr)) * lot;
  });
  return pnl;
}

function renderPayoffBuilder(d, preset) {
  const svg = document.getElementById('olab-payoff-svg');
  const netEl = document.getElementById('olab-po-net');
  const maxpEl = document.getElementById('olab-po-maxp');
  const maxlEl = document.getElementById('olab-po-maxl');
  const beEl = document.getElementById('olab-po-be');
  const sumEl = document.getElementById('olab-po-summary');
  const lblEl = document.getElementById('olab-payoff-legs-label');
  if (!svg) return;

  const built = buildSpreadLegs(d, preset);
  _olabBuiltSpread = null;
  if (!built) {
    svg.innerHTML = '<text x="210" y="78" text-anchor="middle" fill="#53635A" font-size="12" font-family="Inter,sans-serif">Waiting for live option chain strikes…</text>';
    if (netEl) netEl.textContent = '—';
    if (maxpEl) maxpEl.textContent = '—';
    if (maxlEl) maxlEl.textContent = '—';
    if (beEl) beEl.textContent = '—';
    return;
  }

  const spot = Number(d.spot);
  const strikes = built.legs.map(l => l.strike);
  const span = Math.max(300, (Math.max(...strikes) - Math.min(...strikes)) * 1.6, spot * 0.025);
  const minX = Math.min(...strikes, spot) - span * 0.55;
  const maxX = Math.max(...strikes, spot) + span * 0.55;
  const N = 80;
  const pts = [];
  for (let i = 0; i <= N; i++) {
    const px = minX + (i / N) * (maxX - minX);
    pts.push({ px: px, pnl: evalPayoff(built.legs, built.lot, px) });
  }

  const pnls = pts.map(p => p.pnl);
  const maxPnl = Math.max(...pnls, 1);
  const minPnl = Math.min(...pnls, -1);
  const netFlow = built.legs.reduce((acc, l) => acc + (l.side === 'BUY' ? -l.prem : l.prem), 0) * built.lot;

  const bes = [];
  for (let i = 1; i < pts.length; i++) {
    const a = pts[i - 1], b = pts[i];
    if ((a.pnl <= 0 && b.pnl > 0) || (a.pnl >= 0 && b.pnl < 0)) {
      const t = Math.abs(a.pnl) / Math.max(1e-6, Math.abs(a.pnl) + Math.abs(b.pnl));
      bes.push(Math.round(a.px + t * (b.px - a.px)));
    }
  }

  const W = 420, H = 150, padL = 14, padR = 14, padT = 16, padB = 22;
  const xMap = px => padL + ((px - minX) / (maxX - minX)) * (W - padL - padR);
  const yMap = v => padT + ((maxPnl - v) / Math.max(1, maxPnl - minPnl)) * (H - padT - padB);
  const yZero = yMap(0);
  const xSpot = xMap(spot);

  const lineD = pts.map((p, i) => (i === 0 ? 'M' : 'L') + xMap(p.px).toFixed(1) + ',' + yMap(p.pnl).toFixed(1)).join(' ');
  const posPts = pts.map(p => `${xMap(p.px).toFixed(1)},${Math.min(yZero, yMap(p.pnl)).toFixed(1)}`).join(' ');
  const negPts = pts.map(p => `${xMap(p.px).toFixed(1)},${Math.max(yZero, yMap(p.pnl)).toFixed(1)}`).join(' ');
  const posPoly = `${xMap(pts[0].px).toFixed(1)},${yZero.toFixed(1)} ${posPts} ${xMap(pts[pts.length - 1].px).toFixed(1)},${yZero.toFixed(1)}`;
  const negPoly = `${xMap(pts[0].px).toFixed(1)},${yZero.toFixed(1)} ${negPts} ${xMap(pts[pts.length - 1].px).toFixed(1)},${yZero.toFixed(1)}`;

  const beDots = bes.map(b => {
    const bx = xMap(b).toFixed(1);
    return `<circle cx="${bx}" cy="${yZero.toFixed(1)}" r="3.5" fill="#B58A4A" stroke="#FFFEFA" stroke-width="1.2"/><text x="${bx}" y="${(H - 6)}" text-anchor="middle" fill="#805C24" font-size="9.5" font-weight="700" font-family="JetBrains Mono,monospace">${olInt(b)}</text>`;
  }).join('');

  svg.innerHTML =
    `<polygon points="${posPoly}" fill="rgba(20,108,67,0.16)"/>` +
    `<polygon points="${negPoly}" fill="rgba(180,35,44,0.14)"/>` +
    `<line x1="${padL}" y1="${yZero.toFixed(1)}" x2="${W - padR}" y2="${yZero.toFixed(1)}" stroke="#94A39B" stroke-dasharray="3,3" stroke-width="1"/>` +
    `<line x1="${xSpot.toFixed(1)}" y1="${padT}" x2="${xSpot.toFixed(1)}" y2="${H - padB}" stroke="#0B4D38" stroke-dasharray="2,2" stroke-width="1"/>` +
    `<path d="${lineD}" fill="none" stroke="#17251F" stroke-width="2" stroke-linejoin="round"/>` +
    `<text x="${xSpot.toFixed(1)}" y="11" text-anchor="middle" fill="#0B4D38" font-size="9" font-weight="700" font-family="JetBrains Mono,monospace">Spot ${olInt(spot)}</text>` +
    beDots;

  const isUnlimitedProfit = preset === 'long_straddle';
  const netTxt = (netFlow >= 0 ? 'Cr ₹' : 'Dr ₹') + olInt(Math.abs(netFlow));
  const maxPTxt = isUnlimitedProfit ? 'Unlimited' : '+₹' + olInt(maxPnl);
  const maxLTxt = '−₹' + olInt(Math.abs(minPnl));
  const beTxt = bes.length ? bes.map(olInt).join(' / ') : '—';
  const legsText = built.legs.map(l => `${l.side[0]} ${l.strike}${l.type} @₹${olNum(l.prem, 1)}`).join(' · ');

  if (lblEl) lblEl.textContent = built.legs.length + ' legs · lot ' + built.lot;
  if (netEl) netEl.textContent = netTxt;
  if (maxpEl) maxpEl.textContent = maxPTxt;
  if (maxlEl) maxlEl.textContent = maxLTxt;
  if (beEl) beEl.textContent = beTxt;
  if (sumEl) sumEl.textContent = legsText;

  _olabBuiltSpread = {
    sym: d.sym, strategy: built.name, expiry: d.expiry || '—',
    legsText: legsText, netText: netTxt, maxProfit: maxPTxt, maxLoss: maxLTxt, breakevens: beTxt
  };
}

const presetBar = document.getElementById('olab-payoff-presets');
if (presetBar) {
  presetBar.addEventListener('click', function (e) {
    const btn = e.target.closest('.olab-preset-btn[data-preset]');
    if (!btn) return;
    _olabPreset = btn.getAttribute('data-preset');
    presetBar.querySelectorAll('.olab-preset-btn').forEach(b => b.classList.toggle('is-active', b === btn));
    if (_olabLastData) renderPayoffBuilder(_olabLastData, _olabPreset);
  });
}

const saveBtn = document.getElementById('olab-po-save');
if (saveBtn) {
  saveBtn.addEventListener('click', function () {
    if (!_olabBuiltSpread) return;
    const KEY = 'bml_paper_spreads_v1';
    let list = [];
    try { list = JSON.parse(localStorage.getItem(KEY) || '[]') || []; } catch (e) { list = []; }
    const now = new Date().toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) + ' IST';
    list.push(Object.assign({ id: Date.now().toString(36), savedAt: now }, _olabBuiltSpread));
    try { localStorage.setItem(KEY, JSON.stringify(list.slice(-30))); } catch (e) {}
    const orig = saveBtn.textContent;
    saveBtn.textContent = '✓ Saved · View in Trades';
    saveBtn.onclick = function () { location.href = '/trades.html'; };
    setTimeout(function () { saveBtn.textContent = orig; saveBtn.onclick = null; }, 3500);
  });
}

/* ===== Intraday OI Addition & ATM Straddle Decay (3-min time series) ===== */
async function loadIntradayOi(sym) {
  const badge = document.getElementById('olab-oi-badge');
  const note = document.getElementById('olab-oi-note');
  const oiSvg = document.getElementById('olab-oi-svg');
  const strSvg = document.getElementById('olab-str-svg');
  const pcrTrend = document.getElementById('olab-oi-pcr-trend');
  const peAddEl = document.getElementById('olab-oi-pe-add');
  const ceAddEl = document.getElementById('olab-oi-ce-add');
  const strChgEl = document.getElementById('olab-str-chg');
  const strLastEl = document.getElementById('olab-str-last');
  const strFirstEl = document.getElementById('olab-str-first');
  if (!oiSvg || !strSvg) return;

  try {
    const r = await fetch('/api/oi/intraday?sym=' + encodeURIComponent(sym || _olabSym));
    const d = await r.json();
    if (d.error) throw new Error(d.error);
    const pts = d.points || [];
    const sum = d.summary || {};
    if (note) note.textContent = d.note || '';
    if (badge) {
      badge.textContent = pts.length
        ? (pts.length + ' snaps · ' + (d.date || '') + (d.is_historical_session ? ' (last session)' : ''))
        : 'Waiting for open session';
    }
    if (!pts.length) {
      oiSvg.innerHTML = '<text x="210" y="74" text-anchor="middle" fill="#53635A" font-size="11.5" font-family="Inter,sans-serif">No 3m OI snapshots yet for ' + (sym || _olabSym) + '</text>';
      strSvg.innerHTML = '<text x="210" y="74" text-anchor="middle" fill="#53635A" font-size="11.5" font-family="Inter,sans-serif">Straddle curve records once NSE opens</text>';
      if (pcrTrend) pcrTrend.textContent = 'PCR —';
      if (peAddEl) peAddEl.textContent = '—';
      if (ceAddEl) ceAddEl.textContent = '—';
      if (strChgEl) strChgEl.textContent = '—';
      if (strLastEl) strLastEl.textContent = '—';
      if (strFirstEl) strFirstEl.textContent = '—';
      return;
    }

    if (pcrTrend) {
      const pf = sum.pcr_first != null ? Number(sum.pcr_first).toFixed(2) : '—';
      const pl = sum.pcr_last != null ? Number(sum.pcr_last).toFixed(2) : '—';
      pcrTrend.textContent = 'PCR ' + pf + ' → ' + pl;
    }
    const fmtSignedLakh = v => {
      if (v == null || !isFinite(v)) return '—';
      return (v > 0 ? '+' : v < 0 ? '−' : '') + olFmtLakh(Math.abs(v));
    };
    if (peAddEl) peAddEl.textContent = fmtSignedLakh(sum.pe_oi_add);
    if (ceAddEl) ceAddEl.textContent = fmtSignedLakh(sum.ce_oi_add);
    if (strLastEl) strLastEl.textContent = sum.straddle_last != null ? '₹' + olNum(sum.straddle_last, 2) : '—';
    if (strFirstEl) strFirstEl.textContent = sum.straddle_first != null ? '₹' + olNum(sum.straddle_first, 2) : '—';
    if (strChgEl) {
      if (sum.straddle_chg != null && sum.straddle_chg_pct != null) {
        const sgn = sum.straddle_chg >= 0 ? '+' : '−';
        strChgEl.textContent = sgn + '₹' + olNum(Math.abs(sum.straddle_chg), 1) + ' (' + sgn + Math.abs(sum.straddle_chg_pct).toFixed(1) + '%)';
        strChgEl.style.color = sum.straddle_chg <= 0 ? 'var(--green-ink)' : 'var(--amber-ink)';
      } else {
        strChgEl.textContent = '1 anchor snap';
        strChgEl.style.color = 'var(--soft)';
      }
    }

    const W = 420, H = 142, padL = 10, padR = 10, padT = 14, padB = 22;
    const xAt = i => pts.length <= 1 ? W / 2 : (padL + (i / (pts.length - 1)) * (W - padL - padR));
    const firstLbl = pts[0].ist || '';
    const lastLbl = pts[pts.length - 1].ist || '';

    const oiVals = [];
    pts.forEach(p => { oiVals.push(Number(p.ce_oi_add) || 0, Number(p.pe_oi_add) || 0); });
    const oiMin = Math.min(0, ...oiVals), oiMax = Math.max(1, ...oiVals);
    const oiSpan = Math.max(1, oiMax - oiMin);
    const yOi = v => padT + ((oiMax - v) / oiSpan) * (H - padT - padB);
    const y0 = yOi(0);
    const cePath = pts.map((p, i) => (i === 0 ? 'M' : 'L') + xAt(i).toFixed(1) + ',' + yOi(Number(p.ce_oi_add) || 0).toFixed(1)).join(' ');
    const pePath = pts.map((p, i) => (i === 0 ? 'M' : 'L') + xAt(i).toFixed(1) + ',' + yOi(Number(p.pe_oi_add) || 0).toFixed(1)).join(' ');
    const lastCe = pts[pts.length - 1], lastPe = pts[pts.length - 1];
    oiSvg.innerHTML =
      `<line x1="${padL}" y1="${y0.toFixed(1)}" x2="${W - padR}" y2="${y0.toFixed(1)}" stroke="#94A39B" stroke-dasharray="3,3" stroke-width="1"/>` +
      (pts.length > 1
        ? `<path d="${pePath}" fill="none" stroke="#146C43" stroke-width="2" stroke-linejoin="round"/><path d="${cePath}" fill="none" stroke="#B4232C" stroke-width="2" stroke-linejoin="round"/>`
        : '') +
      `<circle cx="${xAt(pts.length - 1).toFixed(1)}" cy="${yOi(Number(lastPe.pe_oi_add) || 0).toFixed(1)}" r="3.5" fill="#146C43"/>` +
      `<circle cx="${xAt(pts.length - 1).toFixed(1)}" cy="${yOi(Number(lastCe.ce_oi_add) || 0).toFixed(1)}" r="3.5" fill="#B4232C"/>` +
      `<text x="${padL}" y="${H - 5}" fill="#53635A" font-size="9.5" font-family="JetBrains Mono,monospace">${firstLbl} IST</text>` +
      `<text x="${W - padR}" y="${H - 5}" text-anchor="end" fill="#53635A" font-size="9.5" font-family="JetBrains Mono,monospace">${lastLbl} IST</text>`;

    const strPts = pts.filter(p => p.straddle != null && isFinite(Number(p.straddle)));
    if (!strPts.length) {
      strSvg.innerHTML = '<text x="210" y="74" text-anchor="middle" fill="#53635A" font-size="11.5" font-family="Inter,sans-serif">ATM straddle LTP unavailable in snapshots</text>';
    } else {
      const vals = strPts.map(p => Number(p.straddle));
      const sMin = Math.min(...vals), sMax = Math.max(...vals);
      const padV = Math.max(2, (sMax - sMin) * 0.15);
      const lo = sMin - padV, hi = sMax + padV;
      const xStr = i => strPts.length <= 1 ? W / 2 : (padL + (i / (strPts.length - 1)) * (W - padL - padR));
      const yStr = v => padT + ((hi - v) / Math.max(1e-6, hi - lo)) * (H - padT - padB);
      const sPath = strPts.map((p, i) => (i === 0 ? 'M' : 'L') + xStr(i).toFixed(1) + ',' + yStr(Number(p.straddle)).toFixed(1)).join(' ');
      const areaD = strPts.length > 1
        ? (sPath + ` L${xStr(strPts.length - 1).toFixed(1)},${(H - padB).toFixed(1)} L${xStr(0).toFixed(1)},${(H - padB).toFixed(1)} Z`)
        : '';
      strSvg.innerHTML =
        (areaD ? `<path d="${areaD}" fill="rgba(11,77,56,0.12)"/>` : '') +
        (strPts.length > 1 ? `<path d="${sPath}" fill="none" stroke="#0B4D38" stroke-width="2" stroke-linejoin="round"/>` : '') +
        `<circle cx="${xStr(strPts.length - 1).toFixed(1)}" cy="${yStr(vals[vals.length - 1]).toFixed(1)}" r="3.5" fill="#0B4D38"/>` +
        `<text x="${padL}" y="11" fill="#53635A" font-size="9.5" font-family="JetBrains Mono,monospace">Hi ₹${olNum(sMax, 1)} · Lo ₹${olNum(sMin, 1)}</text>` +
        `<text x="${padL}" y="${H - 5}" fill="#53635A" font-size="9.5" font-family="JetBrains Mono,monospace">${strPts[0].ist || ''} IST</text>` +
        `<text x="${W - padR}" y="${H - 5}" text-anchor="end" fill="#53635A" font-size="9.5" font-family="JetBrains Mono,monospace">${strPts[strPts.length - 1].ist || ''} IST</text>`;
    }
  } catch (e) {
    if (badge) badge.textContent = 'Unavailable';
    if (note) note.textContent = 'Intraday OI series unavailable right now.';
  }
}

window.loadOptionLab = loadOptionLab;
loadOptionLab('NIFTY');
PollGuard.register("optionlab", 45000, loadOptionLab);
};
