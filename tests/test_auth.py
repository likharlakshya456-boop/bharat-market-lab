import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SESSION_SECRET", "test-secret-for-auth-tests")

import auth as AU


class SessionTests(unittest.TestCase):
    def test_roundtrip(self):
        user = {"sub": "123", "email": "a@b.com", "name": "A B", "picture": "https://x/y.png"}
        token = AU.make_session(user)
        payload = AU.read_session(token)
        self.assertIsNotNone(payload)
        self.assertEqual(payload["sub"], "123")
        self.assertEqual(payload["email"], "a@b.com")

    def test_tampered_token_rejected(self):
        user = {"sub": "123", "email": "a@b.com", "name": "A", "picture": ""}
        token = AU.make_session(user)
        body, sig = token.split(".")
        forged = ("A" if body[0] != "A" else "B") + body[1:] + "." + sig
        self.assertIsNone(AU.read_session(forged))
        bad_sig = body + "." + ("0" * len(sig))
        self.assertIsNone(AU.read_session(bad_sig))

    def test_expired_token_rejected(self):
        user = {"sub": "123", "email": "a@b.com", "name": "A", "picture": ""}
        token = AU.make_session(user, ttl=-10)
        self.assertIsNone(AU.read_session(token))

    def test_garbage_rejected(self):
        self.assertIsNone(AU.read_session("not-a-token"))
        self.assertIsNone(AU.read_session(""))


class UserStoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "users.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_upsert_and_watchlist(self):
        u = AU.upsert_user({"sub": "s1", "email": "x@y.z", "name": "X", "picture": ""}, path=self.path)
        self.assertEqual(u["watchlist"], [])
        saved = AU.set_watchlist("s1", ["reliance", "TCS", "reliance", " infy "], path=self.path)
        self.assertEqual(saved, ["RELIANCE", "TCS", "INFY"])
        # re-login must preserve the watchlist
        u2 = AU.upsert_user({"sub": "s1", "email": "x@y.z", "name": "X Renamed", "picture": "p"}, path=self.path)
        self.assertEqual(u2["watchlist"], ["RELIANCE", "TCS", "INFY"])
        self.assertEqual(u2["name"], "X Renamed")
        raw = json.loads(self.path.read_text())
        self.assertEqual(raw["s1"]["watchlist"], ["RELIANCE", "TCS", "INFY"])

    def test_watchlist_unknown_user(self):
        self.assertIsNone(AU.set_watchlist("nope", ["TCS"], path=self.path))


class _FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class VerifyGoogleTokenTests(unittest.TestCase):
    def setUp(self):
        self._env = os.environ.get("GOOGLE_CLIENT_ID")
        os.environ["GOOGLE_CLIENT_ID"] = "client-123.apps.googleusercontent.com"

    def tearDown(self):
        if self._env is None:
            os.environ.pop("GOOGLE_CLIENT_ID", None)
        else:
            os.environ["GOOGLE_CLIENT_ID"] = self._env

    def _info(self, **over):
        now = int(__import__("time").time())
        base = {"aud": "client-123.apps.googleusercontent.com", "iss": "https://accounts.google.com",
                "exp": now + 3600, "email_verified": "true", "sub": "g1",
                "email": "user@gmail.com", "name": "Test User", "picture": "https://pic"}
        base.update(over)
        return base

    def _verify_with(self, info):
        with patch.object(AU.urllib.request, "urlopen", return_value=_FakeResp(info)):
            return AU.verify_google_token("fake-credential")

    def test_valid_token(self):
        profile = self._verify_with(self._info())
        self.assertEqual(profile["email"], "user@gmail.com")
        self.assertEqual(profile["sub"], "g1")

    def test_wrong_audience_rejected(self):
        with self.assertRaises(ValueError):
            self._verify_with(self._info(aud="someone-elses-client"))

    def test_expired_rejected(self):
        with self.assertRaises(ValueError):
            self._verify_with(self._info(exp=1))

    def test_unverified_email_rejected(self):
        with self.assertRaises(ValueError):
            self._verify_with(self._info(email_verified="false"))

    def test_wrong_issuer_rejected(self):
        with self.assertRaises(ValueError):
            self._verify_with(self._info(iss="https://evil.example"))


class ConfigTests(unittest.TestCase):
    def test_not_configured_without_client_id(self):
        with patch.dict(os.environ, {"GOOGLE_CLIENT_ID": ""}):
            self.assertFalse(AU.configured())
            with self.assertRaises(ValueError):
                AU.verify_google_token("x")


if __name__ == "__main__":
    unittest.main()
