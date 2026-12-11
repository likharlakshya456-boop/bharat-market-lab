import unittest
from engines.sweep_choch import (
    SetupState,
    compute_atr,
    detect_choch,
    detect_displacement,
    detect_fvg,
    detect_liquidity_sweep,
    score_and_size,
)


class TestSweepChoch(unittest.TestCase):
    def test_atr_and_sweep(self):
        candles = [
            {"o": 100, "h": 105, "l": 99, "c": 102},
            {"o": 102, "h": 104, "l": 98.5, "c": 101},
        ]
        atr = compute_atr(candles)
        self.assertGreater(atr, 0)
        sweep = detect_liquidity_sweep(candles, level=100.0, side="LONG", atr=atr)
        self.assertIsNotNone(sweep)
        self.assertEqual(sweep["type"], "SELL_SIDE_SWEEP")

    def test_displacement_and_fvg_and_choch(self):
        candles = [
            {"o": 100, "h": 102, "l": 99, "c": 101},
            {"o": 101, "h": 108, "l": 100.5, "c": 107.5},
            {"o": 107.0, "h": 110, "l": 106.5, "c": 109.8},
        ]
        disp = detect_displacement(candles, atr=3.0, min_body_atr=0.6)
        self.assertIsNotNone(disp)
        self.assertEqual(disp["direction"], "BULLISH")
        fvg = detect_fvg(candles)
        self.assertIsNotNone(fvg)
        self.assertEqual(fvg["direction"], "BULLISH")
        choch = detect_choch(candles, swing_high=106.0, swing_low=99.0, prev_trend="BEARISH")
        self.assertIsNotNone(choch)
        self.assertEqual(choch["new_trend"], "BULLISH")

    def test_score_and_size_manual_only(self):
        res = score_and_size(
            "RELIANCE", "LONG", entry=1000.0, sl=990.0,
            sweep={"type": "SELL_SIDE_SWEEP"}, disp={"direction": "BULLISH"},
            choch={"event": "CHoCH"}, fvg={"direction": "BULLISH"},
            capital=100000.0, risk_pct=0.5, cost_per_share=0.5,
        )
        self.assertEqual(res["execution_mode"], "MANUAL_ONLY")
        self.assertEqual(res["state"], SetupState.ENTRY_READY.value)
        self.assertGreater(res["qty"], 0)
        self.assertGreaterEqual(res["net_rr"], 1.8)


if __name__ == "__main__":
    unittest.main()
