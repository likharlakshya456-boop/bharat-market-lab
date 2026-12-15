"""Provider / freshness states: honest labels instead of implied liveness.

Covers:
  * cached research freshness metadata (fresh vs stale);
  * pulse age labels (fresh / delayed / stale);
  * Dhan authentication failure: explicit re-authentication state, no
    provider body echoed, and no aggressive retry (cached).
  * environment-dependent robots/canonical behaviour.
"""
import io
import json
import os
import time
import unittest
import urllib.error
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import app as A
from sm import breakers as B
from sm import dhan_feed as D


class FreshnessTests(unittest.TestCase):
    def test_file_freshness_fresh_and_stale(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "backtest.json"
            p.write_text("{}")
            fresh = A.file_freshness(p)
            self.assertFalse(fresh["stale"])
            self.assertIn("as_of", fresh)
            old = time.time() - 3 * 86400
            os.utime(p, (old, old))
            stale = A.file_freshness(p)
            self.assertTrue(stale["stale"])
            self.assertGreaterEqual(stale["age_days"], 2.9)

    def test_pulse_age_state_labels(self):
        from sm import feed as F
        saved = F.STATE["time"]
        try:
            for seconds, label in ((0, "fresh"), (120, "delayed"), (1200, "stale")):
                F.STATE["time"] = time.strftime("%Y-%m-%dT%H:%M:%S+00:00",
                                               time.gmtime(time.time() - seconds))
                self.assertEqual(F.pulse()["age_state"], label, seconds)
        finally:
            F.STATE["time"] = saved

    def test_robots_is_noindex_unless_production_origin_and_flag(self):
        saved = dict(os.environ)
        try:
            os.environ["PUBLIC_ORIGIN"] = ""
            os.environ["SEO_INDEXABLE"] = "0"
            self.assertEqual(A.robots_header(), "noindex, nofollow, noarchive")
            os.environ["PUBLIC_ORIGIN"] = "https://example.test"
            self.assertEqual(A.robots_header(), "noindex, nofollow, noarchive")
            os.environ["SEO_INDEXABLE"] = "1"
            self.assertIsNone(A.robots_header())
            # an http origin is never indexable
            os.environ["PUBLIC_ORIGIN"] = "http://example.test"
            self.assertEqual(A.robots_header(), "noindex, nofollow, noarchive")
        finally:
            os.environ.clear()
            os.environ.update(saved)


class DhanStateTests(unittest.TestCase):
    def setUp(self):
        D._STATUS_CACHE.update(at=0, data=None)
        D._ACCT_CACHE.update(at=0, data=None)
        self.patches = [mock.patch.object(D, "_creds", return_value=("client-id", "token-val"))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    @staticmethod
    def _err(code):
        return urllib.error.HTTPError("https://api.dhan.example/profile", code,
                                      "Unauthorized", {},
                                      io.BytesIO(b'{"errorCode":"DH-901","errorMessage":"Invalid token SECRET"}'))

    def test_status_401_is_explicit_reauth_and_does_not_echo_body(self):
        with mock.patch.object(D, "_get", side_effect=self._err(401)):
            out = D.status()
        self.assertTrue(out["auth_error"])
        self.assertIn("401", out["error"])
        self.assertNotIn("DH-901", out["error"])
        self.assertNotIn("SECRET", out["error"])

    def test_status_healthy(self):
        def fake(path):
            if path == "/profile":
                return {"dataPlan": "active", "dataValidity": "2027-01-01", "tokenValidity": "2027-01-01"}
            return {"availabelBalance": 1000}
        with mock.patch.object(D, "_get", side_effect=fake):
            out = D.status()
        self.assertTrue(out["connected"])
        self.assertTrue(out["live_data"])
        self.assertFalse(out.get("auth_error"))

    def test_status_without_credentials_is_unavailable(self):
        with mock.patch.object(D, "_creds", return_value=("", "")):
            out = D.status()
        self.assertFalse(out["connected"])
        self.assertIn("missing", out["error"])

    def test_account_401_is_cached_instead_of_retried(self):
        calls = {"n": 0}

        def raising(path):
            calls["n"] += 1
            raise self._err(401)
        with mock.patch.object(D, "_get", side_effect=raising):
            first = D.account(force=True)
            self.assertTrue(first["auth_error"])
            n_first = calls["n"]
            second = D.account()          # within the 5-minute auth cache
        self.assertEqual(calls["n"], n_first)
        self.assertTrue(second["auth_error"])

    def test_repeat_status_after_401_backs_off_without_a_second_request(self):
        B.reset()
        calls = {"n": 0}

        def fake_urlopen(req, timeout=8):
            calls["n"] += 1
            raise self._err(401)
        try:
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                first = D.status()
                self.assertTrue(first.get("auth_error"))
                self.assertEqual(calls["n"], 1)
                second = D.status()
            self.assertTrue(second.get("backoff"))
            self.assertFalse(second["connected"])
            self.assertGreater(second["retry_after_sec"], 0)
            self.assertEqual(calls["n"], 1)          # breaker short-circuited the repeat
        finally:
            B.reset()


if __name__ == "__main__":
    unittest.main()
