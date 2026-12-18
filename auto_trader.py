"""Autonomous daily paper-trader for Bharat Market Lab.

Runs on market time (IST) and:
  1. Ensures the local server is up.
  2. Manages exits: closes any open position that has hit its structural stop or target.
  3. OPTIONS ONLY: at the market open, deploys the TOP index-option setups
     from engines/options_selector once per day (6 live index chains), capped
     by per-trade (0.5%) and total (3%) stop-risk budgets. No cash-equity
     entries. F&O stock options are excluded with an honest unavailable reason.
  4. Flattens everything at 15:15 IST so each day starts clean.

Paper only. It never touches Dhan or places a real order.

Usage:
  python auto_trader.py --once        # one cycle (good for cron)
  python auto_trader.py --loop        # run continuously during market hours
  python auto_trader.py --once --dry-run
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import deep_screen as DS  # noqa: E402
from engines import options_selector as OS  # noqa: E402
from sx import market as M  # noqa: E402

API = os.environ.get("BML_API", "http://localhost:8810")
LOG_FILE = ROOT / "data" / "auto_trader.log"
VENV_PY = "/Users/lakshyalikhar/Downloads/bharat-market-lab-main/.venv/bin/python"

# tunables
MIN_SCORE = 55.0          # deep-screen quality bar
MAX_RISK_PCT_PER_TRADE = 0.5   # cap Rs risk on any single position at 0.5% of equity
MAX_TOTAL_RISK_PCT = 3.0       # cap Rs risk across all open positions at 3% of equity
MAX_NAMES = 25            # never spread across more than this many names per day
REDEPLOY_MIN = 5000.0     # don't bother deploying less than this (Rs)
EOD_FLATTEN = (15, 15)    # 15:15 IST flatten
ENTRY_START = (9, 20)     # allow entries after this IST time
OPTIONS_ENTRY_END = (15, 0)  # options may be entered any time after 09:20 until 15:00;
                              # daily-once guard still keeps it a single at-open basket.
DAILY_STATE = ROOT / "data" / "auto_trader_daily.json"


def log(msg: str) -> None:
    line = f"{M.now_ist().strftime('%Y-%m-%d %H:%M:%S')} IST  {msg}"
    print(line, flush=True)
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a") as f:
            f.write(line + "\n")
    except Exception:
        pass


def _api(path: str, body: dict | None = None, timeout: int = 60):
    url = API + path
    if body is None:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.load(r)
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def server_up() -> bool:
    try:
        _api("/api/health", timeout=5)
        return True
    except Exception:
        return False


def ensure_server() -> bool:
    if server_up():
        return True
    log("server down — starting app.py")
    try:
        subprocess.Popen(
            [VENV_PY, str(ROOT / "app.py")],
            cwd=str(ROOT),
            stdout=open(ROOT / "data" / "auto_server.log", "a"),
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except Exception as e:
        log(f"could not start server: {e}")
        return False
    for _ in range(24):  # up to 120 s
        time.sleep(5)
        if server_up():
            log("server is up")
            return True
    log("server did not come up in time")
    return False


def risk_of(p: dict) -> float:
    try:
        per_unit = abs(float(p["entry"]) - float(p["sl"])) if p.get("sl") else 0.0
        qty = float(p.get("qty") or 0)
        if p.get("instrument") == "option":
            return per_unit * qty * float(p.get("lot_size") or 1) + qty * float(p.get("cost_per_lot") or 0)
        return per_unit * qty
    except Exception:
        return 0.0


def _hit(p: dict) -> tuple[bool, float | None]:
    """Return (hit, exit_price) for a stop/target breach at the live price."""
    ltp = p.get("ltp")
    if ltp is None:
        return False, None
    ltp = float(ltp)
    if p["side"] == "BUY":
        if p.get("sl") and ltp <= float(p["sl"]):
            return True, float(p["sl"])
        if p.get("target") and ltp >= float(p["target"]):
            return True, float(p["target"])
    else:
        if p.get("sl") and ltp >= float(p["sl"]):
            return True, float(p["sl"])
        if p.get("target") and ltp <= float(p["target"]):
            return True, float(p["target"])
    return False, None


def manage_exits(pf: dict, dry: bool) -> int:
    closed = 0
    for p in pf.get("positions", []):
        hit, px = _hit(p)
        if not hit:
            continue
        if dry:
            log(f"DRY exit {p['sym']} {p['side']} at {px}")
            closed += 1
            continue
        try:
            d = _api("/api/paper/close", {"id": p["id"], "exit_price": px})
            cl = d.get("closed") or {}
            log(f"EXIT {p['sym']} {p['side']} qty {p['qty']} @ {px} realised Rs{cl.get('realised_pnl', 0):,.2f}")
            closed += 1
        except Exception as e:
            log(f"exit failed {p['sym']}: {e}")
    return closed


def flatten_all(pf: dict, dry: bool) -> int:
    n = 0
    for p in pf.get("positions", []):
        if dry:
            log(f"DRY flatten {p['sym']} {p['side']}")
            n += 1
            continue
        try:
            d = _api("/api/paper/close", {"id": p["id"], "exit_price": p.get("ltp")})
            cl = d.get("closed") or {}
            log(f"EOD FLAT {p['sym']} {p['side']} realised Rs{cl.get('realised_pnl', 0):,.2f}")
            n += 1
        except Exception as e:
            log(f"flatten failed {p['sym']}: {e}")
    return n


def deploy(pf: dict, dry: bool) -> int:
    equity = float(pf.get("equity") or 0)
    deployed = sum(float(p.get("qty") or 0) * float(p.get("entry") or 0) for p in pf.get("positions", []))
    budget = max(0.0, equity - deployed)
    if budget < REDEPLOY_MIN:
        log(f"deploy: budget Rs{budget:,.0f} below Rs{REDEPLOY_MIN:,.0f} — full capital already deployed")
        return 0

    # Risk budgets: equal notional alone is unsafe — a 3.2%-wide stop risks 3x a
    # 1%-wide stop for the same notional. Cap per-trade and aggregate stop risk.
    per_trade_risk_budget = equity * MAX_RISK_PCT_PER_TRADE / 100.0
    open_risk = sum(risk_of(p) for p in pf.get("positions", []))
    total_risk_left = max(0.0, equity * MAX_TOTAL_RISK_PCT / 100.0 - open_risk)
    if total_risk_left < 100:
        # A separate, small threshold: the notional REDEPLOY_MIN (Rs5,000) is
        # larger than the entire 3% risk budget (Rs3,000) and must not be reused here.
        log(f"deploy: risk budget exhausted (open Rs{open_risk:,.0f})")
        return 0

    open_syms = {p["sym"] for p in pf.get("positions", [])}
    today = M.now_ist().date().isoformat()
    traded_today = {c.get("sym") for c in pf.get("closed_trades", [])
                    if str(c.get("closed_at", "")).startswith(today)}

    out = DS.screen(min_score=MIN_SCORE)
    cands = [a for a in (out.get("buys", []) + out.get("shorts", []))
             if a["sym"] not in open_syms and a["sym"] not in traded_today]
    if not cands:
        log("deploy: no new names passed the deep screen")
        return 0
    cands = cands[:MAX_NAMES]
    notional_each = budget / len(cands)
    log(f"deploy: budget Rs{budget:,.0f} across {len(cands)} names = Rs{notional_each:,.0f} each")

    placed = 0
    for a in cands:
        entry = float(a["entry"])
        qty = int(notional_each // entry)
        # Cap by stop risk: never let one wide-stop name risk more than the
        # per-trade budget or eat more than the remaining total budget.
        risk_per_share = abs(entry - float(a.get("stop") or entry))
        if risk_per_share > 0:
            risk_cap = min(per_trade_risk_budget, total_risk_left)
            qty = min(qty, int(risk_cap // risk_per_share))
        if qty < 1:
            log(f"  skip {a['sym']}: budget/risk cap funds no share at {a['entry']}")
            continue
        total_risk_left -= qty * risk_per_share
        if dry:
            log(f"  DRY PLACE {a['sym']} {a['side']} qty {qty} entry {a['entry']} sl {a['stop']} tgt {a['target']} score {a['score']}")
            placed += 1
            continue
        try:
            d = _api("/api/paper/order", {
                "sym": a["sym"], "side": a["side"], "qty": qty,
                "entry": a["entry"], "sl": a["stop"], "target": a["target"],
                "reason": f"Auto deep-screen: score {a['score']}, {a['struct']}, R:R {a['rr']}, {a['pct']:+.1f}%",
            })
            if d.get("ok"):
                log(f"  PLACE {a['sym']:<12} {a['side']:<5} qty {qty:>5} entry {a['entry']:>9} sl {a['stop']:>9} tgt {a['target']:>9} score {a['score']}")
                placed += 1
            else:
                log(f"  place failed {a['sym']}: {d.get('error')}")
        except Exception as e:
            log(f"  place error {a['sym']}: {e}")
    return placed


def _load_daily() -> dict:
    try:
        return json.loads(DAILY_STATE.read_text())
    except Exception:
        return {}


def _save_daily(d: dict) -> None:
    try:
        DAILY_STATE.parent.mkdir(parents=True, exist_ok=True)
        DAILY_STATE.write_text(json.dumps(d))
    except Exception as e:
        log(f"could not save daily state: {e}")


def deploy_best(pf: dict, dry: bool) -> int:
    """Place the top best-strategy setups once, at the market open.

    Uses engines.best_strategy (regime-ranked 23-strategy library) to pick the
    day's paper trades. Applies the same per-trade (0.5%) and total (3%) stop
    risk caps as the deep-screen deploy, and never leverages capital.
    """
    equity = float(pf.get("equity") or 0)
    today = M.now_ist().date().isoformat()
    daily = _load_daily()
    key = f"best_{today}"
    if daily.get(key) in ("done", "none"):
        log(f"best-at-open: already handled today ({daily[key]})")
        return 0

    deployed = sum(float(p.get("qty") or 0) * float(p.get("entry") or 0) for p in pf.get("positions", []))
    budget = max(0.0, equity - deployed)
    open_syms = {p["sym"] for p in pf.get("positions", [])}
    traded_today = {c.get("sym") for c in pf.get("closed_trades", [])
                    if str(c.get("closed_at", "")).startswith(today)}

    open_risk = sum(risk_of(p) for p in pf.get("positions", []))
    total_risk_left = max(0.0, equity * MAX_TOTAL_RISK_PCT / 100.0 - open_risk)
    per_trade_budget = equity * MAX_RISK_PCT_PER_TRADE / 100.0
    if budget < 100 or total_risk_left < 100:
        log("best-at-open: no capital/risk budget left")
        return 0

    out = BS.best_strategy(capital=equity, risk_pct=MAX_RISK_PCT_PER_TRADE,
                           limit=MAX_NAMES)
    top = out.get("top") or []
    if not top:
        # No signals yet (bars may still be warming at the open) — let a later
        # cycle in the window retry. A completed empty scan is recorded once.
        if out.get("evaluated", 0) > 0:
            daily[key] = "none"
            _save_daily(daily)
            log(f"best-at-open: scan complete ({out['evaluated']} evaluated), no qualifying setups")
        else:
            log("best-at-open: no setups yet — will retry in the open window")
        return 0

    log(f"best-at-open: regime {out.get('regime', '?')} | {len(top)} setups from best-strategy")
    placed = 0
    placed_notional = 0.0
    for s in top:
        sym = s.get("sym")
        if not sym or sym in open_syms or sym in traded_today:
            continue
        raw = s.get("side") or s.get("direction")
        side = "BUY" if str(raw).upper() in ("LONG", "BUY") else "SHORT"
        try:
            entry = float(s["entry"])
            sl = float(s["sl"])
            target = float(s.get("t2") or s.get("target") or 0)
        except (TypeError, ValueError, KeyError):
            continue
        risk_ps = abs(entry - sl)
        if entry <= 0 or risk_ps <= 0 or target <= 0:
            continue
        qty = int(s.get("qty") or 0)
        cap_qty = int(min(per_trade_budget, total_risk_left) // risk_ps)
        qty = min(qty, cap_qty)
        # no leverage: never exceed remaining notional budget
        qty = min(qty, int((budget - placed_notional) // entry))
        if qty < 1:
            continue

        risk = qty * risk_ps
        total_risk_left -= risk
        placed_notional += qty * entry
        reason = (f"Best strategy: {s.get('strategy', '?')} | {out.get('regime', '?')} | "
                  f"score {s.get('quant_score', 0)}/120 | R:R {s.get('net_rr', 0)}")
        if dry:
            log(f"  DRY BEST {sym} {side} qty {qty} entry {entry} sl {sl} tgt {target} {reason}")
            placed += 1
            continue
        try:
            d = _api("/api/paper/order", {
                "sym": sym, "side": side, "qty": qty,
                "entry": entry, "sl": sl, "target": target, "reason": reason,
            })
            if d.get("ok"):
                log(f"  BEST {sym:<12} {side:<5} qty {qty:>5} entry {entry:>9} sl {sl:>9} tgt {target:>9} {reason}")
                placed += 1
            else:
                log(f"  best place failed {sym}: {d.get('error')}")
        except Exception as e:
            log(f"  best place error {sym}: {e}")

    if placed:
        daily[key] = "done"
        _save_daily(daily)
    return placed


def deploy_options(pf: dict, dry: bool) -> int:
    """Place the top index-option setups once, at the market open.

    Options only: cash-equity entries are never placed here. Applies the
    0.5% per-trade / 3% total stop-risk caps (option-aware, lots x lot size)
    and never leverages capital. Only /api/paper/order is used.
    """
    equity = float(pf.get("equity") or 0)
    today = M.now_ist().date().isoformat()
    daily = _load_daily()
    key = f"opt_{today}"
    if daily.get(key) in ("done", "none"):
        log(f"options-at-open: already handled today ({daily[key]})")
        return 0

    deployed = sum(float(p.get("qty") or 0) * float(p.get("entry") or 0) *
                   (float(p.get("lot_size") or 1) if p.get("instrument") == "option" else 1)
                   for p in pf.get("positions", []))
    budget = max(0.0, equity - deployed)
    open_keys = {(p.get("underlying") or p["sym"], p.get("opt_type")) for p in pf.get("positions", [])}
    traded_today = {(c.get("underlying") or c.get("sym"), c.get("opt_type"))
                    for c in pf.get("closed_trades", [])
                    if str(c.get("closed_at", "")).startswith(today)}

    open_risk = sum(risk_of(p) for p in pf.get("positions", []))
    total_risk_left = max(0.0, equity * MAX_TOTAL_RISK_PCT / 100.0 - open_risk)
    per_trade_budget = equity * MAX_RISK_PCT_PER_TRADE / 100.0
    if budget < 100 or total_risk_left < 100:
        log("options-at-open: no capital/risk budget left")
        return 0

    out = OS.scan_options(capital=equity, risk_pct=MAX_RISK_PCT_PER_TRADE,
                          limit=MAX_NAMES)
    top = out.get("top") or []
    if not top:
        if out.get("evaluated", 0) > 0:
            daily[key] = "none"
            _save_daily(daily)
            log(f"options-at-open: scan complete, no qualifying option setups; "
                f"{len(out.get('unavailable', []))} underlyings unavailable")
        else:
            log("options-at-open: no setups yet — will retry in the open window")
        return 0

    log(f"options-at-open: {out.get('scope', '?')} | {len(top)} setups, "
        f"{len(out.get('unavailable', []))} unavailable")
    placed = 0
    placed_notional = 0.0
    for s in top:
        sym = s.get("sym")
        opt_type = s.get("opt_type")
        if not sym or (sym, opt_type) in open_keys or (sym, opt_type) in traded_today:
            continue
        if s.get("instrument") != "option":
            continue
        try:
            entry = float(s["entry"])
            sl = float(s["sl"])
            target = float(s["target"])
            lot = int(s.get("lot_size") or 1)
            strike = float(s.get("strike") or 0)
            cost = float(s.get("cost_per_lot") or 0)
        except (TypeError, ValueError, KeyError):
            continue
        risk_ps = abs(entry - sl)
        if entry <= 0 or risk_ps <= 0 or target <= 0 or lot <= 0:
            continue
        risk_per_lot = risk_ps * lot + cost
        lots = int(s.get("qty") or 0)
        lots = min(lots, int(per_trade_budget // risk_per_lot), int(total_risk_left // risk_per_lot))
        lots = min(lots, int((budget - placed_notional) // (entry * lot)))
        if lots < 1:
            continue

        risk = lots * risk_per_lot
        total_risk_left -= risk
        placed_notional += lots * entry * lot
        reason = (f"Best option: {s.get('strategy', '?')} | score {s.get('quant_score', 0)}/120 | "
                  f"R:R {s.get('net_rr', 0)} | max loss Rs{s.get('max_loss', 0)}")
        if dry:
            log(f"  DRY OPT {sym:<10} {opt_type:<3} {strike} lots {lots} prem {entry} sl {sl} tgt {target} {reason}")
            placed += 1
            continue
        try:
            d = _api("/api/paper/order", {
                "sym": sym, "side": "BUY", "qty": lots,
                "entry": entry, "sl": sl, "target": target, "reason": reason,
                "instrument": "option", "underlying": sym, "opt_type": opt_type,
                "strike": strike, "lot_size": lot, "cost_per_lot": cost,
            })
            if d.get("ok"):
                log(f"  OPT {sym:<10} {opt_type:<3} {strike:<8} lots {lots:>2} prem {entry:>8} "
                    f"sl {sl:>8} tgt {target:>8} {reason}")
                placed += 1
            else:
                log(f"  option place failed {sym} {opt_type}: {d.get('error')}")
        except Exception as e:
            log(f"  option place error {sym} {opt_type}: {e}")

    if placed:
        daily[key] = "done"
        _save_daily(daily)
    return placed


def run_cycle(dry: bool = False) -> dict:
    now = M.now_ist()
    status = M.market_status(now)
    hm = (now.hour, now.minute)
    trading_day = M.is_trading_day(now.date())
    flat_window = trading_day and EOD_FLATTEN <= hm < (15, 35)
    if status != "open" and not flat_window:
        return {"time": now.isoformat(), "status": status, "action": "skip (market closed)"}

    if not ensure_server():
        return {"time": now.isoformat(), "status": status, "action": "skip (server unavailable)"}

    pf = _api("/api/paper/portfolio")
    log(f"cycle: {status} | equity Rs{pf['equity']:,.2f} | open {len(pf['positions'])} | unrealised Rs{pf['unrealised_pnl']:,.2f}")

    # 1) EOD flatten
    if flat_window:
        n = flatten_all(pf, dry)
        return {"time": now.isoformat(), "status": status, "action": f"EOD flatten {n}"}

    # 2) manage exits
    exits = manage_exits(pf, dry)
    if exits:
        pf = _api("/api/paper/portfolio")

    # 3) OPTIONS ONLY — entries after ENTRY_START, selected at the open.
    entries = 0
    if hm >= ENTRY_START:
        today = now.date().isoformat()
        opt_state = _load_daily().get(f"opt_{today}")
        in_open_window = ENTRY_START <= hm < OPTIONS_ENTRY_END
        if in_open_window and opt_state is None:
            entries = deploy_options(pf, dry)
        elif not in_open_window:
            log("outside options entry window (09:20-15:00); no cash-equity redeploy")
    

    return {"time": now.isoformat(), "status": status,
            "action": f"exits {exits}, entries {entries}", "equity": pf["equity"]}


def loop(interval: int = 120, dry: bool = False) -> None:
    log(f"auto-trader loop started (interval {interval}s, dry={dry})")
    while True:
        try:
            out = run_cycle(dry=dry)
            # Check every `interval` even when closed -- the old 10-minute
            # skip-sleep could miss the 20-minute 09:20 open-entry window.
            time.sleep(interval)
        except KeyboardInterrupt:
            log("stopped")
            break
        except Exception as e:
            log(f"cycle error: {e}")
            time.sleep(interval)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--interval", type=int, default=120)
    args = ap.parse_args()
    if args.loop:
        loop(interval=args.interval, dry=args.dry_run)
    else:
        print(json.dumps(run_cycle(dry=args.dry_run), indent=2))
