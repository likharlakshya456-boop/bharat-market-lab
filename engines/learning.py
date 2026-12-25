"""Stage 4 — Self-Learning Mistake-Avoidance Engine for Bharat Market Lab (Index Options Only).

Analyzes every closed paper option trade, diagnoses specific trading mistakes
(opening whipsaws, counter-PCR traps, late-day theta decay, tight stops,
extended chases, premium losses), persists learned lessons & blocklists in
data/paper_learning.json, and enforces guardrails on future Index Option trades
so the same mistake is never repeated.
"""

import json
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path

from lab import swing_live as SW
from sx import market as M

LOCK = threading.Lock()
LEARNING_FILE = M.DATA / "paper_learning.json"


def _default_memory():
    return {
        "updated_at": None,
        "total_reviewed": 0,
        "wins": 0,
        "losses": 0,
        "mistake_counts": {},
        "mistake_pnl": {},
        "symbol_side_stats": {},     # "NIFTY_CE:BUY" -> {wins, losses, streak_losses, last_loss_date, blocked_until, last_mistake}
        "blocked_rules": [],         # active human-readable guardrails
        "adaptive": {
            "entry_start_ist": "09:25",
            "entry_end_ist": "15:10",
            "stop_pct": 0.8,
            "option_sl_pct": 25.0,
            "max_chase_pct": 4.5,
            "block_late_options": False,
            "block_counter_pcr": False,
            "min_quant_score": 70,
        },
        "lessons": [],               # most recent 40 trade post-mortems
        "avoided_log": [],           # most recent 30 candidates skipped due to learned rules
        "daily_reviews": [],         # most recent 20 end-of-day self-reviews
    }


def _load():
    M.DATA.mkdir(parents=True, exist_ok=True)
    if LEARNING_FILE.exists():
        try:
            data = json.loads(LEARNING_FILE.read_text())
            if isinstance(data, dict):
                base = _default_memory()
                base.update(data)
                base["adaptive"] = {**_default_memory()["adaptive"], **(data.get("adaptive") or {})}
                return base
        except Exception:
            pass
    return _default_memory()


def _save(mem):
    M.DATA.mkdir(parents=True, exist_ok=True)
    mem["updated_at"] = M.now_ist().strftime("%Y-%m-%d %H:%M:%S")
    LEARNING_FILE.write_text(json.dumps(mem, indent=2, default=str))


def _parse_ts(ts_str):
    if not ts_str:
        return None
    s = str(ts_str).strip()[:19]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _extract_chg_pct(reason):
    m = re.search(r"([+-]?\d+(?:\.\d+)?)%\s*chg", str(reason or ""), re.IGNORECASE)
    return float(m.group(1)) if m else None


def _extract_pcr(trade):
    if trade.get("pcr") is not None:
        try:
            return float(trade["pcr"])
        except (TypeError, ValueError):
            pass
    m = re.search(r"PCR\s*([0-9]+(?:\.[0-9]+)?)", str(trade.get("reason") or ""), re.IGNORECASE)
    return float(m.group(1)) if m else None


def _key_for(trade):
    if trade.get("instrument") == "option" or trade.get("opt_type"):
        und = str(trade.get("underlying") or trade.get("sym") or "").split()[0].upper()
        ot = str(trade.get("opt_type") or "CE").upper()
        side = str(trade.get("side") or "BUY").upper()
        return f"{und}_{ot}:{side}"
    sym = str(trade.get("sym") or "").upper().strip()
    side = str(trade.get("side") or "BUY").upper().strip()
    return f"{sym}:{side}"


def _next_trading_days(date_str, n_days):
    try:
        d = datetime.strptime(str(date_str)[:10], "%Y-%m-%d").date()
    except Exception:
        d = M.now_ist().date()
    added = 0
    while added < n_days:
        d += timedelta(days=1)
        if d.weekday() < 5:
            added += 1
    return d.isoformat()


