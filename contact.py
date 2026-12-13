"""Contact-form backend for the marketing site (full-stack, no external service).

Every message is validated, rate-limited per IP and appended to
data/contact_messages.jsonl, so nothing is lost if mail is not configured.
If an email channel is configured (sm.alerts), it is also tried and the
delivery result is reported honestly — never assumed.
"""
import json
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
CONTACT_FILE = DATA / "contact_messages.jsonl"

MAX_NAME = 80
MAX_EMAIL = 160
MAX_MESSAGE = 4000
RATE_LIMIT = 5          # messages
RATE_WINDOW = 600.0     # per this many seconds
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_lock = threading.Lock()
_hits = {}  # ip -> [timestamps]


def _clean(text, limit):
    text = _CTRL_RE.sub("", str(text or "")).strip()
    return text[:limit]


def reset_limits():
    """Test hook: forget rate-limit history."""
    with _lock:
        _hits.clear()


def _rate_ok(ip):
    now = time.time()
    with _lock:
        recent = [t for t in _hits.get(ip, []) if now - t < RATE_WINDOW]
        if len(recent) >= RATE_LIMIT:
            _hits[ip] = recent
            return False
        recent.append(now)
        _hits[ip] = recent
        return True


def validate(body):
    """Return (fields, errors). Errors are human-readable, not codes."""
    body = body if isinstance(body, dict) else {}
    name = _clean(body.get("name"), MAX_NAME)
    email = _clean(body.get("email"), MAX_EMAIL)
    message = _clean(body.get("message"), MAX_MESSAGE + 1)
    errors = []
    if not name:
        errors.append("Please tell me your name.")
    if not email:
        errors.append("An email address is needed to reply.")
    elif not _EMAIL_RE.match(email):
        errors.append("That email address does not look valid.")
    if not message:
        errors.append("Please write a message.")
    elif len(message) < 5:
        errors.append("The message is a little too short.")
    elif len(message) > MAX_MESSAGE:
        errors.append(f"The message is longer than {MAX_MESSAGE} characters.")
    return {"name": name, "email": email, "message": message[:MAX_MESSAGE]}, errors


def submit(body, ip="", send=None, path=None, now=None):
    """Store a contact message. `send(subject, text) -> dict` is optional."""
    fields, errors = validate(body)
    if errors:
        return {"ok": False, "errors": errors}
    if not _rate_ok(ip or "unknown"):
        return {"ok": False, "errors": ["Too many messages from this address. Try again in a few minutes."]}

    stamp = (now or datetime.now(timezone.utc)).isoformat()
    record = {"time": stamp, "ip": ip or "", **fields}
    target = Path(path) if path else CONTACT_FILE
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as e:
        return {"ok": False, "errors": [f"Could not save the message on the server: {e}"]}

    delivery = "not configured (saved on the server)"
    if send is not None:
        try:
            res = send(f"Market Lab contact — {fields['name']}",
                       f"From: {fields['name']} <{fields['email']}>\n\n{fields['message']}")
            if isinstance(res, dict) and res.get("ok"):
                delivery = f"emailed via {res.get('via', 'mail')}"
            elif isinstance(res, dict) and res.get("error"):
                delivery = f"email failed ({res['error']}); saved on the server"
        except Exception as e:
            delivery = f"email failed ({type(e).__name__}); saved on the server"
    return {"ok": True, "stored": True, "delivery": delivery}


def recent(limit=20, path=None):
    """Newest-first messages (used by the owner; not exposed publicly)."""
    target = Path(path) if path else CONTACT_FILE
    try:
        lines = target.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    out = []
    for line in lines[-limit:]:
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return list(reversed(out))
