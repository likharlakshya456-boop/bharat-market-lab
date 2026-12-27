"""Market dashboard: Smart Money (every F&O stock and the three indices, live) on top and the
Sector Map (sectors, the stocks inside, one stock up close) below, on one page.
Run ./run.sh, then open http://localhost:8810.

Two data engines run side by side: sm/ (the Smart Money tape) and sx/ (the Sector Map)."""
import calendar
import gzip
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import threading
import time
from datetime import datetime, timezone, timedelta
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np
import pandas as pd

from sm import alerts as AL
from sm import feed as F
from sm import quote_contract as Q
from sm import dhan_feed as DF
from sm import brokers as BR
from sm import strategy_live as SL
from sm import global_market as GM
from sm import health as HM
from sm import market_calendar as CAL
from sm import news_sentiment as NS
from sm import fii_dii as FIIDII
from sm import macro_radar as MACRO
from sm import oi_tracker as OIT
from sm import option_chain as OC
from sm import provider_compare as PCMP
from sm import replay as RPL
from sm import scanner as SCAN
from sx import live as L
from sx import market as M
from sx import news as N
from sx import smc
from sx import universe as U
from lab import live as LV
from lab import swing_live as SW
from lab import research as RS
from lab.strategies import STRATEGIES
import paper as P
import contact as CONTACT
import account as AC
import pay as PAY
from engines import intelligence as E1, quant as E2, execution as E3, learning as E4
from engines import sweep_choch as SC
from engines import options_engine as OE
from engines import best_strategy as BS
from engines import options_selector as OS

ROOT = Path(__file__).resolve().parent
import os
PORT = int(os.environ.get("PORT", 8810))
_C = {}


def _load_env_file(path=None):
    """Load simple KEY=VALUE lines from .env (never overriding real env).

    Secrets stay in the gitignored .env; nothing is logged or echoed.
    """
    p = Path(path) if path else Path(__file__).resolve().parent / ".env"
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


_load_env_file()


def cached(key, secs, fn):
    if key in _C and time.time() - _C[key][0] < secs:
        return _C[key][1]
    v = fn()
    _C[key] = (time.time(), v)
    return v


def r2(x):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), 2)


# ---------- auth / session helpers ----------

SESSION_COOKIE = "bml_session"

def _cookie(header, name=SESSION_COOKIE):
    for part in (header or "").split(";"):
        part = part.strip()
        if part.startswith(name + "="):
            return part[len(name) + 1:]
    return ""

def _same_origin(handler):
    # Browser POSTs must come from our own origin (basic CSRF guard).
    origin = (handler.headers.get("Origin") or "").strip()
    host = (handler.headers.get("Host") or "").strip()
    if not origin:
        # allow non-browser/local tools that don't send Origin
        return True
    from urllib.parse import urlparse as _u
    o = _u(origin)
    return (o.netloc == host) and o.scheme in ("http", "https")


def current_user(handler):
    token = _cookie(handler.headers.get("Cookie"))
    if not token:
        return None, None
    row = AC.session_user(AC.db(), token)
    return row, token


def _server_timing_ms(handler, fallback_t0):
    t0 = getattr(handler, "_req_t0", None) or fallback_t0
    return max(0.0, (time.perf_counter() - t0) * 1000.0)


def _pack_json_entry(obj):
    raw = json.dumps(obj, default=str, separators=(",", ":")).encode()
    gz = gzip.compress(raw, 1) if len(raw) > 1024 else None
    etag_raw = '"' + hashlib.sha256(raw).hexdigest() + '"'
    etag_gz = ('"' + hashlib.sha256(gz).hexdigest() + '"') if gz is not None else etag_raw
    return {
        "raw": raw,
        "gz": gz,
        "etag_raw": etag_raw,
        "etag_gz": etag_gz,
        "at": time.monotonic(),
    }


def send_prebuilt(handler, entry, code=200, cookie=None, cache="no-store", timing_label="app"):
    t0 = time.perf_counter()
    accept = (getattr(handler, "headers", {}) or {}).get("Accept-Encoding", "") or ""
    compressed = entry["gz"] is not None and "gzip" in accept.lower()
    body = entry["gz"] if compressed else entry["raw"]
    etag = entry["etag_gz"] if compressed else entry["etag_raw"]
    dur_ms = _server_timing_ms(handler, t0)

    inm = (getattr(handler, "headers", {}) or {}).get("If-None-Match", "")
    if inm and inm.strip('"') == etag.strip('"'):
        try:
            handler.send_response(304)
            handler.send_header("Content-Type", "application/json")
            handler.send_header("Cache-Control", cache)
            handler.send_header("ETag", etag)
            handler.send_header("Vary", "Accept-Encoding")
            handler.send_header("Server-Timing", f"{timing_label};dur={dur_ms:.2f}")
            handler.send_header("Content-Length", "0")
            if cookie:
                handler.send_header("Set-Cookie", cookie)
            handler.end_headers()
        except (BrokenPipeError, ConnectionResetError, OSError):
            handler.close_connection = True
        return

    try:
        handler.send_response(code)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Cache-Control", cache)
        handler.send_header("ETag", etag)
        handler.send_header("Vary", "Accept-Encoding")
        handler.send_header("Server-Timing", f"{timing_label};dur={dur_ms:.2f}")
        if compressed:
            handler.send_header("Content-Encoding", "gzip")
        handler.send_header("Content-Length", str(len(body)))
        if cookie:
            handler.send_header("Set-Cookie", cookie)
        handler.end_headers()
        handler.wfile.write(body)
    except (BrokenPipeError, ConnectionResetError, OSError):
        handler.close_connection = True


def send_json(handler, obj, code=200, cookie=None, cache="no-store"):
    t0 = time.perf_counter()
    # compact separators keep large market payloads smaller with identical JSON
    body = json.dumps(obj, default=str, separators=(",", ":")).encode()
    accept = (getattr(handler, "headers", {}) or {}).get("Accept-Encoding", "") or ""
    compressed = len(body) > 1024 and "gzip" in accept.lower()
    if compressed:
        body = gzip.compress(body, 1)

    # Strong ETag from the body hash; honour If-None-Match → 304 (no body).
    etag = '"' + hashlib.sha256(body).hexdigest() + '"'
    dur_ms = _server_timing_ms(handler, t0)
    inm = (getattr(handler, "headers", {}) or {}).get("If-None-Match", "")
    if inm and inm.strip('"') == etag.strip('"'):
        try:
            handler.send_response(304)
            handler.send_header("Content-Type", "application/json")
            handler.send_header("Cache-Control", cache)
            handler.send_header("ETag", etag)
            handler.send_header("Vary", "Accept-Encoding")
            handler.send_header("Server-Timing", f"app;dur={dur_ms:.2f}")
            handler.send_header("Content-Length", "0")
            if cookie:
                handler.send_header("Set-Cookie", cookie)
            handler.end_headers()
        except (BrokenPipeError, ConnectionResetError, OSError):
            handler.close_connection = True
        return

    try:
        handler.send_response(code)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Cache-Control", cache)
        handler.send_header("ETag", etag)
        handler.send_header("Vary", "Accept-Encoding")
        handler.send_header("Server-Timing", f"app;dur={dur_ms:.2f}")
        if compressed:
            handler.send_header("Content-Encoding", "gzip")
        handler.send_header("Content-Length", str(len(body)))
        if cookie:
            handler.send_header("Set-Cookie", cookie)
        handler.end_headers()
        handler.wfile.write(body)
    except (BrokenPipeError, ConnectionResetError, OSError):
        handler.close_connection = True


# Pre-serialized + pre-gzipped RAM response cache with stale-while-revalidate.
# Eliminates repeated JSON serialization, gzip compression, SHA-256 hashing,
# and blocking upstream fetches on hot read-only endpoints.
_HOT_LOCK = threading.Lock()
_HOT_ENTRIES = {}
_HOT_INFLIGHT = set()
_PAPER_VERSION = 0


def bump_paper_version():
    global _PAPER_VERSION
    _PAPER_VERSION += 1
    with _HOT_LOCK:
        for k in list(_HOT_ENTRIES):
            if isinstance(k, tuple) and k and k[0] == "paper_portfolio":
                _HOT_ENTRIES.pop(k, None)


def _refresh_hot_key(key, builder):
    try:
        entry = _pack_json_entry(builder())
        with _HOT_LOCK:
            _HOT_ENTRIES[key] = entry
    except Exception:
        pass
    finally:
        with _HOT_LOCK:
            _HOT_INFLIGHT.discard(key)


def prewarm_hot(key, builder):
    """Build and store a pre-serialized response entry in RAM."""
    entry = _pack_json_entry(builder())
    with _HOT_LOCK:
        _HOT_ENTRIES[key] = entry
    return entry


def serve_hot(handler, key, ttl, builder, stale_max=None, cache="no-store", force=False):
    """Serve pre-serialized bytes from RAM in <1 ms; stale-while-revalidate when older than ttl."""
    now = time.monotonic()
    if not force:
        with _HOT_LOCK:
            entry = _HOT_ENTRIES.get(key)
        if entry is not None:
            age = now - entry["at"]
            if age < ttl:
                return send_prebuilt(handler, entry, cache=cache, timing_label="app-ram")
            if stale_max is not None and age < stale_max:
                with _HOT_LOCK:
                    if key not in _HOT_INFLIGHT:
                        _HOT_INFLIGHT.add(key)
                        threading.Thread(
                            target=_refresh_hot_key,
                            args=(key, builder),
                            daemon=True,
                        ).start()
                return send_prebuilt(handler, entry, cache=cache, timing_label="app-swr")
    entry = _pack_json_entry(builder())
    with _HOT_LOCK:
        _HOT_ENTRIES[key] = entry
    return send_prebuilt(handler, entry, cache=cache, timing_label="app-cold")


def session_cookie(token, max_age=30*86400, clear=False):
    # HttpOnly cookie; SameSite=Lax. Secure only when behind https (we detect via header at response time is hard,
    # so keep Lax/HttpOnly; local http works, real https deployments are fine).
    if clear:
        return f"{SESSION_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"
    return f"{SESSION_COOKIE}={token}; Path=/; Max-Age={max_age}; HttpOnly; SameSite=Lax"


# one checkout dedupe table for the process (double-click / retried create-order)
_ORDER_DEDUPE = PAY.OrderDeduper()

# ---------- SEO / canonical origin (environment-driven) ----------

def public_origin():
    """Production origin from PUBLIC_ORIGIN (e.g. https://indianmarketlive.com). Empty if unset."""
    AL._load_env()
    origin = (os.environ.get("PUBLIC_ORIGIN") or "").strip().rstrip("/")
    return origin if origin.startswith(("https://", "http://")) else ""


def seo_indexable():
    """Indexable only when explicitly enabled AND a real https origin is configured.

    Temporary tunnels and local runs therefore stay noindex by default.
    """
    AL._load_env()
    return os.environ.get("SEO_INDEXABLE", "0") == "1" and public_origin().startswith("https://")


def robots_header():
    return None if seo_indexable() else "noindex, nofollow, noarchive"