def classify_mistake(trade):
    """Diagnose the primary mistake behind a losing trade (returns (code, lesson_text))."""
    pnl = float(trade.get("realised_pnl") or 0)
    if pnl >= 0:
        return None, "Profitable execution — pattern reinforced."

    opened = _parse_ts(trade.get("opened_at"))
    closed = _parse_ts(trade.get("closed_at"))
    hold_mins = ((closed - opened).total_seconds() / 60.0) if (opened and closed and closed >= opened) else None
    reason = str(trade.get("reason") or "")
    close_reason = str(trade.get("close_reason") or "")
    chg = _extract_chg_pct(reason)
    pcr = _extract_pcr(trade)
    is_opt = trade.get("instrument") == "option" or bool(trade.get("opt_type"))
    ot = str(trade.get("opt_type") or "").upper()
    side = str(trade.get("side") or "BUY").upper()
    sl_hit = ("Stop-Loss" in close_reason) or ("Stop-Loss" in reason)

    if opened and (opened.hour == 9 and opened.minute < 40) and (hold_mins is None or hold_mins <= 20) and sl_hit:
        return (
            "OPENING_WHIPSAW",
            f"Stopped out in opening volatility ({opened.strftime('%H:%M')} IST) on {trade.get('sym')}; wait until 09:40 IST when opening whipsaws repeat.",
        )

    if is_opt and pcr is not None and side == "BUY":
        if (ot == "CE" and pcr < 0.85) or (ot == "PE" and pcr > 1.20):
            return (
                "COUNTER_TREND_PCR_TRAP",
                f"Bought {ot} on {trade.get('sym')} against PCR {pcr:.2f} and lost ₹{abs(pnl):,.0f}; block counter-PCR option entries.",
            )

    if chg is not None and abs(chg) >= 3.5:
        return (
            "CHASED_EXTENDED_MOVE",
            f"Chased an extended {chg:+.1f}% move on {trade.get('sym')} and took a loss; cap entry momentum chase below 3.0%.",
        )

    if opened and (opened.hour > 14 or (opened.hour == 14 and opened.minute >= 15)):
        code = "THETA_DECAY_LATE_ENTRY" if is_opt else "LATE_DAY_DECAY"
        return (
            code,
            f"Late-session entry ({opened.strftime('%H:%M')} IST) on {trade.get('sym')} lost value to theta/EOD decay; block entries after 14:15 IST.",
        )

    if sl_hit and hold_mins is not None and hold_mins <= 12:
        return (
            "FAST_STOP_OUT_TIGHT_SL",
            f"Stopped out within {int(hold_mins)}m on {trade.get('sym')}; widen option stop buffer slightly to avoid noise shakeouts.",
        )

    if is_opt:
        return (
            "OPTION_PREMIUM_LOSS",
            f"Option trade {trade.get('sym')} lost ₹{abs(pnl):,.0f}; cooldown this index+direction and tighten score threshold before re-entering.",
        )

    return (
        "SETUP_FAILED_DIRECTION",
        f"{trade.get('side')} {trade.get('sym')} failed (₹{abs(pnl):,.0f} loss); put {trade.get('sym')} {trade.get('side')} on cooldown to avoid repeating.",
    )


def _recompute_adaptive_rules(mem):
    """Derive concrete, auditable adaptive guardrails from accumulated mistake history."""
    mc = mem.get("mistake_counts") or {}
    ad = mem["adaptive"]

    # 1. Opening whipsaw protection
    ad["entry_start_ist"] = "09:40" if mc.get("OPENING_WHIPSAW", 0) >= 2 else "09:25"

    # 2. Fast stop-out protection (widen equity & option SL buffers gradually)
    fast_stops = mc.get("FAST_STOP_OUT_TIGHT_SL", 0)
    if fast_stops >= 4:
        ad["stop_pct"] = 1.2
        ad["option_sl_pct"] = 32.0
    elif fast_stops >= 2:
        ad["stop_pct"] = 1.0
        ad["option_sl_pct"] = 28.0
    else:
        ad["stop_pct"] = 0.8
        ad["option_sl_pct"] = 25.0

    # 3. Overextended chase protection
    ad["max_chase_pct"] = 3.0 if mc.get("CHASED_EXTENDED_MOVE", 0) >= 1 else 4.5

    # 4. Late-day theta decay protection
    late_losses = mc.get("LATE_DAY_DECAY", 0) + mc.get("THETA_DECAY_LATE_ENTRY", 0)
    if late_losses >= 1:
        ad["entry_end_ist"] = "14:15"
        ad["block_late_options"] = True
    else:
        ad["entry_end_ist"] = "15:10"
        ad["block_late_options"] = False

    # 5. Counter-PCR option trap protection
    ad["block_counter_pcr"] = mc.get("COUNTER_TREND_PCR_TRAP", 0) >= 1

    # 6. Raise minimum quant score requirement after repeated option losses
    opt_losses = mc.get("OPTION_PREMIUM_LOSS", 0) + mc.get("COUNTER_TREND_PCR_TRAP", 0)
    ad["min_quant_score"] = 85 if opt_losses >= 3 else (80 if opt_losses >= 2 else 70)

    today_str = M.now_ist().date().isoformat()
    rules = []
    if ad["entry_start_ist"] != "09:25":
        rules.append(f"Avoid opening whipsaws: auto-entry delayed to {ad['entry_start_ist']} IST")
    if ad["option_sl_pct"] > 25.0:
        rules.append(f"Widened option SL buffer to {ad['option_sl_pct']:.0f}% after fast stop-outs")
    if ad["max_chase_pct"] < 4.5:
        rules.append(f"No chasing extended moves above ±{ad['max_chase_pct']:.1f}%")
    if ad["entry_end_ist"] != "15:10":
        rules.append(f"Block late-session theta entries after {ad['entry_end_ist']} IST")
    if ad["block_counter_pcr"]:
        rules.append("Block counter-PCR option entries (CE requires PCR ≥ 0.85, PE requires PCR ≤ 1.20)")
    if ad["min_quant_score"] > 70:
        rules.append(f"Raised minimum option quant score to {ad['min_quant_score']}/120 after prior losses")

    for k, st in sorted((mem.get("symbol_side_stats") or {}).items()):
        bu = st.get("blocked_until")
        if bu and bu >= today_str:
            rules.append(f"Cooldown {k} until {bu} ({st.get('streak_losses', 1)} loss{'es' if st.get('streak_losses', 1) != 1 else ''}: {st.get('last_mistake', 'loss')})")

    mem["blocked_rules"] = rules[:25]


