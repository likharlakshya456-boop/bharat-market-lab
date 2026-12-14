"""Live tape for Smart Money: every F&O stock and Nifty, Bank Nifty, Sensex.

Prices: Yahoo's batch "spark" endpoint (20 symbols a call, 1-minute closes since the open and
the last price, 2-3 seconds behind NSE): the three indices every 4 seconds, every stock every
12 seconds. NSE's market-watch adds the official open, high, low, value traded and free-float
size once a minute; daily bars per stock (once a day) give the previous day's levels and a
normal day's range. Structure, order blocks and gaps are read from 5-minute bars built out of
the 1-minute closes. A broker WebSocket with your own key would give true ticks."""
import csv
import io
import json
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import market as M
from . import smc
from . import upstox as UX

SPARK = "https://query2.finance.yahoo.com/v7/finance/spark?symbols={}&range=1d&interval=1m"
INDICES = {"NIFTY": "^NSEI", "BANKNIFTY": "^NSEBANK", "SENSEX": "^BSESN"}
ORIGIN = pd.Timestamp("2000-01-03 03:45", tz="UTC")
ROOT = Path(__file__).resolve().parent.parent
DAILY_CACHE = ROOT / "data" / "daily_levels.json"

# trading groups for the sector chips: NSE's industry, split where one industry hides several stories
INSURANCE = {"SBILIFE", "HDFCLIFE", "ICICIPRULI", "ICICIGI", "LICI", "POLICYBZR", "NIACL", "GICRE", "STARHEALTH", "MAXHEALTH_X"}
CAP_MKTS = {"BSE", "MCX", "CDSL", "CAMS", "ANGELONE", "KFINTECH", "NUVAMA", "360ONE", "HDFCAMC", "NAM-INDIA", "MOTILALOFS", "IIFL", "UTIAMC", "ABSLAMC"}
PSU_BANK = {"SBIN", "BANKBARODA", "PNB", "CANBK", "UNIONBANK", "INDIANB", "BANKINDIA", "IOB", "UCOBANK", "CENTRALBK", "MAHABANK"}
DEFENCE = {"HAL", "BEL", "BDL", "MAZDOCK", "COCHINSHIP", "GRSE", "BEML", "DATAPATTNS", "SOLARINDS", "ASTRAMICRO", "PARAS", "MIDHANI"}
NEW_AGE = {"ETERNAL", "ZOMATO", "PAYTM", "NYKAA", "SWIGGY", "DELHIVERY_X", "IXIGO", "CARTRADE", "NAUKRI"}
LOGISTICS = {"DELHIVERY", "CONCOR", "BLUEDART", "TCI", "ADANIPORTS", "GMRAIRPORT", "JSWINFRA", "INDIGO"}
TELECOM = {"BHARTIARTL", "IDEA", "INDUSTOWER", "TATACOMM", "HFCL", "TEJASNET"}
GROUP = {"Oil Gas & Consumable Fuels": "OIL & GAS", "Consumer Durables": "CONSUMER", "Consumer Services": "CONSUMER", "Textiles": "CONSUMER",
         "Capital Goods": "CAP GOODS", "Construction": "CAP GOODS", "Metals & Mining": "METAL", "Construction Materials": "CEMENT",
         "Power": "POWER", "Automobile and Auto Components": "AUTO", "Healthcare": "HEALTHCARE", "Chemicals": "CHEM", "Realty": "REALTY",
         "Information Technology": "IT", "Fast Moving Consumer Goods": "FMCG", "Telecommunication": "TELECOM", "Services": "LOGISTICS",
         "Media Entertainment & Publication": "OTHERS", "Diversified": "OTHERS", "Forest Materials": "OTHERS"}
PHARMA_HINT = {"SUNPHARMA", "CIPLA", "DRREDDY", "DIVISLAB", "LUPIN", "AUROPHARMA", "ZYDUSLIFE", "ALKEM", "TORNTPHARM", "BIOCON",
               "GLENMARK", "LAURUSLABS", "MANKIND", "IPCALAB", "GRANULES", "PPLPHARMA", "AJANTPHARM", "NATCOPHARM", "ABBOTINDIA"}