def file_freshness(path, stale_after_s=86400):
    """Honest 'as of' metadata for cached research results (never implies live)."""
    stat = path.stat()
    age = max(0.0, time.time() - stat.st_mtime)
    return {
        "as_of": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(timespec="seconds"),
        "age_days": round(age / 86400, 1),
        "stale": age > stale_after_s,
    }


# ---------- alert administration (privacy) ----------

ALERT_TOKEN_HEADER = "X-Alert-Token"


def alert_access(handler, user_row):
    """Who may administer alerts: a signed-in user, or the operator token.

    Fails closed: with no session and no ALERTS_ADMIN_TOKEN configured,
    nobody can read private alert details or change alert settings.
    """
    if user_row:
        return True
    expected = AL.admin_token()
    got = (handler.headers.get(ALERT_TOKEN_HEADER) or "").strip()
    return bool(expected and got and hmac.compare_digest(expected, got))


# ---------- public email signup (double opt-in, rate limited) ----------

_EMAIL_RE = re.compile(r"^[\w.+-]+@[\w-]+\.[\w.]+$")
_SIGNUPS_FILE = ROOT / "data" / "alerts_signups.json"

# in-memory rate limit: ip -> [timestamps], email -> [timestamps]
_RATE_LIMITS = {"ip": {}, "email": {}}
_RATE_WINDOW_S = 3600          # 1 hour window
_RATE_MAX_PER_WINDOW = 3       # max submits per window
_TIMING_FLOOR_S = 5            # min seconds between submits from same ip
_LAST_SUBMIT = {}              # ip -> last submit timestamp


def _load_signups() -> dict:
    try:
        return json.loads(_SIGNUPS_FILE.read_text())
    except Exception:
        return {"signups": []}


def _save_signups(data: dict) -> None:
    _SIGNUPS_FILE.parent.mkdir(parents=True, exist_ok=True)
    _SIGNUPS_FILE.write_text(json.dumps(data, indent=1))


def _find_signup(email: str) -> dict | None:
    for s in _load_signups().get("signups", []):
        if s.get("email", "").lower() == email.lower():
            return s
    return None


def _rate_ok(ip: str, email: str) -> tuple[bool, str]:
    now = time.time()
    cutoff = now - _RATE_WINDOW_S

    # per-IP window
    ip_times = [t for t in _RATE_LIMITS["ip"].get(ip, []) if t > cutoff]
    if len(ip_times) >= _RATE_MAX_PER_WINDOW:
        return False, "Too many signup attempts. Please try again later."

    # per-email window
    email_times = [t for t in _RATE_LIMITS["email"].get(email, []) if t > cutoff]
    if email_times:
        return False, "An invitation for this email already exists. Check your inbox."

    # timing floor
    last = _LAST_SUBMIT.get(ip, 0)
    if now - last < _TIMING_FLOOR_S:
        return False, "Please wait a moment before submitting again."

    return True, ""


def _record_rate(ip: str, email: str) -> None:
    now = time.time()
    _RATE_LIMITS["ip"].setdefault(ip, []).append(now)
    _RATE_LIMITS["email"].setdefault(email, []).append(now)
    _LAST_SUBMIT[ip] = now


def _make_token() -> str:
    return secrets.token_urlsafe(24)


def _client_ip(handler) -> str:
    # X-Real-IP / X-Forwarded-For when behind a proxy; otherwise direct.
    for h in ("X-Real-IP", "X-Forwarded-For"):
        v = (handler.headers.get(h) or "").strip()
        if v:
            return v.split(",")[0].strip()
    return getattr(handler.client_connection, "getpeername", lambda: ("0.0.0.0", 0))()[0] or "0.0.0.0"


def _valid_email(email: str) -> bool:
    return bool(_EMAIL_RE.match(email or ""))


def alert_status_payload(authorized):
    """Public-safe alert status. Never the recipient, SMTP config or raw errors."""
    return {
        "enabled": bool(ALERT_WATCH["enabled"]),
        "market": M.market_status(),
        "delivery": "ready" if AL.delivery_ready() else "unavailable",
        "recipient_configured": bool(AL.recipient()),
        "sent_today": len(ALERT_WATCH["sent_today"]),
        "last_check": ALERT_WATCH["last_check"],
        "last_sent": ALERT_WATCH["last_sent"],
        "last_error": bool(ALERT_WATCH["last_error"]),
        "authorized": bool(authorized),
    }


def alert_send_result(res):
    """Strip private details from an alert send result before it leaves the server."""
    out = {"ok": bool(res.get("ok"))}
    if res.get("via"):
        out["via"] = res["via"]
    if not out["ok"]:
        out["error"] = AL.redact(res.get("error") or "email delivery failed")
    return out


# ---------- sectors ----------

def sec_members(sec):
    return U.members(sec, list((L.S["members"].get(sec["index"]) or {}).keys()))


def series_for(sec):
    """3-4 months of the sector: its NSE index from Yahoo when Yahoo has it, else the median of its stocks."""
    h = U.U["hist"].get("IDX:" + sec["index"])
    if h is not None and len(h) > 70:
        return h["close"].iloc[-70:] / h["close"].iloc[-70] * 100
    return U.sector_series(sec_members(sec))


def all_series():
    return cached(("series", M.now_ist().date().isoformat(), len(U.U["hist"])), 3600,
                  lambda: {s["name"]: series_for(s) for s in U.SECTORS})


def nifty_hist():
    h = U.U["hist"].get("IDX:NIFTY 50")
    return h["close"] if h is not None else None


def ret(series, n):
    if series is None or len(series) <= n:
        return None
    return float(series.iloc[-1] / series.iloc[-1 - n] - 1) * 100


def sector_move(sec, rng):
    ix = L.index_value(sec["index"])
    if rng == "today":
        return ix.get("pct")
    if rng in ("w1", "m1") and ix.get(rng) is not None:
        return ix.get(rng)
    s = all_series().get(sec["name"])
    return ret(s, {"w1": 5, "m1": 21, "m3": 63}[rng])


def nifty_move(rng):
    ix = L.index_value("NIFTY 50")
    if rng == "today":
        return ix.get("pct")
    if rng in ("w1", "m1") and ix.get(rng) is not None:
        return ix[rng]
    return ret(nifty_hist(), {"w1": 5, "m1": 21, "m3": 63}[rng])


def ranks_now(rng):
    v = {s["name"]: sector_move(s, rng) for s in U.SECTORS}
    order = sorted([k for k in v if v[k] is not None], key=lambda k: -v[k])
    return {k: i + 1 for i, k in enumerate(order)}, v


def rank_history(name, weeks=10):
    """Where the sector ranked among the 20 by its trailing month, at the end of each of the last weeks."""
    ser = all_series()
    out = []
    for w in range(weeks, -1, -1):
        end = -1 - w * 5
        vals = {}
        for k, s in ser.items():
            if s is not None and len(s) > 22 - end:
                vals[k] = float(s.iloc[end] / s.iloc[end - 21] - 1)
        order = sorted(vals, key=lambda k: -vals[k])
        if name in order:
            out.append({"date": str(ser[name].index[end].date()), "rank": order.index(name) + 1})
    return out


def themes():
    """Basic industries across the Nifty 500 with at least 5 stocks: their middle stock today and how many beat Nifty."""
    nifty = (L.index_value("NIFTY 50") or {}).get("pct") or 0
    by = {}
    for s, c in U.U["cls"].items():
        p = L.price(s)
        if c.get("basic") and p.get("pct") is not None:
            by.setdefault(c["basic"], []).append((s, p["pct"], c.get("sector")))
    out = []
    for b, rows in by.items():
        if len(rows) < 5:
            continue
        mid = float(np.median([r[1] for r in rows]))
        out.append({"name": b, "parent": rows[0][2], "n": len(rows), "beat": sum(r[1] > nifty for r in rows), "pct": round(mid, 2)})
    return sorted([t for t in out if t["pct"] > nifty], key=lambda t: -t["pct"])[:8]


def since(sec_name, iso):
    """How far the sector moved from the day of a headline to now."""
    s = all_series().get(sec_name)
    if s is None:
        return None
    d = pd.Timestamp(iso).tz_convert(M.IST).tz_localize(None).normalize()
    before = s[s.index < d]
    if not len(before):
        return None
    today = L.index_value(next(x["index"] for x in U.SECTORS if x["name"] == sec_name)).get("pct") or 0
    return round((float(s.iloc[-1] / before.iloc[-1]) * (1 + today / 100) - 1) * 100, 2)


def pins(items, dates):
    """Headlines bucketed onto the chart's days: per day a stack of N / R / P."""
    out = {}
    ds = [pd.Timestamp(d) for d in dates]
    for h in items:
        t = pd.Timestamp(h["time"]).tz_convert(M.IST).tz_localize(None).normalize()
        cand = [d for d in ds if d <= t]
        if not cand:
            continue
        k = str(cand[-1].date())
        out.setdefault(k, []).append({"tag": h["tag"][0], "title": h["title"], "source": h["source"], "link": h["link"]})
    return out


def rel_chart(a, b, items):
    """Two series rebased to 100 over the same days, with headline pins."""
    if a is None or b is None:
        return None
    df = pd.concat([a, b], axis=1, sort=True).ffill().dropna().iloc[-55:]
    if len(df) < 5:
        return None
    df = df / df.iloc[0] * 100
    dates = [str(d.date()) for d in df.index]
    return {"dates": dates, "a": [r2(x) for x in df.iloc[:, 0]], "b": [r2(x) for x in df.iloc[:, 1]], "pins": pins(items, dates)}


