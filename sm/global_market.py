"""Global markets that actually move India, on public Yahoo Finance data.

Two things live here:

1. ``board()``  — quotes plus change for the instruments that transmit into NSE/BSE:
   US index futures, the US last close, Asia, Europe, crude, gold, copper, the dollar,
   USD/INR and US yields.
2. ``impact()`` — a transparent, weighted lean built from each driver's move measured
   against its *typical* daily move. Every weight and every sign is visible in the
   response, so the number can be argued with instead of trusted blindly.

This is a lean, not a forecast: nothing here knows about Indian news, flows or expiry.
"""
from __future__ import annotations

import os
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone

from . import market as M
from . import quote_contract as Q

TTL = 1.0                        # seconds a board is reused
# Yahoo's public global quotes are commonly delayed by several minutes. The
# board is overnight context, not a tick feed: fresh only within 3 minutes,
# delayed up to 20 minutes, stale beyond. This window is passed explicitly to
# the shared contract so the normal quote thresholds stay untouched.
GLOBAL_FRESH_SEC = max(30, int(os.environ.get("BML_GLOBAL_FRESH_SEC", "180") or 180))
GLOBAL_DELAYED_SEC = max(GLOBAL_FRESH_SEC, int(os.environ.get("BML_GLOBAL_DELAYED_SEC", "1200") or 1200))
GLOBAL_WINDOW = {"fresh": GLOBAL_FRESH_SEC, "delayed": GLOBAL_DELAYED_SEC}
_slow_until = 0.0                # Yahoo back-off after a rate limit
_cache: dict = {"at": 0.0, "items": None}
MAX_WORKERS = max(1, int(os.environ.get("BML_GLOBAL_WORKERS", "6") or 6))
FETCH_TIMEOUT = max(3, int(os.environ.get("BML_GLOBAL_TIMEOUT_SEC", "10") or 10))
MIN_COVERAGE = 0.60              # impact score needs >= 60% of configured weight

