"""Rule-based sentiment and "who does this affect" tagging for market headlines.

This reads **headlines only** and scores them with a finance lexicon (negation and
intensity aware), then resolves the companies, sectors and macro drivers the headline
names. It is a filter, not a verdict: it cannot read the article body, sarcasm, or the
difference between "profit falls" and "profit falls less than feared".

Every item returns why it scored the way it did, so nothing is hidden.
"""
from __future__ import annotations

import html
import json
import re
import time
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

TTL = 120.0
_cache: dict = {"at": 0.0, "key": None, "payload": None}

# --------------------------------------------------------------------------- lexicon
# (term, weight). Longer phrases are matched first so "rate cut" beats "cut".
POSITIVE = [
    ("record high", 3), ("all-time high", 3), ("all time high", 3), ("52-week high", 2),
    ("new high", 2), ("hits high", 2), ("lifetime high", 3),
    ("beats estimates", 3), ("beat estimates", 3), ("tops estimates", 3), ("beats forecast", 2),
    ("profit rises", 2), ("profit jumps", 3), ("profit up", 2), ("profit growth", 1),
    ("loss narrows", 2), ("narrows loss", 2), ("reduces loss", 2),
    ("raises guidance", 3), ("raises forecast", 2), ("guidance raise", 3),
    ("order win", 3), ("wins order", 3), ("bags order", 3), ("order book", 1),
    ("rate cut", 3), ("cuts rates", 3), ("repo cut", 3), ("cuts repo", 3),
    ("fii buying", 3), ("fii inflow", 3), ("inflows", 2), ("inflow", 2),
    ("stimulus", 3), ("subsidy", 2), ("relief", 2), ("bailout", 2),
    ("dividend", 1), ("buyback", 2), ("stock split", 1), ("bonus issue", 1),
    ("upgrade", 2), ("upgrades", 2), ("upgraded", 2),
    ("outperform", 2), ("outperforms", 2), ("outperformer", 2),
    ("turnaround", 2), ("recovery", 2), ("rebound", 2), ("rebounds", 2),
    ("surge", 3), ("surges", 3), ("soar", 3), ("soars", 3), ("soared", 3),
    ("skyrocket", 3), ("skyrockets", 3), ("zoom", 2), ("zooms", 2),
    ("rally", 2), ("rallies", 2), ("rallied", 2), ("leaps", 2), ("leap", 2),
    ("jump", 2), ("jumps", 2), ("jumped", 2), ("climb", 1), ("climbs", 1), ("climbed", 1),
    ("gain", 1), ("gains", 1), ("gained", 1), ("rise", 1), ("rises", 1), ("rose", 1),
    ("advance", 1), ("advances", 1), ("appreciate", 1), ("strengthens", 1),
    ("boost", 2), ("boosts", 2), ("cheer", 2), ("cheers", 2), ("upbeat", 2),
    ("optimistic", 1), ("confident", 1), ("resilient", 1), ("robust", 1),
    ("strong", 1), ("healthy", 1), ("expansion", 1), ("expands", 1),
    ("wins", 2), ("win", 2), ("bags", 2), ("secures", 1), ("approval", 2),
    ("approved", 2), ("clearance", 1), ("partnership", 1), ("tie-up", 1),
    ("joint venture", 1), ("collaboration", 1), ("hikes stake", 2), ("stake buy", 1),
    ("demand", 1), ("strong demand", 2), ("momentum", 1), ("positive", 1),
    ("profit", 0.5), ("revenue growth", 1), ("margin expansion", 2),
    # market direction (bare "higher"/"lower" is too ambiguous to score alone)
    ("ends higher", 2), ("end higher", 2), ("closes higher", 2), ("close higher", 2),
    ("settles higher", 2), ("opens higher", 1.5), ("trade higher", 1.5), ("trades higher", 1.5),
    ("points higher", 2.5), ("ends in green", 2), ("ends in the green", 2), ("gains over", 1.5),
    ("rupee strengthens", 2), ("rupee gains", 2), ("rupee appreciates", 2), ("rupee recovers", 1.5),
]

