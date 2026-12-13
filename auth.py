"""Google sign-in + sessions + per-user data for Bharat Market Lab.

Display/identity only: execution stays MANUAL_ONLY, no broker credentials involved.

Flow (Google Identity Services):
  1. Browser gets an ID token (credential JWT) from Google after sign-in.
  2. Browser POSTs it to /api/auth/google.
  3. Server verifies it against Google's tokeninfo endpoint, checking audience
     (our client ID), issuer, expiry and email_verified.
  4. Server upserts the user in data/users.json and sets an HMAC-signed,
     HttpOnly session cookie (7 days). Signing secret comes from SESSION_SECRET
     env or an auto-generated file under data/ (gitignored).

No third-party dependencies: verification uses urllib + stdlib hmac/hashlib.
Requires GOOGLE_CLIENT_ID in .env (see GOOGLE_LOGIN.md). Without it, login
endpoints honestly report "not configured" instead of pretending to work.
"""
import base64
import hashlib
import hmac
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
USERS_FILE = DATA / "users.json"
SECRET_FILE = DATA / ".session_secret"
SESSION_COOKIE = "bml_session"
SESSION_TTL = 7 * 24 * 3600  # 7 days
GOOGLE_TOKENINFO = "https://oauth2.googleapis.com/tokeninfo"


def client_id():
    return os.environ.get("GOOGLE_CLIENT_ID", "").strip()


def configured():
    return bool(client_id())


def auth_required():
    """When 1, write endpoints (paper orders etc.) require a signed-in user."""
    return os.environ.get("AUTH_REQUIRED", "").strip() in ("1", "true", "True")


def _secret():
    env = os.environ.get("SESSION_SECRET", "").strip()
    if env:
        return env.encode()
    try:
        if SECRET_FILE.exists():
            return SECRET_FILE.read_bytes().strip()
        DATA.mkdir(parents=True, exist_ok=True)
        secret = base64.urlsafe_b64encode(os.urandom(32))
        SECRET_FILE.write_bytes(secret)
        try:
            os.chmod(SECRET_FILE, 0o600)
        except OSError:
            pass
        return secret
    except Exception:
        return b"bharat-market-lab-dev-secret-change-me"


def _b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _b64u_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def make_session(user: dict, ttl=SESSION_TTL) -> str:
    payload = {
        "sub": user["sub"], "email": user.get("email", ""),
        "name": user.get("name", ""), "picture": user.get("picture", ""),
        "exp": int(time.time()) + ttl,
    }
    body = _b64u(json.dumps(payload, separators=(",", ":")).encode())
    sig = _b64u(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def read_session(cookie_value: str):
    """Return the session payload if the signature verifies and it has not expired."""
    try:
        body, sig = cookie_value.split(".", 1)
        expected = _b64u(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_b64u_decode(body))
        if int(payload.get("exp", 0)) < time.time():
            return None
        return payload
    except Exception:
        return None


def session_from_headers(headers):
    raw = headers.get("Cookie", "") if headers else ""
    for part in raw.split(";"):
        part = part.strip()
        if part.startswith(SESSION_COOKIE + "="):
            return read_session(part[len(SESSION_COOKIE) + 1:])
    return None


def verify_google_token(credential: str):
    """Verify a Google ID token server-side. Returns profile dict or raises ValueError."""
    if not configured():
        raise ValueError("Google login is not configured (set GOOGLE_CLIENT_ID)")
    if not credential:
        raise ValueError("missing credential")
    url = GOOGLE_TOKENINFO + "?" + urllib.parse.urlencode({"id_token": credential})
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            info = json.loads(resp.read().decode())
    except Exception as e:
        raise ValueError(f"token verification failed: {e}")
    if info.get("aud") != client_id():
        raise ValueError("token audience mismatch")
    if info.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise ValueError("token issuer mismatch")
    if int(info.get("exp", 0)) < time.time():
        raise ValueError("token expired")
    if str(info.get("email_verified", "")).lower() not in ("true", "1"):
        raise ValueError("email not verified by Google")
    if not info.get("sub") or not info.get("email"):
        raise ValueError("token missing subject/email")
    return {
        "sub": info["sub"], "email": info["email"],
        "name": info.get("name", info["email"].split("@")[0]),
        "picture": info.get("picture", ""),
    }


# ---------- user store (data/users.json) ----------

def _load_users(path=None):
    path = Path(path) if path else USERS_FILE
    try:
        data = json.loads(path.read_text()) if path.exists() else {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_users(users, path=None):
    path = Path(path) if path else USERS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(users, indent=1, ensure_ascii=False))


def upsert_user(profile: dict, path=None) -> dict:
    users = _load_users(path)
    now = time.time()
    existing = users.get(profile["sub"], {})
    user = {
        "sub": profile["sub"], "email": profile.get("email", ""),
        "name": profile.get("name", ""), "picture": profile.get("picture", ""),
        "watchlist": existing.get("watchlist", []),
        "created": existing.get("created", now), "last_login": now,
    }
    users[profile["sub"]] = user
    _save_users(users, path)
    return user


def get_user(sub: str, path=None):
    return _load_users(path).get(sub)


def set_watchlist(sub: str, symbols, path=None):
    users = _load_users(path)
    if sub not in users:
        return None
    clean = []
    for s in symbols or []:
        s = str(s).strip().upper()
        if s and s not in clean:
            clean.append(s)
    clean = clean[:200]
    users[sub]["watchlist"] = clean
    _save_users(users, path)
    return clean
