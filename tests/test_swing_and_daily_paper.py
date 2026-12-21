"""Tests for Live Swing Lab seed fallback and Compulsory Daily Paper Trading."""

import unittest
from pathlib import Path
from unittest.mock import patch

import paper as P
from lab import swing_live as SW


class TestCompulsoryDailyPaperTrade(unittest.TestCase):
    def test_daily_status_pending_when_no_trades_today(self):
        state = {"initial_capital": 1000000.0, "cash": 1000000.0,
                 "positions": [], "closed_trades": [], "agent_log": []}
        dr = P.daily_trade_status(state)
        self.assertTrue(dr["compulsory_daily"])
        self.assertFalse(dr["traded_today"])
        self.assertEqual(dr["trades_today"], 0)
        self.assertEqual(dr["auto_cutoff_ist"], "14:45 IST")

    def test_daily_status_completed_when_trade_logged_today(self):
        today = P.M.now_ist().date().isoformat()
        state = {
            "initial_capital": 1000000.0, "cash": 1000000.0,
            "positions": [{"id": "a1", "sym": "RELIANCE", "opened_at": f"{today} 10:15:00"}],
            "closed_trades": [], "agent_log": [],
        }
        dr = P.daily_trade_status(state)
        self.assertTrue(dr["traded_today"])
        self.assertEqual(dr["trades_today"], 1)
        self.assertEqual(dr["status"], "completed")
        self.assertGreaterEqual(dr["streak_days"], 1)

    def test_ensure_daily_trade_skips_when_already_traded(self):
        today = P.M.now_ist().date().isoformat()
        state = {
            "initial_capital": 1000000.0, "cash": 1000000.0,
            "positions": [{"id": "a1", "sym": "TCS", "opened_at": f"{today} 09:30:00"}],
            "closed_trades": [], "agent_log": [],
        }
        with patch.object(P, "_load", return_value=state):
            res = P.ensure_daily_trade(force=False)
        self.assertTrue(res["ok"])
        self.assertTrue(res["already_traded"])


class TestSwingLabLiveFallback(unittest.TestCase):
    def test_summary_uses_seed_when_data_file_missing(self):
        self.assertTrue(SW.SEED_OUT.exists(), "lab/swing_summary_seed.json must be bundled")
        with patch.object(SW, "OUT", Path("/nonexistent/swing_summary.json")), \
             patch.object(SW, "trigger_scan") as trig:
            s = SW.summary(refresh=False)
        self.assertNotIn("error", s)
        self.assertIn("candidate", s)
        self.assertIn("strategies", s)
        self.assertIn("scanning", s)
        trig.assert_called()


if __name__ == "__main__":
    unittest.main()
