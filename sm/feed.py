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

from . import dhan_feed as DF
from . import market as M
from . import nse as NSE
from . import quote_contract as Q
from . import smc
from . import upstox as UX

SPARK = "https://query2.finance.yahoo.com/v7/finance/spark?symbols={}&range=1d&interval=1m"
INDICES = {"NIFTY": "^NSEI", "BANKNIFTY": "^NSEBANK", "SENSEX": "^BSESN"}
CHART_INDICES = {
    **INDICES,
    "FINNIFTY": "NIFTY_FIN_SERVICE.NS",
    "MIDCPNIFTY": "NIFTY_MID_SELECT.NS",
}
DHAN_INDEX_IDS = {"NIFTY": "13", "BANKNIFTY": "25", "SENSEX": "51"}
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


# Active NSE F&O equity fallback list used before the live NSE "SECURITIES IN F&O"
# feed finishes warming up (and in offline unit tests). Once fno_list() runs,
# STATE["fno_syms"] carries the live official NSE F&O equity set.
FALLBACK_FNO_SYMS = frozenset({
    "360ONE", "ABB", "ABCAPITAL", "ADANIENSOL", "ADANIENT", "ADANIGREEN", "ADANIPORTS",
    "ALKEM", "AMBER", "AMBUJACEM", "ANGELONE", "APLAPOLLO", "APOLLOHOSP", "ASHOKLEY",
    "ASIANPAINT", "ASTRAL", "AUBANK", "AUROPHARMA", "AXISBANK", "BAJAJ-AUTO", "BAJAJFINSV",
    "BAJFINANCE", "BALKRISIND", "BANDHANBNK", "BANKBARODA", "BANKINDIA", "BDL", "BEL",
    "BHARATFORG", "BHARTIARTL", "BHEL", "BIOCON", "BLUESTARCO", "BOSCHLTD", "BPCL",
    "BRITANNIA", "BSE", "CAMS", "CANBK", "CDSL", "CESC", "CGPOWER", "CHOLAFIN", "CIPLA",
    "COALINDIA", "COFORGE", "COLPAL", "CONCOR", "CROMPTON", "CUMMINSIND", "CYIENT",
    "DABUR", "DALBHARAT", "DELHIVERY", "DIVISLAB", "DIXON", "DLF", "DMART", "DRREDDY",
    "EICHERMOT", "ETERNAL", "EXIDEIND", "FEDERALBNK", "FORTIS", "GAIL", "GLENMARK",
    "GMRAIRPORT", "GODREJCP", "GODREJPROP", "GRANULES", "GRASIM", "HAL", "HAVELLS",
    "HCLTECH", "HDFCAMC", "HDFCBANK", "HDFCLIFE", "HEROMOTOCO", "HFCL", "HINDALCO",
    "HINDCOPPER", "HINDPETRO", "HINDUNILVR", "HINDZINC", "HUDCO", "ICICIBANK", "ICICIGI",
    "ICICIPRULI", "IDEA", "IDFCFIRSTB", "IEX", "IGL", "IIFL", "INDHOTEL", "INDIANB",
    "INDIGO", "INDUSINDBK", "INDUSTOWER", "INFY", "INOXWIND", "IOC", "IRB", "IRCTC",
    "IRFC", "ITC", "JINDALSTEL", "JIOFIN", "JSWENERGY", "JSWSTEEL", "JUBLFOOD",
    "KALYANKJIL", "KAYNES", "KEI", "KFINTECH", "KOTAKBANK", "KPITTECH", "LAURUSLABS",
    "LICHSGFIN", "LICI", "LODHA", "LT", "LTF", "LTIM", "LUPIN", "M&M", "MANAPPURAM",
    "MANKIND", "MARICO", "MARUTI", "MAXHEALTH", "MAZDOCK", "MCX", "MFSL", "MGL",
    "MOTHERSON", "MPHASIS", "MUTHOOTFIN", "NATIONALUM", "NAUKRI", "NBCC", "NCC",
    "NESTLEIND", "NHPC", "NMDC", "NTPC", "NUVAMA", "NYKAA", "OBEROIRLTY", "OFSS",
    "OIL", "ONGC", "PAGEIND", "PATANJALI", "PAYTM", "PEL", "PERSISTENT", "PETRONET",
    "PFC", "PGEL", "PHOENIXLTD", "PIDILITIND", "PIIND", "PNB", "PNBHOUSING", "POLICYBZR",
    "POLYCAB", "POWERGRID", "PPLPHARMA", "PRESTIGE", "RBLBANK", "RECLTD", "RELIANCE",
    "RVNL", "SAIL", "SAMMAANCAP", "SBICARD", "SBILIFE", "SBIN", "SHREECEM", "SHRIRAMFIN",
    "SIEMENS", "SJVN", "SOLARINDS", "SONACOMS", "SRF", "SUNPHARMA", "SUPREMEIND",
    "SYNGENE", "TATACHEM", "TATACOMM", "TATACONSUM", "TATAELXSI", "TATAMOTORS",
    "TATAPOWER", "TATASTEEL", "TATATECH", "TCS", "TECHM", "TIINDIA", "TITAGARH", "TITAN",
    "TORNTPHARM", "TORNTPOWER", "TRENT", "TVSMOTOR", "ULTRACEMCO", "UNIONBANK",
    "UNITDSPR", "UNOMINDA", "UPL", "VBL", "VEDL", "VOLTAS", "WIPRO", "YESBANK",
    "ZOMATO", "ZYDUSLIFE",
})

