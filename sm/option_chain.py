"""Live index option chain (NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX, BANKEX).

Source: NSE's own option-chain-v3 endpoint is primary for the four NSE
indices (official exchange chain, expiry snapshot timestamp). Upstox public
option-analytics endpoints remain the source for BSE indices (SENSEX/BANKEX)
and the fallback for NSE indices. Both return plain JSON with no auth.
"""

import json
import math
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime

from sx import market as M
from . import breakers as B
from . import nse as NSE
from . import quote_contract as Q

# Any LTP below intrinsic value by more than this many rupees is flagged.
INTRINSIC_TOL = 0.01
IV_PLAUSIBLE = (0.01, 500.0)   # percent; outside this is flagged, never replaced

# sym -> (upstox underlier name, asset key fallback, lot size)
UNDERLYINGS = {
    "NIFTY": ("nifty", "NSE_INDEX|Nifty 50", 75),
    "BANKNIFTY": ("banknifty", "NSE_INDEX|Nifty Bank", 35),
    "FINNIFTY": ("finnifty", "NSE_INDEX|Nifty Fin Service", 65),
    "MIDCPNIFTY": ("midcpnifty", "NSE_INDEX|NIFTY MID SELECT", 120),
    "SENSEX": ("sensex", "BSE_INDEX|SENSEX", 20),
    "BANKEX": ("bankex", "BSE_INDEX|BANKEX", 30),
}
INDICES = set(UNDERLYINGS)

# NSE hosts these four indices on its own option-chain-v3 endpoint. SENSEX
# and BANKEX are BSE contracts and stay with Upstox.
NSE_INDICES = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"}
_NSE_BASE = "https://www.nseindia.com"
_NSE_CHAIN_REFERER = "https://www.nseindia.com/option-chain"

_BASE = "https://service.upstox.com"
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://upstox.com/",
    "Origin": "https://upstox.com",
}
_TTL = 1.0           # chain cache: refetch at most once a second
_EXPIRY_TTL = 3600.0
_lock = threading.Lock()
_cache = {}
_expiry_cache = {}
_nse_expiry_cache = {}


def _get_nse_json(url, timeout=15):
    """NSE option-chain JSON GET (separate breaker; cookies come from nse.py)."""
    return NSE.fetch_url(url, timeout=timeout, referer=_NSE_CHAIN_REFERER,
                         provider="nse_option")


def _get_json(url, timeout=15):
    """Upstox chain JSON GET guarded by the shared breaker."""
    prov = "upstox"
    if not B.allow(prov):
        raise B.BreakerOpen(prov, B.retry_after(prov))
    last = None
    retry_hint = None
    for attempt in range(3):
        headers = dict(_HEADERS)
        headers["x-request-id"] = "WUPW-" + str(uuid.uuid4())
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            B.record(prov, True)
            return data
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429:
                retry_hint = 120.0
                break
            if e.code in (401, 403):
                retry_hint = 300.0
                break
            if attempt < 2:
                time.sleep(0.4 * (attempt + 1))
        except Exception as e:  # transient upstream hiccups are common
            last = e
            if attempt < 2:
                time.sleep(0.4 * (attempt + 1))
    if last is None:
        last = RuntimeError("empty response")
    err = (f"HTTP {last.code}" if isinstance(last, urllib.error.HTTPError)
           else type(last).__name__)
    B.record(prov, False, retry_after_sec=retry_hint, error=err)
    raise last


def _parse_expiry(s):
    try:
        return datetime.strptime(str(s), "%d-%m-%Y").date()
    except Exception:
        return None


def _expiries(sym):
    """Upcoming expiries for an index as [(iso_date, dd-mm-yyyy)], nearest first."""
    now = time.time()
    hit = _expiry_cache.get(sym)
    if hit and now - hit[0] < _EXPIRY_TTL:
        return hit[1]

    name, ik, _ = UNDERLYINGS[sym]
    data = _get_json(f"{_BASE}/instrument/v1/open/fnOUnderlierSymbolsWithExpiry?name={name}")
    rows = ((data.get("data") or {}).get("symbolExpiryDataList")) or []
    want = None
    for row in rows:
        if (row.get("underlierIk") or "").upper() == ik.upper():
            want = row
            break
    if want is None and rows:
        want = rows[0]
    if not want:
        raise ValueError(f"Upstox returned no expiry list for {sym}")

    parsed = []
    for raw in want.get("expiries") or []:
        d = _parse_expiry(raw)
        if d:
            parsed.append((d.isoformat(), str(raw)))
    parsed.sort(key=lambda x: x[0])
    if not parsed:
        raise ValueError(f"Upstox returned no valid expiries for {sym}")

    _expiry_cache[sym] = (now, parsed)
    return parsed


