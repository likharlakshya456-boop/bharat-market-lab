"""Venue-specific Indian market calendar, session clock and verified holidays.

The calendar is deliberately boring and auditable:

* every venue declares its own session windows (NSE equity has a pre-open
  auction; NSE F&O is modelled from the regular open; BSE has no verified
  holiday feed here, so its weekday holiday state is ``unknown`` rather than
  guessed);
* holiday dates come only from the cached NSE holiday-master response in
  ``data/holidays.json`` and carry the fetch/verification instant;
* a date outside the cached year coverage is ``unknown``, never "not a
  holiday";
* no network request is made by this module. The expiry list is a separate,
  explicit opt-in route because it calls Upstox.
"""
from __future__ import annotations

import calendar as _month_calendar
import json
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import market as M

IST = ZoneInfo("Asia/Kolkata")
HOLIDAY_FILE = M.HOLI
HOLIDAY_URL = "https://www.nseindia.com/api/holiday-master?type=trading"
HOLIDAY_SOURCE = "NSE trading holidays (CM)"
WEEK_SEC = 7 * 86400
STALE_AFTER_SEC = 10 * 86400

# Sessions are half-open [start, end) in IST minutes after midnight.
VENUES = {
    "NSE_CM": {
        "id": "NSE_CM",
        "label": "NSE Equity (CM)",
        "short": "NSE equity",
        "exchange": "NSE",
        "segment": "Capital market",
        "sessions": [
            {"id": "pre_open", "label": "Pre-open", "start": 9 * 60, "end": 9 * 60 + 15},
            {"id": "regular", "label": "Regular", "start": 9 * 60 + 15, "end": 15 * 60 + 30},
        ],
        "holiday_source": "nse_cm",
        "visibility": "primary",
        "note": "Pre-open auction and regular equity session, IST.",
    },
    "NSE_FO": {
        "id": "NSE_FO",
        "label": "NSE Futures & Options (FO)",
        "short": "NSE F&O",
        "exchange": "NSE",
        "segment": "Futures & options",
        "sessions": [
            {"id": "regular", "label": "Regular", "start": 9 * 60 + 15, "end": 15 * 60 + 30},
        ],
        "holiday_source": "nse_cm",
        "visibility": "secondary",
        "note": ("Regular F&O session from 09:15 IST. The equity pre-open auction is "
                 "not applied to this venue by the calendar."),
    },
    "BSE_CM": {
        "id": "BSE_CM",
        "label": "BSE Equity",
        "short": "BSE equity",
        "exchange": "BSE",
        "segment": "Capital market",
        "sessions": [
            {"id": "pre_open", "label": "Pre-open", "start": 9 * 60, "end": 9 * 60 + 15},
            {"id": "regular", "label": "Regular", "start": 9 * 60 + 15, "end": 15 * 60 + 30},
        ],
        "holiday_source": None,
        "visibility": "secondary",
        "note": ("Session clock only. This app has no verified BSE holiday feed, so a "
                 "weekday holiday state is unknown, not assumed to match NSE."),
    },
}

PRIMARY_VENUE = "NSE_CM"

_HOLI_CACHE: dict = {"key": None, "data": None}


def _iso_ist(dt: datetime | None) -> str | None:
    return dt.astimezone(IST).isoformat() if dt is not None else None


def _as_aware(value) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, datetime) or value.tzinfo is None:
        return None
    return value.astimezone(IST)


def _parse_date(value) -> date | None:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _coerce_now(value) -> datetime:
    if value is None:
        return M.now_ist().astimezone(IST)
    out = _as_aware(value)
    if out is None:
        raise ValueError("now must be a timezone-aware datetime")
    return out


