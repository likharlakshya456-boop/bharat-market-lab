"""Alert privacy & administration.

The public status route used to hand out the recipient address and delivery
config to anyone, and anyone could toggle or send alerts. These tests pin the
safe behaviour:
  * the public payload carries no address, SMTP host/user or raw error text;
  * alert administration fails closed without a session or operator token;
  * the mutating routes are wired through the same access check.
No real address or secret appears in this file.
"""
import io
import json
import os
import re
import unittest
from pathlib import Path

import app as A
from sm import alerts as AL

ROOT = Path(__file__).resolve().parent.parent


class FakeHandler:
    def __init__(self, headers=None):
        self.headers = headers or {}


class AlertPrivacyTests(unittest.TestCase):
    def setUp(self):
        self.saved_env = dict(os.environ)
        self.saved_watch = dict(A.ALERT_WATCH)
        # explicit empties win over any local .env values (setdefault semantics)
        os.environ["ALERTS_ADMIN_TOKEN"] = ""
        os.environ["ALERT_EMAIL_TO"] = ""

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.saved_env)
        A.ALERT_WATCH.clear()
        A.ALERT_WATCH.update(self.saved_watch)

    def test_anonymous_without_token_is_denied(self):
        self.assertFalse(A.alert_access(FakeHandler(), None))

    def test_operator_token_grants_access_and_wrong_token_is_denied(self):
        os.environ["ALERTS_ADMIN_TOKEN"] = "test-token-not-a-secret"
        self.assertTrue(A.alert_access(FakeHandler({"X-Alert-Token": "test-token-not-a-secret"}), None))
        self.assertFalse(A.alert_access(FakeHandler({"X-Alert-Token": "wrong"}), None))
        self.assertFalse(A.alert_access(FakeHandler(), None))

    def test_signed_in_user_grants_access(self):
        self.assertTrue(A.alert_access(FakeHandler(), {"id": "user-1", "email": "someone"}))

    def test_public_status_payload_leaks_nothing_private(self):
        os.environ["ALERT_EMAIL_TO"] = "secret-person@example.com"
        os.environ["SMTP_HOST"] = "smtp.example.com"
        os.environ["SMTP_USER"] = "smtp-user"
        A.ALERT_WATCH.update(last_error="login failed for secret-person@example.com at smtp.example.com",
                             sent_today=["INFY", "TCS"], last_sent="14 Dec 10:00 IST · 2 via smtp")
        d = A.alert_status_payload(False)
        text = json.dumps(d)
        self.assertNotIn("secret-person", text)
        self.assertNotIn("@", text)
        self.assertNotIn("smtp.example.com", text)
        self.assertNotIn("INFY", text)          # symbols are not public either
        self.assertEqual(d["sent_today"], 2)    # only the count
        self.assertIs(d["last_error"], True)    # only a boolean
        self.assertFalse(d["authorized"])
        self.assertEqual(set(d), {"enabled", "market", "delivery", "recipient_configured",
                                  "sent_today", "last_check", "last_sent", "last_error", "authorized"})

    def test_send_result_is_sanitised(self):
        res = A.alert_send_result({"ok": False, "via": "smtp", "to": "x@y.example",
                                   "error": "auth failed for x@y.example"})
        self.assertNotIn("to", res)
        self.assertNotIn("x@y.example", res["error"])
        self.assertFalse(res["ok"])

    def test_recipient_has_no_builtin_default(self):
        self.assertEqual(AL.recipient(), "")
        src = (ROOT / "sm" / "alerts.py").read_text()
        self.assertNotIn("DEFAULT_TO", src)
        self.assertNotIn("gmail.com", src)

    def test_mutating_routes_require_admin_access(self):
        src = (ROOT / "app.py").read_text()
        for path in ("/api/alerts/email", "/api/alerts/toggle", "/api/alerts/entry-ready"):
            i = src.index(f'u.path == "{path}"')
            block = src[i:i + 700]
            self.assertIn("alert_access(self, row)", block, f"{path} is not access-checked")
        self.assertNotIn('"to": AL.recipient()', src)


class JsonResponseTests(unittest.TestCase):
    class Capture:
        def __init__(self, headers=None):
            self.headers = headers or {}
            self.sent = {}
            self.wfile = io.BytesIO()
            self.close_connection = False

        def send_response(self, code):
            self.sent["code"] = code

        def send_header(self, key, value):
            self.sent.setdefault(key, []).append(value)

        def end_headers(self):
            pass

    def test_large_json_is_gzipped_when_accepted(self):
        import gzip
        h = self.Capture({"Accept-Encoding": "gzip, deflate"})
        A.send_json(h, {"rows": ["BHARAT"] * 400})
        self.assertEqual(h.sent["Content-Encoding"], ["gzip"])
        self.assertIn("Accept-Encoding", h.sent["Vary"][0])
        body = gzip.decompress(h.wfile.getvalue())
        self.assertEqual(json.loads(body)["rows"][0], "BHARAT")

    def test_small_json_and_clients_without_gzip_are_plain(self):
        h = self.Capture({"Accept-Encoding": "gzip"})
        A.send_json(h, {"ok": True})
        self.assertNotIn("Content-Encoding", h.sent)
        h2 = self.Capture()
        A.send_json(h2, {"rows": ["x"] * 400})
        self.assertNotIn("Content-Encoding", h2.sent)
        self.assertEqual(h2.sent["Cache-Control"], ["no-store"])

    def test_public_cache_header_is_opt_in(self):
        h = self.Capture()
        A.send_json(h, {"market": "closed"}, cache="public, max-age=2")
        self.assertEqual(h.sent["Cache-Control"], ["public, max-age=2"])


if __name__ == "__main__":
    unittest.main()
