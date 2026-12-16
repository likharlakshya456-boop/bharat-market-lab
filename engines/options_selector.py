"""Best options setups from the live index option chains (MANUAL_ONLY).

Scope is deliberately INDEX options only. The public Upstox/NSE sources
reachable from this machine do not serve stock-option chains (verified: stock
underlyings return 0 expiries / "No data is present", NSE stock chain returns
an empty {}), so no stock-option setup is invented here. Ineligible underlyings
are reported in ``unavailable`` with the real reason instead of being faked.

Direction is taken from each index's own live spot change (real chain data),
then the existing institutional options engine scores the contract. Stale or
invalid chain snapshots are refused by that engine — they never produce a
setup here.
"""

from engines import options_engine as OE
from sm import option_chain as OC

DIRECTION_MIN_PCT = 0.1   # index must move at least this to pick a side confidently


def scan_options(capital=1000000.0, risk_pct=0.5, limit=10):
    """Return ranked, paper-ready index-option setups for the current tape."""
    setups = []
    unavailable = []
    for sym in sorted(OC.UNDERLYINGS):
        oc = OC.fetch(sym)
        if oc.get("error"):
            unavailable.append({"sym": sym, "reason": oc["error"]})
            continue
        pct = float(oc.get("pct") or 0)
        if pct > DIRECTION_MIN_PCT:
            dirs = ["CE"]
        elif pct < -DIRECTION_MIN_PCT:
            dirs = ["PE"]
        else:
            # Flat tape: show both sides scored, let the quant score decide.
            dirs = ["CE", "PE"]
        for d in dirs:
            r = OE.evaluate_option_trade(sym, d, capital=capital, risk_pct=risk_pct)
            if r.get("error"):
                unavailable.append({"sym": sym, "direction": d, "reason": r["error"]})
                continue
            if int(r.get("lots") or 0) < 1:
                continue
            setups.append({
                "sym": sym, "instrument": "option", "underlying": sym,
                "opt_type": d, "strike": r["strike"],
                "lot_size": r["lot_size"], "cost_per_lot": 60.0,
                "side": "BUY", "qty": r["lots"],
                "entry": r["entry_premium"], "sl": r["sl_premium"],
                "target": r["t2"], "t1": r["t1"], "t3": r["t3"],
                "quant_score": r["quant_score"], "net_rr": r["net_rr"],
                "max_loss": r["max_loss"], "edge": r["edge"],
                "spot": r["spot"], "pcr": r.get("pcr"),
                "spot_status": r.get("spot_status"),
                "snapshot_status": r.get("snapshot_status"),
                "regime": "BULLISH" if pct > 0 else ("BEARISH" if pct < 0 else "NEUTRAL"),
                "strategy": f"{sym} {d} {r['strike']}",
            })
    setups.sort(key=lambda x: (-x["quant_score"], x["max_loss"]))
    return {
        "execution_mode": "MANUAL_ONLY",
        "scope": "index_options_only",
        "evaluated": len(setups),
        "top": setups[:limit],
        "unavailable": unavailable,
        "note": "F&O stock-option chains are unavailable from reachable public sources; no stock option is fabricated.",
    }
