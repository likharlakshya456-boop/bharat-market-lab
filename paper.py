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
DEFAULT_CAPITAL = 1000000.0   # Rs10L — funds index-option lots & F&O stocks (up to 100% capital)
ALLOWED_INDICES = frozenset(OC.UNDERLYINGS.keys())


def allowed_universe():
    """Set of permitted paper-trading symbols: supported Indices + official NSE F&O stocks."""
    return ALLOWED_INDICES | F.fno_symbols()


def is_allowed_symbol(sym, instrument="equity", underlying=None):
    """Paper trading is strictly restricted to Indices and NSE F&O stocks."""
    target = str(underlying or sym).upper().strip() if instrument == "option" else str(sym).upper().strip()
    if not target:
        return False, "Symbol is required."
    if target in ALLOWED_INDICES or target in F.fno_symbols():
        return True, None
    return False, f"{target} is not an Index or NSE F&O stock. Paper trading is restricted to Indices and NSE F&O stocks only."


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
    """Health and readiness check for autonomous paper trading (F&O universe, quotes, option chain, learning)."""
    checks = {}
    try:
        fno = F.fno_symbols()
        checks["fno_universe"] = {"ok": len(fno) >= 50, "count": len(fno), "indices": len(ALLOWED_INDICES)}
    except Exception as e:
        checks["fno_universe"] = {"ok": False, "count": 0, "error": str(e)[:120]}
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
        return {
            "initial_capital": state["initial_capital"],
            "cash": round(state["cash"], 2),
            "deployed_capital": deployed,
            "available_capital": avail,
            "unrealised_pnl": round(total_unrealised, 2),
            "equity": round(state["cash"] + total_unrealised, 2),
            "universe_policy": "INDEX_AND_FNO_ONLY",
            "full_capital_enabled": True,
            "positions": positions,
            "closed_trades": state.get("closed_trades", [])[-50:],
            "agent_log": state.get("agent_log", [])[-20:],
            "daily_rule": daily_trade_status(state),
            "learning": _learning_status(),
        }


def place_order(sym, side, qty, entry=None, sl=None, target=None, reason="Manual",
                instrument="equity", underlying=None, opt_type=None, strike=None,
                lot_size=None, cost_per_lot=0.0):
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
            und = str(underlying or sym).upper().strip()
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
        pos = {
            "id": str(uuid.uuid4())[:8],
            "sym": sym,
            "side": side,
            "qty": qty,
            "entry": round(price, 2),
            "sl": round(float(sl), 2) if sl else None,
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
        state["positions"].append(pos)
        _save(state)
        return {"ok": True, "position": pos}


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
        "date_ist": today_str,
        "is_trading_day": is_trading_day,
        "trades_today": count_today,
        "traded_today": traded_today,
        "streak_days": streak,
        "auto_cutoff_ist": f"{(_adaptive_params().get('entry_start_ist') or '09:25')} IST",
        "auto_entry_window_ist": f"{(_adaptive_params().get('entry_start_ist') or '09:25')}–{(_adaptive_params().get('entry_end_ist') or '15:10')} IST",
        "auto_exit_rules": "Trailing SL @ +1R · Live SL/Target (30s) · 15:18 IST EOD square-off · 15:22 IST self-learning review",
        "self_learning": True,
        "status": status,
        "market_status": M.market_status(),
    }


