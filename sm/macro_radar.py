"""Macro & Results Event Radar + India VIX IV-Rank / Volatility Regime Meter.

1. India VIX IV Rank & IV Percentile:
   Computed from 1-year daily ^INDIAVIX closes (Yahoo Finance) anchored to the
   live NSE allIndices INDIA VIX print when available. Honest 'unavailable'
   fallback if neither source is reachable — never fabricated.
2. Corporate Results & Macro Event Radar:
   Fetches NSE's public upcoming corporate event calendar
   (https://www.nseindia.com/api/event-calendar) filtered to F&O / Nifty 500
   names for upcoming financial results, dividends, splits, and board meetings.
   Central-bank schedules (RBI MPC, US FOMC) link directly to official portals
   rather than inventing unverified future dates.
"""

import json
import threading
import time
from datetime import datetime
from pathlib import Path

from sx import market as M
from . import feed as F
from . import nse as NSE
from . import quote_contract as Q

ROOT = Path(__file__).resolve().parent.parent
CACHE_FILE = ROOT / "data" / "macro_radar_cache.json"
NSE_EVENTS_URL = "https://www.nseindia.com/api/event-calendar"
NSE_EVENTS_REFERER = "https://www.nseindia.com/companies-listing/corporate-filings-event-calendar"

_LOCK = threading.Lock()
_MEM = {"vix_ts": 0.0, "vix": None, "ev_ts": 0.0, "events": None}
_VIX_TTL = 900.0     # 15 min for 1y history
_EVENTS_TTL = 3600.0  # 60 min for corporate event calendar

MACRO_PORTALS = [
    {
        "institution": "RBI Monetary Policy Committee (MPC)",
        "category": "Central Bank",
        "impact": "High — NIFTY, BANKNIFTY, INR, 10Y G-Sec",
        "url": "https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx",
    },
    {
        "institution": "US Federal Reserve (FOMC)",
        "category": "Central Bank",
        "impact": "High — Global yields, IT, USD/INR, FII flows",
        "url": "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
    },
    {
        "institution": "MoSPI India CPI & IIP Releases",
        "category": "Inflation / Macro",
        "impact": "Medium-High — Rate expectations & Banking",
        "url": "https://www.mospi.gov.in/",
    },
    {
        "institution": "NSE Corporate Event Calendar",
        "category": "Earnings / Board Meetings",
        "impact": "Stock-specific IV crush & gap risk",
        "url": "https://www.nseindia.com/companies-listing/corporate-filings-event-calendar",
    },
]


def compute_vix_regime(current: float | None, closes: list[float]) -> dict:
    """Pure: compute 1-year IV Rank, IV Percentile, and Option Buyer/Seller regime."""
    valid = [float(x) for x in (closes or []) if x is not None and float(x) > 0]
    cur = float(current) if (current is not None and float(current) > 0) else (valid[-1] if valid else None)
    if cur is None:
        return {
            "status": "unavailable",
            "current": None,
            "high_52w": None,
            "low_52w": None,
            "iv_rank": None,
            "iv_percentile": None,
            "regime": "UNAVAILABLE",
            "regime_label": "Volatility data unavailable",
            "strategy_bias": "Wait for live India VIX before sizing option spreads.",
            "sample_days": 0,
        }

    hi = max(valid + [cur]) if valid else cur
    lo = min(valid + [cur]) if valid else cur
    iv_rank = round((cur - lo) / (hi - lo) * 100.0, 1) if (hi > lo) else 50.0
    iv_pct = round(sum(1 for x in valid if x <= cur) / len(valid) * 100.0, 1) if valid else None

    if cur < 13.0 or iv_rank < 25.0:
        regime = "LOW_VOL"
        label = "Low Volatility · Option Buyer Regime"
        bias = "Options are relatively cheap vs 1-year range. Debit spreads, calendars, and directional setups are favoured over naked short premium."
    elif cur > 18.0 or iv_rank > 60.0:
        regime = "HIGH_VOL"
        label = "Elevated Volatility · Option Seller Regime"
        bias = "Implied volatility is rich vs 1-year range. Defined-risk credit spreads and iron condors benefit from theta and IV mean-reversion."
    else:
        regime = "BALANCED"
        label = "Normal Volatility · Balanced Regime"
        bias = "VIX sits in the middle of its 1-year range. Match structure (debit or credit vertical spreads) to trend and PCR alignment."

    return {
        "status": "fresh" if valid else "partial",
        "current": round(cur, 2),
        "high_52w": round(hi, 2),
        "low_52w": round(lo, 2),
        "iv_rank": iv_rank,
        "iv_percentile": iv_pct,
        "regime": regime,
        "regime_label": label,
        "strategy_bias": bias,
        "sample_days": len(valid),
    }


