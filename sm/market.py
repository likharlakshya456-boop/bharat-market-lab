"""NSE clock in IST (hours, holidays) and plain HTTP helpers shared by the app."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from . import breakers as B

IST = ZoneInfo("Asia/Kolkata")
UA = {"User-Agent": "Mozilla/5.0"}
DATA = Path(__file__).resolve().parent.parent / "data"
DATA.mkdir(exist_ok=True)
HOLI = DATA / "holidays.json"


def get(url, timeout=20):
    """HTTP GET guarded by a per-provider circuit breaker.

    An open breaker fails fast with BreakerOpen instead of hammering a provider
    that just rate-limited or died. A single logical call records one outcome.
    """
    prov = B.provider_for(url)
    if not B.allow(prov):
        raise B.BreakerOpen(prov, B.retry_after(prov))
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
    except urllib.error.HTTPError as e:
        retry = 120.0 if e.code == 429 else (300.0 if e.code in (401, 403) else None)
        B.record(prov, False, retry_after_sec=retry, error=f"HTTP {e.code}")
        raise
    except Exception as e:
        B.record(prov, False, error=type(e).__name__)
        raise
    B.record(prov, True)
    return body


def get_json(url, timeout=20):
    return json.loads(get(url, timeout))


def holidays():
    """NSE trading holidays from NSE's public list, refreshed once a week."""
    try:
        d = json.loads(HOLI.read_text())
        if time.time() - d["fetched"] < 7 * 86400:
            return set(d["days"])
    except Exception:
        d = None
    try:
        rows = get_json("https://www.nseindia.com/api/holiday-master?type=trading", 15).get("CM", [])
        days = sorted({datetime.strptime(r["tradingDate"], "%d-%b-%Y").date().isoformat() for r in rows})
        HOLI.write_text(json.dumps({"days": days, "fetched": time.time()}))
        return set(days)
    except Exception:
        return set(d["days"]) if d else set()


def now_ist():
    return datetime.now(IST)


def is_trading_day(d, hol=None):
    return d.weekday() < 5 and d.isoformat() not in (hol if hol is not None else holidays())


def last_trading_day(t=None):
    """Date of the latest trading session that has opened (IST).

    On a weekend or holiday this is the previous trading day; before the
    first 5-minute bar closes (09:20 IST) on a trading day it is also the
    previous session. From 09:20 it is today. Used to judge whether cached
    bars are from the last completed session instead of comparing them with
    the calendar date.
    """
    t = t or now_ist()
    d = t.date()
    minutes = t.hour * 60 + t.minute
    hol = holidays()
    if is_trading_day(d, hol) and minutes < 560:
        d -= timedelta(days=1)
    while not is_trading_day(d, hol):
        d -= timedelta(days=1)
    return d


def market_status(t=None):
    t = t or now_ist()
    m = t.hour * 60 + t.minute
    if not is_trading_day(t.date()):
        return "closed"
    if m < 555:
        return "pre-open" if m >= 540 else "closed"
    return "open" if m < 930 else "closed"


def is_open():
    return market_status() == "open"


def session_minutes(idx):
    """Minutes since 09:15 IST for a UTC index, and each bar's IST date."""
    lt = idx.tz_convert(IST)
    return (lt.hour - 9) * 60 + lt.minute - 15, pd.Index(lt.date)


def minute_now():
    t = now_ist()
    return t.hour * 60 + t.minute - 555
