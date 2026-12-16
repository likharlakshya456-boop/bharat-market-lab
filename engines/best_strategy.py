"""Best Strategy Selector for Paper Trading.

Evaluates the 23-rule strategy library (``lab.strategies.STRATEGIES``) against
current live 5m bars and ranks strategies by expected edge given the current
market regime. Returns paper-trade-ready setups (entry, SL, targets, qty) for
the top-ranked strategies.

Execution remains MANUAL_ONLY: this is a recommendation engine, not an executor.
Paper orders are placed separately via ``/api/paper/order``. No real order is
ever placed by this module.
"""

import time
import numpy as np

from lab import features as LF
from lab.strategies import STRATEGIES
from sm import feed as F
from sm import market as M
from engines import intelligence as E1
from engines.sweep_choch import score_and_size

_TTL = 60.0
_CACHE = {}
_FAILED = {}

# ---- Strategy lists by market regime ---------------------------------------

# Long-side strategies favoured in a bullish regime. Short-side (mirrored)
# strategies use the same rule set on the inverted chart, so they share this
# list — the chart is mirrored inside _evaluate_one when side == "SHORT".
BULLISH_STRATEGIES = [
    "ORB 15m", "ORB 30m", "Gap & go", "Opening drive", "PDH breakout",
    "CPR breakout", "Donchian 20", "Keltner break", "BB squeeze",
    "NR7 + ORB", "Bull flag", "Inside bar break", "Afternoon HOD",
    "VWAP pullback", "VWAP reclaim", "EMA 9/21 cross", "EMA20 pullback",
    "Supertrend flip", "MACD cross", "RSI pullback", "RSI2 dip", "ADX trend",
    "Heikin-Ashi", "VWAP+EMA+RSI", "ORB+VWAP+RVOL", "RS pullback",
    "Engulfing @EMA", "Hammer @VWAP", "3 soldiers", "Morning star",
    "Marubozu HOD", "CHoCH sweep", "BOS", "Order block", "FVG retest",
    "BOS 50% pullback", "Double bottom",
]

BEARISH_STRATEGIES = list(BULLISH_STRATEGIES)

NEUTRAL_STRATEGIES = [
    "RSI2 dip", "FVG retest", "Order block", "VWAP pullback",
    "EMA20 pullback", "RSI pullback", "Hammer @VWAP", "Morning star",
    "Double bottom", "EMA 9/21 cross", "Supertrend flip",
]


def _strategies_for(regime):
    if regime == "BEARISH":
        return BEARISH_STRATEGIES
    if regime == "NEUTRAL":
        return NEUTRAL_STRATEGIES
    return BULLISH_STRATEGIES


def _bars(sym):
    """5m OHLCV DataFrame for ``sym``, session-filtered, forming bar dropped."""
    now = time.time()
    hit = _CACHE.get(sym)
    if hit and now - hit[0] < _TTL:
        return hit[1], None
    fail = _FAILED.get(sym)
    if fail and now - fail[0] < 300:
        return None, fail[1]
    if now < (F.STATE.get("slow_until") or 0):
        return None, "upstream throttled (waiting)"
    try:
        df, _meta = F.candles(sym, "5m")
        if len(df) < 60:
            raise ValueError("not enough 5m bars")
        df = df.tz_convert("Asia/Kolkata")
        df = df[["open", "high", "low", "close", "volume"]]
        mins = df.index.hour * 60 + df.index.minute
        df = df[(mins >= 555) & (mins <= 930)]
        if len(df) < 60:
            raise ValueError("not enough session bars")
        last_min = df.index[-1].hour * 60 + df.index[-1].minute
        if M.market_status() == "open" and (M.minute_now() - last_min) < 5:
            df = df.iloc[:-1]
        _CACHE[sym] = (now, df)
        _FAILED.pop(sym, None)
        return df, None
    except Exception as e:
        msg = str(e)[:120]
        if "429" in msg or "Too Many" in msg:
            F.STATE["slow_until"] = time.time() + 60
        _FAILED[sym] = (now, msg)
        return None, msg


