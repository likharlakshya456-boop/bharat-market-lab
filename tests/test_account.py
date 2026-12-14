import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import account as AC
import pay as PAY


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.dir.name) / "app.db"
        self.con = AC._connect(self.db_path)
        AC.init(self.con)

    def tearDown(self):
        self.con.close()
        self.dir.cleanup()

    def test_upsert_google_user_and_session(self):
        profile = {"sub": "g1", "email": "A@Example.com", "name": "A User", "picture": "http://x/p.png", "email_verified": True}
        user = AC.upsert_google_user(self.con, profile, ip="1.2.3.4")
        self.assertEqual(user["email"], "a@example.com")
        self.assertEqual(user["plan"], "free")
        token, _ = AC.create_session(self.con, user["id"], ip="1.2.3.4")
        row = AC.session_user(self.con, token)
        self.assertEqual(row["email"], "a@example.com")
        AC.delete_session(self.con, token)
        self.assertIsNone(AC.session_user(self.con, token))

    def test_unverified_email_rejected(self):
        with self.assertRaises(ValueError):
            AC.upsert_google_user(self.con, {"sub": "g2", "email": "b@x.com", "email_verified": False})

    def test_set_plan(self):
        user = AC.upsert_google_user(self.con, {"sub": "g3", "email": "c@x.com", "email_verified": True})
        AC.set_plan(self.con, user["id"], "pro", until="2027-01-01T00:00:00+00:00")
        fresh = AC.get_user(self.con, user["id"])
        self.assertEqual(fresh["plan"], "pro")
        self.assertTrue(fresh["plan_until"].startswith("2027"))


class PaymentConfigTests(unittest.TestCase):
    def test_not_configured_by_default(self):
        # ensure env not set in this test
        old = {k: os.environ.pop(k, None) for k in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET")}
        try:
            self.assertFalse(PAY.configured())
            cfg = PAY.public_config()
            self.assertFalse(cfg["configured"])
            self.assertEqual(cfg["key_id"], "")
        finally:
            for k, v in old.items():
                if v is not None:
                    os.environ[k] = v

    def test_order_dedupe_replays_and_expires(self):
        dd = PAY.OrderDeduper(ttl=0.05)
        self.assertIsNone(dd.get("u1", "pro"))
        dd.put("u1", "pro", {"ok": True, "order": {"id": "order_1"}})
        self.assertEqual(dd.get("u1", "pro")["order"]["id"], "order_1")
        self.assertIsNone(dd.get("u1", "pro_year"))   # different plan
        self.assertIsNone(dd.get("u2", "pro"))        # different user
        time.sleep(0.08)
        self.assertIsNone(dd.get("u1", "pro"))        # expired

    def test_signature_verification(self):
        old = {k: os.environ.get(k) for k in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET")}
        os.environ["RAZORPAY_KEY_ID"] = "rzp_test_123"
        os.environ["RAZORPAY_KEY_SECRET"] = "secret_abc"
        try:
            # compute expected
            import hmac, hashlib
            body = b"order_1|pay_1"
            sig = hmac.new(b"secret_abc", body, hashlib.sha256).hexdigest()
            self.assertTrue(PAY.verify_payment_signature(order_id="order_1", payment_id="pay_1", signature=sig))
            self.assertFalse(PAY.verify_payment_signature(order_id="order_1", payment_id="pay_1", signature="bad"))
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


if __name__ == "__main__":
    unittest.main()
