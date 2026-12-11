"""Stage 1 — Intelligence Engine: Scanner, Regime, Liquidity, VWAP, CPR, SMC & Derivatives."""

from sm import feed as F


def extract_bull_bear(snap):
    stocks = snap.get("stocks") or []
    by_sym = {r.get("sym"): r for r in stocks if r.get("sym")}
    bull_syms = snap.get("bull") or []
    bear_syms = snap.get("bear") or []
    bullish = [by_sym[s] for s in bull_syms if s in by_sym] or [r for r in stocks if r.get("side") == "bull"]
    bearish = [by_sym[s] for s in bear_syms if s in by_sym] or [r for r in stocks if r.get("side") == "bear"]
    bull_count = sum(1 for r in stocks if float(r.get("pct") or 0) > 0) or len(bullish)
    bear_count = sum(1 for r in stocks if float(r.get("pct") or 0) < 0) or len(bearish)
    return bullish, bearish, {"bullish": bull_count, "bearish": bear_count}


def scan():
    snap = F.snapshot(paths=False)
    bullish, bearish, breadth = extract_bull_bear(snap)
    bull, bear = breadth["bullish"], breadth["bearish"]
    regime = "BULLISH" if bull > bear else ("BEARISH" if bear > bull else "NEUTRAL")
    return {
        "stage": 1,
        "name": "Intelligence Engine",
        "regime": regime,
        "breadth": breadth,
        "time": snap.get("time"),
        "market": snap.get("market"),
        "indices": snap.get("indices", {}),
        "sectors": snap.get("sectors", []),
        "bullish": bullish,
        "bearish": bearish,
    }