def horizon(rng):
    rk, vals = ranks_now(rng)
    first = L.S["day"]["snaps"][0]["sec"] if L.S["day"]["snaps"] else {}
    rk_open = {k: i + 1 for i, k in enumerate(sorted(first, key=lambda k: -first[k]))} if first else {}
    snaps = L.S["day"]["snaps"]
    secs = []
    for sec in U.SECTORS:
        mem = sec_members(sec)
        size = sum((L.S["stocks"].get(s) or {}).get("ffmc", 0) for s in mem)
        ix = L.index_value(sec["index"])
        v = vals.get(sec["name"])
        trail = None
        if rng == "today" and len(snaps) > 6:
            trail = snaps[-7]["sec"].get(sec["name"])
        session = M.market_status()
        vk = "official_close" if session == "closed" else "last_trade"
        cls = Q.classify(ix.get("source_time"), ix.get("fetch_time"), session, vk,
                         ix.get("source"))
        secs.append({"name": sec["name"], "index": sec["index"], "group": sec["group"], "v": r2(v), "size": size, "n": len(mem),
                     "rank": rk.get(sec["name"]), "rank_open": rk_open.get(sec["name"]), "trail": r2(trail), "live": bool(ix.get("live")),
                     "pct_display": Q.pct_display(v),
                     "source": ix.get("source"), "source_time": Q.iso_utc(ix.get("source_time")),
                     "fetch_time": Q.iso_utc(ix.get("fetch_time")), "age_sec": cls["age_sec"],
                     "status": cls["status"], "freshness_basis": cls["freshness_basis"],
                     "value_kind": vk,
                     "path": [[s["m"], s["sec"].get(sec["name"])] for s in snaps] if rng == "today" else []})
    climb = [{"name": s["name"], "from": s["rank_open"], "to": s["rank"]} for s in secs if s["rank_open"] and s["rank"]]
    if rng != "today":
        prev = {}
        for sec in U.SECTORS:
            sr = all_series().get(sec["name"])
            n = {"w1": 5, "m1": 21, "m3": 63}[rng]
            if sr is not None and len(sr) > n + 6:
                prev[sec["name"]] = float(sr.iloc[-6] / sr.iloc[-6 - n] - 1)
        order = sorted(prev, key=lambda k: -prev[k])
        climb = [{"name": k, "from": order.index(k) + 1, "to": rk[k]} for k in order if k in rk]
    news = []
    for sec in U.SECTORS:
        for h in N.sector(sec["name"], wait=False)[:4]:
            news.append({**h, "sector": sec["name"]})
    news.sort(key=lambda h: h["time"], reverse=True)
    for h in news[:14]:
        h["since"] = since(h["sector"], h["time"])
    mk = _C.get("mk", (0, []))[1]
    n = nifty_hist()
    chart = None
    if n is not None:
        c = n.iloc[-60:]
        dates = [str(d.date()) for d in c.index]
        chart = {"dates": dates, "a": [r2(x) for x in c], "pins": pins(mk + news, dates)}
    now = Q.now_epoch()
    bad = sum(1 for s in secs if s["status"] in ("stale", "invalid", "unavailable", "unverified"))
    delayed = sum(1 for s in secs if s["status"] == "delayed")
    status = "stale" if bad else ("delayed" if delayed else (
        "closed" if secs and all(s["status"] == "closed" for s in secs) else "fresh"))
    return {"range": rng, "nifty": {"v": r2(nifty_move(rng)), "last": L.index_value("NIFTY 50").get("last"),
                                    "pct_display": Q.pct_display(nifty_move(rng))},
            "sectors": secs, "groups": U.GROUPS,
            "climb": climb, "themes": themes() if rng == "today" else [], "news": news[:14], "chart": chart,
            "served_at": Q.iso_utc(now), "status": status, "stale_sectors": bad,
            "breadth_basis": "official_sector_index", "official_sector_indices": True,
            "snaps": [{"m": s["m"], "nifty": s["nifty"]} for s in snaps]}


def stock_row(s, c=None):
    c = c or U.U["cls"].get(s, {})
    p = L.price(s)
    st = U.stats(s)
    ltp = p.get("ltp")
    vr = (p.get("volume") / st["vol60"]) if p.get("volume") and st.get("vol60") else None
    session = M.market_status()
    vk = "official_close" if session == "closed" else "last_trade"
    cls = Q.classify(p.get("source_time"), p.get("fetch_time"), session, vk, p.get("source"))
    status = cls["status"] if ltp else "unavailable"
    return {"sym": s, "name": (c.get("name") or p.get("name") or s), "group": c.get("industry") or "Other", "basic": c.get("basic"),
            "ltp": r2(ltp), "pct": r2(p.get("pct")), "pct_display": Q.pct_display(p.get("pct")),
            "mcap": c.get("mcap") or p.get("ffmc") or 0, "live": bool(p.get("live")),
            "source": p.get("source"), "source_time": Q.iso_utc(p.get("source_time")),
            "fetch_time": Q.iso_utc(p.get("fetch_time")), "age_sec": cls["age_sec"],
            "status": status, "freshness_basis": cls["freshness_basis"] if ltp else "none",
            "value_kind": vk, "is_live": bool(cls["status"] == "fresh" and session == "open" and ltp),
            "w1": r2(st.get("w1")), "m1": r2(st.get("m1")), "m3": r2(st.get("m3")),
            "above50": (ltp > st["dma50"]) if ltp and st.get("dma50") else None, "near_high": bool(ltp and st.get("high52") and ltp >= st["high52"] * .95),
            "vol_ratio": r2(vr), "high52": r2(c.get("high52") or st.get("high52")), "dma50": r2(st.get("dma50"))}


def sector_view(name, rng):
    sec = next((x for x in U.SECTORS if x["name"].lower() == name.lower()), None)
    if not sec:
        return {"error": "unknown sector"}
    mem = sec_members(sec)
    L.focus(mem)
    rows = [stock_row(s) for s in mem]
    rows = [r for r in rows if r["ltp"]]
    groups = {}
    for r in rows:
        groups.setdefault(r["group"], []).append(r)
    def _above50(v):
        # None means we have no 50-day history for that name: count it as
        # unknown, never as "below" and never let it crash the sum.
        return sum(1 for r in v if r.get("above50") is True), sum(1 for r in v if r.get("above50") is not None)

    glist = [{"name": g, "n": len(v), "mid": r2(np.median([r["pct"] for r in v if r["pct"] is not None])),
              "above50": _above50(v)[0], "above50_known": _above50(v)[1],
              "stocks": sorted(v, key=lambda r: -(r["mcap"] or 0))} for g, v in groups.items()]
    glist.sort(key=lambda g: -sum(r["mcap"] or 0 for r in g["stocks"]))
    if len(glist) > 6:     # small groups fold into one
        rest = [r for g in glist[5:] for r in g["stocks"]]
        glist = glist[:5] + [{"name": "Other index members", "n": len(rest), "mid": r2(np.median([r["pct"] for r in rest])),
                              "above50": _above50(rest)[0], "above50_known": _above50(rest)[1],
                              "stocks": rest}]
    ix = L.index_value(sec["index"])
    rk, vals = ranks_now("today")
    snaps = L.S["day"]["snaps"]
    first = snaps[0]["sec"] if snaps else {}
    rk_open = sorted(first, key=lambda k: -first[k]).index(sec["name"]) + 1 if sec["name"] in first else None
    # stocks the sector index holds that NSE's classification files under another sector
    ix_mem = set((L.S["members"].get(sec["index"]) or {}).keys())
    own = set(U.members(sec))
    others = []
    for s in sorted(ix_mem - own):
        o = next((x for x in U.SECTORS if x is not sec and s in U.members(x)), None)
        if o:
            p = L.price(s)
            others.append({"sym": s, "sector": o["name"], "ltp": r2(p.get("ltp")), "pct": r2(p.get("pct"))})
    ser = all_series().get(sec["name"])
    wk_above = 0
    for r in rows:
        h = U.U["hist"].get(r["sym"])
        if h is not None and len(h) > 56:
            wk_above += int(h["close"].iloc[-6] > h["close"].iloc[-56:-6].mean())
    news = N.sector(sec["name"])
    for h in news:
        h["since"] = since(sec["name"], h["time"])
    mid = r2(np.median([r["pct"] for r in rows if r["pct"] is not None])) if rows else None
    nifty_pe = (L.S["indices"].get("NIFTY 50") or {}).get("pe")
    session = M.market_status()
    vk = "official_close" if session == "closed" else "last_trade"
    icls = Q.classify(ix.get("source_time"), ix.get("fetch_time"), session, vk, ix.get("source"))
    row_bad = sum(1 for r in rows if r["status"] in ("stale", "invalid", "unavailable", "unverified"))
    return {"name": sec["name"], "index": sec["index"], "group": sec["group"],
            "ix": {"last": ix.get("last"), "pct": ix.get("pct"), "pct_display": Q.pct_display(ix.get("pct")),
                   "w1": r2(sector_move(sec, "w1")), "m1": r2(sector_move(sec, "m1")),
                   "m3": r2(sector_move(sec, "m3")), "pe": ix.get("pe"), "live": bool(ix.get("live")),
                   "source": ix.get("source"), "source_time": Q.iso_utc(ix.get("source_time")),
                   "fetch_time": Q.iso_utc(ix.get("fetch_time")), "age_sec": icls["age_sec"],
                   "status": icls["status"], "freshness_basis": icls["freshness_basis"]},
            "served_at": Q.iso_utc(Q.now_epoch()), "stale_stocks": row_bad,
            "breadth_basis": "official_sector_index", "official_sector_indices": True,
            "nifty": {"pct": r2(nifty_move("today")), "w1": r2(nifty_move("w1")), "m1": r2(nifty_move("m1")), "m3": r2(nifty_move("m3")), "pe": nifty_pe},
            "rank": rk.get(sec["name"]), "rank_open": rk_open, "n": len(rows), "middle": mid, "groups": glist, "others": others[:14],
            "rank_hist": rank_history(sec["name"]),
            "inside": {"above50": sum(1 for r in rows if r.get("above50") is True),
                       "above50_known": sum(1 for r in rows if r.get("above50") is not None),
                       "above50_wk": wk_above, "rose_week": sum((r["w1"] or 0) > 0 for r in rows),
                       "near_high": sum(1 for r in rows if r.get("near_high")), "busy": sum((r["vol_ratio"] or 0) > 1.5 for r in rows), "n": len(rows)},
            "movers": sorted([r for r in rows if r["w1"] is not None], key=lambda r: -r["w1"])[:6],
            "laggards": sorted([r for r in rows if r["w1"] is not None], key=lambda r: r["w1"])[:4],
            "news": news[:10], "chart": rel_chart(ser, nifty_hist(), news)}


def stock_view(sym):
    sym = sym.upper()
    c = U.U["cls"].get(sym) or {}
    U.ensure_hist(sym)
    try:
        q = cached(("q", sym), 30, lambda: U.quote(sym))
    except Exception:
        q = {}
    c = {**c, **{k: v for k, v in q.items() if v is not None and k in ("delivery", "volume", "pe", "high52", "low52", "mcap", "name", "basic", "industry", "sector")}}
    row = stock_row(sym, c)
    try:
        lq = F.quote(sym)
        if lq and lq.get("ltp"):
            row["ltp"] = r2(lq["ltp"])
            if lq.get("prev"):
                row["pct"] = r2((lq["ltp"] / lq["prev"] - 1) * 100)
            row["pct_display"] = Q.pct_display(row.get("pct"))
            for k in ("source", "source_time", "fetch_time", "age_sec", "status",
                      "freshness_basis", "value_kind", "is_live"):
                if k in lq:
                    row[k] = lq[k]
    except Exception:
        pass
    # Names outside the Nifty 500 watch list (HPL and other F&O-only midcaps) have no
    # line in L.price, so the row's 50-DMA position and volume ratio were computed
    # against a null price. Recompute them from the official print we just got.
    _st = U.stats(sym)
    if row.get("ltp") is not None:
        if _st.get("dma50"):
            row["above50"] = row["ltp"] > _st["dma50"]
        if _st.get("high52"):
            row["near_high"] = bool(row["ltp"] >= _st["high52"] * 0.95)
        if _st.get("vol60") and c.get("volume"):
            row["vol_ratio"] = r2(c["volume"] / _st["vol60"])
    sec = next((x for x in U.SECTORS if sym in sec_members(x)), None)
    peers = []
    if sec:
        peers = [stock_row(s) for s in sec_members(sec)]
        peers = [p for p in peers if p["group"] == row["group"] and p["ltp"]]
    L.focus([sym] + [p["sym"] for p in peers])
    st = U.stats(sym)
    h = U.U["hist"].get(sym)
    sser = all_series().get(sec["name"]) if sec else None
    against = []
    if sec:
        sx = L.index_value(sec["index"])
        for k, lab in (("today", "Today"), ("w1", "Week"), ("m1", "1 month"), ("m3", "3 months")):
            a = row["pct"] if k == "today" else row[k]
            b = sx.get("pct") if k == "today" else sector_move(sec, k)
            against.append({"label": lab, "stock": r2(a), "sector": r2(b), "gap": r2(a - b) if a is not None and b is not None else None})
    rank = None
    if sec and row["w1"] is not None:
        ws = sorted([p for p in (stock_row(s) for s in sec_members(sec)) if p["w1"] is not None], key=lambda p: -p["w1"])
        rank = {"pos": next((i + 1 for i, p in enumerate(ws) if p["sym"] == sym), None), "of": len(ws)}
    lines = None
    if h is not None and len(h) > 63:
        a = h["close"].iloc[-63:]
        lines = {"stock": [r2(x / a.iloc[0] * 100) for x in a]}
        n = nifty_hist()
        if n is not None:
            nn = n.reindex(a.index).ffill()
            lines["nifty"] = [r2(x / nn.iloc[0] * 100) for x in nn]
        if sser is not None:
            ss = sser.reindex(a.index).ffill().bfill()
            lines["sector"] = [r2(x / ss.iloc[0] * 100) for x in ss]
        lines["m3"] = {"stock": r2(ret(h["close"], 63)), "sector": r2(sector_move(sec, "m3")) if sec else None, "nifty": r2(nifty_move("m3"))}
    news = N.stock(sym, c.get("name"))
    vol60 = st.get("vol60")
    return {"sym": sym, "row": row, "cls": {k: c.get(k) for k in ("sector", "industry", "basic", "pe", "mcap", "delivery", "high52", "low52", "name")},
            "sector": sec and {"name": sec["name"], "index": sec["index"]}, "peers": sorted(peers, key=lambda p: -(p["pct"] or -99)),
            "against": against, "rank": rank, "lines": lines, "news": news,
            "volume": {"today": q.get("volume"), "normal": r2(vol60), "ratio": r2((q.get("volume") or 0) / vol60) if vol60 else None},
            "delivery": c.get("delivery"), "dma50": r2(st.get("dma50")),
            "chart": rel_chart(h["close"] if h is not None else None, nifty_hist(), news)}


