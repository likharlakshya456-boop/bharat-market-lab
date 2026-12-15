"""One explicit quote + freshness contract for every market-data surface.

Every displayed value should be traceable to (a) a provider, (b) a source
timestamp when the provider actually supplies one, (c) a separate fetch/receipt
timestamp, (d) the market session, and (e) an honest freshness status.

Design rules
------------
* ``fetch_time`` is when *this server* received the value. It is never a
  substitute for ``source_time`` (when the provider says the quote happened).
* When the provider gives no trustworthy source timestamp, ``source_time`` is
  ``None`` and ``freshness_basis`` is ``"fetch_time_only"``; age is then server
  receipt age, and the UI must qualify liveness rather than claim an exchange
  tick time. ``unverified`` is reserved for values with no time at all.
* A closed-market official close is ``status="closed"``, ``value_kind``
  ``official_close`` / ``last_trade`` and ``is_live=False`` — never a live tick.
* Thresholds are configurable by environment (seconds) and can be overridden
  per source/session. They are deliberately conservative.
* Arithmetic is Decimal-backed where it matters, and negative zero is
  normalised so JSON never renders ``-0.0``.

Status vocabulary
-----------------
``fresh`` | ``delayed`` | ``stale`` | ``unavailable`` | ``invalid`` |
``unverified`` | ``closed``
"""
from __future__ import annotations

import math
import os
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc


def _env_int(name: str, default: int) -> int:
    try:
        v = int(float(os.environ.get(name, default)))
        return v if v > 0 else default
    except (TypeError, ValueError):
        return default


# Session-based thresholds (seconds). A quote is `fresh` up to `fresh`,
# `delayed` up to `delayed`, and `stale` beyond that.
THRESHOLDS = {
    "open": {"fresh": _env_int("BML_FRESH_OPEN_SEC", 60),
             "delayed": _env_int("BML_DELAYED_OPEN_SEC", 300)},
    "pre-open": {"fresh": _env_int("BML_FRESH_PREOPEN_SEC", 120),
                 "delayed": _env_int("BML_DELAYED_PREOPEN_SEC", 900)},
    "closed": {"fresh": _env_int("BML_FRESH_CLOSED_SEC", 900),
               "delayed": _env_int("BML_DELAYED_CLOSED_SEC", 21600)},
    "unknown": {"fresh": 120, "delayed": 900},
}

# A closed-market snapshot older than this is stale even if the exchange is shut
# (e.g. a Friday close is still the latest official close on Sunday, but a
# month-old cached print is not).
CLOSED_MAX_AGE_SEC = _env_int("BML_CLOSED_MAX_AGE_SEC", 4 * 86400)

# Per-source overrides for active sessions. Yahoo updates less often than
# Upstox, so holding both to 30 s would falsely mark a healthy Yahoo feed stale.
SOURCE_THRESHOLDS = {
    "upstox": {"open": {"fresh": 30, "delayed": 180},
               "pre-open": {"fresh": 60, "delayed": 300}},
    "yahoo": {"open": {"fresh": 120, "delayed": 600},
              "pre-open": {"fresh": 180, "delayed": 900}},
    "nse": {"open": {"fresh": 180, "delayed": 900}},
}

VALID_STATUSES = ("fresh", "delayed", "stale", "unavailable", "invalid",
                  "unverified", "closed")
# Statuses that may feed a derived score/interpretation. `delayed` is allowed
# but must be disclosed; `closed` is a valid official close for its session.
USABLE_STATUSES = ("fresh", "delayed", "closed")


def thresholds_for(source: str | None = None, session: str = "unknown") -> dict:
    session = session if session in THRESHOLDS else "unknown"
    base = dict(THRESHOLDS[session])
    override = (SOURCE_THRESHOLDS.get((source or "").lower()) or {}).get(session)
    if override:
        base.update(override)
    return base


def _window(source, session, window=None) -> dict:
    """Per-call window override for a documented feed class (e.g. global board).

    Only used when both bounds are positive and ordered; otherwise the normal
    source/session thresholds apply.
    """
    if window:
        try:
            fresh, delayed = int(window.get("fresh")), int(window.get("delayed"))
        except (TypeError, ValueError):
            fresh = delayed = 0
        if 0 < fresh <= delayed:
            return {"fresh": fresh, "delayed": delayed}
    return thresholds_for(source, session)