def _pick_expiry(sym, expiry=None):
    options = _expiries(sym)
    if expiry:
        for iso, raw in options:
            if expiry in (iso, raw):
                return iso, raw
        # Never silently substitute a different expiry for one the caller asked
        # for; an unknown expiry is an error the caller can see and correct.
        d = _parse_expiry(expiry)
        wanted = d.isoformat() if d else str(expiry)
        raise ValueError(f"Expiry {wanted} is not listed for {sym} "
                         f"(available: {', '.join(iso for iso, _ in options[:6])})")
    now = M.now_ist()
    today = now.date().isoformat()
    after_close = (now.hour, now.minute) >= (15, 30)
    for iso, raw in options:
        # Once an expiry day's session is over, that contract is dead — roll on.
        if iso == today and after_close:
            continue
        if iso >= today:
            return iso, raw
    return options[-1]


def _spot_from_quote(ik):
    url = f"{_BASE}/market-data-api/v2/open/quote?i={urllib.parse.quote(ik)}&interval=1d"
    data = _get_json(url, timeout=10)
    tokens = (data.get("data") or {}).get("token_data") or {}
    for tok in tokens.values():
        ltp = tok.get("lastPrice")
        if ltp:
            return float(ltp), tok.get("closePrice")
    return 0.0, None


def _num(v, default=0.0):
    try:
        f = float(v)
        return f
    except (TypeError, ValueError):
        return default


def _opt_num(v):
    """Finite float or None. Missing/junk stays None (never becomes 0)."""
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _strike_num(v):
    f = _num(v)
    return int(f) if f == int(f) else round(f, 2)


def _max_pain(rows):
    """Classic max-pain strike for a set of OI rows, or None if there is no OI."""
    live = [r for r in rows if r["ce_oi"] > 0 or r["pe_oi"] > 0]
    if not live:
        return None
    pain = []
    for r in live:
        k = r["_strike"]
        total = (sum(x["ce_oi"] * max(0.0, k - x["_strike"]) for x in live)
                 + sum(x["pe_oi"] * max(0.0, x["_strike"] - k) for x in live))
        pain.append((total, k))
    return _strike_num(min(pain)[1])


