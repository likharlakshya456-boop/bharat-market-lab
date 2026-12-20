"""Live F&O Intraday Scanner.

Scans every priced equity in sm.feed.STATE in real time for actionable intraday
filters without inventing any prices or volumes:
  - orb        : 15-minute Opening Range Breakout OR PDH / PDL breach
  - volume     : Volume Surge >= 2.0x 60-day average
  - gap_up     : Opening gap >= +1.0% vs previous close
  - gap_down   : Opening gap <= -1.0% vs previous close
  - rs_leaders : Outperforming Nifty 50 by >= +1.0% today
  - rs_laggards: Underperforming Nifty 50 by <= -1.0% today
  - high52     : Trading within 4% of 52-week high
"""

from sx import live as L
from sx import market as M
from sx import universe as U
from . import feed as F
from . import quote_contract as Q

VALID_FILTERS = ("all", "orb", "volume", "gap_up", "gap_down", "rs_leaders", "rs_laggards", "high52")


def _r2(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
        return round(f, 2) if f == f else None
    except (TypeError, ValueError):
        return None


def evaluate_row(row: dict, meta: dict, stats: dict, live_px: dict, nifty_pct: float | None) -> dict | None:
    """Pure: compute scanner flags and metrics for one stock row."""
    sym = row.get("sym")
    ltp = Q.num(row.get("ltp"))
    if not sym or ltp is None or ltp <= 0:
        return None

    pct = Q.num(row.get("pct"))
    prev = Q.num((meta or {}).get("prev")) or Q.num((live_px or {}).get("prev"))
    opn = Q.num((meta or {}).get("open"))
    bars = row.get("bars") or []

    # 15m Opening Range from first 3 five-minute bars (each bar is [o, h, l, c])
    orb_high = orb_low = None
    orb_break = None
    if len(bars) >= 3:
        try:
            first3 = bars[:3]
            orb_high = max(float(b[1]) for b in first3 if len(b) >= 4)
            orb_low = min(float(b[2]) for b in first3 if len(b) >= 4)
            if ltp > orb_high:
                orb_break = "ORB_HIGH"
            elif ltp < orb_low:
                orb_break = "ORB_LOW"
        except Exception:
            orb_high = orb_low = None

    pdh = Q.num(row.get("pdh"))
    pdl = Q.num(row.get("pdl"))
    liq = list(row.get("liq") or [])
    pd_break = None
    if "PDH" in liq or (pdh and ltp > pdh):
        pd_break = "PDH_BREAK"
    elif "PDL" in liq or (pdl and ltp < pdl):
        pd_break = "PDL_BREAK"

    # Gap % (open vs previous close)
    gap_pct = None
    gap_tag = None
    if opn and prev and prev > 0:
        gap_pct = round((opn / prev - 1.0) * 100.0, 2)
        if gap_pct >= 1.0:
            gap_tag = "GAP_UP"
        elif gap_pct <= -1.0:
            gap_tag = "GAP_DOWN"

    # Volume surge vs 60-day average
    vol_today = Q.num(row.get("volume")) or Q.num((live_px or {}).get("volume"))
    vol60 = Q.num((stats or {}).get("vol60"))
    vol_ratio = round(vol_today / vol60, 2) if (vol_today and vol60 and vol60 > 0) else None
    vol_surge = bool(vol_ratio is not None and vol_ratio >= 2.0)

    # Relative strength vs Nifty 50
    rs_vs_nifty = round(pct - nifty_pct, 2) if (pct is not None and nifty_pct is not None) else None

    # Near 52-week high
    high52 = Q.num((stats or {}).get("high52"))
    pct_from_52w = round((ltp / high52 - 1.0) * 100.0, 2) if (high52 and high52 > 0) else None
    near_52w = bool(high52 and high52 > 0 and ltp >= high52 * 0.96)

    tags = []
    if orb_break:
        tags.append(orb_break)
    if pd_break:
        tags.append(pd_break)
    if vol_surge:
        tags.append("VOL_2X")
    if gap_tag:
        tags.append(gap_tag)
    if near_52w:
        tags.append("NEAR_52W")

    return {
        "sym": sym,
        "name": row.get("name") or sym,
        "sector": row.get("sector") or "OTHERS",
        "ltp": _r2(ltp),
        "pct": _r2(pct),
        "from_open": _r2(row.get("from_open")),
        "gap_pct": gap_pct,
        "gap_tag": gap_tag,
        "orb_high": _r2(orb_high),
        "orb_low": _r2(orb_low),
        "orb_break": orb_break,
        "pdh": _r2(pdh),
        "pdl": _r2(pdl),
        "pd_break": pd_break,
        "vol_ratio": vol_ratio,
        "vol_surge": vol_surge,
        "value_cr": _r2(row.get("value_cr")),
        "rs_vs_nifty": rs_vs_nifty,
        "high52": _r2(high52),
        "pct_from_52w": pct_from_52w,
        "near_52w": near_52w,
        "tags": tags,
        "has_orb_or_pd": bool(orb_break or pd_break),
    }


def scan(filter_name: str = "all", sector: str = "", query: str = "", limit: int = 80) -> dict:
    """Run the live F&O intraday scanner over in-memory feed state."""
    flt = (filter_name or "all").strip().lower()
    if flt not in VALID_FILTERS:
        flt = "all"
    sec_needle = (sector or "").strip().upper()
    q_needle = (query or "").strip().upper()
    try:
        limit = max(1, min(300, int(limit)))
    except (TypeError, ValueError):
        limit = 80

    with F.LOCK:
        stocks = list((F.STATE.get("stocks") or {}).values())
        meta_map = dict(F.STATE.get("meta") or {})
        nifty_row = dict((F.STATE.get("indices") or {}).get("NIFTY") or {})
        stamp = F.STATE.get("time")

    nifty_pct = Q.num(nifty_row.get("pct"))
    evaluated = []
    sectors_seen = set()
    for r in stocks:
        sym = r.get("sym")
        if not sym:
            continue
        item = evaluate_row(r, meta_map.get(sym) or {}, U.stats(sym) or {}, L.price(sym) or {}, nifty_pct)
        if not item:
            continue
        evaluated.append(item)
        sectors_seen.add(item["sector"])

    counts = {
        "all": len(evaluated),
        "orb": sum(1 for x in evaluated if x["has_orb_or_pd"]),
        "volume": sum(1 for x in evaluated if x["vol_surge"]),
        "gap_up": sum(1 for x in evaluated if x["gap_tag"] == "GAP_UP"),
        "gap_down": sum(1 for x in evaluated if x["gap_tag"] == "GAP_DOWN"),
        "rs_leaders": sum(1 for x in evaluated if (x["rs_vs_nifty"] or 0) >= 1.0),
        "rs_laggards": sum(1 for x in evaluated if (x["rs_vs_nifty"] or 0) <= -1.0),
        "high52": sum(1 for x in evaluated if x["near_52w"]),
    }

    # Apply filter
    if flt == "orb":
        rows = [x for x in evaluated if x["has_orb_or_pd"]]
        rows.sort(key=lambda x: -abs(x["pct"] or 0.0))
    elif flt == "volume":
        rows = [x for x in evaluated if x["vol_surge"]]
        rows.sort(key=lambda x: -(x["vol_ratio"] or 0.0))
    elif flt == "gap_up":
        rows = [x for x in evaluated if x["gap_tag"] == "GAP_UP"]
        rows.sort(key=lambda x: -(x["gap_pct"] or 0.0))
    elif flt == "gap_down":
        rows = [x for x in evaluated if x["gap_tag"] == "GAP_DOWN"]
        rows.sort(key=lambda x: (x["gap_pct"] or 0.0))
    elif flt == "rs_leaders":
        rows = [x for x in evaluated if (x["rs_vs_nifty"] or 0) >= 1.0]
        rows.sort(key=lambda x: -(x["rs_vs_nifty"] or 0.0))
    elif flt == "rs_laggards":
        rows = [x for x in evaluated if (x["rs_vs_nifty"] or 0) <= -1.0]
        rows.sort(key=lambda x: (x["rs_vs_nifty"] or 0.0))
    elif flt == "high52":
        rows = [x for x in evaluated if x["near_52w"]]
        rows.sort(key=lambda x: -(x["pct_from_52w"] if x["pct_from_52w"] is not None else -99.0))
    else:
        rows = sorted(evaluated, key=lambda x: (-len(x["tags"]), -abs(x["pct"] or 0.0)))

    if sec_needle and sec_needle != "ALL":
        rows = [x for x in rows if x["sector"].upper() == sec_needle]
    if q_needle:
        rows = [x for x in rows if q_needle in x["sym"].upper() or q_needle in (x["name"] or "").upper()]

    return {
        "as_of": Q.iso_utc(Q.now_epoch()),
        "feed_time": stamp,
        "market": M.market_status(),
        "nifty_pct": _r2(nifty_pct),
        "filter": flt,
        "total_scanned": len(evaluated),
        "matched": len(rows),
        "counts": counts,
        "sectors": sorted(sectors_seen),
        "rows": rows[:limit],
        "note": "Live scan over priced NSE F&O & Nifty 500 equities. Click any symbol to inspect its live chart.",
    }