def _parse_event_date(s: str) -> str | None:
    s = str(s or "").strip()
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def parse_nse_events(raw_events, today_iso: str, fno_syms: set[str] | None = None) -> list[dict]:
    """Pure: filter and normalize NSE corporate event-calendar rows."""
    if not isinstance(raw_events, list):
        return []
    out = []
    for r in raw_events:
        if not isinstance(r, dict):
            continue
        sym = str(r.get("symbol") or "").strip().upper()
        if not sym:
            continue
        if fno_syms and sym not in fno_syms:
            continue
        ev_iso = _parse_event_date(r.get("date"))
        if not ev_iso or ev_iso < today_iso:
            continue
        purpose = str(r.get("purpose") or "").strip()
        desc = str(r.get("bm_desc") or "").strip()
        pl = (purpose + " " + desc).lower()
        if "result" in pl or "financial" in pl:
            cat = "Results"
        elif "dividend" in pl:
            cat = "Dividend"
        elif "bonus" in pl or "split" in pl:
            cat = "Corporate Action"
        else:
            cat = "Board Meeting"
        out.append({
            "date": ev_iso,
            "display_date": str(r.get("date") or ev_iso),
            "sym": sym,
            "company": str(r.get("company") or sym).strip(),
            "purpose": purpose or cat,
            "category": cat,
            "details": desc[:180],
            "source": "nse_event_calendar",
        })
    out.sort(key=lambda x: (x["date"], 0 if x["category"] == "Results" else 1, x["sym"]))
    return out[:60]


def _load_cache() -> dict:
    try:
        if CACHE_FILE.exists():
            return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def _save_cache(data: dict):
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(CACHE_FILE)
    except Exception:
        pass


def _fetch_vix(force: bool = False) -> dict:
    now = time.time()
    with _LOCK:
        if not force and _MEM["vix"] is not None and (now - _MEM["vix_ts"]) < _VIX_TTL:
            vix_obj = dict(_MEM["vix"])
            # Always overlay live NSE India VIX print if reachable
            live_vix = NSE.india_vix()
            if live_vix and vix_obj.get("_closes"):
                rebuilt = compute_vix_regime(live_vix, vix_obj["_closes"])
                rebuilt["source"] = "nse_vix+yahoo_1y"
                rebuilt["_closes"] = vix_obj["_closes"]
                return rebuilt
            return vix_obj

    live_vix = None
    try:
        live_vix = NSE.india_vix()
    except Exception:
        live_vix = None

    closes = []
    try:
        df = F.daily_bars("^INDIAVIX", rng="1y")
        if df is not None and len(df):
            closes = [float(x) for x in df["close"].dropna().tolist() if float(x) > 0]
    except Exception:
        closes = []

    if not closes:
        cached = _load_cache().get("vix_closes") or []
        if isinstance(cached, list) and cached:
            closes = [float(x) for x in cached if x]

    reg = compute_vix_regime(live_vix, closes)
    reg["source"] = (
        "nse_vix+yahoo_1y" if (live_vix and closes)
        else ("yahoo_1y" if closes else ("nse_vix" if live_vix else "unavailable"))
    )
    reg["_closes"] = closes
    if closes:
        c = _load_cache()
        c["vix_closes"] = closes[-260:]
        _save_cache(c)
    with _LOCK:
        _MEM["vix"] = reg
        _MEM["vix_ts"] = now
    return reg


def _fetch_events(force: bool = False) -> tuple[list[dict], str]:
    now = time.time()
    with _LOCK:
        if not force and _MEM["events"] is not None and (now - _MEM["ev_ts"]) < _EVENTS_TTL:
            return list(_MEM["events"]), "fresh"

    today_iso = M.now_ist().date().isoformat()
    with F.LOCK:
        fno_syms = set((F.STATE.get("meta") or {}).keys())
    try:
        raw = NSE.fetch_url(NSE_EVENTS_URL, timeout=12, referer=NSE_EVENTS_REFERER, provider="nse_events")
        events = parse_nse_events(raw, today_iso, fno_syms if len(fno_syms) >= 50 else None)
        with _LOCK:
            _MEM["events"] = events
            _MEM["ev_ts"] = now
        c = _load_cache()
        c["events"] = events
        c["events_fetched_at"] = Q.iso_utc(now)
        _save_cache(c)
        return events, "fresh"
    except Exception:
        c = _load_cache()
        cached_ev = [e for e in (c.get("events") or []) if (e.get("date") or "") >= today_iso]
        if cached_ev:
            return cached_ev, "cached"
        return [], "unavailable"


def payload(force: bool = False) -> dict:
    """Combined Macro & Results Event Radar + India VIX IV-Rank / Regime payload."""
    vix = _fetch_vix(force=force)
    vix_public = {k: v for k, v in vix.items() if not k.startswith("_")}
    events, events_status = _fetch_events(force=force)
    results_count = sum(1 for e in events if e.get("category") == "Results")
    return {
        "as_of": Q.iso_utc(Q.now_epoch()),
        "market": M.market_status(),
        "vix": vix_public,
        "events_status": events_status,
        "events_count": len(events),
        "results_count": results_count,
        "events": events,
        "macro_portals": MACRO_PORTALS,
        "note": (
            "India VIX IV Rank & Percentile use 1-year daily ^INDIAVIX history anchored to NSE INDIA VIX. "
            "Corporate events come directly from NSE's public event calendar; central-bank schedules link to official portals."
        ),
    }