def _fetch_upstox(sym="NIFTY", strikes_around=8, expiry=None):
    """Fetch a live option chain from Upstox (BSE indices + NSE fallback).

    Returns the shape the UI and options engine expect: sym, spot, pcr,
    total_ce_oi, total_pe_oi, resistance, support, atm, chain[] — plus
    expiry/updated/source metadata. On failure returns {"error": ...} only.
    """
    sym = (sym or "NIFTY").upper().strip()
    if sym not in UNDERLYINGS:
        return {"error": f"Unsupported index {sym}. Choose from {sorted(UNDERLYINGS)}"}

    name, ik, lot_size = UNDERLYINGS[sym]
    try:
        iso_expiry, raw_expiry = _pick_expiry(sym, expiry)
    except Exception as e:
        return {"error": f"Upstox expiry lookup failed for {sym}: {type(e).__name__}: {str(e)[:120]}"}

    key = (sym, iso_expiry)
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < _TTL:
            return hit[1]

    query = urllib.parse.urlencode({
        "assetKey": ik,
        "strategyChainType": "PC_CHAIN",
        "expiry": raw_expiry,
    })
    try:
        data = _get_json(f"{_BASE}/option-analytics-tool/open/v1/strategy-chains?{query}")
    except urllib.error.HTTPError as e:
        return {"error": f"Upstox option chain HTTP {e.code} for {sym} {raw_expiry}"}
    except Exception as e:
        return {"error": f"Upstox option chain failed for {sym}: {type(e).__name__}: {str(e)[:120]}"}

    body = data.get("data") or {}
    chain_data = body.get("strategyChainData") or {}
    strike_map = chain_data.get("strikeMap") or {}
    if not strike_map:
        return {"error": f"Upstox returned an empty chain for {sym} {raw_expiry}"}

    extended = body.get("optionChainExtendedData") or {}
    asset = extended.get("assetLtpc") or {}
    spot = Q.num(asset.get("ltp"))
    prev = Q.num(asset.get("cp"))
    spot_time = asset.get("ltt")
    spot_source = "chain_asset"
    if spot is None or spot <= 0:
        try:
            spot, prev = _spot_from_quote(ik)
            prev = Q.num(prev)
            spot_source = "quote_endpoint"
            spot_time = None
        except Exception:
            spot = 0.0
    if not spot or spot <= 0:
        return {"error": f"No live spot price available for {sym}"}

    rows = []
    for raw_strike, sides in strike_map.items():
        strike_f = Q.num(raw_strike)
        if strike_f is None or strike_f <= 0:
            continue
        sides = sides or {}
        ce = sides.get("callOptionData") or {}
        pe = sides.get("putOptionData") or {}
        ce_md = ce.get("marketData") or {}
        pe_md = pe.get("marketData") or {}
        ce_an = ce.get("analytics") or {}
        pe_an = pe.get("analytics") or {}
        ce_oi = int(max(0.0, _num(ce_md.get("oi"))))
        pe_oi = int(max(0.0, _num(pe_md.get("oi"))))
        ce_ltp_f = _opt_num(ce_md.get("ltp"))
        pe_ltp_f = _opt_num(pe_md.get("ltp"))
        ce_ltp = round(ce_ltp_f, 2) if ce_ltp_f is not None and ce_ltp_f > 0 else None
        pe_ltp = round(pe_ltp_f, 2) if pe_ltp_f is not None and pe_ltp_f > 0 else None
        ce_iv_raw = _opt_num(ce_an.get("iv"))
        pe_iv_raw = _opt_num(pe_an.get("iv"))
        # A zero/negative or absurd IV is not a valid volatility: expose None
        # plus the raw provider value and an explicit flag. Never invent a value.
        ce_iv = (round(ce_iv_raw, 2) if ce_iv_raw is not None
                 and IV_PLAUSIBLE[0] <= ce_iv_raw <= IV_PLAUSIBLE[1] and ce_iv_raw > 0 else None)
        pe_iv = (round(pe_iv_raw, 2) if pe_iv_raw is not None
                 and IV_PLAUSIBLE[0] <= pe_iv_raw <= IV_PLAUSIBLE[1] and pe_iv_raw > 0 else None)
        ce_intrinsic = round(max(0.0, spot - strike_f), 2)
        pe_intrinsic = round(max(0.0, strike_f - spot), 2)
        rows.append({
            "strike": _strike_num(strike_f),
            "_strike": strike_f,
            "ce_oi": ce_oi,
            "ce_chg_oi": ce_oi - int(max(0.0, _num(ce_md.get("prevOi")))),
            "ce_ltp": ce_ltp,
            "ce_ltp_raw": ce_md.get("ltp"),
            "ce_intrinsic": ce_intrinsic,
            "ce_below_intrinsic": bool(ce_ltp is not None
                                       and ce_ltp < ce_intrinsic - INTRINSIC_TOL),
            "ce_iv": ce_iv,
            "ce_iv_raw": ce_an.get("iv"),
            "ce_iv_invalid": bool(ce_iv_raw is None or ce_iv is None),
            "ce_volume": int(max(0.0, _num(ce_md.get("volume")))),
            "pe_ltp": pe_ltp,
            "pe_ltp_raw": pe_md.get("ltp"),
            "pe_intrinsic": pe_intrinsic,
            "pe_below_intrinsic": bool(pe_ltp is not None
                                       and pe_ltp < pe_intrinsic - INTRINSIC_TOL),
            "pe_iv": pe_iv,
            "pe_iv_raw": pe_an.get("iv"),
            "pe_iv_invalid": bool(pe_iv_raw is None or pe_iv is None),
            "pe_chg_oi": pe_oi - int(max(0.0, _num(pe_md.get("prevOi")))),
            "pe_oi": pe_oi,
            "pe_volume": int(max(0.0, _num(pe_md.get("volume")))),
        })
    rows.sort(key=lambda r: r["_strike"])
    if not rows:
        return {"error": f"Upstox returned no usable strikes for {sym}"}

    row_ce = sum(r["ce_oi"] for r in rows)
    row_pe = sum(r["pe_oi"] for r in rows)
    ext_ce = _opt_num(extended.get("totalCallOi"))
    ext_pe = _opt_num(extended.get("totalPutOi"))
    if ext_ce is not None and ext_pe is not None and (ext_ce > 0 or ext_pe > 0):
        total_ce_oi, total_pe_oi = int(ext_ce), int(ext_pe)
        totals_basis = "provider_full_chain"
    else:
        total_ce_oi, total_pe_oi = row_ce, row_pe
        totals_basis = "sum_of_strike_map_rows"
    # No call OI means PCR is undefined — never render 0.0 as a bearish reading.
    pcr = round(total_pe_oi / total_ce_oi, 2) if total_ce_oi > 0 else None

    # Support/resistance from real OI, constrained to the correct side of spot
    # so a deep-ITM OI pile cannot masquerade as support above or resistance below.
    live_rows = [r for r in rows if r["ce_oi"] > 0 or r["pe_oi"] > 0]
    support = resistance = None
    if live_rows:
        below = [r for r in live_rows if r["_strike"] <= spot] or live_rows
        above = [r for r in live_rows if r["_strike"] >= spot] or live_rows
        support_row = max(below, key=lambda r: r["pe_oi"])
        resist_row = max(above, key=lambda r: r["ce_oi"])
        support = support_row["strike"] if support_row["pe_oi"] > 0 else None
        resistance = resist_row["strike"] if resist_row["ce_oi"] > 0 else None

    # Max pain on the full provider strike map (the posted metric), plus the
    # same calculation restricted to the returned ±N window so the UI can show
    # both and never mix scopes silently.
    max_pain = _max_pain(rows)

    atm_row = min(rows, key=lambda r: abs(r["_strike"] - spot))
    atm_idx = rows.index(atm_row)
    lo = max(0, atm_idx - int(strikes_around))
    hi = min(len(rows), atm_idx + int(strikes_around) + 1)
    win_rows = rows[lo:hi]
    ret_ce = sum(r["ce_oi"] for r in win_rows)
    ret_pe = sum(r["pe_oi"] for r in win_rows)
    pcr_returned = round(ret_pe / ret_ce, 2) if ret_ce > 0 else None
    max_pain_returned = _max_pain(win_rows)

    updated = chain_data.get("lastUpdated") or asset.get("ltt")
    updated_iso = None
    try:
        updated_iso = datetime.fromtimestamp(float(updated) / 1000.0, M.IST).isoformat()
    except Exception:
        pass
    fetch_ts = time.time()
    session = M.market_status()
    snap_cls = Q.classify(updated, fetch_ts, session, "session_snapshot", "upstox")
    spot_cls = Q.classify(spot_time, fetch_ts, session,
                          "official_close" if session == "closed" else "last_trade",
                          "upstox")

    chain = []
    for r in win_rows:
        row = {k: v for k, v in r.items() if not k.startswith("_")}
        # The provider gives no per-contract timestamp; every row belongs to
        # the chain snapshot above. Mark that explicitly rather than inventing.
        row["source_time"] = None
        row["time_basis"] = "chain_snapshot"
        chain.append(row)

    vix_raw = _opt_num((extended.get("indiaVixLtpc") or {}).get("ltp"))
    below_intrinsic = sum(1 for r in rows if r["ce_below_intrinsic"] or r["pe_below_intrinsic"])
    invalid_iv = sum(1 for r in rows if r["ce_iv_invalid"] or r["pe_iv_invalid"])
    result = {
        "sym": sym,
        "spot": round(spot, 2),
        "prev_close": round(prev, 2) if prev is not None else None,
        "change": Q.round_to(spot - prev, 2) if prev is not None else None,
        "pct": Q.round_to(Q.pct_change(spot, prev), 4) if prev is not None else None,
        "spot_source": spot_source,
        "spot_time": Q.iso_utc(spot_time),
        "spot_time_ist": Q.iso_ist(spot_time),
        "spot_time_quality": "provider" if Q.parse_ts(spot_time) is not None else "unavailable",
        "spot_age_sec": spot_cls["age_sec"],
        "spot_status": spot_cls["status"],
        "spot_freshness_basis": spot_cls["freshness_basis"],
        "pcr": pcr,
        "pcr_scope": totals_basis,
        "pcr_returned": pcr_returned,
        "pcr_returned_scope": "returned_strikes_only",
        "total_ce_oi": total_ce_oi,
        "total_pe_oi": total_pe_oi,
        "resistance": resistance,
        "support": support,
        "levels_scope": "strike_map_side_constrained",
        "max_pain": max_pain,
        "max_pain_scope": "provider_strike_map",
        "max_pain_returned": max_pain_returned,
        "max_pain_returned_scope": "returned_strikes_only",
        "max_pain_note": ("max_pain uses every strike in the provider strikeMap; "
                          "max_pain_returned uses only the displayed window. They "
                          "can differ — check the scope before acting."),
        "atm": atm_row["strike"],
        "expiry": raw_expiry,
        "expiry_iso": iso_expiry,
        "expiry_valid": _parse_expiry(raw_expiry) is not None,
        "lot_size": lot_size,
        "lot_size_valid": isinstance(lot_size, int) and lot_size > 0,
        "lot_size_source": "static_config",
        "india_vix": vix_raw if vix_raw is not None and vix_raw > 0 else None,
        "updated": updated_iso,
        "snapshot_time": updated_iso,
        "snapshot_time_ist": Q.iso_ist(updated),
        "snapshot_time_utc": Q.iso_utc(updated),
        "snapshot_age_sec": snap_cls["age_sec"],
        "snapshot_status": snap_cls["status"],
        "snapshot_freshness_basis": snap_cls["freshness_basis"],
        "fetched_at": Q.iso_utc(fetch_ts),
        "source": "upstox",
        "source_time_quality": "provider" if Q.parse_ts(updated) is not None else "unavailable",
        "row_time_basis": "chain_snapshot",
        "strike_rows_total": len(rows),
        "window": {"lo": chain[0]["strike"], "hi": chain[-1]["strike"], "n": len(chain)},
        "flags": {
            "below_intrinsic_rows": below_intrinsic,
            "invalid_or_missing_iv_rows": invalid_iv,
            "ohlc_not_supplied": True,
        },
        "chain": chain,
    }
    with _lock:
        _cache[key] = (time.time(), result)
    return result


