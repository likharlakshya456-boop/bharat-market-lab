"""Historical replay from the local bar cache, with gaps kept visible.

Replay never downloads a full history on page load and never manufactures a
missing candle. A session is replayable only when its cached bars form the
complete exchange grid for that timeframe; incomplete sessions are listed with
their missing slots and disabled.
"""
from __future__ import annotations

import pickle
import re
import threading
import time
from datetime import datetime, time as dtime, timedelta
from pathlib import Path

import pandas as pd

from . import market as M

IST = M.IST
ROOT = M.DATA / "bars"
SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9&._-]{0,28}$")
TF_INFO = {
    "5m": {"label": "5-minute", "minutes": 5, "expected_bars": 75,
           "note": "Yahoo 5-minute cache, roughly 60 days."},
    "60m": {"label": "1-hour", "minutes": 60, "expected_bars": 7,
            "note": "Yahoo 1-hour cache, roughly two years."},
}
_CACHE: dict = {}
_CACHE_LOCK = threading.Lock()
_CACHE_MAX = 32
_ANALYSIS_CACHE: dict = {}
_ANALYSIS_MAX = 16


def _root(root=None) -> Path:
    return Path(root) if root is not None else ROOT


def _file(sym: str, tf: str, root=None) -> Path:
    sym = (sym or "").upper().strip()
    if not SYMBOL_RE.match(sym):
        raise ValueError("unsupported symbol format")
    if tf not in TF_INFO:
        raise ValueError("unsupported timeframe")
    return _root(root) / tf / f"{sym}.pkl"


def _expected_slots(day, tf: str) -> list[datetime]:
    info = TF_INFO[tf]
    start = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [start + timedelta(minutes=info["minutes"] * i)
            for i in range(info["expected_bars"])]


def _load(sym: str, tf: str, root=None) -> tuple[pd.DataFrame | None, dict]:
    p = _file(sym, tf, root)
    try:
        st = p.stat()
    except OSError:
        return None, {"error": "dataset_not_found", "path": str(p)}
    key = (str(p.resolve()), st.st_mtime_ns, st.st_size, tf)
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
    if hit is not None:
        return hit, {"path": p, "mtime": st.st_mtime, "size": st.st_size, "cached": True}
    try:
        with p.open("rb") as fh:
            df = pickle.load(fh)
    except Exception as e:
        return None, {"error": "dataset_unreadable", "detail": f"{type(e).__name__}: {str(e)[:100]}"}
    if not isinstance(df, pd.DataFrame) or not {"open", "high", "low", "close"}.issubset(df.columns):
        return None, {"error": "dataset_invalid", "detail": "expected OHLC DataFrame"}
    with _CACHE_LOCK:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.clear()
        _CACHE[key] = df
    return df, {"path": p, "mtime": st.st_mtime, "size": st.st_size, "cached": False}


def _analyse(sym: str, tf: str, root=None) -> dict:
    df, meta = _load(sym, tf, root)
    cache_key = (sym, tf, meta.get("mtime"), meta.get("size"))
    with _CACHE_LOCK:
        hit = _ANALYSIS_CACHE.get(cache_key)
    if hit is not None:
        return hit

    def finish(out):
        with _CACHE_LOCK:
            if len(_ANALYSIS_CACHE) >= _ANALYSIS_MAX:
                _ANALYSIS_CACHE.clear()
            _ANALYSIS_CACHE[cache_key] = out
        return out

    base = {
        "sym": sym, "tf": tf, "timeframe": TF_INFO[tf]["label"],
        "expected_bars": TF_INFO[tf]["expected_bars"],
        "source": "local_yahoo_cache", "provider": "yahoo",
        "path": f"data/bars/{tf}/{sym}.pkl",
        "file_mtime": (datetime.fromtimestamp(meta["mtime"], IST).isoformat()
                       if meta.get("mtime") else None),
        "file_size_bytes": meta.get("size"),
        "is_live": False,
        "banner": "Historical replay — not live",
    }
    if df is None:
        base.update(available=False, error=meta.get("error"), detail=meta.get("detail"),
                    sessions=[], excluded=[], coverage={})
        return finish(base)
    if not isinstance(df.index, pd.DatetimeIndex):
        base.update(available=False, error="dataset_invalid",
                    detail="the bar index is not a DatetimeIndex",
                    sessions=[], excluded=[], coverage={})
        return finish(base)
    idx = df.index
    if idx.tz is None:
        base.update(available=False, error="dataset_unverified_time",
                    detail=("the bar index has no timezone; replay will not assume IST"),
                    sessions=[], excluded=[], coverage={})
        return finish(base)
    idx = idx.tz_convert(IST)
    work = df.copy()
    work.index = idx

    sessions, excluded = [], []
    by_day = {}
    for ts in work.index:
        by_day.setdefault(ts.date(), []).append(ts)

    for day in sorted(by_day, reverse=True):
        stamps = by_day[day]
        expected = _expected_slots(day, tf)
        expected_set = set(expected)
        actual_set = set(stamps)
        missing = sorted(expected_set - actual_set)
        off_grid = sorted(actual_set - expected_set)
        duplicates = sorted({t for t in actual_set if stamps.count(t) > 1})
        outside = [t for t in stamps
                   if not (dtime(9, 15) <= t.time() < dtime(15, 30))]
        weekend = day.weekday() >= 5
        reasons = []
        if weekend:
            reasons.append("weekend bar")
        if missing:
            reasons.append(f"{len(missing)} missing slot(s)")
        if off_grid:
            reasons.append(f"{len(off_grid)} off-grid bar(s)")
        if duplicates:
            reasons.append(f"{len(duplicates)} duplicate stamp(s)")
        if outside:
            reasons.append(f"{len(outside)} bar(s) outside 09:15–15:30 IST")
        complete = not reasons
        row = {
            "date": day.isoformat(),
            "weekday": day.strftime("%a"),
            "bars": len(stamps),
            "expected_bars": len(expected),
            "first_bar": min(stamps).isoformat(),
            "last_bar": max(stamps).isoformat(),
            "complete": complete,
            "missing_count": len(missing),
            "missing_slots": [t.isoformat() for t in missing],
            "off_grid_count": len(off_grid),
            "duplicate_count": len(duplicates),
            "outside_session_count": len(outside),
            "reason": "; ".join(reasons),
            "weekend": weekend,
        }
        (sessions if complete else excluded).append(row)

    coverage = {
        "first_date": min(by_day).isoformat() if by_day else None,
        "last_date": max(by_day).isoformat() if by_day else None,
        "sessions_total": len(by_day),
        "valid_sessions": len(sessions),
        "excluded_sessions": len(excluded),
        "valid_from": sessions[-1]["date"] if sessions else None,
        "valid_to": sessions[0]["date"] if sessions else None,
        "coverage_note": TF_INFO[tf]["note"],
    }
    base.update(available=bool(sessions), sessions=sessions, excluded=excluded,
                coverage=coverage,
                note=("Only complete exchange-grid sessions are offered for replay. "
                      "Incomplete sessions are listed with their missing slots and are "
                      "disabled; no candle is interpolated or synthesised."))
    return finish(base)