# sym, label, short, group, typical daily move % (feeds the impact score),
# weight for the India lean, sign (+1 = up is good for India, -1 = up is bad),
# decimals, kind ("idx" | "pct" | "fx"), plain-English transmission channel.
INSTRUMENTS = [
    # ---- US futures: the overnight tone India wakes up to -------------------
    ("ES=F",     "S&P 500 futures", "ES",   "US futures",    0.80, 18, +1, 2, "idx",
     "The single best overnight proxy for Nifty: it prices the US session before India opens."),
    ("NQ=F",     "Nasdaq futures",  "NQ",   "US futures",    1.00, 12, +1, 2, "idx",
     "Tech-heavy: drives India's IT and new-age names when the US tech tape turns."),
    ("YM=F",     "Dow futures",     "YM",   "US futures",    0.75,  0, +1, 2, "idx",
     "Old-economy US read; display only."),
    # ---- US last close ------------------------------------------------------
    ("^GSPC",    "S&P 500",         "SPX",  "US close",      0.80,  8, +1, 2, "idx",
     "Last settled US close: the base the futures are trading against."),
    ("^IXIC",    "Nasdaq",          "NDX",  "US close",      0.90,  8, +1, 2, "idx",
     "US tech close; a weak close pressures Indian IT the next morning."),
    ("^DJI",     "Dow Jones",       "DJI",  "US close",      0.70,  0, +1, 2, "idx",
     "Blue-chip US benchmark; display only."),
    ("^RUT",     "Russell 2000",    "RUT",  "US close",      0.90,  0, +1, 2, "idx",
     "US small caps: the closest US analogue to India's mid/small-cap risk appetite."),
    # ---- Asia: same session as India ---------------------------------------
    ("^N225",    "Nikkei 225",      "N225", "Asia",          0.90,  8, +1, 2, "idx",
     "Asia's risk bellwether: a strong Nikkei usually firms the Nifty open."),
    ("^TWII",    "Taiwan TAIEX",    "TWII", "Asia",          0.90,  4, +1, 2, "idx",
     "Taiwan is the global tech supply-chain proxy; it leads Indian IT sentiment."),
    ("^HSI",     "Hang Seng",       "HSI",  "Asia",          0.90,  8, +1, 2, "idx",
     "China/HK read; moves metals, commodities and EM sentiment."),
    ("^KS11",    "KOSPI",           "KS11", "Asia",          0.85,  4, +1, 2, "idx",
     "Korea is a global manufacturing/tech proxy that trades with India."),
    ("^STI",     "Straits Times",   "STI",  "Asia",          0.70,  4, +1, 2, "idx",
     "Singapore: the closest Asia proxy for India/EM fund flows."),
    ("000001.SS","Shanghai",        "SHCOMP","Asia",         0.80,  0, +1, 2, "idx",
     "Mainland China: display only, it decouples from India more often than HK."),
    ("^AXJO",    "ASX 200",         "XJO",  "Asia",          0.70,  0, +1, 2, "idx",
     "Australia: commodities and Asia-Pacific risk appetite."),
    ("^FTSE",    "FTSE 100",        "FTSE", "Europe",        0.65,  0, +1, 2, "idx",
     "Europe closes after India: a read for the next morning, not today."),
    ("^GDAXI",   "DAX",             "DAX",  "Europe",        0.80,  0, +1, 2, "idx",
     "Euro-area risk appetite; display only for India's session."),
    # ---- Commodities: the India-specific channel ---------------------------
    ("BZ=F",     "Brent crude",     "BRENT","Commodities",   2.00, 14, -1, 2, "idx",
     "India imports ~85% of its crude: higher Brent widens the CAD, weakens the rupee "
     "and squeezes OMCs, paints and tyres."),
    ("CL=F",     "WTI crude",       "WTI",  "Commodities",   2.00,  0, -1, 2, "idx",
     "US crude benchmark; Brent is the one that matters for India."),
    ("GC=F",     "Gold",            "GOLD", "Commodities",   0.80,  4, -1, 2, "idx",
     "A rising gold price is a risk-off / inflation hedge tell."),
    ("HG=F",     "Copper",          "CU",   "Commodities",   1.20,  0, +1, 3, "idx",
     "Growth bellwether: copper up = global demand up = metals/mining bid (Nifty Metal)."),
    # ---- Rates & FX --------------------------------------------------------
    ("^TNX",     "US 10Y yield",    "US10Y","Rates & FX",    2.00, 10, -1, 2, "pct",
     "Higher US yields pull money out of EM equities and pressure expensive Indian growth stocks."),
    ("^FVX",     "US 5Y yield",     "US5Y", "Rates & FX",    2.00,  0, -1, 2, "pct",
     "The Fed-sensitive part of the curve; display only."),
    ("DX-Y.NYB", "Dollar index",    "DXY",  "Rates & FX",    0.30, 10, -1, 2, "idx",
     "A stronger dollar drains EM/India fund flows and pressures the rupee."),
    ("USDINR=X", "USD / INR",       "USDINR","Rates & FX",   0.15, 10, -1, 2, "fx",
     "Rupee weakness: bad for FII flows, good for IT and pharma exporters who earn dollars."),
    # ---- Risk gauges -------------------------------------------------------
    ("^VIX",     "CBOE VIX",        "VIX",  "Risk",          6.00, 14, -1, 2, "idx",
     "Global fear gauge: a VIX spike is the cleanest signal of risk-off that hits India next."),
]

_BY_SYM = {row[0]: row for row in INSTRUMENTS}


def _prev_session_detail(bars, live, live_ts):
    """Return (last, prev, ts, basis) for a daily series.

    ``basis`` is ``"live"`` when the provider's regularMarketTime is from a newer
    session than the last completed bar, ``"live_bar_confirmed"`` when the last
    bar is today's but its close exactly matches the live quote (so the live
    instant is the honest freshness time), else ``"daily_bar"`` (the bar
    timestamp is the session's daily bar, not an exact last-trade instant).

    Yahoo leaves the *forming* daily bar out of the series (or fills it with null) for
    futures such as ES=F/NQ=F/YM=F. The naive ``pairs[-1]`` / ``pairs[-2]`` read then
    reports the *previous* session's move as today's — which showed S&P futures at
    -2.91% on 11 Dec when they were really -0.35%. Comparing the UTC dates of the live
    quote and the last bar is what distinguishes "today's bar exists" from "it does not".
    """
    last_t, last_c = bars[-1]
    prev_t, prev_c = bars[-2]
    if live is not None and live_ts is not None:
        live_date = datetime.fromtimestamp(live_ts, timezone.utc).date()
        bar_date = datetime.fromtimestamp(last_t, timezone.utc).date()
        if live_date > bar_date:
            return float(live), last_c, int(live_ts), "live"
        # Same session. The bar close is the right value and its previous bar
        # the right prior close, but the bar's timestamp is the session start.
        # If Yahoo's live quote carries a later timestamp and confirms the same
        # price, that live instant is the honest freshness time. If the prices
        # disagree, keep the bar timestamp (conservative) rather than pretend
        # the bar close is a live tick.
        if live_ts > last_t and abs(float(live) - float(last_c)) <= max(
                0.01, abs(float(live)) * 1e-6):
            return last_c, prev_c, int(live_ts), "live_bar_confirmed"
    return last_c, prev_c, int(last_t), "daily_bar"