def _parse_nse_expiry(s):
    try:
        return datetime.strptime(str(s).strip(), "%d-%b-%Y").date()
    except Exception:
        return None


def _parse_nse_ts(s):
    """NSE's '18-Dec-2026 15:45:00' footer timestamp is IST."""
    try:
        dt = datetime.strptime(str(s).strip(), "%d-%b-%Y %H:%M:%S")
        return dt.replace(tzinfo=M.IST).timestamp()
    except Exception:
        return None


def _nse_expiries(sym):
    """NSE expiry list for an index as [(iso, dd-mm-yyyy, nse_raw)], nearest first."""
    now = time.time()
    hit = _nse_expiry_cache.get(sym)
    if hit and now - hit[0] < _EXPIRY_TTL:
        return hit[1]
    data = _get_nse_json(
        f"{_NSE_BASE}/api/option-chain-contract-info?symbol={urllib.parse.quote(sym)}")
    parsed, seen = [], set()
    for raw in data.get("expiryDates") or []:
        d = _parse_nse_expiry(raw)
        if d and d.isoformat() not in seen:
            seen.add(d.isoformat())
            parsed.append((d.isoformat(), d.strftime("%d-%m-%Y"), str(raw)))
    parsed.sort(key=lambda x: x[0])
    if not parsed:
        raise ValueError(f"NSE returned no valid expiries for {sym}")
    _nse_expiry_cache[sym] = (now, parsed)
    return parsed