def record_trade_lesson(trade):
    """Learn immediately from a closed paper trade and persist updated rules."""
    if not isinstance(trade, dict):
        return None
    with LOCK:
        mem = _load()
        pnl = float(trade.get("realised_pnl") or 0)
        key = _key_for(trade)
        trade_day = str(trade.get("closed_at") or M.now_ist().strftime("%Y-%m-%d"))[:10]
        mem["total_reviewed"] = int(mem.get("total_reviewed", 0)) + 1

        stats = mem.setdefault("symbol_side_stats", {}).setdefault(key, {
            "wins": 0, "losses": 0, "streak_losses": 0,
            "last_loss_date": None, "blocked_until": None, "last_mistake": None,
        })

        if pnl >= 0:
            mem["wins"] = int(mem.get("wins", 0)) + 1
            stats["wins"] = int(stats.get("wins", 0)) + 1
            stats["streak_losses"] = 0
            stats["blocked_until"] = None
            mistake_code, lesson_txt = None, f"Win on {trade.get('sym')} (+₹{pnl:,.0f}) — setup validated."
        else:
            mem["losses"] = int(mem.get("losses", 0)) + 1
            stats["losses"] = int(stats.get("losses", 0)) + 1
            stats["streak_losses"] = int(stats.get("streak_losses", 0)) + 1
            stats["last_loss_date"] = trade_day
            mistake_code, lesson_txt = classify_mistake(trade)
            stats["last_mistake"] = mistake_code
            mc = mem.setdefault("mistake_counts", {})
            mc[mistake_code] = int(mc.get(mistake_code, 0)) + 1
            mp = mem.setdefault("mistake_pnl", {})
            mp[mistake_code] = round(float(mp.get(mistake_code, 0.0)) + abs(pnl), 2)
            # Never repeat the same losing setup: 1 trading day cooldown on 1st loss,
            # 5 trading days blocklist on 2+ consecutive losses on that setup.
            cooldown_days = 5 if stats["streak_losses"] >= 2 else 1
            stats["blocked_until"] = _next_trading_days(trade_day, cooldown_days)

        entry = {
            "at": M.now_ist().strftime("%Y-%m-%d %H:%M:%S"),
            "sym": trade.get("sym"),
            "side": trade.get("side"),
            "instrument": trade.get("instrument", "option"),
            "pnl": round(pnl, 2),
            "mistake": mistake_code,
            "lesson": lesson_txt,
            "blocked_until": stats.get("blocked_until"),
        }
        mem.setdefault("lessons", []).append(entry)
        mem["lessons"] = mem["lessons"][-40:]
        _recompute_adaptive_rules(mem)
        _save(mem)
        return entry