NEGATIVE = [
    ("record low", 3), ("all-time low", 3), ("all time low", 3), ("52-week low", 2),
    ("new low", 2), ("hits low", 2), ("lifetime low", 3),
    ("misses estimates", 3), ("missed estimates", 3), ("misses forecast", 2),
    ("loss widens", 3), ("widens loss", 3), ("net loss", 3), ("posts loss", 2),
    ("profit falls", 2), ("profit drops", 2), ("profit declines", 2), ("profit slumps", 3),
    ("rate hike", 3), ("hikes rates", 3), ("repo hike", 3), ("hikes repo", 3),
    ("fii selling", 3), ("fii outflow", 3), ("outflows", 2), ("outflow", 2),
    ("downgrade", 2), ("downgrades", 2), ("downgraded", 2),
    ("underperform", 2), ("underperforms", 2), ("underperformer", 2),
    ("slump", 3), ("slumps", 3), ("plunge", 3), ("plunges", 3), ("plunged", 3),
    ("crash", 3), ("crashes", 3), ("tumble", 3), ("tumbles", 3), ("sink", 2), ("sinks", 2),
    ("slide", 2), ("slides", 2), ("slips", 1), ("slipped", 1), ("sheds", 1),
    ("selloff", 3), ("sell-off", 3), ("offload", 2),
    ("fall", 1), ("falls", 1), ("fell", 1), ("falling", 1), ("drop", 1), ("drops", 1),
    ("dropped", 1), ("decline", 1), ("declines", 1), ("declined", 1), ("down", 0.5),
    ("loss", 1.5), ("losses", 1.5), ("weak", 1), ("weakness", 2), ("sluggish", 2),
    ("subdued", 2), ("dull", 1), ("disappointing", 2), ("disappoints", 2),
    ("layoff", 2), ("layoffs", 2), ("job cuts", 2),
    ("probe", 2), ("investigation", 2), ("raid", 2), ("raids", 2),
    ("fraud", 3), ("scam", 3), ("misappropriation", 2), ("embezzlement", 3),
    ("penalty", 2), ("fined", 2), ("lawsuit", 2), ("litigation", 1),
    ("default", 3), ("insolvency", 3), ("bankruptcy", 3),
    ("recall", 2), ("ban", 2), ("banned", 2), ("halt", 2), ("halted", 2), ("suspended", 2),
    ("resign", 2), ("resigns", 2), ("resignation", 2), ("steps down", 2),
    ("warning", 2), ("warns", 2), ("concern", 1), ("concerns", 1),
    ("worry", 1), ("worries", 1), ("fear", 1), ("fears", 1),
    ("headwind", 2), ("headwinds", 2), ("pressure", 1), ("pressured", 1),
    ("inflation", 1), ("inflation rises", 2), ("price hike", 1), ("costlier", 1),
    ("tariff", 2), ("tariffs", 2), ("duty hike", 2), ("import duty", 1),
    ("delay", 1), ("delays", 1), ("delayed", 1), ("cancel", 2), ("cancels", 2),
    ("shrink", 1), ("shrinks", 1), ("contraction", 2), ("drag", 1), ("drags", 1),
    ("hurt", 1), ("hurts", 1), ("bearish", 2), ("pessimistic", 2), ("negative", 1),
    ("worst", 2), ("sell", 1), ("cut", 1), ("cuts", 1), ("slash", 2), ("slashes", 2),
    # market direction
    ("ends lower", 2), ("end lower", 2), ("closes lower", 2), ("close lower", 2),
    ("settles lower", 2), ("opens lower", 1.5), ("trade lower", 1.5), ("trades lower", 1.5),
    ("points lower", 2.5), ("ends in red", 2), ("ends in the red", 2), ("slips below", 1.5),
    ("rupee weakens", 2), ("rupee falls", 2), ("rupee slips", 2), ("rupee depreciates", 2),
    ("rupee hits record low", 3), ("rupee at record low", 3),
]

NEGATORS = {"not", "no", "never", "without", "fails", "fail", "failed", "denies",
            "denied", "unlikely", "unable", "lacks", "lack", "absent", "hardly", "barely"}
INTENSIFIERS = {"sharply", "steeply", "massive", "massively", "huge", "hugely",
                "significantly", "deeply"}

