"""Stage 4 — Learning Engine: Backtesting, Performance Attribution, Setup Optimization & Calibration."""

from lab import swing_live as SW


def summary():
    try:
        sw = SW.summary()
        strats = sw.get("strategies", []) if isinstance(sw, dict) else []
    except Exception:
        strats = []
    top = next(iter(strats.values()), None) if isinstance(strats, dict) else (strats[0] if strats else None)
    return {
        "stage": 4,
        "name": "Learning Engine",
        "surviving_strategies": len(strats),
        "top_strategy": top,
    }