def sector_of(sym, industry):
    for s, g in ((INSURANCE, "INSURANCE"), (CAP_MKTS, "CAP MKTS"), (PSU_BANK, "PSU BANK"), (DEFENCE, "DEFENCE"),
                 (NEW_AGE, "NEW-AGE"), (LOGISTICS, "LOGISTICS"), (TELECOM, "TELECOM")):
        if sym in s:
            return g
    if industry == "Financial Services":
        return "BANK" if sym.endswith("BANK") or sym in {"HDFCBANK", "ICICIBANK", "AXISBANK", "KOTAKBANK", "INDUSINDBK", "FEDERALBNK",
                                                         "IDFCFIRSTB", "BANDHANBNK", "AUBANK", "RBLBANK", "YESBANK", "CUB"} else "NBFC"
    if industry == "Healthcare":
        return "PHARMA" if sym in PHARMA_HINT else "HEALTHCARE"
    return GROUP.get(industry, "OTHERS")


STATE = {"stocks": {}, "indices": {}, "meta": {}, "daily": {}, "daily_idx": {}, "industry": {}, "trail": {},
         "time": None, "errors": 0, "slow_until": 0}
GOT, LOCK = {}, threading.Lock()
_SAVE_LOCK = threading.Lock()
_DAILY_FAILED = {}
_UX_CURSOR = {"i": 0}


def fno_list():
    q = urllib.parse.quote("SECURITIES IN F&O")
    rows = M.get_json(f"https://www.nseindia.com/api/NextApi/apiClient/marketWatchApi?functionName=getIndicesData&symbol={q}")["data"]["data"]
    out = {r["symbol"]: {"name": (r.get("companyName") or r["symbol"]).title(), "open": r.get("open"), "high": r.get("dayHigh"),
                         "low": r.get("dayLow"), "prev": r.get("previousClose"), "ltp": r.get("lastPrice"),
                         "value_cr": round((r.get("totalTradedValue") or 0) / 1e7, 1), "ffmc": r.get("ffmc") or 0}
           for r in rows if r.get("series") == "EQ"}
    for url, sym_col, name_col in (
        ("https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv", "Symbol", "Company Name"),
        ("https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv", "SYMBOL", "NAME OF COMPANY"),
    ):
        try:
            b = M.get(url).decode(errors="ignore")
            for r in csv.DictReader(io.StringIO(b)):
                sym = (r.get(sym_col) or "").strip()
                series = (r.get(" SERIES") or r.get("SERIES") or "EQ").strip()
                if sym and series == "EQ" and sym not in out:
                    out[sym] = {"name": (r.get(name_col) or sym).title(), "open": None, "high": None,
                                "low": None, "prev": None, "ltp": None, "value_cr": 0, "ffmc": 0}
        except Exception:
            pass
    return out


def industries():
    b = M.get("https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv").decode()
    return {r["Symbol"]: r["Industry"] for r in csv.DictReader(io.StringIO(b))}


def spark(symbols):
    out = {}
    d = json.loads(M.get(SPARK.format(",".join(urllib.parse.quote(s) for s in symbols))))
    for res in d["spark"]["result"]:
        r = (res.get("response") or [None])[0]
        if not r or not r.get("timestamp"):
            continue
        s = pd.Series(r["indicators"]["quote"][0]["close"], index=pd.to_datetime(r["timestamp"], unit="s", utc=True)).dropna()
        m = r["meta"]
        out[res["symbol"]] = {"closes": s, "ltp": m.get("regularMarketPrice"), "prev": m.get("chartPreviousClose"),
                              "time": m.get("regularMarketTime")}
    return out


def fetch(ysyms):
    for i in range(0, len(ysyms), 20):
        try:
            GOT.update(spark(ysyms[i:i + 20]))
            STATE["errors"] = 0
        except Exception as e:
            STATE["errors"] += 1
            if "429" in str(e):
                STATE["slow_until"] = time.time() + 120      # Yahoo asks us to slow down: do
                return
        time.sleep(0.08)


def daily_bars(y, rng="3mo"):
    d = M.get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(y)}?interval=1d&range={rng}")["chart"]["result"][0]
    o = d["indicators"]["quote"][0]
    return pd.DataFrame({k: o[k] for k in ("open", "high", "low", "close", "volume")},
                        index=pd.to_datetime(d["timestamp"], unit="s", utc=True)).dropna(subset=["close"])


def _save_daily(levels, day):
    """Persist previous-day levels so a restart does not refetch thousands of symbols."""
    try:
        with _SAVE_LOCK:
            tmp = DAILY_CACHE.with_suffix(".tmp")
            tmp.write_text(json.dumps({"date": day, "levels": levels}))
            tmp.replace(DAILY_CACHE)
    except Exception:
        pass


def _daily_levels(sym, today):
    """Previous-day high/low/close and a normal day's range, or None if too little history."""
    df = daily_bars(sym + ".NS")
    past = df[[t.tz_convert(M.IST).date() < today for t in df.index]]
    if len(past) < 15:
        return None
    rng = (past["high"] - past["low"]) / past["close"] * 100
    return {"pdh": float(past["high"].iloc[-1]), "pdl": float(past["low"].iloc[-1]),
            "pdc": float(past["close"].iloc[-1]), "range": float(rng.iloc[-20:].mean())}