def symbols_payload(tf: str = "5m", root=None) -> dict:
    if tf not in TF_INFO:
        return {"error": "unsupported timeframe", "timeframes": sorted(TF_INFO)}
    d = _root(root) / tf
    try:
        files = sorted(p for p in d.glob("*.pkl") if p.is_file() and SYMBOL_RE.match(p.stem))
    except OSError:
        files = []
    rows = [{"sym": p.stem, "size_bytes": p.stat().st_size,
             "mtime": datetime.fromtimestamp(p.stat().st_mtime, IST).isoformat()}
            for p in files]
    return {
        "tf": tf, "timeframe": TF_INFO[tf]["label"],
        "symbols": rows, "count": len(rows),
        "source": "local_yahoo_cache",
        "note": "Local bar files only. The replay page never downloads history on load.",
    }


def sessions_payload(sym: str, tf: str = "5m", root=None) -> dict:
    sym = (sym or "").upper().strip()
    try:
        return _analyse(sym, tf, root)
    except ValueError as e:
        return {"error": str(e), "sym": sym, "tf": tf}


def bars_payload(sym: str, tf: str, session_date: str, root=None) -> dict:
    sym = (sym or "").upper().strip()
    try:
        analysis = _analyse(sym, tf, root)
    except ValueError as e:
        return {"available": False, "error": str(e), "sym": sym, "tf": tf}
    try:
        day = datetime.strptime(session_date, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return {"available": False, "error": "invalid_session_date", "sym": sym, "tf": tf}
    row = next((s for s in analysis.get("sessions", []) if s["date"] == day.isoformat()), None)
    if row is None:
        bad = next((s for s in analysis.get("excluded", []) if s["date"] == day.isoformat()), None)
        if bad:
            return {
                "available": False, "error": "incomplete_dataset",
                "sym": sym, "tf": tf, "session": bad,
                "detail": ("This session does not form a complete exchange grid. "
                           "It is disabled rather than replayed with synthetic candles."),
                "banner": "Historical replay — not live",
                "is_live": False,
            }
        return {"available": False, "error": "session_not_found", "sym": sym, "tf": tf,
                "detail": "No cached session for that date.",
                "banner": "Historical replay — not live", "is_live": False}
    df, meta = _load(sym, tf, root)
    if df is None:
        return {"available": False, "error": meta.get("error"), "sym": sym, "tf": tf,
                "banner": "Historical replay — not live", "is_live": False}
    idx = df.index.tz_convert(IST)
    day_mask = [t.date() == day for t in idx]
    part = df.loc[day_mask].copy()
    part.index = idx[day_mask]
    part = part.sort_index()
    bars = []
    for ts, r in part.iterrows():
        bars.append({
            "time": ts.isoformat(),
            "epoch": int(ts.timestamp()),
            "open": _num(r.get("open")),
            "high": _num(r.get("high")),
            "low": _num(r.get("low")),
            "close": _num(r.get("close")),
            "volume": _num(r.get("volume")) or 0.0,
        })
    return {
        "available": True, "sym": sym, "tf": tf,
        "session": row, "bars": bars,
        "missing_slots": row["missing_slots"],
        "banner": "Historical replay — not live",
        "is_live": False,
        "value_kind": "historical_bar",
        "time_basis": "exchange_session_bar",
        "source": "local_yahoo_cache", "provider": "yahoo",
        "path": f"data/bars/{tf}/{sym}.pkl",
        "file_mtime": analysis.get("file_mtime"),
        "served_at": datetime.now(IST).isoformat(),
        "note": ("Bars are the cached provider values on the exchange grid. Missing "
                 "slots stay missing and are returned separately; nothing is interpolated."),
    }


def _num(value):
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if pd.notna(f) else None


def reset_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()
