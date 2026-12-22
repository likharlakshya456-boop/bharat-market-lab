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


class TestFnoOnlyAndFullCapital(unittest.TestCase):
    def test_non_fno_stock_rejected_in_place_order(self):
        state = {"initial_capital": 1000000.0, "cash": 1000000.0,
                 "positions": [], "closed_trades": [], "agent_log": []}
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"):
            res = P.place_order("RANDOMSMALLCAP", "BUY", 10, entry=100.0)
        self.assertIn("error", res)
        self.assertIn("F&O", res["error"])
        self.assertEqual(state["positions"], [])

    def test_fno_stock_can_deploy_full_100pct_capital(self):
        state = {"initial_capital": 1000000.0, "cash": 1000000.0,
                 "positions": [], "closed_trades": [], "agent_log": []}
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"):
            res = P.place_order("RELIANCE", "BUY", 1000, entry=1000.0)
            self.assertTrue(res.get("ok"))
            self.assertEqual(P.deployed_capital(state), 1000000.0)
            self.assertEqual(P.available_capital(state), 0.0)
            # Second order exceeds remaining available capital -> rejected
            res2 = P.place_order("TCS", "BUY", 1, entry=100.0)
            self.assertIn("error", res2)
            self.assertIn("Not enough paper cash", res2["error"])

    def test_agent_scan_filters_out_non_fno_and_uses_full_capital(self):
        fake_snap = {"stocks": [], "indices": {}}
        fake_bull = [
            {"sym": "NONFNOSTOCK", "ltp": 500.0, "chg_pct": 8.0},
            {"sym": "RELIANCE", "ltp": 2500.0, "chg_pct": 3.5},
        ]
        with patch.object(P.F, "snapshot", return_value=fake_snap), \
             patch("engines.intelligence.extract_bull_bear",
                   return_value=(fake_bull, [], {"bullish": 10, "bearish": 2})), \
             patch("engines.learning.M.now_ist", return_value=datetime(2026, 12, 22, 11, 0)):
            rec = P.run_agent_scan(capital=1000000.0, auto_execute=False, full_capital=True)
        self.assertEqual(rec["sym"], "RELIANCE")
        self.assertEqual(rec["qty"], 400)  # 400 * 2500 = 10,00,000 (100% capital)
        self.assertTrue(rec["full_capital"])

    def test_ensure_daily_trade_scales_index_option_to_full_capital(self):
        state = {"initial_capital": 1000000.0, "cash": 1000000.0,
                 "positions": [], "closed_trades": [], "agent_log": []}
        fake_opt = {
            "top": [{
                "underlying": "NIFTY", "strike": 25850, "opt_type": "CE",
                "side": "BUY", "qty": 1, "entry": 100.0, "sl": 65.0, "target": 170.0,
                "lot_size": 75, "cost_per_lot": 0.0,
            }]
        }
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"), \
             patch.object(P, "run_agent_scan", return_value={"error": "no fno stock"}), \
             patch("engines.options_selector.scan_options", return_value=fake_opt):
            res = P.ensure_daily_trade(force=True, full_capital=True)
        self.assertTrue(res.get("ok"))
        self.assertEqual(res["source"], "index_option_agent")
        # 10,00,000 / (100 * 75) = 133 lots (₹9,97,500 deployed)
        self.assertEqual(res["order"]["position"]["qty"], 133)