STATE = {"stocks": {}, "indices": {}, "meta": {}, "fno_syms": set(), "daily": {}, "daily_idx": {},
         "industry": {}, "trail": {}, "time": None, "errors": 0, "slow_until": 0}
GOT, LOCK = {}, threading.Lock()
_SAVE_LOCK = threading.Lock()
_DAILY_FAILED = {}
_UX_CURSOR = {"i": 0}
_STATE_VERSION = 0
_UPDATE_COND = threading.Condition()
_DHAN_ID_TO_INDEX = {v: k for k, v in DHAN_INDEX_IDS.items()}


def state_version():
    """Monotonic counter incremented whenever STATE receives fresher market data."""
    return _STATE_VERSION


def _notify_update():
    """Wake SSE subscribers and invalidate pre-serialized response caches."""
    global _STATE_VERSION
    with _UPDATE_COND:
        _STATE_VERSION += 1
        _UPDATE_COND.notify_all()


def wait_for_update(since_version, timeout=15.0):
    """Block until state_version() > since_version or timeout expires."""
    with _UPDATE_COND:
        if _STATE_VERSION <= since_version:
            _UPDATE_COND.wait(timeout=timeout)
        return _STATE_VERSION


def _on_dhan_tick(sec_id, ltp, ts):
    """Apply a real-time DhanHQ WebSocket tick directly into STATE in <1 ms."""
    sym = _DHAN_ID_TO_INDEX.get(str(sec_id))
    if not sym or ltp is None:
        return
    try:
        ltp_f = float(ltp)
        if ltp_f <= 0:
            return
    except (TypeError, ValueError):
        return
    session = M.market_status()
    if session != "open":
        return
    vk = "last_trade"
    with LOCK:
        cur = dict((STATE.get("indices") or {}).get(sym) or {})
        if not cur:
            return
        prev = cur.get("prev")
        pct = Q.pct_change(ltp_f, prev) if prev else cur.get("pct")
        chg = Q.change(ltp_f, prev) if prev else cur.get("change")
        cls = Q.classify(ts, ts, session, vk, "dhan", now=ts)
        cur.update({
            "ltp": Q.round_to(ltp_f, 2),
            "change": Q.round_to(chg, 4) if chg is not None else cur.get("change"),
            "pct": Q.round_to(pct, 6) if pct is not None else cur.get("pct"),
            "pct_bps": Q.round_to(Q.signed_bps(pct), 3) if pct is not None else cur.get("pct_bps"),
            "source": "dhan",
            "source_time": Q.iso_utc(ts),
            "fetch_time": Q.iso_utc(ts),
            "session": session,
            "value_kind": vk,
            "age_sec": cls["age_sec"],
            "status": cls["status"],
            "freshness_basis": cls["freshness_basis"],
            "source_time_quality": "provider_live",
            "is_live": bool(cls["status"] == "fresh"),
            "delay": cls["age_sec"],
        })
        STATE["indices"][sym] = cur
        STATE["time"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    _notify_update()


DF.on_tick(_on_dhan_tick)


def fno_symbols():
    """Official NSE F&O equity symbols (live NSE feed when loaded, static fallback otherwise)."""
    with LOCK:
        live = set(STATE.get("fno_syms") or ())
    return live if live else set(FALLBACK_FNO_SYMS)


def fno_list():
    q = urllib.parse.quote("SECURITIES IN F&O")
    rows = M.get_json(f"https://www.nseindia.com/api/NextApi/apiClient/marketWatchApi?functionName=getIndicesData&symbol={q}")["data"]["data"]
    out = {r["symbol"]: {"name": (r.get("companyName") or r["symbol"]).title(), "open": r.get("open"), "high": r.get("dayHigh"),
                         "low": r.get("dayLow"), "prev": r.get("previousClose"), "ltp": r.get("lastPrice"),
                         "value_cr": round((r.get("totalTradedValue") or 0) / 1e7, 1), "ffmc": r.get("ffmc") or 0,
                         "fno": True}
           for r in rows if r.get("series") == "EQ"}
    fno_only = set(out.keys())
    if fno_only:
        with LOCK:
            STATE["fno_syms"] = fno_only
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
                                "low": None, "prev": None, "ltp": None, "value_cr": 0, "ffmc": 0,
                                "fno": False}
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


def _r2(v, dp=2):
    """Round without ever emitting negative zero; pass None through."""
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return Q.round_to(v, dp)
    return v


