"""Deep multi-factor screener for the paper book.

Reads the live smart-money snapshot (2,400+ names, Upstox-backed) and scores every
name on liquidity, structure, momentum, extension and *structural* risk/reward —
instead of the engine's fixed 0.8% stop + 1R/2R targets.

Output: ranked BUY and SHORT candidates that pass every hard filter, each with a
structure-based entry / stop / target and an honest position size.
"""

from __future__ import annotations
import json
import math
import urllib.request


# ----------------------------------------------------------------------------- filters
MIN_TURNOVER_CR = 5.0      # live turnover (cr) — only names with real volume right now
MIN_PRICE = 30.0           # no penny stocks; tick noise dominates sub-30
MIN_FFMC_CR = 500.0        # free-float mcap floor (cr) — tradeable size, no manipulation
MAX_ABS_PCT = 8.0          # extended moves mean-revert: the -11.2% short that lost the
                           # most in the first paper book was let in by the old 12% cap
MIN_MOVE_PCT = 0.6         # needs a real move to be an intraday signal
MIN_RR = 2.0               # structural reward:risk
MIN_ATR_PCT = 0.0035       # needs some range or stops are noise
MIN_BARS = 8
SWING_LOOK = 24


def _bars_ohlc(bars):
    out = []
    for b in bars or []:
        try:
            o, h, l, c = float(b[0]), float(b[1]), float(b[2]), float(b[3])
            if min(o, h, l, c) > 0:
                out.append((o, h, l, c))
        except (TypeError, ValueError, IndexError):
            continue
    return out


def _atr(bars, n=14):
    if len(bars) < 2:
        return 0.0
    trs = []
    for i in range(1, len(bars)):
        _, h, l, _ = bars[i]
        pc = bars[i - 1][3]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    trs = trs[-n:]
    return sum(trs) / len(trs) if trs else 0.0


def _rsi(closes, n=14):
    if len(closes) <= n:
        return 50.0
    gains = losses = 0.0
    for i in range(1, len(closes)):
        ch = closes[i] - closes[i - 1]
        if ch >= 0:
            gains += ch
        else:
            losses -= ch
    if losses == 0:
        return 100.0
    rs = (gains / n) / (losses / n)
    return 100 - 100 / (1 + rs)


def _swing(bars, look=20):
    seg = bars[-look:] if len(bars) >= look else bars
    lows = [b[2] for b in seg]
    highs = [b[1] for b in seg]
    return (min(lows) if lows else 0.0), (max(highs) if highs else 0.0)


def _round(x, step):
    if step <= 0:
        return round(x, 2)
    return round(round(x / step) * step, 2)


