"""Deterministic tests for the per-provider circuit breaker (injectable clock)."""
import io
import unittest
import urllib.error
from unittest import mock

from sm import breakers as B
from sm import dhan_feed as D


class BreakerTests(unittest.TestCase):
    def setUp(self):
        B.reset()
        self.now = 1_000_000.0

    def tearDown(self):
        B.reset()

    def _fail(self, n, prov="yahoo", **kw):
        for _ in range(n):
            B.record(prov, False, now=self.now, **kw)

    def test_provider_mapping(self):
        self.assertEqual(B.provider_for("https://query1.finance.yahoo.com/x"), "yahoo")
        self.assertEqual(B.provider_for("https://service.upstox.com/x"), "upstox")
        self.assertEqual(B.provider_for("https://www.nseindia.com/api/x"), "nse")
        self.assertEqual(B.provider_for("https://api.dhan.co/v2/profile"), "dhan")
        self.assertEqual(B.provider_for("https://news.google.com/rss"), "news")
        self.assertEqual(B.provider_for("https://example.test/x"), "other")
        self.assertEqual(B.provider_for(None), "other")

    def test_closed_breaker_allows_requests(self):
        self.assertTrue(B.allow("yahoo", now=self.now))
        self.assertFalse(B.is_open("yahoo", now=self.now))
        self.assertEqual(B.retry_after("yahoo", now=self.now), 0.0)
        self.assertEqual(B.snapshot(now=self.now), [])

    def test_failures_below_threshold_do_not_open(self):
        self._fail(B.FAIL_THRESHOLD - 1)
        self.assertTrue(B.allow("yahoo", now=self.now))
        self.assertFalse(B.is_open("yahoo", now=self.now))
        snap = B.snapshot(now=self.now)[0]
        self.assertEqual(snap["state"], "closed")
        self.assertEqual(snap["failures"], B.FAIL_THRESHOLD - 1)
        self.assertEqual(snap["total_failures"], B.FAIL_THRESHOLD - 1)

    def test_threshold_failure_opens_and_blocks(self):
        self._fail(B.FAIL_THRESHOLD)
        self.assertFalse(B.allow("yahoo", now=self.now))
        self.assertTrue(B.is_open("yahoo", now=self.now))
        self.assertGreater(B.retry_after("yahoo", now=self.now), 0)
        snap = B.snapshot(now=self.now)[0]
        self.assertEqual(snap["state"], "open")
        self.assertGreater(snap["retry_after_sec"], 0)
        self.assertIn("error", snap["last_error"].lower())

    def test_cooldown_expiry_allows_single_half_open_probe(self):
        self._fail(B.FAIL_THRESHOLD)
        until = B._state["yahoo"]["open_until"]
        before = until - 1.0
        self.assertFalse(B.allow("yahoo", now=before))
        # After cooldown: one probe allowed, a second concurrent caller is blocked.
        self.assertTrue(B.allow("yahoo", now=until + 0.1))
        self.assertFalse(B.allow("yahoo", now=until + 0.2))
        snap = B.snapshot(now=until + 0.3)[0]
        self.assertEqual(snap["state"], "half_open")

    def test_successful_probe_closes_and_resets_cooldown(self):
        self._fail(B.FAIL_THRESHOLD)
        until = B._state["yahoo"]["open_until"]
        self.assertTrue(B.allow("yahoo", now=until + 1))
        B.record("yahoo", True, now=until + 2)
        self.assertTrue(B.allow("yahoo", now=until + 3))
        snap = B.snapshot(now=until + 4)[0]
        self.assertEqual(snap["state"], "closed")
        self.assertEqual(snap["failures"], 0)
        self.assertEqual(snap["cooldown_sec"], B.COOLDOWN_SEC)
        self.assertEqual(snap["total_successes"], 1)
        self.assertEqual(snap["total_failures"], B.FAIL_THRESHOLD)

    def test_failed_probe_reopens_with_longer_capped_backoff(self):
        self._fail(B.FAIL_THRESHOLD)
        first_cooldown = B._state["yahoo"]["cooldown"]
        until = B._state["yahoo"]["open_until"]
        self.assertTrue(B.allow("yahoo", now=until + 1))
        B.record("yahoo", False, now=until + 2, error="still down")
        second_cooldown = B._state["yahoo"]["cooldown"]
        self.assertGreaterEqual(second_cooldown, first_cooldown)
        self.assertLessEqual(second_cooldown, B.MAX_COOLDOWN_SEC)
        self.assertFalse(B.allow("yahoo", now=until + 3))
        # Repeated failures never exceed the cap.
        for i in range(10):
            self.now = B._state["yahoo"]["open_until"] + 1
            B.allow("yahoo", now=self.now)
            B.record("yahoo", False, now=self.now + 0.5)
        self.assertEqual(B._state["yahoo"]["cooldown"], B.MAX_COOLDOWN_SEC)

    def test_rate_limit_opens_immediately_with_longer_hint(self):
        B.record("upstox", False, retry_after_sec=120.0, error="HTTP 429", now=self.now)
        self.assertFalse(B.allow("upstox", now=self.now))
        self.assertGreaterEqual(B.retry_after("upstox", now=self.now), 120.0)
        snap = B.snapshot(now=self.now)[0]
        self.assertEqual(snap["state"], "open")
        self.assertEqual(snap["failures"], 1)
        self.assertEqual(snap["last_error"], "HTTP 429")

    def test_success_resets_open_breaker(self):
        B.record("dhan", False, retry_after_sec=300.0, error="HTTP 401", now=self.now)
        self.assertFalse(B.allow("dhan", now=self.now))
        B.record("dhan", True, now=self.now + 1)
        self.assertTrue(B.allow("dhan", now=self.now + 2))
        self.assertEqual(B.snapshot(now=self.now + 2)[0]["state"], "closed")

    def test_breakers_are_isolated_per_provider(self):
        self._fail(B.FAIL_THRESHOLD, prov="yahoo")
        self.assertFalse(B.allow("yahoo", now=self.now))
        self.assertTrue(B.allow("upstox", now=self.now))
        names = [s["provider"] for s in B.snapshot(now=self.now)]
        self.assertEqual(names, ["yahoo"])

    def test_reset_clears_one_or_all(self):
        self._fail(B.FAIL_THRESHOLD, prov="yahoo")
        self._fail(B.FAIL_THRESHOLD, prov="upstox")
        B.reset("yahoo")
        self.assertTrue(B.allow("yahoo", now=self.now))
        self.assertFalse(B.allow("upstox", now=self.now))
        B.reset()
        self.assertTrue(B.allow("upstox", now=self.now))

    def test_breaker_open_error_is_readable(self):
        err = B.BreakerOpen("dhan", 42.4)
        self.assertEqual(err.provider, "dhan")
        self.assertIn("dhan", str(err))
        self.assertIn("42s", str(err))


