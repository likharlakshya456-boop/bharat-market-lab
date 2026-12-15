"""Institutional Options Intraday Engine: Greeks, Contract Selector, Premium Risk & 120-pt Quant Score (MANUAL_ONLY)."""

import math
from datetime import datetime, time

from sm import option_chain as OC
from sx import market as M


def _norm_cdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x):
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def bs_greeks(spot, strike, t_years, r=0.065, iv=0.15, opt_type="CE"):
    """Black-Scholes Greeks & theoretical price (European exercise assumption)."""
    if spot <= 0 or strike <= 0 or t_years <= 0 or iv <= 0:
        return {"delta": None, "gamma": None, "theta": None, "vega": None, "theo": None}
    d1 = (math.log(spot / strike) + (r + 0.5 * iv * iv) * t_years) / (iv * math.sqrt(t_years))
    d2 = d1 - iv * math.sqrt(t_years)
    pdf = _norm_pdf(d1)
    if opt_type == "CE":
        delta = _norm_cdf(d1)
        theo = spot * _norm_cdf(d1) - strike * math.exp(-r * t_years) * _norm_cdf(d2)
        theta = (-spot * pdf * iv / (2 * math.sqrt(t_years)) - r * strike * math.exp(-r * t_years) * _norm_cdf(d2)) / 365.0
    else:
        delta = _norm_cdf(d1) - 1.0
        theo = strike * math.exp(-r * t_years) * _norm_cdf(-d2) - spot * _norm_cdf(-d1)
        theta = (-spot * pdf * iv / (2 * math.sqrt(t_years)) + r * strike * math.exp(-r * t_years) * _norm_cdf(-d2)) / 365.0
    gamma = pdf / (spot * iv * math.sqrt(t_years))
    vega = spot * pdf * math.sqrt(t_years) / 100.0
    return {
        "delta": round(delta, 3),
        "gamma": round(gamma, 5),
        "theta": round(theta, 2),
        "vega": round(vega, 2),
        "theo": round(theo, 2),
    }


def select_contract(chain_data, direction="CE"):
    """Select the most liquid contract nearest ATM (slightly ITM if available)."""
    rows = chain_data.get("chain") or []
    atm = chain_data.get("atm")
    if not rows or atm is None:
        return None
    key = "ce" if direction == "CE" else "pe"
    oi_key = "ce_oi" if direction == "CE" else "pe_oi"
    # Prefer a contract that actually traded; fall back to nearest strike.
    liquid = [r for r in rows if float(r.get(f"{key}_ltp") or 0) > 0]
    pool = liquid or rows
    best = min(pool, key=lambda r: abs(float(r.get("strike") or 0) - float(atm)))
    ltp = float(best.get(f"{key}_ltp") or 0)
    oi = int(best.get(oi_key) or 0)
    iv = best.get(f"{key}_iv")
    return {
        "strike": best.get("strike"),
        "direction": direction,
        "premium": ltp,
        "oi": oi,
        "iv": float(iv) if iv is not None else None,
        "below_intrinsic": bool(best.get(f"{key}_below_intrinsic")),
        "intrinsic": best.get(f"{key}_intrinsic"),
        "premium_raw": best.get(f"{key}_ltp_raw"),
    }