def ensure_daily(symbols, limit=40):
    """Fetch previous-day levels for a small set (the sweep pool) on demand.

    The background loader walks all ~2,400 symbols; this makes the handful on screen
    actionable immediately. Failures are remembered for the day so a symbol without
    enough history is not refetched on every poll.
    """
    today = M.now_ist().date()
    day = today.isoformat()
    missing, seen = [], set()
    for s in symbols:
        if not s or s in seen or s in STATE["daily"] or _DAILY_FAILED.get(s) == day:
            continue
        seen.add(s)
        missing.append(s)
    missing = missing[:limit]
    if not missing:
        return 0

    def one(s):
        try:
            lv = _daily_levels(s, today)
        except Exception:
            return
        if lv is None:
            _DAILY_FAILED[s] = day
        else:
            STATE["daily"][s] = lv

    with ThreadPoolExecutor(max_workers=4) as ex:
        list(ex.map(one, missing))
    _save_daily(STATE["daily"], day)
    return len(missing)


def cached_daily(symbols, day):
    """Levels already on disk for `day`, keyed by symbol (no network)."""
    try:
        blob = json.loads(DAILY_CACHE.read_text())
        if blob.get("date") == day and isinstance(blob.get("levels"), dict):
            cached = blob["levels"]
            return {s: cached[s] for s in symbols if s in cached}
    except Exception:
        pass
    return {}


def load_daily(symbols, log=print, target=None):
    """Load previous-day high/low/close per symbol, incrementally.

    Results are written into `target` as they arrive (so PDH/PDL and the CHoCH sweep
    flags appear during the load, not only at the end) and cached to disk per trading
    day so the next start is instant.
    """
    target = target if target is not None else {}
    today = M.now_ist().date()
    day = today.isoformat()

    cached = {}
    try:
        blob = json.loads(DAILY_CACHE.read_text())
        if blob.get("date") == day and isinstance(blob.get("levels"), dict):
            cached = blob["levels"]
    except Exception:
        cached = {}
    if cached:
        for s in symbols:
            if s in cached and s not in target:
                target[s] = cached[s]
        log(f"daily cache: {sum(1 for s in symbols if s in cached)}/{len(symbols)}")
    todo = [s for s in symbols if s not in target]
    if not todo:
        return target

    last_save = time.time()
    for i, s in enumerate(todo):
        if s not in target:
            try:
                lv = _daily_levels(s, today)
            except Exception:
                lv = False
            if lv is None:
                _DAILY_FAILED[s] = day
            elif lv:
                target[s] = lv
        if i % 50 == 0:
            log(f"daily levels {i}/{len(todo)} (+{len(symbols) - len(todo)} cached)")
        if time.time() - last_save >= 15:
            _save_daily(target, day)
            last_save = time.time()
        time.sleep(0.2)
    _save_daily(target, day)
    return target


def bars5(closes, open_px=None):
    if closes is None or len(closes) == 0:
        return None
    df = closes.resample("5min", origin=ORIGIN).agg(["first", "max", "min", "last"]).dropna()
    df.columns = ["open", "high", "low", "close"]
    if open_px and len(df):
        df.iloc[0, 0] = open_px
        df.iloc[0, 1] = max(df.iloc[0, 1], open_px)
        df.iloc[0, 2] = min(df.iloc[0, 2], open_px)
    df["volume"] = 0.0
    return df


def path(closes, base):
    if closes is None or not base:
        return []
    m, _ = M.session_minutes(closes.index)
    return [[int(a), round(float(b), 3)] for a, b in zip(m, (closes.values / base - 1) * 100) if 0 <= a <= 375]


def calibrate_index(closes, q):
    """Map Yahoo's mispriced intraday Sensex series onto Upstox's official print.

    Yahoo's ^BSESN intraday end print can be ~100+ points away from the BSE close
    while its daily open/high/low match. A piecewise-linear map pins the last
    value, the day low and the day high without inventing a new shape.
    """
    if closes is None or len(closes) == 0 or not q:
        return closes
    y = np.asarray(closes.values, dtype=float)
    last, lo, hi = float(y[-1]), float(np.nanmin(y)), float(np.nanmax(y))
    t_last = float(q.get("last") or last)
    t_lo = float(q.get("low") or lo)
    t_hi = float(q.get("high") or hi)
    if hi <= lo:
        return pd.Series(np.full_like(y, t_last), index=closes.index)
    out = np.empty_like(y)
    above = y >= last
    if hi > last:
        out[above] = t_last + (y[above] - last) * (t_hi - t_last) / (hi - last)
    else:
        out[above] = t_last
    if last > lo:
        out[~above] = t_last + (y[~above] - last) * (t_last - t_lo) / (last - lo)
    else:
        out[~above] = t_last
    return pd.Series(out, index=closes.index)