def evaluate_candidate(candidate, now_ist=None, log_avoided=True):
    """Check whether a proposed trade candidate violates any learned mistake guardrail.

    Returns (allowed: bool, reason: str | None).
    """
    now = now_ist or M.now_ist()
    today_str = now.date().isoformat()
    mins = now.hour * 60 + now.minute

    def _reject(mem, reason):
        if log_avoided:
            mem.setdefault("avoided_log", []).append({
                "at": now.strftime("%Y-%m-%d %H:%M:%S"),
                "sym": candidate.get("sym"),
                "side": candidate.get("side"),
                "reason": reason,
            })
            mem["avoided_log"] = mem["avoided_log"][-30:]
            _save(mem)
        return False, reason

    with LOCK:
        mem = _load()
        ad = mem.get("adaptive") or _default_memory()["adaptive"]

        # 1. Check learned entry time window
        sh, sm = [int(x) for x in str(ad.get("entry_start_ist", "09:25")).split(":")]
        eh, em = [int(x) for x in str(ad.get("entry_end_ist", "15:10")).split(":")]
        if mins < sh * 60 + sm:
            return _reject(mem, f"Learned guard: waiting until {ad['entry_start_ist']} IST to avoid opening whipsaws.")
        if mins > eh * 60 + em:
            return _reject(mem, f"Learned guard: skipping late-day theta entry after {ad['entry_end_ist']} IST.")

        # 2. Check symbol+side cooldown / repeat-mistake blocklist
        key = _key_for(candidate)
        st = (mem.get("symbol_side_stats") or {}).get(key)
        if st and st.get("blocked_until") and st["blocked_until"] >= today_str:
            return _reject(
                mem,
                f"Learned guard: {key} blocked until {st['blocked_until']} "
                f"after {st.get('streak_losses', 1)} loss(es) ({st.get('last_mistake')}).",
            )

        # 3. Check counter-PCR option trap guard
        pcr = candidate.get("pcr")
        ot = str(candidate.get("opt_type") or "").upper()
        side = str(candidate.get("side") or "BUY").upper()
        if ad.get("block_counter_pcr") and pcr is not None and side == "BUY":
            pcr_f = float(pcr)
            if ot == "CE" and pcr_f < 0.85:
                return _reject(mem, f"Learned guard: CE BUY blocked because PCR {pcr_f:.2f} < 0.85 (counter-trend trap).")
            if ot == "PE" and pcr_f > 1.20:
                return _reject(mem, f"Learned guard: PE BUY blocked because PCR {pcr_f:.2f} > 1.20 (counter-trend trap).")

        # 4. Check minimum quant score guard
        q_score = candidate.get("quant_score")
        min_qs = int(ad.get("min_quant_score", 70))
        if q_score is not None and float(q_score) < min_qs:
            return _reject(mem, f"Learned guard: quant score {q_score}/120 is below learned minimum {min_qs}/120.")

        # 5. Check overextended momentum chase guard
        chg = candidate.get("chg_pct")
        max_chase = float(ad.get("max_chase_pct", 4.5))
        if chg is not None and abs(float(chg)) > max_chase:
            return _reject(mem, f"Learned guard: {candidate.get('sym')} moved {float(chg):+.1f}% (exceeds ±{max_chase:.1f}% chase cap).")

    return True, None


def get_adaptive_params():
    """Current learned execution parameters (entry window, option SL %, min quant score, chase cap)."""
    with LOCK:
        mem = _load()
        return dict(mem.get("adaptive") or _default_memory()["adaptive"])


def run_daily_review(closed_trades, now_ist=None):
    """End-of-day self-review at 15:22 IST summarizing today's performance & rules for tomorrow."""
    now = now_ist or M.now_ist()
    today_str = now.date().isoformat()
    todays = [t for t in (closed_trades or []) if str(t.get("closed_at") or "").startswith(today_str)]
    pnl_today = round(sum(float(t.get("realised_pnl") or 0) for t in todays), 2)
    wins_today = sum(1 for t in todays if float(t.get("realised_pnl") or 0) >= 0)
    losses_today = len(todays) - wins_today

    with LOCK:
        mem = _load()
        _recompute_adaptive_rules(mem)
        review = {
            "date": today_str,
            "reviewed_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            "trades_closed": len(todays),
            "wins": wins_today,
            "losses": losses_today,
            "net_pnl": pnl_today,
            "active_guardrails": len(mem.get("blocked_rules") or []),
            "adaptive": dict(mem.get("adaptive") or {}),
        }
        reviews = [r for r in (mem.get("daily_reviews") or []) if r.get("date") != today_str]
        reviews.append(review)
        mem["daily_reviews"] = reviews[-20:]
        _save(mem)
        return review


def paper_learning_status():
    """Public snapshot of the self-learning mistake-avoidance engine for UI & API."""
    with LOCK:
        mem = _load()
        _recompute_adaptive_rules(mem)
        today_str = M.now_ist().date().isoformat()
        active_blocks = [
            {"key": k, "blocked_until": st["blocked_until"],
             "streak_losses": st.get("streak_losses", 0),
             "mistake": st.get("last_mistake")}
            for k, st in sorted((mem.get("symbol_side_stats") or {}).items())
            if st.get("blocked_until") and st["blocked_until"] >= today_str
        ]
        return {
            "enabled": True,
            "updated_at": mem.get("updated_at"),
            "total_reviewed": mem.get("total_reviewed", 0),
            "wins": mem.get("wins", 0),
            "losses": mem.get("losses", 0),
            "mistake_counts": mem.get("mistake_counts", {}),
            "mistake_pnl": mem.get("mistake_pnl", {}),
            "adaptive": mem.get("adaptive", {}),
            "active_blocks": active_blocks,
            "blocked_rules": mem.get("blocked_rules", []),
            "recent_lessons": (mem.get("lessons") or [])[-10:][::-1],
            "recent_avoided": (mem.get("avoided_log") or [])[-10:][::-1],
            "daily_reviews": (mem.get("daily_reviews") or [])[-5:][::-1],
        }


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
        "paper_learning": paper_learning_status(),
    }
