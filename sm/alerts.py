"""Send alert emails and Telegram messages without leaking credentials.

Order of email transport:
1. SMTP when SMTP_HOST/SMTP_USER/SMTP_PASS are set in .env (works on any OS).
2. macOS Mail.app via AppleScript when SMTP is not configured (uses the account
   already signed in on this Mac; first send may ask for Automation permission).

Optional Telegram Bot transport:
Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env to receive instant mobile
and desktop alerts via Telegram alongside or independent of email.
"""
import json
import os
import re
import smtplib
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_TG_TOKEN_RE = re.compile(r"(?:bot)?\d{6,}:[A-Za-z0-9_-]{16,}")

_MAIL_SCRIPT = """
on run argv
  set theSubject to item 1 of argv
  set theBody to item 2 of argv
  set theTo to item 3 of argv
  tell application "Mail"
    set m to make new outgoing message with properties {subject:theSubject, content:theBody, visible:false}
    tell m
      make new to recipient at end of to recipients with properties {address:theTo}
    end tell
    send m
  end tell
end run
"""


def _load_env():
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def recipient():
    """The alert recipient. No built-in address: unset means alerts are off."""
    _load_env()
    return os.environ.get("ALERT_EMAIL_TO", "").strip()


def configured():
    _load_env()
    return bool(os.environ.get("SMTP_HOST") and os.environ.get("SMTP_USER") and os.environ.get("SMTP_PASS"))


def telegram_configured():
    """True when TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are both present in .env."""
    _load_env()
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN", "").strip() and os.environ.get("TELEGRAM_CHAT_ID", "").strip())


def delivery_mode():
    """'smtp', 'mail.app' (macOS), or 'none' -- never the address itself."""
    _load_env()
    if configured():
        return "smtp"
    if sys.platform == "darwin":
        return "mail.app"
    return "none"


def delivery_ready():
    return bool(recipient()) and delivery_mode() != "none"


def admin_token():
    """Optional operator token for alert administration when no login exists."""
    _load_env()
    return os.environ.get("ALERTS_ADMIN_TOKEN", "").strip()


def redact(text):
    """Strip e-mail addresses, SMTP credentials, and Telegram bot tokens from any error text."""
    _load_env()
    out = _EMAIL_RE.sub("[redacted]", str(text or ""))
    out = _TG_TOKEN_RE.sub("[redacted]", out)
    for key in ("SMTP_HOST", "SMTP_USER", "SMTP_PASS", "SMTP_FROM", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        val = os.environ.get(key, "").strip()
        if val:
            out = out.replace(val, "[redacted]")
    return out[:200]


def send_telegram(text, parse_mode=None):
    """Send one Telegram message using TELEGRAM_BOT_TOKEN & TELEGRAM_CHAT_ID from .env.

    Never returns the token or chat ID; all errors are redacted.
    """
    _load_env()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return {"ok": False, "via": "telegram", "configured": False,
                "error": "Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env to enable Telegram alerts."}
    payload = {"chat_id": chat_id, "text": str(text or "")[:3900], "disable_web_page_preview": True}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("ok"):
            return {"ok": True, "via": "telegram", "configured": True}
        return {"ok": False, "via": "telegram", "configured": True,
                "error": redact(data.get("description") or "Telegram API error")}
    except urllib.error.HTTPError as e:
        return {"ok": False, "via": "telegram", "configured": True, "error": redact(f"Telegram HTTP {e.code}")}
    except Exception as e:
        return {"ok": False, "via": "telegram", "configured": True, "error": redact(e)}


def send(subject, body, to=None):
    """Send one plain-text email. Returns {ok, via, recipient_configured} or {ok: False, error}.

    The recipient address itself is never returned; errors are redacted.
    """
    _load_env()
    to = (to or recipient()).strip()
    if not to:
        return {"ok": False, "error": "no recipient configured"}

    host = os.environ.get("SMTP_HOST", "").strip()
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASS", "").strip()
    if host and user and password:
        try:
            port = int(os.environ.get("SMTP_PORT", "587"))
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = os.environ.get("SMTP_FROM", user).strip()
            msg["To"] = to
            msg.set_content(body)
            with smtplib.SMTP(host, port, timeout=25) as s:
                s.starttls(context=ssl.create_default_context())
                s.login(user, password)
                s.send_message(msg)
            return {"ok": True, "via": "smtp", "recipient_configured": True}
        except Exception as e:
            return {"ok": False, "via": "smtp", "recipient_configured": True, "error": redact(e)}

    if sys.platform == "darwin":
        try:
            r = subprocess.run(
                ["osascript", "-e", _MAIL_SCRIPT, "--", subject, body, to],
                capture_output=True, text=True, timeout=60,
            )
            if r.returncode == 0:
                return {"ok": True, "via": "mail.app", "recipient_configured": True}
            err = (r.stderr or r.stdout or "").strip()
            hint = ""
            if "-1743" in err or "not authorized" in err.lower():
                hint = " Allow OpenCode to control Mail in System Settings → Privacy & Security → Automation."
            return {"ok": False, "via": "mail.app", "recipient_configured": True,
                    "error": (redact(err) or "Mail.app send failed") + hint}
        except Exception as e:
            return {"ok": False, "via": "mail.app", "recipient_configured": True, "error": redact(e)}

    return {"ok": False, "error": "Set SMTP_HOST, SMTP_USER, SMTP_PASS (and optionally ALERT_EMAIL_TO) in .env"}
