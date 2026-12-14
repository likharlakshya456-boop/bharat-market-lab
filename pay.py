"""Razorpay payment gateway integration (real, signature-verified).

No keys are hardcoded. When RAZORPAY_KEY_ID/RAZORPAY_KEY_SECRET are missing, the
API reports "not configured" honestly and the UI shows a safe manual-contact
fallback instead of pretending payment works.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import threading
import time
from urllib.request import Request, urlopen

KEY_ID = lambda: (os.environ.get("RAZORPAY_KEY_ID") or "").strip()
KEY_SECRET = lambda: (os.environ.get("RAZORPAY_KEY_SECRET") or "").strip()
WEBHOOK_SECRET = lambda: (os.environ.get("RAZORPAY_WEBHOOK_SECRET") or "").strip()


def configured():
    return bool(KEY_ID() and KEY_SECRET())


def public_config():
    return {
        "configured": configured(),
        "key_id": KEY_ID() if configured() else "",
        "currency": "INR",
        "name": "Bharat Market Lab",
        "description": "Bharat Market Lab subscription",
    }


def _auth_header():
    token = base64.b64encode(f"{KEY_ID()}:{KEY_SECRET()}".encode()).decode()
    return {"Authorization": f"Basic {token}", "Content-Type": "application/json"}


def create_order(*, amount_paise, currency="INR", receipt="", notes=None):
    if not configured():
        raise ValueError("Payment gateway is not configured (missing RAZORPAY_KEY_ID/RAZORPAY_KEY_SECRET)")
    amount_paise = int(amount_paise)
    if amount_paise < 100:
        raise ValueError("Amount too small")
    payload = {
        "amount": amount_paise,
        "currency": currency,
        "receipt": receipt[:40] or "bml",
        "notes": notes or {},
    }
    req = Request("https://api.razorpay.com/v1/orders", data=json.dumps(payload).encode(),
                  headers=_auth_header(), method="POST")
    try:
        with urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        detail = getattr(e, "read", lambda: b"")()
        if detail:
            try:
                detail = json.loads(detail.decode()).get("error", {}).get("description") or detail.decode()[:200]
            except Exception:
                detail = str(detail)[:200]
            raise ValueError(f"Razorpay order failed: {detail}") from e
        raise ValueError(f"Razorpay order failed: {e}") from e


def verify_payment_signature(*, order_id, payment_id, signature):
    if not configured():
        raise ValueError("Payment gateway is not configured")
    body = f"{order_id}|{payment_id}".encode()
    expected = hmac.new(KEY_SECRET().encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, (signature or "").strip())


def verify_webhook(body_bytes, signature):
    secret = WEBHOOK_SECRET()
    if not secret:
        return False
    expected = hmac.new(secret.encode(), body_bytes, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, (signature or "").strip())


class OrderDeduper:
    """Replays a recent create-order result instead of creating duplicates.

    A double-clicked or retried checkout must not open two gateway orders for
    the same user and plan. Scoped to this server process, which is the only
    process serving the app; entries expire after `ttl` seconds.
    """

    def __init__(self, ttl=120):
        self.ttl = ttl
        self._lock = threading.Lock()
        self._recent = {}

    def get(self, user_id, plan_id):
        with self._lock:
            rec = self._recent.get((user_id, plan_id))
            if rec and time.time() - rec[0] < self.ttl:
                return rec[1]
            self._recent.pop((user_id, plan_id), None)
            return None

    def put(self, user_id, plan_id, payload):
        with self._lock:
            self._recent[(user_id, plan_id)] = (time.time(), payload)
