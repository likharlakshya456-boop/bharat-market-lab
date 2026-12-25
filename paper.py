"""Paper Trading & Autonomous Order Block Agent engine for Bharat Market Lab."""

import json
import threading
import time
import uuid
from pathlib import Path

from sm import feed as F
from sm import option_chain as OC
from sx import market as M
from sx import news as N

LOCK = threading.Lock()
STATE_FILE = M.DATA / "paper_portfolio.json"
DEFAULT_CAPITAL = 1000000.0   # Rs10L — funds index-option lots & multi-leg spreads (up to 100% capital)
ALLOWED_INDICES = frozenset(OC.UNDERLYINGS.keys())
DEFAULT_MAX_DAILY_LOSS_PCT = 3.0
DEFAULT_MAX_OPEN_POSITIONS = 8


def allowed_universe():
    """Set of permitted paper-trading symbols: supported Indices ONLY (no stocks)."""
    return ALLOWED_INDICES


def _extract_index_root(sym, instrument="option", underlying=None):
    """Extract canonical index symbol (e.g. 'NIFTY 25850 CE' -> 'NIFTY')."""
    if underlying:
        return str(underlying).upper().strip()
    raw = str(sym or "").upper().strip()
    if not raw:
        return ""
    return raw.split()[0]


def is_allowed_symbol(sym, instrument="option", underlying=None):
    """Paper trading is strictly Index Options Only (CE/PE on NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX, BANKEX)."""
    inst = str(instrument or "").lower().strip()
    if inst != "option":
        return False, (
            "Paper trading is strictly Index Options Only (CE/PE) — "
            "cash/spot equities and individual stocks are disabled."
        )
    target = _extract_index_root(sym, instrument=instrument, underlying=underlying)
    if not target:
        return False, "Index symbol is required."
    if target in ALLOWED_INDICES:
        return True, None
    idx_list = ", ".join(sorted(ALLOWED_INDICES))
    return False, (
        f"{target} is not a supported index. Paper trading is strictly Index Options Only "
        f"({idx_list}) — individual stocks are disabled."
    )


def position_notional(p):
    """Capital deployed in one open paper position (rupees)."""
    try:
        entry = float(p.get("entry") or 0)
        qty = float(p.get("qty") or 0)
        if p.get("instrument") == "option":
            return round(entry * qty * float(p.get("lot_size") or 1) + qty * float(p.get("cost_per_lot") or 0), 2)
        return round(entry * qty, 2)
    except Exception:
        return 0.0


def deployed_capital(state):
    return round(sum(position_notional(p) for p in state.get("positions", [])), 2)


def available_capital(state):
    return round(max(0.0, float(state.get("cash", 0)) - deployed_capital(state)), 2)


def daily_pnl_guardrail(state, positions_with_mtm=None, max_daily_loss_pct=DEFAULT_MAX_DAILY_LOSS_PCT):
    """Compute today's realised + unrealised P&L and check the daily loss circuit breaker."""
    today_str = M.now_ist().date().isoformat()
    initial = float(state.get("initial_capital") or DEFAULT_CAPITAL)
    realised_today = sum(
        float(t.get("realised_pnl") or 0.0)
        for t in state.get("closed_trades", [])
        if str(t.get("closed_at") or "").startswith(today_str)
    )
    if positions_with_mtm is not None:
        unrealised = sum(float(p.get("unrealised_pnl") or 0.0) for p in positions_with_mtm)
    else:
        unrealised = 0.0
    daily_pnl = round(realised_today + unrealised, 2)
    limit_rs = round(initial * (float(max_daily_loss_pct) / 100.0), 2)
    tripped = daily_pnl <= -limit_rs if limit_rs > 0 else False
    remaining_rs = round(max(0.0, limit_rs + daily_pnl), 2)
    return {
        "date_ist": today_str,
        "max_daily_loss_pct": float(max_daily_loss_pct),
        "limit_rs": limit_rs,
        "realised_today": round(realised_today, 2),
        "unrealised_now": round(unrealised, 2),
        "daily_pnl": daily_pnl,
        "remaining_rs": remaining_rs,
        "tripped": tripped,
    }


def index_analytics(closed_trades):
    """Aggregate closed-trade performance by Index, Option Type (CE/PE), and Strategy."""
    by_index = {}
    by_opt_type = {"CE": {"trades": 0, "wins": 0, "pnl": 0.0}, "PE": {"trades": 0, "wins": 0, "pnl": 0.0}}
    by_strategy = {}
    for t in closed_trades or []:
        und = _extract_index_root(t.get("sym"), instrument=t.get("instrument", "option"), underlying=t.get("underlying"))
        if not und:
            und = "OTHER"
        pnl = float(t.get("realised_pnl") or 0.0)
        win = 1 if pnl > 0 else 0

        bi = by_index.setdefault(und, {"index": und, "trades": 0, "wins": 0, "losses": 0, "pnl": 0.0})
        bi["trades"] += 1
        bi["wins"] += win
        if pnl < 0:
            bi["losses"] += 1
        bi["pnl"] = round(bi["pnl"] + pnl, 2)

        ot = str(t.get("opt_type") or "").upper()
        if ot in by_opt_type:
            by_opt_type[ot]["trades"] += 1
            by_opt_type[ot]["wins"] += win
            by_opt_type[ot]["pnl"] = round(by_opt_type[ot]["pnl"] + pnl, 2)

        strat = str(t.get("strategy_name") or ("SINGLE_OPTION" if t.get("instrument") == "option" else "INDEX_SPOT"))
        bs = by_strategy.setdefault(strat, {"strategy": strat, "trades": 0, "wins": 0, "pnl": 0.0})
        bs["trades"] += 1
        bs["wins"] += win
        bs["pnl"] = round(bs["pnl"] + pnl, 2)

    index_rows = []
    for k in sorted(by_index.keys()):
        row = by_index[k]
        row["win_rate"] = round(100.0 * row["wins"] / row["trades"], 1) if row["trades"] else 0.0
        index_rows.append(row)

    for ot, row in by_opt_type.items():
        row["win_rate"] = round(100.0 * row["wins"] / row["trades"], 1) if row["trades"] else 0.0

    strat_rows = []
    for k, row in sorted(by_strategy.items(), key=lambda x: -x[1]["trades"]):
        row["win_rate"] = round(100.0 * row["wins"] / row["trades"], 1) if row["trades"] else 0.0
        strat_rows.append(row)

    return {
        "by_index": index_rows,
        "by_opt_type": by_opt_type,
        "by_strategy": strat_rows,
    }


def _notify_event(title, body):
    """Best-effort Telegram/Email alert for paper-trading automation events (safe no-op if unconfigured)."""
    try:
        from sm import alerts as AL
        if AL.telegram_configured():
            AL.send_telegram(f"{title}\n{body}")
        if AL.configured():
            AL.send(title, body)
    except Exception:
        pass


def pre_market_check():
    """Health and readiness check for Index-Only paper trading (indices, live quote, option chain, learning)."""
    checks = {}
    checks["index_universe"] = {
        "ok": len(ALLOWED_INDICES) >= 5,
        "count": len(ALLOWED_INDICES),
        "indices": sorted(ALLOWED_INDICES),
    }
    try:
        q = F.quote("NIFTY")
        ltp = float((q or {}).get("ltp") or 0)
        checks["live_quote"] = {"ok": ltp > 0, "symbol": "NIFTY", "ltp": round(ltp, 2) if ltp > 0 else None, "status": (q or {}).get("status")}
    except Exception as e:
        checks["live_quote"] = {"ok": False, "symbol": "NIFTY", "error": str(e)[:120]}
    try:
        oc = OC.fetch("NIFTY")
        ok_oc = bool(oc and not oc.get("error") and (oc.get("chain") or []))
        checks["option_chain"] = {"ok": ok_oc, "strikes": len((oc or {}).get("chain") or [])}
    except Exception as e:
        checks["option_chain"] = {"ok": False, "error": str(e)[:120]}
    ls = _learning_status()
    checks["self_learning"] = {
        "ok": bool(ls.get("enabled")),
        "reviewed": int(ls.get("total_reviewed") or 0),
        "active_guardrails": len(ls.get("blocked_rules") or []),
    }
    all_ok = all(v.get("ok") for v in checks.values())
    return {
        "ok": all_ok,
        "status": "ready" if all_ok else "degraded",
        "universe_policy": "INDEX_OPTIONS_ONLY",
        "market_status": M.market_status(),
        "data_dir": str(M.DATA),
        "checked_at": M.now_ist().strftime("%Y-%m-%d %H:%M:%S"),
        "checks": checks,
    }

