"""Paper book must never fake a live fill or mark, and must enforce Index Options Only trading."""

import unittest
from unittest.mock import patch

import paper as P


class TestPaperLiveFill(unittest.TestCase):
    def setUp(self):
        self.state = {
            "initial_capital": 100000.0, "cash": 100000.0,
            "positions": [], "closed_trades": [], "agent_log": [],
        }

    def _place_option(self, ltp, basis, und="NIFTY", strike=25000, opt_type="CE", qty=1):
        with patch.object(P, "_load", return_value=self.state), \
             patch.object(P, "_save"), \
             patch.object(P, "_option_mark", return_value=(ltp, basis)):
            return P.place_order(
                f"{und} {strike} {opt_type}", "BUY", qty, reason="test",
                instrument="option", underlying=und, strike=strike, opt_type=opt_type, lot_size=75,
            )

    def test_individual_stock_and_cash_equity_rejected_by_index_options_only_policy(self):
        with patch.object(P, "_load", return_value=self.state), patch.object(P, "_save"):
            r1 = P.place_order("INFY", "BUY", 10, entry=1500.0, reason="stock test", instrument="equity")
            r2 = P.place_order("NIFTY", "BUY", 10, entry=25000.0, reason="spot equity test", instrument="equity")
        self.assertIn("error", r1)
        self.assertIn("Index Options Only", r1["error"])
        self.assertIn("error", r2)
        self.assertIn("Index Options Only", r2["error"])
        self.assertEqual(self.state["positions"], [])

    def test_no_live_quote_refuses_fill(self):
        r = self._place_option(0.0, "entry_fallback")
        self.assertIn("error", r)
        self.assertEqual(self.state["positions"], [])

    def test_intrinsic_fallback_without_chain_ltp_refuses_fill(self):
        r = self._place_option(100.0, "intrinsic_floor")
        self.assertIn("error", r)
        self.assertEqual(self.state["positions"], [])

    def test_fresh_chain_ltp_is_accepted_as_live(self):
        r = self._place_option(100.0, "chain_ltp")
        self.assertTrue(r.get("ok"))
        self.assertEqual(r["position"]["fill_status"], "live")
        self.assertEqual(r["position"]["fill_basis"], "chain_ltp")

    def test_buy_cannot_overspend_paper_cash(self):
        r = self._place_option(100.0, "chain_ltp", qty=1)
        self.assertTrue(r.get("ok"))
        with patch.object(P, "_load", return_value=self.state), patch.object(P, "_save"):
            r2 = P.place_order(
                "NIFTY 25000 CE", "BUY", 20, entry=100.0,
                instrument="option", underlying="NIFTY", strike=25000, opt_type="CE", lot_size=75,
            )
        self.assertIn("error", r2)
        self.assertIn("Not enough paper cash", r2["error"])


class TestPaperMarks(unittest.TestCase):
    def test_option_fallback_mark_reports_stale_and_zero_unrealised(self):
        pos = {"id": "x", "sym": "NIFTY 25000 CE", "instrument": "option",
               "underlying": "NIFTY", "strike": 25000, "opt_type": "CE", "lot_size": 75,
               "side": "BUY", "qty": 1, "entry": 100.0, "sl": 80.0}
        state = {"initial_capital": 100000.0, "cash": 100000.0,
                 "positions": [pos], "closed_trades": [], "agent_log": []}
        with patch.object(P, "_option_mark", return_value=(100.0, "entry_fallback")), \
             patch.object(P.OC, "fetch", return_value={"error": "offline"}), \
             patch.object(P, "_load", return_value=state):
            out = P.get_portfolio()
        row = out["positions"][0]
        self.assertEqual(row["mark_basis"], "entry_fallback")
        self.assertEqual(row["mark_status"], "stale")
        self.assertEqual(row["unrealised_pnl"], 0.0)

    def test_live_mark_carries_status_and_rr(self):
        pos = {"id": "x", "sym": "NIFTY 25000 CE", "instrument": "option",
               "underlying": "NIFTY", "strike": 25000, "opt_type": "CE", "lot_size": 75,
               "side": "BUY", "qty": 1, "entry": 100.0, "sl": 80.0, "target": 140.0}
        state = {"initial_capital": 100000.0, "cash": 100000.0,
                 "positions": [pos], "closed_trades": [], "agent_log": []}
        with patch.object(P, "_option_mark", return_value=(110.0, "chain_ltp")), \
             patch.object(P.OC, "fetch", return_value={"snapshot_status": "live", "age_sec": 1}), \
             patch.object(P, "_load", return_value=state):
            out = P.get_portfolio()
        row = out["positions"][0]
        self.assertEqual(row["mark_status"], "live")
        self.assertEqual(row["unrealised_pnl"], 750.0)
        self.assertEqual(row["risk_rs"], 1500.0)
        self.assertEqual(row["rr"], 2.0)


if __name__ == "__main__":
    unittest.main()