def path(closes, base):
    if closes is None or not base:
        return []
    m, _ = M.session_minutes(closes.index)
    return [[int(a), Q.round_to(float(b), 3)] for a, b in zip(m, (closes.values / base - 1) * 100) if 0 <= a <= 375]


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
            pct = _r2(Q.pct_change(ltp, prev), 2)
            row = {"sym": s, "name": nse["name"], "sector": sector_of(s, ind), "ltp": _r2(ltp, 2), "pct": pct,
                   "chg_pct": pct, "from_open": _r2(fo, 2), "disp": _r2(fo / ((dly or {}).get("range") or 2.0), 2), "path": path(cl, opn),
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
    session = M.market_status()
    value_kind = "official_close" if session == "closed" else "last_trade"
    for k, y in INDICES.items():
        g = GOT.get(y)
        if not g or not g["ltp"]:
            continue
        cl = g["closes"]
        ltp, prev = g["ltp"], g.get("prev")
        src, src_time, fetch_time = "yahoo", g.get("time"), time.time()
        source_quality = "provider_live" if g.get("time") else "unavailable"
        # NSE's own site is the official print for NSE indices and wins when
        # reachable; Upstox stays the fallback (and the only source for the
        # BSE indices). Yahoo spark underneath supplies the intraday shape.
        q = None
        try:
            q = NSE.quote(k)
        except Exception:
            q = None
        # During the session a >30s-old NSE cache (breaker open after a
        # throttle) must not mask a fresh Upstox print: fall through.
        if q and q.get("last") and not (session == "open"
                                        and time.time() - (q.get("fetch_time") or 0) > 30):
            ltp, prev = q["last"], q["prev"] or prev
            src = "nse"
            src_time = q.get("source_time")
            fetch_time = q.get("fetch_time") or fetch_time
            source_quality = q.get("source_time_quality") or "unavailable"
        else:
            q = None
            try:
                q = UX.quote(k)
            except Exception:
                q = None
            if q:
                cl = calibrate_index(cl, q)
                ltp, prev = q["last"], q["prev"] or prev
                src = "upstox"
                src_time = q.get("source_time")
                fetch_time = q.get("fetch_time") or fetch_time
                source_quality = q.get("source_time_quality") or "unavailable"
        base = float(q["open"]) if q and q.get("open") else (float(cl.iloc[0]) if len(cl) else ltp)
        b = bars5(cl, base)
        old = STATE["indices"].get(k, {})
        rd = _read(b, STATE["daily_idx"].get(k)) if structure or not old.get("read") else old.get("read")
        pct = Q.pct_change(ltp, prev)
        chg = Q.change(ltp, prev)
        cls = Q.classify(src_time, fetch_time, session, value_kind, src)
        idx[k] = {"ltp": Q.round_to(ltp, 2), "prev": Q.round_to(prev, 4) if prev else None,
                  "change": Q.round_to(chg, 4), "pct": Q.round_to(pct, 6),
                  "pct_bps": Q.round_to(Q.signed_bps(pct), 3),
                  "from_open": Q.round_to((ltp / base - 1) * 100, 2) if base else None,
                  "path": path(cl, base),
                  "bars": [[Q.round_to(float(x), 2) for x in r] for r in b[["open", "high", "low", "close"]].values] if b is not None else [],
                  "read": rd, "expiry": next_expiry(k),
                  "source": src, "source_time": Q.iso_utc(src_time),
                  "fetch_time": Q.iso_utc(fetch_time), "session": session,
                  "value_kind": value_kind, "age_sec": cls["age_sec"],
                  "status": cls["status"], "freshness_basis": cls["freshness_basis"],
                  "source_time_quality": source_quality,
                  "is_live": bool(cls["status"] == "fresh" and session == "open"),
                  "delay": cls["age_sec"]}
    with LOCK:
        STATE.update(stocks=stocks, indices=idx, time=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    _notify_update()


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


SECTOR_BASIS = "constituent_average"
SECTOR_NOTE = ("Equal-weighted average of priced constituents in this feed; "
               "calculated breadth, not the official NSE sector index.")


def sectors_of(stocks):
    """Sector breadth from the priced rows: mean move, advancers, decliners, counts.

    Uses *priced* rows consistently for the mean, breadth counts and the
    denominator so an unpriced constituent can never dilute a move or be
    counted as flat. Each entry declares its basis (`constituent_average`,
    `official: false`) so the UI never presents it as an official index level.

    Also carries each sector's top-three gainers/decliners (symbol + today's %)
    so the landing page can preview a sector without downloading the full tape.
    """
    secs = {}
    for r in stocks:
        secs.setdefault(r.get("sector") or "OTHERS", []).append(r)

    def slim(rows):
        return [{"sym": r.get("sym"), "pct": _r2(r["pct"], 2)} for r in rows]

    out = []
    for k, v in secs.items():
        priced = [r for r in v if Q.num(r.get("pct")) is not None]
        vals = [float(r["pct"]) for r in priced]
        mean = _r2(float(np.mean(vals)), 2) if vals else None
        row = {
            "name": k,
            "pct": mean,
            "pct_display": Q.pct_display(mean),
            "up": sum(1 for x in vals if x > 0),
            "down": sum(1 for x in vals if x < 0),
            "unchanged": sum(1 for x in vals if x == 0),
            "n": len(priced),
            "n_priced": len(priced),
            "n_total": len(v),
            "n_unpriced": len(v) - len(priced),
            "basis": SECTOR_BASIS,
            "official": False,
            "note": SECTOR_NOTE,
        }
        row["gainers"] = slim(sorted([r for r in priced if r["pct"] > 0],
                                     key=lambda r: (-float(r["pct"]), str(r.get("sym", ""))))[:3])
        row["losers"] = slim(sorted([r for r in priced if r["pct"] < 0],
                                    key=lambda r: (float(r["pct"]), str(r.get("sym", ""))))[:3])
        out.append(row)
    return sorted(out, key=lambda s: (s["pct"] is None, -(s["pct"] or 0.0), s["name"]))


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
    session = M.market_status()
    now = Q.now_epoch()
    idx_out = {}
    for k, v in idx.items():
        entry = _index_for_output(k, v, session, now)
        if isinstance(entry.get("bars"), list):
            entry["bars"] = entry["bars"][-90:]
        idx_out[k] = entry
        if paths_wanted and v.get("path"):
            pts = [[int(m), _r2(x)] for m, x in v["path"][::3]]
            if pts and len(v["path"]) > 1 and v["path"][-1] != pts[-1]:
                pts.append([int(v["path"][-1][0]), _r2(v["path"][-1][1])])
            paths_out[k] = pts
    slim_sectors = [{"name": s["name"], "pct": s["pct"], "pct_display": s["pct_display"],
                     "up": s["up"], "down": s["down"], "n": s["n"], "n_total": s["n_total"],
                     "basis": s["basis"], "official": False}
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
    session = M.market_status()
    now = Q.now_epoch()
    if brief:
        ranked = sorted(stocks, key=lambda r: r.get("rank", 999))
        bull = [r["sym"] for r in ranked if r.get("side") == "bull" and r.get("sym")][:30]
        bear = [r["sym"] for r in ranked if r.get("side") == "bear" and r.get("sym")][:30]
        stocks = [{k: r[k] for k in BRIEF_STOCK_KEYS if k in r} for r in stocks]
        idx = {k: {kk: vv for kk, vv in _index_for_output(k, v, session, now).items()
                   if kk != "path"} for k, v in idx.items()}
        return {"time": STATE["time"], "age": age, "age_state": age_state,
                "market": session, "errors": STATE["errors"],
                "indices": idx, "stocks": stocks, "sectors": sectors, "brief": True,
                "bull": bull, "bear": bear}
    if not paths:
        stocks = [{k: v for k, v in r.items() if k != "path"} for r in stocks]
    else:
        stocks = [r if (r.get("side") in {"bull", "bear"} and r.get("rank", 999) <= 20) else {k: v for k, v in r.items() if k != "path"} for r in stocks]
    idx = {k: {**_index_for_output(k, v, session, now),
               **({"path": v["path"]} if paths and v.get("path") else {})}
           for k, v in idx.items()}
    return {"time": STATE["time"], "age": age, "age_state": age_state,
            "market": session, "errors": STATE["errors"], "indices": idx, "stocks": stocks,
            "sectors": sectors, "bull": [r["sym"] for r in sorted(stocks, key=lambda r: r.get("rank", 999)) if r.get("side") == "bull"],
            "bear": [r["sym"] for r in sorted(stocks, key=lambda r: r.get("rank", 999)) if r.get("side") == "bear"]}


INDEX_NAMES = ("NIFTY", "BANKNIFTY", "SENSEX")


def _index_envelope(r, session, vk, now=None):
    """Freshness envelope for one stored index row, recomputed at read time."""
    cls = Q.classify(r.get("source_time"), r.get("fetch_time"), session, vk,
                     r.get("source"), now=now)
    return {
        "symbol": r.get("symbol"),
        "instrument_type": "index",
        "ltp": r.get("ltp"),
        "prev_close": r.get("prev"),
        "change": r.get("change"),
        "pct": r.get("pct"),
        "pct_bps": r.get("pct_bps"),
        "pct_display": Q.pct_display(r.get("pct")),
        "prev": r.get("prev"),
        "source": r.get("source"),
        "source_time": r.get("source_time"),
        "source_time_ist": Q.iso_ist(r.get("source_time")),
        "fetch_time": r.get("fetch_time"),
        "fetch_time_ist": Q.iso_ist(r.get("fetch_time")),
        "session": session,
        "age_sec": cls["age_sec"],
        "status": cls["status"],
        "freshness_basis": cls["freshness_basis"],
        "source_time_quality": r.get("source_time_quality"),
        "value_kind": r.get("value_kind") or vk,
        "is_live": bool(cls["status"] == "fresh" and session == "open"),
    }


def _index_for_output(k, raw, session, now):
    """Stored index row -> full read-time envelope while keeping chart fields."""
    vk = "official_close" if session == "closed" else "last_trade"
    env = _index_envelope({**(raw or {}), "symbol": k}, session, vk, now=now)
    out = {kk: vv for kk, vv in (raw or {}).items() if kk != "path"}
    out.update(env)
    out["delay"] = env.get("age_sec")
    return out


def index_quote(k, now=None):
    """Canonical quote envelope for a benchmark index (NIFTY/BANKNIFTY/SENSEX).

    Shared by /api/pulse, /api/tick, /api/sm/quote and the terminal's STATE so
    every surface reports the same ltp, change, pct, source and freshness.
    """
    with LOCK:
        raw = dict((STATE.get("indices") or {}).get(k) or {})
    session = M.market_status()
    vk = "official_close" if session == "closed" else "last_trade"
    if not raw or raw.get("ltp") is None:
        return Q.make_quote(k, None, None, source="unavailable", instrument_type="index",
                            value_kind=vk, session=session, now=now)
    env = _index_envelope(raw, session, vk, now=now)
    env["symbol"] = k
    return env


def pulse(path_points=60):
    """Small payload for the marketing site: the three indices + sector breadth.

    Same STATE the terminal reads, so the landing page can never show a different
    NIFTY than the dashboard. Paths are trimmed; `age` is server-measured so the
    page can say how old the numbers really are instead of implying they are live.
    Each index carries the full quote envelope (source, source_time, fetch_time,
    age_sec, status, is_live, freshness_basis) and each sector carries its basis.
    """
    with LOCK:
        idx = dict(STATE["indices"])
        stocks = list(STATE["stocks"].values())
        stamp = STATE["time"]
    session = M.market_status()
    value_kind = "official_close" if session == "closed" else "last_trade"
    now = Q.now_epoch()
    indices = {}
    for k in INDEX_NAMES:
        r = idx.get(k) or {}
        if r.get("ltp") is None:
            continue
        r = {**r, "symbol": k}
        env = _index_envelope(r, session, value_kind, now=now)
        env["path"] = [[int(m), Q.round_to(float(v), 3)] for m, v in (r.get("path") or [])[-path_points:]]
        env["delay"] = env["age_sec"]
        indices[k] = env
    age, age_state = _freshness(stamp)
    return {"time": stamp, "age": age, "age_state": age_state, "market": session,
            "indices": indices, "sectors": sectors_of(stocks),
            "breadth_basis": SECTOR_BASIS, "official_sector_indices": False}


def _quote_envelope(sym, ltp, prev, *, source, instrument_type, source_time, fetch_time,
                    session, quality=None, extra=None):
    """Build a legacy-compatible quote dict with the shared freshness envelope."""
    vk = "official_close" if session == "closed" else "last_trade"
    env = Q.make_quote(sym, ltp, prev, source=source, instrument_type=instrument_type,
                       value_kind=vk, source_time=source_time, fetch_time=fetch_time,
                       session=session, quality=quality)
    out = {"ltp": env["ltp"], "prev": env["prev_close"], "pct": env["pct"],
           "change": env["change"], "time": env["fetch_time"]}
    out.update(env)
    if extra:
        out.update(extra)
    return out


def quote(sym, fast=False):
    """Fresh last price of one symbol (for the pop-up chart's live candle).

    Priority during open market:
    1. DhanHQ WebSocket live tick (<5s old) when active for NIFTY/BANKNIFTY/SENSEX.
    2. NSE allIndices (official print) for NSE indices, with sub-second TTL when `fast=True`.
    3. Upstox public quote (official BSE/NSE print) for indices and all NSE equities.
    4. Yahoo Finance v8 meta as last-resort fallback.

    If every provider fails the result is an honest `unavailable` envelope.
    """
    sym = str(sym or "").upper().strip()
    session = M.market_status()
    now = Q.now_epoch()
    is_index = sym in UX.INDEX_KEYS or (sym in CHART_INDICES and not sym.endswith(".NS"))
    live_ttl = 0.4 if (fast and session in ("open", "pre-open")) else (1.0 if session == "open" else 5.0)

    # 1. DhanHQ WebSocket sub-second ticks (when Data API stream is active)
    dhan_id = DHAN_INDEX_IDS.get(sym)
    if dhan_id and session == "open":
        try:
            t = DF.get_ticks().get(dhan_id)
            if t and t.get("ltp") and now - float(t.get("ts") or 0) <= 5.0:
                with LOCK:
                    prev = ((STATE.get("indices") or {}).get(sym) or {}).get("prev")
                ts = float(t["ts"])
                return _quote_envelope(
                    sym, float(t["ltp"]), prev, source="dhan",
                    instrument_type="index", source_time=ts,
                    fetch_time=ts, session=session,
                    extra={"source_time_quality": "provider_live", "time": int(ts)})
        except Exception:
            pass

    # 2. NSE allIndices (official print for NSE indices)
    if sym in NSE.INDEX_SYMBOLS:
        try:
            q = NSE.quote(sym, ttl=live_ttl)
            if q and not (session == "open" and now - (q.get("fetch_time") or 0) > 30):
                ft = q.get("fetch_time") or now
                return _quote_envelope(
                    sym, q["last"], q.get("prev"), source="nse",
                    instrument_type="index", source_time=q.get("source_time"),
                    fetch_time=ft, session=session,
                    extra={"open": q.get("open"), "high": q.get("high"),
                           "low": q.get("low"), "source_time_quality": q.get("source_time_quality"),
                           "time": int(ft) if ft else None})
        except Exception:
            pass

    # 3. Upstox public quote (official BSE/NSE print for indices & equities)
    if sym in UX.INDEX_KEYS:
        try:
            q = UX.quote(sym, ttl=live_ttl)
            if q:
                ft = q.get("fetch_time") or q.get("time") or now
                return _quote_envelope(
                    sym, q["last"], q.get("prev"), source="upstox",
                    instrument_type="index", source_time=q.get("source_time"),
                    fetch_time=ft, session=session,
                    extra={"open": q.get("open"), "high": q.get("high"),
                           "low": q.get("low"), "source_time_quality": q.get("source_time_quality"),
                           "time": int(ft) if ft else None})
        except Exception:
            pass
    try:
        k = UX.key_for(sym)
        if k:
            q = UX.quote(k, ttl=live_ttl)
            if q:
                ft = q.get("fetch_time") or q.get("time") or now
                return _quote_envelope(
                    sym, q["last"], q.get("prev"), source="upstox",
                    instrument_type="equity", source_time=q.get("source_time"),
                    fetch_time=ft, session=session,
                    extra={"open": q.get("open"), "high": q.get("high"),
                           "low": q.get("low"), "volume": q.get("volume"),
                           "source_time_quality": q.get("source_time_quality"),
                           "time": int(ft) if ft else None})
    except Exception:
        pass

    # 4. Yahoo Finance fallback
    y = CHART_INDICES.get(sym, sym if sym.startswith("^") else sym + ".NS")
    try:
        meta = M.get_json(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(y)}?interval=1m&range=1d",
            8)["chart"]["result"][0]["meta"]
        st = meta.get("regularMarketTime")
        return _quote_envelope(
            sym, meta.get("regularMarketPrice"), meta.get("chartPreviousClose"),
            source="yahoo", instrument_type="index" if is_index else "equity",
            source_time=st, fetch_time=now, session=session,
            extra={"source_time_quality": "provider_live" if st else "unavailable",
                   "time": int(st) if st else None})
    except Exception:
        return Q.make_quote(sym, None, None, source="unavailable",
                            instrument_type="index" if is_index else "equity",
                            session=session,
                            quality=["provider_error", "no_accessible_provider"])


def _reconcile_chart_bars(df, sym, tf, q):
    """Pin Yahoo OHLCV bars to the official NSE/Upstox/Dhan print without inventing history.

    - For Sensex intraday, shifts only the latest IST session so prior days stay intact.
    - During an open session, appends the current forming bar if Yahoo lags behind the
      current IST time bucket; otherwise updates the last bar's high/low/close.
    - When the market is closed, pins only the final bar's close (never appends after-hours bars).
    """
    if df is None or len(df) == 0 or not q or q.get("ltp") is None:
        return df
    df = df.copy()
    ltp = float(q["ltp"])
    opn = Q.num(q.get("open"))
    hi = Q.num(q.get("high"))
    lo = Q.num(q.get("low"))
    session = q.get("session") or M.market_status()
    qt = Q.num(q.get("time")) or Q.now_epoch()
    q_dt = pd.Timestamp(qt, unit="s", tz="UTC")
    q_ist = q_dt.tz_convert(M.IST)
    q_day = q_ist.date()
    last_ts = df.index[-1]
    last_day = last_ts.tz_convert(M.IST).date()

    if tf == "1d":
        if session == "open" and q_day > last_day:
            new_ts = pd.Timestamp(f"{q_day.isoformat()} 03:45:00", tz="UTC")
            o_val = opn if opn is not None else ltp
            h_val = max(x for x in (hi, o_val, ltp) if x is not None)
            l_val = min(x for x in (lo, o_val, ltp) if x is not None)
            vol = float(q.get("volume") or 0.0)
            df.loc[new_ts] = [o_val, h_val, l_val, ltp, vol]
        else:
            idx_last = len(df) - 1
            if q_day == last_day and opn is not None:
                df.iloc[idx_last, df.columns.get_loc("open")] = opn
            df.iloc[idx_last, df.columns.get_loc("close")] = ltp
            cur_hi = float(df.iloc[idx_last]["high"])
            cur_lo = float(df.iloc[idx_last]["low"])
            if q_day == last_day and hi is not None:
                cur_hi = max(cur_hi, hi)
            if q_day == last_day and lo is not None:
                cur_lo = min(cur_lo, lo)
            df.iloc[idx_last, df.columns.get_loc("high")] = max(cur_hi, ltp)
            df.iloc[idx_last, df.columns.get_loc("low")] = min(cur_lo, ltp)
        return df

    # Intraday timeframes (1m, 5m, 15m, 60m)
    if sym == "SENSEX":
        ist_dates = df.index.tz_convert(M.IST).date
        mask = ist_dates == last_day
        delta = ltp - float(df["close"].iloc[-1])
        if abs(delta) > 1e-6:
            for c in ("open", "high", "low", "close"):
                df.loc[mask, c] = (df.loc[mask, c] + delta).clip(lower=0)

    sec = {"1m": 60, "5m": 300, "15m": 900, "60m": 3600}.get(tf, 300)
    off = 13500 % sec  # 09:15 IST = 03:45 UTC = 13500s
    bucket_s = int((qt - off) // sec) * sec + off
    bucket_ts = pd.Timestamp(bucket_s, unit="s", tz="UTC")
    b_ist = bucket_ts.tz_convert(M.IST)
    in_session = (b_ist.hour > 9 or (b_ist.hour == 9 and b_ist.minute >= 15)) and (
        b_ist.hour < 15 or (b_ist.hour == 15 and b_ist.minute < 30)
    )

    if session == "open" and in_session and bucket_ts > last_ts:
        df.loc[bucket_ts] = [ltp, ltp, ltp, ltp, 0.0]
    else:
        idx_last = len(df) - 1
        df.iloc[idx_last, df.columns.get_loc("close")] = ltp
        df.iloc[idx_last, df.columns.get_loc("high")] = max(float(df.iloc[idx_last]["high"]), ltp)
        df.iloc[idx_last, df.columns.get_loc("low")] = min(float(df.iloc[idx_last]["low"]), ltp)
    return df


def candles(sym, tf="5m"):
    """Raw OHLCV for `sym` (no SMC read, no extra daily request) plus meta.

    Used by the live strategy evaluator, which only needs the bars. Keeping this
    separate halves Yahoo requests and avoids the expensive smc.read pass.
    """
    sym = str(sym or "").upper().strip()
    rng = {"1m": "5d", "5m": "1mo", "15m": "60d", "60m": "2y", "1d": "5y"}[tf]
    y = CHART_INDICES.get(sym, sym if sym.startswith("^") else sym + ".NS")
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
            df = _reconcile_chart_bars(df, sym, tf, {"ltp": q["last"], "prev": q.get("prev"),
                                                     "open": q.get("open"), "high": q.get("high"),
                                                     "low": q.get("low"), "session": M.market_status()})
            meta = {**meta, "regularMarketPrice": q["last"], "chartPreviousClose": q["prev"]}
    return df, meta


def chart(sym, tf="5m"):
    sym = str(sym or "NIFTY").upper().strip()
    if tf not in ("1m", "5m", "15m", "60m", "1d"):
        tf = "5m"
    rng = {"1m": "5d", "5m": "1mo", "15m": "60d", "60m": "2y", "1d": "5y"}[tf]
    y = CHART_INDICES.get(sym, sym if sym.startswith("^") else sym + ".NS")
    try:
        d = M.get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(y)}?interval={tf}&range={rng}")["chart"]["result"][0]
    except Exception as e:
        return {"sym": sym, "tf": tf, "error": f"chart data unavailable: {type(e).__name__}: {str(e)[:100]}"}
    o = d["indicators"]["quote"][0]
    df = pd.DataFrame({k: o[k] for k in ("open", "high", "low", "close", "volume")},
                      index=pd.to_datetime(d["timestamp"], unit="s", utc=True)).dropna(subset=["open", "high", "low", "close"])
    df["volume"] = df["volume"].fillna(0)
    m = d.get("meta") or {}

    q = None
    try:
        q = quote(sym, fast=True)
    except Exception:
        q = None
    if q and q.get("ltp") is not None and len(df):
        df = _reconcile_chart_bars(df, sym, tf, q)

    daily = None
    if tf != "1d":
        try:
            daily = daily_bars(y)
        except Exception:
            pass
    rd = smc.read(df, 2 if tf in ("1m", "5m") else 3, daily) if len(df) >= 30 else None

    ltp = q.get("ltp") if (q and q.get("ltp") is not None) else m.get("regularMarketPrice")
    prev = q.get("prev") if (q and q.get("prev") is not None) else m.get("chartPreviousClose")
    ts = q.get("time") if (q and q.get("time") is not None) else m.get("regularMarketTime")
    return {
        "sym": sym,
        "tf": tf,
        "ltp": _r2(ltp, 2),
        "prev": _r2(prev, 2),
        "time": ts,
        "source": (q or {}).get("source") or "yahoo",
        "status": (q or {}).get("status") or ("closed" if M.market_status() == "closed" else "fresh"),
        "session": (q or {}).get("session") or M.market_status(),
        "age_sec": (q or {}).get("age_sec"),
        "is_live": bool((q or {}).get("is_live")),
        "fetch_time": (q or {}).get("fetch_time"),
        "candles": [
            {
                "time": int(t.timestamp()),
                "open": _r2(float(r.open), 2),
                "high": _r2(float(r.high), 2),
                "low": _r2(float(r.low), 2),
                "close": _r2(float(r.close), 2),
                "volume": int(r.volume) if pd.notna(r.volume) else 0,
            }
            for t, r in df.iterrows()
        ],
        "read": rd,
    }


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
            every = 4 if live and not slow else 60 if live else 60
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
        time.sleep(0.5 if M.is_open() else 30)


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


def _apply_fast_index_quotes(nse_map, ux_map):
    """Merge fresh official NSE/Upstox index quotes directly into STATE without waiting for Yahoo."""
    session = M.market_status()
    vk = "official_close" if session == "closed" else "last_trade"
    now = time.time()
    changed = False
    with LOCK:
        if not STATE.get("indices"):
            return False
        for k in INDEX_NAMES:
            cur = dict((STATE["indices"].get(k)) or {})
            if not cur:
                continue
            q = nse_map.get(k) if k in NSE.INDEX_SYMBOLS else None
            src = "nse"
            if not (q and q.get("last") and not (session == "open" and now - (q.get("fetch_time") or 0) > 30)):
                q = ux_map.get(k)
                src = "upstox"
            if not (q and q.get("last")):
                continue
            ltp = float(q["last"])
            prev = q.get("prev") or cur.get("prev")
            ft = q.get("fetch_time") or q.get("time") or now
            st = q.get("source_time")
            pct = Q.pct_change(ltp, prev) if prev else cur.get("pct")
            chg = Q.change(ltp, prev) if prev else cur.get("change")
            cls = Q.classify(st, ft, session, vk, src, now=now)
            opn = q.get("open")
            from_open = Q.round_to((ltp / opn - 1) * 100, 2) if opn else cur.get("from_open")
            cur.update({
                "ltp": Q.round_to(ltp, 2),
                "prev": Q.round_to(prev, 4) if prev else None,
                "change": Q.round_to(chg, 4) if chg is not None else cur.get("change"),
                "pct": Q.round_to(pct, 6) if pct is not None else cur.get("pct"),
                "pct_bps": Q.round_to(Q.signed_bps(pct), 3) if pct is not None else cur.get("pct_bps"),
                "from_open": from_open,
                "source": src,
                "source_time": Q.iso_utc(st),
                "fetch_time": Q.iso_utc(ft),
                "session": session,
                "value_kind": vk,
                "age_sec": cls["age_sec"],
                "status": cls["status"],
                "freshness_basis": cls["freshness_basis"],
                "source_time_quality": q.get("source_time_quality") or "unavailable",
                "is_live": bool(cls["status"] == "fresh" and session == "open"),
                "delay": cls["age_sec"],
            })
            STATE["indices"][k] = cur
            changed = True
        if changed:
            STATE["time"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if changed:
        _notify_update()
    return changed


def fast_lane(log=print):
    """Re-quote indices + open positions on a sub-second open-market cadence.

    The rolling universe window cycles ~2,400 names in ~72 s, so any single stock
    can be a minute old. This lane keeps indices + open positions fresh and merges
    official NSE/Upstox prints directly into STATE so /api/pulse and /api/stream/pulse
    reflect every fresh print in milliseconds.
    """
    pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="fast-lane")
    while True:
        try:
            syms = fast_syms()
            idx_syms = [s for s in syms if s in INDICES or s in ("FINNIFTY", "MIDCPNIFTY")]
            eq = [s for s in syms if s not in INDICES and s not in ("FINNIFTY", "MIDCPNIFTY")]

            def _fetch_nse():
                try:
                    return NSE.indices() or {}
                except Exception:
                    return {}

            def _fetch_ux(sym):
                try:
                    return sym, UX.quote(sym, ttl=0)
                except Exception:
                    return sym, None

            f_nse = pool.submit(_fetch_nse)
            f_ux = [pool.submit(_fetch_ux, s) for s in idx_syms]
            f_eq = pool.submit(UX.quotes, eq) if eq else None
            nse_map = f_nse.result()
            ux_map = {}
            for fut in f_ux:
                s, q = fut.result()
                if q:
                    ux_map[s] = q
            if f_eq is not None:
                try:
                    f_eq.result()
                except Exception:
                    pass
            if nse_map or ux_map:
                _apply_fast_index_quotes(nse_map, ux_map)
            time.sleep(0.5 if M.is_open() else 20)
        except Exception as e:
            log(f"fast lane: {e}")
            time.sleep(5)