def _read(df, daily=None):
    try:
        r = smc.read(df, 2, daily) if df is not None and len(df) >= 12 else None
    except Exception:
        return None
    if not r:
        return None
    st = r["structure"]["last"]
    return {"struct": st and {"type": st["type"], "dir": st["dir"], "time": st["time"]},
            "ob": (r["order_blocks"] or [None])[0], "fvg": (r["fvgs"] or [None])[0], "liq": r["liquidity"],
            "ev": [[int(M.session_minutes(pd.DatetimeIndex([pd.Timestamp(e["time"], unit="s", tz="UTC")]))[0][0]), 1 if e["dir"] == "bull" else -1]
                   for e in r["chart"]["events"] if e["time"] >= int(df.index[0].timestamp())]}


def cycle(stocks_too, structure):
    meta = STATE["meta"]
    syms = list(meta)
    fetch(([s + ".NS" for s in syms] if stocks_too else []) + list(INDICES.values()))
    now_m = M.minute_now()
    if stocks_too:
        # Upstox publishes official NSE prices but caps a batch, so refresh the
        # universe in a rolling window: 600 names per cycle, all of it every ~48 s.
        # Yahoo still supplies the intraday shape; these numbers win when present.
        ux = {}
        try:
            start = _UX_CURSOR["i"] % max(1, len(syms))
            window = [syms[(start + j) % len(syms)] for j in range(min(600, len(syms)))]
            ux = UX.quotes(window)
            _UX_CURSOR["i"] = (start + len(window)) % max(1, len(syms))
        except Exception:
            ux = {}
        stocks = {}
        for s in syms:
            g, nse, dly = GOT.get(s + ".NS"), meta[s], STATE["daily"].get(s)
            ltp = (g or {}).get("ltp") or nse.get("ltp")
            prev = nse.get("prev") or (g or {}).get("prev")
            cl = g["closes"] if g else None
            opn = nse.get("open") or (float(cl.iloc[0]) if cl is not None and len(cl) else None)
            u = ux.get(s)
            if u:
                ltp, prev = u["last"], u["prev"] or prev
                # Upstox's `open` is the official print; never fall back to a stale registry open.
                opn = u["open"] or (float(cl.iloc[0]) if cl is not None and len(cl) else ltp)
            if not (ltp and prev and opn):
                continue
            fo = (ltp / opn - 1) * 100
            ind = STATE["industry"].get(s, "")
            pct = round((ltp / prev - 1) * 100, 2)
            row = {"sym": s, "name": nse["name"], "sector": sector_of(s, ind), "ltp": round(ltp, 2), "pct": pct,
                   "chg_pct": pct, "from_open": round(fo, 2), "disp": round(fo / ((dly or {}).get("range") or 2.0), 2), "path": path(cl, opn),
                   "value_cr": nse.get("value_cr"), "ffmc": nse.get("ffmc", 0)}
            if u:
                row["src"] = "upstox"
                if u.get("volume"):
                    row["volume"] = u["volume"]
            b = bars5(cl, opn)
            if b is not None:
                row["bars"] = [[round(float(x), 2) for x in r] for r in b[["open", "high", "low", "close"]].values]
            if dly:
                row["pdh"], row["pdl"] = round(dly["pdh"], 2), round(dly["pdl"], 2)
                hi = max(nse.get("high") or 0, ltp)
                lo = min(nse.get("low") or ltp, ltp)
                row["liq"] = [k for k, hit in (("PDH", hi > dly["pdh"]), ("PDL", 0 < lo < dly["pdl"])) if hit]
            old = STATE["stocks"].get(s, {})
            if structure or "read" not in old:
                rd = _read(b)
                row["read"] = rd and {k: rd[k] for k in ("struct", "ob", "fvg", "ev")}
            else:
                row["read"] = old.get("read")
            # where the stock stood 15 minutes ago, for the bead's trail
            p = row["path"]
            row["trail"] = next((v for m, v in reversed(p) if m <= now_m - 15), None) if p else None
            stocks[s] = row
        bull = sorted([r for r in stocks.values() if r["from_open"] > 0], key=lambda r: -r["disp"])
        bear = sorted([r for r in stocks.values() if r["from_open"] <= 0], key=lambda r: r["disp"])
        for i, r in enumerate(bull):
            r["rank"], r["side"] = i + 1, "bull"
        for i, r in enumerate(bear):
            r["rank"], r["side"] = i + 1, "bear"
    else:
        stocks = STATE["stocks"]
    idx = {}
    for k, y in INDICES.items():
        g = GOT.get(y)
        if not g or not g["ltp"]:
            continue
        cl = g["closes"]
        ltp, prev, delay = g["ltp"], g.get("prev"), int(time.time() - g["time"]) if g.get("time") else None
        q = None
        try:
            q = UX.quote(k)
        except Exception:
            q = None
        if q:
            cl = calibrate_index(cl, q)
            ltp, prev, delay = q["last"], q["prev"] or prev, 0
        base = float(q["open"]) if q and q.get("open") else (float(cl.iloc[0]) if len(cl) else ltp)
        b = bars5(cl, base)
        old = STATE["indices"].get(k, {})
        rd = _read(b, STATE["daily_idx"].get(k)) if structure or not old.get("read") else old.get("read")
        idx[k] = {"ltp": round(ltp, 2), "pct": round((ltp / prev - 1) * 100, 2) if prev else None,
                  "from_open": round((ltp / base - 1) * 100, 2) if base else None, "path": path(cl, base),
                  "bars": [[round(float(x), 2) for x in r] for r in b[["open", "high", "low", "close"]].values] if b is not None else [],
                  "read": rd, "expiry": next_expiry(k), "delay": delay}
    with LOCK:
        STATE.update(stocks=stocks, indices=idx, time=datetime.now(timezone.utc).isoformat(timespec="seconds"))


