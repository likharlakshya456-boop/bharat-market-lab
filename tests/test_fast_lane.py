"""Fast lane: indices + open positions re-quoted every few seconds."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sm import feed as F
from sm import upstox as UX


class TestFastSyms(unittest.TestCase):
    def test_always_includes_indices(self):
        with tempfile.TemporaryDirectory() as tmp:
            syms = F.fast_syms(data_dir=tmp)
        for k in F.INDICES:
            self.assertIn(k, syms)
        self.assertIn("FINNIFTY", syms)
        self.assertIn("MIDCPNIFTY", syms)

    def test_reads_open_positions(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "paper_portfolio.json").write_text(json.dumps({
                "positions": [{"sym": "hpl"}, {"sym": "RELIANCE"}, {"sym": "RELIANCE"}],
            }))
            syms = F.fast_syms(data_dir=tmp)
        self.assertIn("HPL", syms)
        self.assertIn("RELIANCE", syms)
        self.assertEqual(len([s for s in syms if s == "RELIANCE"]), 1)

    def test_missing_portfolio_is_harmless(self):
        with tempfile.TemporaryDirectory() as tmp:
            syms = F.fast_syms(data_dir=tmp)
        self.assertIn("NIFTY", syms)


class TestQuotesPrimeCache(unittest.TestCase):
    def test_batch_read_fills_single_symbol_cache(self):
        fake = {"data": {"token_data": {"NSE_EQ|INE001": {
            "lastPrice": 100.0, "closePrice": 95.0, "volume": 1000,
            "ohlc": {"open": 96, "high": 101, "low": 94}}}}}
        with mock.patch.object(UX, "instruments", return_value={"X": "NSE_EQ|INE001"}), \
             mock.patch.object(UX, "get_json", return_value=fake), \
             mock.patch.dict(UX._quote_cache, clear=True):
            out = UX.quotes(["X"])
            self.assertEqual(out["X"]["last"], 100.0)
            self.assertIn("NSE_EQ|INE001", UX._quote_cache)
            cached = UX._quote_cache["NSE_EQ|INE001"][1]
            self.assertEqual(cached["last"], 100.0)

    def test_cached_quote_skips_network(self):
        with mock.patch.object(UX, "get_json", side_effect=AssertionError("network hit")), \
             mock.patch.dict(UX._quote_cache, clear=True):
            UX._quote_cache["NSE_INDEX|Nifty 50"] = (1e18, {"last": 25900.0, "prev": 25800.0,
                                                            "open": 0, "high": 0, "low": 0, "time": 1e18})
            q = UX.quote("NIFTY", ttl=60)
        self.assertEqual(q["last"], 25900.0)


if __name__ == "__main__":
    unittest.main()