def _learning_status():
    try:
        from engines import learning as E4
        return E4.paper_learning_status()
    except Exception:
        return {"enabled": False}


def _record_lesson(closed):
    try:
        from engines import learning as E4
        return E4.record_trade_lesson(closed)
    except Exception:
        return None


def _adaptive_params():
    try:
        from engines import learning as E4
        return E4.get_adaptive_params()
    except Exception:
        return {"entry_start_ist": "09:25", "entry_end_ist": "15:10", "stop_pct": 0.8, "max_chase_pct": 4.5}


def _default_state():
    return {
        "initial_capital": DEFAULT_CAPITAL,
        "cash": DEFAULT_CAPITAL,
        "positions": [],
        "closed_trades": [],
        "agent_log": [],
    }


def _load():
    M.DATA.mkdir(parents=True, exist_ok=True)
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except Exception:
            pass
    return _default_state()


def _save(state):
    M.DATA.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2, default=str))


def _option_mark(pos):
    """Live option premium and its basis.

    Returns (premium, basis). Uses the chain LTP at the stored strike when that
    strike is in the returned window; otherwise the computable intrinsic value
    against live spot; otherwise the entry premium (labelled, never guessed up).
    """
    underlying = pos.get("underlying") or pos.get("sym")
    opt_type = pos.get("opt_type") or "CE"
    strike = float(pos.get("strike") or 0)
    entry = float(pos.get("entry") or 0)
    try:
        oc = OC.fetch(underlying)
        if not oc.get("error"):
            key = "ce_ltp" if opt_type == "CE" else "pe_ltp"
            for r in (oc.get("chain") or []):
                if float(r.get("strike") or 0) == strike and r.get(key):
                    return float(r[key]), "chain_ltp"
            spot = float(oc.get("spot") or 0)
            if spot > 0 and strike > 0:
                intrinsic = max(0.0, spot - strike) if opt_type == "CE" else max(0.0, strike - spot)
                if intrinsic > 0:
                    return round(intrinsic, 2), "intrinsic_floor"
    except Exception:
        pass
    return entry, "entry_fallback"


def _quote_meta(sym, fallback=0.0):
    """Live equity quote plus freshness/status (never fakes a live price)."""
    try:
        q = F.quote(sym)
        if q and isinstance(q, dict) and q.get("ltp") is not None:
            ltp = float(q["ltp"])
            return {
                "ltp": ltp, "basis": "quote",
                "status": q.get("status") or ("live" if q.get("is_live") else "delayed"),
                "age_sec": q.get("age_sec"), "source": q.get("source"),
            }
    except Exception:
        pass
    fb = float(fallback or 0)
    return {"ltp": fb, "basis": "entry_fallback", "status": "unavailable", "age_sec": None, "source": None}


def _live_price(sym, fallback, pos=None):
    if pos and pos.get("instrument") == "option":
        return _option_mark(pos)[0]
    return _quote_meta(sym, fallback)["ltp"]


def position_risk(p):
    """Stop-risk in rupees, option-aware (lots x lot size)."""
    try:
        per_unit = abs(float(p["entry"]) - float(p["sl"])) if p.get("sl") else 0.0
        qty = float(p.get("qty") or 0)
        if p.get("instrument") == "option":
            return per_unit * qty * float(p.get("lot_size") or 1) + qty * float(p.get("cost_per_lot") or 0)
        return per_unit * qty
    except Exception:
        return 0.0


def _position_mark(pos):
    """Mark a position to a live price and report basis/freshness (honest, never guessed)."""
    entry = float(pos.get("entry") or 0)
    if pos.get("instrument") == "option":
        ltp, basis = _option_mark(pos)
        age = None
        status = "stale" if basis == "entry_fallback" else "live"
        try:
            oc = OC.fetch(pos.get("underlying") or pos.get("sym"))
            if not oc.get("error"):
                age = oc.get("age_sec")
                status = oc.get("snapshot_status") or status
        except Exception:
            pass
        return ltp, basis, status, age
    meta = _quote_meta(pos.get("sym"), entry)
    return meta["ltp"], meta["basis"], meta["status"], meta.get("age_sec")


def get_portfolio():
    with LOCK:
        state = _load()
        positions = []
        total_unrealised = 0.0
        for p in state.get("positions", []):
            ltp, basis, status, age = _position_mark(p)
            qty = float(p["qty"])
            entry = float(p["entry"])
            if p.get("instrument") == "option":
                mult = qty * float(p.get("lot_size") or 1)
                pnl = (ltp - entry) * mult if p["side"] == "BUY" else (entry - ltp) * mult
                pnl -= qty * float(p.get("cost_per_lot") or 0)
            else:
                pnl = (ltp - entry) * qty if p["side"] == "BUY" else (entry - ltp) * qty
            total_unrealised += pnl
            risk = position_risk(p)
            reward = (abs(float(p["target"]) - entry) * (qty * float(p.get("lot_size") or 1) if p.get("instrument") == "option" else qty)) if p.get("target") else 0.0
            rr = round(reward / risk, 2) if risk > 0 and reward > 0 else None
            positions.append({
                **p,
                "ltp": round(ltp, 2),
                "unrealised_pnl": round(pnl, 2),
                "mark_basis": basis,
                "mark_status": status,
                "mark_age_sec": age,
                "risk_rs": round(risk, 2),
                "rr": rr,
            })
        deployed = deployed_capital(state)
        avail = available_capital(state)
        initial_cap = float(state.get("initial_capital") or DEFAULT_CAPITAL)
        util_pct = round(100.0 * deployed / initial_cap, 1) if initial_cap > 0 else 0.0
        guard = daily_pnl_guardrail(state, positions)
        return {
            "initial_capital": state["initial_capital"],
            "cash": round(state["cash"], 2),
            "deployed_capital": deployed,
            "available_capital": avail,
            "capital_utilization_pct": util_pct,
            "unrealised_pnl": round(total_unrealised, 2),
            "equity": round(state["cash"] + total_unrealised, 2),
            "universe_policy": "INDEX_OPTIONS_ONLY",
            "allowed_indices": sorted(ALLOWED_INDICES),
            "full_capital_enabled": True,
            "risk_guardrail": guard,
            "index_analytics": index_analytics(state.get("closed_trades", [])),
            "positions": positions,
            "closed_trades": state.get("closed_trades", [])[-50:],
            "agent_log": state.get("agent_log", [])[-20:],
            "daily_rule": daily_trade_status(state),
            "learning": _learning_status(),
        }


def place_order(sym, side, qty, entry=None, sl=None, target=None, reason="Manual",
                instrument="option", underlying=None, opt_type=None, strike=None,
                lot_size=None, cost_per_lot=0.0, strategy_group=None, strategy_name=None):
    sym = str(sym).upper().strip()
    side = str(side).upper().strip()
    if side not in {"BUY", "SHORT"}:
        return {"error": "side must be BUY or SHORT"}
    qty = int(qty)
    if qty <= 0:
        return {"error": "qty must be positive"}
    allowed, reason_err = is_allowed_symbol(sym, instrument=instrument, underlying=underlying)
    if not allowed:
        return {"error": reason_err}

    with LOCK:
        state = _load()
        if instrument != "option":
            if entry is not None and float(entry) > 0:
                price = float(entry)
                fill_basis, fill_status = "manual_entry", "manual"
            else:
                meta = _quote_meta(sym, 0)
                if meta.get("ltp", 0) <= 0:
                    return {"error": f"Could not determine a live price for {sym}"}
                # Honest fill: without a user-given entry, use the live quote (never a stale guess).
                if meta.get("status") not in {"fresh", "live", "delayed", "closed"}:
                    return {"error": f"No live price for {sym} (status {meta.get('status')}); enter a price manually."}
                price = float(meta["ltp"])
                fill_basis, fill_status = "live_quote", meta.get("status")
        else:
            und = _extract_index_root(sym, instrument="option", underlying=underlying)
            ot = str(opt_type or "CE").upper().strip()
            if ot not in {"CE", "PE"}:
                return {"error": "opt_type must be CE or PE"}
            st_val = float(strike or 0)
            if not lot_size or int(lot_size) <= 0:
                lot_size = (OC.UNDERLYINGS.get(und) or (None, None, 1))[2]
            if entry is not None and float(entry) > 0:
                price = float(entry)
                fill_basis, fill_status = "manual_entry", "manual"
            else:
                if st_val <= 0:
                    return {"error": "Strike is required for option orders"}
                ltp, basis = _option_mark({
                    "underlying": und, "sym": sym, "opt_type": ot,
                    "strike": st_val, "entry": 0.0,
                })
                if basis != "chain_ltp" or ltp <= 0:
                    return {"error": f"Live option chain LTP unavailable for {und} {int(st_val)} {ot}; enter premium manually."}
                price = float(ltp)
                fill_basis, fill_status = "chain_ltp", "live"
        avail = available_capital(state)
        extra_cost = qty * float(cost_per_lot or 0) if instrument == "option" else 0.0
        notional = round(price * qty * (float(lot_size or 1) if instrument == "option" else 1) + extra_cost, 2)
        if notional > avail + 0.01:
            return {"error": f"Not enough paper cash: need ₹{notional:,.2f}, available ₹{avail:,.2f}"}
        sl_val = round(float(sl), 2) if sl else None
        pos = {
            "id": str(uuid.uuid4())[:8],
            "sym": sym,
            "side": side,
            "qty": qty,
            "entry": round(price, 2),
            "sl": sl_val,
            "initial_sl": sl_val,
            "target": round(float(target), 2) if target else None,
            "reason": reason,
            "opened_at": M.now_ist().strftime("%Y-%m-%d %H:%M:%S"),
            "fill_basis": fill_basis,
            "fill_status": fill_status,
        }
        if instrument == "option":
            pos.update(instrument="option", underlying=und, opt_type=ot,
                       strike=st_val, lot_size=int(lot_size or 1),
                       cost_per_lot=float(cost_per_lot or 0))
        if strategy_group:
            pos["strategy_group"] = str(strategy_group)
        if strategy_name:
            pos["strategy_name"] = str(strategy_name)
        state["positions"].append(pos)
        _save(state)
        return {"ok": True, "position": pos}