def _pick_nse_expiry(sym, expiry=None):
    options = _nse_expiries(sym)
    if expiry:
        needle = str(expiry).strip()
        for iso, display, raw in options:
            if needle in (iso, display, raw) or needle.lower() == raw.lower():
                return iso, display, raw
        d = _parse_expiry(expiry) or _parse_nse_expiry(expiry)
        wanted = d.isoformat() if d else needle
        raise ValueError(f"Expiry {wanted} is not listed for {sym} "
                         f"(available: {', '.join(iso for iso, _, _ in options[:6])})")
    now = M.now_ist()
    today = now.date().isoformat()
    after_close = (now.hour, now.minute) >= (15, 30)
    for iso, display, raw in options:
        if iso == today and after_close:
            continue
        if iso >= today:
            return iso, display, raw
    return options[-1]


def _fetch_nse(sym, strikes_around=8, expiry=None):
    """NSE official option-chain-v3 chain for one NSE index."""
    try:
        iso_expiry, raw_expiry, nse_expiry = _pick_nse_expiry(sym, expiry)
    except Exception as e:
        return {"error": f"NSE expiry lookup failed for {sym}: {type(e).__name__}: {str(e)[:120]}"}

    key = (sym, iso_expiry)
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < _TTL:
            return hit[1]

    name, ik, lot_size = UNDERLYINGS[sym]
    query = urllib.parse.urlencode({"type": "Indices", "symbol": sym, "expiry": nse_expiry})
    try:
        data = _get_nse_json(f"{_NSE_BASE}/api/option-chain-v3?{query}")
    except urllib.error.HTTPError as e:
        return {"error": f"NSE option chain HTTP {e.code} for {sym} {raw_expiry}"}
    except Exception as e:
        return {"error": f"NSE option chain failed for {sym}: {type(e).__name__}: {str(e)[:120]}"}

    records = data.get("records") or {}
    raw_rows = records.get("data") or []
    if not raw_rows:
        return {"error": f"NSE returned an empty chain for {sym} {raw_expiry}"}

    snap_ts = _parse_nse_ts(records.get("timestamp"))
    quote_row = None
    try:
        quote_row = NSE.quote(sym)
    except Exception:
        quote_row = None
    spot = Q.num(records.get("underlyingValue"))
    if spot is None or spot <= 0:
        spot = Q.num((quote_row or {}).get("last"))
    if spot is None or spot <= 0:
        return {"error": f"No live spot price available for {sym}"}
    prev = Q.num((quote_row or {}).get("prev"))

    rows = []
    for r in raw_rows:
        if not isinstance(r, dict):
            continue
        strike_f = Q.num(r.get("strikePrice"))
        if strike_f is None or strike_f <= 0:
            continue
        ce = r.get("CE") or {}
        pe = r.get("PE") or {}
        ce_oi = int(max(0.0, _num(ce.get("openInterest"))))
        pe_oi = int(max(0.0, _num(pe.get("openInterest"))))
        ce_ltp_f = _opt_num(ce.get("lastPrice"))
        pe_ltp_f = _opt_num(pe.get("lastPrice"))
        ce_ltp = round(ce_ltp_f, 2) if ce_ltp_f is not None and ce_ltp_f > 0 else None
        pe_ltp = round(pe_ltp_f, 2) if pe_ltp_f is not None and pe_ltp_f > 0 else None
        ce_iv_raw = _opt_num(ce.get("impliedVolatility"))
        pe_iv_raw = _opt_num(pe.get("impliedVolatility"))
        ce_iv = (round(ce_iv_raw, 2) if ce_iv_raw is not None
                 and IV_PLAUSIBLE[0] <= ce_iv_raw <= IV_PLAUSIBLE[1] and ce_iv_raw > 0 else None)
        pe_iv = (round(pe_iv_raw, 2) if pe_iv_raw is not None
                 and IV_PLAUSIBLE[0] <= pe_iv_raw <= IV_PLAUSIBLE[1] and pe_iv_raw > 0 else None)
        ce_intrinsic = round(max(0.0, spot - strike_f), 2)
        pe_intrinsic = round(max(0.0, strike_f - spot), 2)
        rows.append({
            "strike": _strike_num(strike_f),
            "_strike": strike_f,
            "ce_oi": ce_oi,
            "ce_chg_oi": int(round(_num(ce.get("changeinOpenInterest")))),
            "ce_ltp": ce_ltp,
            "ce_ltp_raw": ce.get("lastPrice"),
            "ce_intrinsic": ce_intrinsic,
            "ce_below_intrinsic": bool(ce_ltp is not None
                                       and ce_ltp < ce_intrinsic - INTRINSIC_TOL),
            "ce_iv": ce_iv,
            "ce_iv_raw": ce.get("impliedVolatility"),
            "ce_iv_invalid": bool(ce_iv_raw is None or ce_iv is None),
            "ce_volume": int(max(0.0, _num(ce.get("totalTradedVolume")))),
            "pe_ltp": pe_ltp,
            "pe_ltp_raw": pe.get("lastPrice"),
            "pe_intrinsic": pe_intrinsic,
            "pe_below_intrinsic": bool(pe_ltp is not None
                                       and pe_ltp < pe_intrinsic - INTRINSIC_TOL),
            "pe_iv": pe_iv,
            "pe_iv_raw": pe.get("impliedVolatility"),
            "pe_iv_invalid": bool(pe_iv_raw is None or pe_iv is None),
            "pe_chg_oi": int(round(_num(pe.get("changeinOpenInterest")))),
            "pe_oi": pe_oi,
            "pe_volume": int(max(0.0, _num(pe.get("totalTradedVolume")))),
        })
    rows.sort(key=lambda r: r["_strike"])
    if not rows:
        return {"error": f"NSE returned no usable strikes for {sym}"}

    filtered = data.get("filtered") or {}
    ext_ce = _opt_num((filtered.get("CE") or {}).get("totOI"))
    ext_pe = _opt_num((filtered.get("PE") or {}).get("totOI"))
    if ext_ce is not None and ext_pe is not None and (ext_ce > 0 or ext_pe > 0):
        total_ce_oi, total_pe_oi = int(ext_ce), int(ext_pe)
        totals_basis = "provider_full_chain"
    else:
        total_ce_oi = sum(r["ce_oi"] for r in rows)
        total_pe_oi = sum(r["pe_oi"] for r in rows)
        totals_basis = "sum_of_strike_map_rows"
    pcr = round(total_pe_oi / total_ce_oi, 2) if total_ce_oi > 0 else None

    live_rows = [r for r in rows if r["ce_oi"] > 0 or r["pe_oi"] > 0]
    support = resistance = None
    if live_rows:
        below = [r for r in live_rows if r["_strike"] <= spot] or live_rows
        above = [r for r in live_rows if r["_strike"] >= spot] or live_rows
        support_row = max(below, key=lambda r: r["pe_oi"])
        resist_row = max(above, key=lambda r: r["ce_oi"])
        support = support_row["strike"] if support_row["pe_oi"] > 0 else None
        resistance = resist_row["strike"] if resist_row["ce_oi"] > 0 else None

    max_pain = _max_pain(rows)
    atm_row = min(rows, key=lambda r: abs(r["_strike"] - spot))
    atm_idx = rows.index(atm_row)
    lo = max(0, atm_idx - int(strikes_around))
    hi = min(len(rows), atm_idx + int(strikes_around) + 1)
    win_rows = rows[lo:hi]
    ret_ce = sum(r["ce_oi"] for r in win_rows)
    ret_pe = sum(r["pe_oi"] for r in win_rows)
    pcr_returned = round(ret_pe / ret_ce, 2) if ret_ce > 0 else None
    max_pain_returned = _max_pain(win_rows)

    fetch_ts = time.time()
    session = M.market_status()
    snap_cls = Q.classify(snap_ts, fetch_ts, session, "session_snapshot", "nse")
    spot_cls = Q.classify(snap_ts, fetch_ts, session, "session_snapshot", "nse")

    chain = []
    for r in win_rows:
        row = {k: v for k, v in r.items() if not k.startswith("_")}
        row["source_time"] = None
        row["time_basis"] = "chain_snapshot"
        chain.append(row)

    try:
        vix_raw = NSE.india_vix()
    except Exception:
        vix_raw = None
    below_intrinsic = sum(1 for r in rows if r["ce_below_intrinsic"] or r["pe_below_intrinsic"])
    invalid_iv = sum(1 for r in rows if r["ce_iv_invalid"] or r["pe_iv_invalid"])
    result = {
        "sym": sym,
        "spot": round(spot, 2),
        "prev_close": round(prev, 2) if prev is not None else None,
        "change": Q.round_to(spot - prev, 2) if prev is not None else None,
        "pct": Q.round_to(Q.pct_change(spot, prev), 4) if prev is not None else None,
        "spot_source": "nse_option_chain",
        "spot_time": Q.iso_utc(snap_ts),
        "spot_time_ist": Q.iso_ist(snap_ts),
        "spot_time_quality": "provider" if snap_ts is not None else "unavailable",
        "spot_age_sec": spot_cls["age_sec"],
        "spot_status": spot_cls["status"],
        "spot_freshness_basis": spot_cls["freshness_basis"],
        "pcr": pcr,
        "pcr_scope": totals_basis,
        "pcr_returned": pcr_returned,
        "pcr_returned_scope": "returned_strikes_only",
        "total_ce_oi": total_ce_oi,
        "total_pe_oi": total_pe_oi,
        "resistance": resistance,
        "support": support,
        "levels_scope": "strike_map_side_constrained",
        "max_pain": max_pain,
        "max_pain_scope": "provider_strike_map",
        "max_pain_returned": max_pain_returned,
        "max_pain_returned_scope": "returned_strikes_only",
        "max_pain_note": ("max_pain uses every strike in the provider chain; "
                          "max_pain_returned uses only the displayed window. They "
                          "can differ — check the scope before acting."),
        "atm": atm_row["strike"],
        "expiry": raw_expiry,
        "expiry_iso": iso_expiry,
        "expiry_valid": True,
        "lot_size": lot_size,
        "lot_size_valid": isinstance(lot_size, int) and lot_size > 0,
        "lot_size_source": "static_config",
        "india_vix": vix_raw if vix_raw is not None and vix_raw > 0 else None,
        "updated": Q.iso_utc(snap_ts),
        "snapshot_time": Q.iso_utc(snap_ts),
        "snapshot_time_ist": Q.iso_ist(snap_ts),
        "snapshot_time_utc": Q.iso_utc(snap_ts),
        "snapshot_age_sec": snap_cls["age_sec"],
        "snapshot_status": snap_cls["status"],
        "snapshot_freshness_basis": snap_cls["freshness_basis"],
        "fetched_at": Q.iso_utc(fetch_ts),
        "source": "nse",
        "source_time_quality": "provider" if snap_ts is not None else "unavailable",
        "row_time_basis": "chain_snapshot",
        "strike_rows_total": len(rows),
        "window": {"lo": chain[0]["strike"], "hi": chain[-1]["strike"], "n": len(chain)},
        "flags": {
            "below_intrinsic_rows": below_intrinsic,
            "invalid_or_missing_iv_rows": invalid_iv,
            "ohlc_not_supplied": True,
        },
        "chain": chain,
    }
    with _lock:
        _cache[key] = (time.time(), result)
    return result