def next_expiry(key):
    """Nifty weekly Tuesday, Bank Nifty last Tuesday of the month, Sensex weekly Thursday."""
    hol = M.holidays()
    d = M.now_ist().date()
    for k in range(45):
        x = d + timedelta(days=k)
        if x.weekday() != (3 if key == "SENSEX" else 1):
            continue
        if key == "BANKNIFTY" and (x + timedelta(days=7)).month == x.month:
            continue
        e = x
        while not M.is_trading_day(e, hol):
            e -= timedelta(days=1)
        if e >= d:
            return e.isoformat()
    return None


def sectors_of(stocks):
    """Sector breadth from the live rows: mean move, advancers, decliners, count.

    Also carries each sector's top-three gainers/decliners (symbol + today's %)
    so the landing page can preview a sector without downloading the full tape.
    """
    secs = {}
    for r in stocks:
        secs.setdefault(r["sector"], []).append(r)

    def slim(rows):
        return [{"sym": r.get("sym"), "pct": round(float(r["pct"]), 2)} for r in rows]

    out = []
    for k, v in secs.items():
        priced = [r for r in v if r.get("pct") is not None]
        out.append({
            "name": k,
            "pct": round(float(np.mean([r["pct"] for r in v])), 2),
            "up": sum(r["pct"] > 0 for r in v),
            "down": sum(r["pct"] < 0 for r in v),
            "n": len(v),
        })
        out[-1]["gainers"] = slim(sorted([r for r in priced if r["pct"] > 0], key=lambda r: (-float(r["pct"]), str(r.get("sym", ""))))[:3])
        out[-1]["losers"] = slim(sorted([r for r in priced if r["pct"] < 0], key=lambda r: (float(r["pct"]), str(r.get("sym", ""))))[:3])
    return sorted(out, key=lambda s: -s["pct"])


BRIEF_STOCK_KEYS = ("sym", "sector", "ltp", "pct", "chg_pct", "value_cr")

# Smart Money routine-refresh rows are fixed-order tuples, decoded by
# web/smart.html: [sym, sector_idx, ltp, pct, from_open, disp, side(1/-1/0),
# rank, trail, liq]. Tuples (not objects) keep a 2,400-stock refresh under the
# 250 KB uncompressed / 100 KB gzipped budgets; chart/history detail stays on
# the lazy /api/sm/chart route and is never resent here.
SMART_ROW_FIELDS = ("sym", "sector", "ltp", "pct", "from_open", "disp", "side", "rank", "trail", "liq")


def _freshness(stamp):
    """Server-measured age + honest state (fresh <= 60s, delayed <= 10 min, else stale)."""
    age = None
    try:
        age = max(0, int((datetime.now(timezone.utc) - datetime.fromisoformat(stamp)).total_seconds()))
    except (TypeError, ValueError):
        pass
    age_state = "fresh" if age is not None and age <= 60 else ("delayed" if age is not None and age <= 600 else "stale")
    return age, age_state