_TERMS = sorted(
    [(t, +1, w) for t, w in POSITIVE] + [(t, -1, w) for t, w in NEGATIVE],
    key=lambda x: len(x[0]), reverse=True)
_RX = {t: re.compile(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", re.I)
       for t, _, _ in _TERMS}

POS_THRESHOLD = 2.0
NEG_THRESHOLD = -2.0

# --------------------------------------------------------------------------- entities
ALIASES = {
    "reliance": "RELIANCE", "ril": "RELIANCE", "infosys": "INFY", "tcs": "TCS",
    "wipro": "WIPRO", "hcl tech": "HCLTECH", "hcltech": "HCLTECH",
    "hdfc bank": "HDFCBANK", "icici bank": "ICICIBANK", "sbi": "SBIN",
    "state bank": "SBIN", "axis bank": "AXISBANK", "kotak": "KOTAKBANK",
    "bajaj finance": "BAJFINANCE", "l&t": "LT", "larsen": "LT", "m&m": "M&M",
    "mahindra": "M&M", "maruti": "MARUTI", "tata motors": "TATAMOTORS",
    "tata steel": "TATASTEEL", "tata power": "TATAPOWER", "tata consultancy": "TCS",
    "adani enterprises": "ADANIENT", "adani ports": "ADANIPORTS", "adani green": "ADANIGREEN",
    "adani power": "ADANIPOWER", "ongc": "ONGC", "ntpc": "NTPC", "coal india": "COALINDIA",
    "ioc": "IOC", "bpcl": "BPCL", "hpcl": "HPCL", "gail": "GAIL", "vedanta": "VEDL",
    "hindalco": "HINDALCO", "jsw steel": "JSWSTEEL", "sail": "SAIL", "dlf": "DLF",
    "godrej properties": "GODREJPROP", "lodha": "LODHA", "prestige": "PRESTIGE",
    "irctc": "IRCTC", "irfc": "IRFC", "rvnl": "RVNL", "hal": "HAL", "bel": "BEL",
    "bhel": "BHEL", "siemens": "SIEMENS", "dixon": "DIXON", "voltas": "VOLTAS",
    "havells": "HAVELLS", "titan": "TITAN", "nestle": "NESTLEIND", "britannia": "BRITANNIA",
    "dabur": "DABUR", "marico": "MARICO", "pidilite": "PIDILITIND",
    "asian paints": "ASIANPAINT", "ultratech": "ULTRACEMCO", "ambuja": "AMBUJACEM",
    "indigo": "INDIGO", "apollo hospitals": "APOLLOHOSP", "max healthcare": "MAXHEALTH",
    "divis": "DIVISLAB", "lupin": "LUPIN", "aurobindo": "AUROPHARMA", "biocon": "BIOCON",
    "cipla": "CIPLA", "zydus": "ZYDUSLIFE", "sun pharma": "SUNPHARMA",
    "dr reddy": "DRREDDY", "airtel": "BHARTIARTL", "bharti airtel": "BHARTIARTL",
    "jio": "RELIANCE", "paytm": "PAYTM", "zomato": "ZOMATO", "nykaa": "NYKAA",
    "swiggy": "SWIGGY", "ircon": "IRCON", "concor": "CONCOR", "beml": "BEML",
    "titagarh": "TITAGARH", "polycab": "POLYCAB", "cummins": "CUMMINSIND",
}

SECTOR_PATTERNS = {
    "Information Technology": r"\b(it sector|it stocks?|it services?|software|tech sector|technology sector|tech stocks?|saas)\b",
    "Financial Services": r"\b(banks?|banking|nbfc|lenders?|financials?|fintech|microfinance|insurance)\b",
    "Fast Moving Consumer Goods": r"\b(fmcg|consumer goods|staples)\b",
    "Automobile and Auto Components": r"\b(auto|autos|automobile|car makers?|two-wheelers?|ev makers?)\b",
    "Metals & Mining": r"\b(metals?|steel|aluminium|aluminum|copper|mining|iron ore)\b",
    "Realty": r"\b(realty|real estate|property|housing)\b",
    "Oil Gas & Consumable Fuels": r"\b(oil|gas|refiners?|omcs?|petrol|diesel|lng)\b",
    "Power": r"\b(power|electricity|discoms?|renewables?|solar)\b",
    "Healthcare": r"\b(healthcare|hospitals?|diagnostics?|pharma|pharmaceuticals?|usfda)\b",
    "Chemicals": r"\b(chemicals?|specialty chem|agrochemicals?)\b",
    "Construction Materials": r"\b(cement)\b",
    "Construction": r"\b(infra|infrastructure|construction|epc)\b",
    "Telecommunication": r"\b(telecom|spectrum|arpu)\b",
    "Consumer Durables": r"\b(durables?|appliances?|ac makers?)\b",
    "Media Entertainment & Publication": r"\b(media|ott|broadcast|box office)\b",
    "Textiles": r"\b(textiles?|apparel|garments?)\b",
    "Capital Goods": r"\b(capital goods|engineering|equipment makers?)\b",
    "Consumer Services": r"\b(qsr|restaurants?|hotels?|aviation|airlines?|travel)\b",
    "Diversified": r"\b(conglomerate)\b",
}

FRIENDLY = {
    "Information Technology": "IT",
    "Financial Services": "Banks / Financials",
    "Fast Moving Consumer Goods": "FMCG",
    "Automobile and Auto Components": "Autos",
    "Metals & Mining": "Metals",
    "Oil Gas & Consumable Fuels": "Oil & Gas",
    "Construction Materials": "Cement",
    "Consumer Durables": "Durables",
    "Media Entertainment & Publication": "Media",
    "Telecommunication": "Telecom",
    "Capital Goods": "Capital Goods",
    "Consumer Services": "Consumer Services",
    "Healthcare": "Healthcare",
    "Realty": "Realty",
    "Power": "Power",
    "Chemicals": "Chemicals",
    "Textiles": "Textiles",
    "Construction": "Infra",
    "Services": "Services",
    "Diversified": "Diversified",
}

# macro driver: good/bad patterns are directions *for India*, not for the asset.
MACRO_RULES = [
    {"name": "Crude oil", "rx": r"\b(crude|brent|wti|oil prices?|opec|petroleum)\b",
     "good": r"\b(fall|falls|fell|drop|drops|slide|slides|decline|declines|ease|eases|lower|slump|plunge|soften)\b",
     "bad": r"\b(rise|rises|rose|surge|surges|jump|jumps|soar|soars|higher|climb|climbs|spike|spikes|above)\b",
     "why": "India imports ~85% of its crude, so costlier oil widens the CAD, weakens the rupee and squeezes OMCs, paints and tyres."},
    {"name": "Rupee", "rx": r"\b(rupee|inr)\b",
     "good": r"\b(strengthen|strengthens|gains?|appreciat\w*|recovers?)\b",
     "bad": r"\b(fall|falls|fell|slip|slips|weak|weakens?|depreciat\w*|record low)\b",
     "why": "A weaker rupee raises import costs and pressures FII flows, though it helps IT and pharma exporters."},
    {"name": "Interest rates", "rx": r"\b(repo rate|interest rates?|rbi policy|mpc)\b",
     "good": r"\b(cut|cuts|pause|dovish|eases?)\b",
     "bad": r"\b(hike|hikes|hawkish|tighten\w*)\b",
     "why": "Lower rates lift banks, realty and autos; hikes do the opposite."},
    {"name": "Inflation", "rx": r"\b(inflation|cpi|wpi)\b",
     "good": r"\b(ease|eases|cools?|falls?|declines?|softens?)\b",
     "bad": r"\b(rises?|heats?|spikes?|accelerat\w*|sticky|high)\b",
     "why": "Sticky inflation keeps the RBI hawkish and squeezes household demand."},
    {"name": "FII flows", "rx": r"\b(fii|fpi|foreign investors?|foreign funds?)\b",
     "good": r"\b(buy|buys|buying|inflow|inflows|net buyers?)\b",
     "bad": r"\b(sell|sells|selling|outflow|outflows|net sellers?)\b",
     "why": "FIIs are the marginal buyer of large caps; outflows pressure the index and the rupee."},
    {"name": "US Fed", "rx": r"\b(fed|federal reserve|fomc)\b",
     "good": r"\b(cut|cuts|pause|dovish)\b",
     "bad": r"\b(hike|hikes|hawkish|tighten\w*)\b",
     "why": "A hawkish Fed pulls money out of emerging markets, India included."},
    {"name": "Tariffs / duties", "rx": r"\b(tariff|tariffs|import duty|export duty|customs duty)\b",
     "good": r"\b(cut|cuts|scrapped?|removed?|reduced?)\b",
     "bad": r"\b(hike|hikes|impose|imposes|raise|raises|levy)\b",
     "why": "Higher duties raise input costs for users but shield domestic producers; the sign depends on who is named."},
    {"name": "GDP / growth", "rx": r"\b(gdp|economic growth|gva)\b",
     "good": r"\b(accelerat\w*|beats?|expands?|growth|upgrade)\b",
     "bad": r"\b(slows?|contracts?|misses?|shrink\w*|downgrade)\b",
     "why": "Growth upgrades lift the whole market's earnings base; downgrades compress it."},
    {"name": "Monsoon", "rx": r"\b(monsoon|rainfall|kharif)\b",
     "good": r"\b(above normal|good rains?|surplus|bountiful)\b",
     "bad": r"\b(deficit|weak|poor|below normal|drought)\b",
     "why": "A good monsoon supports rural demand, FMCG, two-wheelers and tractors."},
    {"name": "Budget / stimulus", "rx": r"\b(budget|fiscal stimulus|stimulus|capital expenditure|capex)\b",
     "good": r"\b(boost|boosts|stimulus|spending|hike in capex|relief)\b",
     "bad": r"\b(fiscal deficit|populist|borrowing|shortfall)\b",
     "why": "Spending supports demand; a wide deficit pressures yields and the rupee."},
]

_SECTOR_RX = {k: re.compile(v, re.I) for k, v in SECTOR_PATTERNS.items()}
_MACRO_RX = [(r, re.compile(r["rx"], re.I), re.compile(r["good"], re.I),
              re.compile(r["bad"], re.I)) for r in MACRO_RULES]

_cls_cache: dict = {"at": 0.0, "cls": {}, "company_rx": None, "company_map": {},
                    "sym_rx": None}


def _cls() -> dict:
    p = DATA / "classification.json"
    try:
        stamp = p.stat().st_mtime
    except OSError:
        return {}
    if _cls_cache["at"] != stamp:
        try:
            _cls_cache["cls"] = json.loads(p.read_text())
        except Exception:
            return _cls_cache["cls"]
        _cls_cache["at"] = stamp
        _cls_cache["company_rx"] = None
    return _cls_cache["cls"]


def _clean_name(name: str) -> str:
    s = re.sub(r"\b(limited|ltd|corporation|corp|company|co|plc|holdings|industries|"
               r"enterprises|india|and)\b", " ", name, flags=re.I)
    s = re.sub(r"[^A-Za-z0-9& ]", " ", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def _companies():
    cls = _cls()
    if _cls_cache["company_rx"] is not None:
        return _cls_cache["company_rx"], _cls_cache["company_map"], _cls_cache["sym_rx"]

    mapping: dict = {}
    for sym, v in cls.items():
        name = (v.get("name") or "").strip()
        if not name:
            continue
        key = _clean_name(name)
        if len(key) >= 4:
            mapping.setdefault(key, (sym, name, v.get("sector") or v.get("macro")))
    for alias, sym in ALIASES.items():
        v = cls.get(sym) or {}
        mapping.setdefault(alias, (sym, v.get("name") or alias.upper(),
                                   v.get("sector") or v.get("macro")))

    alternation = "|".join(re.escape(k) for k in sorted(mapping, key=len, reverse=True))
    company_rx = re.compile(r"(?<![a-z0-9])(?:" + alternation + r")(?![a-z0-9])", re.I) if mapping else None

    syms = [s for s in cls if len(s) >= 4 and s.isalnum()]
    sym_rx = re.compile(r"\b(" + "|".join(sorted(syms, key=len, reverse=True)) + r")\b") if syms else None

    _cls_cache.update(company_rx=company_rx, company_map=mapping, sym_rx=sym_rx)
    return company_rx, mapping, sym_rx


# --------------------------------------------------------------------------- scoring
def _modifiers(text_low: str, start: int):
    pre = text_low[max(0, start - 44):start]
    pre = re.split(r"[.;:!?]| but ", pre)[-1]
    words = re.findall(r"[a-z']+", pre)[-4:]
    negated = any(w in NEGATORS for w in words)
    intense = any(w in INTENSIFIERS for w in words[-2:])
    return negated, intense


def _score(title: str):
    low = " " + title.lower() + " "
    spans, hits, score = [], [], 0.0
    for term, sign, weight in _TERMS:
        for m in _RX[term].finditer(low):
            a, b = m.span()
            if any(a < e and b > s for s, e in spans):
                continue
            spans.append((a, b))
            negated, intense = _modifiers(low, a)
            mag = weight * (1.4 if intense else 1.0) * (0.8 if negated else 1.0)
            if negated:
                sign = -sign
            score += sign * mag
            hits.append({"term": term, "sign": sign, "weight": round(mag, 2)})
    return round(score, 2), hits


def _macro_dirs(text: str):
    """Macro drivers named in the text, with the direction each implies *for India*."""
    low = text.lower()
    out = []
    for rule, rx, good, bad in _MACRO_RX:
        if not rx.search(low):
            continue
        sign = +1 if good.search(low) else -1 if bad.search(low) else 0
        if sign:
            out.append((rule["name"], sign, rule["why"]))
    return out


_CLAUSE_SPLIT = re.compile(r"[;:—–|]|\s-\s")


def _clause_bounds(text: str):
    bounds, start = [], 0
    for m in _CLAUSE_SPLIT.finditer(text):
        bounds.append((start, m.start()))
        start = m.end()
    bounds.append((start, len(text)))
    return bounds


def _clause_direction(text: str, bounds, pos: int, default: str) -> str:
    """Direction of the clause the mention sits in, so 'IT stocks down' is not read bullish."""
    for a, b in bounds:
        if a <= pos < b:
            score, _ = _score(text[a:b])
            if score > 0:
                return "positive"
            if score < 0:
                return "negative"
            break
    return default


def _entities(text: str, direction: str):
    out, seen = [], set()
    bounds = _clause_bounds(text)

    company_rx, mapping, sym_rx = _companies()
    found = []
    if company_rx is not None:
        for m in company_rx.finditer(text):
            meta = mapping.get(m.group(0).lower())
            if meta:
                found.append((m.start(), meta))
    if sym_rx is not None:
        for m in sym_rx.finditer(text):
            sym = m.group(1)
            v = _cls().get(sym) or {}
            found.append((m.start(), (sym, v.get("name") or sym,
                                      v.get("sector") or v.get("macro"))))
    found.sort(key=lambda x: x[0])
    for pos, (sym, name, sector) in found:
        key = ("stock", sym)
        if key in seen:
            continue
        seen.add(key)
        d = _clause_direction(text, bounds, pos, direction)
        out.append({"kind": "stock", "name": name, "symbol": sym,
                    "sector": FRIENDLY.get(sector, sector) if sector else None,
                    "direction": d})
        if sector:
            label = FRIENDLY.get(sector, sector)
            if ("sector", label) not in seen:
                seen.add(("sector", label))
                out.append({"kind": "sector", "name": label, "direction": d})
        if len([x for x in out if x["kind"] == "stock"]) >= 4:
            break

    low = text.lower()
    for sector, rx in _SECTOR_RX.items():
        m = rx.search(low)
        if m:
            label = FRIENDLY.get(sector, sector)
            if ("sector", label) not in seen:
                seen.add(("sector", label))
                out.append({"kind": "sector", "name": label,
                            "direction": _clause_direction(text, bounds, m.start(), direction)})

    for name, sign, why in _macro_dirs(text):
        if ("macro", name) not in seen:
            seen.add(("macro", name))
            out.append({"kind": "macro", "name": name,
                        "direction": "positive" if sign > 0 else "negative",
                        "why": why})
    return out


def analyse_item(it: dict) -> dict:
    title = html.unescape((it.get("title") or "").strip())
    score, hits = _score(title)
    question = title.endswith("?")
    sentiment = ("positive" if score >= POS_THRESHOLD
                 else "negative" if score <= NEG_THRESHOLD else "neutral")
    strength = ("strong" if abs(score) >= 4 else "moderate" if abs(score) >= 2 else "weak")
    if question:                      # a question is not a statement of fact
        sentiment, strength = "neutral", "weak"
    entities = _entities(title, sentiment)
    if not entities:
        entities = [{"kind": "market", "name": "Market-wide", "direction": sentiment}]
    macros = _macro_dirs(title)
    if macros:                        # crude up can be good for oil, bad for India
        total = sum(sign for _, sign, _ in macros)
        india = "positive" if total > 0 else "negative" if total < 0 else "neutral"
    else:
        india = sentiment
    reasons = [h["term"] for h in sorted(hits, key=lambda h: -h["weight"])[:5]]
    return {
        "title": title,
        "source": it.get("source") or "",
        "link": it.get("link") or "",
        "time": it.get("time") or "",
        "tag": it.get("tag") or "NEWS",
        "sentiment": sentiment,
        "score": score,
        "strength": strength,
        "india": india,
        "question": question,
        "for": entities,
        "reasons": reasons,
    }


def _label(net: float) -> str:
    if net >= 25:
        return "POSITIVE"
    if net >= 8:
        return "MILDLY POSITIVE"
    if net > -8:
        return "MIXED"
    if net > -25:
        return "MILDLY NEGATIVE"
    return "NEGATIVE"


def analyse(items: list) -> dict:
    items = items or []
    key = tuple((i.get("title"), i.get("time")) for i in items)
    now = time.time()
    if (_cache["payload"] and _cache["key"] == key
            and now - _cache["at"] < TTL):
        return _cache["payload"]

    rows = [analyse_item(i) for i in items]
    pos = sum(1 for r in rows if r["sentiment"] == "positive")
    neg = sum(1 for r in rows if r["sentiment"] == "negative")
    neu = len(rows) - pos - neg
    total = sum(r["score"] for r in rows)
    net = round(max(-100.0, min(100.0, 100.0 * total / (5.0 * len(rows)))), 1) if rows else 0.0

    i_pos = sum(1 for r in rows if r["india"] == "positive")
    i_neg = sum(1 for r in rows if r["india"] == "negative")
    i_neu = len(rows) - i_pos - i_neg
    i_total = sum({"positive": 1, "negative": -1, "neutral": 0}[r["india"]] for r in rows)
    india_net = round(100.0 * i_total / len(rows), 1) if rows else 0.0

    sectors: dict = {}
    for r in rows:
        counted = set()
        for e in r["for"]:
            name = None
            if e["kind"] == "sector":
                name = e["name"]
            elif e["kind"] == "stock" and e.get("sector"):
                name = e["sector"]
            if not name or name in counted:
                continue
            counted.add(name)
            s = sectors.setdefault(name, {"name": name, "positive": 0,
                                          "negative": 0, "neutral": 0})
            s[e["direction"] if e["direction"] in ("positive", "negative", "neutral") else "neutral"] += 1

    sector_rows = []
    for s in sectors.values():
        s["net"] = s["positive"] - s["negative"]
        sector_rows.append(s)
    sector_rows.sort(key=lambda s: (-abs(s["net"]), -(s["positive"] + s["negative"])))

    payload = {
        "as_of": now,
        "items": rows,
        "summary": {
            "total": len(rows), "positive": pos, "negative": neg, "neutral": neu,
            "net": net, "label": _label(net),
            "india": {"positive": i_pos, "negative": i_neg, "neutral": i_neu,
                      "net": india_net, "label": _label(india_net)},
            "top_positive": sorted([r for r in rows if r["sentiment"] == "positive"],
                                   key=lambda r: -r["score"])[:3],
            "top_negative": sorted([r for r in rows if r["sentiment"] == "negative"],
                                   key=lambda r: r["score"])[:3],
            "sectors": sector_rows[:10],
        },
        "note": ("Rule-based keyword scoring on headlines only. It cannot read the article body, "
                 "sarcasm, or context like 'falls less than feared'. Treat the label as a filter, "
                 "not a verdict; the matched words and affected names are shown so you can judge."),
    }
    _cache.update(at=now, key=key, payload=payload)
    return payload
