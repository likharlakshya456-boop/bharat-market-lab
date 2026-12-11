"""Liquidity Sweep + Displacement + CHoCH Intraday Strategy Engine (Non-Repainting, Manual Execution)."""

import math
from enum import Enum


class SetupState(str, Enum):
    IDLE = "IDLE"
    LIQUIDITY_DETECTED = "LIQUIDITY_DETECTED"
    SWEEP_CONFIRMED = "SWEEP_CONFIRMED"
    DISPLACEMENT_CONFIRMED = "DISPLACEMENT_CONFIRMED"
    CHOCH_CONFIRMED = "CHOCH_CONFIRMED"
    WAITING_FOR_PULLBACK = "WAITING_FOR_PULLBACK"
    ENTRY_READY = "ENTRY_READY"
    INVALIDATED = "INVALIDATED"


def compute_atr(candles, period=14):
    """Causal ATR over confirmed candles [{o,h,l,c,v,t}]."""
    if len(candles) < 2:
        return 0.0
    trs = []
    for i in range(1, len(candles)):
        h, l, pc = candles[i]["h"], candles[i]["l"], candles[i - 1]["c"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    if not trs:
        return 0.0
    window = trs[-period:]
    return sum(window) / len(window)


def detect_liquidity_sweep(candles, level, side, atr, min_pen_atr=0.05, max_pen_atr=1.5):
    """
    Causal sweep check on confirmed candles.
    side='LONG' -> sell-side sweep below `level` with close reclaim above `level`.
    side='SHORT' -> buy-side sweep above `level` with close reclaim below `level`.
    """
    if not candles or atr <= 0 or level is None:
        return None
    c = candles[-1]
    if side == "LONG":
        pen = level - c["l"]
        if min_pen_atr * atr <= pen <= max_pen_atr * atr and c["c"] > level:
            return {"type": "SELL_SIDE_SWEEP", "level": level, "extreme": c["l"], "pen_atr": round(pen / atr, 2), "t": c.get("t")}
    elif side == "SHORT":
        pen = c["h"] - level
        if min_pen_atr * atr <= pen <= max_pen_atr * atr and c["c"] < level:
            return {"type": "BUY_SIDE_SWEEP", "level": level, "extreme": c["h"], "pen_atr": round(pen / atr, 2), "t": c.get("t")}
    return None


def detect_displacement(candles, atr, min_body_atr=1.0, min_body_ratio=0.6):
    """Detect genuine directional displacement on the latest confirmed candle."""
    if not candles or atr <= 0:
        return None
    c = candles[-1]
    rng = c["h"] - c["l"]
    body = abs(c["c"] - c["o"])
    if rng <= 0 or body < min_body_atr * atr:
        return None
    ratio = body / rng
    if ratio < min_body_ratio:
        return None
    direction = "BULLISH" if c["c"] > c["o"] else "BEARISH"
    close_loc = (c["c"] - c["l"]) / rng if direction == "BULLISH" else (c["h"] - c["c"]) / rng
    if close_loc < 0.65:
        return None
    return {"direction": direction, "body_atr": round(body / atr, 2), "body_ratio": round(ratio, 2), "t": c.get("t")}


def detect_fvg(candles):
    """Causal 3-candle Fair Value Gap detection on confirmed candles."""
    if len(candles) < 3:
        return None
    c1, c2, c3 = candles[-3], candles[-2], candles[-1]
    if c1["h"] < c3["l"]:
        lo, hi = c1["h"], c3["l"]
        return {"direction": "BULLISH", "lower": lo, "upper": hi, "midpoint": round((lo + hi) / 2, 2), "t": c3.get("t")}
    if c1["l"] > c3["h"]:
        lo, hi = c3["h"], c1["l"]
        return {"direction": "BEARISH", "lower": lo, "upper": hi, "midpoint": round((lo + hi) / 2, 2), "t": c3.get("t")}
    return None


def detect_choch(candles, swing_high, swing_low, prev_trend):
    """Require candle close beyond swing level (not wick-only) for CHoCH."""
    if not candles:
        return None
    c = candles[-1]
    if prev_trend == "BEARISH" and swing_high is not None and c["c"] > swing_high:
        return {"event": "CHoCH", "new_trend": "BULLISH", "broken_level": swing_high, "t": c.get("t")}
    if prev_trend == "BULLISH" and swing_low is not None and c["c"] < swing_low:
        return {"event": "CHoCH", "new_trend": "BEARISH", "broken_level": swing_low, "t": c.get("t")}
    return None


def score_and_size(sym, side, entry, sl, sweep, disp, choch, fvg, vwap_ok=True, order_flow_ok=None, capital=100000.0, risk_pct=0.5, cost_per_share=0.5):
    """
    120-point deterministic Quant Score + Risk-Budgeted Position Sizing.
    Execution remains MANUAL only.
    """
    missing = []
    if order_flow_ok is None:
        missing.append("aggressor_order_flow_unavailable")
    if vwap_ok is None:
        missing.append("vwap_unavailable")

    pts_liq = 20 if sweep else 0
    pts_disp = 20 if disp else 0
    pts_choch = 20 if choch else 0
    pts_of = 15 if order_flow_ok is True else (0 if order_flow_ok is False else 5)
    pts_vwap = 15 if vwap_ok else 0

    stop_dist = abs(entry - sl)
    if stop_dist <= 0 or entry <= 0:
        return {"sym": sym, "state": SetupState.INVALIDATED.value, "error": "Invalid entry/stop distance", "missing_data": missing}

    t1 = round(entry + stop_dist * 1.8, 2) if side == "LONG" else round(entry - stop_dist * 1.8, 2)
    t2 = round(entry + stop_dist * 2.0, 2) if side == "LONG" else round(entry - stop_dist * 2.0, 2)
    t3 = round(entry + stop_dist * 3.0, 2) if side == "LONG" else round(entry - stop_dist * 3.0, 2)
    net_rr = round((abs(t2 - entry) - cost_per_share) / (stop_dist + cost_per_share), 2)

    pts_risk = 30 if net_rr >= 1.8 else 0
    total_score = pts_liq + pts_disp + pts_choch + pts_of + pts_vwap + pts_risk

    risk_budget = capital * (risk_pct / 100.0)
    qty = max(0, math.floor(risk_budget / (stop_dist + cost_per_share)))

    if not (sweep and disp and choch) or net_rr < 1.8 or qty <= 0:
        state = SetupState.INVALIDATED.value
    else:
        state = SetupState.ENTRY_READY.value

    return {
        "sym": sym,
        "direction": side,
        "setup": "Liquidity Sweep + Displacement + CHoCH",
        "state": state,
        "execution_mode": "MANUAL_ONLY",
        "entry": round(entry, 2),
        "sl": round(sl, 2),
        "t1": t1,
        "t2": t2,
        "t3": t3,
        "qty": qty,
        "net_rr": net_rr,
        "quant_score": total_score,
        "edge": round(total_score / 120.0, 2),
        "fvg": fvg,
        "confluence": bool(fvg),
        "missing_data": missing,
    }
