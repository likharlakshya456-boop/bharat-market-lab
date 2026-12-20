"""Intraday OI & ATM Straddle Tracker (3-minute time-series snapshots).

Records live option-chain snapshots for NIFTY, BANKNIFTY, and SENSEX during open
market hours into append-only per-day JSONL files under data/oi_intraday/.
Never fabricates historical points: if the market is closed or no snapshots were
captured yet for a day, returns an honest empty or last-recorded session series.
"""

import json
import threading
import time
from datetime import datetime
from pathlib import Path

from sx import market as M
from . import option_chain as OC
from . import quote_contract as Q

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data" / "oi_intraday"
TRACKED_SYMS = ("NIFTY", "BANKNIFTY", "SENSEX")
_LOCK = threading.Lock()


def _day_file(sym: str, day_iso: str) -> Path:
    safe_sym = "".join(ch for ch in str(sym or "NIFTY").upper() if ch.isalnum()) or "NIFTY"
    return DATA_DIR / f"{safe_sym}_{day_iso}.jsonl"


def _bucket_label(dt_ist: datetime, bucket_min: int = 3) -> str:
    minute = (dt_ist.minute // bucket_min) * bucket_min
    return f"{dt_ist.hour:02d}:{minute:02d}"


def extract_point(chain: dict, now_ist: datetime | None = None) -> dict | None:
    """Pure: convert an option_chain.fetch() payload into one time-series point."""
    if not isinstance(chain, dict) or chain.get("error"):
        return None
    spot = Q.num(chain.get("spot"))
    if spot is None or spot <= 0:
        return None
    now_ist = now_ist or M.now_ist()
    atm = chain.get("atm")
    rows = chain.get("chain") or []
    atm_row = None
    if atm is not None:
        for r in rows:
            if r.get("strike") == atm:
                atm_row = r
                break
    if atm_row is None and rows:
        atm_row = min(rows, key=lambda r: abs((Q.num(r.get("strike")) or 0) - spot))
        atm = atm_row.get("strike")

    ce_ltp = Q.num((atm_row or {}).get("ce_ltp"))
    pe_ltp = Q.num((atm_row or {}).get("pe_ltp"))
    straddle = round(ce_ltp + pe_ltp, 2) if (ce_ltp is not None and pe_ltp is not None) else None
    ce_oi = int(chain.get("total_ce_oi") or 0)
    pe_oi = int(chain.get("total_pe_oi") or 0)
    pcr = Q.num(chain.get("pcr"))
    if pcr is None and ce_oi > 0:
        pcr = round(pe_oi / ce_oi, 2)

    return {
        "ts": Q.iso_utc(Q.now_epoch()),
        "ist": now_ist.strftime("%H:%M"),
        "bucket": _bucket_label(now_ist, 3),
        "spot": round(spot, 2),
        "atm": atm,
        "expiry": chain.get("expiry"),
        "total_ce_oi": ce_oi,
        "total_pe_oi": pe_oi,
        "pcr": round(pcr, 2) if pcr is not None else None,
        "atm_ce_ltp": round(ce_ltp, 2) if ce_ltp is not None else None,
        "atm_pe_ltp": round(pe_ltp, 2) if pe_ltp is not None else None,
        "straddle": straddle,
        "atm_ce_iv": Q.num((atm_row or {}).get("ce_iv")),
        "atm_pe_iv": Q.num((atm_row or {}).get("pe_iv")),
        "support": chain.get("support"),
        "resistance": chain.get("resistance"),
        "max_pain": chain.get("max_pain"),
        "source": chain.get("source") or "option_chain",
    }


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    out.append(obj)
            except Exception:
                continue
    except OSError:
        return []
    return out


def _latest_file_for(sym: str) -> tuple[str | None, Path | None]:
    safe_sym = "".join(ch for ch in str(sym or "NIFTY").upper() if ch.isalnum()) or "NIFTY"
    if not DATA_DIR.exists():
        return None, None
    matches = sorted(DATA_DIR.glob(f"{safe_sym}_*.jsonl"))
    if not matches:
        return None, None
    latest = matches[-1]
    day = latest.stem.split("_", 1)[1] if "_" in latest.stem else None
    return day, latest


def record_snapshot(sym: str = "NIFTY", chain: dict | None = None, now_ist: datetime | None = None) -> dict | None:
    """Capture and append one 3-minute snapshot for `sym`. Returns the recorded point or None."""
    sym = str(sym or "NIFTY").upper().strip()
    now_ist = now_ist or M.now_ist()
    if chain is None:
        chain = OC.fetch(sym)
    pt = extract_point(chain, now_ist=now_ist)
    if not pt:
        return None
    day_iso = now_ist.date().isoformat()
    path = _day_file(sym, day_iso)
    with _LOCK:
        existing = _read_jsonl(path)
        if existing and existing[-1].get("bucket") == pt["bucket"]:
            # Update the latest bucket in place if spot/straddle moved
            existing[-1] = pt
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in existing) + "\n", encoding="utf-8")
            tmp.replace(path)
            return pt
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(pt, separators=(",", ":")) + "\n")
    return pt


