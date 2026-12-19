"""Multi-broker live order placement — opt-in, off by default, audited.

One normalized order shape drives four broker adapters (Dhan, Zerodha
Kite, Upstox, Angel One SmartAPI). Paper trading remains the default
everywhere; real orders are possible only when the server-side kill
switch is enabled:

* ``BML_LIVE_TRADING=0`` (default) — ``place()`` refuses every order.
* ``BML_LIVE_TRADING=1`` — orders allowed with the UI confirm checkbox.
* ``BML_LIVE_TRADING=2`` — orders additionally require the caller to send
  ``confirm="PLACE LIVE ORDER"`` (typed confirmation, checked server-side).

Credentials live server-side only (``.env`` plus short-lived OAuth session
tokens in ``data/broker_sessions.json``); they are never sent to the
browser and never written to the audit log. Every attempt — success or
failure — is appended to ``data/broker_orders_audit.jsonl``.

Note (SEBI retail-algo framework): broker trading APIs generally require
the account's public IP to be whitelisted with the broker (static IP).
Tokens for Kite/Upstox/Angel expire roughly daily and must be refreshed
via the login helpers exposed in app.py.

Instruments: equities (NSE/BSE, CNC/intraday) plus futures/options
(underlying + expiry + strike + CE/PE). Symbol -> instrument resolution
uses each broker's scrip master (cached under data/); an explicit
``instrument_token`` in the order always wins as an escape hatch.
"""

import base64
import csv
import gzip
import hashlib
import hmac
import io
import json
import os
import re
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import breakers as B
from . import dhan_feed as DF
from . import upstox as UX

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)
SESSIONS_FILE = DATA / "broker_sessions.json"
AUDIT_FILE = DATA / "broker_orders_audit.jsonl"
CONFIRM_PHRASE = "PLACE LIVE ORDER"


class BrokerError(RuntimeError):
    """Broker rejected the order or the call failed; safe to show the user."""


class LiveDisabled(BrokerError):
    pass


class ConfirmRequired(BrokerError):
    pass


def _load_env():
    p = ROOT / ".env"
    try:
        lines = p.read_text().splitlines()
    except Exception:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def _env(name, default=""):
    _load_env()
    return (os.environ.get(name) or default).strip()


def live_mode() -> int:
    """0 = off (default), 1 = confirm checkbox, 2 = typed confirmation."""
    try:
        return min(2, max(0, int(float(_env("BML_LIVE_TRADING", "0") or 0))))
    except (TypeError, ValueError):
        return 0


# --------------------------------------------------------------------- http
def _http_json(provider, method, url, headers=None, body=None, form=None, timeout=15):
    """JSON request guarded by the shared breaker; one outcome per call."""
    if not B.allow(provider):
        raise BrokerError(f"{provider} temporarily backed off for {int(B.retry_after(provider))}s")
    hdrs = dict(headers or {})
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
    elif body is not None:
        data = json.dumps(body).encode()
        hdrs.setdefault("Content-Type", "application/json")
    hdrs.setdefault("Accept", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            out = json.loads(resp.read().decode("utf-8", "ignore") or "{}")
    except urllib.error.HTTPError as e:
        retry = 120.0 if e.code == 429 else (300.0 if e.code in (401, 403) else None)
        B.record(provider, False, retry_after_sec=retry, error=f"HTTP {e.code}")
        detail = ""
        try:
            detail = e.read().decode(errors="ignore")[:200]
        except Exception:
            pass
        raise BrokerError(f"{provider} HTTP {e.code}" + (f": {detail}" if detail else "")) from e
    except Exception as e:
        B.record(provider, False, error=type(e).__name__)
        raise BrokerError(f"{provider} request failed: {type(e).__name__}") from e
    B.record(provider, True)
    return out


def _http_bytes(url, headers=None, timeout=60):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


# ------------------------------------------------------------------ sessions
def _sessions():
    try:
        return json.loads(SESSIONS_FILE.read_text())
    except Exception:
        return {}


def _save_session(key, values):
    all_s = _sessions()
    all_s[key] = {**values, "ts": time.time()}
    tmp = SESSIONS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(all_s))
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    tmp.replace(SESSIONS_FILE)


