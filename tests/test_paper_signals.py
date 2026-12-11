import unittest

from paper import _buyers_pct_from_bars, _rsi_from_closes, _rsi5m_from_bars, _structure_label, size_intraday
from engines.quant import score_setup


class TestBarsIndicators(unittest.TestCase):
    def test_rsi_all_up_is_100(self):
        closes = [100.0 + i for i in range(20)]
        self.assertEqual(_rsi_from_closes(closes), 100.0)

    def test_rsi_needs_enough_history(self):
        self.assertEqual(_rsi_from_closes([100.0, 101.0, 102.0]), 0.0)

    def test_rsi5m_from_bars(self):
        bars = [[c, c + 0.5, c - 0.5, c + 1] for c in range(100, 120)]
        self.assertEqual(_rsi5m_from_bars(bars), 100.0)

    def test_buyers_pct_from_bars(self):
        up = [[10, 12, 9, 11] for _ in range(12)]      # close above open every bar
        self.assertEqual(_buyers_pct_from_bars(up), 100.0)
        down = [[12, 13, 9, 10] for _ in range(12)]    # close below open every bar
        self.assertEqual(_buyers_pct_from_bars(down), 0.0)

    def test_buyers_pct_empty_is_neutral(self):
        self.assertEqual(_buyers_pct_from_bars([]), 50.0)


class TestQuantReadFields(unittest.TestCase):
    def test_score_reads_nested_ready_payload(self):
        row = {
            "sym": "INFY",
            "chg_pct": 2.0,
            "read": {"struct": {"type": "BOS", "dir": "bull"}, "ob": {"lo": 1, "hi": 2}},
        }
        res = score_setup(row, "BULLISH")
        # displacement (12) + structure (30) + neutral flow (15) + base R:R (20) = 77
        self.assertEqual(res["score_120"], 77)
        self.assertIsNone(res["veto"])
        self.assertIn("BOS", res["setup"])

    def test_low_displacement_is_vetoed(self):
        res = score_setup({"sym": "X", "chg_pct": 0.1, "read": {}}, "BULLISH")
        self.assertIsNotNone(res["veto"])


class TestIntradaySizing(unittest.TestCase):
    def test_stop_is_eight_tenths_of_a_percent(self):
        stop, qty = size_intraday(1000.0, 100000, 1.0)
        self.assertEqual(stop, 8.0)
        self.assertEqual(qty, 100)         # ₹1000 risk would buy 125, cash caps at 100

    def test_penny_stock_never_gets_negative_stop(self):
        stop, qty = size_intraday(0.82, 100000, 1.0)
        self.assertEqual(stop, 0.01)       # one-tick floor, not ₹1
        self.assertGreater(qty, 0)
        self.assertGreater(0.82 - stop, 0)

    def test_position_value_never_exceeds_cash(self):
        for ltp in (27.9, 610.8, 5000.0):
            stop, qty = size_intraday(ltp, 100000, 1.0)
            self.assertLessEqual(qty * ltp, 100000 + ltp)   # integer-share rounding

    def test_cannot_afford_one_share(self):
        stop, qty = size_intraday(250000.0, 100000, 1.0)
        self.assertEqual(qty, 0)

    def test_invalid_price(self):
        self.assertEqual(size_intraday(0, 100000, 1.0), (0.0, 0))


class TestStructureLabel(unittest.TestCase):
    def test_uses_read_structure(self):
        self.assertEqual(_structure_label({"struct": {"type": "CHoCH", "dir": "bull"}}, "BUY"), "Bullish CHoCH")
        self.assertEqual(_structure_label({}, "SHORT"), "Bearish Structure")


if __name__ == "__main__":
    unittest.main()