def _slim_read(r):
    if not isinstance(r, dict):
        return None
    out = {}
    for k in ("struct", "ob", "fvg"):
        if r.get(k) is not None:
            out[k] = r[k]
    ev = r.get("ev")
    if ev:
        out["ev"] = [[int(m), t] for m, *rest in ev for t in [rest[0] if rest else ""]]
    return out or None


def _smart_snapshot(stocks, idx, paths_wanted):
    age, age_state = _freshness(STATE["time"])
    sector_names = []
    sector_idx = {}
    for r in stocks:
        name = r.get("sector") or "OTHERS"
        if name not in sector_idx:
            sector_idx[name] = len(sector_names)
            sector_names.append(name)
    def _r2(v):
        return round(float(v), 2) if isinstance(v, (int, float)) and v == v else v
    rows = []
    reads = {}
    paths_out = {}
    sources = {}
    for r in stocks:
        side = 1 if r.get("side") == "bull" else (-1 if r.get("side") == "bear" else 0)
        liq = r.get("liq") or None
        rows.append([r.get("sym", ""), sector_idx[r.get("sector") or "OTHERS"],
                     _r2(r.get("ltp")), _r2(r.get("pct")), _r2(r.get("from_open")),
                     _r2(r.get("disp")), side, r.get("rank"), _r2(r.get("trail")), liq])
        if r.get("src"):
            sources[str(r["src"])] = sources.get(str(r["src"]), 0) + 1
        if isinstance(r.get("rank"), int) and r["rank"] <= 20 and r.get("side") in ("bull", "bear"):
            slim = _slim_read(r.get("read"))
            if slim:
                reads[r.get("sym", "")] = slim
            if paths_wanted and r.get("path"):
                pts = [[int(m), _r2(v)] for m, v in r["path"][::3]]
                if pts and r["path"][-1] != pts[-1]:
                    pts.append([int(r["path"][-1][0]), _r2(r["path"][-1][1])])
                paths_out[r.get("sym", "")] = pts
    idx_out = {}
    for k, v in idx.items():
        entry = {kk: vv for kk, vv in v.items() if kk != "path"}
        if isinstance(entry.get("bars"), list):
            entry["bars"] = entry["bars"][-90:]
        idx_out[k] = entry
        if paths_wanted and v.get("path"):
            pts = [[int(m), _r2(x)] for m, x in v["path"][::3]]
            if pts and len(v["path"]) > 1 and v["path"][-1] != pts[-1]:
                pts.append([int(v["path"][-1][0]), _r2(v["path"][-1][1])])
            paths_out[k] = pts
    slim_sectors = [{"name": s["name"], "pct": s["pct"], "up": s["up"], "down": s["down"], "n": s["n"]}
                    for s in sectors_of(stocks)]
    payload = {"time": STATE["time"], "age": age, "age_state": age_state,
               "market": M.market_status(), "errors": STATE["errors"],
               "indices": idx_out, "stocks": rows, "sectors": slim_sectors,
               "sector_names": sector_names, "reads": reads, "sources": sources,
               "smart": True,
               "bull_n": sum(1 for r in rows if r[6] == 1), "bear_n": sum(1 for r in rows if r[6] == -1)}
    if paths_wanted:
        payload["paths"] = paths_out
    return payload


def snapshot(paths=True, brief=False, smart=False):
    """The terminal tape.

    brief=True is the hot-poll payload: quotes, sector breadth and top movers
    only -- no historical chart paths, no universe-wide classifications and no
    full bull/bear ranking lists. smart=True is Smart Money's routine refresh:
    tuple rows, top-20 reads only, and downsampled paths for the top tiles only
    when paths=True (the periodic resync); symbol chart detail stays lazy.
    """
    with LOCK:
        stocks = list(STATE["stocks"].values())
        idx = dict(STATE["indices"])
    if smart:
        return _smart_snapshot(stocks, idx, bool(paths))
    sectors = sectors_of(stocks)
    age, age_state = _freshness(STATE["time"])
    if brief:
        ranked = sorted(stocks, key=lambda r: r.get("rank", 999))
        bull = [r["sym"] for r in ranked if r.get("side") == "bull" and r.get("sym")][:30]
        bear = [r["sym"] for r in ranked if r.get("side") == "bear" and r.get("sym")][:30]
        stocks = [{k: r[k] for k in BRIEF_STOCK_KEYS if k in r} for r in stocks]
        idx = {k: {kk: vv for kk, vv in v.items() if kk != "path"} for k, v in idx.items()}
        return {"time": STATE["time"], "age": age, "age_state": age_state,
                "market": M.market_status(), "errors": STATE["errors"],
                "indices": idx, "stocks": stocks, "sectors": sectors, "brief": True,
                "bull": bull, "bear": bear}
    if not paths:
        stocks = [{k: v for k, v in r.items() if k != "path"} for r in stocks]
    else:
        stocks = [r if (r.get("side") in {"bull", "bear"} and r.get("rank", 999) <= 20) else {k: v for k, v in r.items() if k != "path"} for r in stocks]
    return {"time": STATE["time"], "age": age, "age_state": age_state,
            "market": M.market_status(), "errors": STATE["errors"], "indices": idx, "stocks": stocks,
            "sectors": sectors, "bull": [r["sym"] for r in sorted(stocks, key=lambda r: r.get("rank", 999)) if r.get("side") == "bull"],
            "bear": [r["sym"] for r in sorted(stocks, key=lambda r: r.get("rank", 999)) if r.get("side") == "bear"]}