def fetch(sym="NIFTY", strikes_around=8, expiry=None):
    """Fetch a live option chain: NSE first for NSE indices, Upstox fallback/ BSE."""
    sym = (sym or "NIFTY").upper().strip()
    if sym not in UNDERLYINGS:
        return {"error": f"Unsupported index {sym}. Choose from {sorted(UNDERLYINGS)}"}
    nse_err = None
    if sym in NSE_INDICES:
        try:
            res = _fetch_nse(sym, strikes_around, expiry)
        except Exception as e:
            res = {"error": f"NSE option chain failed for {sym}: {type(e).__name__}: {str(e)[:120]}"}
        if "error" not in res:
            return res
        nse_err = res.get("error")
    res = _fetch_upstox(sym, strikes_around, expiry)
    if "error" in res and nse_err:
        res = {**res, "error": f"{nse_err}; Upstox fallback: {res['error']}"}
    return res


def cached_snapshot(sym="NIFTY"):
    """Metadata for the most recent cached chain, without a provider call.

    Health needs to describe the snapshot the pages are actually serving. The
    cached result stores ages at fetch time, so recompute the status and age
    from the provider snapshot instant against the current clock.
    """
    sym = (sym or "NIFTY").upper()
    now = time.time()
    with _lock:
        entries = [(ts, res) for (s, _exp), (ts, res) in _cache.items() if s == sym]
    if not entries:
        return None
    _ts, res = max(entries, key=lambda x: x[0])
    cls = Q.classify(res.get("snapshot_time_utc"), res.get("fetched_at"),
                     M.market_status(), "session_snapshot", "upstox", now=now)
    return {
        "snapshot_time": res.get("snapshot_time_utc"),
        "snapshot_time_ist": res.get("snapshot_time_ist"),
        "snapshot_status": cls["status"],
        "snapshot_age_sec": cls["age_sec"],
        "snapshot_freshness_basis": cls["freshness_basis"],
        "spot_status": res.get("spot_status"),
        "source": res.get("source"),
        "expiry": res.get("expiry"),
        "fetched_at": res.get("fetched_at"),
        "spot": res.get("spot"),
        "prev_close": res.get("prev_close"),
        "spot_source": res.get("spot_source"),
        "spot_time": res.get("spot_time"),
        "pcr": res.get("pcr"),
        "pcr_scope": res.get("pcr_scope"),
        "max_pain": res.get("max_pain"),
        "max_pain_scope": res.get("max_pain_scope"),
        "window": res.get("window"),
        "strike_rows_total": res.get("strike_rows_total"),
        "flags": res.get("flags"),
    }


