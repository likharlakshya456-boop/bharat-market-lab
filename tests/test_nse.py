import os
import time
import unittest
from unittest import mock

from sm import feed as F
from sm import nse as NSE


def _rows():
    return [
        {"index": "NIFTY 50", "indexSymbol": "NIFTY 50", "last": 25728.55,
         "previousClose": 25660.25, "open": 25709.6, "high": 25819.6, "low": 25543.3},
        {"index": "NIFTY BANK", "indexSymbol": "NIFTY BANK", "last": "55,123.45",
         "previousClose": 54900.0, "open": 55010.0, "high": 55200.0, "low": 54800.0},
        {"index": "SENSEX", "indexSymbol": "SENSEX", "last": 83839.77,
         "previousClose": 84512.45, "open": 84600.51, "high": 84804.73, "low": 83792.71},
    ]


class TestNseParse(unittest.TestCase):
    def test_parse_maps_nse_indices_only(self):
        out = NSE.parse(_rows(), fetch_time=1000.0)
        self.assertEqual(out["NIFTY"]["last"], 25728.55)
        self.assertEqual(out["NIFTY"]["prev"], 25660.25)
        self.assertEqual(out["NIFTY"]["open"], 25709.6)
        self.assertEqual(out["BANKNIFTY"]["last"], 55123.45)  # comma string parsed
        self.assertNotIn("SENSEX", out)                       # BSE stays on Upstox
        self.assertIsNone(out["NIFTY"]["source_time"])        # no provider timestamp
        self.assertEqual(out["NIFTY"]["fetch_time"], 1000.0)

    def test_junk_rows_skipped_never_zero(self):
        out = NSE.parse([
            {"indexSymbol": "NIFTY 50", "last": "—", "previousClose": 1},
            {"indexSymbol": "NIFTY BANK", "last": 0, "previousClose": 1},
            {"indexSymbol": "NIFTY FIN SERVICE", "last": None, "previousClose": 1},
            "not-a-dict",
            None,
        ])
        self.assertEqual(out, {})

    def test_missing_prev_is_none_not_zero(self):
        out = NSE.parse([{"indexSymbol": "NIFTY 50", "last": 100}])
        self.assertEqual(out["NIFTY"]["last"], 100.0)
        self.assertIsNone(out["NIFTY"]["prev"])


class TestNseCache(unittest.TestCase):
    def setUp(self):
        NSE._cache.update(at=0.0, rows=[], fetch_time=None, parsed={})
        NSE._opener = None
        self.real_fetch = NSE.fetch_all

    def tearDown(self):
        NSE.fetch_all = self.real_fetch
        NSE._cache.update(at=0.0, rows=[], fetch_time=None, parsed={})

    def test_indices_cached_within_ttl(self):
        calls = {"n": 0}

        def fetch(timeout=15):
            calls["n"] += 1
            return {"data": _rows()}

        NSE.fetch_all = fetch
        NSE.quote("NIFTY")
        NSE.quote("BANKNIFTY")
        self.assertEqual(calls["n"], 1)
        NSE._cache["at"] = 0.0  # expire
        NSE.quote("NIFTY")
        self.assertEqual(calls["n"], 2)

    def test_stale_cache_returned_on_fetch_failure(self):
        NSE.fetch_all = lambda timeout=15: {"data": _rows()}
        good = NSE.quote("NIFTY")
        self.assertIsNotNone(good)

        def boom(timeout=15):
            raise ConnectionError("down")

        NSE.fetch_all = boom
        NSE._cache["at"] = 0.0  # force refetch attempt
        stale = NSE.quote("NIFTY")
        self.assertEqual(stale["last"], good["last"])
        self.assertEqual(stale["fetch_time"], good["fetch_time"])

    def test_unmapped_symbol_never_fetches(self):
        NSE.fetch_all = lambda timeout=15: (_ for _ in ()).throw(AssertionError("fetch"))
        self.assertIsNone(NSE.quote("SENSEX"))


