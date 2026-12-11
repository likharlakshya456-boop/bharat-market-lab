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

from . import dhan_feed as DF
from . import market as M
from . import option_chain as OC

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

TTL = 60.0
DEADLINE = 14.0                 # hard ceiling for the whole snapshot
SLOW_MS = 3000.0                # a source this slow is amber, not green

_cache: dict = {"at": 0.0, "payload": None}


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
    return (f"spot {d['spot']:,.1f} · PCR {d['pcr']} · {len(d['chain'])} strikes"
            f" · exp {d.get('expiry')}")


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

    {"key": "optionchain", "label": "Upstox option chain", "group": "Market data",
     "probe": _chain, "critical": True,
     "affects": "Option Lab · Options Signal · Sensex/Nifty chain",
     "note": "Server-side PC chain via Upstox public JSON API"},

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
    except Exception as e:                                  # never let one probe kill the panel
        msg = str(e)
        out.update(status="down", ms=round((time.time() - t0) * 1000.0),
                   detail=msg[:160] or type(e).__name__)
    return out


def _summarise(items: list) -> dict:
    summary = {s: 0 for s in ("ok", "slow", "down", "off", "manual")}
    for it in items:
        summary[it["status"]] = summary.get(it["status"], 0) + 1
    critical_down = [i["key"] for i in items if i["critical"] and i["status"] == "down"]
    summary["total"] = len(items)
    summary["critical_down"] = critical_down
    if "yahoo" in critical_down:          # the backbone: indices, charts, global board
        summary["verdict"] = "OUTAGE"
    elif critical_down:                   # one major feed down, the rest alive
        summary["verdict"] = "PARTIAL OUTAGE"
    elif summary["down"] or summary["slow"]:
        summary["verdict"] = "DEGRADED"
    else:
        summary["verdict"] = "ALL SYSTEMS GO"
    return summary


# --------------------------------------------------------------------------- snapshot
def snapshot(force: bool = False) -> dict:
    now = time.time()
    if not force and _cache["payload"] and now - _cache["at"] < TTL:
        payload = dict(_cache["payload"])
        payload["cached"] = True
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
        "cached": False,
        "note": ("Every row is a live probe: one request or one file stat, run in parallel, "
                 "with a hard timeout. 'slow' means it answered but took over "
                 f"{int(SLOW_MS)} ms. 'off' means configured but deliberately unavailable. "
                 "'manual' is confirmed reachable but cannot be verified server-side."),
    }
    _cache["at"], _cache["payload"] = now, payload
    return payload