def holiday_data(path: Path | None = None) -> dict:
    """Cached NSE holiday list with provenance, without any network call."""
    p = Path(path) if path is not None else HOLIDAY_FILE
    try:
        st = p.stat()
        key = (str(p.resolve()), st.st_mtime_ns, st.st_size)
    except OSError:
        key = (str(p), None, None)
    with_cache = _HOLI_CACHE.get("key") == key and _HOLI_CACHE.get("data") is not None
    if with_cache:
        return dict(_HOLI_CACHE["data"])

    now = time.time()
    out = {
        "source": HOLIDAY_SOURCE,
        "source_url": HOLIDAY_URL,
        "cache_file": "data/holidays.json",
        "days": [],
        "fetched_at": None,
        "fetched_at_ist": None,
        "age_sec": None,
        "age_days": None,
        "status": "unavailable",
        "stale": True,
        "covered_years": [],
        "note": ("No readable cached NSE holiday list. Holiday status is unknown; "
                 "the app will not guess a date."),
    }
    try:
        raw = json.loads(p.read_text())
        days = sorted({d for d in (_parse_date(x).isoformat() if _parse_date(x) else None
                                   for x in (raw.get("days") or [])) if d})
        fetched = float(raw.get("fetched") or 0) or None
        if days:
            out["days"] = days
            out["covered_years"] = sorted({int(d[:4]) for d in days})
        if fetched:
            out["fetched_at"] = datetime.fromtimestamp(fetched, IST).isoformat()
            out["fetched_at_ist"] = out["fetched_at"]
            out["age_sec"] = max(0, int(now - fetched))
            out["age_days"] = round(out["age_sec"] / 86400, 1)
        if days and fetched is not None:
            out["status"] = "verified" if now - fetched <= STALE_AFTER_SEC else "stale"
            out["stale"] = out["status"] != "verified"
            out["note"] = (
                "Cached NSE holiday-master list. Direct NSE holiday refresh is guarded "
                "by the provider breaker; nothing here is inferred."
            )
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {str(e)[:120]}"
    _HOLI_CACHE["key"], _HOLI_CACHE["data"] = key, dict(out)
    return out


def holiday_on(d: date, venue_id: str, holidays: dict | None = None) -> dict:
    """Whether a date is a holiday for a venue: true / false / unknown."""
    venue = VENUES.get(venue_id) or VENUES[PRIMARY_VENUE]
    h = holidays or holiday_data()
    base = {
        "date": d.isoformat(),
        "weekday": d.strftime("%a"),
        "weekend": d.weekday() >= 5,
        "source": h.get("source"),
        "fetched_at": h.get("fetched_at"),
        "calendar_status": h.get("status"),
        "stale": bool(h.get("stale")),
    }
    if d.weekday() >= 5:
        base.update(is_holiday=False, status="weekend", reason="Weekend")
        return base
    if not venue.get("holiday_source"):
        base.update(is_holiday=None, status="unknown",
                    reason=("No verified holiday calendar is configured for this venue. "
                            "A weekday is not assumed to be a trading day."))
        return base
    if not h.get("days"):
        base.update(is_holiday=None, status="unknown",
                    reason="The cached NSE holiday list is unavailable.")
        return base
    if d.year not in (h.get("covered_years") or []):
        base.update(is_holiday=None, status="unknown",
                    reason=(f"The cached NSE holiday list does not cover {d.year}; "
                            "this date is not guessed."))
        return base
    is_holiday = d.isoformat() in set(h.get("days") or [])
    base.update(
        is_holiday=is_holiday,
        status="holiday" if is_holiday else "trading_day",
        reason=("NSE holiday (date listed in the cached holiday-master)" if is_holiday
                else "Not in the cached NSE holiday list"),
    )
    return base


def _minutes(hhmm: int) -> str:
    return f"{hhmm // 60:02d}:{hhmm % 60:02d}"