def pulse(path_points=60):
    """Small payload for the marketing site: the three indices + sector breadth.

    Same STATE the terminal reads, so the landing page can never show a different
    NIFTY than the dashboard. Paths are trimmed; `age` is server-measured so the
    page can say how old the numbers really are instead of implying they are live.
    """
    with LOCK:
        idx = dict(STATE["indices"])
        stocks = list(STATE["stocks"].values())
        stamp = STATE["time"]
    indices = {}
    for k in ("NIFTY", "BANKNIFTY", "SENSEX"):
        r = idx.get(k) or {}
        if r.get("ltp") is None:
            continue
        path = [[int(m), round(float(v), 3)] for m, v in (r.get("path") or [])[-path_points:]]
        indices[k] = {"ltp": r.get("ltp"), "pct": r.get("pct"), "path": path, "delay": r.get("delay")}
    age, age_state = _freshness(stamp)
    return {"time": stamp, "age": age, "age_state": age_state, "market": M.market_status(),
            "indices": indices, "sectors": sectors_of(stocks)}


def quote(sym):
    """Fresh last price of one symbol (for the pop-up chart's live candle).

    Indices come from Upstox, whose previous close is the official BSE/NSE print.
    Yahoo's index `chartPreviousClose` lags a session during the pre-open, which
    showed Nifty at -1.33% when it was really -0.50%.
    """
    if sym in UX.INDEX_KEYS:
        try:
            q = UX.quote(sym)
            if q:
                return {"ltp": q["last"], "time": int(q["time"]), "prev": q["prev"]}
        except Exception:
            pass
    try:
        k = UX.key_for(sym)
        if k:
            q = UX.quote(k, ttl=3)
            if q:
                return {"ltp": q["last"], "time": int(q["time"]), "prev": q["prev"],
                        "open": q["open"], "high": q["high"], "low": q["low"]}
    except Exception:
        pass
    y = INDICES.get(sym, sym if sym.startswith("^") else sym + ".NS")
    m = M.get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(y)}?interval=1m&range=1d", 8)["chart"]["result"][0]["meta"]
    return {"ltp": m.get("regularMarketPrice"), "time": m.get("regularMarketTime"), "prev": m.get("chartPreviousClose")}


def candles(sym, tf="5m"):
    """Raw OHLCV for `sym` (no SMC read, no extra daily request) plus meta.

    Used by the live strategy evaluator, which only needs the bars. Keeping this
    separate halves Yahoo requests and avoids the expensive smc.read pass.
    """
    rng = {"1m": "5d", "5m": "1mo", "15m": "60d", "60m": "2y", "1d": "5y"}[tf]
    y = INDICES.get(sym, sym if sym.startswith("^") else sym + ".NS")
    d = M.get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(y)}?interval={tf}&range={rng}")["chart"]["result"][0]
    o = d["indicators"]["quote"][0]
    df = pd.DataFrame({k: o[k] for k in ("open", "high", "low", "close", "volume")},
                      index=pd.to_datetime(d["timestamp"], unit="s", utc=True)).dropna(subset=["open", "high", "low", "close"])
    df["volume"] = df["volume"].fillna(0)
    meta = d.get("meta") or {}
    if sym == "SENSEX":
        try:
            q = UX.quote("BSE_INDEX|SENSEX")
        except Exception:
            q = None
        if q and len(df):
            if tf == "1d":
                # Yahoo's daily open/high/low are right; only the close is off.
                df.iloc[-1, df.columns.get_loc("close")] = q["last"]
            else:
                # Intraday levels are shifted; a uniform offset keeps the shape.
                delta = q["last"] - float(df["close"].iloc[-1])
                for c in ("open", "high", "low", "close"):
                    df[c] = (df[c] + delta).clip(lower=0)
            meta = {**meta, "regularMarketPrice": q["last"], "chartPreviousClose": q["prev"]}
    return df, meta


