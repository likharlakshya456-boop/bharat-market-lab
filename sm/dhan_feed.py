"""DhanHQ real-time WebSocket & account integration for Bharat Market Lab."""

import json
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import breakers as B

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.dhan.co/v2"
LIVE_TICKS = {}
_TICK_CALLBACKS = []
_STREAM_THREAD = None
_STREAM_RUNNING = False
_STREAM_ERROR = None
_STATUS_CACHE = {"at": 0.0, "data": None}
_STATUS_TTL = 30


def on_tick(cb):
    """Register a lightweight callback(security_id, ltp, ts) invoked on every WebSocket tick."""
    if callable(cb) and cb not in _TICK_CALLBACKS:
        _TICK_CALLBACKS.append(cb)


def _load_env():
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ[k.strip()] = v.strip()


def _creds():
    _load_env()
    return os.environ.get("DHAN_CLIENT_ID", "").strip(), os.environ.get("DHAN_ACCESS_TOKEN", "").strip()


def _get(path, timeout=8):
    """Read-only Dhan REST call using the access token from .env.

    Guarded by the shared breaker: an expired token (401) opens the breaker for
    5 minutes instead of repeating a doomed request on every poll.
    """
    prov = "dhan"
    if not B.allow(prov):
        raise B.BreakerOpen(prov, B.retry_after(prov))
    cid, tok = _creds()
    if not cid or not tok:
        raise RuntimeError("DHAN_CLIENT_ID or DHAN_ACCESS_TOKEN missing")
    req = urllib.request.Request(
        API + path,
        headers={"access-token": tok, "client-id": cid, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        retry = 300.0 if e.code in (401, 403) else (120.0 if e.code == 429 else None)
        B.record(prov, False, retry_after_sec=retry, error=f"HTTP {e.code}")
        raise
    except Exception as e:
        B.record(prov, False, error=type(e).__name__)
        raise
    B.record(prov, True)
    return data


def get_client():
    _load_env()
    cid = os.environ.get("DHAN_CLIENT_ID", "").strip()
    tok = os.environ.get("DHAN_ACCESS_TOKEN", "").strip()
    if not cid or not tok:
        return None
    from dhanhq import DhanContext, dhanhq
    return dhanhq(DhanContext(cid, tok))


def start_stream():
    global _STREAM_THREAD, _STREAM_RUNNING, _STREAM_ERROR
    if _STREAM_THREAD and _STREAM_THREAD.is_alive():
        return True
    cid, tok = _creds()
    if not cid or not tok:
        _STREAM_ERROR = "DHAN_CLIENT_ID or DHAN_ACCESS_TOKEN missing"
        return False
    st = status()
    if not st.get("live_data"):
        _STREAM_ERROR = st.get("note") or st.get("error") or "Dhan live data unavailable"
        return False
    _STREAM_ERROR = None

    def _run():
        global _STREAM_RUNNING, _STREAM_ERROR
        from dhanhq import DhanContext
        from dhanhq.marketfeed import MarketFeed
        instruments = [
            (MarketFeed.IDX, "13", MarketFeed.Ticker),   # NIFTY 50
            (MarketFeed.IDX, "25", MarketFeed.Ticker),   # BANK NIFTY
            (MarketFeed.IDX, "51", MarketFeed.Ticker),   # SENSEX
        ]
        while True:
            try:
                _STREAM_RUNNING = True
                feed = MarketFeed(DhanContext(cid, tok), instruments, "v2")
                feed.run_forever()
                while True:
                    data = feed.get_data()
                    if isinstance(data, dict) and data.get("security_id"):
                        sid = str(data["security_id"])
                        ltp = data.get("LTP")
                        ts = time.time()
                        LIVE_TICKS[sid] = {"ltp": ltp, "ts": ts}
                        for cb in list(_TICK_CALLBACKS):
                            try:
                                cb(sid, ltp, ts)
                            except Exception:
                                pass
            except Exception as e:
                _STREAM_RUNNING = False
                _STREAM_ERROR = str(e)
                time.sleep(5)

    _STREAM_THREAD = threading.Thread(target=_run, daemon=True)
    _STREAM_THREAD.start()
    return True


def get_ticks():
    return dict(LIVE_TICKS)


def status():
    """Read-only account status: token validity, Data API entitlement, funds.

    `connected` means Dhan accepted the token (profile call). `live_data` means the
    paid Data API plan is active, which is what market quotes/WebSocket require.
    """
    now = time.time()
    if _STATUS_CACHE["data"] and now - _STATUS_CACHE["at"] < _STATUS_TTL:
        return dict(_STATUS_CACHE["data"])

    cid, tok = _creds()
    out = {
        "connected": False,
        "authenticated": False,
        "live_data": False,
        "client_id": cid,
        "data_plan": None,
        "data_validity": None,
        "token_validity": None,
        "stream_running": _STREAM_RUNNING,
        "stream_error": _STREAM_ERROR,
        "tick_count": len(LIVE_TICKS),
        "fund_limits": None,
    }
    if not cid or not tok:
        out["error"] = "DHAN_CLIENT_ID or DHAN_ACCESS_TOKEN missing"
        return out

    try:
        prof = _get("/profile")
        out["authenticated"] = True
        out["connected"] = True
        out["data_plan"] = prof.get("dataPlan")
        out["data_validity"] = prof.get("dataValidity")
        out["token_validity"] = prof.get("tokenValidity")
        out["live_data"] = str(prof.get("dataPlan") or "").lower() == "active"
        if not out["live_data"]:
            out["note"] = (
                "Dhan Data API is not active on this account, so live quotes and the "
                "WebSocket feed are blocked (error 806). Activate it at web.dhan.co -> "
                "Profile -> Get Trading & Data APIs -> Data APIs."
            )
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="ignore")[:200]
        if e.code == 401:
            # explicit re-authentication state; never echo the provider body
            out["auth_error"] = True
            out["error"] = "Dhan authentication failed (401). Refresh DHAN_ACCESS_TOKEN in .env."
        else:
            out["error"] = f"HTTP {e.code}: {body}"
        return out
    except B.BreakerOpen as e:
        out["backoff"] = True
        out["retry_after_sec"] = round(e.retry_after, 1)
        out["error"] = str(e)
        return out
    except Exception as e:
        out["error"] = str(e)
        return out

    try:
        out["fund_limits"] = _get("/fundlimit")
    except Exception as e:
        out["fund_limits"] = {"error": str(e)}

    _STATUS_CACHE.update(at=now, data=dict(out))
    return out


_ACCT_CACHE = {"at": 0.0, "data": None}
_ACCT_TTL = 10


def _num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def account(force=False):
    """Read-only live account: funds, open positions and today's orders.

    Uses Dhan's own realised/unrealised fields rather than recomputing them, so the
    numbers match the broker statement exactly. Never places or modifies an order.
    """
    now = time.time()
    # a failing auth is cached much longer: retrying a 401 every 10s is pointless
    ttl = 300 if (_ACCT_CACHE["data"] or {}).get("auth_error") else _ACCT_TTL
    if not force and _ACCT_CACHE["data"] and now - _ACCT_CACHE["at"] < ttl:
        return dict(_ACCT_CACHE["data"])

    cid, tok = _creds()
    out = {"connected": False, "as_of": now, "client_id": cid, "funds": None, "positions": [],
           "orders": [], "summary": {}, "manual_only": True}
    if not cid or not tok:
        out["error"] = "DHAN_CLIENT_ID or DHAN_ACCESS_TOKEN missing"
        return out

    errors = {}
    try:
        funds = _get("/fundlimit")
        out["connected"] = True
        out["funds"] = {
            "available": _num(funds.get("availabelBalance")),
            "sod_limit": _num(funds.get("sodLimit")),
            "collateral": _num(funds.get("collateralAmount")),
            "utilised": _num(funds.get("utilizedAmount")),
            "withdrawable": _num(funds.get("withdrawableBalance")),
        }
    except Exception as e:
        errors["funds"] = str(e)

    try:
        raw = _get("/positions") or []
        pos = []
        realised_all = 0.0
        closed = 0
        for p in raw:
            qty = int(_num(p.get("netQty")))
            realised_all += _num(p.get("realizedProfit"))
            if qty == 0:
                closed += 1
                continue
            pos.append({
                "symbol": p.get("tradingSymbol"),
                "segment": p.get("exchangeSegment"),
                "product": p.get("productType"),
                "qty": qty,
                "buy_avg": _num(p.get("buyAvg")),
                "sell_avg": _num(p.get("sellAvg")),
                "ltp": _num(p.get("lastTradedPrice")),
                "realised": _num(p.get("realizedProfit")),
                "unrealised": _num(p.get("unrealizedProfit")),
            })
        out["positions"] = pos
        out["realised"] = round(realised_all, 2)
        out["closed_positions"] = closed
    except Exception as e:
        errors["positions"] = str(e)
        out["realised"] = 0.0
        out["closed_positions"] = 0

    try:
        raw = _get("/orders") or []
        orders = []
        for o in raw:
            orders.append({
                "id": o.get("orderId"),
                "symbol": o.get("tradingSymbol"),
                "side": o.get("transactionType"),
                "qty": int(_num(o.get("quantity"))),
                "filled": int(_num(o.get("filledQty"))),
                "price": _num(o.get("price")),
                "avg": _num(o.get("averagePrice")),
                "status": o.get("orderStatus"),
                "type": o.get("orderType"),
                "time": o.get("createTime"),
            })
        out["orders"] = orders[:25]
    except Exception as e:
        errors["orders"] = str(e)

    if errors:
        out["errors"] = errors
        if any("401" in msg or "Unauthorized" in msg or "Unauthorised" in msg
               for msg in errors.values()):
            out["auth_error"] = True
            out["error"] = "Dhan authentication failed (401). Refresh DHAN_ACCESS_TOKEN in .env."
        if any("backed off" in msg for msg in errors.values()):
            out["backoff"] = True
            out["retry_after_sec"] = round(B.retry_after("dhan"), 1)
    realised = out.get("realised") or 0.0
    unrealised = sum(p["unrealised"] for p in out["positions"])
    out["summary"] = {
        "open_positions": len(out["positions"]),
        "closed_positions": out.get("closed_positions") or 0,
        "realised": round(realised, 2),
        "unrealised": round(unrealised, 2),
        "total": round(realised + unrealised, 2),
        "pending_orders": sum(1 for o in out["orders"] if str(o.get("status") or "").upper() in
                              {"TRANSIT", "PENDING", "OPEN", "PART_TRADED"}),
    }
    _ACCT_CACHE.update(at=now, data=dict(out))
    return out