def _token(key, *env_names):
    sess = _sessions().get(key) or {}
    for field in ("access_token", "token", "jwt"):
        if sess.get(field):
            return sess[field]
    for name in env_names:
        v = _env(name)
        if v:
            return v
    return ""


# ------------------------------------------------------------------ ordering
def mode_label(mode):
    return {0: "off", 1: "confirm", 2: "typed-confirm"}[mode]


def validate_order(o):
    """Normalize + validate one order. Raises ValueError with a user-safe msg."""
    if not isinstance(o, dict):
        raise ValueError("order must be an object")
    sym = str(o.get("symbol") or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9&.\- ]{1,32}", sym or ""):
        raise ValueError("symbol is required (letters/digits, e.g. RELIANCE, NIFTY)")
    side = str(o.get("side") or "BUY").strip().upper()
    if side == "SHORT":
        side = "SELL"
    if side not in ("BUY", "SELL"):
        raise ValueError("side must be BUY or SELL")
    kind = str(o.get("kind") or "EQ").strip().upper()
    kind = {"EQUITY": "EQ", "FUTURE": "FUT", "FUTURES": "FUT",
            "OPTION": "OPT", "OPTIONS": "OPT"}.get(kind, kind)
    if kind not in ("EQ", "FUT", "OPT"):
        raise ValueError("kind must be EQ, FUT or OPT")
    exch = str(o.get("exchange") or "NSE").strip().upper()
    if exch not in ("NSE", "BSE"):
        raise ValueError("exchange must be NSE or BSE")
    try:
        qty = int(float(o.get("quantity") or o.get("qty") or 0))
    except (TypeError, ValueError):
        qty = 0
    if qty <= 0:
        raise ValueError("quantity must be a positive whole number")
    otype = str(o.get("order_type") or o.get("orderType") or "MARKET").strip().upper()
    otype = {"STOPLOSS": "SL", "STOPLOSS_MARKET": "SLM", "STOPLOSS_LIMIT": "SL",
             "SL-M": "SLM", "SLM": "SLM"}.get(otype, otype)
    if otype not in ("MARKET", "LIMIT", "SL", "SLM"):
        raise ValueError("order_type must be MARKET, LIMIT, SL or SLM")
    product = str(o.get("product") or "DELIVERY").strip().upper()
    product = {"CNC": "delivery", "DELIVERY": "delivery", "NRML": "delivery",
               "CARRYFORWARD": "delivery", "MARGIN": "delivery", "D": "delivery",
               "INTRADAY": "intraday", "MIS": "intraday", "I": "intraday"}.get(product)
    if product is None:
        raise ValueError("product must be DELIVERY/CNC or INTRADAY")
    def _f(v):
        try:
            return float(v) if v not in (None, "") else 0.0
        except (TypeError, ValueError):
            return 0.0
    price = _f(o.get("price"))
    trigger = _f(o.get("trigger_price") or o.get("triggerPrice"))
    if otype in ("LIMIT", "SL") and price <= 0:
        raise ValueError(f"price is required for {otype} orders")
    if otype in ("SL", "SLM") and trigger <= 0:
        raise ValueError("trigger_price is required for SL/SLM orders")
    if otype == "MARKET":
        price = 0.0
    expiry = None
    strike = _f(o.get("strike"))
    opt_type = str(o.get("option_type") or o.get("optionType") or "").strip().upper()
    if kind in ("FUT", "OPT"):
        raw_exp = str(o.get("expiry") or "").strip()
        try:
            expiry = datetime.strptime(raw_exp, "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("expiry is required for F&O orders (YYYY-MM-DD)")
        if kind == "OPT":
            if strike <= 0:
                raise ValueError("strike is required for option orders")
            if opt_type not in ("CE", "PE"):
                raise ValueError("option_type must be CE or PE")
    return {
        "symbol": sym, "side": side, "kind": kind, "exchange": exch,
        "quantity": qty, "order_type": otype, "product": product,
        "price": price, "trigger_price": trigger,
        "expiry": expiry.isoformat() if expiry else None,
        "expiry_date": expiry, "strike": strike, "option_type": opt_type,
        "instrument_token": str(o.get("instrument_token") or o.get("token") or "").strip(),
    }


def _check_lot(qty, lot):
    if lot and int(lot) > 1 and qty % int(lot) != 0:
        raise ValueError(f"quantity must be a multiple of lot size {int(lot)}")


def _audit(rec):
    try:
        AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True)
        with AUDIT_FILE.open("a") as f:
            f.write(json.dumps({**rec, "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}) + "\n")
    except Exception:
        pass


def place(broker_id, order, confirm=""):
    """Gate-check, validate, place, audit. Returns {broker, order_id, status}."""
    broker_id = str(broker_id or "").strip().lower()
    mode = live_mode()
    adapter = ADAPTERS.get(broker_id)
    result = None
    try:
        if adapter is None:
            raise BrokerError(f"unknown broker: {broker_id}")
        if mode == 0:
            raise LiveDisabled(
                "Live trading is disabled on this server. Set BML_LIVE_TRADING=1 "
                "(confirm) or =2 (typed confirm) in .env and restart the server.")
        if mode == 2 and (confirm or "").strip() != CONFIRM_PHRASE:
            raise ConfirmRequired(
                f"Live mode 2 requires typed confirmation: send confirm=\"{CONFIRM_PHRASE}\".")
        o = validate_order(order)
        result = adapter.place(o)
        out = {"ok": True, "broker": broker_id, "mode": mode, "mode_label": mode_label(mode),
               "order_id": result.get("order_id"), "status": result.get("status", "submitted"),
               "symbol": o["symbol"], "side": o["side"], "quantity": o["quantity"],
               "order_type": o["order_type"], "kind": o["kind"]}
        _audit({"broker": broker_id, "mode": mode, "order": _clean(o),
                "result": "placed", "order_id": out["order_id"]})
        return out
    except BrokerError as e:
        _audit({"broker": broker_id, "mode": mode, "order": _clean(order),
                "result": "error", "error": str(e)[:300]})
        raise


def _clean(o):
    if not isinstance(o, dict):
        return {"raw": str(o)[:200]}
    keep = {}
    for k in ("symbol", "side", "kind", "exchange", "quantity", "qty", "order_type",
              "orderType", "product", "price", "trigger_price", "expiry", "strike",
              "option_type"):
        if o.get(k) is not None:
            keep[k] = o.get(k)
    return keep


# --------------------------------------------------------------------- Dhan
_DHAN_MASTER_FILE = DATA / "dhan_scrip_master.csv"
_dhan_idx = {"at": 0.0, "by_symbol": {}}


def _dhan_index():
    now = time.time()
    if _dhan_idx["by_symbol"] and now - _dhan_idx["at"] < 86400:
        return _dhan_idx["by_symbol"]
    if not _DHAN_MASTER_FILE.exists() or now - _DHAN_MASTER_FILE.stat().st_mtime > 7 * 86400:
        raw = _http_bytes("https://images.dhan.co/api-data/api-scrip-master.csv", timeout=120)
        _DHAN_MASTER_FILE.write_bytes(raw)
    by_symbol = {}
    with _DHAN_MASTER_FILE.open(newline="") as f:
        for r in csv.DictReader(f):
            secid = (r.get("SEM_SECURITY_ID") or r.get("SECURITY_ID") or "").strip()
            tsym = (r.get("SEM_TRADING_SYMBOL") or r.get("TRADING_SYMBOL") or "").strip().upper()
            if not secid or not tsym:
                continue
            exch = (r.get("SEM_EXM_EXCH_ID") or r.get("EXCH_ID") or "").strip().upper()
            seg = (r.get("SEM_SEGMENT") or "").strip().upper()
            try:
                lot = int(float(r.get("SEM_LOT_QTY") or r.get("LOT_QTY") or 1) or 1)
            except ValueError:
                lot = 1
            by_symbol[(exch, tsym)] = (secid, seg, lot)
            by_symbol.setdefault(("", tsym), (secid, seg, lot))
    _dhan_idx.update(at=now, by_symbol=by_symbol)
    return by_symbol


def _dhan_resolve(o):
    if o["instrument_token"]:
        return o["instrument_token"], "", None
    idx = _dhan_index()
    exch = o["exchange"]
    if o["kind"] == "EQ":
        hit = idx.get((exch, o["symbol"])) or idx.get(("", o["symbol"]))
        if not hit:
            raise BrokerError(f"Dhan: symbol {o['symbol']} not in scrip master")
        return hit
    exp = o["expiry_date"]
    strike = o["strike"]
    s_int = str(int(strike)) if float(strike).is_integer() else ("%g" % strike)
    cands = []
    for fmt in ("%d%b%y", "%d%b%Y"):
        base = o["symbol"] + exp.strftime(fmt).upper() + s_int
        if o["kind"] == "OPT":
            cands.append(base + o["option_type"])
        else:
            cands += [base + "FUT", base]
    for c in cands:
        hit = idx.get((exch, c)) or idx.get(("", c))
        if hit:
            return hit
    raise BrokerError(
        f"Dhan: F&O instrument {o['symbol']} {o['expiry']} {s_int} {o['option_type']} not in scrip master")


class _Dhan:
    id, name = "dhan", "Dhan"
    required_env = ["DHAN_CLIENT_ID", "DHAN_ACCESS_TOKEN"]

    def missing(self):
        cid, tok = DF._creds()
        miss = []
        if not cid:
            miss.append("DHAN_CLIENT_ID")
        if not tok:
            miss.append("DHAN_ACCESS_TOKEN")
        return miss

    def place(self, o):
        cid, tok = DF._creds()
        if not cid or not tok:
            raise BrokerError("Dhan not configured: DHAN_CLIENT_ID / DHAN_ACCESS_TOKEN missing")
        secid, seg, lot = _dhan_resolve(o)
        _check_lot(o["quantity"], lot)
        if not seg:
            seg = f"{o['exchange']}_EQ" if o["kind"] == "EQ" else f"{o['exchange']}_FNO"
        if o["kind"] == "EQ":
            product = "CNC" if o["product"] == "delivery" else "INTRADAY"
        else:
            product = "INTRADAY" if o["product"] == "intraday" else "MARGIN"
        otype = {"SLM": "SL-M"}.get(o["order_type"], o["order_type"])
        body = {
            "transactionType": o["side"], "exchangeSegment": seg,
            "productType": product, "orderType": otype, "validity": "DAY",
            "securityId": str(secid), "quantity": o["quantity"],
            "disclosedQuantity": 0,
            "price": o["price"] if otype in ("LIMIT", "SL") else 0,
            "triggerPrice": o["trigger_price"] if otype in ("SL", "SL-M") else 0,
            "afterMarketOrder": False,
        }
        resp = _http_json("dhan", "POST", DF.API + "/orders",
                          headers={"access-token": tok, "client-id": cid}, body=body)
        return {"order_id": resp.get("orderId") or resp.get("order_id") or "",
                "status": resp.get("orderStatus") or "submitted", "raw": resp}


# --------------------------------------------------------------------- Kite
class _Kite:
    id, name = "kite", "Zerodha Kite"
    required_env = ["KITE_API_KEY", "KITE_ACCESS_TOKEN (or daily login)"]

    def missing(self):
        miss = []
        if not _env("KITE_API_KEY"):
            miss.append("KITE_API_KEY")
        if not _token("kite", "KITE_ACCESS_TOKEN"):
            miss.append("KITE_ACCESS_TOKEN")
        return miss

    def login_url(self):
        key = _env("KITE_API_KEY")
        if not key:
            raise BrokerError("KITE_API_KEY missing")
        return "https://kite.trade/connect/login?" + urllib.parse.urlencode(
            {"v": "3", "api_key": key})

    def exchange_token(self, request_token):
        key, secret = _env("KITE_API_KEY"), _env("KITE_API_SECRET")
        if not key or not secret or not request_token:
            raise BrokerError("KITE_API_KEY / KITE_API_SECRET / request_token missing")
        checksum = hashlib.sha256(f"{key}{request_token}{secret}".encode()).hexdigest()
        resp = _http_json("kite", "POST", "https://api.kite.trade/session/token",
                          form={"api_key": key, "request_token": request_token,
                                "checksum": checksum})
        data = resp.get("data") or {}
        if not data.get("access_token"):
            raise BrokerError(f"Kite token exchange failed: {str(resp)[:200]}")
        _save_session("kite", {"access_token": data["access_token"]})
        return {"ok": True, "broker": "kite"}

    @staticmethod
    def tradingsymbol(o):
        if o["kind"] == "EQ":
            return o["symbol"]
        exp = o["expiry_date"].strftime("%d%b%y").upper()
        if o["kind"] == "FUT":
            return f"{o['symbol']}{exp}FUT"
        strike = str(int(o["strike"])) if float(o["strike"]).is_integer() else ("%g" % o["strike"])
        return f"{o['symbol']}{exp}{strike}{o['option_type']}"

    def place(self, o):
        key = _env("KITE_API_KEY")
        tok = _token("kite", "KITE_ACCESS_TOKEN")
        if not key or not tok:
            raise BrokerError("Kite not configured: KITE_API_KEY / access token missing (daily login required)")
        if o["kind"] == "EQ":
            exchange = o["exchange"]
            product = "CNC" if o["product"] == "delivery" else "MIS"
        else:
            exchange = "NFO" if o["exchange"] == "NSE" else "BFO"
            product = "NRML" if o["product"] == "delivery" else "MIS"
        otype = {"SLM": "SL-M"}.get(o["order_type"], o["order_type"])
        form = {
            "exchange": exchange, "tradingsymbol": self.tradingsymbol(o),
            "transaction_type": o["side"], "quantity": o["quantity"],
            "product": product, "order_type": otype, "validity": "DAY",
            "price": o["price"] if otype in ("LIMIT", "SL") else 0,
            "trigger_price": o["trigger_price"] if otype in ("SL", "SL-M") else 0,
            "tag": "bml",
        }
        if o["instrument_token"] and o["kind"] == "EQ":
            form["tradingsymbol"] = o["instrument_token"]
        resp = _http_json("kite", "POST", "https://api.kite.trade/orders/api",
                          headers={"X-KyToken": f"{key}:{tok}"}, form=form)
        data = resp.get("data") or {}
        return {"order_id": data.get("order_id", ""), "status": "submitted", "raw": resp}


# ------------------------------------------------------------------- Upstox
_UPSTOX_FNO = {}


def _upstox_fno_index(exch):
    if exch in _UPSTOX_FNO:
        return _UPSTOX_FNO[exch]
    cache_file = DATA / f"upstox_{exch}_fno.json"
    rows = None
    if cache_file.exists() and time.time() - cache_file.stat().st_mtime < 7 * 86400:
        try:
            rows = json.loads(cache_file.read_text())
        except Exception:
            rows = None
    if rows is None:
        raw = _http_bytes(
            f"https://assets.upstox.com/market-quote/instruments/exchange/{exch}_FNO.json.gz",
            headers=UX.HEADERS, timeout=60)
        rows = json.loads(gzip.decompress(raw).decode("utf-8", "ignore"))
        try:
            cache_file.write_text(json.dumps(rows))
        except Exception:
            pass
    _UPSTOX_FNO[exch] = rows
    return rows


def _upstox_key(o):
    if o["instrument_token"]:
        return o["instrument_token"], None, (o["instrument_token"].split("|")[0] or "NSE_EQ")
    if o["kind"] == "EQ":
        if o["exchange"] == "NSE":
            k = UX.key_for(o["symbol"])
            if k:
                return k, None, "NSE_EQ"
        raise BrokerError(
            f"Upstox: instrument key for {o['exchange']}:{o['symbol']} unresolved "
            "(pass instrument_token, e.g. BSE_EQ|<key>)")
    rows = _upstox_fno_index(o["exchange"])
    for r in rows:
        if str(r.get("name") or "").upper() != o["symbol"]:
            continue
        if str(r.get("expiry") or "")[:10] != o["expiry"]:
            continue
        itype = str(r.get("instrument_type") or "").upper()
        if o["kind"] == "FUT" and not itype.startswith("FUT"):
            continue
        if o["kind"] == "OPT":
            if not itype.startswith("OPT"):
                continue
            if str(r.get("option_type") or "").upper() != o["option_type"]:
                continue
            try:
                if abs(float(r.get("strike_price") or 0) - o["strike"]) > 0.01:
                    continue
            except (TypeError, ValueError):
                continue
        return (r.get("instrument_key"), r.get("lot_size"),
                str(r.get("instrument_key") or "").split("|")[0])
    raise BrokerError(
        f"Upstox: F&O instrument {o['symbol']} {o['expiry']} {o['strike']} "
        f"{o['option_type']} not found in scrip master")


class _Upstox:
    id, name = "upstox", "Upstox"
    required_env = ["UPSTOX_CLIENT_ID", "UPSTOX_ACCESS_TOKEN (or daily login)"]

    def missing(self):
        miss = []
        if not _env("UPSTOX_CLIENT_ID"):
            miss.append("UPSTOX_CLIENT_ID")
        if not _token("upstox", "UPSTOX_ACCESS_TOKEN"):
            miss.append("UPSTOX_ACCESS_TOKEN")
        return miss

    def _redirect(self):
        return _env("UPSTOX_REDIRECT_URI") or \
            "https://bharat-market-lab.pages.dev/api/brokers/upstox/callback"

    def login_url(self):
        cid = _env("UPSTOX_CLIENT_ID")
        if not cid:
            raise BrokerError("UPSTOX_CLIENT_ID missing")
        return "https://api.upstox.com/v2/login/authorization/dialog?" + urllib.parse.urlencode(
            {"response_type": "code", "client_id": cid, "redirect_uri": self._redirect()})

    def exchange_token(self, code):
        cid, secret = _env("UPSTOX_CLIENT_ID"), _env("UPSTOX_CLIENT_SECRET")
        if not cid or not secret or not code:
            raise BrokerError("UPSTOX_CLIENT_ID / UPSTOX_CLIENT_SECRET / code missing")
        resp = _http_json("upstox", "POST",
                          "https://api.upstox.com/v2/login/authorization/token",
                          body={"code": code, "client_id": cid, "client_secret": secret,
                                "redirect_uri": self._redirect(), "grant_type": "authorization_code"})
        data = resp.get("data") or {}
        if not data.get("access_token"):
            raise BrokerError(f"Upstox token exchange failed: {str(resp)[:200]}")
        _save_session("upstox", {"access_token": data["access_token"]})
        return {"ok": True, "broker": "upstox"}

    def place(self, o):
        tok = _token("upstox", "UPSTOX_ACCESS_TOKEN")
        if not tok:
            raise BrokerError("Upstox not configured: access token missing (daily login required)")
        key, lot, segment = _upstox_key(o)
        _check_lot(o["quantity"], lot)
        otype = {"SLM": "SL-M"}.get(o["order_type"], o["order_type"])
        body = {
            "quantity": o["quantity"],
            "product": "D" if o["product"] == "delivery" else "I",
            "validity": "DAY",
            "price": o["price"] if otype in ("LIMIT", "SL") else 0,
            "instrumentKey": key, "orderType": otype,
            "transactionType": o["side"], "disclosedQuantity": 0,
            "triggerPrice": o["trigger_price"] if otype in ("SL", "SL-M") else 0,
            "isAmo": False, "exchangeSegment": segment,
        }
        resp = _http_json("upstox", "POST", "https://api.upstox.com/v3/order",
                          headers={"Authorization": f"Bearer {tok}"}, body=body)
        data = resp.get("data") or {}
        return {"order_id": data.get("order_id", ""), "status": "submitted", "raw": resp}


# -------------------------------------------------------------------- Angel
def _totp(secret_b32, at=None):
    """RFC 6238 TOTP (SHA-1, 6 digits) — stdlib only, no pyotp dependency."""
    s = (secret_b32 or "").replace(" ", "").upper()
    s += "=" * (-len(s) % 8)
    key = base64.b32decode(s)
    counter = int((at if at is not None else time.time()) // 30)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    off = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[off:off + 4])[0] & 0x7FFFFFFF) % 1000000
    return f"{code:06d}"


_ANGEL_MASTER_URLS = [
    "https://margincalculator.angelone.in/OpenAPI_File/files/OpenAPIScripMaster.json",
    "https://margincalculator.angelone.in/OpenAPI_File/files/OpenAPIScripMaster_1.json",
]
_angel_rows = {"at": 0.0, "rows": None}


def _angel_master():
    now = time.time()
    if _angel_rows["rows"] and now - _angel_rows["at"] < 86400:
        return _angel_rows["rows"]
    last = None
    for url in _ANGEL_MASTER_URLS:
        try:
            rows = json.loads(_http_bytes(url, timeout=60).decode("utf-8", "ignore"))
            if isinstance(rows, list) and rows:
                _angel_rows.update(at=now, rows=rows)
                return rows
        except Exception as e:
            last = e
    raise BrokerError(f"Angel scrip master unavailable ({type(last).__name__ if last else 'no rows'}); "
                      "pass instrument_token explicitly")


def _angel_token(o):
    if o["instrument_token"]:
        return o["instrument_token"], None
    rows = _angel_master()
    sym = o["symbol"]
    for r in rows:
        name = str(r.get("name") or "").upper()
        rsym = str(r.get("symbol") or "").upper()
        itype = str(r.get("instrumenttype") or r.get("instrumentType") or "").upper()
        if o["kind"] == "EQ":
            if itype in ("EQ", "") and (rsym == sym or rsym == sym + "-EQ" or name == sym):
                return str(r.get("token")), r.get("lotsize")
            continue
        if name != sym:
            continue
        exp = str(r.get("expiry") or "")
        want = o["expiry_date"].strftime("%d%b%Y").upper()
        if exp.upper() != want and exp[:10] != o["expiry"]:
            continue
        if o["kind"] == "FUT" and not itype.startswith("FUT"):
            continue
        if o["kind"] == "OPT":
            if not itype.startswith("OPT"):
                continue
            if str(r.get("optiontype") or "").upper() != o["option_type"]:
                continue
            try:
                if abs(float(r.get("strike") or 0) - o["strike"]) > 0.01:
                    continue
            except (TypeError, ValueError):
                continue
        return str(r.get("token")), r.get("lotsize")
    raise BrokerError(f"Angel: instrument {sym} not found in scrip master (pass instrument_token)")


class _Angel:
    id, name = "angel", "Angel One"
    required_env = ["ANGEL_API_KEY", "ANGEL_CLIENT_ID", "ANGEL_PIN", "ANGEL_TOTP_SECRET"]

    def missing(self):
        miss = [k for k in self.required_env if not _env(k)]
        if not _token("angel", "ANGEL_ACCESS_TOKEN"):
            miss.append("ANGEL_ACCESS_TOKEN (or login)")
        return miss

    def _public_ip(self):
        ip = _env("ANGEL_PUBLIC_IP")
        if ip:
            return ip
        try:
            return _http_bytes("https://api.ipify.org", timeout=8).decode().strip()
        except Exception:
            return ""

    def login(self):
        key = _env("ANGEL_API_KEY")
        client, pin, secret = _env("ANGEL_CLIENT_ID"), _env("ANGEL_PIN"), _env("ANGEL_TOTP_SECRET")
        if not all([key, client, pin, secret]):
            raise BrokerError("Angel login needs ANGEL_API_KEY / ANGEL_CLIENT_ID / ANGEL_PIN / ANGEL_TOTP_SECRET")
        resp = _http_json("angel", "POST",
                          "https://apiconnect.angelone.in/rest/auth/angelone/jwtLogin",
                          headers={"X-PrivateKey": key, "X-UserType": "USER", "X-SourceID": "WEB"},
                          body={"clientcode": client, "password": pin, "totp": _totp(secret)})
        data = resp.get("data") or {}
        jwt = data.get("jwtToken") or data.get("token")
        if not jwt:
            raise BrokerError(f"Angel login failed: {str(resp)[:200]}")
        _save_session("angel", {"jwt": jwt})
        return {"ok": True, "broker": "angel"}

    def place(self, o):
        key = _env("ANGEL_API_KEY")
        jwt = _token("angel", "ANGEL_ACCESS_TOKEN")
        if not key or not jwt:
            raise BrokerError("Angel not configured: API key / JWT missing (run broker login first)")
        token, lot = _angel_token(o)
        _check_lot(o["quantity"], lot)
        if o["kind"] == "EQ":
            exch_type = o["exchange"]
            product = "DELIVERY" if o["product"] == "delivery" else "INTRADAY"
            tradingsymbol = o["instrument_token"] and o["symbol"] or o["symbol"]
        else:
            exch_type = "NFO" if o["exchange"] == "NSE" else "BFO"
            product = "INTRADAY" if o["product"] == "intraday" else "CARRYFORWARD"
            exp = o["expiry_date"].strftime("%d%b%Y").upper()
            if o["kind"] == "FUT":
                tradingsymbol = f"{o['symbol']}{exp}FUT"
            else:
                strike = str(int(o["strike"])) if float(o["strike"]).is_integer() else ("%g" % o["strike"])
                tradingsymbol = f"{o['symbol']}{exp}{strike}{o['option_type']}"
        otype = {"MARKET": "MARKET", "LIMIT": "LIMIT", "SL": "STOPLOSS_LIMIT",
                 "SLM": "STOPLOSS_MARKET"}[o["order_type"]]
        body = {
            "variety": "NORMAL", "tradingsymbol": tradingsymbol, "symboltoken": str(token),
            "transactiontype": o["side"], "exchangeType": exch_type, "ordertype": otype,
            "producttype": product, "duration": "DAY",
            "price": f"{o['price']:.2f}" if otype in ("LIMIT", "STOPLOSS_LIMIT") else "0.00",
            "triggerprice": f"{o['trigger_price']:.2f}" if otype.startswith("STOPLOSS") else "0.00",
            "quantity": str(o["quantity"]), "disclosedquantity": "0",
            "squareoff": "0", "stoploss": "0", "trailingstoploss": "0",
        }
        headers = {
            "Authorization": f"Bearer {jwt}", "X-UserType": "USER", "X-SourceID": "WEB",
            "X-PrivateKey": key, "X-ClientLocalIP": "127.0.0.1",
            "X-ClientPublicIP": self._public_ip(),
            "X-MACAddress": _env("ANGEL_MAC_ADDRESS") or "02:00:00:00:00:00",
        }
        resp = _http_json("angel", "POST",
                          "https://apiconnect.angelone.in/rest/secure/angelbroking/order/v1/placeOrder",
                          headers=headers, body=body)
        data = resp.get("data") or {}
        return {"order_id": data.get("orderid", ""), "status": "submitted", "raw": resp}


DHAN = _Dhan()
KITE = _Kite()
UPSTOX = _Upstox()
ANGEL = _Angel()
ADAPTERS = {"dhan": DHAN, "kite": KITE, "upstox": UPSTOX, "angel": ANGEL}


def status_all():
    """Broker connection overview for the UI. Never includes secret values."""
    mode = live_mode()
    out = []
    for bid, adapter in ADAPTERS.items():
        missing = adapter.missing()
        out.append({
            "id": bid, "name": adapter.name,
            "configured": not missing,
            "missing": missing,
            "required_env": list(adapter.required_env),
        })
    return {"live_mode": mode, "live_mode_label": mode_label(mode),
            "confirm_phrase": CONFIRM_PHRASE if mode == 2 else None,
            "brokers": out}