def analyse_row(r):
    """Return a scored analysis dict for one live row, or None if it fails a hard filter."""
    sym = r.get("sym")
    ltp = float(r.get("ltp") or 0)
    pct = float(r.get("chg_pct") or r.get("pct") or 0)
    turnover = float(r.get("value_cr") or 0)
    ffmc = float(r.get("ffmc") or 0) / 1e7  # to crore
    if not sym or ltp <= 0:
        return None

    # ---- hard filters
    fails = []
    if turnover < MIN_TURNOVER_CR:
        fails.append(f"turnover {turnover:.1f}cr<{MIN_TURNOVER_CR}")
    if ltp < MIN_PRICE:
        fails.append(f"price {ltp}<{MIN_PRICE}")
    if ffmc < MIN_FFMC_CR:
        fails.append(f"ffmc {ffmc:.0f}cr<{MIN_FFMC_CR}")
    if abs(pct) > MAX_ABS_PCT:
        fails.append(f"overextended {pct:+.1f}%")
    if abs(pct) < MIN_MOVE_PCT:
        fails.append(f"flat {pct:+.1f}%")
    if fails:
        return {"sym": sym, "reject": fails}

    bars = _bars_ohlc(r.get("bars"))
    if len(bars) < MIN_BARS:
        return {"sym": sym, "reject": ["no intraday bars"]}
    closes = [b[3] for b in bars]
    atr = _atr(bars)
    atr_pct = atr / ltp if ltp else 0
    if atr_pct < MIN_ATR_PCT:
        return {"sym": sym, "reject": [f"ATR {atr_pct*100:.2f}% too tight"]}
    rsi = _rsi(closes)
    swing_lo, swing_hi = _swing(bars, SWING_LOOK)
    pdh = float(r.get("pdh") or 0)
    pdl = float(r.get("pdl") or 0)
    liq = r.get("liq") or []
    read = r.get("read") or {}
    st = read.get("struct") or {}
    ob = read.get("ob") or {}
    struct_dir = st.get("dir")
    struct_type = st.get("type")
    # position inside the intraday swing: 0 = at low, 1 = at high
    swing_pos = ((ltp - swing_lo) / (swing_hi - swing_lo)) if swing_hi > swing_lo else 0.5

    # ---- decide side from the move, then require *price position* confirmation.
    # A long must sit in the upper half of its swing (buying strength, not a falling
    # knife); a short must sit in the lower half. This is the real filter that kills
    # the mechanical "buy any green / short any red" behaviour.
    want = "BUY" if pct > 0 else "SHORT"
    notes = []
    if want == "BUY":
        if swing_pos < 0.45:
            return {"sym": sym, "reject": [f"green but low in swing ({swing_pos:.0%}) - fading"]}
        if rsi >= 90:
            return {"sym": sym, "reject": [f"RSI {rsi:.0f} exhaustion"]}
        # structural stop: below OB low / swing low / PDL, whichever nearest-but-below,
        # never tighter than 0.6*ATR (noise) nor wider than 4% (bad R:R).
        cands = [swing_lo]
        if ob.get("lo"):
            cands.append(float(ob["lo"]))
        if pdl and pdl < ltp:
            cands.append(pdl)
        stop = max([c for c in cands if 0 < c < ltp] or [ltp - atr * 1.5])
        floor = ltp - max(atr * 0.6, ltp * 0.004)
        stop = min(stop, floor)
        entry = ltp
        risk = entry - stop
        if risk <= 0:
            return {"sym": sym, "reject": ["no stop below"]}
        target = entry + 2 * risk
        if risk / entry > 0.04:
            return {"sym": sym, "reject": [f"stop {risk/entry*100:.1f}% too wide"]}
        rr = (target - entry) / risk
    else:
        if swing_pos > 0.55:
            return {"sym": sym, "reject": [f"red but high in swing ({swing_pos:.0%}) - bouncing"]}
        if rsi <= 10:
            return {"sym": sym, "reject": [f"RSI {rsi:.0f} exhaustion"]}
        cands = [swing_hi]
        if ob.get("hi"):
            cands.append(float(ob["hi"]))
        if pdh and pdh > ltp:
            cands.append(pdh)
        stop = min([c for c in cands if c > ltp] or [ltp + atr * 1.5])
        ceil = ltp + max(atr * 0.6, ltp * 0.004)
        stop = max(stop, ceil)
        entry = ltp
        risk = stop - entry
        if risk <= 0:
            return {"sym": sym, "reject": ["no stop above"]}
        target = entry - 2 * risk
        if target <= 0:
            return {"sym": sym, "reject": ["target below zero"]}
        if risk / entry > 0.04:
            return {"sym": sym, "reject": [f"stop {risk/entry*100:.1f}% too wide"]}
        rr = (entry - target) / risk

    if rr < MIN_RR:
        return {"sym": sym, "reject": [f"R:R {rr:.1f}<{MIN_RR}"]}

    # ---- score 0..100
    score = 0.0
    score += min(turnover / 50.0, 1.0) * 20          # liquidity up to 20
    score += min(math.log10(max(ffmc, 1)) / 4, 1.0) * 10  # size up to 10
    # Momentum peaks around a moderate 4% move and FADES beyond it. The old
    # formula saturated at 6%, so a -11.2% extension scored the full 15 points
    # and topped the book — then stopped out. Reward participation, not exhaustion.
    move = abs(pct)
    score += (move / 4.0 * 15.0) if move <= 4.0 else max(0.0, 15.0 - (move - 4.0) * 4.0)
    # structure quality
    if struct_type in ("CHoCH", "BOS"):
        score += 12
    if ob:
        score += 8 if ob.get("tested") else 5
    if read.get("fvg"):
        score += 5
    # breakout confirmation
    if "PDH" in liq and want == "BUY":
        score += 10
    if "PDL" in liq and want == "SHORT":
        score += 10
    # R:R quality
    score += min(rr / 4.0, 1.0) * 20                 # up to 20
    # trend alignment bonus / penalty
    if want == "BUY" and st.get("dir") == "bull":
        score += 8
    if want == "SHORT" and st.get("dir") == "bear":
        score += 8
    # avoid exhausted tape
    if want == "BUY" and rsi > 80:
        score -= 8
    if want == "SHORT" and rsi < 20:
        score -= 8

    return {
        "sym": sym,
        "name": r.get("name") or sym,
        "sector": r.get("sector") or "?",
        "side": want,
        "entry": round(entry, 2),
        "stop": round(stop, 2),
        "target": round(target, 2),
        "risk_pct": round(risk / entry * 100, 2),
        "rr": round(rr, 2),
        "pct": round(pct, 2),
        "turnover_cr": round(turnover, 1),
        "ffmc_cr": round(ffmc, 0),
        "rsi": round(rsi, 1),
        "atr_pct": round(atr_pct * 100, 2),
        "struct": f"{struct_type}/{struct_dir}",
        "liq": ",".join(liq) if liq else "",
        "score": round(score, 1),
        "notes": notes,
    }


def screen(min_score=55.0):
    with urllib.request.urlopen("http://localhost:8810/api/sm/live?paths=0", timeout=90) as r:
        snap = json.load(r)
    stocks = snap.get("stocks") or []
    buys, shorts = [], []
    for row in stocks:
        a = analyse_row(row)
        if not a or a.get("reject"):
            continue
        if a["score"] < min_score:
            continue
        (buys if a["side"] == "BUY" else shorts).append(a)
    buys.sort(key=lambda x: x["score"], reverse=True)
    shorts.sort(key=lambda x: x["score"], reverse=True)
    return {"time": snap.get("time"), "universe": len(stocks), "buys": buys, "shorts": shorts}


if __name__ == "__main__":
    out = screen()
    print(f"universe {out['universe']}  time {out['time']}")
    for label, rows in (("BUY", out["buys"]), ("SHORT", out["shorts"])):
        print(f"\n=== {label} — {len(rows)} pass ===")
        for a in rows[:25]:
            print(f"{a['score']:>5} {a['sym']:<12} {a['side']:<5} entry {a['entry']:>9} sl {a['stop']:>9} tgt {a['target']:>9} "
                  f"R:R {a['rr']:>4} risk {a['risk_pct']:>4}% chg {a['pct']:>6}% turn {a['turnover_cr']:>6}cr "
                  f"RSI {a['rsi']:>5} {a['struct']:<12} [{a['sector']}]")