def _prev_session(bars, live, live_ts):
    """Backwards-compatible 3-tuple wrapper around ``_prev_session_detail``."""
    last, prev, ts, _ = _prev_session_detail(bars, live, live_ts)
    return last, prev, ts


def _session_from_meta(meta: dict, now: float | None = None) -> str:
    """Map Yahoo's marketState to our session vocabulary.

    Yahoo's chart endpoint often omits ``marketState`` (observed ``None`` for
    indices and futures), but it does include ``currentTradingPeriod.regular``.
    When present, that period lets us distinguish "this instrument's session is
    open" from "the last print is a completed session close" instead of calling
    everything unknown and treating honest closes as stale.
    """
    ms = str(meta.get("marketState") or "").upper()
    if ms in ("REGULAR", "REGULAR_AFTER_HOURS", "REGULAR_AFTER_HOURS_LIMITED"):
        return "open"
    if ms in ("PRE", "PREPRE"):
        return "pre-open"
    if ms in ("POST", "POSTPOST", "CLOSED", "CLOSED_AFTER_HOURS", "CLOSED_LIMITED"):
        return "closed"
    period = ((meta.get("currentTradingPeriod") or {}).get("regular") or {})
    try:
        start, end = int(period["start"]), int(period["end"])
    except (KeyError, TypeError, ValueError):
        return "unknown"
    if not (start > 0 and end > start):
        return "unknown"
    now = time.time() if now is None else float(now)
    if now < start:
        # Between sessions: the last provider print is the previous official
        # close, not a live quote. Treating it as closed keeps it usable for a
        # few days without calling it live.
        return "closed"
    try:
        live_ts = int(meta.get("regularMarketTime") or 0)
    except (TypeError, ValueError):
        live_ts = 0
    if now <= end:
        # Some Yahoo periods (notably futures over the weekend) span a window
        # in which the provider has not printed a single trade yet. A last
        # print older than the period start is the previous session's close,
        # not a live tick from this one.
        if live_ts and live_ts < start:
            return "closed"
        return "open"
    # The regular period has ended. If the last provider print belongs to that
    # session (it is at/after the period start), this is today's official close
    # and remains usable for CLOSED_MAX_AGE_SEC. If the print predates the
    # period (e.g. Yahoo never updated for today's session), do not dress up an
    # old quote as a close: leave it unknown so the freshness contract can mark
    # it stale.
    if live_ts >= start:
        return "closed"
    return "unknown"


