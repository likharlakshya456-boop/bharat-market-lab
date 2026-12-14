"""Send alert emails without leaking credentials.

Order of transport:
1. SMTP when SMTP_HOST/SMTP_USER/SMTP_PASS are set in .env (works on any OS).
2. macOS Mail.app via AppleScript when SMTP is not configured (uses the account
   already signed in on this Mac; first send may ask for Automation permission).
"""
import os
import re
import smtplib
import ssl
import subprocess
import sys
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")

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
    """Strip e-mail addresses and SMTP credentials from any error text."""
    _load_env()
    out = _EMAIL_RE.sub("[redacted]", str(text or ""))
    for key in ("SMTP_HOST", "SMTP_USER", "SMTP_PASS", "SMTP_FROM"):
        val = os.environ.get(key, "").strip()
        if val:
            out = out.replace(val, "[redacted]")
    return out[:200]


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