def chart(sym, tf="5m"):
    rng = {"1m": "5d", "5m": "1mo", "15m": "60d", "60m": "2y", "1d": "5y"}[tf]
    y = INDICES.get(sym, sym if sym.startswith("^") else sym + ".NS")
    d = M.get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(y)}?interval={tf}&range={rng}")["chart"]["result"][0]
    o = d["indicators"]["quote"][0]
    df = pd.DataFrame({k: o[k] for k in ("open", "high", "low", "close", "volume")},
                      index=pd.to_datetime(d["timestamp"], unit="s", utc=True)).dropna(subset=["open", "high", "low", "close"])
    df["volume"] = df["volume"].fillna(0)
    daily = None
    if tf != "1d":
        try:
            daily = daily_bars(y)
        except Exception:
            pass
    rd = smc.read(df, 2 if tf in ("1m", "5m") else 3, daily) if len(df) >= 30 else None
    m = d["meta"]
    return {"sym": sym, "tf": tf, "ltp": m.get("regularMarketPrice"), "prev": m.get("chartPreviousClose"),
            "candles": [{"time": int(t.timestamp()), "open": r.open, "high": r.high, "low": r.low, "close": r.close, "volume": r.volume}
                        for t, r in df.iterrows()], "read": rd}


def run(log=print):
    last = {"day": None, "nse": 0, "stocks": 0, "struct": 0}
    while True:
        try:
            today = M.now_ist().date()
            if last["day"] != today:
                STATE["industry"], STATE["meta"] = industries(), fno_list()
                last.update(day=today, nse=time.time())
                log(f"{len(STATE['meta'])} F&O stocks; loading daily levels")
                STATE["daily_idx"] = {}
                STATE["daily"] = {}
                for k, y in INDICES.items():
                    try:
                        STATE["daily_idx"][k] = daily_bars(y)
                    except Exception:
                        pass
                _syms = list(STATE["meta"])
                STATE["daily"].update(cached_daily(_syms, today.isoformat()))
                cycle(True, True)                 # prices + cached PDH/PDL in one pass

                def _load_daily_then_refresh():
                    load_daily(_syms, log, STATE["daily"])
                    try:
                        cycle(True, False)        # attach the fetched levels without a full SMC pass
                    except Exception as e:
                        log(f"feed refresh: {e}")

                threading.Thread(
                    target=_load_daily_then_refresh,
                    daemon=True,
                    name="daily-levels",
                ).start()
            live = M.is_open()
            if time.time() - last["nse"] >= (60 if live else 1800):
                try:
                    STATE["meta"] = fno_list() or STATE["meta"]
                except Exception as e:
                    log(f"NSE list: {e}")
                last["nse"] = time.time()
            slow = time.time() < STATE["slow_until"]
            every = 12 if live and not slow else 60 if live else 300
            if time.time() - last["stocks"] >= every:
                st = time.time() - last["struct"] >= 60
                cycle(True, st)
                last["stocks"] = time.time()
                if st:
                    last["struct"] = time.time()
            elif live and not slow:
                cycle(False, False)
        except Exception as e:
            log(f"feed: {e}")
        time.sleep(4 if M.is_open() else 60)


def fast_syms(data_dir=None):
    """Indices + open paper positions: the names that must never be stale."""
    syms = list(INDICES) + ["FINNIFTY", "MIDCPNIFTY"]
    data = Path(data_dir) if data_dir else M.DATA
    try:
        pf = json.loads((data / "paper_portfolio.json").read_text())
        for p in pf.get("positions") or []:
            s = str(p.get("sym") or "").upper()
            if s and s not in syms:
                syms.append(s)
    except Exception:
        pass
    return syms


def fast_lane(log=print):
    """Re-quote indices + open positions every few seconds.

    The rolling universe window cycles ~2,400 names in ~72 s, so any single stock
    can be a minute old. This lane keeps the numbers you actually watch at 1-3 s:
    indices via the official Upstox print, positions via one batched call.
    """
    while True:
        try:
            syms = fast_syms()
            for s in syms:
                if s in INDICES or s in ("FINNIFTY", "MIDCPNIFTY"):
                    UX.quote(s, ttl=0)
            eq = [s for s in syms if s not in INDICES and s not in ("FINNIFTY", "MIDCPNIFTY")]
            if eq:
                UX.quotes(eq)
            time.sleep(2 if M.is_open() else 30)
        except Exception as e:
            log(f"fast lane: {e}")
            time.sleep(10)
