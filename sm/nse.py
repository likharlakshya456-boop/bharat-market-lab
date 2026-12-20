"""NSE website (nseindia.com) public index feed, server-side, no auth.

The official source: ``GET /api/allIndices`` returns every NSE index print
(last, previousClose, open/high/low, PE, breadth). NSE sits behind Akamai:
requests need browser-like headers plus the session cookies the homepage
sets, and the .com host 301-redirects to .in. We prime a cookie jar once
and reuse it; on 401/403 we re-prime once before recording a breaker
failure, so a stale Akamai cookie self-heals instead of poisoning the feed.

``allIndices`` carries no per-index quote timestamp, so quotes here are
``source_time=None`` with ``freshness_basis=fetch_time_only``; the quote
contract's ``nse`` thresholds (open: fresh 180s / delayed 900s) apply to
server receipt age. When NSE is unreachable the cached rows are returned
with their original fetch_time (honestly stale), never fabricated.

Index symbols mapped here are the cash NSE indices this app boards:
NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY. SENSEX/BANKEX are BSE indices and
stay on Upstox.
"""

import http.cookiejar
import json
import os
import threading
import time
import urllib.error
import urllib.request

from . import breakers as B
from . import market as _M

BASE = "https://www.nseindia.com"
ALL_INDICES_URL = BASE + "/api/allIndices"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}

# App symbol -> NSE index name as printed by /api/allIndices.
INDEX_SYMBOLS = {
    "NIFTY": "NIFTY 50",
    "BANKNIFTY": "NIFTY BANK",
    "FINNIFTY": "NIFTY FIN SERVICE",
    "MIDCPNIFTY": "NIFTY MID SELECT",
}

_lock = threading.RLock()  # RLock: indices() holds it while _fresh_rows updates
_opener = None
_cache = {"at": 0.0, "rows": [], "fetch_time": None, "parsed": {}}
DEFAULT_TTL = 30.0


def poll_interval() -> float:
    """Seconds between allIndices fetches while the market session runs.

    One fetch serves every index, so a 1 s poll is a single request per
    second (3.6k/hour at most) — but only during open/pre-open. After the
    close the prints do not change, so polling stays at 30 s instead of
    hammering NSE around the clock into a bot ban. Override with
    BML_NSE_POLL_SEC (clamped to [1, 60]).
    """
    try:
        v = float(os.environ.get("BML_NSE_POLL_SEC", 1))
    except (TypeError, ValueError):
        v = 1.0
    return min(60.0, max(1.0, v))


def _session_ttl(ttl=None) -> float:
    """Explicit ttl wins; otherwise 1 s in session, 30 s after the close."""
    if ttl is not None:
        return float(ttl)
    try:
        session = _M.market_status()
    except Exception:
        session = "unknown"
    return poll_interval() if session in ("open", "pre-open") else DEFAULT_TTL