def expiries(sym="NIFTY"):
    """Upcoming expiries for the UI, with fetch provenance.

    Expiries are calendar metadata, not a live quote: the timestamp says when
    the list was fetched from the provider, and freshness is never implied.
    """
    sym = (sym or "NIFTY").upper().strip()
    if sym not in UNDERLYINGS:
        return {"error": f"Unsupported index {sym}"}
    if sym in NSE_INDICES:
        try:
            rows = _nse_expiries(sym)
            with _lock:
                hit = _nse_expiry_cache.get(sym)
            fetched = hit[0] if hit else None
            age = max(0, int(time.time() - fetched)) if fetched else None
            return {
                "sym": sym,
                "expiries": [display for _, display, _ in rows],
                "expiries_iso": [iso for iso, _, _ in rows],
                "source": "nse",
                "source_url": f"{_NSE_BASE}/api/option-chain-contract-info?symbol={sym}",
                "scope": f"{sym} index option expiries only",
                "fetched_at": Q.iso_utc(fetched) if fetched else None,
                "fetched_at_ist": Q.iso_ist(fetched) if fetched else None,
                "cache_age_sec": age,
                "cache_ttl_sec": int(_EXPIRY_TTL),
                "freshness_basis": "fetch_time_only",
                "is_live": False,
                "value_kind": "provider_calendar_list",
                "note": ("NSE expiry calendar, fetched only when explicitly requested. "
                         "This is not a live quote and no expiry is predicted."),
            }
        except Exception:
            pass
    try:
        rows = _expiries(sym)
        with _lock:
            hit = _expiry_cache.get(sym)
        fetched = hit[0] if hit else None
        age = max(0, int(time.time() - fetched)) if fetched else None
        return {
            "sym": sym,
            "expiries": [r for _, r in rows],
            "expiries_iso": [iso for iso, _ in rows],
            "source": "upstox",
            "source_url": f"{_BASE}/instrument/v1/open/fnOUnderlierSymbolsWithExpiry",
            "scope": f"{sym} index option expiries only",
            "fetched_at": Q.iso_utc(fetched) if fetched else None,
            "fetched_at_ist": Q.iso_ist(fetched) if fetched else None,
            "cache_age_sec": age,
            "cache_ttl_sec": int(_EXPIRY_TTL),
            "freshness_basis": "fetch_time_only",
            "is_live": False,
            "value_kind": "provider_calendar_list",
            "note": ("Provider expiry calendar, fetched only when explicitly requested. "
                     "This is not a live quote and no expiry is predicted."),
        }
    except Exception as e:
        return {"error": f"Upstox expiry lookup failed: {type(e).__name__}: {str(e)[:120]}",
                "sym": sym, "source": "upstox", "is_live": False}
