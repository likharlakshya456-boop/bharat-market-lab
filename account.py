"""Accounts, sessions, and plan entitlements (local-first, full-stack).

SQLite-backed so the website works as a real app on a single machine/VPS with no
external database. Secrets never live in code: Google and Razorpay are read from
env vars and the site degrades honestly when they are not configured.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DB_PATH = DATA / "app.db"

_lock = threading.Lock()
_db = None

PLANS = {
    "free": {
        "id": "free", "name": "Free", "price_inr": 0, "period": "forever",
        "features": [
            "Live market terminal (all 10 pages)",
            "NIFTY/BANKNIFTY/SENSEX + sector breadth",
            "Paper trading & full trade history",
            "Public data, delayed where noted",
        ],
    },
    "pro": {
        "id": "pro", "name": "Pro", "price_inr": 999, "period": "month",
        "amount_paise": 99900,
        "features": [
            "Everything in Free",
            "Full-capital paper automation controls",
            "Priority scan + deeper history window",
            "Email/alert workflow setup support",
            "Supports the project",
        ],
    },
    "pro_year": {
        "id": "pro_year", "name": "Pro (Yearly)", "price_inr": 7999, "period": "year",
        "amount_paise": 799900,
        "features": [
            "Everything in Pro",
            "2 months free vs monthly",
            "Early access to new labs",
        ],
    },
}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect(path=None):
    p = Path(path) if path else DB_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(p), check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


def db(path=None):
    global _db
    if path is not None:
        return _connect(path)
    with _lock:
        if _db is None:
            _db = _connect()
            init(_db)
        return _db


def init(con):
    con.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        email TEXT UNIQUE NOT NULL,
        name TEXT,
        picture TEXT,
        provider TEXT,
        google_sub TEXT,
        plan TEXT NOT NULL DEFAULT 'free',
        plan_until TEXT,
        created_at TEXT NOT NULL,
        last_login_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS sessions (
        token TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        ip TEXT,
        FOREIGN KEY(user_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS payments (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        plan TEXT NOT NULL,
        amount_inr INTEGER NOT NULL,
        currency TEXT NOT NULL,
        status TEXT NOT NULL,
        provider TEXT NOT NULL,
        order_id TEXT,
        payment_id TEXT,
        signature TEXT,
        note TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(user_id) REFERENCES users(id)
    );
    CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
    CREATE INDEX IF NOT EXISTS idx_payments_user ON payments(user_id);
    """)
    con.commit()


def _uid():
    return secrets.token_hex(16)


def _new_token():
    return secrets.token_urlsafe(32)


def google_client_id():
    return (os.environ.get("GOOGLE_CLIENT_ID") or "").strip()


def google_configured():
    return bool(google_client_id())


def app_secret():
    # used only for local cookie signing fallback; sessions are stored server-side anyway
    return (os.environ.get("APP_SECRET") or "bml-local-dev-secret").encode()


def public_user(row):
    if not row:
        return None
    return {
        "id": row["id"], "email": row["email"], "name": row["name"],
        "picture": row["picture"], "plan": row["plan"], "plan_until": row["plan_until"],
    }


def get_user_by_email(con, email):
    return con.execute("SELECT * FROM users WHERE email = ?", (email.lower().strip(),)).fetchone()


def get_user(con, user_id):
    return con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def upsert_google_user(con, profile, ip=""):
    email = (profile.get("email") or "").lower().strip()
    if not email:
        raise ValueError("Google account has no email")
    if not profile.get("email_verified"):
        raise ValueError("Google email is not verified")
    now = _now()
    row = get_user_by_email(con, email)
    if row:
        con.execute("""UPDATE users SET name=?, picture=?, provider='google', google_sub=?, last_login_at=? WHERE id=?""",
                    (profile.get("name") or row["name"], profile.get("picture") or row["picture"],
                     profile.get("sub") or row["google_sub"], now, row["id"]))
        user_id = row["id"]
    else:
        user_id = _uid()
        con.execute("""INSERT INTO users (id,email,name,picture,provider,google_sub,plan,created_at,last_login_at)
                       VALUES (?,?,?,?,?,'google','free',?,?)""",
                    (user_id, email, profile.get("name"), profile.get("picture"),
                     profile.get("sub"), now, now))
    con.commit()
    return get_user(con, user_id)


