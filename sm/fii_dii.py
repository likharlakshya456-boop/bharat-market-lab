"""FII / DII Institutional Flow Desk (NSE Cash + Participant-Wise F&O OI).

Uses NSE's public cash FII/DII endpoint via sm.nse.fetch_url (no auth) and
persists every fetched trading day to data/fii_dii_history.json so an honest
rolling history accumulates over time. Participant-wise F&O OI can also be
loaded from data/fii_fao_oi.json (or imported via CSV) without ever fabricating
numbers.
"""

import csv
import io
import json
import threading
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from sx import market as M
from . import nse as NSE
from . import quote_contract as Q

ROOT = Path(__file__).resolve().parent.parent
CASH_HISTORY_FILE = ROOT / "data" / "fii_dii_history.json"
FAO_CACHE_FILE = ROOT / "data" / "fii_fao_oi.json"

NSE_FII_PATH = "/api/fiidiiTradeReact"
NSE_FII_REFERER_PATH = "/reports/fii-dii"

_LOCK = threading.Lock()
_MEM_CACHE = {"ts": 0.0, "payload": None}
_TTL_SEC = 900.0  # 15 minutes


def _num(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, str):
        v = v.strip().replace(",", "")
        if not v or v in ("-", "NA", "N/A"):
            return None
    try:
        f = float(v)
        return round(f, 2) if f == f else None
    except (TypeError, ValueError):
        return None


def _parse_nse_date(s: str) -> str | None:
    s = str(s or "").strip()
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def parse_cash_rows(rows) -> dict | None:
    """Pure: parse NSE fiidiiTradeReact JSON list into one structured daily row."""
    if not isinstance(rows, list) or not rows:
        return None
    fii = dii = None
    raw_date = None
    for r in rows:
        if not isinstance(r, dict):
            continue
        cat = str(r.get("category") or "").upper()
        if not raw_date and r.get("date"):
            raw_date = str(r.get("date")).strip()
        if "FII" in cat or "FPI" in cat:
            fii = r
        elif "DII" in cat:
            dii = r
    if not fii and not dii:
        return None
    iso_date = _parse_nse_date(raw_date) or M.now_ist().date().isoformat()
    return {
        "date": iso_date,
        "display_date": raw_date or iso_date,
        "fii_buy": _num((fii or {}).get("buyValue")),
        "fii_sell": _num((fii or {}).get("sellValue")),
        "fii_net": _num((fii or {}).get("netValue")),
        "dii_buy": _num((dii or {}).get("buyValue")),
        "dii_sell": _num((dii or {}).get("sellValue")),
        "dii_net": _num((dii or {}).get("netValue")),
        "unit": "INR_CR",
        "source": "nse_fiidii",
    }


def parse_fao_participant_csv(text: str, date_iso: str) -> dict | None:
    """Pure: parse NSE participant-wise F&O OI CSV text into structured metrics."""
    if not text or "Client Type" not in text:
        return None
    lines = [ln for ln in text.splitlines() if ln.strip()]
    header_idx = None
    for i, ln in enumerate(lines):
        if "Client Type" in ln:
            header_idx = i
            break
    if header_idx is None:
        return None
    reader = csv.DictReader(io.StringIO("\n".join(lines[header_idx:])))
    participants = []
    fii_row = None
    for row in reader:
        clean = {str(k or "").strip(): str(v or "").strip() for k, v in row.items() if k}
        ctype = clean.get("Client Type", "").strip()
        if not ctype or ctype.upper() == "TOTAL":
            continue
        idx_fl = _num(clean.get("Future Index Long"))
        idx_fs = _num(clean.get("Future Index Short"))
        stk_fl = _num(clean.get("Future Stock Long"))
        stk_fs = _num(clean.get("Future Stock Short"))
        opt_cl = _num(clean.get("Option Index Call Long"))
        opt_cs = _num(clean.get("Option Index Call Short"))
        opt_pl = _num(clean.get("Option Index Put Long"))
        opt_ps = _num(clean.get("Option Index Put Short"))
        long_pct = None
        if idx_fl is not None and idx_fs is not None and (idx_fl + idx_fs) > 0:
            long_pct = round(idx_fl / (idx_fl + idx_fs) * 100.0, 2)
        entry = {
            "client_type": ctype,
            "idx_fut_long": int(idx_fl) if idx_fl is not None else None,
            "idx_fut_short": int(idx_fs) if idx_fs is not None else None,
            "idx_fut_net": int(idx_fl - idx_fs) if (idx_fl is not None and idx_fs is not None) else None,
            "idx_fut_long_pct": long_pct,
            "stk_fut_net": int(stk_fl - stk_fs) if (stk_fl is not None and stk_fs is not None) else None,
            "idx_call_net": int(opt_cl - opt_cs) if (opt_cl is not None and opt_cs is not None) else None,
            "idx_put_net": int(opt_pl - opt_ps) if (opt_pl is not None and opt_ps is not None) else None,
        }
        participants.append(entry)
        if ctype.upper() in ("FII", "FPI"):
            fii_row = entry

    if not participants:
        return None
    return {
        "date": date_iso,
        "source": "nse_fao_participant_oi",
        "fii_idx_fut_long": (fii_row or {}).get("idx_fut_long"),
        "fii_idx_fut_short": (fii_row or {}).get("idx_fut_short"),
        "fii_idx_fut_net": (fii_row or {}).get("idx_fut_net"),
        "fii_long_pct": (fii_row or {}).get("idx_fut_long_pct"),
        "fii_idx_call_net": (fii_row or {}).get("idx_call_net"),
        "fii_idx_put_net": (fii_row or {}).get("idx_put_net"),
        "participants": participants,
    }