class TestSelfLearningMistakeAvoidance(unittest.TestCase):
    def setUp(self):
        import tempfile
        from engines import learning as E4
        self.E4 = E4
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_file = E4.LEARNING_FILE
        E4.LEARNING_FILE = Path(self._tmp.name) / "paper_learning.json"

    def tearDown(self):
        self.E4.LEARNING_FILE = self._orig_file
        self._tmp.cleanup()

    def test_losing_trade_blocks_repeating_same_symbol_side(self):
        today = P.M.now_ist().date().isoformat()
        closed = {
            "sym": "RELIANCE", "side": "BUY", "instrument": "equity",
            "opened_at": f"{today} 10:00:00", "closed_at": f"{today} 10:30:00",
            "realised_pnl": -8000.0, "reason": "Auto-Agent BULLISH F&O #1 (2.0% chg)",
            "close_reason": "Auto-Exit: Stop-Loss Hit",
        }
        lesson = self.E4.record_trade_lesson(closed)
        self.assertIsNotNone(lesson["mistake"])
        self.assertIsNotNone(lesson["blocked_until"])

        ok, why = self.E4.evaluate_candidate(
            {"sym": "RELIANCE", "side": "BUY", "instrument": "equity", "chg_pct": 1.5},
            now_ist=datetime(2026, 12, 22, 11, 0),
        )
        self.assertFalse(ok)
        self.assertIn("RELIANCE:BUY", why)

        # Different F&O stock is still allowed
        ok2, _ = self.E4.evaluate_candidate(
            {"sym": "TCS", "side": "BUY", "instrument": "equity", "chg_pct": 1.5},
            now_ist=datetime(2026, 12, 22, 11, 0),
        )
        self.assertTrue(ok2)

    def test_chased_move_loss_tightens_chase_cap_and_skips_extended_stock(self):
        today = P.M.now_ist().date().isoformat()
        closed = {
            "sym": "SBIN", "side": "BUY", "instrument": "equity",
            "opened_at": f"{today} 10:15:00", "closed_at": f"{today} 10:45:00",
            "realised_pnl": -5000.0, "reason": "Auto-Agent BULLISH F&O #1 (4.8% chg)",
            "close_reason": "Auto-Exit: Stop-Loss Hit",
        }
        lesson = self.E4.record_trade_lesson(closed)
        self.assertEqual(lesson["mistake"], "CHASED_EXTENDED_MOVE")
        self.assertEqual(self.E4.get_adaptive_params()["max_chase_pct"], 3.0)

        fake_snap = {"stocks": [], "indices": {}}
        fake_bull = [
            {"sym": "TATAMOTORS", "ltp": 900.0, "chg_pct": 4.2},  # exceeds 3.0% learned cap -> skipped
            {"sym": "INFY", "ltp": 1600.0, "chg_pct": 1.8},       # clean -> selected
        ]
        with patch.object(P.F, "snapshot", return_value=fake_snap), \
             patch("engines.intelligence.extract_bull_bear",
                   return_value=(fake_bull, [], {"bullish": 10, "bearish": 2})), \
             patch.object(self.E4.M, "now_ist", return_value=datetime(2026, 12, 22, 11, 0)):
            rec = P.run_agent_scan(capital=1000000.0, auto_execute=False, full_capital=True)
        self.assertEqual(rec["sym"], "INFY")
        self.assertEqual(len(rec["skipped_by_learning"]), 1)
        self.assertEqual(rec["skipped_by_learning"][0]["sym"], "TATAMOTORS")

    def test_trailing_sl_moves_to_breakeven_at_plus_1r(self):
        state = {
            "initial_capital": 1000000.0, "cash": 1000000.0,
            "positions": [{"id": "tr1", "sym": "HDFCBANK", "side": "BUY", "qty": 10,
                           "entry": 1000.0, "sl": 990.0, "target": 1020.0, "reason": "Auto-Agent"}],
            "closed_trades": [], "agent_log": [],
        }
        now = datetime(2026, 12, 22, 11, 30)
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"), \
             patch.object(P, "_position_mark", return_value=(1012.0, "quote", "live", 1)):
            exits = P.check_auto_exits(now_ist=now)
        self.assertEqual(exits, [])
        self.assertEqual(state["positions"][0]["sl"], 1000.0)
        self.assertTrue(state["positions"][0]["sl_trailed"])

    def test_daily_review_persists_summary(self):
        today = "2026-12-22"
        rev = self.E4.run_daily_review(
            [{"closed_at": f"{today} 14:00:00", "realised_pnl": 12000.0}],
            now_ist=datetime(2026, 12, 22, 15, 22),
        )
        self.assertEqual(rev["trades_closed"], 1)
        self.assertEqual(rev["wins"], 1)
        self.assertEqual(rev["net_pnl"], 12000.0)


    def test_mistake_pnl_tracks_rupee_cost_per_pattern(self):
        today = P.M.now_ist().date().isoformat()
        self.E4.record_trade_lesson({
            "sym": "SBIN", "side": "BUY", "instrument": "equity",
            "opened_at": f"{today} 10:15:00", "closed_at": f"{today} 10:45:00",
            "realised_pnl": -5000.0, "reason": "Auto-Agent (4.8% chg)",
            "close_reason": "Auto-Exit: Stop-Loss Hit",
        })
        self.E4.record_trade_lesson({
            "sym": "ICICIBANK", "side": "BUY", "instrument": "equity",
            "opened_at": f"{today} 10:20:00", "closed_at": f"{today} 10:50:00",
            "realised_pnl": -3200.5, "reason": "Auto-Agent (4.1% chg)",
            "close_reason": "Auto-Exit: Stop-Loss Hit",
        })
        st = self.E4.paper_learning_status()
        self.assertEqual(st["mistake_counts"]["CHASED_EXTENDED_MOVE"], 2)
        self.assertAlmostEqual(st["mistake_pnl"]["CHASED_EXTENDED_MOVE"], 8200.5, places=2)


class TestPreMarketReadinessAndAlerts(unittest.TestCase):
    def test_pre_market_check_reports_all_subchecks(self):
        fake_fno = {f"SYM{i}" for i in range(60)}
        fake_oc = {"chain": [{"strike": 25000}]}
        with patch.object(P.F, "fno_symbols", return_value=fake_fno), \
             patch.object(P.F, "quote", return_value={"ltp": 25000.0, "status": "live"}), \
             patch.object(P.OC, "fetch", return_value=fake_oc), \
             patch.object(P, "_learning_status", return_value={"enabled": True, "total_reviewed": 3, "blocked_rules": ["r1"]}):
            res = P.pre_market_check()
        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], "ready")
        self.assertEqual(res["checks"]["fno_universe"]["count"], 60)
        self.assertEqual(res["checks"]["self_learning"]["active_guardrails"], 1)

    def test_notify_event_is_safe_noop_on_error(self):
        with patch("sm.alerts.telegram_configured", side_effect=RuntimeError("unconfigured")):
            P._notify_event("Test", "Body")


if __name__ == "__main__":
    unittest.main()
