"""Live index option chain (NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX, BANKEX).

Source: Upstox public option-analytics endpoints. NSE's own API blocks this
machine (403/404), so Upstox is the primary source; it serves both NSE and BSE
index chains over plain JSON and needs no auth.
"""

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime

from sx import market as M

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

_BASE = "https://service.upstox.com"
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://upstox.com/",
    "Origin": "https://upstox.com",
}
_TTL = 12.0          # chain cache: keeps the UI snappy without going stale
_EXPIRY_TTL = 3600.0
_lock = threading.Lock()
_cache = {}
_expiry_cache = {}


def _get_json(url, timeout=15):
    last = None
    for attempt in range(3):
        headers = dict(_HEADERS)
        headers["x-request-id"] = "WUPW-" + str(uuid.uuid4())
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:  # transient upstream hiccups are common
            last = e
            if attempt < 2:
                time.sleep(0.4 * (attempt + 1))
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
        d = _parse_expiry(expiry)
        if d:
            return d.isoformat(), d.strftime("%d-%m-%Y")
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


def _strike_num(v):
    f = _num(v)
    return int(f) if f == int(f) else round(f, 2)


def fetch(sym="NIFTY", strikes_around=8, expiry=None):
    """Fetch a live option chain.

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
    spot = _num(asset.get("ltp"))
    prev = asset.get("cp")
    if spot <= 0:
        try:
            spot, prev = _spot_from_quote(ik)
        except Exception:
            spot = 0.0
    if spot <= 0:
        return {"error": f"No live spot price available for {sym}"}

    rows = []
    for raw_strike, sides in strike_map.items():
        strike_f = _num(raw_strike)
        if strike_f <= 0:
            continue
        ce = (sides.get("callOptionData") or {})
        pe = (sides.get("putOptionData") or {})
        ce_md = ce.get("marketData") or {}
        pe_md = pe.get("marketData") or {}
        ce_an = ce.get("analytics") or {}
        pe_an = pe.get("analytics") or {}
        ce_oi = int(_num(ce_md.get("oi")))
        pe_oi = int(_num(pe_md.get("oi")))
        rows.append({
            "strike": _strike_num(strike_f),
            "_strike": strike_f,
            "ce_oi": ce_oi,
            "ce_chg_oi": ce_oi - int(_num(ce_md.get("prevOi"))),
            "ce_ltp": round(_num(ce_md.get("ltp")), 2),
            "ce_iv": round(_num(ce_an.get("iv")), 2),
            "ce_volume": int(_num(ce_md.get("volume"))),
            "pe_ltp": round(_num(pe_md.get("ltp")), 2),
            "pe_iv": round(_num(pe_an.get("iv")), 2),
            "pe_chg_oi": pe_oi - int(_num(pe_md.get("prevOi"))),
            "pe_oi": pe_oi,
            "pe_volume": int(_num(pe_md.get("volume"))),
        })
    rows.sort(key=lambda r: r["_strike"])
    if not rows:
        return {"error": f"Upstox returned no usable strikes for {sym}"}

    total_ce_oi = int(_num(extended.get("totalCallOi"))) or sum(r["ce_oi"] for r in rows)
    total_pe_oi = int(_num(extended.get("totalPutOi"))) or sum(r["pe_oi"] for r in rows)
    pcr = round(total_pe_oi / total_ce_oi, 2) if total_ce_oi > 0 else 0.0

    # Support/resistance from real OI, constrained to the correct side of spot
    # so a deep-ITM OI pile cannot masquerade as support above or resistance below.
    live_rows = [r for r in rows if r["ce_oi"] > 0 or r["pe_oi"] > 0]
    oi_rows = live_rows or rows
    below = [r for r in oi_rows if r["_strike"] <= spot] or oi_rows
    above = [r for r in oi_rows if r["_strike"] >= spot] or oi_rows
    support_row = max(below, key=lambda r: r["pe_oi"])
    resist_row = max(above, key=lambda r: r["ce_oi"])

    # Max pain: the strike where option writers lose the least.
    pain = []
    for r in oi_rows:
        k = r["_strike"]
        pain.append((sum(x["ce_oi"] * max(0.0, k - x["_strike"]) for x in oi_rows)
                     + sum(x["pe_oi"] * max(0.0, x["_strike"] - k) for x in oi_rows), k))
    max_pain = _strike_num(min(pain)[1]) if pain else None

    atm_row = min(rows, key=lambda r: abs(r["_strike"] - spot))
    atm_idx = rows.index(atm_row)
    lo = max(0, atm_idx - int(strikes_around))
    hi = min(len(rows), atm_idx + int(strikes_around) + 1)
    chain = []
    for r in rows[lo:hi]:
        row = {k: v for k, v in r.items() if not k.startswith("_")}
        chain.append(row)

    updated = chain_data.get("lastUpdated") or asset.get("ltt")
    try:
        updated_iso = datetime.fromtimestamp(float(updated) / 1000.0, M.IST).isoformat()
    except Exception:
        updated_iso = None

    result = {
        "sym": sym,
        "spot": round(spot, 2),
        "prev_close": round(_num(prev), 2) if prev is not None else None,
        "change": round(spot - _num(prev), 2) if prev is not None else None,
        "pcr": pcr,
        "total_ce_oi": total_ce_oi,
        "total_pe_oi": total_pe_oi,
        "resistance": resist_row["strike"],
        "support": support_row["strike"],
        "max_pain": max_pain,
        "atm": atm_row["strike"],
        "expiry": raw_expiry,
        "expiry_iso": iso_expiry,
        "lot_size": lot_size,
        "india_vix": _num((extended.get("indiaVixLtpc") or {}).get("ltp")) or None,
        "updated": updated_iso,
        "source": "upstox",
        "chain": chain,
    }
    with _lock:
        _cache[key] = (time.time(), result)
    return result


def expiries(sym="NIFTY"):
    """Public helper: upcoming expiries for the UI."""
    sym = (sym or "NIFTY").upper().strip()
    if sym not in UNDERLYINGS:
        return {"error": f"Unsupported index {sym}"}
    try:
        rows = _expiries(sym)
        return {"sym": sym, "expiries": [r for _, r in rows]}
    except Exception as e:
        return {"error": f"Upstox expiry lookup failed: {type(e).__name__}: {str(e)[:120]}"}