def _fetch_one(sym: str) -> dict:
    u = ("https://query1.finance.yahoo.com/v8/finance/chart/"
         + urllib.parse.quote(sym) + "?interval=1d&range=10d")
    r = M.get_json(u, FETCH_TIMEOUT)["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    meta = r.get("meta") or {}
    bars = [(int(t), float(c)) for t, c in zip(r["timestamp"], q["close"]) if c is not None]
    if len(bars) < 2:
        raise ValueError("short history")
    last, prev, ts, basis = _prev_session_detail(
        bars, meta.get("regularMarketPrice"), meta.get("regularMarketTime"))
    session = _session_from_meta(meta)
    value_kind = "official_close" if session == "closed" else "last_trade"
    fetch_ts = time.time()
    return {
        "last": last,
        "prev": prev,
        "chg": Q.change(last, prev),
        "chg_pct": Q.pct_change(last, prev),
        "ts": ts,
        "source": "yahoo",
        "source_time": Q.iso_utc(ts),
        "fetch_time": Q.iso_utc(fetch_ts),
        "exchange_tz": meta.get("exchangeTimezoneName"),
        "provider_market_state": meta.get("marketState"),
        "session": session,
        "value_kind": value_kind,
        "source_time_quality": ("provider_live"
                                if basis in ("live", "live_bar_confirmed")
                                else "daily_bar_close"),
        "_src_epoch": ts,
        "_fetch_epoch": fetch_ts,
        "_session": session,
        "_value_kind": value_kind,
        "_invalid": False,
    }


def _annotate(items: list, now: float) -> list:
    """Recompute per-item freshness at response time (cache hits included).

    A cached board must not keep claiming `fresh` after its source timestamps
    have aged out. Raw provider fields are preserved; envelope fields are
    derived fresh from the stored source/fetch epochs.
    """
    out = []
    for raw in items:
        it = {k: v for k, v in raw.items() if not k.startswith("_") and k != "error"}
        if raw.get("_invalid") or not raw.get("last"):
            env = Q.make_quote(
                raw["sym"], None, raw.get("prev"), source=raw.get("source", "yahoo"),
                instrument_type=raw.get("instrument_type", "index"),
                value_kind=raw.get("_value_kind", "last_trade"),
                source_time=raw.get("_src_epoch"), fetch_time=raw.get("_fetch_epoch"),
                session=raw.get("_session", "unknown"), now=now,
                source_time_quality=raw.get("source_time_quality"),
                quality=["provider_error"] if raw.get("error") else ["missing_value"],
                window=GLOBAL_WINDOW,
            )
            it.update(env)
            if raw.get("error"):
                it["error"] = raw["error"]
            out.append(it)
            continue
        raw_last = raw.get("last")
        raw_prev = raw.get("prev")
        it["last"] = raw_last
        it["prev"] = raw_prev
        it["chg"] = Q.change(raw_last, raw_prev)
        it["chg_pct"] = Q.pct_change(raw_last, raw_prev)
        env = Q.make_quote(
            raw["sym"], raw_last, raw_prev,
            source=raw.get("source", "yahoo"),
            instrument_type=raw.get("instrument_type", "index"),
            value_kind=raw.get("_value_kind", "last_trade"),
            source_time=raw.get("_src_epoch"), fetch_time=raw.get("_fetch_epoch"),
            session=raw.get("_session", "unknown"), now=now,
            source_time_quality=raw.get("source_time_quality"),
            window=GLOBAL_WINDOW,
        )
        # Keep the board's legacy `ts` (epoch seconds) and envelope fields.
        it.update(env)
        it["ts"] = raw.get("_src_epoch")
        it["exchange_tz"] = raw.get("exchange_tz")
        it["provider_market_state"] = raw.get("provider_market_state")
        if raw.get("error"):
            it["error"] = raw["error"]
        out.append(it)
    return out


def _aggregate_stale(items: list) -> bool:
    """True when any displayed item is stale/unavailable/invalid, or a material
    (weighted) input carries no usable current value."""
    for it in items:
        if it.get("status") in ("stale", "unavailable", "invalid"):
            return True
        if it.get("w") and it.get("status") not in Q.USABLE_STATUSES:
            return True
    return False


def _board_payload(items: list, fetched_at: float, now: float, cached: bool) -> dict:
    annotated = _annotate(items, now)
    fresh = Q.summarise(annotated)
    material = [i for i in annotated if i.get("w")]
    mat_fresh = Q.summarise(material)
    return {
        "items": annotated,
        "as_of": fetched_at,
        "served_at": now,
        "cached": cached,
        "stale": _aggregate_stale(annotated),
        "freshness": {
            **fresh,
            "material": mat_fresh,
            "material_stale": any(
                i.get("status") in ("stale", "unavailable", "invalid", "unverified")
                for i in material),
        },
        "timestamp_policy": (
            "as_of is the server fetch time; each item carries source_time (provider "
            "quote/bar time), fetch_time and age_sec. Closed-session values are "
            "labelled closed / official_close, never live."
        ),
    }


def board(force: bool = False) -> dict:
    """Quotes for the whole global board (cached for TTL seconds).

    Fetching is parallel and bounded; each instrument keeps its own source
    timestamp. The cache stores raw items and freshness is recomputed on every
    response so a cached board cannot look fresh after its quotes age out.
    """
    global _slow_until
    now = time.time()
    if not force and _cache["items"] and now - _cache["at"] < TTL:
        return _board_payload(_cache["items"], _cache["at"], now, cached=True)

    base_rows = []
    for sym, label, short, group, typ, w, sig, dp, kind, why in INSTRUMENTS:
        base_rows.append({
            "sym": sym, "label": label, "short": short, "group": group,
            "typ": typ, "w": w, "sig": sig, "dp": dp, "kind": kind, "why": why,
            "instrument_type": "yield" if kind == "pct" else (
                "fx" if kind == "fx" else "index"),
        })

    items: list = []
    fresh = False
    if now < _slow_until:
        for row in base_rows:
            row = dict(row)
            row.update({"source": "yahoo", "error": "rate limited (backoff)",
                        "_invalid": True, "_session": "unknown",
                        "_value_kind": "last_trade", "_fetch_epoch": now})
            items.append(row)
    else:
        # One request per symbol, run in parallel so a single slow symbol does
        # not multiply the board latency. No retries: Yahoo 429s back off.
        with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(base_rows))) as ex:
            futs = {ex.submit(_fetch_one, row["sym"]): row for row in base_rows}
            done, _ = wait(list(futs), timeout=FETCH_TIMEOUT + 4)
            for fut, row in futs.items():
                out = dict(row)
                if fut in done:
                    try:
                        out.update(fut.result())
                        fresh = True
                    except Exception as e:          # one dead symbol never kills the board
                        msg = str(e)
                        if "429" in msg or "Too Many" in msg:
                            _slow_until = time.time() + 90
                        out.update({"error": msg[:120], "_invalid": True,
                                    "source": "yahoo", "_session": "unknown",
                                    "_value_kind": "last_trade", "_fetch_epoch": now})
                else:
                    out.update({"error": "timeout waiting for provider", "_invalid": True,
                                "source": "yahoo", "_session": "unknown",
                                "_value_kind": "last_trade", "_fetch_epoch": now})
                items.append(out)

    if fresh:
        _cache["at"], _cache["items"] = now, items
        return _board_payload(items, now, now, cached=False)
    if _cache["items"]:
        payload = _board_payload(_cache["items"], _cache["at"], now, cached=True)
        payload["stale"] = True
        payload["last_refresh_failed"] = True
        return payload
    return _board_payload(items, now, now, cached=False)