def create_session(con, user_id, ip="", days=30):
    token = _new_token()
    now = time.time()
    exp = datetime.fromtimestamp(now + days * 86400, tz=timezone.utc).isoformat(timespec="seconds")
    con.execute("INSERT INTO sessions (token,user_id,created_at,expires_at,ip) VALUES (?,?,?,?,?)",
                (token, user_id, _now(), exp, ip or ""))
    con.commit()
    return token, exp


def session_user(con, token):
    if not token:
        return None
    row = con.execute("""
        SELECT s.token, s.expires_at, u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?""", (token,)).fetchone()
    if not row:
        return None
    try:
        exp = datetime.fromisoformat(row["expires_at"]).timestamp()
    except Exception:
        exp = 0
    if exp < time.time():
        con.execute("DELETE FROM sessions WHERE token=?", (token,))
        con.commit()
        return None
    return row


def delete_session(con, token):
    if token:
        con.execute("DELETE FROM sessions WHERE token=?", (token,))
        con.commit()


def set_plan(con, user_id, plan, until=None):
    con.execute("UPDATE users SET plan=?, plan_until=? WHERE id=?", (plan, until, user_id))
    con.commit()


def record_payment(con, *, user_id, plan, amount_inr, currency, status, provider, order_id="", payment_id="", signature="", note=""):
    pid = _uid()
    now = _now()
    con.execute("""INSERT INTO payments (id,user_id,plan,amount_inr,currency,status,provider,order_id,payment_id,signature,note,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (pid, user_id, plan, amount_inr, currency, status, provider, order_id, payment_id, signature, note, now, now))
    con.commit()
    return pid


def update_payment(con, order_id, *, status, payment_id="", signature="", note=""):
    con.execute("""UPDATE payments SET status=?, payment_id=?, signature=?, note=?, updated_at=? WHERE order_id=?""",
                (status, payment_id, signature, note, _now(), order_id))
    con.commit()


def verify_google_credential(credential, client_id=None):
    """Verify a Google Identity Services ID token via Google's tokeninfo endpoint.

    This uses Google's own verification (signature, audience, expiry). We never
    trust the browser payload without this check.
    """
    cid = (client_id or google_client_id()).strip()
    if not cid:
        raise ValueError("Google sign-in is not configured (missing GOOGLE_CLIENT_ID)")
    cred = (credential or "").strip()
    if not cred:
        raise ValueError("Missing Google credential")
    url = "https://oauth2.googleapis.com/tokeninfo?" + urlencode({"id_token": cred})
    req = Request(url, headers={"User-Agent": "BharatMarketLab/1.0"})
    try:
        with urlopen(req, timeout=10) as r:
            payload = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        raise ValueError(f"Could not verify Google sign-in: {e}") from e
    aud = payload.get("aud")
    if aud != cid:
        raise ValueError("Google credential audience mismatch")
    iss = payload.get("iss")
    if iss not in {"accounts.google.com", "https://accounts.google.com"}:
        raise ValueError("Google credential issuer mismatch")
    if str(payload.get("email_verified", "")).lower() not in {"true", "1"}:
        # tokeninfo returns "true" string
        # but allow boolean too
        if payload.get("email_verified") is not True:
            raise ValueError("Google email is not verified")
    return {
        "sub": payload.get("sub"),
        "email": payload.get("email"),
        "name": payload.get("name") or (payload.get("email") or "").split("@")[0],
        "picture": payload.get("picture"),
        "email_verified": True,
    }