def enrich_series(points: list[dict]) -> tuple[list[dict], dict]:
    """Pure: compute cumulative OI additions and straddle decay from session open."""
    if not points:
        return [], {}
    base = points[0]
    base_ce = int(base.get("total_ce_oi") or 0)
    base_pe = int(base.get("total_pe_oi") or 0)
    base_straddle = Q.num(base.get("straddle"))
    base_spot = Q.num(base.get("spot"))
    enriched = []
    for p in points:
        ce = int(p.get("total_ce_oi") or 0)
        pe = int(p.get("total_pe_oi") or 0)
        st = Q.num(p.get("straddle"))
        row = dict(p)
        row["ce_oi_add"] = ce - base_ce
        row["pe_oi_add"] = pe - base_pe
        row["net_oi_diff"] = (pe - base_pe) - (ce - base_ce)
        if st is not None and base_straddle and base_straddle > 0:
            row["straddle_chg"] = round(st - base_straddle, 2)
            row["straddle_chg_pct"] = round((st / base_straddle - 1.0) * 100.0, 2)
        else:
            row["straddle_chg"] = None
            row["straddle_chg_pct"] = None
        enriched.append(row)

    last = enriched[-1]
    last_spot = Q.num(last.get("spot"))
    summary = {
        "first_time": base.get("ist"),
        "last_time": last.get("ist"),
        "spot_open_snap": base_spot,
        "spot_last": last_spot,
        "spot_chg": round(last_spot - base_spot, 2) if (last_spot and base_spot) else None,
        "ce_oi_add": last.get("ce_oi_add"),
        "pe_oi_add": last.get("pe_oi_add"),
        "pcr_first": base.get("pcr"),
        "pcr_last": last.get("pcr"),
        "straddle_first": base_straddle,
        "straddle_last": Q.num(last.get("straddle")),
        "straddle_chg": last.get("straddle_chg"),
        "straddle_chg_pct": last.get("straddle_chg_pct"),
        "atm": last.get("atm"),
        "expiry": last.get("expiry"),
        "source": last.get("source"),
    }
    return enriched, summary


def series(sym: str = "NIFTY", date: str | None = None, live_sample: bool = True) -> dict:
    """Return the intraday OI & ATM straddle series for `sym`."""
    sym = str(sym or "NIFTY").upper().strip()
    if sym not in OC.UNDERLYINGS:
        return {"error": f"Unsupported symbol {sym}", "sym": sym, "points": []}
    session = M.market_status()
    today_iso = M.now_ist().date().isoformat()
    target_day = (date or "").strip() or today_iso

    with _LOCK:
        path = _day_file(sym, target_day)
        pts = _read_jsonl(path)

    # During open market, ensure we have at least one fresh point for today
    if live_sample and target_day == today_iso and session == "open":
        need_snap = not pts
        if pts:
            last_ts = Q.parse_ts(pts[-1].get("ts"))
            if last_ts is None or (time.time() - last_ts) >= 175:
                need_snap = True
        if need_snap:
            try:
                record_snapshot(sym)
                with _LOCK:
                    pts = _read_jsonl(path)
            except Exception:
                pass

    # If no date was requested and today has no points yet (e.g. weekend / pre-market),
    # fall back to the most recent recorded trading session on disk (honestly labeled).
    fallback_used = False
    if not pts and not date:
        latest_day, latest_path = _latest_file_for(sym)
        if latest_path is not None:
            pts = _read_jsonl(latest_path)
            if pts:
                target_day = latest_day or target_day
                fallback_used = target_day != today_iso

    # If still empty, try one live snapshot even when closed so the user sees current ATM straddle anchor
    if not pts and live_sample and not date:
        try:
            pt = record_snapshot(sym)
            if pt:
                pts = [pt]
                target_day = today_iso
        except Exception:
            pass

    enriched, summary = enrich_series(pts)
    note = (
        f"Showing last recorded session ({target_day}) while market is {session}."
        if fallback_used
        else (
            "3-minute live option-chain snapshots captured during market hours."
            if enriched
            else "No intraday OI snapshots recorded yet. Snapshots record every 3 minutes once NSE opens."
        )
    )
    return {
        "sym": sym,
        "date": target_day,
        "market": session,
        "count": len(enriched),
        "is_historical_session": fallback_used,
        "summary": summary,
        "points": enriched,
        "as_of": Q.iso_utc(Q.now_epoch()),
        "note": note,
    }


def run(log=print, interval: int = 180):
    """Background sampler: records 3-minute OI & straddle snapshots while NSE is open."""
    while True:
        try:
            if M.market_status() == "open":
                for sym in TRACKED_SYMS:
                    try:
                        record_snapshot(sym)
                    except Exception as e:
                        log(f"oi_tracker {sym}: {e}")
        except Exception as e:
            log(f"oi_tracker: {e}")
        time.sleep(interval if M.market_status() == "open" else 60)