def place_strategy_order(underlying, strategy_name, legs, reason=None):
    """Execute a multi-leg Index Option spread/strategy atomically (all legs validated before saving)."""
    und = str(underlying or "").upper().strip()
    ok_idx, err_idx = is_allowed_symbol(und, instrument="option", underlying=und)
    if not ok_idx:
        return {"error": err_idx}
    if not isinstance(legs, list) or len(legs) < 2:
        return {"error": "A multi-leg index strategy requires at least 2 option legs."}
    if len(legs) > 6:
        return {"error": "Maximum 6 legs allowed per index strategy."}

    strat_label = str(strategy_name or "INDEX_SPREAD").upper().strip()[:40]
    group_id = "SP-" + str(uuid.uuid4())[:6].upper()
    default_lot = (OC.UNDERLYINGS.get(und) or (None, None, 1))[2]
    reason_txt = str(reason or f"{strat_label} ({und})").strip()

    with LOCK:
        state = _load()
        avail = available_capital(state)
        staged = []
        total_notional = 0.0
        now_str = M.now_ist().strftime("%Y-%m-%d %H:%M:%S")
        for idx, leg in enumerate(legs, 1):
            side = str(leg.get("side") or "BUY").upper().strip()
            if side not in {"BUY", "SHORT"}:
                return {"error": f"Leg {idx}: side must be BUY or SHORT"}
            ot = str(leg.get("opt_type") or "CE").upper().strip()
            if ot not in {"CE", "PE"}:
                return {"error": f"Leg {idx}: opt_type must be CE or PE"}
            strike = float(leg.get("strike") or 0)
            if strike <= 0:
                return {"error": f"Leg {idx}: valid strike is required"}
            lots = int(leg.get("qty") or leg.get("lots") or 1)
            if lots <= 0:
                return {"error": f"Leg {idx}: lots must be positive"}
            lot_sz = int(leg.get("lot_size") or default_lot or 1)
            cpl = float(leg.get("cost_per_lot") or 0.0)
            sym = f"{und} {int(strike) if strike == int(strike) else strike} {ot}"
            if leg.get("entry") is not None and float(leg.get("entry") or 0) > 0:
                price = float(leg["entry"])
                fill_basis, fill_status = "manual_entry", "manual"
            else:
                ltp, basis = _option_mark({
                    "underlying": und, "sym": sym, "opt_type": ot,
                    "strike": strike, "entry": 0.0,
                })
                if basis != "chain_ltp" or ltp <= 0:
                    return {"error": f"Leg {idx} ({sym}): live option chain LTP unavailable; enter premium manually."}
                price = float(ltp)
                fill_basis, fill_status = "chain_ltp", "live"
            leg_notional = round(price * lots * lot_sz + lots * cpl, 2)
            total_notional = round(total_notional + leg_notional, 2)
            sl_val = round(float(leg["sl"]), 2) if leg.get("sl") else None
            tgt_val = round(float(leg["target"]), 2) if leg.get("target") else None
            staged.append({
                "id": str(uuid.uuid4())[:8],
                "sym": sym,
                "side": side,
                "qty": lots,
                "entry": round(price, 2),
                "sl": sl_val,
                "initial_sl": sl_val,
                "target": tgt_val,
                "reason": reason_txt,
                "opened_at": now_str,
                "fill_basis": fill_basis,
                "fill_status": fill_status,
                "instrument": "option",
                "underlying": und,
                "opt_type": ot,
                "strike": strike,
                "lot_size": lot_sz,
                "cost_per_lot": cpl,
                "strategy_group": group_id,
                "strategy_name": strat_label,
            })

        if total_notional > avail + 0.01:
            return {"error": f"Not enough paper cash for {strat_label}: need ₹{total_notional:,.2f}, available ₹{avail:,.2f}"}
        state["positions"].extend(staged)
        _save(state)
        return {
            "ok": True,
            "strategy_group": group_id,
            "strategy_name": strat_label,
            "underlying": und,
            "total_notional": total_notional,
            "positions": staged,
        }


def update_position_risk(pos_id, sl=None, target=None):
    """Modify Stop-Loss and/or Target on an open paper position without closing it."""
    with LOCK:
        state = _load()
        pos = next((p for p in state.get("positions", []) if p.get("id") == pos_id), None)
        if pos is None:
            return {"error": "Position not found"}
        if sl is not None:
            pos["sl"] = round(float(sl), 2) if float(sl) > 0 else None
            if pos.get("initial_sl") is None and pos["sl"] is not None:
                pos["initial_sl"] = pos["sl"]
        if target is not None:
            pos["target"] = round(float(target), 2) if float(target) > 0 else None
        _save(state)
        return {"ok": True, "position": pos}


def close_strategy_group(group_id, close_reason="Spread Closed"):
    """Close all open legs belonging to a multi-leg strategy group at current live marks."""
    gid = str(group_id or "").strip()
    if not gid:
        return {"error": "strategy_group is required"}
    state = _load()
    leg_ids = [p["id"] for p in state.get("positions", []) if p.get("strategy_group") == gid]
    if not leg_ids:
        return {"error": f"No open legs found for strategy group {gid}"}
    closed = []
    total_pnl = 0.0
    for pid in leg_ids:
        res = close_position(pid, close_reason=close_reason)
        if res.get("ok"):
            closed.append(res["closed"])
            total_pnl += float(res["closed"].get("realised_pnl") or 0.0)
    return {
        "ok": True,
        "strategy_group": gid,
        "closed_count": len(closed),
        "total_realised_pnl": round(total_pnl, 2),
        "closed": closed,
    }


