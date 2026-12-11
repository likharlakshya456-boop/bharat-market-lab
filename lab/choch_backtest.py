"""Backtest the dashboard's Liquidity Sweep + Displacement + CHoCH strategy.

Runs the same rules the Intraday Lab shows (entry at the next 5-minute open, 0.8%
stop, 2R target, square-off at 15:15) over the Nifty 100 with the full Indian
round-trip cost model. Writes data/backtest_choch.json for /api/backtest/sweep-choch.

    python -m lab.choch_backtest            # download missing bars, then run
    python -m lab.choch_backtest --no-fetch # use whatever is cached
"""
import csv
import io
import json
import sys
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import bars as B
from . import engine as E
from . import strategies as S
from sm import market as M

OUT = B.ROOT.parent / "backtest_choch.json"
NIFTY100 = "https://nsearchives.nseindia.com/content/indices/ind_nifty100list.csv"


def universe():
    try:
        rows = list(csv.DictReader(io.StringIO(M.get(NIFTY100).decode(errors="ignore"))))
        syms = [r["Symbol"].strip() for r in rows if r.get("Symbol")]
        if len(syms) >= 90:
            return sorted(set(syms))
    except Exception as e:
        print(f"universe: {e}", flush=True)
    return sorted(B.universe())[:100]


def stats(net):
    net = np.asarray(net, float)
    if not len(net):
        return {}
    pos, neg = net[net > 0].sum(), -net[net < 0].sum()
    eq = np.cumsum(net)
    return {
        "trades": int(len(net)),
        "win_pct": round(float((net > 0).mean() * 100), 1),
        "avg_r": round(float(net.mean()), 3),
        "profit_factor": round(float(pos / neg), 2) if neg else None,
        "total_r": round(float(net.sum()), 1),
        "max_dd_r": round(float((eq - np.maximum.accumulate(eq)).min()), 1),
        "best_r": round(float(net.max()), 1),
        "worst_r": round(float(net.min()), 1),
    }


def build(trades):
    t = trades[trades.strat == "CHoCH sweep"].sort_values("ts").copy()
    if t.empty:
        return {"trades": 0, "generated_at": datetime.now(timezone.utc).isoformat()}

    t["net_r"] = t["rr2"].astype(float) - t["cost_r"].astype(float)
    net = t["net_r"].values
    s = stats(net)
    s["gross_avg_r"] = round(float(t["rr2"].mean()), 3)
    s["avg_cost_r"] = round(float(t["cost_r"].mean()), 3)

    # The dashboard only shows movers with |move| >= 1%; the planned R:R is ~1.9 for
    # every setup, so realized outcomes must never be used as a filter (look-ahead).
    filt = t[t["chg"].abs() >= 1.0]
    filt_short = filt[filt["side"] < 0]
    variants = {
        "all_signals": s,
        "dashboard_filter": {**stats(filt["net_r"].values),
                             "gross_avg_r": round(float(filt["rr2"].mean()), 3) if len(filt) else None,
                             "avg_cost_r": round(float(filt["cost_r"].mean()), 3) if len(filt) else None},
        "movers_short": {**stats(filt_short["net_r"].values),
                         "gross_avg_r": round(float(filt_short["rr2"].mean()), 3) if len(filt_short) else None,
                         "avg_cost_r": round(float(filt_short["cost_r"].mean()), 3) if len(filt_short) else None},
    }

    days = pd.to_datetime(t["ts"], unit="s").dt.date
    s["trading_days"] = int(days.nunique())
    s["trades_per_day"] = round(len(t) / max(1, days.nunique()), 2)
    s["period_from"] = str(pd.to_datetime(t["ts"].min(), unit="s").date())
    s["period_to"] = str(pd.to_datetime(t["ts"].max(), unit="s").date())
    s["return_at_1pct_risk"] = round(float(net.sum()), 1)
    s["max_dd_at_1pct_risk"] = round(float(s["max_dd_r"]), 1)

    by_side = []
    for side, g in t.groupby("side"):
        q = stats(g["net_r"].values)
        q["side"] = "LONG" if int(side) > 0 else "SHORT"
        by_side.append(q)

    per = []
    for sym, g in t.groupby("sym"):
        q = stats(g["net_r"].values)
        if q:
            q["sym"] = sym
            per.append(q)
    per.sort(key=lambda x: -x["total_r"])
    top = per[:8]
    bottom = [p for p in per if p["total_r"] < 0][-5:]

    curve = t.assign(day=days).groupby("day")["net_r"].sum().cumsum()
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "strategy": "Liquidity Sweep + Displacement + CHoCH",
        "timeframe": "5m",
        "universe": f"Nifty 100 stocks + NIFTY index ({t['sym'].nunique()} series traded)",
        "rules": "entry next 5m open, stop 0.8%, target 2R, square-off 15:15, max 1 long + 1 short per symbol/day",
        "costs": "brokerage + STT + exchange + SEBI + stamp + GST + slippage (lab.engine.cost_frac)",
        **s,
        "variants": variants,
        "by_side": by_side,
        "top_symbols": top,
        "worst_symbols": bottom,
        "equity_curve": [{"date": str(d), "r": round(float(v), 1)} for d, v in curve.items()],
        "caveats": [
            "Nifty 100 is today's list: survivorship and large-cap selection bias flatter the result.",
            "Yahoo 5-minute bars; fills assume next-bar open with the modelled slippage.",
            "Backtest is not a recommendation; execution stays manual.",
        ],
    }


def main():
    t0 = time.time()
    syms = ["NIFTY"] + universe()
    if "--no-fetch" not in sys.argv:
        print(f"downloading 5m/1d bars for {len(syms)} symbols...", flush=True)
        B.fetch_all(syms, tfs=("1d", "5m"), fresh_hours=12, log=lambda m: print("   " + m, flush=True))
    have = [s for s in syms if B.load(s, "5m") is not None]
    print(f"running CHoCH backtest on {len(have)} symbols...", flush=True)
    t = E.run_all(have, "5m", trends=("N",), procs=6, strategies={"CHoCH sweep": S.choch_sweep})
    print(f"{len(t)} simulated trades", flush=True)
    t.to_pickle(B.ROOT.parent / "trades_choch.pkl")
    out = build(t)
    OUT.write_text(json.dumps(out, indent=2))
    print(f"wrote {OUT} in {round((time.time() - t0) / 60, 1)} min", flush=True)
    print(json.dumps({k: out.get(k) for k in ("trades", "win_pct", "avg_r", "profit_factor",
                                              "total_r", "max_dd_r", "trading_days")}, indent=2), flush=True)


if __name__ == "__main__":
    main()
