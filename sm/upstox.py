"""Public Upstox JSON endpoints used server-side (no auth, no Data API plan).

Upstox's own site calls these anonymously. They are the reliable fallback where
NSE blocks this machine and Yahoo's Sensex intraday series disagrees with the
official BSE print.
"""

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from . import breakers as B

BASE = "https://service.upstox.com"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://upstox.com/",
    "Origin": "https://upstox.com",
}

INDEX_KEYS = {
    "NIFTY": "NSE_INDEX|Nifty 50",
    "BANKNIFTY": "NSE_INDEX|Nifty Bank",
    "FINNIFTY": "NSE_INDEX|Nifty Fin Service",
    "MIDCPNIFTY": "NSE_INDEX|NIFTY MID SELECT",
    "SENSEX": "BSE_INDEX|SENSEX",
    "BANKEX": "BSE_INDEX|BANKEX",
}

_lock = threading.Lock()
_quote_cache = {}


def get_json(url, timeout=15, retries=3):
    """Upstox JSON GET guarded by the shared breaker; one outcome per call."""
    prov = "upstox"
    if not B.allow(prov):
        raise B.BreakerOpen(prov, B.retry_after(prov))
    last = None
    retry_hint = None
    for attempt in range(retries):
        headers = dict(HEADERS)
        headers["x-request-id"] = "WUPW-" + str(uuid.uuid4())
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            B.record(prov, True)
            return data
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429:
                retry_hint = 120.0
                break                       # never retry into a rate limit
            if e.code in (401, 403):
                retry_hint = 300.0
                break
            if attempt < retries - 1:
                time.sleep(0.4 * (attempt + 1))
        except Exception as e:  # transient upstream hiccups are common
            last = e
            if attempt < retries - 1:
                time.sleep(0.4 * (attempt + 1))
    if last is None:
        last = RuntimeError("empty response")
    err = (f"HTTP {last.code}" if isinstance(last, urllib.error.HTTPError)
           else type(last).__name__)
    B.record(prov, False, retry_after_sec=retry_hint, error=err)
    raise last


def quote(sym_or_key, ttl=8.0):
    """Latest index quote: {last, prev, open, high, low, time} or None.

    Mirrors the official BSE/NSE print (verified against Moneycontrol and
    Google Finance for Sensex). Cached briefly so a feed cycle cannot hammer it.
    """
    key = INDEX_KEYS.get((sym_or_key or "").upper(), sym_or_key)
    if not key:
        return None
    now = time.time()
    with _lock:
        hit = _quote_cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]

    data = get_json(f"{BASE}/market-data-api/v2/open/quote?i={urllib.parse.quote(key)}&interval=1d")
    tokens = (data.get("data") or {}).get("token_data") or {}
    tok = tokens.get(key) or next(iter(tokens.values()), None)
    if not tok:
        return None
    ohlc = tok.get("ohlc") or {}
    out = {
        "last": float(tok.get("lastPrice") or 0),
        "prev": float(tok.get("closePrice") or 0),
        "open": float(ohlc.get("open") or 0),
        "high": float(ohlc.get("high") or 0),
        "low": float(ohlc.get("low") or 0),
        # `time` is when this server received the quote, NOT an exchange tick
        # time. The public endpoint carries no trustworthy zoned quote instant
        # (lastTradeTime is an unzoned string, timestamp is unreliable, ohlc.ts
        # is the day start), so source_time stays None and the contract labels
        # freshness as fetch_time_only.
        "time": now,
        "fetch_time": now,
        "source_time": None,
        "source_time_quality": "unavailable",
        "provider_time_raw": {k: tok.get(k) for k in ("lastTradeTime", "timestamp")
                              if tok.get(k) not in (None, "")},
    }
    if out["last"] <= 0:
        return None
    with _lock:
        _quote_cache[key] = (now, out)
    return out


ROOT = None  # set by caller-free lazy path below
_INSTR = {"at": 0.0, "map": None}
_INSTR_TTL = 7 * 86400
_INSTR_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"


def _instr_file():
    from pathlib import Path
    return Path(__file__).resolve().parent.parent / "data" / "upstox_instruments.json"


def instruments():
    """Trading symbol -> Upstox instrument key for NSE equities, cached on disk.

    Upstox publishes the same master its own site uses. Building it once means a
    single symbol can be quoted accurately without scanning 90,000 rows.
    """
    now = time.time()
    with _lock:
        if _INSTR["map"] is not None and now - _INSTR["at"] < _INSTR_TTL:
            return _INSTR["map"]
    path = _instr_file()
    if path.exists():
        try:
            blob = json.loads(path.read_text())
            if now - float(blob.get("at") or 0) < _INSTR_TTL and blob.get("map"):
                with _lock:
                    _INSTR.update(at=float(blob["at"]), map=blob["map"])
                return blob["map"]
        except Exception:
            pass
    import gzip
    req = urllib.request.Request(_INSTR_URL, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=60) as resp:
        rows = json.loads(gzip.decompress(resp.read()).decode("utf-8"))
    m = {}
    for r in rows:
        if r.get("segment") != "NSE_EQ":
            continue
        sym = (r.get("trading_symbol") or "").strip()
        key = r.get("instrument_key")
        if sym and key:
            m[sym] = key
    if m:
        with _lock:
            _INSTR.update(at=now, map=m)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"at": now, "map": m}))
        except Exception:
            pass
    return m


def key_for(sym):
    if not sym:
        return None
    m = instruments()
    s = sym.upper()
    return m.get(s) or m.get(s.replace("_X", "")) or None


def quotes(symbols, chunk=100, ttl=6.0):
    """Official NSE equity quotes for many symbols in few calls.

    Upstox caps a multi-token request well under its stated 500, so chunks stay at
    100 keys (~2.2 KB of URL). Returns {symbol: quote} for whatever answered; a
    failed chunk is skipped rather than guessed.
    """
    m = instruments()
    wanted = {}
    for s in symbols:
        k = m.get(s) or m.get(str(s).upper().replace("_X", ""))
        if k:
            wanted[s] = k
    if not wanted:
        return {}
    now = time.time()
    out = {}
    items = list(wanted.items())
    for i in range(0, len(items), chunk):
        part = items[i:i + chunk]
        ik = ",".join(urllib.parse.quote(k) for _, k in part)
        url = f"{BASE}/market-data-api/v2/open/quote?i={ik}&interval=1d"
        try:
            data = get_json(url, retries=1)
        except Exception:
            continue
        toks = (data.get("data") or {}).get("token_data") or {}
        for sym, key in part:
            tok = toks.get(key) or toks.get(urllib.parse.unquote(key))
            if not tok:
                continue
            ohlc = tok.get("ohlc") or {}
            last = float(tok.get("lastPrice") or 0)
            if last <= 0:
                continue
            out[sym] = {
                "last": last,
                "prev": float(tok.get("closePrice") or 0),
                "open": float(ohlc.get("open") or 0),
                "high": float(ohlc.get("high") or 0),
                "low": float(ohlc.get("low") or 0),
                "volume": float(tok.get("volume") or 0),
                "time": now,
                "fetch_time": now,
                "source_time": None,
                "source_time_quality": "unavailable",
            }
            # Prime the single-symbol cache too: any consumer calling quote(key)
            # right after a batch read gets this print instead of a new request.
            with _lock:
                _quote_cache[key] = (now, out[sym])
    return out
