"""Live evaluator for the Liquidity Sweep + Displacement + CHoCH strategy.

This exists so the table and the alert email use the EXACT rules the backtest
measured, instead of loose proxies:

  * sweep     : the last 3 completed 5m bars pierce the prior-day low (long) or
                high (short) by 0.05-1.5 ATR and the latest bar closes back
                through it (reclaim, not a breakout).
  * displacement: the latest completed bar's body is >= 1 ATR, >= 60% of its
                range, and closes in the top/bottom 35% of that range.
  * CHoCH     : the latest close crosses the last confirmed swing high (long)
                or low (short); swings need 2 bars either side (confirmed, causal).
  * stop      : 0.8% against the signal close; enter at the current price.

Rules are imported from lab.strategies.choch_sweep and lab.features so live and
backtest can never drift apart. Bars are true Yahoo 5m OHLCV, cached briefly.
"""
import time

import numpy as np
import pandas as pd

from engines import sweep_choch as SC
from lab import features as LF
from lab.strategies import choch_sweep as LAB_SIGNAL
from sm import feed as F
from sm import market as M

_TTL = 90.0
_CACHE = {}
_FAILED = {}
_SIG_CACHE = {}


def _bars(sym):
    """True 5m OHLCV for `sym`, session-filtered, with the forming bar dropped."""
    now = time.time()
    hit = _CACHE.get(sym)
    if hit and now - hit[0] < _TTL:
        return hit[1], None
    fail = _FAILED.get(sym)
    if fail and now - fail[0] < 300:
        return None, fail[1]
    # Honest upstream backoff: if Yahoo just asked us to slow down, do not hammer it.
    if now < (F.STATE.get("slow_until") or 0):
        return None, "upstream throttled (waiting)"
    try:
        df, _meta = F.candles(sym, "5m")
        if len(df) < 60:
            raise ValueError("not enough 5m bars")
        df = df.tz_convert("Asia/Kolkata")
        df = df[["open", "high", "low", "close", "volume"]]
        # regular session only (drop pre/post-market prints)
        mins = df.index.hour * 60 + df.index.minute
        df = df[(mins >= 555) & (mins <= 930)]
        if len(df) < 60:
            raise ValueError("not enough session bars")
        # during the session Yahoo includes the still-forming bar; only closed bars may signal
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


def _fvg3(df, side):
    """Direction-matched unfilled-ish 3-bar fair value gap on the last three bars."""
    if len(df) < 3:
        return None
    c1, c3 = df.iloc[-3], df.iloc[-1]
    if side == "LONG" and c1["high"] < c3["low"]:
        return {"dir": 1, "lo": round(float(c1["high"]), 2), "hi": round(float(c3["low"]), 2)}
    if side == "SHORT" and c1["low"] > c3["high"]:
        return {"dir": -1, "lo": round(float(c3["high"]), 2), "hi": round(float(c1["low"]), 2)}
    return None


def _vwap_ok(df, side):
    today = df[df.index.date == df.index[-1].date()]
    if len(today) == 0:
        return None
    tp = (today["high"] + today["low"] + today["close"]) / 3.0
    v = today["volume"].fillna(0)
    vwap = float((tp * v).sum() / v.sum()) if v.sum() > 0 else float(tp.mean())
    close = float(today["close"].iloc[-1])
    return (close > vwap) if side == "LONG" else (close < vwap)


def bars_are_stale(last_day, expected_day):
    """Error text when the newest bar predates the latest trading session."""
    if last_day < expected_day:
        return f"stale bars (last {last_day}, expected {expected_day})"
    return None


def evaluate(sym, entry, capital=100000.0, risk_pct=0.5):
    """Return setup dicts for every side that signalled on the last closed bar."""
    df, err = _bars(sym)
    if df is None:
        return [], err
    last_day = df.index[-1].date()
    stale = bars_are_stale(last_day, M.last_trading_day())
    if stale:
        return [], stale
    try:
        f = LF.build(df, None, 5, None, 1)
        fm = LF.build(LF.mirror(df), None, 5, None, -1)
    except Exception as e:
        return [], f"features: {e}"[:120]

    bar_stamp = int(df.index[-1].timestamp())
    cached = _SIG_CACHE.get(sym)
    if cached and cached[0] == bar_stamp:
        signals = cached[1]
    else:
        signals = []
        i = f["n"] - 1
        for side, g in (("LONG", f), ("SHORT", fm)):
            sig, stop = LAB_SIGNAL(g)
            if not bool(sig[i]) or not np.isfinite(stop[i]):
                continue
            signals.append({
                "side": side, "stop": float(abs(stop[i])),
                "fvg": _fvg3(df, side), "vwap_ok": _vwap_ok(df, side),
                "atr": round(float(g["atr"][i]), 3), "close": round(abs(float(g["c"][i])), 2),
            })
        _SIG_CACHE[sym] = (bar_stamp, signals)

    out = []
    for s in signals:
        side, stop_real = s["side"], s["stop"]
        px = float(entry or s["close"])
        if side == "LONG" and not (px > stop_real):
            continue
        if side == "SHORT" and not (px < stop_real):
            continue
        setup = SC.score_and_size(
            sym, side, px, stop_real,
            sweep=True, disp=True, choch=True,
            fvg=s["fvg"], vwap_ok=s["vwap_ok"], order_flow_ok=None,
            capital=capital, risk_pct=risk_pct,
            cost_per_share=max(0.05, round(px * 0.0005, 2)),
        )
        setup["atr"] = s["atr"]
        setup["signal_close"] = s["close"]
        out.append(setup)
    return out, None


def scan(rows, capital=100000.0, risk_pct=0.5, log=print):
    """Evaluate a list of feed rows in parallel. Returns (setups, errors)."""
    from concurrent.futures import ThreadPoolExecutor

    def work(r):
        sym = r.get("sym")
        if not sym:
            return [], None
        try:
            found, err = evaluate(sym, r.get("ltp") or r.get("price"), capital, risk_pct)
            return found, ({"sym": sym, "error": err} if err else None)
        except Exception as e:
            return [], {"sym": sym, "error": str(e)[:120]}

    setups, errors = [], []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for found, err in pool.map(work, rows):
            setups.extend(found)
            if err:
                errors.append(err)
    return setups, errors
