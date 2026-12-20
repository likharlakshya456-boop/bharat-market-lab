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
  } catch (e) {
    if (statusEl) statusEl.innerHTML = '<b>Option chain failed to load</b> · network or server error. No cached values are substituted.';
    if (strat) strat.innerHTML = '<span style="color:var(--red-text);">Option chain failed to load.</span>';
    if (body) body.innerHTML = '<tr><td colspan="7" style="padding:12px;text-align:center;color:var(--soft);">Option chain failed to load.</td></tr>';
  }
}
window.loadOptionLab = loadOptionLab;
loadOptionLab('NIFTY');
PollGuard.register("optionlab", 45000, loadOptionLab);
};