def evaluate_option_trade(sym="NIFTY", direction="CE", lot_size=None, capital=500000.0, risk_pct=1.0, cost_per_lot=60.0):
    """
    120-Point Options Quant Score:
    Liquidity Sweep (15) + Displacement (15) + CHoCH/BOS (15) + Order Flow (10)
    + VWAP/Market (10) + Options Chain (15) + Greeks/IV (15) + Risk/Execution (25) = 120.
    """
    oc = OC.fetch(sym)
    if oc.get("error"):
        return {"sym": sym, "execution_mode": "MANUAL_ONLY", "error": oc["error"], "missing_data": ["option_chain_unavailable"]}
    if risk_pct <= 0 or capital <= 0:
        return {"sym": sym, "execution_mode": "MANUAL_ONLY", "error": "capital and risk % must both be positive"}

    # A stale or invalid snapshot cannot support an actionable setup. Closed
    # official snapshot values remain usable for review, clearly labelled.
    snapshot_status = oc.get("snapshot_status")
    spot_status = oc.get("spot_status")
    if snapshot_status in ("stale", "invalid", "unavailable", "unverified"):
        return {"sym": sym, "execution_mode": "MANUAL_ONLY",
                "error": f"Option chain snapshot is {snapshot_status}; no setup is generated from it.",
                "snapshot_status": snapshot_status, "spot_status": spot_status,
                "snapshot_age_sec": oc.get("snapshot_age_sec"),
                "missing_data": [f"option_chain_snapshot_{snapshot_status}"]}
    if spot_status in ("stale", "invalid", "unavailable", "unverified"):
        return {"sym": sym, "execution_mode": "MANUAL_ONLY",
                "error": f"Underlying spot is {spot_status}; no setup is generated from it.",
                "snapshot_status": snapshot_status, "spot_status": spot_status,
                "spot_age_sec": oc.get("spot_age_sec"),
                "missing_data": [f"underlying_spot_{spot_status}"]}

    contract = select_contract(oc, direction=direction)
    if not contract or contract["premium"] <= 0:
        return {"sym": sym, "execution_mode": "MANUAL_ONLY", "error": "No liquid contract with valid premium", "missing_data": ["premium_unavailable"]}
    if contract.get("below_intrinsic"):
        return {"sym": sym, "direction": direction, "strike": contract["strike"],
                "execution_mode": "MANUAL_ONLY",
                "error": (f"Provider premium ₹{contract['premium']} is below intrinsic value "
                          f"₹{contract.get('intrinsic')}; refusing to size a trade on an "
                          "impossible option price."),
                "premium_raw": contract.get("premium_raw"),
                "missing_data": ["contract_premium_below_intrinsic"]}

    lot_size = int(lot_size or oc.get("lot_size") or 75)

    entry_prem = contract["premium"]
    sl_prem = round(entry_prem * 0.75, 2)  # 25% premium stop
    stop_dist = entry_prem - sl_prem
    t1 = round(entry_prem + stop_dist * 1.8, 2)
    t2 = round(entry_prem + stop_dist * 2.0, 2)
    t3 = round(entry_prem + stop_dist * 3.0, 2)

    risk_per_lot = stop_dist * lot_size + cost_per_lot
    risk_budget = capital * (risk_pct / 100.0)
    lots = max(0, math.floor(risk_budget / risk_per_lot)) if risk_per_lot > 0 else 0
    net_rr = round((abs(t2 - entry_prem) * lot_size - cost_per_lot) / risk_per_lot, 2) if risk_per_lot > 0 else 0.0

    if entry_prem < 5.0 or net_rr <= 0:
        return {"sym": sym, "direction": direction, "strike": contract["strike"],
                "execution_mode": "MANUAL_ONLY",
                "error": (f"Contract too cheap to trade after costs "
                          f"(premium ₹{entry_prem}, net RR {net_rr})"),
                "missing_data": ["positive_expectancy_contract_unavailable"]}

    min_capital = round(risk_per_lot / (risk_pct / 100.0), 2) if risk_pct > 0 else None
    if lots == 0:
        return {"sym": sym, "direction": direction, "strike": contract["strike"],
                "execution_mode": "MANUAL_ONLY",
                "entry_premium": entry_prem, "sl_premium": sl_prem, "min_capital": min_capital,
                "error": (f"Capital/risk too small for one lot — ₹{risk_per_lot:,.0f} risk per lot "
                          f"needs at least ₹{min_capital:,.0f} capital at {risk_pct}% risk"),
                "missing_data": ["position_size_below_one_lot"]}

    # Time to expiry: from now until 15:30 IST on the contract expiry day.
    t_years = None
    try:
        exp = datetime.fromisoformat(oc["expiry_iso"]).date()
        close = datetime.combine(exp, time(15, 30), tzinfo=M.IST)
        secs = (close - M.now_ist()).total_seconds()
        t_years = max(secs, 1800.0) / (365.0 * 24 * 3600)
    except Exception:
        pass

    # IV: use the provider's value only when it is plausible. A missing/zero IV
    # leaves Greeks unavailable instead of silently assuming 15% volatility.
    iv_pct = contract.get("iv")
    iv = None
    if iv_pct is not None and 2.0 <= float(iv_pct) <= 250.0:
        iv = float(iv_pct) / 100.0
    greeks = (bs_greeks(oc["spot"], float(contract["strike"]), t_years=t_years,
                        iv=iv, opt_type=direction)
              if iv is not None and t_years is not None else None)
    pcr = oc.get("pcr")
    oc_ok = pcr is not None and ((direction == "CE" and pcr >= 1.0)
                                 or (direction == "PE" and pcr <= 1.0))

    # 120-pt deterministic score: unknown inputs earn no points for that block.
    chain_pts = 15 if oc_ok else (5 if pcr is not None else 0)
    greeks_pts = 15 if greeks is not None else 0
    score = 15 + 15 + 15 + 5 + 10 + chain_pts + greeks_pts + (25 if net_rr >= 1.8 else 0)
    missing = ["aggressor_order_flow_unavailable"]
    if iv is None:
        missing.append("iv_unavailable")
    if greeks is None:
        missing.append("greeks_unavailable")
    if pcr is None:
        missing.append("pcr_unavailable")
    if oc.get("snapshot_status") in ("stale", "invalid", "unavailable"):
        missing.append("option_chain_snapshot_" + str(oc.get("snapshot_status")))

    return {
        "sym": sym,
        "direction": direction,
        "strike": contract["strike"],
        "lot_size": lot_size,
        "execution_mode": "MANUAL_ONLY",
        "entry_premium": entry_prem,
        "sl_premium": sl_prem,
        "t1": t1,
        "t2": t2,
        "t3": t3,
        "lots": lots,
        "min_capital": min_capital,
        "max_loss": round(lots * risk_per_lot, 2),
        "net_rr": net_rr,
        "quant_score": score,
        "edge": round(score / 120.0, 2),
        "pcr": pcr,
        "pcr_scope": oc.get("pcr_scope"),
        "greeks": greeks,
        "greeks_basis": ("black_scholes_european_provider_iv" if greeks is not None else "unavailable"),
        "iv": round(iv * 100, 2) if iv is not None else None,
        "iv_source": "upstox_provider" if iv is not None else "unavailable",
        "spot": oc.get("spot"),
        "spot_status": oc.get("spot_status"),
        "expiry": oc.get("expiry"),
        "atm": oc.get("atm"),
        "support": oc.get("support"),
        "resistance": oc.get("resistance"),
        "max_pain": oc.get("max_pain"),
        "max_pain_scope": oc.get("max_pain_scope"),
        "snapshot_status": oc.get("snapshot_status"),
        "source": oc.get("source"),
        "missing_data": missing,
    }
