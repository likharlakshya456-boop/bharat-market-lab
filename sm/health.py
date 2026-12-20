"""Health of every data source the terminal actually depends on.

Each probe is one cheap request (or a local file stat) with a hard timeout, run in
parallel, so the panel reports what is *really* working instead of a green light that
lies. A dead source is reported as down with the reason and the pages it breaks.

Results are cached for 60 s; ``?refresh=1`` bypasses the cache.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

from . import breakers as B
from . import dhan_feed as DF
from . import market as M
from . import option_chain as OC
from . import quote_contract as Q

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

TTL = 60.0
DEADLINE = 14.0                 # hard ceiling for the whole snapshot
SLOW_MS = 3000.0                # a source this slow is amber, not green

_cache: dict = {"at": 0.0, "payload": None}
_probe_meta: dict = {}          # last probe observations (data timestamps, not health)


class Off(Exception):
    """Configured but intentionally unavailable (e.g. Dhan token valid, Data API off)."""


# --------------------------------------------------------------------------- probes
def _yahoo() -> str:
    r = M.get_json("https://query1.finance.yahoo.com/v8/finance/chart/"
                   "%5ENSEI?interval=1d&range=5d", 8)
    q = r["chart"]["result"][0]["indicators"]["quote"][0]
    closes = [x for x in q["close"] if x is not None]
    if not closes:
        raise RuntimeError("empty chart")
    return f"Nifty {closes[-1]:,.2f} · {len(closes)} bars"


def _chain() -> str:
    d = OC.fetch("NIFTY")
    if d.get("error"):
        raise RuntimeError(d["error"])
    _probe_meta["optionchain"] = {
        "snapshot_time": d.get("snapshot_time_utc"),
        "snapshot_age_sec": d.get("snapshot_age_sec"),
        "snapshot_status": d.get("snapshot_status"),
        "spot_status": d.get("spot_status"),
        "source": d.get("source"),
        "expiry": d.get("expiry"),
    }
    pcr = d.get("pcr")
    return (f"spot {d['spot']:,.1f} · PCR {pcr if pcr is not None else '—'}"
            f" · {len(d['chain'])} of {d.get('strike_rows_total', len(d['chain']))} strikes"
            f" · exp {d.get('expiry')} · snapshot {d.get('snapshot_status') or 'unknown'}")


def _news() -> str:
    raw = M.get("https://news.google.com/rss/search?q=nifty+india"
                "&hl=en-IN&gl=IN&ceid=IN:en", 8)
    return f"{raw.count(b'<item>')} headlines"


def _tickertape() -> str:
    M.get_json("https://api.tickertape.in/search?text=reliance", 8)
    return "reachable"


def _screener() -> str:
    raw = M.get("https://www.screener.in/company/RELIANCE/consolidated/", 8)
    return f"reachable · {len(raw) // 1024} KB"


def _dhan() -> str:
    st = DF.status()
    if st.get("backoff"):
        raise B.BreakerOpen("dhan", st.get("retry_after_sec") or B.retry_after("dhan"))
    if st.get("error"):
        raise RuntimeError(st["error"][:120])
    if not st.get("live_data"):
        raise Off("token valid · Data API inactive (806)")
    return f"live · {st.get('tick_count', 0)} ticks"


# --------------------------------------------------------------------------- catalogue
SOURCES = [
    {"key": "yahoo", "label": "Yahoo Finance", "group": "Market data",
     "probe": _yahoo, "critical": True,
     "affects": "Smart Money · Global · Sector Map · every chart",
     "note": "Indices, 5m bars, global board"},

    {"key": "optionchain", "label": "Option chain (NSE · Upstox fallback)", "group": "Market data",
     "probe": _chain, "critical": True,
     "affects": "Option Lab · Options Signal · Sensex/Nifty chain",
     "note": "NSE official option-chain-v3 primary; Upstox public JSON for BSE and fallback"},

    {"key": "dhan", "label": "Dhan Data API", "group": "Broker",
     "probe": _dhan, "critical": False,
     "affects": "Live ticks (manual execution is unaffected)",
     "note": "Quotes + WebSocket need the paid Data API plan"},

    {"key": "news", "label": "Google News RSS", "group": "News",
     "probe": _news, "critical": False,
     "affects": "Headlines on Sector Map and stock pages",
     "note": "Sector and stock news strips"},

    {"key": "tickertape", "label": "Tickertape", "group": "Research",
     "probe": _tickertape, "critical": False,
     "affects": "Search and research lookups",
     "note": "Symbol search / company data"},

    {"key": "screener", "label": "Screener.in", "group": "Research",
     "probe": _screener, "critical": False,
     "affects": "Fundamentals and research",
     "note": "Financials used by the research page"},
]


# --------------------------------------------------------------------------- helpers
def _classify(ms: float) -> str:
    return "ok" if ms < SLOW_MS else "slow"


def _file_status(age: float | None, limit: float) -> str:
    if age is None:
        return "down"
    if age <= limit:
        return "ok"
    if age <= 2 * limit:
        return "slow"
    return "down"


def _human(sec: float | None) -> str:
    if sec is None:
        return "missing"
    if sec < 90:
        return f"{int(sec)}s"
    if sec < 5400:
        return f"{int(sec // 60)}m"
    if sec < 172800:
        return f"{sec / 3600:.1f}h"
    return f"{sec / 86400:.1f}d"


def _newest(path: Path) -> float | None:
    if path.is_file():
        return path.stat().st_mtime
    if path.is_dir():
        stamps = [p.stat().st_mtime for p in path.rglob("*") if p.is_file()]
        return max(stamps) if stamps else None
    return None


def _file_rows(now: float) -> list:
    specs = [
        ("daily_levels", "PDH / PDL cache", DATA / "daily_levels.json", 36 * 3600,
         "Swing Lab levels, pre-open pivots"),
        ("classification", "Stock registry", DATA / "classification.json", 72 * 3600,
         "Which of the 2,433 F&O names are live"),
        ("bars", "5m bar cache", DATA / "bars", 36 * 3600,
         "Intraday evaluator inputs"),
        ("swing_backtest", "Swing backtest", DATA / "swing_summary.json", 30 * 86400,
         "Swing Lab expected-value figures"),
    ]
    rows = []
    for key, label, path, limit, affects in specs:
        stamp = _newest(path)
        age = None if stamp is None else max(0.0, now - stamp)
        rows.append({
            "key": key, "label": label, "group": "Local caches", "critical": False,
            "status": _file_status(age, limit), "ms": None,
            "detail": f"{_human(age)} old" if age is not None else "file missing",
            "affects": affects, "note": "Local file — age is the health signal",
            "age_sec": None if age is None else round(age),
        })
    return rows


def _run(row: dict) -> dict:
    t0 = time.time()
    out = {k: row[k] for k in ("key", "label", "group", "critical", "affects", "note")
           if k in row}
    out["manual"] = bool(row.get("manual"))
    try:
        detail = row["probe"]()
        ms = (time.time() - t0) * 1000.0
        out.update(status=_classify(ms), ms=round(ms), detail=detail)
    except Off as e:
        out.update(status="off", ms=None, detail=str(e))
    except B.BreakerOpen as e:
        # No request was sent: the provider is in cooldown after failures.
        out.update(status="backoff", ms=None, detail=str(e))
    except Exception as e:                                  # never let one probe kill the panel
        msg = str(e)
        out.update(status="down", ms=round((time.time() - t0) * 1000.0),
                   detail=msg[:160] or type(e).__name__)
    return out


def _summarise(items: list) -> dict:
    summary = {s: 0 for s in ("ok", "slow", "down", "off", "manual", "backoff")}
    for it in items:
        summary[it["status"]] = summary.get(it["status"], 0) + 1
    critical_down = [i["key"] for i in items if i["critical"] and i["status"] == "down"]
    critical_backoff = [i["key"] for i in items if i["critical"] and i["status"] == "backoff"]
    summary["total"] = len(items)
    summary["critical_down"] = critical_down
    summary["critical_backoff"] = critical_backoff
    if "yahoo" in critical_down or "yahoo" in critical_backoff:  # the backbone
        summary["verdict"] = "OUTAGE"
    elif critical_down or critical_backoff:                      # one major feed down
        summary["verdict"] = "PARTIAL OUTAGE"
    elif summary["down"] or summary["slow"] or summary["backoff"]:
        summary["verdict"] = "DEGRADED"
    else:
        summary["verdict"] = "ALL SYSTEMS GO"
    return summary


def _freshness_section(now: float) -> dict:
    """Data freshness, kept separate from whether a source is reachable.

    A source can be `ok` (answered the probe) while the data a page shows is
    stale, or `down` while the last cached board is still within its window.
    These rows read the actual served state without making provider calls.
    """
    checks = []
    # Terminal tape + the three benchmark index envelopes (no provider call).
    try:
        from . import feed as F
        p = F.pulse()
        age = p.get("age")
        tape_status = p.get("age_state") or "unknown"
        checks.append({
            "key": "terminal_tape", "label": "Terminal tape cycle",
            "status": tape_status, "age_sec": age, "as_of": p.get("time"),
            "basis": "server_cycle_time", "source": "feed",
            "detail": (f"feed cycle {age}s old; market {p.get('market')}"
                       if age is not None else "no feed cycle has completed yet"),
        })
        for k in F.INDEX_NAMES:
            q = (p.get("indices") or {}).get(k)
            if not q:
                checks.append({
                    "key": f"index_{k.lower()}", "label": f"{k} index",
                    "status": "unavailable", "age_sec": None, "as_of": None,
                    "basis": None, "source": None, "detail": "no quote in STATE yet",
                })
                continue
            checks.append({
                "key": f"index_{k.lower()}", "label": f"{k} index",
                "status": q.get("status"), "age_sec": q.get("age_sec"),
                "as_of": q.get("source_time") or q.get("fetch_time") or p.get("time"),
                "basis": q.get("freshness_basis"), "source": q.get("source"),
                "value_kind": q.get("value_kind"),
                "detail": (f"{q.get('source') or 'unknown'} quote, "
                           f"{q.get('freshness_basis') or 'unknown'} basis, "
                           f"age {q.get('age_sec')}s"),
            })
    except Exception as e:
        checks.append({"key": "terminal_tape", "label": "Terminal tape cycle",
                       "status": "unavailable", "detail": type(e).__name__})

    # Global board: inspect the cache only (never trigger a fetch here).
    try:
        from . import global_market as GM
        raw = GM._cache.get("items")
        if raw:
            b = GM._board_payload(raw, GM._cache["at"], now, cached=True)
            fr = b.get("freshness") or {}
            mat = fr.get("material") or {}
            mat_counts = mat.get("counts") or {}
            # The board mixes live sessions with overnight closes. Age/status
            # follow the weighted inputs that actually drive the impact score;
            # a closed Asian market being 14h old must not make the board look
            # broken, and a stale weightless row must not hide current drivers.
            if any(mat_counts.get(s, 0) for s in ("stale", "unavailable", "invalid", "unverified")):
                worst = "stale"
            elif mat_counts.get("delayed", 0):
                worst = "delayed"
            elif mat_counts.get("closed", 0) and not mat_counts.get("fresh", 0):
                worst = "closed"
            elif mat_counts.get("fresh", 0):
                worst = "fresh"
            else:
                worst = "unknown"
            checks.append({
                "key": "global_board", "label": "Global markets board",
                "status": worst,
                "age_sec": mat.get("oldest_age_sec"),
                "as_of": Q.iso_utc(b.get("as_of")),
                "basis": "per_instrument_source_time",
                "source": "yahoo",
                "detail": (f"{mat.get('total', 0) - mat.get('stale_or_unavailable', 0)}"
                           f"/{mat.get('total', 0)} weighted inputs current; "
                           f"{len(b.get('items') or [])} instruments; cached "
                           f"{int(max(0, now - GM._cache['at']))}s ago"),
            })
        else:
            checks.append({
                "key": "global_board", "label": "Global markets board",
                "status": "unknown", "age_sec": None, "as_of": None,
                "basis": None, "source": "yahoo",
                "detail": "not fetched since server start",
            })
    except Exception as e:
        checks.append({"key": "global_board", "label": "Global markets board",
                       "status": "unavailable", "detail": type(e).__name__})

    # Option chain snapshot: describe what the pages are actually serving.
    # Prefer the module's cached chain and recompute its age at read time;
    # _probe_meta is only a fallback when no chain has been cached yet.
    try:
        meta = OC.cached_snapshot("NIFTY") or _probe_meta.get("optionchain")
    except Exception:
        meta = _probe_meta.get("optionchain")
    if meta:
        checks.append({
            "key": "option_chain", "label": "NIFTY option chain snapshot",
            "status": meta.get("snapshot_status") or "unknown",
            "age_sec": meta.get("snapshot_age_sec"),
            "as_of": meta.get("snapshot_time"),
            "basis": "provider_snapshot_time", "source": meta.get("source"),
            "detail": f"expiry {meta.get('expiry')}",
        })
    else:
        checks.append({
            "key": "option_chain", "label": "NIFTY option chain snapshot",
            "status": "unavailable", "age_sec": None, "as_of": None,
            "basis": None, "source": "upstox",
            "detail": "last probe did not return a chain",
        })

    counts = {}
    for c in checks:
        counts[c.get("status") or "unknown"] = counts.get(c.get("status") or "unknown", 0) + 1
    bad = sum(counts.get(s, 0) for s in ("stale", "invalid", "unavailable"))
    return {
        "checks": checks,
        "counts": counts,
        "stale_or_unavailable": bad,
        "all_current": bad == 0 and counts.get("unknown", 0) == 0,
        "note": ("Freshness of the data actually being served, measured separately "
                 "from source reachability. status is the shared quote-contract "
                 "vocabulary; closed means an official close after the session."),
    }


# --------------------------------------------------------------------------- snapshot
def snapshot(force: bool = False) -> dict:
    now = time.time()
    if not force and _cache["payload"] and now - _cache["at"] < TTL:
        payload = dict(_cache["payload"])
        payload["cached"] = True
        # Recompute the cheap local views so ages/breaker states are not frozen
        # at cache creation time (no provider calls involved).
        try:
            payload["data_freshness"] = _freshness_section(now)
        except Exception:
            pass
        payload["providers"] = B.snapshot(now)
        return payload

    ex = ThreadPoolExecutor(max_workers=len(SOURCES) + 2)
    futures = {ex.submit(_run, row): row for row in SOURCES}
    wait(list(futures), timeout=DEADLINE)

    items = []
    for fut, row in futures.items():
        if fut.done():
            items.append(fut.result())
        else:                                               # still hanging past the deadline
            items.append({
                "key": row["key"], "label": row["label"], "group": row["group"],
                "critical": row["critical"], "manual": bool(row.get("manual")),
                "affects": row["affects"], "note": row["note"],
                "status": "down", "ms": None,
                "detail": f"no response within {int(DEADLINE)}s",
            })
    ex.shutdown(wait=False)                                  # stragglers never block us

    items.extend(_file_rows(now))
    items.sort(key=lambda i: (i["group"] != "Market data", i["group"], i["label"]))

    payload = {
        "as_of": now,
        "items": items,
        "summary": _summarise(items),
        "data_freshness": _freshness_section(now),
        "providers": B.snapshot(now),
        "cached": False,
        "note": ("Every row is a live probe: one request or one file stat, run in parallel, "
                 "with a hard timeout. 'slow' means it answered but took over "
                 f"{int(SLOW_MS)} ms. 'off' means configured but deliberately unavailable. "
                 "'backoff' means the provider's circuit breaker is cooling down so no "
                 "request was sent. 'manual' is confirmed reachable but cannot be verified "
                 "server-side. Source reachability (items/summary) is separate from data "
                 "freshness (data_freshness)."),
    }
    _cache["at"], _cache["payload"] = now, payload
    return payload