def _num(v):
    """Finite float or None. NSE prints plain numbers; tolerate commas/strings."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, str):
        v = v.strip().replace(",", "")
        if not v:
            return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def parse(rows, fetch_time=None):
    """Pure: allIndices rows -> {app_symbol: quote-core dict}. Junk rows skipped."""
    by_name = {}
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        name = (r.get("indexSymbol") or r.get("index") or "").strip().upper()
        if name:
            by_name[name] = r
    out = {}
    for sym, name in INDEX_SYMBOLS.items():
        r = by_name.get(name.upper())
        if not r:
            continue
        last = _num(r.get("last"))
        if last is None or last <= 0:
            continue
        out[sym] = {
            "last": last,
            "prev": _num(r.get("previousClose")),
            "open": _num(r.get("open")),
            "high": _num(r.get("high")),
            "low": _num(r.get("low")),
            "fetch_time": fetch_time,
            "source_time": None,
            "source_time_quality": "unavailable",
        }
    return out


def _make_opener():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def _prime(opener, timeout=15):
    """Hit the homepage so Akamai sets session cookies. Best effort only."""
    try:
        req = urllib.request.Request(BASE + "/", headers=HEADERS)
        with opener.open(req, timeout=timeout) as resp:
            resp.read()
    except Exception:
        pass


def _fetch_once(opener, url, timeout=15, headers=None):
    req = urllib.request.Request(url, headers=headers or HEADERS)
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_url(url, *, timeout=15, referer=None, provider="nse_option"):
    """Fetch one NSE JSON endpoint with the shared cookie jar and its own breaker.

    Used by the option-chain reader so the NSE chain does not share failure
    state with the 1-second index poll. On 401/403 the cookies are re-primed
    once, mirroring ``fetch_all``.
    """
    global _opener
    if not B.allow(provider):
        raise B.BreakerOpen(provider, B.retry_after(provider))
    if _opener is None:
        _opener = _make_opener()
        _prime(_opener, timeout)
    headers = dict(HEADERS)
    if referer:
        headers["Referer"] = referer
    try:
        data = _fetch_once(_opener, url, timeout, headers=headers)
        B.record(provider, True)
        return data
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            _opener = _make_opener()
            _prime(_opener, timeout)
            try:
                data = _fetch_once(_opener, url, timeout, headers=headers)
                B.record(provider, True)
                return data
            except urllib.error.HTTPError as e2:
                retry = 120.0 if e2.code == 429 else 300.0
                B.record(provider, False, retry_after_sec=retry, error=f"HTTP {e2.code}")
                raise
            except Exception as e2:
                B.record(provider, False, error=type(e2).__name__)
                raise
        retry = 120.0 if e.code == 429 else None
        B.record(provider, False, retry_after_sec=retry, error=f"HTTP {e.code}")
        raise
    except Exception as e:
        B.record(provider, False, error=type(e).__name__)
        raise


def india_vix(ttl=None):
    """Latest INDIA VIX print from allIndices, or None (never fabricated)."""
    try:
        for r in all_rows(ttl):
            name = (r.get("indexSymbol") or r.get("index") or "").strip().upper()
            if name in ("INDIA VIX", "INDIAVIX"):
                v = _num(r.get("last"))
                if v is not None and v > 0:
                    return v
    except Exception:
        pass
    return None


def fetch_all(timeout=15):
    """Raw /api/allIndices payload, guarded by the shared breaker.

    One logical call records one outcome. On 401/403 the cookie jar is
    re-primed and the fetch retried once before failing.
    """
    global _opener
    prov = "nse"
    if not B.allow(prov):
        raise B.BreakerOpen(prov, B.retry_after(prov))
    if _opener is None:
        _opener = _make_opener()
        _prime(_opener, timeout)
    try:
        data = _fetch_once(_opener, ALL_INDICES_URL, timeout)
        B.record(prov, True)
        return data
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            _opener = _make_opener()
            _prime(_opener, timeout)
            try:
                data = _fetch_once(_opener, ALL_INDICES_URL, timeout)
                B.record(prov, True)
                return data
            except urllib.error.HTTPError as e2:
                retry = 120.0 if e2.code == 429 else 300.0
                B.record(prov, False, retry_after_sec=retry, error=f"HTTP {e2.code}")
                raise
            except Exception as e2:
                B.record(prov, False, error=type(e2).__name__)
                raise
        retry = 120.0 if e.code == 429 else None
        B.record(prov, False, retry_after_sec=retry, error=f"HTTP {e.code}")
        raise
    except Exception as e:
        B.record(prov, False, error=type(e).__name__)
        raise


def _fresh_rows(ttl=None):
    """Cached (rows, fetch_time); refetched when older than ttl or empty."""
    ttl = _session_ttl(ttl)
    now = time.time()
    if _cache["rows"] and (now - _cache["at"]) < ttl:
        return _cache["rows"], _cache["fetch_time"]
    try:
        payload = fetch_all()
    except Exception:
        # Honestly stale: keep the last good rows with their fetch_time.
        return _cache["rows"], _cache["fetch_time"]
    rows = payload.get("data") or []
    if not isinstance(rows, list):
        rows = []
    with _lock:
        _cache.update(at=now, rows=rows, fetch_time=now,
                      parsed=parse(rows, fetch_time=now))
    return rows, now


def all_rows(ttl=None):
    """Raw allIndices rows (for richer consumers like sx.live)."""
    with _lock:
        rows, _ = _fresh_rows(ttl)
        return list(rows)


def indices(ttl=None):
    """{app_symbol: quote-core} for the mapped NSE indices.

    Cache lifetime is session-aware (see _session_ttl): 1 s while the
    market is open/pre-open so prints land every poll cycle, 30 s after
    the close. Pass an explicit ttl to override.
    """
    with _lock:
        rows, fetch_time = _fresh_rows(ttl)
        if _cache["parsed"] and _cache["fetch_time"] == fetch_time:
            return dict(_cache["parsed"])
        parsed = parse(rows, fetch_time=fetch_time)
        _cache["parsed"] = parsed
        return dict(parsed)


def quote(sym, ttl=None):
    """One index quote-core dict or None. Never raises ({} when unavailable)."""
    if sym not in INDEX_SYMBOLS:
        return None
    return indices(ttl).get(sym)