def _at(d: date, minute: int) -> datetime:
    return datetime(d.year, d.month, d.day, minute // 60, minute % 60, tzinfo=IST)


def _session_rows(venue: dict, d: date, now: datetime) -> list[dict]:
    rows = []
    for s in venue["sessions"]:
        start, end = _at(d, s["start"]), _at(d, s["end"])
        if now < start:
            state = "upcoming"
        elif now >= end:
            state = "past"
        else:
            state = "current"
        rows.append({
            "id": s["id"], "label": s["label"],
            "start": start.isoformat(), "end": end.isoformat(),
            "start_ist": start.strftime("%H:%M"), "end_ist": end.strftime("%H:%M"),
            "state": state,
        })
    return rows


def status_for(venue_id: str, now: datetime | None = None,
               holidays: dict | None = None) -> dict:
    """Current venue status, with the holiday evidence attached."""
    now = _coerce_now(now)
    venue = VENUES.get(venue_id) or VENUES[PRIMARY_VENUE]
    h = holidays or holiday_data()
    hol = holiday_on(now.date(), venue["id"], h)
    minute = now.hour * 60 + now.minute
    sessions = _session_rows(venue, now.date(), now)
    out = {
        "venue": venue["id"], "label": venue["label"], "short": venue["short"],
        "exchange": venue["exchange"], "segment": venue["segment"],
        "timezone": "Asia/Kolkata", "as_of": now.isoformat(),
        "holiday": hol, "sessions": sessions,
        "session": None, "status": "unknown", "reason": "",
        "is_trading_day": None,
    }
    if hol["status"] == "weekend":
        out.update(status="closed", reason="Weekend", is_trading_day=False)
    elif hol["status"] == "holiday":
        out.update(status="closed", reason="NSE holiday", is_trading_day=False)
    elif hol["status"] != "trading_day":
        out.update(status="unknown", reason=hol["reason"], is_trading_day=hol.get("is_holiday"))
    else:
        out["is_trading_day"] = True
        current = None
        for s, row in zip(venue["sessions"], sessions):
            if s["start"] <= minute < s["end"]:
                current = row
                break
        if current:
            out["session"] = current
            out["status"] = "pre-open" if current["id"] == "pre_open" else "open"
            out["reason"] = f"{current['label']} session"
        elif minute < venue["sessions"][0]["start"]:
            out.update(status="closed", reason="Before the first session")
        else:
            out.update(status="closed", reason="After the regular session")
    out["next_transition"] = next_transition(venue["id"], now, h)
    out["next_open"] = next_open(venue["id"], now, h)
    return out


def _events_for_day(venue: dict, d: date, h: dict, now: datetime) -> list[dict]:
    """Status boundaries for one date, without inventing a holiday decision."""
    hol = holiday_on(d, venue["id"], h)
    if hol["status"] == "weekend" or hol["status"] == "holiday":
        return []
    certainty = "verified" if hol["status"] == "trading_day" else "unverified_holiday_calendar"
    events = []
    for i, s in enumerate(venue["sessions"]):
        events.append({
            "at": _at(d, s["start"]), "status": "pre-open" if s["id"] == "pre_open" else "open",
            "label": "Pre-open starts" if s["id"] == "pre_open" else "Market opens",
            "session_id": s["id"], "certainty": certainty,
            "holiday_status": hol["status"],
        })
        next_start = (venue["sessions"][i + 1]["start"]
                      if i + 1 < len(venue["sessions"]) else None)
        if next_start != s["end"]:
            events.append({
                "at": _at(d, s["end"]), "status": "closed",
                "label": "Market closes" if s["id"] == "regular" else f"{s['label']} ends",
                "session_id": s["id"], "certainty": certainty,
                "holiday_status": hol["status"],
            })
    return events


def _next_event(venue_id: str, now: datetime, h: dict, wanted: str | None = None,
                days: int = 21) -> dict | None:
    venue = VENUES.get(venue_id) or VENUES[PRIMARY_VENUE]
    for i in range(days):
        d = now.date() + timedelta(days=i)
        for e in _events_for_day(venue, d, h, now):
            if e["at"] <= now:
                continue
            if wanted and e["status"] != wanted:
                continue
            return {
                "at": e["at"].isoformat(),
                "at_ist": e["at"].strftime("%Y-%m-%d %H:%M IST"),
                "status": e["status"],
                "label": e["label"],
                "session_id": e["session_id"],
                "certainty": e["certainty"],
                "holiday_status": e["holiday_status"],
            }
    return None


def next_transition(venue_id: str, now: datetime | None = None,
                    holidays: dict | None = None) -> dict | None:
    now = _coerce_now(now)
    return _next_event(venue_id, now, holidays or holiday_data())


def next_open(venue_id: str, now: datetime | None = None,
              holidays: dict | None = None) -> dict | None:
    now = _coerce_now(now)
    return _next_event(venue_id, now, holidays or holiday_data(), wanted="open")


def month_grid(year: int, month: int, now: datetime | None = None,
               holidays: dict | None = None) -> dict:
    """A month of NSE holiday evidence. No holiday names are invented."""
    now = _coerce_now(now)
    h = holidays or holiday_data()
    first = date(year, month, 1)
    n = _month_calendar.monthrange(year, month)[1]
    days = []
    for dom in range(1, n + 1):
        d = date(year, month, dom)
        hol = holiday_on(d, PRIMARY_VENUE, h)
        weekend = d.weekday() >= 5
        trading = None if weekend or hol.get("status") != "trading_day" else True
        if weekend:
            trading = False
        elif hol.get("status") == "holiday":
            trading = False
        days.append({
            "date": d.isoformat(), "day": dom, "weekday": d.strftime("%a"),
            "weekend": weekend,
            "holiday": hol.get("is_holiday"),
            "holiday_status": hol.get("status"),
            "trading_day": trading,
            "is_today": d == now.date(),
            "covered": hol.get("status") != "unknown",
        })
    return {
        "year": year, "month": month,
        "label": first.strftime("%B %Y"),
        "first_weekday": first.weekday(),
        "days": days,
        "holiday_source": h,
    }


def upcoming_holidays(now: datetime | None = None, holidays: dict | None = None,
                      days_ahead: int = 120) -> list[dict]:
    now = _coerce_now(now)
    h = holidays or holiday_data()
    out = []
    for iso in h.get("days") or []:
        d = _parse_date(iso)
        if d is None or d < now.date():
            continue
        if (d - now.date()).days > days_ahead:
            continue
        out.append({
            "date": iso, "weekday": d.strftime("%a"),
            "days_until": (d - now.date()).days,
            "source": h.get("source"),
            "fetched_at": h.get("fetched_at"),
        })
    return out


def payload(now: datetime | None = None, month: str | None = None) -> dict:
    """Everything the calendar page and the today/next strip need in one small body."""
    now = _coerce_now(now)
    h = holiday_data()
    year, mon = now.year, now.month
    if month:
        try:
            y, m = str(month).split("-", 1)
            year, mon = int(y), int(m)
            if not (2000 <= year <= 2100 and 1 <= mon <= 12):
                year, mon = now.year, now.month
        except (TypeError, ValueError):
            year, mon = now.year, now.month
    venues = [status_for(vid, now, h) for vid in VENUES]
    primary = next(v for v in venues if v["venue"] == PRIMARY_VENUE)
    grid = month_grid(year, mon, now, h)
    return {
        "as_of": now.isoformat(),
        "as_of_ist": now.strftime("%Y-%m-%d %H:%M:%S IST"),
        "timezone": "Asia/Kolkata",
        "market_session_basis": "venue session windows; NSE holiday list cached",
        "primary_venue": PRIMARY_VENUE,
        "today": {
            "date": now.date().isoformat(),
            "status": primary["status"],
            "reason": primary["reason"],
            "session": primary["session"],
            "next_transition": primary["next_transition"],
            "next_open": primary["next_open"],
            "holiday": primary["holiday"],
            "label": primary["label"],
        },
        "venues": venues,
        "month": grid,
        "holidays": {
            "source": h.get("source"),
            "source_url": h.get("source_url"),
            "cache_file": h.get("cache_file"),
            "fetched_at": h.get("fetched_at"),
            "fetched_at_ist": h.get("fetched_at_ist"),
            "age_days": h.get("age_days"),
            "status": h.get("status"),
            "stale": h.get("stale"),
            "covered_years": h.get("covered_years"),
            "upcoming": upcoming_holidays(now, h),
            "note": h.get("note"),
        },
        "expiries": {
            "status": "not_loaded",
            "provider": "upstox",
            "endpoint": "/api/optionchain/expiries?sym=NIFTY",
            "scope": "NIFTY index option expiries only",
            "note": ("The calendar never calls a provider on load. Use the button to "
                     "request the current NIFTY expiry list and its provider timestamp."),
        },
        "notes": [
            "All times are IST. Sessions are half-open [start, end).",
            "Weekends are structural. NSE holidays come only from the cached holiday-master list.",
            "A date outside the cached year coverage, or a venue without a verified holiday feed, is unknown.",
        ],
    }


def reset_cache() -> None:
    """Testing hook: forget the parsed holiday file."""
    _HOLI_CACHE["key"] = None
    _HOLI_CACHE["data"] = None