# --------------------------------------------------------------------------- numbers
def _dec(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        d = Decimal(str(value))
        return d if d.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def num(value):
    """Finite float or None. Strings with junk become None, never 0."""
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def norm_zero(x):
    """Normalise negative zero (and only negative zero) to +0.0."""
    if x is None:
        return None
    f = float(x)
    if not math.isfinite(f):
        return None
    return 0.0 if f == 0 else f


def round_to(x, dp: int = 2):
    if x is None:
        return None
    f = round(float(x), dp)
    return 0.0 if f == 0 else f


def change(last, prev):
    """Absolute change = last - prev (Decimal-backed), or None."""
    a, b = _dec(last), _dec(prev)
    if a is None or b is None:
        return None
    return norm_zero(float(a - b))


def pct_change(last, prev):
    """Percentage change = 100 * (last/prev - 1), Decimal-backed, or None."""
    a, b = _dec(last), _dec(prev)
    if a is None or b is None or b == 0:
        return None
    return norm_zero(float((a / b - Decimal(1)) * Decimal(100)))


def signed_bps(pct):
    """Percentage -> basis points (1% = 100 bp)."""
    if pct is None:
        return None
    return norm_zero(float(pct) * 100.0)


def pct_display(pct, *, bps_under: float = 0.01) -> str:
    """Non-misleading text: tiny moves are shown in bp, never as -0.00%.

    Examples: +0.04%, -0.25%, -0.31 bp, 0.00%.
    """
    if pct is None:
        return "—"
    p = norm_zero(round(float(pct), 6))
    if p == 0:
        return "0.00%"
    if abs(p) < bps_under:
        bp = p * 100.0
        return ("+" if bp > 0 else "−") + f"{abs(bp):.2f} bp"
    return ("+" if p > 0 else "−") + f"{abs(p):.2f}%"


# --------------------------------------------------------------------------- time
def now_epoch() -> float:
    return datetime.now(UTC).timestamp()


def parse_ts(value):
    """Epoch seconds (or ms) / aware datetime / ISO string -> epoch seconds.

    Naive datetime/ISO strings are rejected (we do not invent a timezone).
    Date-only strings (YYYY-MM-DD) are also rejected as quote timestamps.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        f = float(value)
        if not math.isfinite(f) or f <= 0:
            return None
        # Provider epochs in milliseconds.
        return f / 1000.0 if f > 1e11 else f
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return None
        return value.timestamp()
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        if len(s) == 10 and s[4] == "-" and s[7] == "-":
            return None                      # date only, not a quote instant
        try:
            if s.endswith("Z"):
                s = s[:-1] + "+00:00"
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                return None
            return dt.timestamp()
        except ValueError:
            return None
    return None


def iso_utc(ts) -> str | None:
    ep = parse_ts(ts)
    if ep is None:
        return None
    return datetime.fromtimestamp(ep, UTC).isoformat(timespec="seconds")


def iso_ist(ts) -> str | None:
    ep = parse_ts(ts)
    if ep is None:
        return None
    return datetime.fromtimestamp(ep, IST).isoformat(timespec="seconds")


def age_seconds(source_time=None, fetch_time=None, now=None):
    """Age from the source timestamp when present, else from fetch time."""
    now = now_epoch() if now is None else float(now)
    src = parse_ts(source_time)
    ref = src if src is not None else parse_ts(fetch_time)
    if ref is None:
        return None
    return max(0, int(round(now - ref)))


def classify(source_time=None, fetch_time=None, session="unknown",
             value_kind="last_trade", source=None, now=None,
             window=None) -> dict:
    """Freshness status for one instrument.

    ``window`` optionally overrides the fresh/delayed bounds for a documented
    feed class; it never changes closed-session handling or the output shape.
    Returns ``{status, age_sec, freshness_basis, source_time}``.
    """
    now = now_epoch() if now is None else float(now)
    src = parse_ts(source_time)
    fetch = parse_ts(fetch_time)
    session = session if session in THRESHOLDS else "unknown"
    if src is None:
        if fetch is None:
            # No source time and no fetch time: we cannot say anything about age.
            return {"status": "unverified", "age_sec": None, "source_time": None,
                    "freshness_basis": "none"}
        age = max(0, int(round(now - fetch)))
        # Freshness is measured from server receipt because the provider gives
        # no trustworthy quote timestamp. `freshness_basis` says so explicitly.
        if session == "closed":
            status = "closed" if age <= CLOSED_MAX_AGE_SEC else "stale"
        else:
            th = _window(source, session, window)
            if age <= th["fresh"]:
                status = "fresh"
            elif age <= th["delayed"]:
                status = "delayed"
            else:
                status = "stale"
        return {"status": status, "age_sec": age, "source_time": None,
                "freshness_basis": "fetch_time_only"}
    age = max(0, int(round(now - src)))
    if session == "closed" and value_kind in ("official_close", "last_trade", "indicative",
                                              "session_snapshot") \
            and age <= CLOSED_MAX_AGE_SEC:
        return {"status": "closed", "age_sec": age, "source_time": src,
                "freshness_basis": "source_time"}
    th = _window(source, session, window)
    if age <= th["fresh"]:
        status = "fresh"
    elif age <= th["delayed"]:
        status = "delayed"
    else:
        status = "stale"
    return {"status": status, "age_sec": age, "source_time": src,
            "freshness_basis": "source_time"}


# --------------------------------------------------------------------------- envelope
def make_quote(symbol, ltp, prev_close=None, *, source, instrument_type="index",
               value_kind="last_trade", source_time=None, fetch_time=None,
               session="unknown", now=None, source_time_quality=None,
               quality=None, window=None) -> dict:
    """Build the standard quote envelope.

    The caller supplies raw provider values; this function never fills a missing
    price with zero or a guessed timestamp. If ``ltp`` is missing/invalid the
    status is ``unavailable``/``invalid`` and ltp/change/pct are None.
    """
    now = now_epoch() if now is None else float(now)
    fetch_ts = parse_ts(fetch_time) if fetch_time is not None else None
    if fetch_ts is None:
        fetch_ts = now
    src_ts = parse_ts(source_time)
    ltp_f = num(ltp)
    prev_f = num(prev_close)
    flags = list(quality or [])
    session = session if session in THRESHOLDS else "unknown"

    if ltp_f is None or ltp_f <= 0:
        status = "unavailable" if ltp_f is None else "invalid"
        if ltp_f is not None and ltp_f <= 0:
            flags.append("non_positive_price")
        ltp_out = None
        chg_out = None
        pct_out = None
        age = max(0, int(round(now - fetch_ts)))
        cls = {"status": status, "age_sec": age, "source_time": src_ts,
               "freshness_basis": "source_time" if src_ts is not None else "fetch_time_only"}
    else:
        ltp_out = ltp_f
        if prev_f is None or prev_f <= 0:
            flags.append("prev_close_missing")
            chg_out = None
            pct_out = None
        else:
            chg_out = change(ltp_f, prev_f)
            pct_out = pct_change(ltp_f, prev_f)
        cls = classify(src_ts, fetch_ts, session, value_kind, source, now=now, window=window)
        if flags and cls["status"] in ("fresh", "delayed", "closed", "unverified"):
            # A valid price with a missing previous close is still usable as a
            # price, but its derived change is not; status stays as classified.
            pass

    status = cls["status"]
    out = {
        "symbol": symbol,
        "instrument_type": instrument_type,
        "ltp": round_to(ltp_out, 4),
        "prev_close": round_to(prev_f, 4) if prev_f is not None and prev_f > 0 else None,
        "change": round_to(chg_out, 4),
        "pct": round_to(pct_out, 6),
        "pct_bps": round_to(signed_bps(pct_out), 3),
        "pct_display": pct_display(pct_out),
        "source": source,
        "source_time": iso_utc(src_ts),
        "source_time_ist": iso_ist(src_ts),
        "fetch_time": iso_utc(fetch_ts),
        "fetch_time_ist": iso_ist(fetch_ts),
        "session": session,
        "age_sec": cls["age_sec"],
        "status": status,
        "freshness_basis": cls["freshness_basis"],
        "source_time_quality": (source_time_quality or
                                ("provider" if src_ts is not None else "unavailable")),
        "value_kind": value_kind,
        "is_live": bool(status == "fresh" and session == "open"
                        and value_kind in ("last_trade", "indicative")),
        "quality": sorted(set(flags)),
    }
    return out


def attach(target: dict, env: dict, *, keep=()) -> dict:
    """Merge envelope fields into a legacy dict, keeping existing keys unless
    explicitly overridden. Used to upgrade old response shapes without breaking
    consumers."""
    out = dict(target)
    for k, v in env.items():
        if k in keep or k not in out:
            out[k] = v
    return out


def summarise(items) -> dict:
    """Aggregate status counts and the oldest source age for a board."""
    counts = {s: 0 for s in VALID_STATUSES}
    oldest = None
    missing_source_time = 0
    for it in items:
        st = it.get("status") or ("unavailable" if it.get("ltp") is None else "unknown")
        counts[st] = counts.get(st, 0) + 1
        age = it.get("age_sec")
        if isinstance(age, (int, float)):
            oldest = age if oldest is None else max(oldest, age)
        if it.get("source_time") is None:
            missing_source_time += 1
    bad = sum(counts.get(s, 0) for s in ("stale", "unavailable", "invalid"))
    return {
        "counts": counts,
        "total": len(items),
        "stale_or_unavailable": bad,
        "oldest_age_sec": oldest,
        "missing_source_time": missing_source_time,
        "all_current": bad == 0 and counts.get("unverified", 0) == 0,
    }
