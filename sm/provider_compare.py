"""Read-only provider comparison from snapshots the app already fetched.

This diagnostic never starts a poll loop and never calls a provider. It reads
the current in-memory Upstox/NSE/Yahoo snapshots and the cached option chain,
aligns only like-for-like fields, and marks a pair ``not_comparable`` when the
instrument, session, timestamp window or freshness does not line up.

Tolerances are intentionally small and documented in the payload. Being outside
a tolerance is a discrepancy to inspect, not proof that either provider is
wrong.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone

from . import breakers as B
from . import feed as F
from . import market as M
from . import option_chain as OC
from . import quote_contract as Q
from sx import live as L

ALIGN_WINDOW_SEC = 90
TOLERANCES = {
    "index": {
        "abs_floor": 0.05,
        "rel_pct": 0.02,
        "pct_points": 0.03,
        "label": "max(₹0.05, 0.02% of the reference level); 0.03 percentage points",
    },
    "equity": {
        "abs_floor": 0.01,
        "rel_pct": 0.10,
        "pct_points": 0.05,
        "label": "max(₹0.01, 0.10% of the reference price); 0.05 percentage points",
    },
}
USABLE = set(Q.USABLE_STATUSES)


def _compact(q: dict | None) -> dict | None:
    if not q:
        return None
    return {
        "provider": q.get("source") or q.get("provider"),
        "symbol": q.get("symbol"),
        "ltp": q.get("ltp"),
        "prev_close": q.get("prev_close") if q.get("prev_close") is not None else q.get("prev"),
        "pct": q.get("pct"),
        "pct_display": q.get("pct_display"),
        "status": q.get("status"),
        "session": q.get("session"),
        "source_time": q.get("source_time"),
        "source_time_ist": q.get("source_time_ist"),
        "fetch_time": q.get("fetch_time"),
        "fetch_time_ist": q.get("fetch_time_ist"),
        "age_sec": q.get("age_sec"),
        "freshness_basis": q.get("freshness_basis"),
        "value_kind": q.get("value_kind"),
        "is_live": q.get("is_live"),
        "quality": q.get("quality") or [],
    }


def _timestamp(q: dict | None) -> float | None:
    if not q:
        return None
    return Q.parse_ts(q.get("fetch_time")) or Q.parse_ts(q.get("source_time"))


def compare_quotes(left: dict, right: dict, kind: str = "index",
                   now: float | None = None, label: str | None = None) -> dict:
    """Compare two quote envelopes. Pure function; no provider access."""
    now = time.time() if now is None else float(now)
    tol = TOLERANCES.get(kind, TOLERANCES["equity"])
    out = {
        "kind": kind,
        "label": label or left.get("symbol") or right.get("symbol"),
        "left": _compact(left),
        "right": _compact(right),
        "tolerance": dict(tol),
        "alignment_window_sec": ALIGN_WINDOW_SEC,
        "status": "not_comparable",
        "not_comparable_reason": None,
        "warnings": [],
        "absolute_diff": None,
        "percent_diff": None,
        "pct_points_diff": None,
        "within_tolerance": None,
        "reference_side": "right",
        "compared_at": Q.iso_utc(now),
    }
    reasons = []
    warnings = out["warnings"]
    if not left or not right:
        reasons.append("missing_provider_sample")
    if reasons:
        out["not_comparable_reason"] = reasons[0]
        return out

    if left.get("ltp") is None or right.get("ltp") is None:
        reasons.append("missing_price")
    if kind != "index":
        ls = str(left.get("symbol") or "").strip().upper()
        rs = str(right.get("symbol") or "").strip().upper()
        if ls and rs and ls != rs:
            reasons.append("symbol_mismatch")
    for side, q in (("left", left), ("right", right)):
        status = q.get("status")
        if status not in USABLE:
            reasons.append(f"{side}_status_{status or 'unknown'}")
        if q.get("freshness_basis") == "fetch_time_only":
            warnings.append(f"{side}_fetch_time_only")
        if status == "delayed":
            warnings.append(f"{side}_delayed")
        if status == "closed":
            warnings.append(f"{side}_closed")
    if left.get("session") != right.get("session"):
        reasons.append("session_mismatch")
    if reasons:
        out["not_comparable_reason"] = reasons[0]
        out["not_comparable_reasons"] = reasons
        return out

    lf, rf = _timestamp(left), _timestamp(right)
    if lf is None or rf is None:
        reasons.append("missing_timestamp")
    else:
        delta = abs(lf - rf)
        out["timestamp_delta_sec"] = round(delta, 1)
        session = left.get("session")
        if session in ("open", "pre-open") and delta > ALIGN_WINDOW_SEC:
            reasons.append(f"timestamps_not_aligned ({delta:.0f}s > {ALIGN_WINDOW_SEC}s)")
        elif session == "closed" and delta > ALIGN_WINDOW_SEC:
            warnings.append("closed_samples_taken_at_different_times")
    if reasons:
        out["not_comparable_reason"] = reasons[0]
        out["not_comparable_reasons"] = reasons
        return out

    ref = float(right["ltp"])
    left_v = float(left["ltp"])
    abs_diff = abs(left_v - ref)
    pct_diff = (abs_diff / ref * 100.0) if ref else None
    abs_tol = max(float(tol["abs_floor"]), abs(ref) * float(tol["rel_pct"]) / 100.0)
    within_abs = abs_diff <= abs_tol + 1e-12
    pct_points = None
    if left.get("pct") is not None and right.get("pct") is not None:
        pct_points = abs(float(left["pct"]) - float(right["pct"]))
        within_pct = pct_points <= float(tol["pct_points"]) + 1e-12
    else:
        warnings.append("pct_missing_on_one_side")
        within_pct = True
    out.update({
        "status": "within_tolerance" if (within_abs and within_pct) else "outside_tolerance",
        "absolute_diff": round(abs_diff, 4),
        "percent_diff": round(pct_diff, 4) if pct_diff is not None else None,
        "pct_points_diff": round(pct_points, 4) if pct_points is not None else None,
        "absolute_tolerance": round(abs_tol, 4),
        "within_absolute_tolerance": within_abs,
        "within_pct_tolerance": within_pct,
        "within_tolerance": bool(within_abs and within_pct),
    })
    if not within_abs:
        warnings.append("absolute_difference_exceeds_tolerance")
    if not within_pct:
        warnings.append("pct_difference_exceeds_tolerance")
    return out


def _feed_index(sym: str, now: float) -> dict:
    try:
        return F.index_quote(sym, now=now)
    except Exception:
        return {}


def _safe_quote(symbol, ltp, prev, *, source, instrument_type, source_time,
                fetch_time, quality=None):
    env = Q.make_quote(symbol, ltp, prev, source=source,
                       instrument_type=instrument_type, source_time=source_time,
                       fetch_time=fetch_time, session=M.market_status(),
                       quality=quality)
    if source_time is None and fetch_time is None:
        # No provider instant and no receipt instant: never claim freshness.
        env.update(status="unverified", age_sec=None, freshness_basis="none",
                   is_live=False)
    return env


def _nse_index(name: str, now: float) -> dict:
    with L.LOCK:
        raw = dict((L.S.get("indices") or {}).get(name) or {})
        fetch = L.S.get("idx_at")
    return _safe_quote(name, raw.get("last"), raw.get("prev"), source="nse",
                       instrument_type="index", source_time=None,
                       fetch_time=fetch)


def _nse_stock(sym: str, now: float) -> dict:
    with L.LOCK:
        raw = dict((L.S.get("stocks") or {}).get(sym) or {})
        fetch = L.S.get("watch_at")
    return _safe_quote(sym, raw.get("lastPrice"), raw.get("previousClose"),
                       source="nse", instrument_type="equity", source_time=None,
                       fetch_time=fetch,
                       quality=["nse_row_has_no_provider_timestamp"])


def _yahoo_stock(sym: str, now: float) -> dict:
    with L.LOCK:
        raw = dict((L.S.get("spark") or {}).get(sym + ".NS") or {})
        fetch = L.S.get("spark_at")
    return _safe_quote(sym, raw.get("ltp"), raw.get("prev"), source="yahoo",
                       instrument_type="equity", source_time=raw.get("time"),
                       fetch_time=fetch)


def _not_comparable(label: str, kind: str, left: dict | None, right: dict | None,
                    reason: str, now: float, extra: dict | None = None) -> dict:
    out = {
        "kind": kind, "label": label,
        "left": _compact(left), "right": _compact(right),
        "tolerance": dict(TOLERANCES.get(kind, TOLERANCES["equity"])),
        "alignment_window_sec": ALIGN_WINDOW_SEC,
        "status": "not_comparable", "not_comparable_reason": reason,
        "warnings": [], "absolute_diff": None, "percent_diff": None,
        "within_tolerance": None, "reference_side": "right",
        "compared_at": Q.iso_utc(now),
    }
    if extra:
        out.update(extra)
    return out


def _option_section(now: float) -> dict:
    try:
        meta = OC.cached_snapshot("NIFTY")
    except Exception as e:
        return {"status": "unavailable", "error": type(e).__name__,
                "note": "No cached option snapshot could be read."}
    if not meta:
        return {
            "status": "not_loaded", "underlying": "NIFTY", "provider": "upstox",
            "note": ("No option chain snapshot is cached. Open Option Lab or load the "
                     "chain explicitly; this diagnostic never starts a provider request."),
        }
    session = M.market_status()
    chain_spot = Q.make_quote(
        "NIFTY", meta.get("spot"), meta.get("prev_close"),
        source="upstox_option_chain", instrument_type="index",
        value_kind="session_snapshot", source_time=meta.get("snapshot_time"),
        fetch_time=meta.get("fetched_at"), session=session, now=now,
        quality=["chain_snapshot_spot"],
    )
    index_q = _feed_index("NIFTY", now)
    comparison = compare_quotes(chain_spot, index_q, kind="index", now=now,
                                label="NIFTY option-chain spot vs index quote")
    comparison["scope"] = {
        "underlying": "NIFTY",
        "expiry": meta.get("expiry"),
        "strike_window": meta.get("window"),
        "strike_rows_total": meta.get("strike_rows_total"),
        "spot_source": meta.get("spot_source"),
        "snapshot_status": meta.get("snapshot_status"),
        "snapshot_freshness_basis": meta.get("snapshot_freshness_basis"),
        "premiums_compared": False,
        "premium_scope_reason": ("Option premiums for different expiries, strikes or "
                                 "sides are not like-for-like and are never compared here."),
    }
    comparison["quality_flags"] = meta.get("flags") or {}
    return {
        "status": "sampled", "underlying": "NIFTY", "provider": "upstox",
        "expiry": meta.get("expiry"), "snapshot_status": meta.get("snapshot_status"),
        "spot_status": meta.get("spot_status"),
        "flags": meta.get("flags") or {},
        "scope": comparison["scope"],
        "comparison": comparison,
        "note": ("Only the option-chain spot is compared with the live NIFTY index quote. "
                 "No premium, IV, OI or Greeks comparison is attempted across strikes or sides."),
    }


def sample(now: float | None = None) -> dict:
    """Take one read-only diagnostic sample from existing snapshots."""
    now = time.time() if now is None else float(now)
    rows = []
    index_map = (("NIFTY", "NIFTY 50", "NIFTY 50"),
                 ("BANKNIFTY", "NIFTY BANK", "BANK NIFTY"))
    for feed_sym, nse_name, label in index_map:
        left = _feed_index(feed_sym, now)
        right = _nse_index(nse_name, now)
        rows.append(compare_quotes(left, right, "index", now, label=label))
    sensex = _feed_index("SENSEX", now)
    rows.append(_not_comparable(
        "SENSEX", "index", sensex, None,
        "no second live provider sample for this instrument in memory",
        now, extra={"note": "BSE is shown on the board but has no parallel NSE sample here."}))

    with L.LOCK:
        stock_syms = sorted(set((L.S.get("stocks") or {}).keys())
                            & {k[:-3] for k in (L.S.get("spark") or {}) if k.endswith(".NS")})
        focus = [s for s in (L.S.get("focus") or []) if s in stock_syms]
    ordered = focus + [s for s in stock_syms if s not in focus]
    for sym in ordered[:8]:
        left = _nse_stock(sym, now)
        right = _yahoo_stock(sym, now)
        rows.append(compare_quotes(left, right, "equity", now, label=sym))
    stock_note = (f"Compared {min(8, len(ordered))} of {len(stock_syms)} overlapping NSE/Yahoo "
                  "stock samples already in memory." if stock_syms else
                  "No overlapping NSE/Yahoo stock samples are in memory.")

    providers = []
    for p in B.snapshot(now):
        providers.append({
            "provider": p.get("provider"), "state": p.get("state"),
            "failures": p.get("failures"), "retry_after_sec": p.get("retry_after_sec"),
            "last_success_at": p.get("last_success_at"),
            "last_failure_at": p.get("last_failure_at"),
            "last_error": p.get("last_error"),
        })

    return {
        "as_of": Q.iso_utc(now),
        "as_of_ist": Q.iso_ist(now),
        "mode": "read_existing_snapshots",
        "provider_calls": 0,
        "alignment_window_sec": ALIGN_WINDOW_SEC,
        "tolerances": TOLERANCES,
        "comparisons": rows,
        "options": _option_section(now),
        "providers": providers,
        "stock_sample_note": stock_note,
        "notes": [
            "This is a point-in-time diagnostic sample, not a live comparison loop.",
            "Both sides must be usable, in the same session, and fetched within the alignment window.",
            "Percentage difference uses the right-hand (reference) sample as the denominator.",
            "A difference outside tolerance means inspect the data, not that a provider is wrong.",
            "No credentials, tokens or provider secrets are included.",
        ],
    }