def search(q):
    q = q.strip().upper()
    out = [{"type": "sector", "name": s["name"]} for s in U.SECTORS if q in s["name"].upper()]
    for s, c in U.U["cls"].items():
        if q in s or q in (c.get("name") or "").upper():
            out.append({"type": "stock", "sym": s, "name": c.get("name"), "pct": L.price(s).get("pct")})
        if len(out) > 14:
            break
    return out


def chart(sym, tf):
    """Unified calibrated OHLCV + SMC chart shared by Sector Map and Smart Money."""
    return F.chart(sym, tf)


def _sx_quote(sym, row, session, now, instrument_type="equity"):
    """Quote envelope for one Sector Map row (Yahoo spark or NSE market-watch).

    Stock rows use `ltp`; index rows built by sx.live.index_value use `last`.
    Accept both so a sector level is never classified "unavailable" just
    because of its key name.
    """
    row = row or {}
    raw_ltp = row.get("ltp") if row.get("ltp") is not None else row.get("last")
    ltp, prev = Q.num(raw_ltp), Q.num(row.get("prev"))
    source = row.get("source") or ("yahoo" if row.get("live") else "nse")
    vk = "official_close" if session == "closed" else "last_trade"
    env = Q.make_quote(sym, ltp, prev, source=source, instrument_type=instrument_type,
                       value_kind=vk, source_time=row.get("source_time"),
                       fetch_time=row.get("fetch_time") or now, session=session)
    out = {"ltp": env["ltp"], "pct": env["pct"], "prev": env["prev_close"],
           "change": env["change"], "time": env["fetch_time"]}
    out.update(env)
    # If the provider printed a pct without a previous close we cannot recompute
    # it; keep the provider's printed pct rather than inventing a change.
    if out["pct"] is None and ltp is not None and Q.num(row.get("pct")) is not None:
        out["pct"] = Q.round_to(Q.num(row.get("pct")), 4)
    return out


def tick(syms):
    """Live prices for the symbols on screen (the page polls this every 3 seconds).

    Benchmark symbols (NIFTY/BANKNIFTY/SENSEX) resolve to the same quote envelope
    as /api/pulse and the terminal board, so no caller can get ltp:null or a
    different change for an index. Stock and sector rows carry source, time and
    freshness status as well.
    """
    session = M.market_status()
    now = Q.now_epoch()
    out = {}
    for s in syms:
        if s in F.INDEX_NAMES:
            q = F.index_quote(s, now=now)
            out[s] = {"ltp": q.get("ltp"), "pct": q.get("pct"),
                      "pct_display": q.get("pct_display"), "prev": q.get("prev_close"),
                      "change": q.get("change"), "status": q.get("status"),
                      "source": q.get("source"), "source_time": q.get("source_time"),
                      "fetch_time": q.get("fetch_time"), "age_sec": q.get("age_sec"),
                      "session": q.get("session"), "is_live": q.get("is_live"),
                      "freshness_basis": q.get("freshness_basis"),
                      "value_kind": q.get("value_kind")}
        else:
            out[s] = _sx_quote(s, L.price(s), session, now)
    ix = {}
    for s in U.SECTORS:
        row = L.index_value(s["index"]) or {}
        env = _sx_quote(s["name"], row, session, now, instrument_type="sector_calculated_quote")
        ix[s["name"]] = {"v": env.get("pct"), "last": row.get("last"),
                         "status": env.get("status"), "source": env.get("source"),
                         "source_time": env.get("source_time"),
                         "fetch_time": env.get("fetch_time"), "age_sec": env.get("age_sec"),
                         "is_live": env.get("is_live")}
    # Prefer the same NIFTY the dashboard shows (Upstox previous close). Yahoo's
    # chartPreviousClose can lag a session, which once made this pill disagree
    # with the terminal home by almost a full percentage point.
    with F.LOCK:
        home = dict((F.STATE.get("indices") or {}).get("NIFTY") or {})
    if home.get("ltp") is not None:
        nifty = {"v": r2(home.get("pct")), "last": home.get("ltp")}
    else:
        n = L.index_value("NIFTY 50")
        nifty = {"v": r2(n.get("pct")), "last": n.get("last")}
    statuses = [v.get("status") for v in out.values() if v.get("status")]
    statuses += [v.get("status") for v in ix.values() if v.get("status")]
    bad = [s for s in statuses if s in ("stale", "invalid", "unavailable", "unverified")]
    if bad:
        status = "stale"
    elif "delayed" in statuses:
        status = "delayed"
    elif statuses and all(s == "closed" for s in statuses):
        status = "closed"
    elif statuses:
        status = "fresh"
    else:
        status = "unavailable"
    return {"stocks": out, "sectors": ix, "nifty": nifty, "time": L.S["time"], "market": session,
            "status": status, "is_live": any(v.get("is_live") for v in out.values()),
            "served_at": Q.iso_utc(now)}


BACKTEST_FILE = ROOT / "data" / "backtest_choch.json"


def _compute_sweep_choch():
    intel = E1.scan()
    regime = intel.get("regime", "NEUTRAL")
    allrows = intel.get("bullish", []) + intel.get("bearish", [])
    base = intel.get("bullish", [])[:10] + intel.get("bearish", [])[:10]
    # A sweep needs a level to have been pierced today, so names that took out
    # PDH/PDL are far better candidates than the largest movers alone.
    breach = [r for r in allrows if r.get("liq") and float(r.get("ltp") or 0) > 0]
    breach.sort(key=lambda r: -abs(float(r.get("chg_pct") or 0)))
    pool, seen = [], set()
    for r in base + breach[:25]:
        sym = r.get("sym")
        if not sym or sym in seen:
            continue
        seen.add(sym)
        pool.append(r)
        if len(pool) >= 40:
            break
    setups, errors = SL.scan(pool)
    payload = {"regime": regime, "execution_mode": "MANUAL_ONLY",
               "evaluated": len(pool), "setups": setups, "errors": errors}
    with _SWEEP_LOCK:
        _SWEEP_CACHE.update(t=time.time(), v=payload, inflight=False)
    return payload


def _refresh_sweep_choch_bg():
    try:
        _compute_sweep_choch()
    except Exception:
        with _SWEEP_LOCK:
            _SWEEP_CACHE["inflight"] = False


def sweep_choch_payload(allow_stale=True):
    """The intraday strategy's current setups (shared by the JSON route and email alerts).

    Uses the same causal rules as lab.strategies.choch_sweep on real 5m OHLC, so
    the table and the email never claim a setup the backtest did not measure.
    When a cached snapshot already exists, serves it immediately (<1 ms) and
    refreshes asynchronously in the background so HTTP requests never stall.
    """
    now = time.time()
    with _SWEEP_LOCK:
        cached_val = _SWEEP_CACHE["v"]
        age = now - _SWEEP_CACHE["t"]
        if cached_val is not None and age < 20:
            return cached_val
        if allow_stale and cached_val is not None and age < 300:
            if not _SWEEP_CACHE.get("inflight"):
                _SWEEP_CACHE["inflight"] = True
                threading.Thread(target=_refresh_sweep_choch_bg, daemon=True).start()
            return cached_val
    return _compute_sweep_choch()


_SWEEP_CACHE = {"t": 0.0, "v": None, "inflight": False}
_SWEEP_LOCK = threading.Lock()


def entry_ready_email_body(payload):
    ready = [s for s in payload.get("setups", []) if s.get("state") == "ENTRY_READY"]
    now = M.now_ist().strftime("%d %b %Y %H:%M IST")
    lines = [
        "Bharat Market Lab - Liquidity Sweep + Displacement + CHoCH",
        f"Generated {now} | Regime: {payload.get('regime', 'NEUTRAL')} | Mode: MANUAL_ONLY",
        "",
    ]
    if not ready:
        lines.append("No ENTRY_READY setups at this moment.")
    else:
        lines.append(f"{len(ready)} ENTRY_READY setup(s):")
        for i, s in enumerate(ready, 1):
            lines.append(
                f"{i}. {s['sym']} {s['direction']} | score {s['quant_score']}/120 | "
                f"entry Rs {s['entry']} | SL Rs {s['sl']} | T2 Rs {s['t2']} | qty {s['qty']} | R:R {s['net_rr']}"
            )
    try:
        b = json.loads(BACKTEST_FILE.read_text())
        v = (b.get("variants") or {}).get("dashboard_filter") or {}
        lines += [
            "",
            "Backtest of these exact rules (5m, Nifty 100, "
            f"{b.get('period_from')} to {b.get('period_to')}): "
            f"{b.get('trades')} trades, {b.get('win_pct')}% win, "
            f"{b.get('avg_r')}R avg, PF {b.get('profit_factor')}, "
            f"max DD {b.get('max_dd_r')}R after costs.",
        ]
        if b.get("gross_avg_r") is not None:
            lines.append(
                f"Edge after costs: gross {b.get('gross_avg_r')}R/trade, "
                f"costs {b.get('avg_cost_r')}R/trade -> net {b.get('avg_r')}R/trade."
            )
        if v:
            lines.append(
                f"Backtest slice with |day move| >= 1%: {v.get('trades')} trades, "
                f"{v.get('win_pct')}% win, {v.get('avg_r')}R avg, {v.get('total_r')}R total."
            )
        q = (b.get("variants") or {}).get("movers_short") or {}
        if q:
            lines.append(
                f"  of which shorts: {q.get('trades')} trades, {q.get('win_pct')}% win, "
                f"{q.get('avg_r')}R avg, {q.get('total_r')}R total (small sample)."
            )
        lines.append(
            "Alert rule: sweep + displacement + CHoCH on the last CLOSED 5m bar, "
            "entry at current price, 0.8% stop, 2R target. VWAP and the score are not part of the backtest."
        )
        lines.append(
            "The backtest does NOT confirm a positive edge after costs. "
            "Manual execution only; not investment advice."
        )
    except Exception:
        pass
    return "\n".join(lines), [s["sym"] for s in ready]


