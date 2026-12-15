"""Small per-provider circuit breakers with bounded retry/backoff.

Why: when a provider rate-limits or dies, every poll loop that keeps hitting it
makes the outage worse and slows the whole server. A breaker records failures
per provider, opens for a cooldown, then allows one half-open probe. It is
deliberately simple, in-memory and injectable-clock so tests are deterministic.

Contract
--------
* ``allow(provider)`` -> True if a request may be attempted now. When the
  breaker is open it returns False; callers should raise ``BreakerOpen`` or
  degrade honestly rather than hammer the provider.
* ``record(provider, ok, *, retry_after=None, now=None)`` updates state.
* ``snapshot(now=None)`` returns a JSON-safe view for /api/health.

Provider names are the upstream service ("yahoo", "upstox", "nse", "dhan",
"news", "tickertape", "screener", "wikipedia", ...). Breaker state is separate
from *data freshness*: a provider can be reachable (breaker closed) while the
data it last served is stale.
"""
from __future__ import annotations

import os
import threading
import time

FAIL_THRESHOLD = max(1, int(os.environ.get("BML_BREAKER_FAILS", "3") or 3))
COOLDOWN_SEC = max(5, int(os.environ.get("BML_BREAKER_COOLDOWN_SEC", "60") or 60))
RATE_LIMIT_COOLDOWN_SEC = max(COOLDOWN_SEC, int(os.environ.get("BML_BREAKER_RATELIMIT_SEC", "120") or 120))
MAX_COOLDOWN_SEC = max(RATE_LIMIT_COOLDOWN_SEC, int(os.environ.get("BML_BREAKER_MAX_COOLDOWN_SEC", "600") or 600))

_lock = threading.Lock()
_state: dict = {}


class BreakerOpen(RuntimeError):
    """Raised by callers when a provider is in cooldown and not probed."""

    def __init__(self, provider: str, retry_after: float):
        self.provider = provider
        self.retry_after = max(0.0, float(retry_after))
        super().__init__(f"{provider} temporarily backed off for {int(self.retry_after)}s")


def provider_for(url: str | None) -> str:
    """Map a request URL to a provider key for breaker accounting."""
    u = (url or "").lower()
    if "finance.yahoo.com" in u or "yahooapis.com" in u:
        return "yahoo"
    if "upstox.com" in u:
        return "upstox"
    if "nseindia.com" in u or "nsearchives.nseindia.com" in u:
        return "nse"
    if "dhan.co" in u or "dhanhq" in u:
        return "dhan"
    if "news.google.com" in u:
        return "news"
    if "tickertape.in" in u:
        return "tickertape"
    if "screener.in" in u:
        return "screener"
    if "wikipedia.org" in u:
        return "wikipedia"
    if "google.com" in u:
        return "google"
    return "other"


def _blank(now: float) -> dict:
    return {
        "failures": 0,
        "opened_at": None,
        "open_until": None,
        "half_open": False,
        "last_error": None,
        "last_failure_at": None,
        "last_success_at": None,
        "cooldown": COOLDOWN_SEC,
        "total_failures": 0,
        "total_successes": 0,
    }


def allow(provider: str, now: float | None = None) -> bool:
    """True when a request to `provider` may be attempted now.

    Half-open semantics: once the cooldown expires exactly one probe is allowed;
    its result closes or re-opens the breaker.
    """
    now = time.time() if now is None else float(now)
    with _lock:
        st = _state.get(provider)
        if not st or st["open_until"] is None:
            return True
        if now >= st["open_until"]:
            if st["half_open"]:
                return False           # a probe is already in flight
            st["half_open"] = True
            return True
        return False


def retry_after(provider: str, now: float | None = None) -> float:
    now = time.time() if now is None else float(now)
    with _lock:
        st = _state.get(provider)
        if not st or st["open_until"] is None:
            return 0.0
        return max(0.0, st["open_until"] - now)


def is_open(provider: str, now: float | None = None) -> bool:
    return retry_after(provider, now) > 0


def record(provider: str, ok: bool, *, retry_after_sec: float | None = None,
           error: str | None = None, now: float | None = None) -> dict:
    """Record one attempt result and update breaker state."""
    now = time.time() if now is None else float(now)
    with _lock:
        st = _state.setdefault(provider, _blank(now))
        if ok:
            st.update(failures=0, opened_at=None, open_until=None, half_open=False,
                      last_success_at=now, cooldown=COOLDOWN_SEC,
                      total_successes=st["total_successes"] + 1)
            st["last_error"] = None
            return dict(st)
        st["failures"] += 1
        st["total_failures"] += 1
        st["last_failure_at"] = now
        st["last_error"] = (error or "error")[:160]
        rate_limited = bool(retry_after_sec)
        threshold = 1 if rate_limited else FAIL_THRESHOLD
        if rate_limited or st["half_open"] or st["failures"] >= threshold:
            base = st["cooldown"] if not rate_limited else RATE_LIMIT_COOLDOWN_SEC
            # Exponential backoff capped, based on recent failure streak.
            extra = min(MAX_COOLDOWN_SEC, base * (2 ** max(0, st["failures"] - 1)))
            cool = min(MAX_COOLDOWN_SEC, max(base, extra))
            if retry_after_sec:
                cool = min(MAX_COOLDOWN_SEC, max(cool, float(retry_after_sec)))
            st.update(opened_at=now, open_until=now + cool, half_open=False,
                      cooldown=cool)
        return dict(st)


def snapshot(now: float | None = None) -> list:
    """JSON-safe view of every provider the breaker has seen."""
    now = time.time() if now is None else float(now)
    with _lock:
        out = []
        for name, st in sorted(_state.items()):
            open_now = st["open_until"] is not None and now < st["open_until"]
            if st["half_open"] and st["open_until"] is not None and now >= st["open_until"]:
                state = "half_open"
            elif open_now:
                state = "open"
            else:
                state = "closed"
            out.append({
                "provider": name,
                "state": state,
                "failures": st["failures"],
                "total_failures": st["total_failures"],
                "total_successes": st["total_successes"],
                "open_until": st["open_until"],
                "retry_after_sec": round(max(0.0, (st["open_until"] or 0) - now), 1) if open_now else 0.0,
                "cooldown_sec": st["cooldown"],
                "last_success_at": st["last_success_at"],
                "last_failure_at": st["last_failure_at"],
                "last_error": st["last_error"],
            })
        return out


def reset(provider: str | None = None) -> None:
    """Testing/maintenance hook: clear one provider or all breaker state."""
    with _lock:
        if provider is None:
            _state.clear()
        else:
            _state.pop(provider, None)