class TestFeedPrefersNse(unittest.TestCase):
    def test_quote_uses_nse_for_nse_indices(self):
        nse_q = {"last": 25728.55, "prev": 25660.25, "open": 25709.6,
                 "high": 25819.6, "low": 25543.3, "fetch_time": time.time(),
                 "source_time": None, "source_time_quality": "unavailable"}
        with mock.patch.object(F.NSE, "quote", return_value=nse_q), \
                mock.patch.object(F.UX, "quote", side_effect=AssertionError("upstox called")):
            env = F.quote("NIFTY")
        self.assertEqual(env["source"], "nse")
        self.assertEqual(env["ltp"], 25728.55)
        self.assertEqual(env["prev_close"], 25660.25)
        self.assertEqual(env["freshness_basis"], "fetch_time_only")

    def test_quote_falls_back_to_upstox_when_nse_missing(self):
        ux_q = {"last": 83839.77, "prev": 84512.45, "open": 84600.51,
                "high": 84804.73, "low": 83792.71, "fetch_time": time.time(),
                "source_time": None, "source_time_quality": "unavailable"}
        with mock.patch.object(F.NSE, "quote", return_value=None) as nse_mock, \
                mock.patch.object(F.UX, "quote", return_value=ux_q):
            env = F.quote("SENSEX")
        nse_mock.assert_not_called()  # BSE index: NSE has no print for it
        self.assertEqual(env["source"], "upstox")
        self.assertEqual(env["ltp"], 83839.77)

    def test_stale_nse_cache_falls_back_to_upstox_in_session(self):
        # Breaker-open stale cache (>30s old while open) must not mask Upstox.
        stale_q = {"last": 1.0, "prev": 1.0, "open": 1.0, "high": 1.0, "low": 1.0,
                   "fetch_time": time.time() - 120, "source_time": None,
                   "source_time_quality": "unavailable"}
        ux_q = {"last": 25728.55, "prev": 25660.25, "open": 25709.6,
                "high": 25819.6, "low": 25543.3, "fetch_time": time.time(),
                "source_time": None, "source_time_quality": "unavailable"}
        with mock.patch.object(F.M, "market_status", return_value="open"), \
                mock.patch.object(F.NSE, "quote", return_value=stale_q), \
                mock.patch.object(F.UX, "quote", return_value=ux_q):
            env = F.quote("NIFTY")
        self.assertEqual(env["source"], "upstox")

    def test_quote_falls_back_when_nse_raises(self):
        ux_q = {"last": 25728.55, "prev": 25660.25, "open": 25709.6,
                "high": 25819.6, "low": 25543.3, "fetch_time": time.time(),
                "source_time": None, "source_time_quality": "unavailable"}
        with mock.patch.object(F.NSE, "quote", side_effect=ConnectionError("down")), \
                mock.patch.object(F.UX, "quote", return_value=ux_q):
            env = F.quote("NIFTY")
        self.assertEqual(env["source"], "upstox")


class TestNsePollCadence(unittest.TestCase):
    def test_poll_interval_default_and_env(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(NSE.poll_interval(), 1.0)
        with mock.patch.dict(os.environ, {"BML_NSE_POLL_SEC": "5"}):
            self.assertEqual(NSE.poll_interval(), 5.0)
        with mock.patch.dict(os.environ, {"BML_NSE_POLL_SEC": "bogus"}):
            self.assertEqual(NSE.poll_interval(), 1.0)
        with mock.patch.dict(os.environ, {"BML_NSE_POLL_SEC": "9999"}):
            self.assertEqual(NSE.poll_interval(), 60.0)
        with mock.patch.dict(os.environ, {"BML_NSE_POLL_SEC": "0"}):
            self.assertEqual(NSE.poll_interval(), 1.0)

    def test_session_ttl_two_seconds_open_thirty_closed(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with mock.patch.object(NSE._M, "market_status", return_value="open"):
                self.assertEqual(NSE._session_ttl(), 1.0)
            with mock.patch.object(NSE._M, "market_status", return_value="pre-open"):
                self.assertEqual(NSE._session_ttl(), 1.0)
            with mock.patch.object(NSE._M, "market_status", return_value="closed"):
                self.assertEqual(NSE._session_ttl(), 30.0)
            self.assertEqual(NSE._session_ttl(7), 7.0)  # explicit ttl wins


if __name__ == "__main__":
    unittest.main()
