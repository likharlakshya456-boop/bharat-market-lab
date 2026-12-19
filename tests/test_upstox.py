import time
import unittest

import pandas as pd

from sm import feed as F
from sm import upstox as UX


class TestUpstoxQuote(unittest.TestCase):
    def setUp(self):
        UX._quote_cache.clear()
        self.real = UX.get_json
        # These tests exercise the Upstox fallback: stub NSE unavailable so
        # the live nseindia.com feed cannot leak real values into fixtures.
        self.real_nse_quote = F.NSE.quote
        F.NSE.quote = lambda sym, ttl=30.0: None

    def tearDown(self):
        UX.get_json = self.real
        F.NSE.quote = self.real_nse_quote
        UX._quote_cache.clear()

    def test_quote_parses_official_ohlc(self):
        UX.get_json = lambda url, timeout=15, retries=3: {"data": {"token_data": {
            "BSE_INDEX|SENSEX": {
                "lastPrice": 83839.77, "closePrice": 84512.45,
                "ohlc": {"open": 84600.51, "high": 84804.73, "low": 83792.71},
            }}}}
        q = UX.quote("SENSEX")
        self.assertEqual(q["last"], 83839.77)
        self.assertEqual(q["prev"], 84512.45)
        self.assertEqual(q["open"], 84600.51)
        self.assertEqual(q["high"], 84804.73)
        self.assertEqual(q["low"], 83792.71)

    def test_quote_is_cached(self):
        calls = {"n": 0}

        def get(url, timeout=15, retries=3):
            calls["n"] += 1
            return {"data": {"token_data": {"BSE_INDEX|SENSEX": {"lastPrice": 100, "closePrice": 99, "ohlc": {}}}}}
        UX.get_json = get
        UX.quote("SENSEX")
        UX.quote("SENSEX")
        self.assertEqual(calls["n"], 1)

    def test_missing_or_zero_quote_is_none(self):
        UX.get_json = lambda url, timeout=15, retries=3: {"data": {"token_data": {}}}
        self.assertIsNone(UX.quote("SENSEX"))
        UX._quote_cache.clear()
        UX.get_json = lambda url, timeout=15, retries=3: {"data": {"token_data": {
            "BSE_INDEX|SENSEX": {"lastPrice": 0, "closePrice": 1, "ohlc": {}}}}}
        self.assertIsNone(UX.quote("SENSEX"))

    def test_index_key_mapping(self):
        self.assertEqual(UX.INDEX_KEYS["SENSEX"], "BSE_INDEX|SENSEX")
        self.assertEqual(UX.INDEX_KEYS["NIFTY"], "NSE_INDEX|Nifty 50")

    def test_quote_does_not_invent_a_source_timestamp(self):
        """Upstox's public quote gives no trustworthy zoned quote instant."""
        UX.get_json = lambda url, timeout=15, retries=3: {"data": {"token_data": {
            "NSE_INDEX|Nifty 50": {
                "lastPrice": 25931.5, "closePrice": 25921.8,
                "lastTradeTime": "2026-12-14 15:30:00",   # unzoned, unusable as an instant
                "timestamp": 1797244200000,
                "ohlc": {"open": 25900.0, "high": 25950.0, "low": 25880.0,
                         "ts": 1797196200000},                # day start, not a tick time
            }}}}
        q = UX.quote("NIFTY")
        self.assertIsNone(q["source_time"])
        self.assertEqual(q["source_time_quality"], "unavailable")
        self.assertIsInstance(q["fetch_time"], float)
        self.assertEqual(q["provider_time_raw"]["lastTradeTime"], "2026-12-14 15:30:00")
        self.assertEqual(q["provider_time_raw"]["timestamp"], 1797244200000)

        # The shared quote envelope must say the age is receipt-based, not an
        # exchange tick, and must never show a source_time it does not have.
        env = F.quote("NIFTY")
        self.assertIsNone(env["source_time"])
        self.assertEqual(env["source_time_quality"], "unavailable")
        self.assertEqual(env["freshness_basis"], "fetch_time_only")
        self.assertNotIn("provider_time_raw", env)

    def test_batch_quotes_also_use_fetch_time_only(self):
        UX.get_json = lambda url, timeout=15, retries=3: {"data": {"token_data": {
            "NSE_INDEX|Nifty Bank": {
                "lastPrice": 64391.65, "closePrice": 64552.90,
                "lastTradeTime": "2026-12-14 15:30:00",
                "ohlc": {"open": 64500.0, "high": 64600.0, "low": 64300.0},
            }}}}
        q = F.quote("BANKNIFTY")
        self.assertIsNone(q["source_time"])
        self.assertEqual(q["source_time_quality"], "unavailable")
        self.assertEqual(q["freshness_basis"], "fetch_time_only")
        self.assertEqual(q["prev_close"], 64552.90)