ALERT_STATE_FILE = ROOT / "data" / "entry_ready_alerts.json"
ALERT_WATCH = {"last_check": None, "last_sent": None, "last_error": None, "sent_today": [], "enabled": True}


def _alert_day():
    return M.now_ist().date().isoformat()


def _load_alert_state():
    try:
        d = json.loads(ALERT_STATE_FILE.read_text())
        if d.get("date") == _alert_day():
            ALERT_WATCH["sent_today"] = list(d.get("sent", []))
    except Exception:
        pass


def _save_alert_state():
    try:
        ALERT_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        ALERT_STATE_FILE.write_text(json.dumps({"date": _alert_day(), "sent": ALERT_WATCH["sent_today"]}))
    except Exception:
        pass


def entry_ready_watcher(log=print, interval=120):
    """Email only NEW ENTRY_READY symbols while the market is open (deduped per day)."""
    _load_alert_state()
    while True:
        try:
            if ALERT_WATCH["enabled"] and M.market_status() == "open":
                payload = sweep_choch_payload()
                ready = [s for s in payload.get("setups", []) if s.get("state") == "ENTRY_READY"]
                fresh = [s for s in ready if s["sym"] not in ALERT_WATCH["sent_today"]]
                ALERT_WATCH["last_check"] = M.now_ist().strftime("%d %b %H:%M IST")
                if fresh:
                    body_text, syms = entry_ready_email_body(
                        {**payload, "setups": ready})
                    stamp = M.now_ist().strftime("%d %b %H:%M IST")
                    subj = f"Bharat Market Lab: {len(fresh)} new entry-ready CHoCH setup(s) - {stamp}"
                    res = AL.send(subj, body_text)
                    tg_res = AL.send_telegram(f"{subj}\n\n{body_text}") if AL.telegram_configured() else {"ok": False}
                    if res.get("ok") or tg_res.get("ok"):
                        via_parts = [v for ok, v in ((res.get("ok"), res.get("via")), (tg_res.get("ok"), "telegram")) if ok and v]
                        via_str = "+".join(via_parts) or "alert"
                        ALERT_WATCH["sent_today"].extend(s["sym"] for s in fresh)
                        ALERT_WATCH["sent_today"] = sorted(set(ALERT_WATCH["sent_today"]))
                        ALERT_WATCH["last_sent"] = f"{stamp} · {len(fresh)} setup(s) via {via_str}"
                        ALERT_WATCH["last_error"] = None
                        _save_alert_state()
                        log(f"entry-ready alert: {len(fresh)} new setup(s) via {via_str}")
                    else:
                        ALERT_WATCH["last_error"] = AL.redact(res.get("error") or tg_res.get("error") or "send failed")
                        log(f"entry-ready alert failed: {ALERT_WATCH['last_error']}")
        except Exception as e:
            ALERT_WATCH["last_error"] = str(e)[:200]
            log(f"entry-ready watcher: {e}")
        time.sleep(interval)


def api_get_not_found(path):
    """JSON body for an unknown GET /api route (never the HTML shell)."""
    return {"error": "not found", "path": path}