def _evaluate_one(sym, name, df, side, capital, risk_pct):
    """Run one strategy on the last closed bar. Returns a setup dict or None."""
    try:
        chart = LF.mirror(df) if side == "SHORT" else df
        f = LF.build(chart, None, 5, None, 1)
        sig, stop = STRATEGIES[name](f)
        i = f["n"] - 1
        if not bool(sig[i]) or not np.isfinite(stop[i]):
            return None
        entry = float(f["c"][i])
        sl = float(stop[i])
        if side == "LONG" and not (entry > sl):
            return None
        if side == "SHORT" and not (entry < sl):
            return None

        stop_dist = abs(entry - sl)
        cost_per_share = max(0.05, round(entry * 0.0005, 2))

        if name == "CHoCH sweep":
            # CHoCH sweep has its own scorer (requires sweep + disp + choch).
            setup = score_and_size(
                sym, side, entry, sl,
                sweep=True, disp=True, choch=True,
                fvg=None, vwap_ok=None, order_flow_ok=None,
                capital=capital, risk_pct=risk_pct,
                cost_per_share=cost_per_share,
            )
            if setup.get("state") != "ENTRY_READY":
                return None
        else:
            # All other strategies: score purely on risk-adjusted R:R.
            # Same risk budgeting as score_and_size, but no sweep/disp/choch
            # points — those are CHoCH-specific.
            t2 = round(entry + stop_dist * 2.0, 2) if side == "LONG" else round(entry - stop_dist * 2.0, 2)
            net_rr = round((abs(t2 - entry) - cost_per_share) / (stop_dist + cost_per_share), 2)
            if net_rr < 1.8:
                return None
            risk_budget = capital * (risk_pct / 100.0)
            qty = max(0, int(risk_budget // (stop_dist + cost_per_share)))
            if qty <= 0:
                return None
            pts_risk = 30 if net_rr >= 1.8 else 0
            total_score = pts_risk  # 30 max for non-CHoCH strategies (R:R only)
            setup = {
                "sym": sym,
                "direction": side,
                "setup": name,
                "state": "ENTRY_READY",
                "execution_mode": "MANUAL_ONLY",
                "entry": round(entry, 2),
                "sl": round(sl, 2),
                "t1": round(entry + stop_dist * 1.8, 2) if side == "LONG" else round(entry - stop_dist * 1.8, 2),
                "t2": t2,
                "t3": round(entry + stop_dist * 3.0, 2) if side == "LONG" else round(entry - stop_dist * 3.0, 2),
                "qty": qty,
                "net_rr": net_rr,
                "quant_score": total_score,
                "edge": round(total_score / 120.0, 2),
                "fvg": None,
                "confluence": False,
                "missing_data": ["aggressor_order_flow_unavailable", "vwap_unavailable"],
            }

        setup["strategy"] = name
        setup["side"] = side
        setup["signal_bar"] = int(f["ts"][i])
        return setup
    except Exception:
        return None


def best_strategy(capital=100000.0, risk_pct=1.0, limit=5):
    """Best paper-trading strategy setups for the current regime.

    Evaluates regime-appropriate strategies against top live candidates and
    ranks them by quant score (0-120). Returns up to ``limit`` setups, each
    with entry, SL, targets and position size ready for paper trading.

    Execution is MANUAL_ONLY: place paper orders via ``/api/paper/order``.
    """
    key = (round(float(capital), 2), round(float(risk_pct), 4), limit)
    now = time.time()
    hit = _CACHE.get(key)
    if hit and now - hit[0] < _TTL:
        return hit[1]

    intel = E1.scan()
    regime = intel.get("regime", "NEUTRAL")
    names = _strategies_for(regime)

    setups = []

    # Long-side evaluations on bullish candidates (all regimes).
    for r in intel.get("bullish", [])[:20]:
        sym = r.get("sym")
        if not sym:
            continue
        df, _err = _bars(sym)
        if df is None:
            continue
        for name in names:
            s = _evaluate_one(sym, name, df, "LONG", capital, risk_pct)
            if s:
                s["sym"] = sym
                s["chg_pct"] = r.get("chg_pct", 0)
                s["regime"] = regime
                setups.append(s)

    # Short-side evaluations on bearish candidates (bearish + neutral regimes).
    if regime in ("BEARISH", "NEUTRAL"):
        for r in intel.get("bearish", [])[:20]:
            sym = r.get("sym")
            if not sym:
                continue
            df, _err = _bars(sym)
            if df is None:
                continue
            for name in names:
                s = _evaluate_one(sym, name, df, "SHORT", capital, risk_pct)
                if s:
                    s["sym"] = sym
                    s["chg_pct"] = r.get("chg_pct", 0)
                    s["regime"] = regime
                    setups.append(s)

    setups.sort(key=lambda x: x.get("quant_score", 0), reverse=True)
    result = {
        "regime": regime,
        "execution_mode": "MANUAL_ONLY",
        "evaluated": len(setups),
        "top": setups[:limit],
        "scanned_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    _CACHE[key] = (now, result)
    return result