class DhanBreakerTests(unittest.TestCase):
    def setUp(self):
        B.reset()
        D._STATUS_CACHE.update(at=0, data=None)
        D._ACCT_CACHE.update(at=0, data=None)
        self.patches = [mock.patch.object(D, "_creds", return_value=("client-id", "token-val"))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        B.reset()

    @staticmethod
    def _err(code):
        return urllib.error.HTTPError("https://api.dhan.co/v2/profile", code,
                                      "Unauthorized", {},
                                      io.BytesIO(b'{"errorCode":"DH-901","errorMessage":"bad"}'))

    def test_401_opens_breaker_and_second_call_does_not_hit_network(self):
        calls = {"n": 0}

        def fake_urlopen(req, timeout=8):
            calls["n"] += 1
            raise self._err(401)
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            with self.assertRaises(urllib.error.HTTPError):
                D._get("/profile")
            self.assertEqual(calls["n"], 1)
            self.assertFalse(B.allow("dhan"))
            with self.assertRaises(B.BreakerOpen):
                D._get("/profile")
            self.assertEqual(calls["n"], 1)       # breaker short-circuited it
        snap = [s for s in B.snapshot() if s["provider"] == "dhan"][0]
        self.assertEqual(snap["state"], "open")
        self.assertEqual(snap["last_error"], "HTTP 401")
        self.assertGreaterEqual(snap["retry_after_sec"], 290.0)

    def test_status_reports_backoff_while_breaker_open(self):
        B.record("dhan", False, retry_after_sec=300.0, error="HTTP 401")
        out = D.status()
        self.assertTrue(out.get("backoff"))
        self.assertFalse(out["connected"])
        self.assertGreater(out["retry_after_sec"], 0)
        self.assertIn("backed off", out["error"])

    def test_successful_get_closes_breaker(self):
        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"dataPlan":"active"}'
        B.record("dhan", False, retry_after_sec=300.0, error="HTTP 401")
        B.reset("dhan")
        with mock.patch("urllib.request.urlopen", return_value=Resp()):
            out = D._get("/profile")
        self.assertEqual(out["dataPlan"], "active")
        self.assertEqual(B.snapshot()[0]["state"], "closed")


if __name__ == "__main__":
    unittest.main()