def analyze_option_trade(underlying="NIFTY", opt_type="CE", strike=None, side="BUY",
                         capital=None, full_capital=True, setup=None):
    """Full 8-factor pre-trade analysis gate for Index Options (spot, PCR, OI walls/max pain,
    quant/Greeks, live news catalysts, self-learning guardrails, daily -3% risk + 100% full
    capital sizing, and option-chain liquidity/freshness).
    """
    from engines import learning as E4
    from engines import options_engine as OE

    und = _extract_index_root(underlying, instrument="option", underlying=underlying)
    ot = str(opt_type or "CE").upper().strip()
    side_u = str(side or "BUY").upper().strip()
    ok_sym, err_sym = is_allowed_symbol(und, instrument="option", underlying=und)
    if not ok_sym:
        return {"ok": False, "verdict": "BLOCKED", "confidence_score": 0, "error": err_sym, "blocking_reasons": [err_sym]}
    if ot not in {"CE", "PE"}:
        return {"ok": False, "verdict": "BLOCKED", "confidence_score": 0, "error": "opt_type must be CE or PE", "blocking_reasons": ["opt_type must be CE or PE"]}

    st = _load()
    avail = available_capital(st)
    cap = float(capital if capital is not None else avail)
    ad = E4.get_adaptive_params()
    opt_sl_pct = float(ad.get("option_sl_pct") or 25.0)
    min_qs = int(ad.get("min_quant_score") or 70)

    oc = None
    try:
        oc = OC.fetch(und)
    except Exception:
        oc = None
    oc_valid = bool(oc and not oc.get("error") and (oc.get("chain") or []))
    chain = (oc.get("chain") or []) if oc_valid else []
    spot = float((setup or {}).get("spot") or (oc.get("spot") if oc_valid else 0) or 0)
    chg_pct = (oc.get("chg_pct") if oc_valid and oc.get("chg_pct") is not None else (oc.get("pct") if oc_valid else None))
    pcr = (setup or {}).get("pcr")
    if pcr is None and oc_valid:
        pcr = oc.get("pcr_oi") if oc.get("pcr_oi") is not None else oc.get("pcr")
    max_pain = oc.get("max_pain") if oc_valid else None
    support = oc.get("support") if oc_valid else None
    resistance = oc.get("resistance") if oc_valid else None
    lot_sz = int((setup or {}).get("lot_size") or (oc.get("lot_size") if oc_valid else 0) or (OC.UNDERLYINGS.get(und) or (None, None, 1))[2] or 1)

    # Resolve strike & premium
    st_val = float(strike or (setup or {}).get("strike") or 0)
    entry_px = float((setup or {}).get("entry") or 0)
    if st_val <= 0 and chain and spot > 0:
        atm_row = min(chain, key=lambda r: abs(float(r.get("strike") or 0) - spot))
        st_val = float(atm_row.get("strike") or 0)
    if entry_px <= 0 and chain and st_val > 0:
        key_ltp = "ce_ltp" if ot == "CE" else "pe_ltp"
        for r in chain:
            if float(r.get("strike") or 0) == st_val and r.get(key_ltp):
                entry_px = float(r[key_ltp])
                break

    # Pull quant/Greeks evaluation when not already provided
    quant_score = (setup or {}).get("quant_score")
    net_rr = (setup or {}).get("net_rr")
    if quant_score is None:
        try:
            sig = OE.evaluate_option_trade(und, ot, lot_size=lot_sz, capital=max(cap, 100000.0), risk_pct=1.0)
            if isinstance(sig, dict) and not sig.get("error"):
                quant_score = sig.get("quant_score")
                net_rr = net_rr or sig.get("net_rr")
                if st_val <= 0 and sig.get("strike"):
                    st_val = float(sig["strike"])
                if entry_px <= 0 and sig.get("entry"):
                    entry_px = float(sig["entry"])
        except Exception:
            pass

    sym_label = f"{und} {int(st_val) if st_val and st_val == int(st_val) else (st_val or 'ATM')} {ot}"
    checks = []
    blockers = []
    warnings = []

    # 1. Index Spot & Momentum
    if spot > 0:
        if chg_pct is not None:
            chg_f = float(chg_pct)
            aligned = (ot == "CE" and chg_f >= -0.3) or (ot == "PE" and chg_f <= 0.3)
            checks.append({"id": "trend", "name": "Index Spot & Momentum", "status": "PASS" if aligned else "WARN",
                           "detail": f"{und} spot {spot:,.1f} ({chg_f:+.2f}% today) {'supports' if aligned else 'diverges from'} {ot}", "weight": 15})
            if not aligned:
                warnings.append(f"Spot move ({chg_f:+.2f}%) diverges from {ot} direction.")
        else:
            checks.append({"id": "trend", "name": "Index Spot & Momentum", "status": "PASS",
                           "detail": f"{und} spot {spot:,.1f} live on chain", "weight": 15})
    else:
        checks.append({"id": "trend", "name": "Index Spot & Momentum", "status": "WARN",
                       "detail": f"{und} live spot unavailable", "weight": 15})
        warnings.append("Index spot unavailable from live chain.")

    # 2. PCR (OI) Sentiment
    if pcr is not None:
        pcr_f = float(pcr)
        if (ot == "CE" and pcr_f >= 0.85) or (ot == "PE" and pcr_f <= 1.20):
            checks.append({"id": "pcr", "name": "PCR (OI) Sentiment", "status": "PASS",
                           "detail": f"PCR {pcr_f:.2f} aligns with {ot} {side_u}", "weight": 15})
        else:
            checks.append({"id": "pcr", "name": "PCR (OI) Sentiment", "status": "WARN",
                           "detail": f"PCR {pcr_f:.2f} is counter-trend for {ot} {side_u}", "weight": 15})
            warnings.append(f"PCR {pcr_f:.2f} opposes {ot} direction.")
    else:
        checks.append({"id": "pcr", "name": "PCR (OI) Sentiment", "status": "WARN",
                       "detail": "PCR unavailable on current snapshot", "weight": 15})

    # 3. OI Walls & Max Pain
    if support or resistance or max_pain:
        wall_txt = f"Support {support or '—'} · Max Pain {max_pain or '—'} · Resistance {resistance or '—'}"
        cramped = False
        if spot > 0 and ot == "CE" and resistance and float(resistance) <= spot:
            cramped = True
        elif spot > 0 and ot == "PE" and support and float(support) >= spot:
            cramped = True
        checks.append({"id": "oi_walls", "name": "OI Walls & Max Pain", "status": "WARN" if cramped else "PASS",
                       "detail": wall_txt + (" (near OI wall)" if cramped else ""), "weight": 10})
        if cramped:
            warnings.append(f"Spot is pressing directly into {und} OI wall.")
    else:
        checks.append({"id": "oi_walls", "name": "OI Walls & Max Pain", "status": "WARN",
                       "detail": "OI support/resistance walls unavailable", "weight": 10})

    # 4. Quant Score & Risk-Reward
    if quant_score is not None:
        qs_f = float(quant_score)
        rr_txt = f" · Net R:R 1:{net_rr}" if net_rr else ""
        if qs_f >= min_qs:
            checks.append({"id": "quant", "name": "120-pt Quant Score & R:R", "status": "PASS",
                           "detail": f"Score {qs_f:.0f}/120 (min {min_qs}){rr_txt}", "weight": 15})
        else:
            checks.append({"id": "quant", "name": "120-pt Quant Score & R:R", "status": "WARN",
                           "detail": f"Score {qs_f:.0f}/120 is below learned threshold {min_qs}{rr_txt}", "weight": 15})
            warnings.append(f"Quant score {qs_f:.0f}/120 below {min_qs}.")
    else:
        checks.append({"id": "quant", "name": "120-pt Quant Score & R:R", "status": "WARN",
                       "detail": "Quant score not computed (manual contract)", "weight": 15})

    # 5. Live Market News & Macro Catalysts
    news_hits = []
    try:
        kws = (und, "NIFTY", "SENSEX", "RBI", "FED", "CPI", "INFLATION", "BANK")
        for it in _market_news()[:20]:
            title = str(it.get("title") or "").strip()
            up = title.upper()
            if any(k in up for k in kws):
                news_hits.append(title)
                if len(news_hits) >= 3:
                    break
    except Exception:
        pass
    checks.append({"id": "news", "name": "Market News & Macro Catalysts", "status": "PASS",
                   "detail": f"{len(news_hits)} relevant headline(s) scanned" if news_hits else "No adverse index shock headlines", "weight": 10})

    # 6. Self-Learning Mistake Guardrails
    ok_learn, learn_why = E4.evaluate_candidate({
        "sym": sym_label, "side": side_u, "instrument": "option",
        "underlying": und, "opt_type": ot, "pcr": pcr,
        "quant_score": quant_score, "chg_pct": chg_pct,
    }, log_avoided=False)
    if ok_learn:
        checks.append({"id": "learning", "name": "Self-Learning Mistake Guardrails", "status": "PASS",
                       "detail": f"Zero learned mistake conflicts (SL buffer {opt_sl_pct:.0f}%, min score {min_qs})", "weight": 15})
    else:
        checks.append({"id": "learning", "name": "Self-Learning Mistake Guardrails", "status": "BLOCK",
                       "detail": learn_why, "weight": 15})
        blockers.append(learn_why)

    # 7. Daily -3% Max-Loss Guardrail & 100% Full Capital Sizing
    guard = daily_pnl_guardrail(st)
    cpl = float((setup or {}).get("cost_per_lot") or 0.0)
    per_lot = entry_px * lot_sz + cpl if entry_px > 0 else 0.0
    full_lots = int(cap // per_lot) if per_lot > 0 else 0
    if guard["tripped"]:
        msg = f"Daily -3% max-loss guardrail tripped ({guard['daily_pnl']:+,.2f} <= -{guard['limit_rs']:,.2f})."
        checks.append({"id": "capital_risk", "name": "Daily Guardrail & 100% Capital Sizing", "status": "BLOCK",
                       "detail": msg, "weight": 10})
        blockers.append(msg)
    elif full_lots < 1:
        msg = f"Available capital ₹{cap:,.0f} cannot fund 1 lot of {sym_label} (₹{per_lot:,.2f}/lot)." if per_lot > 0 else "Option premium unavailable for full-capital sizing."
        checks.append({"id": "capital_risk", "name": "Daily Guardrail & 100% Capital Sizing", "status": "BLOCK",
                       "detail": msg, "weight": 10})
        blockers.append(msg)
    else:
        deploy_rs = round(full_lots * per_lot, 2)
        util_pct = round(100.0 * deploy_rs / cap, 1) if cap > 0 else 0.0
        checks.append({"id": "capital_risk", "name": "Daily Guardrail & 100% Capital Sizing", "status": "PASS",
                       "detail": f"Daily guard OK · 100% sizing = {full_lots} lot(s) ({util_pct}% of ₹{cap:,.0f})", "weight": 10})

    # 8. Option Chain Liquidity & Freshness
    if entry_px > 0 and (oc_valid or setup):
        snap_st = (oc.get("snapshot_status") if oc_valid else "live") or "live"
        checks.append({"id": "liquidity", "name": "Chain Liquidity & Freshness", "status": "PASS",
                       "detail": f"Premium ₹{entry_px:.2f} · Lot {lot_sz} · Snapshot {snap_st}", "weight": 10})
    else:
        msg = f"Live option premium unavailable for {sym_label}."
        checks.append({"id": "liquidity", "name": "Chain Liquidity & Freshness", "status": "BLOCK",
                       "detail": msg, "weight": 10})
        blockers.append(msg)

    # Weighted confidence score (0-100)
    score = 0
    for c in checks:
        w = c["weight"]
        if c["status"] == "PASS":
            score += w
        elif c["status"] == "WARN":
            score += int(round(w * 0.45))
    verdict = "BLOCKED" if blockers else ("APPROVED" if score >= 65 else "CAUTION")

    sl_px = None
    tgt_px = None
    if entry_px > 0:
        if side_u == "BUY":
            sl_px = round(max(entry_px * (1.0 - opt_sl_pct / 100.0), 0.05), 2)
            tgt_px = round(entry_px + 2.0 * (entry_px - sl_px), 2)
        else:
            sl_px = round(entry_px * (1.0 + opt_sl_pct / 100.0), 2)
            tgt_px = round(max(entry_px - 2.0 * (sl_px - entry_px), 0.05), 2)

    deploy_notional = round(full_lots * per_lot, 2) if (full_lots > 0 and per_lot > 0) else 0.0
    return {
        "ok": not blockers,
        "verdict": verdict,
        "confidence_score": min(100, max(0, score)),
        "universe_policy": "INDEX_OPTIONS_ONLY",
        "underlying": und,
        "opt_type": ot,
        "strike": st_val,
        "contract": sym_label,
        "side": side_u,
        "spot": spot or None,
        "pcr": pcr,
        "max_pain": max_pain,
        "support": support,
        "resistance": resistance,
        "checks": checks,
        "blocking_reasons": blockers,
        "warnings": warnings,
        "news_headlines": news_hits,
        "recommended_order": {
            "sym": sym_label,
            "instrument": "option",
            "underlying": und,
            "opt_type": ot,
            "strike": st_val,
            "side": side_u,
            "qty": full_lots if full_capital else max(1, min(full_lots, 1)),
            "lot_size": lot_sz,
            "cost_per_lot": cpl,
            "entry": round(entry_px, 2) if entry_px > 0 else None,
            "sl": sl_px,
            "target": tgt_px,
            "option_sl_pct": opt_sl_pct,
            "notional": deploy_notional,
            "capital_utilization_pct": round(100.0 * deploy_notional / cap, 1) if cap > 0 and deploy_notional > 0 else 0.0,
            "full_capital": bool(full_capital),
        },
        "analyzed_at": M.now_ist().strftime("%Y-%m-%d %H:%M:%S"),
    }


def get_index_setups(capital=None, risk_pct=1.0, limit=12):
    """Live ranked Index-Option setups for the Index-Options-Only Paper Desk scanner."""
    from engines import learning as E4
    from engines import options_selector as OS
    st = _load()
    cap = float(capital if capital is not None else max(available_capital(st), 100000.0))
    scan = OS.scan_options(capital=cap, risk_pct=float(risk_pct), limit=int(limit))
    enriched = []
    for s in scan.get("top") or []:
        und = str(s.get("underlying") or s.get("sym") or "").upper()
        if und not in ALLOWED_INDICES:
            continue
        sym_label = f"{und} {int(s['strike']) if float(s['strike']) == int(s['strike']) else s['strike']} {s['opt_type']}"
        ok_learn, why = E4.evaluate_candidate({
            "sym": sym_label,
            "side": s.get("side", "BUY"),
            "instrument": "option",
            "underlying": und,
            "opt_type": s.get("opt_type"),
            "pcr": s.get("pcr"),
            "quant_score": s.get("quant_score"),
        }, log_avoided=False)
        lot_sz = int(s.get("lot_size") or (OC.UNDERLYINGS.get(und) or (None, None, 1))[2] or 1)
        per_lot = float(s.get("entry") or 0) * lot_sz + float(s.get("cost_per_lot") or 0)
        full_lots = int(cap // per_lot) if per_lot > 0 else 0
        enriched.append({
            **s,
            "contract": sym_label,
            "full_capital_lots": full_lots,
            "learning_ok": bool(ok_learn),
            "learning_note": why or "Passed guardrails",
        })
    return {
        "execution_mode": "MANUAL_ONLY",
        "universe_policy": "INDEX_OPTIONS_ONLY",
        "allowed_indices": sorted(ALLOWED_INDICES),
        "capital_basis": round(cap, 2),
        "risk_pct": float(risk_pct),
        "evaluated": len(enriched),
        "setups": enriched,
        "unavailable": scan.get("unavailable") or [],
        "scanned_at": M.now_ist().strftime("%Y-%m-%d %H:%M:%S"),
    }


def close_position(pos_id, exit_price=None, close_reason=None):
    with LOCK:
        state = _load()
        idx = next((i for i, p in enumerate(state["positions"]) if p["id"] == pos_id), None)
        if idx is None:
            return {"error": "Position not found"}
        pos = state["positions"].pop(idx)
        ltp = float(exit_price) if exit_price else _live_price(pos["sym"], pos["entry"], pos)
        qty = float(pos["qty"])
        entry = float(pos["entry"])
        if pos.get("instrument") == "option":
            mult = qty * float(pos.get("lot_size") or 1)
            pnl = (ltp - entry) * mult if pos["side"] == "BUY" else (entry - ltp) * mult
            pnl -= qty * float(pos.get("cost_per_lot") or 0)
        else:
            pnl = (ltp - entry) * qty if pos["side"] == "BUY" else (entry - ltp) * qty
        state["cash"] = round(state["cash"] + pnl, 2)
        closed = {
            **pos,
            "exit": round(ltp, 2),
            "realised_pnl": round(pnl, 2),
            "closed_at": M.now_ist().strftime("%Y-%m-%d %H:%M:%S"),
        }
        if close_reason:
            closed["close_reason"] = close_reason
            base_r = str(closed.get("reason") or "").strip()
            closed["reason"] = f"{base_r} · {close_reason}" if base_r else close_reason
        state["closed_trades"].append(closed)
        _save(state)
        lesson = _record_lesson(closed)
        return {"ok": True, "closed": closed, "cash": state["cash"], "lesson": lesson}


def rebase_capital(target):
    """Change paper capital without destroying the trade history (no open positions assumed)."""
    target = float(target)
    if target <= 0 or any(p.get("instrument") == "option" for p in _load().get("positions", [])):
        return {"error": "invalid target or open option positions exist"}
    with LOCK:
        state = _load()
        state["initial_capital"] = target
        state["cash"] = target
        state.setdefault("agent_log", []).append({
            "event": "capital_rebase", "to": target, "at": M.now_ist().strftime("%Y-%m-%d %H:%M:%S")})
        _save(state)
        return {"ok": True, "initial_capital": target, "cash": target}


def reset_portfolio():
    with LOCK:
        state = _default_state()
        _save(state)
        return {"ok": True, "portfolio": state}


def _trade_dates(state):
    """Set of YYYY-MM-DD dates on which at least one paper trade was opened or closed."""
    dates = set()
    for p in state.get("positions", []):
        d = str(p.get("opened_at") or "")[:10]
        if len(d) == 10:
            dates.add(d)
    for t in state.get("closed_trades", []):
        for k in ("opened_at", "closed_at"):
            d = str(t.get(k) or "")[:10]
            if len(d) == 10:
                dates.add(d)
    return dates


def daily_trade_status(state=None):
    """Compulsory daily paper-trade status: checks today's IST count, streak, and cutoff."""
    st = state if state is not None else _load()
    now_ist = M.now_ist()
    today = now_ist.date()
    today_str = today.isoformat()
    is_trading_day = today.weekday() < 5
    try:
        from sm import market_calendar as CAL
        if CAL.is_holiday(today):
            is_trading_day = False
    except Exception:
        pass

    count_today = 0
    for p in st.get("positions", []):
        if str(p.get("opened_at") or "").startswith(today_str):
            count_today += 1
    for t in st.get("closed_trades", []):
        if str(t.get("opened_at") or "").startswith(today_str) or str(t.get("closed_at") or "").startswith(today_str):
            count_today += 1

    traded_today = count_today >= 1
    dates = _trade_dates(st)
    streak = 0
    from datetime import timedelta
    cur = today if traded_today else (today - timedelta(days=1))
    for _ in range(365):
        if cur.weekday() >= 5:
            cur -= timedelta(days=1)
            continue
        if cur.isoformat() in dates:
            streak += 1
            cur -= timedelta(days=1)
        else:
            break

    status = "completed" if traded_today else ("pending" if is_trading_day else "holiday_or_weekend")
    return {
        "compulsory_daily": True,
        "auto_mode": True,
        "universe_policy": "INDEX_OPTIONS_ONLY",
        "date_ist": today_str,
        "is_trading_day": is_trading_day,
        "trades_today": count_today,
        "traded_today": traded_today,
        "streak_days": streak,
        "auto_cutoff_ist": f"{(_adaptive_params().get('entry_start_ist') or '09:25')} IST",
        "auto_entry_window_ist": f"{(_adaptive_params().get('entry_start_ist') or '09:25')}–{(_adaptive_params().get('entry_end_ist') or '15:10')} IST",
        "auto_exit_rules": "Step-Trailing SL (+1R BE / +2R +1R lock) · Live SL/Target (30s) · 15:18 IST EOD square-off · 15:22 IST self-learning review",
        "self_learning": True,
        "status": status,
        "market_status": M.market_status(),
    }


def ensure_daily_trade(capital=None, risk_pct=1.0, force=False, full_capital=True):
    """Guarantee at least 1 Index-Option paper trade per trading day (strictly Index Options Only, 100% full capital, always enforcing self-learning guardrails)."""
    st = _load()
    info = daily_trade_status(st)
    if info["traded_today"] and not force:
        return {"ok": True, "already_traded": True, "daily_rule": info}
    if not force and M.market_status() != "open":
        return {"ok": False, "skipped": True, "error": "Market is closed; auto daily trade executes during NSE market hours (09:15–15:30 IST).", "daily_rule": info}

    guard = daily_pnl_guardrail(st)
    if not force and guard["tripped"]:
        return {
            "ok": False, "skipped": True,
            "error": f"Daily max-loss guardrail tripped ({guard['daily_pnl']:+,.2f} <= -{guard['limit_rs']:,.2f}); auto-entries paused for today.",
            "daily_rule": info,
            "risk_guardrail": guard,
        }

    cap = float(capital if capital is not None else available_capital(st))
    if cap <= 0:
        return {"ok": False, "error": "No available paper capital left (100% currently deployed in open positions).", "daily_rule": info}

    rec = run_agent_scan(capital=cap, risk_pct=risk_pct, auto_execute=True,
                         full_capital=full_capital, apply_learning=True)
    if rec and not rec.get("error") and (rec.get("order") or {}).get("ok"):
        return {
            "ok": True,
            "source": "index_option_agent",
            "order": rec["order"],
            "setup": rec,
            "daily_rule": daily_trade_status(),
        }

    err = (rec or {}).get("error") or "No live Index Option setup available right now (wait for option chain or enter a manual index order)."
    return {"ok": False, "error": err, "daily_rule": daily_trade_status()}


def check_auto_exits(now_ist=None):
    """Auto-manage open paper positions:
    - Stage 1 (+1R): trail SL to breakeven (entry).
    - Stage 2 (+2R): lock +1R profit in SL.
    - Exit on live SL / Target hit, or 15:18 IST intraday EOD square-off.
    """
    now = now_ist or M.now_ist()
    mins = now.hour * 60 + now.minute
    today_str = now.date().isoformat()
    eod_window = (15 * 60 + 18 <= mins <= 15 * 60 + 30)
    state = _load()
    positions = list(state.get("positions", []))
    closed_out = []
    trailed = False
    for p in positions:
        ltp, basis, status, _ = _position_mark(p)
        if basis == "entry_fallback" or ltp <= 0:
            continue
        side = str(p.get("side") or "BUY").upper()
        entry = float(p.get("entry") or 0)
        sl = float(p["sl"]) if p.get("sl") else None
        init_sl = float(p.get("initial_sl") or sl or 0) or None
        tg = float(p["target"]) if p.get("target") else None
        reason = None
        if side == "BUY":
            if tg is not None and ltp >= tg:
                reason = "Auto-Exit: Target Hit"
            elif sl is not None and ltp <= sl:
                reason = "Auto-Exit: Stop-Loss Hit"
            elif init_sl is not None and entry > init_sl:
                r_dist = entry - init_sl
                lock_1r = round(entry + r_dist, 2)
                if ltp >= entry + 2.0 * r_dist and (sl is None or sl < lock_1r):
                    p["initial_sl"] = init_sl
                    p["sl"] = lock_1r
                    p["sl_trailed"] = True
                    p["trail_stage"] = 2
                    trailed = True
                    _notify_event(f"Paper SL Locked +1R: {p['sym']}", f"Locked +1R at ₹{lock_1r:.2f} (LTP ₹{ltp:.2f})")
                elif ltp >= entry + r_dist and (sl is None or sl < entry):
                    p["initial_sl"] = init_sl
                    p["sl"] = round(entry, 2)
                    p["sl_trailed"] = True
                    p["trail_stage"] = 1
                    trailed = True
                    _notify_event(f"Paper SL Trailed: {p['sym']}", f"Moved SL to breakeven ₹{entry:.2f} at +1R (LTP ₹{ltp:.2f})")
        else:
            if tg is not None and ltp <= tg:
                reason = "Auto-Exit: Target Hit"
            elif sl is not None and ltp >= sl:
                reason = "Auto-Exit: Stop-Loss Hit"
            elif init_sl is not None and init_sl > entry:
                r_dist = init_sl - entry
                lock_1r = round(max(entry - r_dist, 0.05), 2)
                if ltp <= entry - 2.0 * r_dist and (sl is None or sl > lock_1r):
                    p["initial_sl"] = init_sl
                    p["sl"] = lock_1r
                    p["sl_trailed"] = True
                    p["trail_stage"] = 2
                    trailed = True
                    _notify_event(f"Paper SL Locked +1R: {p['sym']}", f"Locked +1R at ₹{lock_1r:.2f} (LTP ₹{ltp:.2f})")
                elif ltp <= entry - r_dist and (sl is None or sl > entry):
                    p["initial_sl"] = init_sl
                    p["sl"] = round(entry, 2)
                    p["sl_trailed"] = True
                    p["trail_stage"] = 1
                    trailed = True
                    _notify_event(f"Paper SL Trailed: {p['sym']}", f"Moved SL to breakeven ₹{entry:.2f} at +1R (LTP ₹{ltp:.2f})")
        if reason is None and eod_window:
            rtxt = str(p.get("reason") or "")
            is_intraday_auto = ("Auto-Agent" in rtxt) or ("Compulsory Daily" in rtxt) or ("Index Auto-Agent" in rtxt)
            if is_intraday_auto and str(p.get("opened_at") or "").startswith(today_str):
                reason = "Auto-Exit: Intraday EOD Square-Off (15:18 IST)"
        if reason:
            res = close_position(p["id"], exit_price=ltp, close_reason=reason)
            if res.get("ok"):
                pnl_val = res["closed"]["realised_pnl"]
                closed_out.append({"id": p["id"], "sym": p["sym"], "exit": ltp, "reason": reason,
                                   "realised_pnl": pnl_val})
                _notify_event(f"Paper Auto-Exit: {p['sym']}", f"{reason} @ ₹{ltp:.2f} | P&L: ₹{pnl_val:+,.2f}")
    if trailed and not closed_out:
        with LOCK:
            _save(state)
    return closed_out


def daily_trade_watcher(log=print, interval=30):
    """Fully automatic self-learning Index-Only paper trading daemon (runs every NSE trading day):
    1) Auto-executes compulsory daily Index Option trade inside the learned entry window (default 09:25–15:10 IST).
    2) Monitors open positions every 30s: step-trails SL (+1R BE, +2R +1R lock), auto-exits SL/Target & 15:18 IST EOD.
    3) Runs post-market self-learning review at 15:22 IST so mistakes are never repeated next session.
    """
    last_entry_day = None
    last_review_day = None
    while True:
        try:
            now = M.now_ist()
            today_str = now.date().isoformat()
            mins = now.hour * 60 + now.minute
            if M.market_status() == "open":
                ad = _adaptive_params()
                sh, sm = [int(x) for x in str(ad.get("entry_start_ist", "09:25")).split(":")]
                eh, em = [int(x) for x in str(ad.get("entry_end_ist", "15:10")).split(":")]
                if (sh * 60 + sm <= mins <= eh * 60 + em) and last_entry_day != today_str:
                    info = daily_trade_status()
                    if not info["traded_today"]:
                        res = ensure_daily_trade(force=False)
                        if res.get("ok"):
                            last_entry_day = today_str
                            pos = ((res.get("order") or {}).get("position") or {})
                            _notify_event(
                                f"Paper Auto-Entry: {pos.get('sym', res.get('source'))}",
                                f"{pos.get('side', '')} qty {pos.get('qty', '')} @ ₹{pos.get('entry', '')} | SL ₹{pos.get('sl', '')} | TGT ₹{pos.get('target', '')}",
                            )
                            log(f"auto daily index paper trade executed via {res.get('source')}")
                        else:
                            log(f"auto daily index paper trade waiting for live setup: {res.get('error')}")
                    else:
                        last_entry_day = today_str
                exits = check_auto_exits(now)
                for ex in exits:
                    log(f"auto exit {ex['sym']} @ {ex['exit']} ({ex['reason']}, P&L {ex['realised_pnl']})")
                if (15 * 60 + 22 <= mins <= 15 * 60 + 30) and last_review_day != today_str:
                    try:
                        from engines import learning as E4
                        st = _load()
                        rev = E4.run_daily_review(st.get("closed_trades", []), now_ist=now)
                        last_review_day = today_str
                        _notify_event(
                            f"Paper Daily Review ({rev['date']})",
                            f"Trades: {rev['trades_closed']} (W:{rev['wins']} L:{rev['losses']}) | Net P&L: ₹{rev['net_pnl']:+,.2f} | Guardrails: {rev['active_guardrails']}",
                        )
                        log(f"daily self-learning review complete: {rev['trades_closed']} trades, P&L {rev['net_pnl']}, {rev['active_guardrails']} guardrails")
                    except Exception as e:
                        log(f"daily review: {e}")
        except Exception as e:
            log(f"daily trade watcher: {e}")
        time.sleep(interval)


def size_intraday(ltp, capital, risk_pct):
    """0.8% stop (one-tick floor), risk-sized qty, never levered beyond available cash."""
    ltp = float(ltp or 0)
    if ltp <= 0:
        return 0.0, 0
    stop_dist = round(max(ltp * 0.008, 0.01), 2)
    risk_budget = float(capital) * (float(risk_pct) / 100.0)
    risk_qty = int(risk_budget // stop_dist) if stop_dist > 0 else 0
    cash_qty = int(float(capital) // ltp)
    qty = min(max(risk_qty, 1), cash_qty)
    return stop_dist, max(qty, 0)


def run_agent_scan(capital=DEFAULT_CAPITAL, risk_pct=1.0, auto_execute=False, full_capital=True, apply_learning=True):
    """Autonomous Index-Options-Only Self-Learning Agent: scans live Index Option chains ONLY
    (never stocks), runs the 8-factor pre-trade analysis gate, skips learned mistake patterns,
    sizes to 100% of available capital by default, and picks the #1 clean index option setup.
    """
    from engines import learning as E4
    from engines import options_selector as OS

    opt_scan = OS.scan_options(capital=float(capital), risk_pct=float(risk_pct), limit=12)
    candidates = [
        s for s in (opt_scan.get("top") or [])
        if str(s.get("underlying") or s.get("sym") or "").upper() in ALLOWED_INDICES
    ]
    if not candidates:
        return {
            "error": "No live Index Option setups available yet. Wait for index option chains to warm up.",
            "unavailable": opt_scan.get("unavailable") or [],
            "universe_policy": "INDEX_OPTIONS_ONLY",
        }

    ad = E4.get_adaptive_params()
    opt_sl_pct = float(ad.get("option_sl_pct") or 25.0)
    top = None
    top_analysis = None
    skipped = []
    for s in candidates:
        und = str(s.get("underlying") or s.get("sym") or "").upper()
        strike = float(s.get("strike") or 0)
        ot = str(s.get("opt_type") or "CE").upper()
        entry_px = float(s.get("entry") or 0)
        if not und or strike <= 0 or entry_px <= 0:
            continue
        sym_label = f"{und} {int(strike) if strike == int(strike) else strike} {ot}"
        side = str(s.get("side") or "BUY").upper()
        if apply_learning:
            ok_learn, why = E4.evaluate_candidate({
                "sym": sym_label,
                "side": side,
                "instrument": "option",
                "underlying": und,
                "opt_type": ot,
                "pcr": s.get("pcr"),
                "quant_score": s.get("quant_score"),
            })
            if not ok_learn:
                skipped.append({"sym": sym_label, "reason": why})
                continue
        analysis = analyze_option_trade(
            underlying=und, opt_type=ot, strike=strike, side=side,
            capital=float(capital), full_capital=full_capital, setup=s,
        )
        if apply_learning and analysis.get("verdict") == "BLOCKED":
            skipped.append({"sym": sym_label, "reason": "; ".join(analysis.get("blocking_reasons") or ["Blocked by pre-trade gate"])})
            continue
        top = (s, sym_label, und, ot, strike, side, entry_px)
        top_analysis = analysis
        break

    if top is None:
        return {
            "error": f"All {len(skipped)} live Index Option candidates were skipped by self-learning mistake guardrails.",
            "skipped_by_learning": skipped,
            "universe_policy": "INDEX_OPTIONS_ONLY",
        }

    s, sym_label, und, ot, strike, side, entry_px = top
    lot_sz = int(s.get("lot_size") or (OC.UNDERLYINGS.get(und) or (None, None, 1))[2] or 1)
    cpl = float(s.get("cost_per_lot") or 0.0)
    if opt_sl_pct > 25.0 or not s.get("sl"):
        sl = round(max(entry_px * (1.0 - opt_sl_pct / 100.0), 0.05), 2) if side == "BUY" else round(entry_px * (1.0 + opt_sl_pct / 100.0), 2)
    else:
        sl = round(float(s["sl"]), 2)
    target = round(float(s["target"]), 2) if s.get("target") else round(entry_px + 2.0 * abs(entry_px - sl), 2)
    per_lot = entry_px * lot_sz + cpl
    if full_capital and per_lot > 0:
        lots = int(float(capital) // per_lot)
    else:
        lots = int(s.get("qty") or 1)
        if per_lot > 0:
            lots = min(lots, int(float(capital) // per_lot))
    if lots < 1:
        return {"error": f"Capital ₹{float(capital):,.0f} cannot fund 1 lot of {sym_label} (₹{per_lot:,.2f}/lot)."}

    deployed_rs = round(lots * per_lot, 2)
    util_pct = round(100.0 * deployed_rs / float(capital), 1) if float(capital) > 0 else 0.0
    risk_budget = round(abs(entry_px - sl) * lots * lot_sz + lots * cpl, 2)
    cap_tag = f" · 100% Cap ({util_pct}%)" if full_capital else ""
    regime = str(s.get("regime") or ("BULLISH" if ot == "CE" else "BEARISH"))

    rec = {
        "sym": sym_label,
        "instrument": "option",
        "underlying": und,
        "opt_type": ot,
        "strike": strike,
        "lot_size": lot_sz,
        "cost_per_lot": cpl,
        "side": side,
        "regime": regime,
        "spot": s.get("spot"),
        "pcr": s.get("pcr"),
        "quant_score": s.get("quant_score"),
        "net_rr": s.get("net_rr"),
        "entry": round(entry_px, 2),
        "sl": sl,
        "target": target,
        "t1": s.get("t1"),
        "t3": s.get("t3"),
        "qty": lots,
        "full_capital": bool(full_capital),
        "deployed_notional": deployed_rs,
        "capital_utilization_pct": util_pct,
        "risk_budget": risk_budget,
        "universe_policy": "INDEX_OPTIONS_ONLY",
        "skipped_by_learning": skipped,
        "analysis": top_analysis,
        "reason": f"Index Auto-Agent {regime} #1{cap_tag} ({sym_label}, score {s.get('quant_score', '—')}, PCR {s.get('pcr', '—')})",
        "scanned_at": M.now_ist().strftime("%Y-%m-%d %H:%M:%S"),
    }

    if auto_execute:
        res = place_order(
            sym=sym_label,
            side=side,
            qty=lots,
            entry=entry_px,
            sl=sl,
            target=target,
            reason=rec["reason"],
            instrument="option",
            underlying=und,
            opt_type=ot,
            strike=strike,
            lot_size=lot_sz,
            cost_per_lot=cpl,
            strategy_name="INDEX_AUTO_AGENT",
        )
        with LOCK:
            state = _load()
            state["agent_log"].append({**rec, "executed": bool(res.get("ok"))})
            _save(state)
        rec["order"] = res

    return rec


_RSI_CACHE = {}


def _compute_rsi5m(sym):
    now = time.time()
    cached = _RSI_CACHE.get(sym)
    if cached and now - cached[0] < 30:
        return cached[1]
    try:
        c = F.chart(sym, "5m")
        candles = (c or {}).get("candles") or []
        closes = [float(x["close"]) for x in candles if x.get("close") is not None]
        if len(closes) >= 15:
            deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))][-14:]
            gains = sum(d for d in deltas if d > 0) / 14.0
            losses = sum(-d for d in deltas if d < 0) / 14.0
            rsi = 100.0 if losses == 0 else 100.0 - (100.0 / (1.0 + gains / losses))
            rsi = round(rsi, 1)
            _RSI_CACHE[sym] = (now, rsi)
            return rsi
    except Exception:
        pass
    return 0.0


_NEWS_CACHE = {"t": 0.0, "items": []}


def _market_news():
    """Market headlines, cached for two minutes so a full scan makes one news call, not thousands."""
    now = time.time()
    if now - _NEWS_CACHE["t"] < 120:
        return _NEWS_CACHE["items"]
    try:
        items = N.market() or []
    except Exception:
        items = _NEWS_CACHE["items"]
    _NEWS_CACHE.update(t=now, items=items)
    return items


def _bars_closes(bars):
    """Close prices from the feed's 5-minute OHLC bars [[o,h,l,c], ...]."""
    out = []
    for b in bars or []:
        try:
            out.append(float(b[3]))
        except (TypeError, ValueError, IndexError):
            continue
    return out


def _rsi_from_closes(closes, period=14):
    if len(closes) < period + 1:
        return 0.0
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))][-period:]
    gains = sum(d for d in deltas if d > 0) / period
    losses = sum(-d for d in deltas if d < 0) / period
    if losses == 0:
        return 100.0
    return round(100.0 - (100.0 / (1.0 + gains / losses)), 1)


def _rsi5m_from_bars(bars):
    """5-minute RSI(14) straight from the bars the live feed already holds (no extra network call)."""
    return _rsi_from_closes(_bars_closes(bars))


def _buyers_pct_from_bars(bars, lookback=12):
    """Recent buyer pressure (0-100) from 5-minute candle bodies."""
    buy = sell = 0.0
    for b in (bars or [])[-lookback:]:
        try:
            o, c = float(b[0]), float(b[3])
        except (TypeError, ValueError, IndexError):
            continue
        if c > o:
            buy += c - o
        elif c < o:
            sell += o - c
    total = buy + sell
    if total <= 0:
        return 50.0
    return round(100.0 * buy / total, 1)


def _classify_factor(sym, news_items=None):
    """Return (news_driven, factor, headline) using a pre-fetched market-news list."""
    try:
        for it in news_items if news_items is not None else _market_news():
            t = (it.get("title") or "").upper()
            if sym and sym in t:
                tag = N.tag(it.get("title", "")) or "News Catalyst"
                return True, tag, it.get("title", "")
    except Exception:
        pass
    return False, "Order Block / Momentum", ""


def _row_read(r):
    """The structure / order-block / FVG read attached to a live feed row."""
    read = r.get("read")
    return read if isinstance(read, dict) else {}


def _structure_label(read, side):
    st = read.get("struct") or {}
    name = st.get("type") or "Structure"
    direction = "Bullish" if (st.get("dir") == "bull" or side == "BUY") else "Bearish"
    return f"{direction} {name}"


def _zone_text(value, label):
    if isinstance(value, dict) and value.get("lo") is not None:
        return f"{label} {value.get('lo')}-{value.get('hi')}"
    return f"{label} {value}"


_SUGG_CACHE = {}
_SUGG_TTL = 4.0


def get_intraday_suggestions(capital=DEFAULT_CAPITAL, risk_pct=1.0, limit=80):
    """Bullish (BUY) & bearish (SELL) intraday signals with Entry, SL, Targets and 1%-risk Qty.

    RSI(14) and buyer pressure come from the 5-minute bars the live feed already holds, so a
    full scan costs no extra network calls. Results are cached for a few seconds.
    """
    key = (round(float(capital), 2), round(float(risk_pct), 4), limit)
    now = time.time()
    hit = _SUGG_CACHE.get(key)
    if hit and now - hit[0] < _SUGG_TTL:
        return hit[1]

    from engines import intelligence as E1
    snap = F.snapshot(paths=False)
    bullish, bearish, breadth = E1.extract_bull_bear(snap)
    news_items = _market_news()

    def _build(rows, side):
        out = []
        items = rows[:limit] if limit else rows
        for r in items:
            sym = r.get("sym")
            ltp = float(r.get("ltp") or r.get("price") or 0)
            if not sym or ltp <= 0:
                continue
            read = _row_read(r)
            stop_dist, qty = size_intraday(ltp, capital, risk_pct)
            if stop_dist <= 0 or qty < 1:
                continue
            sl = round(max(ltp - stop_dist, 0.01), 2) if side == "BUY" else round(ltp + stop_dist, 2)
            t1 = round(ltp + stop_dist, 2) if side == "BUY" else round(max(ltp - stop_dist, 0.01), 2)
            t2 = round(ltp + stop_dist * 2.0, 2) if side == "BUY" else round(max(ltp - stop_dist * 2.0, 0.01), 2)
            ffmc = float(r.get("ffmc") or 0)
            cap = "LARGE" if ffmc >= 25000 else ("MID" if ffmc >= 5000 else "SMALL")
            rsi_5m = float(r.get("rsi_5m") or _rsi5m_from_bars(r.get("bars")))
            rsi_90_plus = rsi_5m >= 90.0
            buyers_pct = _buyers_pct_from_bars(r.get("bars"))
            news_driven, factor, headline = _classify_factor(sym, news_items)
            struct = _structure_label(read, side)
            zones = []
            if read.get("ob"):
                zones.append(_zone_text(read["ob"], "OB"))
            if read.get("fvg"):
                zones.append(_zone_text(read["fvg"], "FVG"))
            if r.get("liq"):
                zones.append("LIQ " + "/".join(r["liq"]))
            zone_str = ", ".join(zones) if zones else "Order Block / VWAP confluence"
            logic = (
                f"Trade {side} {sym}: {r.get('chg_pct', 0)}% move aligned with "
                f"{breadth.get('bullish', 0)}B/{breadth.get('bearish', 0)}S breadth · "
                f"{struct} · {zone_str} · 1:2 R:R (1% risk = ₹{round(qty * stop_dist, 0):.0f})."
            )
            out.append({
                "sym": sym,
                "side": side,
                "chg_pct": r.get("chg_pct", 0),
                "entry": round(ltp, 2),
                "sl": sl,
                "t1": t1,
                "t2": t2,
                "qty": qty,
                "cap": cap,
                "rsi_5m": round(rsi_5m, 1) if rsi_5m else None,
                "rsi_90_plus": rsi_90_plus,
                "buyers_pct": buyers_pct,
                "risk_rs": round(qty * stop_dist, 2),
                "news_driven": news_driven,
                "factor": factor,
                "headline": headline,
                "logic": logic,
            })
        return out

    result = {
        "breadth": breadth,
        "bullish": _build(bullish, "BUY"),
        "bearish": _build(bearish, "SHORT"),
    }
    _SUGG_CACHE[key] = (now, result)
    return result
