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

import time
import urllib.parse
from datetime import datetime, timezone

from . import market as M

TTL = 15.0                       # seconds a board is reused
_slow_until = 0.0                # Yahoo back-off after a rate limit
_cache: dict = {"at": 0.0, "items": None}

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


def _prev_session(bars, live, live_ts):
    """Return (last, prev, ts) for a daily series, using the live print when it is a
    newer session than the last completed bar.

    Yahoo leaves the *forming* daily bar out of the series (or fills it with null) for
    futures such as ES=F/NQ=F/YM=F. The naive ``pairs[-1]`` / ``pairs[-2]`` read then
    reports the *previous* session's move as today's — which showed S&P futures at
    -2.91% on 11 Dec when they were really -0.35%. Comparing the UTC dates of the live
    quote and the last bar is what distinguishes "today's bar exists" from "it does not".
    """
    last_t, last_c = bars[-1]
    prev_t, prev_c = bars[-2]
    if live is not None and live_ts is not None and \
            datetime.fromtimestamp(live_ts, timezone.utc).date() > \
            datetime.fromtimestamp(last_t, timezone.utc).date():
        return float(live), last_c, int(live_ts)
    return last_c, prev_c, int(last_t)


def _fetch_one(sym: str) -> dict:
    u = ("https://query1.finance.yahoo.com/v8/finance/chart/"
         + urllib.parse.quote(sym) + "?interval=1d&range=10d")
    r = M.get_json(u, 12)["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    meta = r.get("meta") or {}
    bars = [(int(t), float(c)) for t, c in zip(r["timestamp"], q["close"]) if c is not None]
    if len(bars) < 2:
        raise ValueError("short history")
    last, prev, ts = _prev_session(bars, meta.get("regularMarketPrice"),
                                   meta.get("regularMarketTime"))
    return {
        "last": last,
        "prev": prev,
        "chg": float(last - prev),
        "chg_pct": float((last / prev - 1.0) * 100.0) if prev else 0.0,
        "ts": ts,
    }


def board(force: bool = False) -> dict:
    """Quotes for the whole global board (cached for TTL seconds)."""
    global _slow_until
    now = time.time()
    if not force and _cache["items"] and now - _cache["at"] < TTL:
        return {"items": _cache["items"], "as_of": _cache["at"], "stale": False}

    items: list = []
    fresh = False
    for sym, label, short, group, typ, w, sig, dp, kind, why in INSTRUMENTS:
        row = {"sym": sym, "label": label, "short": short, "group": group,
               "typ": typ, "w": w, "sig": sig, "dp": dp, "kind": kind, "why": why}
        if now < _slow_until:
            row["error"] = "rate limited"
            items.append(row)
            continue
        try:
            row.update(_fetch_one(sym))
            fresh = True
        except Exception as e:                      # one dead symbol never kills the board
            msg = str(e)
            if "429" in msg or "Too Many" in msg:
                _slow_until = now + 90
            row["error"] = msg[:120]
        items.append(row)

    if fresh:
        _cache["at"], _cache["items"] = now, items
    elif _cache["items"]:
        return {"items": _cache["items"], "as_of": _cache["at"], "stale": True}
    return {"items": items, "as_of": now, "stale": False}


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
    """Weighted lean from the drivers that carry a weight. Fully inspectable."""
    num = den = 0.0
    drivers = []
    for it in items:
        if not it.get("w") or "last" not in it:
            continue
        z = _clip(it["chg_pct"] / it["typ"]) if it["typ"] else 0.0
        contribution = it["w"] * it["sig"] * z
        num += contribution
        den += it["w"]
        good = contribution > 0.05
        bad = contribution < -0.05
        drivers.append({
            "sym": it["sym"], "label": it["label"], "group": it["group"],
            "chg_pct": round(it["chg_pct"], 2),
            "chg": round(it["chg"], 4),
            "kind": it["kind"],
            "z": round(z, 2),
            "contribution": round(contribution, 2),
            "effect": "supports" if good else ("hurts" if bad else "neutral"),
            "why": it["why"],
        })
    score = (50.0 * num / den) if den else 0.0
    score = max(-100.0, min(100.0, score))
    label, meaning = next((l, m) for t, l, m in _LABELS if score >= t)
    order = sorted(drivers, key=lambda d: d["contribution"])
    return {
        "score": round(score, 1),
        "label": label,
        "meaning": meaning,
        "drivers": sorted(drivers, key=lambda d: -abs(d["contribution"])),
        "headwinds": [d for d in order if d["contribution"] < 0][:3],
        "tailwinds": [d for d in reversed(order) if d["contribution"] > 0][:3],
        "note": ("Each move is scaled by that instrument's typical daily move, so a 0.2% "
                 "dollar move counts like a 1% index move. Weights and signs are fixed and "
                 "visible above. This is a lean on the global backdrop, not a price forecast."),
    }


def board_and_impact(force: bool = False) -> dict:
    b = board(force=force)
    return {**b, "impact": impact(b["items"])}