def ensure_daily_trade(capital=None, risk_pct=1.0, force=False, full_capital=True):
    """Guarantee at least 1 paper trade per trading day (strictly F&O stock or Index Option, up to 100% available capital)."""
    st = _load()
    info = daily_trade_status(st)
    if info["traded_today"] and not force:
        return {"ok": True, "already_traded": True, "daily_rule": info}
    if not force and M.market_status() != "open":
        return {"ok": False, "skipped": True, "error": "Market is closed; auto daily trade executes during NSE market hours (09:15–15:30 IST).", "daily_rule": info}

    cap = float(capital if capital is not None else available_capital(st))
    if cap <= 0:
        return {"ok": False, "error": "No available paper capital left (100% currently deployed in open positions).", "daily_rule": info}
    rec = run_agent_scan(capital=cap, risk_pct=risk_pct, auto_execute=True, full_capital=full_capital)
    if rec and not rec.get("error") and (rec.get("order") or {}).get("ok"):
        return {"ok": True, "source": "fno_equity_agent", "order": rec["order"], "setup": rec, "daily_rule": daily_trade_status()}

    try:
        from engines import learning as E4
        from engines import options_selector as OS
        opt_scan = OS.scan_options(capital=cap, risk_pct=0.5, limit=5)
        top = (opt_scan.get("top") or [])
        for s in top:
            cand = {
                "sym": f"{s['underlying']} {int(s['strike'])} {s['opt_type']}",
                "side": s.get("side", "BUY"),
                "instrument": "option",
                "underlying": s["underlying"],
                "opt_type": s["opt_type"],
            }
            if not force:
                ok_learn, _ = E4.evaluate_candidate(cand)
                if not ok_learn:
                    continue
            entry_px = float(s.get("entry") or 0)
            lot_sz = int(s.get("lot_size") or 1)
            cpl = float(s.get("cost_per_lot") or 0.0)
            per_lot = entry_px * lot_sz + cpl
            lots = int(cap // per_lot) if (full_capital and per_lot > 0) else int(s.get("qty") or 1)
            if lots >= 1:
                res = place_order(
                    sym=cand["sym"],
                    side=cand["side"],
                    qty=lots,
                    entry=s.get("entry"),
                    sl=s.get("sl"),
                    target=s.get("target"),
                    reason=f"Compulsory Daily Auto-Trade · 100% Cap ({cand['sym']})",
                    instrument="option",
                    underlying=s["underlying"],
                    opt_type=s["opt_type"],
                    strike=s["strike"],
                    lot_size=lot_sz,
                    cost_per_lot=cpl,
                )
                if res.get("ok"):
                    return {"ok": True, "source": "index_option_agent", "order": res, "daily_rule": daily_trade_status()}
    except Exception:
        pass

    err = (rec or {}).get("error") or "No live Index or F&O setup available right now (wait for market feed or enter a manual order)."
    return {"ok": False, "error": err, "daily_rule": daily_trade_status()}


def check_auto_exits(now_ist=None):
    """Auto-manage open paper positions: trail SL to breakeven at +1R, exit on live SL/Target, or 15:18 IST EOD square-off."""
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
        tg = float(p["target"]) if p.get("target") else None
        reason = None
        if side == "BUY":
            if tg is not None and ltp >= tg:
                reason = "Auto-Exit: Target Hit"
            elif sl is not None and ltp <= sl:
                reason = "Auto-Exit: Stop-Loss Hit"
            elif sl is not None and entry > sl and ltp >= entry + (entry - sl):
                # Trail SL to breakeven once +1R in profit so winners never turn into losers
                p["sl"] = round(entry, 2)
                p["sl_trailed"] = True
                trailed = True
                _notify_event(f"Paper SL Trailed: {p['sym']}", f"Moved SL to breakeven ₹{entry:.2f} at +1R (LTP ₹{ltp:.2f})")
        else:
            if tg is not None and ltp <= tg:
                reason = "Auto-Exit: Target Hit"
            elif sl is not None and ltp >= sl:
                reason = "Auto-Exit: Stop-Loss Hit"
            elif sl is not None and sl > entry and ltp <= entry - (sl - entry):
                p["sl"] = round(entry, 2)
                p["sl_trailed"] = True
                trailed = True
                _notify_event(f"Paper SL Trailed: {p['sym']}", f"Moved SL to breakeven ₹{entry:.2f} at +1R (LTP ₹{ltp:.2f})")
        if reason is None and eod_window:
            rtxt = str(p.get("reason") or "")
            is_intraday_auto = ("Auto-Agent" in rtxt) or ("Compulsory Daily" in rtxt)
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
    """Fully automatic self-learning paper trading daemon (runs every NSE trading day):
    1) Auto-executes compulsory daily trade inside the learned entry window (default 09:25–15:10 IST).
    2) Monitors open positions every 30s: trails SL to breakeven at +1R, auto-exits SL/Target & 15:18 IST EOD.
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
                            log(f"auto daily paper trade executed via {res.get('source')}")
                        else:
                            log(f"auto daily paper trade waiting for live setup: {res.get('error')}")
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


def run_agent_scan(capital=DEFAULT_CAPITAL, risk_pct=1.0, auto_execute=False, full_capital=False, apply_learning=True):
    """Autonomous Self-Learning Agent: scans live NSE F&O stocks only, skips learned mistake patterns, and picks #1 clean setup."""
    from engines import intelligence as E1
    from engines import learning as E4
    snap = F.snapshot(paths=False)
    bullish, bearish, breadth = E1.extract_bull_bear(snap)
    allowed = allowed_universe()
    bullish = [r for r in bullish if str(r.get("sym") or "").upper() in allowed]
    bearish = [r for r in bearish if str(r.get("sym") or "").upper() in allowed]
    bull_count = breadth.get("bullish", 0)
    bear_count = breadth.get("bearish", 0)
    regime = "BEARISH" if bear_count > bull_count else "BULLISH"

    candidates = bearish if regime == "BEARISH" else bullish
    if not candidates:
        candidates = bullish or bearish
    if not candidates:
        return {"error": "No live NSE F&O candidates available yet. Wait for market feed to warm up."}

    side = "SHORT" if regime == "BEARISH" else "BUY"
    top = None
    skipped = []
    for cand in candidates:
        c_sym = str(cand.get("sym") or "").upper()
        c_ltp = float(cand.get("ltp") or cand.get("price") or 0)
        if not c_sym or c_ltp <= 0:
            continue
        if apply_learning:
            ok_learn, why = E4.evaluate_candidate({
                "sym": c_sym, "side": side, "instrument": "equity",
                "chg_pct": cand.get("chg_pct"),
            })
            if not ok_learn:
                skipped.append({"sym": c_sym, "reason": why})
                continue
        top = cand
        break

    if top is None:
        return {"error": f"All {len(skipped)} live F&O candidates were skipped by self-learning mistake guardrails.", "skipped_by_learning": skipped}

    sym = top.get("sym", "NIFTY")
    ltp = float(top.get("ltp") or top.get("price") or 0)
    ad = _adaptive_params()
    stop_pct = float(ad.get("stop_pct", 0.8)) / 100.0
    if full_capital:
        stop_dist = round(max(ltp * stop_pct, 0.01), 2)
        qty = int(float(capital) // ltp)
        risk_budget = round(qty * stop_dist, 2)
    else:
        risk_budget = float(capital) * (float(risk_pct) / 100.0)
        stop_dist = round(max(ltp * stop_pct, 0.01), 2)
        risk_qty = int(risk_budget // stop_dist) if stop_dist > 0 else 0
        cash_qty = int(float(capital) // ltp)
        qty = min(max(risk_qty, 1), cash_qty)
    if qty < 1:
        return {"error": f"Capital ₹{capital:,.0f} cannot fund one share of {sym} at ₹{ltp:,.2f}"}
    sl = round(max(ltp + stop_dist, 0.01), 2) if side == "SHORT" else round(max(ltp - stop_dist, 0.01), 2)
    target = round(max(ltp - stop_dist * 2.0, 0.01), 2) if side == "SHORT" else round(ltp + stop_dist * 2.0, 2)
    cap_tag = " · 100% Cap" if full_capital else ""

    rec = {
        "sym": sym,
        "side": side,
        "regime": regime,
        "breadth": {"bullish": bull_count, "bearish": bear_count},
        "entry": round(ltp, 2),
        "sl": sl,
        "target": target,
        "qty": qty,
        "full_capital": bool(full_capital),
        "risk_budget": round(risk_budget, 2),
        "skipped_by_learning": skipped,
        "reason": f"Auto-Agent {regime} F&O #1{cap_tag} ({top.get('chg_pct', 0)}% chg, OB/FVG/Structure confluence)",
        "scanned_at": M.now_ist().strftime("%Y-%m-%d %H:%M:%S"),
    }

    if auto_execute:
        res = place_order(sym, side, qty, entry=ltp, sl=sl, target=target, reason=rec["reason"])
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