class TestSensexCalibration(unittest.TestCase):
    def test_pins_last_low_and_high(self):
        closes = pd.Series([100.0, 90.0, 95.0, 99.0])
        q = {"last": 50.0, "low": 40.0, "high": 60.0}
        out = F.calibrate_index(closes, q)
        self.assertEqual(out.iloc[-1], 50.0)
        self.assertEqual(out.min(), 40.0)
        self.assertEqual(out.max(), 60.0)
        # Shape order is preserved: 100 was the high, 90 the low.
        self.assertEqual(out.iloc[0], 60.0)
        self.assertEqual(out.iloc[1], 40.0)
        self.assertTrue(out.iloc[2] > 40.0 and out.iloc[2] < 50.0)

    def test_missing_quote_is_noop(self):
        closes = pd.Series([1.0, 2.0, 3.0])
        self.assertIs(F.calibrate_index(closes, None), closes)

    def test_flat_series_does_not_divide_by_zero(self):
        closes = pd.Series([100.0, 100.0])
        out = F.calibrate_index(closes, {"last": 50.0, "low": 50.0, "high": 50.0})
        self.assertEqual(list(out), [50.0, 50.0])


class TestIndexPrevClose(unittest.TestCase):
    """Yahoo's chartPreviousClose lags during pre-open; Upstox has the official print."""

    def setUp(self):
        UX._quote_cache.clear()
        self.real = UX.get_json
        # Upstox fallback path only: stub NSE unavailable (see TestUpstoxQuote).
        self.real_nse_quote = F.NSE.quote
        F.NSE.quote = lambda sym, ttl=30.0: None

    def tearDown(self):
        UX.get_json = self.real
        F.NSE.quote = self.real_nse_quote
        UX._quote_cache.clear()

    def test_nifty_quote_uses_upstox_prev_not_yahoo(self):
        UX.get_json = lambda url, timeout=15, retries=3: {"data": {"token_data": {
            "NSE_INDEX|Nifty 50": {"lastPrice": 25590.35, "closePrice": 25719.45, "ohlc": {}}}}}
        q = F.quote("NIFTY")
        self.assertEqual(q["ltp"], 25590.35)
        self.assertEqual(q["prev"], 25719.45)
        self.assertAlmostEqual((q["ltp"] / q["prev"] - 1) * 100, -0.50, places=2)

    def test_banknifty_quote_uses_upstox_prev(self):
        UX.get_json = lambda url, timeout=15, retries=3: {"data": {"token_data": {
            "NSE_INDEX|Nifty Bank": {"lastPrice": 63536.35, "closePrice": 63869.55, "ohlc": {}}}}}
        q = F.quote("BANKNIFTY")
        self.assertEqual(q["prev"], 63869.55)
        self.assertAlmostEqual((q["ltp"] / q["prev"] - 1) * 100, -0.52, places=2)


class TestEquityQuotes(unittest.TestCase):
    def setUp(self):
        UX._quote_cache.clear()
        self.real_get = UX.get_json
        self.real_instr = dict(UX._INSTR)
        UX._INSTR.update(at=time.time(), map={"HPL": "NSE_EQ|INE495S01016"})

    def tearDown(self):
        UX.get_json = self.real_get
        UX._INSTR.update(self.real_instr)
        UX._quote_cache.clear()

    @staticmethod
    def _payload(url, timeout=15, retries=3):
        return {"data": {"token_data": {"NSE_EQ|INE495S01016": {
            "lastPrice": 300.4, "closePrice": 288.4, "volume": 52121,
            "ohlc": {"open": 300.4, "high": 300.4, "low": 300.4}}}}}

    def test_batch_quote_returns_official_nse_print(self):
        UX.get_json = self._payload
        q = UX.quotes(["HPL"])["HPL"]
        self.assertEqual(q["last"], 300.4)
        self.assertEqual(q["prev"], 288.4)          # yesterday's close, not Yahoo's stale one
        self.assertAlmostEqual((q["last"] / q["prev"] - 1) * 100, 4.16, places=2)
        self.assertEqual(q["volume"], 52121)

    def test_unknown_symbol_is_skipped_not_guessed(self):
        UX.get_json = self._payload
        self.assertEqual(UX.quotes(["NOSUCH"]), {})
        self.assertIsNone(UX.key_for("NOSUCH"))

    def test_feed_quote_prefers_upstox_for_stocks(self):
        UX.get_json = self._payload
        q = F.quote("HPL")
        self.assertEqual(q["ltp"], 300.4)
        self.assertEqual(q["prev"], 288.4)


if __name__ == "__main__":
    unittest.main()