class Handler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(ROOT / "web"), **k)

    def log_message(self, *a):
        pass

    def guess_type(self, path):
        ctype = super().guess_type(path)
        if ctype == "text/html":
            return "text/html; charset=utf-8"
        return ctype

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        # Local app: never let a browser serve a stale page after an update.
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache, must-revalidate")
            # Temporary tunnels and local runs stay out of search engines;
            # indexing requires SEO_INDEXABLE=1 plus a real https PUBLIC_ORIGIN.
            robots = robots_header()
            if robots:
                self.send_header("X-Robots-Tag", robots)
            origin = public_origin()
            if origin:
                self.send_header("Link", f'<{origin}{self.path.split("?")[0]}>; rel="canonical"')
        super().end_headers()

    def send_json(self, obj, code=200, cookie=None, cache="no-store"):
        return send_json(self, obj, code=code, cookie=cookie, cache=cache)

    def _stream_pulse(self):
        """Real-time Server-Sent Events stream pushing /api/pulse frames on every tick."""
        self.close_connection = True
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            ver = F.state_version()
            frame = json.dumps(F.pulse(), default=str, separators=(",", ":"))
            self.wfile.write(f"retry: 1500\nevent: pulse\ndata: {frame}\n\n".encode())
            self.wfile.flush()
            deadline = time.monotonic() + 300.0
            while time.monotonic() < deadline:
                new_ver = F.wait_for_update(ver, timeout=15.0)
                if new_ver != ver:
                    ver = new_ver
                    frame = json.dumps(F.pulse(), default=str, separators=(",", ":"))
                    self.wfile.write(f"event: pulse\ndata: {frame}\n\n".encode())
                else:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_GET(self):
        self._req_t0 = time.perf_counter()
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            # Real-time Server-Sent Events stream for /api/pulse
            if u.path == "/api/stream/pulse":
                return self._stream_pulse()
            # Public API discovery & live feed alias
            if u.path in ("/api", "/api/", "/api/endpoints"):
                return self.send_json({
                    "service": "Bharat Market Lab API",
                    "execution_mode": "MANUAL_ONLY",
                    "endpoints": {
                        "health": "/api/health",
                        "ready": "/api/ready",
                        "feed": "/api/feed",
                        "pulse": "/api/pulse",
                        "stream_pulse": "/api/stream/pulse",
                        "live": "/api/sm/live",
                        "quote": "/api/sm/quote?sym=NIFTY",
                        "chart": "/api/sm/chart?sym=NIFTY&tf=5m",
                        "option_chain": "/api/optionchain?sym=NIFTY",
                        "scanner": "/api/scanner",
                        "fii_dii": "/api/fii-dii",
                        "global": "/api/global",
                        "horizon": "/api/horizon",
                        "symbols": "/api/symbols?fno=1",
                        "paper_portfolio": "/api/paper/portfolio",
                        "paper_index_setups": "/api/paper/index-setups",
                        "paper_analyze": "/api/paper/analyze?sym=NIFTY&opt_type=CE",
                        "paper_learning": "/api/paper/learning",
                        "paper_readiness": "/api/paper/readiness",
                    },
                }, cache="public, max-age=60")
            if u.path == "/api/feed":
                p_flag = q.get("paths", "0") == "1"
                b_flag = q.get("brief", "1") == "1"
                s_flag = q.get("smart", "0") == "1"
                return serve_hot(
                    self, ("sm_live", p_flag, b_flag, s_flag, F.state_version()), 1.5,
                    lambda: F.snapshot(paths=p_flag, brief=b_flag, smart=s_flag),
                    cache="no-store",
                )
            # Smart Money
            if u.path == "/api/sm/live":
                p_flag = q.get("paths", "1") == "1"
                b_flag = q.get("brief", "0") == "1"
                s_flag = q.get("smart", "0") == "1"
                return serve_hot(
                    self, ("sm_live", p_flag, b_flag, s_flag, F.state_version()), 1.5,
                    lambda: F.snapshot(paths=p_flag, brief=b_flag, smart=s_flag),
                    cache="no-store",
                )
            if u.path == "/api/pulse":
                return serve_hot(
                    self, ("pulse", F.state_version()), 1.0,
                    lambda: F.pulse(),
                    cache="no-store",
                )
            if u.path == "/api/sm/chart":
                return self.send_json(F.chart(q.get("sym", "NIFTY").upper(), q.get("tf", "5m")))
            if u.path == "/api/sm/quote":
                return self.send_json(F.quote(q.get("sym", "NIFTY").upper(), fast=(q.get("live") == "1")))
            # Global markets that move India
            if u.path == "/api/global":
                force = q.get("refresh") == "1"
                return serve_hot(
                    self, ("global",), 20.0,
                    lambda: GM.board_and_impact(force=force),
                    stale_max=300.0, force=force,
                )
            # Health of every feed
            if u.path == "/api/health":
                force = q.get("refresh") == "1"
                return serve_hot(
                    self, ("health",), 10.0,
                    lambda: HM.snapshot(force=force),
                    stale_max=180.0, force=force,
                )
            # Readiness probe for deployment monitors: 200 = serving fresh data,
            # 503 = degraded, with the honest reason in the body.
            if u.path == "/api/ready":
                p = F.pulse()
                age = p.get("age")
                ok = age is not None and (p.get("market") != "open" or age < 300)
                return self.send_json({"ok": bool(ok), "market": p.get("market"),
                                       "feed_age_s": age, "age_state": p.get("age_state"),
                                       "sectors": len(p.get("sectors") or [])},
                                      200 if ok else 503)
            # Research note under the stock chart
            if u.path == "/api/research":
                sym = q.get("sym", "").upper()
                if not sym or sym in {"NIFTY", "BANKNIFTY", "SENSEX", "FINNIFTY", "MIDCPNIFTY"}:
                    return self.send_json({"error": "indices have no company report"})
                return self.send_json(RS.report(sym, fresh=q.get("fresh") == "1"))
            # Strategy Lab
            if u.path == "/api/lab/swing":
                return self.send_json(SW.summary(refresh=q.get("refresh") == "1"))
            if u.path == "/api/lab/trades":
                sym = q.get("sym", "NIFTY").upper()
                if sym not in LV.B.INDICES:          # stocks: swing system only
                    return self.send_json(SW.trades_for(sym, q.get("strat") or None, q.get("exit") or None))
                if q.get("tf") == "1d":
                    return self.send_json({"trades": [], "note": "Index: the intraday system runs on the 5m chart."})
                return self.send_json(LV.chart_trades(sym, q.get("tf", "5m"), q.get("strat") or None,
                                                      q.get("trend") or None, q.get("exit") or None))
            if u.path == "/api/lab/summary":
                p = M.DATA / "lab_summary.json"
                try:
                    base = json.loads(p.read_text()) if p.exists() else {}
                except Exception:
                    base = {}
                return self.send_json({**base, "list": list(STRATEGIES)})
            if u.path == "/api/lab/journal":
                return self.send_json(LV.journal())
            # Sector Map
            if u.path == "/api/status":
                def _status_payload():
                    p = F.pulse()
                    age = p.get("age")
                    age_state = p.get("age_state", "unknown")
                    if age is None:
                        age_state = "unknown"
                    return {"ready": bool(L.S["indices"]) and bool(U.U["cls"]), "progress": U.U["progress"],
                            "time": L.S["time"], "snapshot_time": L.S["time"],
                            "age_seconds": age, "age_state": age_state,
                            "classified": len(U.U["cls"]), "history": len(U.U["hist"])}
                return serve_hot(self, ("status", F.state_version()), 1.0, _status_payload, cache="no-store")
            # Venue calendar / session clock. Reads the cached NSE holiday list only;
            # no provider call and no guessed holiday.
            if u.path == "/api/calendar":
                return self.send_json(CAL.payload(month=q.get("month")), cache="public, max-age=5")
            if u.path == "/api/oi/intraday":
                return self.send_json(OIT.series(q.get("sym", "NIFTY"), date=q.get("date") or None))
            if u.path == "/api/fii-dii":
                force = q.get("refresh") == "1"
                return serve_hot(
                    self, ("fii_dii",), 60.0,
                    lambda: FIIDII.payload(force=force),
                    stale_max=600.0, force=force,
                )
            if u.path == "/api/scanner":
                return self.send_json(SCAN.scan(
                    filter_name=q.get("filter", "all"),
                    sector=q.get("sector", ""),
                    query=q.get("q", ""),
                    limit=q.get("limit", 80),
                ))
            if u.path == "/api/macro-radar":
                force = q.get("refresh") == "1"
                return serve_hot(
                    self, ("macro_radar",), 30.0,
                    lambda: MACRO.payload(force=force),
                    stale_max=600.0, force=force,
                )
            # Supported local-watchlist symbols: index names + the F&O universe the
            # rest of the app can quote. A catalogue, not a poll.
            if u.path == "/api/symbols":
                fno_only = q.get("fno") in ("1", "true", "yes")
                fno_set = F.fno_symbols()
                indices = [("NIFTY", "Nifty 50"), ("BANKNIFTY", "Nifty Bank"),
                           ("FINNIFTY", "Nifty Financial Services"),
                           ("MIDCPNIFTY", "Nifty Midcap Select"),
                           ("SENSEX", "BSE Sensex")]
                rows = [{"symbol": s, "name": n, "kind": "index", "sector": None, "fno": True}
                        for s, n in indices]
                have = {r["symbol"] for r in rows}
                cls_map = U.U.get("cls") or {}
                eq_syms = sorted(fno_set) if fno_only else sorted(set(cls_map.keys()) | fno_set)
                for s in eq_syms:
                    if s in have:
                        continue
                    c = cls_map.get(s) or {}
                    rows.append({"symbol": s, "name": c.get("name") or s, "kind": "equity",
                                 "sector": c.get("sector"), "fno": s in fno_set})
                    have.add(s)
                return self.send_json({
                    "count": len(rows), "symbols": rows, "fno_only": fno_only,
                    "source": "server symbol catalogue (indices + NSE F&O universe)" if fno_only else "server symbol catalogue (indices + classified F&O universe)",
                    "as_of": Q.iso_utc(Q.now_epoch()),
                    "note": ("Symbols the app can quote locally. The catalogue is curated "
                             "server-side; clients cannot add arbitrary symbols."),
                }, cache="public, max-age=300")
            # Historical replay: local bar files only, complete sessions only.
            if u.path == "/api/replay/symbols":
                tf = q.get("tf", "5m")
                return self.send_json(RPL.symbols_payload(tf))
            if u.path == "/api/replay/sessions":
                return self.send_json(RPL.sessions_payload(q.get("sym", ""), q.get("tf", "5m")))
            if u.path == "/api/replay/bars":
                return self.send_json(RPL.bars_payload(q.get("sym", ""), q.get("tf", "5m"),
                                                       q.get("date", "")))
            # Read-only provider comparison from snapshots already in memory.
            # Opt-in sample: no poll loop, no provider calls.
            if u.path == "/api/providers/compare":
                return self.send_json(PCMP.sample())
            if u.path == "/api/horizon":
                rng = q.get("range", "today")
                return serve_hot(
                    self, ("horizon", rng), 3.0,
                    lambda: horizon(rng),
                    stale_max=120.0,
                )
            if u.path == "/api/sector":
                return self.send_json(sector_view(q.get("name", "Energy"), q.get("range", "today")))
            if u.path == "/api/stock":
                return self.send_json(stock_view(q.get("sym", "RELIANCE")))
            if u.path == "/api/search":
                return self.send_json(search(q.get("q", "")))
            if u.path == "/api/chart":
                return self.send_json(chart(q.get("sym", "RELIANCE").upper(), q.get("tf", "5m")))
            if u.path == "/api/tick":
                return self.send_json(tick([s for s in q.get("syms", "").split(",") if s][:150]))
            # Paper Trading & Autonomous Agent
            if u.path == "/api/paper/portfolio":
                return serve_hot(
                    self, ("paper_portfolio", _PAPER_VERSION, F.state_version()), 2.0,
                    lambda: P.get_portfolio(),
                    stale_max=30.0,
                )
            if u.path == "/api/paper/index-setups":
                cap_q = q.get("capital")
                cap_v = float(cap_q) if cap_q else None
                risk_v = float(q.get("risk", 1.0))
                lim_v = int(q.get("limit", 12))
                return self.send_json(P.get_index_setups(capital=cap_v, risk_pct=risk_v, limit=lim_v))
            if u.path == "/api/paper/analyze":
                und_q = q.get("sym") or q.get("underlying") or "NIFTY"
                ot_q = q.get("opt_type") or q.get("dir") or "CE"
                st_q = float(q["strike"]) if q.get("strike") else None
                side_q = q.get("side") or "BUY"
                cap_q = float(q["capital"]) if q.get("capital") else None
                fc_q = str(q.get("full_capital", "1")).lower() not in ("0", "false", "no")
                return self.send_json(P.analyze_option_trade(
                    underlying=und_q, opt_type=ot_q, strike=st_q, side=side_q,
                    capital=cap_q, full_capital=fc_q,
                ))
            if u.path == "/api/paper/learning":
                return self.send_json(E4.paper_learning_status())
            if u.path == "/api/paper/readiness":
                return self.send_json(P.pre_market_check())
            if u.path == "/api/dhan/status":
                return self.send_json(DF.status())
            if u.path == "/api/dhan/account":
                return self.send_json(DF.account(force=q.get("refresh") == "1"))
            if u.path == "/api/dhan/ticks":
                return self.send_json(DF.get_ticks())
            # Broker-API live trading (off unless BML_LIVE_TRADING=1/2 in .env)
            if u.path == "/api/brokers":
                return self.send_json(BR.status_all())
            if u.path == "/api/brokers/kite/login-url":
                try:
                    return self.send_json({"ok": True, "url": BR.KITE.login_url()})
                except BR.BrokerError as e:
                    return self.send_json({"ok": False, "error": str(e)}, 400)
            if u.path == "/api/brokers/kite/callback":
                try:
                    out = BR.KITE.exchange_token((q.get("request_token") or "").strip())
                    return self.send_json({**out, "message": "Kite connected. You can close this tab and refresh Control."})
                except BR.BrokerError as e:
                    return self.send_json({"ok": False, "error": str(e)}, 502)
            if u.path == "/api/brokers/upstox/login-url":
                try:
                    return self.send_json({"ok": True, "url": BR.UPSTOX.login_url()})
                except BR.BrokerError as e:
                    return self.send_json({"ok": False, "error": str(e)}, 400)
            if u.path == "/api/brokers/upstox/callback":
                try:
                    out = BR.UPSTOX.exchange_token((q.get("code") or "").strip())
                    return self.send_json({**out, "message": "Upstox connected. You can close this tab and refresh Control."})
                except BR.BrokerError as e:
                    return self.send_json({"ok": False, "error": str(e)}, 502)
            if u.path == "/api/optionchain":
                sym = (q.get("sym") or q.get("symbol") or q.get("index") or "NIFTY").upper()
                exp = q.get("expiry") or None
                force = q.get("refresh") == "1"
                return serve_hot(
                    self, ("optionchain", sym, exp or ""), 8.0,
                    lambda: OC.fetch(sym, expiry=exp),
                    stale_max=180.0, force=force,
                )
            if u.path == "/api/optionchain/expiries":
                return self.send_json(OC.expiries(q.get("sym") or q.get("symbol") or "NIFTY"))
            if u.path == "/api/options/signal":
                lot = q.get("lot")
                return self.send_json(OE.evaluate_option_trade(
                    q.get("sym", "NIFTY"),
                    q.get("dir", "CE").upper(),
                    lot_size=int(lot) if lot else None,
                    capital=float(q.get("capital", 500000)),
                    risk_pct=float(q.get("risk", 1.0)),
                ))
            if u.path == "/api/strategy/sweep-choch":
                return serve_hot(
                    self, ("sweep_choch",), 15.0,
                    lambda: sweep_choch_payload(),
                    stale_max=300.0,
                )
            if u.path == "/api/strategy/best":
                cap = float(q.get("capital", 100000))
                risk = float(q.get("risk", 1.0))
                try:
                    limit = int(q.get("limit", "5"))
                except (TypeError, ValueError):
                    limit = 5
                return self.send_json(BS.best_strategy(capital=cap, risk_pct=risk, limit=limit))
            if u.path == "/api/strategy/options-best":
                cap = float(q.get("capital", 1000000))
                risk = float(q.get("risk", 0.5))
                try:
                    limit = int(q.get("limit", "10"))
                except (TypeError, ValueError):
                    limit = 10
                return self.send_json(OS.scan_options(capital=cap, risk_pct=risk, limit=limit))
            if u.path == "/api/alerts/status":
                row, _ = current_user(self)
                return self.send_json(alert_status_payload(alert_access(self, row)))
            if u.path == "/api/alerts/telegram/status":
                row, _ = current_user(self)
                return self.send_json({
                    "configured": bool(AL.telegram_configured()),
                    "authorized": bool(alert_access(self, row)),
                })
            if u.path == "/api/backtest/sweep-choch":
                try:
                    data = json.loads(BACKTEST_FILE.read_text())
                    data.update(file_freshness(BACKTEST_FILE))
                    data["available"] = True
                    return self.send_json(data)
                except Exception:
                    return self.send_json({
                        "available": False,
                        "status": "pending",
                        "message": "Backtest available after the next full data build.",
                    })
            if u.path == "/api/engines/pipeline":
                intel = E1.scan()
                return self.send_json({
                    "stage_1_intelligence": {"regime": intel["regime"], "breadth": intel["breadth"],
                                             "time": intel.get("time"), "market": intel.get("market")},
                    "stage_2_quant": E2.rank(intel),
                    "stage_3_execution": E3.status(),
                    "stage_4_learning": E4.summary(),
                })
            if u.path == "/api/agent/scan":
                cap = float(q["capital"]) if q.get("capital") else P.available_capital(P._load())
                risk = float(q.get("risk", 1.0))
                fc = str(q.get("full_capital", "1")).lower() not in ("0", "false", "no")
                return self.send_json(P.run_agent_scan(capital=cap, risk_pct=risk, auto_execute=False, full_capital=fc))
            if u.path == "/api/agent/suggestions":
                cap = float(q.get("capital", 100000))
                risk = float(q.get("risk", 1.0))
                try:
                    limit = int(q.get("limit", "80"))
                except (TypeError, ValueError):
                    limit = 80
                return self.send_json(P.get_intraday_suggestions(capital=cap, risk_pct=risk, limit=(limit or None)))
            # Account / pricing
            if u.path == "/api/auth/config":
                return self.send_json({"google_client_id": AC.google_client_id(), "google_configured": AC.google_configured()})
            if u.path == "/api/auth/me":
                row, _ = current_user(self)
                return self.send_json({"user": AC.public_user(row) if row else None})
            if u.path == "/api/plans":
                return self.send_json({"plans": list(AC.PLANS.values()), "payment": PAY.public_config()})
            # Live News (pre-serialized RAM SWR cache -> <1 ms hits, 2-min background refresh)
            if u.path == "/api/news/market":
                return serve_hot(
                    self, ("news_market",), 30.0,
                    lambda: {"items": N.market()},
                    stale_max=900.0,
                )
            if u.path == "/api/news/sector":
                sec_name = q.get("name", "Market")
                return serve_hot(
                    self, ("news_sector", sec_name), 30.0,
                    lambda: {"items": N.sector(sec_name)},
                    stale_max=900.0,
                )
            if u.path == "/api/news/stock":
                sym = q.get("sym", "NIFTY").upper()
                comp = q.get("company", sym)
                return serve_hot(
                    self, ("news_stock", sym, comp), 30.0,
                    lambda: {"items": N.stock(sym, comp)},
                    stale_max=900.0,
                )
            if u.path == "/api/news/search":
                nq = q.get("q", "NSE India")
                nd = int(q.get("days", 7))
                nl = int(q.get("limit", 20))
                return serve_hot(
                    self, ("news_search", nq, nd, nl), 30.0,
                    lambda: {"items": N.search(nq, days=nd, limit=nl)},
                    stale_max=900.0,
                )
            if u.path == "/api/news/analysis":
                qq = (q.get("q") or "").strip()
                nl = int(q.get("limit", 30))
                return serve_hot(
                    self, ("news_analysis", qq, nl), 30.0,
                    lambda: NS.analyse(N.search(qq, days=7, limit=nl) if qq else N.market()),
                    stale_max=900.0,
                )
            if u.path == "/api/alerts/confirm":
                token = (q.get("token") or "").strip()
                if not token:
                    return self.send_json({"ok": False, "error": "Missing token."}, 400)
                data = _load_signups()
                for s in data["signups"]:
                    if s.get("token") == token and not s.get("confirmed"):
                        s["confirmed"] = True
                        s["confirmed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                        _save_signups(data)
                        return self.send_json({"ok": True, "message": "Confirmed. You will receive the 15:45 IST digest."})
                return self.send_json({"ok": False, "error": "Invalid or already-used confirmation token."}, 400)
            if u.path == "/api/alerts/unsubscribe":
                token = (q.get("token") or "").strip()
                if not token:
                    return self.send_json({"ok": False, "error": "Missing token."}, 400)
                data = _load_signups()
                for s in data["signups"]:
                    if s.get("unsub_token") == token:
                        data["signups"] = [x for x in data["signups"] if x.get("unsub_token") != token]
                        _save_signups(data)
                        return self.send_json({"ok": True, "message": "Unsubscribed. You will not receive further emails."})
                return self.send_json({"ok": False, "error": "Invalid unsubscribe token."}, 400)
        except Exception as e:
            import traceback
            traceback.print_exc()
            return self.send_json({"error": "Internal server error"}, 500)
        if u.path.startswith("/api"):
            # Unknown GET API route: always JSON, never the static/HTML
            # fallback (a JSON client must never receive the site shell).
            return self.send_json(api_get_not_found(u.path), 404)
        if u.path in ("/landing", "/landing.html"):
            dest = "/" + (f"?{u.query}" if u.query else "")
            self.send_response(301)
            self.send_header("Location", dest)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if u.path in ("/favicon.ico", "/favicon.svg"):
            # brand mark for pages without an inline icon (avoids a 404 per page)
            self.path = "/favicon.svg"
        elif u.path in ("/", ""):
            # the website's canonical front door; the terminal lives at /terminal
            self.path = "/index.html"
        else:
            # Support extensionless pretty URLs (e.g. /terminal -> /terminal.html)
            clean = u.path.rstrip("/")
            if clean and "." not in Path(clean).name:
                cand = (ROOT / "web" / (clean.lstrip("/") + ".html")).resolve()
                if cand.is_file() and cand.is_relative_to((ROOT / "web").resolve()):
                    self.path = clean + ".html" + (f"?{u.query}" if u.query else "")
        # Return branded 404.html with HTTP 404 for unknown non-API paths (never soft-404)
        target_path = Path(self.translate_path(self.path))
        if not target_path.exists():
            nf = ROOT / "web" / "404.html"
            if nf.is_file():
                body = nf.read_bytes()
                self.send_response(404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
        return super().do_GET()

    def do_POST(self):
        self._req_t0 = time.perf_counter()
        u = urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        body = {}
        if length > 0:
            try:
                body = json.loads(self.rfile.read(length).decode())
            except Exception:
                body = {}
        try:
            # auth
            if u.path == "/api/auth/google":
                if not _same_origin(self):
                    return self.send_json({"ok": False, "error": "Bad origin"}, 403)
                try:
                    profile = AC.verify_google_credential(body.get("credential"))
                    con = AC.db()
                    user = AC.upsert_google_user(con, profile, ip=self.client_address[0])
                    token, _ = AC.create_session(con, user["id"], ip=self.client_address[0])
                    return self.send_json({"ok": True, "user": AC.public_user(user)}, cookie=session_cookie(token))
                except Exception as e:
                    return self.send_json({"ok": False, "error": str(e)}, 400)
            if u.path == "/api/auth/logout":
                if not _same_origin(self):
                    return self.send_json({"ok": False, "error": "Bad origin"}, 403)
                row, token = current_user(self)
                if token:
                    AC.delete_session(AC.db(), token)
                return self.send_json({"ok": True}, cookie=session_cookie("", clear=True))

            # payments (Razorpay)
            if u.path == "/api/payments/create-order":
                if not _same_origin(self):
                    return self.send_json({"ok": False, "error": "Bad origin"}, 403)
                row, _ = current_user(self)
                if not row:
                    return self.send_json({"ok": False, "error": "Sign in to purchase a plan."}, 401)
                plan = AC.PLANS.get(body.get("plan"))
                if not plan or plan["price_inr"] <= 0:
                    return self.send_json({"ok": False, "error": "Unknown plan."}, 400)
                if not PAY.configured():
                    return self.send_json({"ok": False, "error": "Payments are not configured on this server yet.", "configured": False}, 503)
                cached = _ORDER_DEDUPE.get(row["id"], plan["id"])
                if cached:
                    return self.send_json({**cached, "idempotent_replay": True})
                try:
                    order = PAY.create_order(amount_paise=plan["amount_paise"], currency="INR",
                                             receipt=f"bml_{row['id'][:8]}_{int(time.time())}",
                                             notes={"plan": plan["id"], "user_id": row["id"], "email": row["email"]})
                    AC.record_payment(AC.db(), user_id=row["id"], plan=plan["id"], amount_inr=plan["price_inr"],
                                      currency="INR", status="created", provider="razorpay",
                                      order_id=order.get("id", ""), note="order created")
                    payload = {"ok": True, "order": order, "key_id": PAY.KEY_ID(), "plan": plan,
                               "user": {"name": row["name"], "email": row["email"]}}
                    _ORDER_DEDUPE.put(row["id"], plan["id"], payload)
                    return self.send_json(payload)
                except Exception as e:
                    return self.send_json({"ok": False, "error": str(e)}, 400)
            if u.path == "/api/payments/verify":
                if not _same_origin(self):
                    return self.send_json({"ok": False, "error": "Bad origin"}, 403)
                row, _ = current_user(self)
                if not row:
                    return self.send_json({"ok": False, "error": "Sign in required."}, 401)
                order_id = (body.get("razorpay_order_id") or "").strip()
                payment_id = (body.get("razorpay_payment_id") or "").strip()
                signature = (body.get("razorpay_signature") or "").strip()
                plan = AC.PLANS.get(body.get("plan"))
                if not (order_id and payment_id and signature and plan):
                    return self.send_json({"ok": False, "error": "Missing payment details."}, 400)
                ok = False
                try:
                    ok = PAY.verify_payment_signature(order_id=order_id, payment_id=payment_id, signature=signature)
                except Exception as e:
                    return self.send_json({"ok": False, "error": str(e)}, 400)
                if not ok:
                    AC.update_payment(AC.db(), order_id, status="failed", payment_id=payment_id, signature=signature, note="signature mismatch")
                    return self.send_json({"ok": False, "error": "Payment signature verification failed."}, 400)
                # activate plan
                months = 12 if plan["id"] == "pro_year" else 1
                now = datetime.now(timezone.utc)
                month = now.month - 1 + months
                year = now.year + month // 12
                month = month % 12 + 1
                day = min(now.day, calendar.monthrange(year, month)[1])
                until = now.replace(year=year, month=month, day=day).isoformat(timespec="seconds")
                AC.set_plan(AC.db(), row["id"], plan["id"], until=until)
                AC.update_payment(AC.db(), order_id, status="paid", payment_id=payment_id, signature=signature, note="verified")
                fresh = AC.get_user(AC.db(), row["id"])
                return self.send_json({"ok": True, "user": AC.public_user(fresh), "plan_until": until})

            if u.path == "/api/contact":
                send = (lambda s, m: AL.send(s, m)) if AL.configured() else None
                return self.send_json(CONTACT.submit(body, ip=self.client_address[0], send=send))
            if u.path in ("/api/paper/order", "/api/paper/strategy-order", "/api/paper/close", "/api/paper/close-group", "/api/paper/modify", "/api/paper/rebase", "/api/paper/reset", "/api/paper/daily-trade", "/api/agent/execute"):
                if not _same_origin(self):
                    return self.send_json({"ok": False, "error": "Bad origin"}, 403)
                if os.environ.get("BML_REQUIRE_PAPER_AUTH", "0") == "1":
                    row, _ = current_user(self)
                    if not alert_access(self, row):
                        return self.send_json({"ok": False, "error": "Authentication required for paper mutations."}, 401)
                bump_paper_version()
                if u.path == "/api/paper/order":
                    return self.send_json(P.place_order(
                        body.get("sym", ""), body.get("side", "BUY"), body.get("qty", 1),
                        body.get("entry"), body.get("sl"), body.get("target"), body.get("reason", "Manual"),
                        instrument=body.get("instrument", "option"), underlying=body.get("underlying"),
                        opt_type=body.get("opt_type"), strike=body.get("strike"),
                        lot_size=body.get("lot_size"), cost_per_lot=body.get("cost_per_lot", 0.0),
                        strategy_group=body.get("strategy_group"), strategy_name=body.get("strategy_name"),
                    ))
                if u.path == "/api/paper/strategy-order":
                    return self.send_json(P.place_strategy_order(
                        body.get("underlying", ""),
                        body.get("strategy_name", "INDEX_SPREAD"),
                        body.get("legs", []),
                        reason=body.get("reason"),
                    ))
                if u.path == "/api/paper/close":
                    return self.send_json(P.close_position(body.get("id", ""), body.get("exit_price")))
                if u.path == "/api/paper/close-group":
                    return self.send_json(P.close_strategy_group(body.get("strategy_group", "")))
                if u.path == "/api/paper/modify":
                    return self.send_json(P.update_position_risk(body.get("id", ""), body.get("sl"), body.get("target")))
                if u.path == "/api/paper/rebase":
                    return self.send_json(P.rebase_capital(body.get("capital", P.DEFAULT_CAPITAL)))
                if u.path == "/api/paper/reset":
                    return self.send_json(P.reset_portfolio())
                if u.path == "/api/paper/daily-trade":
                    return self.send_json(P.ensure_daily_trade(force=bool(body.get("force", True))))
                if u.path == "/api/agent/execute":
                    cap = float(body["capital"]) if body.get("capital") is not None else P.available_capital(P._load())
                    risk = float(body.get("risk", 1.0))
                    fc = bool(body.get("full_capital", True))
                    return self.send_json(P.run_agent_scan(capital=cap, risk_pct=risk, auto_execute=True, full_capital=fc))
            if u.path == "/api/alerts/email":
                if not _same_origin(self):
                    return self.send_json({"ok": False, "error": "Bad origin"}, 403)
                row, _ = current_user(self)
                if not alert_access(self, row):
                    return self.send_json({"ok": False, "error": "Admin access required to send alerts."}, 403)
                sym = str(body.get("sym", ""))[:20]
                subj = str(body.get("subject") or f"5m RSI 90+ Alert: {sym}")[:160]
                msg = str(body.get("body", ""))[:4000]
                return self.send_json(alert_send_result(AL.send(subj, msg)))
            if u.path == "/api/alerts/toggle":
                if not _same_origin(self):
                    return self.send_json({"ok": False, "error": "Bad origin"}, 403)
                row, _ = current_user(self)
                if not alert_access(self, row):
                    return self.send_json({"ok": False, "error": "Admin access required to change alerts."}, 403)
                ALERT_WATCH["enabled"] = bool(body.get("enabled", not ALERT_WATCH["enabled"]))
                return self.send_json({"ok": True, "enabled": ALERT_WATCH["enabled"]})
            if u.path == "/api/alerts/telegram/test":
                if not _same_origin(self):
                    return self.send_json({"ok": False, "error": "Bad origin"}, 403)
                row, _ = current_user(self)
                if not alert_access(self, row):
                    return self.send_json({"ok": False, "error": "Admin access required to send Telegram alerts."}, 403)
                msg = str(body.get("text") or f"Bharat Market Lab test alert · {M.now_ist().strftime('%d %b %Y %H:%M IST')}")[:3000]
                return self.send_json(alert_send_result(AL.send_telegram(msg)))
            if u.path == "/api/alerts/entry-ready":
                if not _same_origin(self):
                    return self.send_json({"ok": False, "error": "Bad origin"}, 403)
                row, _ = current_user(self)
                if not alert_access(self, row):
                    return self.send_json({"ok": False, "error": "Admin access required to send alerts."}, 403)
                payload = sweep_choch_payload()
                body_text, syms = entry_ready_email_body(payload)
                if body.get("dry_run"):
                    return self.send_json({"ok": True, "dry_run": True, "count": len(syms),
                                           "symbols": syms, "body": body_text})
                stamp = M.now_ist().strftime("%d %b %H:%M IST")
                subj = f"Bharat Market Lab: {len(syms)} entry-ready CHoCH setup(s) - {stamp}"
                raw = AL.send(subj, body_text)
                res = alert_send_result(raw)
                res.update({"count": len(syms), "symbols": syms})
                if raw.get("ok") and syms:
                    ALERT_WATCH["sent_today"] = sorted(set(ALERT_WATCH["sent_today"]) | set(syms))
                    ALERT_WATCH["last_sent"] = f"{stamp} · {len(syms)} setup(s) via {raw.get('via')}"
                    _save_alert_state()
                return self.send_json(res)
            if u.path == "/api/alerts/signup":
                if not _same_origin(self):
                    return self.send_json({"ok": False, "error": "Bad origin"}, 403)
                # Honeypot: if filled, silently reject (bot)
                if body.get("website") or body.get("confirm"):
                    return self.send_json({"ok": True, "message": "Received."})
                email = str(body.get("email", "")).strip().lower()
                source = str(body.get("source", ""))[:80] or "unknown"
                ip = _client_ip(self)
                if not _valid_email(email):
                    return self.send_json({"ok": False, "error": "Please enter a valid email address."}, 400)
                ok, msg = _rate_ok(ip, email)
                if not ok:
                    return self.send_json({"ok": False, "error": msg}, 429)
                existing = _find_signup(email)
                if existing and existing.get("confirmed"):
                    return self.send_json({"ok": True, "message": "Already subscribed."})
                token = _make_token()
                data = _load_signups()
                # remove any unconfirmed entry for this email, then add fresh
                data["signups"] = [s for s in data["signups"] if s.get("email", "").lower() != email]
                data["signups"].append({
                    "email": email,
                    "source": source,
                    "ip": ip,
                    "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "confirmed": False,
                    "token": token,
                    "unsub_token": _make_token(),
                })
                _save_signups(data)
                _record_rate(ip, email)
                # send double opt-in confirmation (best effort; never fail the signup)
                origin = public_origin() or "https://bharat-market-lab.pages.dev"
                confirm_url = f"{origin}/api/alerts/confirm?token={token}"
                body_text = (
                    "Confirm your Bharat Market Lab digest\n\n"
                    "You asked for one email at 15:45 IST with breadth, top and bottom 3 sectors, "
                    "PCR and global risk score. No advice, no calls.\n\n"
                    f"Confirm: {confirm_url}\n\n"
                    "If you did not sign up, ignore this email — you will not be added.\n"
                )
                try:
                    AL.send("Confirm your Bharat Market Lab digest", body_text, to=email)
                except Exception:
                    pass
                return self.send_json({"ok": True, "message": "Confirmation email sent. Check your inbox."})
            if u.path == "/api/brokers/order":
                if not _same_origin(self):
                    return self.send_json({"ok": False, "error": "Bad origin"}, 403)
                order = {k: v for k, v in body.items() if k not in ("broker", "confirm")}
                try:
                    return self.send_json(BR.place(body.get("broker"), order,
                                                     confirm=body.get("confirm", "")))
                except BR.LiveDisabled as e:
                    return self.send_json({"ok": False, "error": str(e)}, 403)
                except BR.ConfirmRequired as e:
                    return self.send_json({"ok": False, "error": str(e)}, 400)
                except ValueError as e:
                    return self.send_json({"ok": False, "error": str(e)}, 400)
                except BR.BrokerError as e:
                    return self.send_json({"ok": False, "error": str(e)}, 502)
            if u.path == "/api/brokers/kite/token":
                if not _same_origin(self):
                    return self.send_json({"ok": False, "error": "Bad origin"}, 403)
                try:
                    return self.send_json(BR.KITE.exchange_token(str(body.get("request_token", "")).strip()))
                except BR.BrokerError as e:
                    return self.send_json({"ok": False, "error": str(e)}, 502)
            if u.path == "/api/brokers/upstox/token":
                if not _same_origin(self):
                    return self.send_json({"ok": False, "error": "Bad origin"}, 403)
                try:
                    return self.send_json(BR.UPSTOX.exchange_token(str(body.get("code", "")).strip()))
                except BR.BrokerError as e:
                    return self.send_json({"ok": False, "error": str(e)}, 502)
            if u.path == "/api/brokers/angel/login":
                if not _same_origin(self):
                    return self.send_json({"ok": False, "error": "Bad origin"}, 403)
                try:
                    return self.send_json(BR.ANGEL.login())
                except BR.BrokerError as e:
                    return self.send_json({"ok": False, "error": str(e)}, 502)
            return self.send_json({"error": "Not found"}, 404)
        except Exception as e:
            import traceback
            traceback.print_exc()
            return self.send_json({"error": "Internal server error"}, 500)


def boot():
    log = lambda m: print(m, flush=True)
    U.U["list"] = U.nifty500()
    if U.CLS.exists():
        U.U["cls"] = json.loads(U.CLS.read_text())
    threading.Thread(target=L.run, kwargs={"log": log}, daemon=True).start()
    threading.Thread(target=F.run, kwargs={"log": log}, daemon=True).start()
    threading.Thread(target=F.fast_lane, kwargs={"log": log}, daemon=True).start()
    threading.Thread(target=LV.run, kwargs={"log": log}, daemon=True).start()
    threading.Thread(target=SW.run, kwargs={"log": log}, daemon=True).start()
    threading.Thread(target=entry_ready_watcher, kwargs={"log": log}, daemon=True).start()
    threading.Thread(target=OIT.run, kwargs={"log": log}, daemon=True).start()
    threading.Thread(target=P.daily_trade_watcher, kwargs={"log": log}, daemon=True).start()


    def slow():
        while True:
            try:
                U.build_classification(log)
                U.build_history(log)
            except Exception as e:
                log(f"universe: {e}")
            time.sleep(3600)
    threading.Thread(target=slow, daemon=True).start()

    def warm():
        while True:
            try:
                N.warm([s["name"] for s in U.SECTORS])
                mk = N.market()
                _C["mk"] = (time.time(), mk)
                prewarm_hot(("news_market",), lambda: {"items": mk})
                prewarm_hot(("news_analysis", "", 30), lambda: NS.analyse(mk))
            except Exception as e:
                log(f"news: {e}")
            time.sleep(120 if M.is_open() else 180)
    threading.Thread(target=warm, daemon=True).start()

    def prewarm_hot_endpoints():
        """Keep heavy and hot read-only API responses pre-serialized in RAM."""
        time.sleep(2.0)
        while True:
            tasks = (
                (("pulse", F.state_version()), lambda: F.pulse()),
                (("sm_live", False, True, False, F.state_version()), lambda: F.snapshot(paths=False, brief=True, smart=False)),
                (("global",), lambda: GM.board_and_impact(force=False)),
                (("health",), lambda: HM.snapshot(force=False)),
                (("macro_radar",), lambda: MACRO.payload(force=False)),
                (("optionchain", "NIFTY", ""), lambda: OC.fetch("NIFTY", expiry=None)),
                (("fii_dii",), lambda: FIIDII.payload(force=False)),
                (("sweep_choch",), lambda: sweep_choch_payload(allow_stale=False)),
                (("paper_portfolio", _PAPER_VERSION, F.state_version()), lambda: P.get_portfolio()),
                (("news_market",), lambda: {"items": N.market()}),
                (("news_analysis", "", 30), lambda: NS.analyse(N.market())),
            )
            for key, fn in tasks:
                try:
                    prewarm_hot(key, fn)
                except Exception as e:
                    log(f"prewarm {key[0]}: {e}")
            time.sleep(12 if M.is_open() else 45)
    threading.Thread(target=prewarm_hot_endpoints, daemon=True, name="hot-prewarm").start()


class FastHTTPServer(ThreadingHTTPServer):
    """Low-latency HTTP/1.1 server: TCP_NODELAY, large backlog, daemon threads."""
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 128

    def process_request(self, request, client_address):
        try:
            request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        return super().process_request(request, client_address)


if __name__ == "__main__":
    boot()
    HOST = os.environ.get("HOST", "127.0.0.1")
    print(f"Market LAB: http://{HOST}:{PORT}", flush=True)
    FastHTTPServer((HOST, PORT), Handler).serve_forever()