def _load_json(path: Path, default):
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return default


def _save_json(path: Path, data):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass


def _upsert_cash_history(entry: dict) -> list[dict]:
    hist = _load_json(CASH_HISTORY_FILE, [])
    if not isinstance(hist, list):
        hist = []
    by_date = {r.get("date"): r for r in hist if isinstance(r, dict) and r.get("date")}
    if entry and entry.get("date"):
        by_date[entry["date"]] = entry
    ordered = sorted(by_date.values(), key=lambda r: r["date"])[-30:]
    _save_json(CASH_HISTORY_FILE, ordered)
    return ordered


def _fetch_live_cash() -> dict | None:
    try:
        raw = NSE.fetch_url(
            NSE.BASE + NSE_FII_PATH,
            timeout=12,
            referer=NSE.BASE + NSE_FII_REFERER_PATH,
            provider="nse_fii",
        )
        return parse_cash_rows(raw)
    except Exception:
        return None


def _fetch_live_fao_oi() -> dict | None:
    """Fetch latest NSE participant-wise F&O OI CSV from NSE archives (last 6 calendar days)."""
    import http.client
    today = M.now_ist().date()
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "text/csv,text/plain,*/*",
    }
    host = "nsearchives.nseindia.com"
    for offset in range(0, 7):
        d = today - timedelta(days=offset)
        if d.weekday() >= 5:
            continue
        ddmmyyyy = d.strftime("%d%m%Y")
        path = f"/content/nsccl/fao_participant_oi_{ddmmyyyy}.csv"
        try:
            conn = http.client.HTTPSConnection(host, timeout=8)
            conn.request("GET", path, headers=headers)
            resp = conn.getresponse()
            body = resp.read().decode("utf-8", "ignore") if resp.status == 200 else ""
            conn.close()
            if not body:
                continue
            parsed = parse_fao_participant_csv(body, d.isoformat())
            if parsed:
                _save_json(FAO_CACHE_FILE, parsed)
                return parsed
        except Exception:
            continue
    return None


def payload(force: bool = False) -> dict:
    """Return FII/DII Cash net flows, rolling history, and Participant-Wise F&O OI."""
    now = time.time()
    with _LOCK:
        if not force and _MEM_CACHE["payload"] is not None and (now - _MEM_CACHE["ts"]) < _TTL_SEC:
            return _MEM_CACHE["payload"]

    live_cash = _fetch_live_cash()
    if live_cash:
        history = _upsert_cash_history(live_cash)
        cash_status = "fresh"
    else:
        history = _load_json(CASH_HISTORY_FILE, [])
        if not isinstance(history, list):
            history = []
        cash_status = "cached" if history else "unavailable"

    latest_cash = history[-1] if history else None
    recent_10 = history[-10:]
    fii_10d_sum = round(sum(r["fii_net"] for r in recent_10 if r.get("fii_net") is not None), 2) if recent_10 else None
    dii_10d_sum = round(sum(r["dii_net"] for r in recent_10 if r.get("dii_net") is not None), 2) if recent_10 else None

    live_fao = _fetch_live_fao_oi()
    if live_fao:
        fao_oi = live_fao
        fao_status = "fresh"
    else:
        cached_fao = _load_json(FAO_CACHE_FILE, None)
        fao_oi = cached_fao if isinstance(cached_fao, dict) else None
        fao_status = "cached" if fao_oi else "unavailable"

    overall_status = "fresh" if cash_status == "fresh" else (
        "cached" if (latest_cash or fao_oi) else "unavailable"
    )

    out = {
        "status": overall_status,
        "cash_status": cash_status,
        "fao_status": fao_status,
        "fetched_at": Q.iso_utc(now),
        "cash": latest_cash,
        "history": recent_10,
        "rolling": {
            "days": len(recent_10),
            "fii_net_sum": fii_10d_sum,
            "dii_net_sum": dii_10d_sum,
            "combined_net_sum": (
                round(fii_10d_sum + dii_10d_sum, 2)
                if (fii_10d_sum is not None and dii_10d_sum is not None)
                else None
            ),
        },
        "fao_oi": fao_oi,
        "note": (
            "Provisional NSE cash FII/DII flows (INR Cr) and participant-wise F&O open interest. "
            "Rolling history grows automatically as each trading day is published by NSE."
        ),
    }
    with _LOCK:
        _MEM_CACHE.update(ts=now, payload=out)
    return out
