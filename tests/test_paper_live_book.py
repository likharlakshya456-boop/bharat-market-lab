"""Paper book must never fake a live fill or mark, and must enforce Index-Only trading."""

import unittest
from unittest.mock import patch

import paper as P


class TestPaperLiveFill(unittest.TestCase):
    def setUp(self):
        self.state = {
            "initial_capital": 100000.0, "cash": 100000.0,
            "positions": [], "closed_trades": [], "agent_log": [],
        }

    def _place(self, live, sym="NIFTY"):
        with patch.object(P, "_load", return_value=self.state), \
             patch.object(P, "_save"), \
             patch.object(P, "_quote_meta", return_value=live):
            return P.place_order(sym, "BUY", 10, reason="test", instrument="equity")

    def test_individual_stock_is_rejected_by_index_only_policy(self):
        with patch.object(P, "_load", return_value=self.state), patch.object(P, "_save"):
            r = P.place_order("INFY", "BUY", 10, entry=1500.0, reason="stock test", instrument="equity")
        self.assertIn("error", r)
        self.assertIn("Index-Only", r["error"])
        self.assertEqual(self.state["positions"], [])

    def test_no_live_quote_refuses_fill(self):
        r = self._place({"ltp": 100.0, "basis": "entry_fallback", "status": "unavailable", "age_sec": None, "source": None})
        self.assertIn("error", r)
        self.assertEqual(self.state["positions"], [])

    def test_stale_quote_is_accepted_as_delayed_not_live(self):
        r = self._place({"ltp": 100.0, "basis": "quote", "status": "delayed", "age_sec": 30, "source": "nse"})
        self.assertTrue(r.get("ok"))
        self.assertEqual(r["position"]["fill_status"], "delayed")
        self.assertEqual(r["position"]["fill_basis"], "live_quote")

    def test_fresh_quote_is_accepted_as_live(self):
        r = self._place({"ltp": 100.0, "basis": "quote", "status": "fresh", "age_sec": 1, "source": "nse"})
        self.assertTrue(r.get("ok"))
        self.assertEqual(r["position"]["fill_status"], "fresh")

    def test_buy_cannot_overspend_paper_cash(self):
        r = self._place({"ltp": 100.0, "basis": "quote", "status": "live", "age_sec": 1, "source": "nse"})
        self.assertTrue(r.get("ok"))
        with patch.object(P, "_load", return_value=self.state), patch.object(P, "_save"):
            r2 = P.place_order("NIFTY", "BUY", 100000, entry=200.0, instrument="equity")
        self.assertIn("error", r2)
        self.assertIn("Not enough paper cash", r2["error"])


class TestPaperMarks(unittest.TestCase):
    def test_quote_fallback_mark_reports_unavailable(self):
        pos = {"id": "x", "sym": "NIFTY", "side": "BUY", "qty": 10, "entry": 100.0, "sl": 99.0}
        state = {"initial_capital": 100000.0, "cash": 100000.0,
                 "positions": [pos], "closed_trades": [], "agent_log": []}
        with patch.object(P, "_quote_meta", return_value={
            "ltp": 100.0, "basis": "entry_fallback", "status": "unavailable", "age_sec": None, "source": None}), \
             patch.object(P, "_load", return_value=state):
            out = P.get_portfolio()
        row = out["positions"][0]
        self.assertEqual(row["mark_basis"], "entry_fallback")
        self.assertEqual(row["mark_status"], "unavailable")
        self.assertEqual(row["unrealised_pnl"], 0.0)

    def test_live_mark_carries_status_and_rr(self):
        pos = {"id": "x", "sym": "NIFTY", "side": "BUY", "qty": 10, "entry": 100.0,
               "sl": 99.0, "target": 102.0}
        state = {"initial_capital": 100000.0, "cash": 100000.0,
                 "positions": [pos], "closed_trades": [], "agent_log": []}
        with patch.object(P, "_quote_meta", return_value={
            "ltp": 101.0, "basis": "quote", "status": "live", "age_sec": 1, "source": "nse"}), \
             patch.object(P, "_load", return_value=state):
            out = P.get_portfolio()
        row = out["positions"][0]
        self.assertEqual(row["mark_status"], "live")
        self.assertEqual(row["unrealised_pnl"], 10.0)
        self.assertEqual(row["risk_rs"], 10.0)
        self.assertEqual(row["rr"], 2.0)


if __name__ == "__main__":
    unittest.main()
