"""Tests for Live Swing Lab seed fallback and Automatic Daily Paper Trading."""

import unittest
from datetime import datetime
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
        self.assertTrue(dr["auto_mode"])
        self.assertFalse(dr["traded_today"])
        self.assertEqual(dr["trades_today"], 0)
        self.assertEqual(dr["auto_cutoff_ist"], "09:25 IST")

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

    def test_auto_exit_triggers_on_buy_target_hit(self):
        state = {
            "initial_capital": 1000000.0, "cash": 1000000.0,
            "positions": [{"id": "t1", "sym": "INFY", "side": "BUY", "qty": 10,
                           "entry": 100.0, "sl": 98.0, "target": 104.0, "reason": "Auto-Agent"}],
            "closed_trades": [], "agent_log": [],
        }
        now = datetime(2026, 12, 22, 11, 30)
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"), \
             patch.object(P, "_position_mark", return_value=(105.0, "quote", "live", 1)):
            exits = P.check_auto_exits(now_ist=now)
        self.assertEqual(len(exits), 1)
        self.assertEqual(exits[0]["reason"], "Auto-Exit: Target Hit")
        self.assertEqual(exits[0]["realised_pnl"], 50.0)
        self.assertEqual(len(state["positions"]), 0)

    def test_auto_exit_triggers_on_short_sl_hit(self):
        state = {
            "initial_capital": 1000000.0, "cash": 1000000.0,
            "positions": [{"id": "s1", "sym": "SBIN", "side": "SHORT", "qty": 10,
                           "entry": 500.0, "sl": 505.0, "target": 490.0, "reason": "Auto-Agent"}],
            "closed_trades": [], "agent_log": [],
        }
        now = datetime(2026, 12, 22, 12, 0)
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"), \
             patch.object(P, "_position_mark", return_value=(506.0, "quote", "live", 1)):
            exits = P.check_auto_exits(now_ist=now)
        self.assertEqual(len(exits), 1)
        self.assertEqual(exits[0]["reason"], "Auto-Exit: Stop-Loss Hit")
        self.assertEqual(exits[0]["realised_pnl"], -60.0)

    def test_auto_exit_ignores_fallback_marks(self):
        state = {
            "initial_capital": 1000000.0, "cash": 1000000.0,
            "positions": [{"id": "f1", "sym": "TCS", "side": "BUY", "qty": 5,
                           "entry": 100.0, "sl": 99.0, "target": 102.0, "reason": "Auto-Agent"}],
            "closed_trades": [], "agent_log": [],
        }
        now = datetime(2026, 12, 22, 11, 30)
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"), \
             patch.object(P, "_position_mark", return_value=(105.0, "entry_fallback", "unavailable", None)):
            exits = P.check_auto_exits(now_ist=now)
        self.assertEqual(exits, [])
        self.assertEqual(len(state["positions"]), 1)

    def test_auto_exit_intraday_eod_square_off(self):
        state = {
            "initial_capital": 1000000.0, "cash": 1000000.0,
            "positions": [{"id": "e1", "sym": "HDFCBANK", "side": "BUY", "qty": 10,
                           "entry": 1000.0, "sl": 980.0, "target": 1040.0,
                           "opened_at": "2026-12-22 09:26:00",
                           "reason": "Auto-Agent BULLISH #1"}],
            "closed_trades": [], "agent_log": [],
        }
        now = datetime(2026, 12, 22, 15, 20)
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"), \
             patch.object(P, "_position_mark", return_value=(1010.0, "quote", "live", 1)):
            exits = P.check_auto_exits(now_ist=now)
        self.assertEqual(len(exits), 1)
        self.assertIn("Intraday EOD Square-Off", exits[0]["reason"])
        self.assertEqual(exits[0]["realised_pnl"], 100.0)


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