def _clip(x: float, lo: float = -2.0, hi: float = 2.0) -> float:
    return max(lo, min(hi, x))


_LABELS = (
    (45,  "STRONG RISK-ON",  "Strong global tailwind; India likely to open firm and hold."),
    (15,  "RISK-ON",         "Global backdrop supports Indian equities."),
    (-15, "NEUTRAL",         "No clear global push; domestic news and flows decide."),
    (-45, "RISK-OFF",        "Global backdrop is a headwind for Indian equities."),
    (-101,"STRONG RISK-OFF", "Broad risk-off; expect pressure at the Indian open."),
)


def impact(items: list) -> dict:
    """Weighted lean from the drivers that carry a weight. Fully inspectable.

    Eligibility: a weighted driver is used only when it has a valid last/prev
    pair and its freshness status is usable (fresh, delayed or closed official
    close). Stale, unavailable, invalid and unverified inputs are excluded and
    listed in `excluded`; the remaining weights are renormalised. If less than
    MIN_COVERAGE (60%) of configured weight is usable, no score is reported
    (`available=False`, `score=None`, label UNAVAILABLE).

    Sign convention: +weight supports India when the driver rises, -weight hurts
    India when it rises. Each move is z = clip(chg_pct / typical_daily_move,
    -2, +2); contribution = w * sign * z; score = clip(50 * sum(contribution) /
    sum(used weights), -100, 100).
    """
    total_weight = sum(float(it.get("w") or 0) for it in items)
    num = den = 0.0
    drivers = []
    excluded = []
    for it in items:
        w = float(it.get("w") or 0)
        if not w:
            continue
        status = it.get("status")
        usable = (status in Q.USABLE_STATUSES) if status is not None else True
        if not usable or "last" not in it or it.get("last") is None:
            excluded.append({
                "sym": it.get("sym"), "label": it.get("label"),
                "status": status or ("unavailable" if "last" not in it else "unknown"),
                "age_sec": it.get("age_sec"),
                "source_time": it.get("source_time"),
                "weight": w,
                "reason": ("stale input excluded" if status == "stale"
                           else f"{status or 'unavailable'} input excluded"),
            })
            continue
        chg_pct = it.get("chg_pct")
        if chg_pct is None or it.get("typ") in (None, 0):
            excluded.append({
                "sym": it.get("sym"), "label": it.get("label"),
                "status": "invalid", "age_sec": it.get("age_sec"),
                "source_time": it.get("source_time"), "weight": w,
                "reason": "missing or invalid change",
            })
            continue
        z = _clip(chg_pct / it["typ"])
        contribution = w * it["sig"] * z
        num += contribution
        den += w
        good = contribution > 0.05
        bad = contribution < -0.05
        drivers.append({
            "sym": it["sym"], "label": it["label"], "group": it["group"],
            "chg_pct": round(chg_pct, 4),
            "chg": round(it.get("chg") or 0.0, 4),
            "kind": it["kind"],
            "weight": w,
            "sign": it["sig"],
            "z": round(z, 4),
            "contribution": round(contribution, 4),
            "effect": "supports" if good else ("hurts" if bad else "neutral"),
            "status": status or "unclassified",
            "source_time": it.get("source_time"),
            "age_sec": it.get("age_sec"),
            "why": it["why"],
        })

    # A driver's score contribution is its weighted z scaled exactly like the
    # final score, so displayed contributions add up to the reported score
    # (rounded per driver). The raw `contribution` remains for diagnosis.
    if den:
        for d in drivers:
            d["score_contribution"] = round(50.0 * d["contribution"] / den, 2)
    coverage = (den / total_weight) if total_weight else 0.0
    coverage_pct = round(coverage * 100.0, 1)
    available = bool(den > 0 and coverage >= MIN_COVERAGE)
    if available:
        score = max(-100.0, min(100.0, 50.0 * num / den))
        label, meaning = next((l, m) for t, l, m in _LABELS if score >= t)
        score_out = round(score, 1)
    else:
        score = None
        score_out = None
        label = "UNAVAILABLE"
        meaning = ("Score withheld: not enough current, valid inputs to score the global "
                   "backdrop. No stale or missing driver is carried forward as if current.")
    qualified = available and (len(excluded) > 0 or coverage_pct < 99.9
                               or any(d["status"] == "delayed" for d in drivers))
    inputs_total = sum(1 for it in items if it.get("w"))
    note = ("Each move is scaled by that instrument's typical daily move, so a 0.2% "
            "dollar move counts like a 1% index move. Weights and signs are fixed and "
            "visible above. This is a lean on the global backdrop, not a price forecast.")
    if available:
        note += (f" Coverage: {coverage_pct}% of configured weight "
                 f"({len(drivers)}/{inputs_total} inputs).")
        if excluded:
            note += (f" {len(excluded)} input(s) excluded as not current/valid; "
                     "the remaining weights are renormalised.")
    else:
        note += (f" Coverage is {coverage_pct}% of configured weight (minimum "
                 f"{int(MIN_COVERAGE * 100)}%); the score is withheld.")
    order = sorted(drivers, key=lambda d: d["contribution"])
    return {
        "available": available,
        "qualified": qualified,
        "score": score_out,
        "label": label,
        "meaning": meaning,
        "drivers": sorted(drivers, key=lambda d: -abs(d["contribution"])),
        "headwinds": [d for d in order if d["contribution"] < 0][:3],
        "tailwinds": [d for d in reversed(order) if d["contribution"] > 0][:3],
        "excluded": sorted(excluded, key=lambda d: (-d["weight"], str(d["sym"]))),
        "inputs_total": inputs_total,
        "inputs_used": len(drivers),
        "weight_total": round(total_weight, 4),
        "weight_used": round(den, 4),
        "coverage_pct": coverage_pct,
        "min_coverage_pct": int(MIN_COVERAGE * 100),
        "method": ("z = clip(chg_pct / typical daily move, -2, +2); contribution = "
                   "weight * sign * z; score = clip(50 * sum(contribution) / sum(used "
                   "weights), -100, 100). Stale/unavailable/invalid inputs are "
                   "excluded and weights renormalised; score withheld under 60% coverage."),
        "note": note,
    }


def board_and_impact(force: bool = False) -> dict:
    b = board(force=force)
    return {**b, "impact": impact(b["items"])}
