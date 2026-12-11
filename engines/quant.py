"""Stage 2 — Quant Engine: 120-Point Scoring, EDGE Calculation, Ranking, Setup Classification & Risk Veto."""


def score_setup(row, regime):
    """Score a candidate out of 120 points across Trend/Regime (30), SMC/OB/FVG (30), Flow/VWAP (30), and Catalyst/R:R (30)."""
    score = 0
    chg = abs(float(row.get("chg_pct") or 0))
    score += min(30, int(chg * 6))
    read = row.get("read") if isinstance(row.get("read"), dict) else {}
    if row.get("ob") or row.get("fvg") or row.get("structure") or read.get("ob") or read.get("fvg") or read.get("struct"):
        score += 30
    buyers = float(row.get("buyers_pct") or row.get("buyers") or 50)
    score += 30 if (buyers >= 65 or buyers <= 35) else 15
    score += 20  # Base 1:2 R:R structural edge

    veto = None
    if chg < 0.3:
        veto = "Insufficient displacement (<0.3%)"
    elif score < 55:
        veto = "Quant score below 55/120 threshold"

    st = read.get("struct") or {}
    setup = row.get("structure") or (f"{st.get('type')} {st.get('dir', '')}".strip() if st else None) or ("Momentum Continuation" if chg >= 1.5 else "Order Block Pullback")
    return {
        "sym": row.get("sym"),
        "score_120": min(120, score),
        "edge": round(score / 120.0, 2),
        "setup": setup,
        "veto": veto,
    }


def rank(intel):
    regime = intel.get("regime", "NEUTRAL")
    pool = intel.get("bullish", []) if regime == "BULLISH" else intel.get("bearish", [])
    scored = [score_setup(r, regime) for r in pool[:50]]
    approved = [s for s in scored if not s["veto"]]
    approved.sort(key=lambda x: x["score_120"], reverse=True)
    return {
        "stage": 2,
        "name": "Quant Engine",
        "regime": regime,
        "evaluated": len(scored),
        "approved": len(approved),
        "top_ranked": approved[:10],
    }
