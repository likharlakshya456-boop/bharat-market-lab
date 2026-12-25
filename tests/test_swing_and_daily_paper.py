"""Tests for Live Swing Lab seed fallback and Advanced Index-Only Paper Trading."""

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
            "positions": [{"id": "a1", "sym": "NIFTY 25000 CE", "opened_at": f"{today} 10:15:00"}],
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
            "positions": [{"id": "a1", "sym": "BANKNIFTY 52000 PE", "opened_at": f"{today} 09:30:00"}],
            "closed_trades": [], "agent_log": [],
        }
        with patch.object(P, "_load", return_value=state):
            res = P.ensure_daily_trade(force=False)
        self.assertTrue(res["ok"])
        self.assertTrue(res["already_traded"])

    def test_auto_exit_triggers_on_buy_target_hit(self):
        state = {
            "initial_capital": 1000000.0, "cash": 1000000.0,
            "positions": [{"id": "t1", "sym": "NIFTY 25000 CE", "side": "BUY", "qty": 10,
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
            "positions": [{"id": "s1", "sym": "BANKNIFTY 52000 PE", "side": "SHORT", "qty": 10,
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
            "positions": [{"id": "f1", "sym": "NIFTY 25000 CE", "side": "BUY", "qty": 5,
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
            "positions": [{"id": "e1", "sym": "NIFTY 25000 CE", "side": "BUY", "qty": 10,
                           "entry": 1000.0, "sl": 980.0, "target": 1040.0,
                           "opened_at": "2026-12-22 09:26:00",
                           "reason": "Auto-Agent Index #1"}],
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


class TestIndexOnlyAndAdvancedPaper(unittest.TestCase):
    def test_individual_stocks_rejected_in_place_order(self):
        state = {"initial_capital": 1000000.0, "cash": 1000000.0,
                 "positions": [], "closed_trades": [], "agent_log": []}
        for stock in ("RELIANCE", "TCS", "INFY", "RANDOMSMALLCAP", "NIFTY"):
            with patch.object(P, "_load", return_value=state), patch.object(P, "_save"):
                res = P.place_order(stock, "BUY", 10, entry=100.0, instrument="equity")
            self.assertIn("error", res, f"{stock} equity must be rejected")
            self.assertIn("Index Options Only", res["error"])
        self.assertEqual(state["positions"], [])

    def test_index_option_can_deploy_full_100pct_capital(self):
        state = {"initial_capital": 1000000.0, "cash": 1000000.0,
                 "positions": [], "closed_trades": [], "agent_log": []}
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"):
            # 100 lots * 100 lot_size? No, NIFTY lot_size=75 -> 133 lots * 100 * 75 = 997,500
            res = P.place_order(
                "NIFTY 25000 CE", "BUY", 133, entry=100.0,
                instrument="option", underlying="NIFTY", strike=25000, opt_type="CE", lot_size=75,
            )
            self.assertTrue(res.get("ok"))
            self.assertEqual(P.deployed_capital(state), 997500.0)
            self.assertEqual(P.available_capital(state), 2500.0)
            # Second order exceeds remaining available capital -> rejected
            res2 = P.place_order(
                "BANKNIFTY 52000 PE", "BUY", 1, entry=200.0,
                instrument="option", underlying="BANKNIFTY", strike=52000, opt_type="PE", lot_size=35,
            )
            self.assertIn("error", res2)
            self.assertIn("Not enough paper cash", res2["error"])

    def test_agent_scan_is_index_option_only(self):
        fake_opt = {
            "top": [{
                "underlying": "NIFTY", "strike": 25850, "opt_type": "CE",
                "side": "BUY", "qty": 1, "entry": 100.0, "sl": 75.0, "target": 150.0,
                "lot_size": 75, "score": 88, "reason": "PCR bullish + OI support",
            }]
        }
        fake_oc = {
            "spot": 25850.0, "chg_pct": 0.85, "pcr_oi": 1.18, "max_pain": 25800,
            "support": 25700, "resistance": 26000, "lot_size": 75, "expiry": "2026-12-24",
            "status": "live", "chain": [{"strike": 25850, "ce_ltp": 100.0, "pe_ltp": 95.0, "ce_oi": 500000, "pe_oi": 650000}],
        }
        with patch("engines.options_selector.scan_options", return_value=fake_opt), \
             patch.object(P.OC, "fetch", return_value=fake_oc), \
             patch("engines.learning.evaluate_candidate", return_value=(True, "ok")), \
             patch("engines.learning.M.now_ist", return_value=datetime(2026, 12, 22, 11, 0)):
            rec = P.run_agent_scan(capital=1000000.0, auto_execute=False)
        self.assertEqual(rec["instrument"], "option")
        self.assertEqual(rec["underlying"], "NIFTY")
        self.assertEqual(rec["qty"], 133)  # 10,00,000 / (100 * 75) = 133 lots
        self.assertTrue(rec["full_capital"])
        self.assertIn("analysis", rec)
        self.assertEqual(len(rec["analysis"]["checks"]), 8)

    def test_ensure_daily_trade_scales_index_option_to_full_capital(self):
        state = {"initial_capital": 1000000.0, "cash": 1000000.0,
                 "positions": [], "closed_trades": [], "agent_log": []}
        fake_opt = {
            "top": [{
                "underlying": "NIFTY", "strike": 25850, "opt_type": "CE",
                "side": "BUY", "qty": 1, "entry": 100.0, "sl": 65.0, "target": 170.0,
                "lot_size": 75, "cost_per_lot": 0.0, "score": 92,
            }]
        }
        fake_oc = {
            "spot": 25850.0, "chg_pct": 0.85, "pcr_oi": 1.18, "max_pain": 25800,
            "support": 25700, "resistance": 26000, "lot_size": 75, "expiry": "2026-12-24",
            "status": "live", "chain": [{"strike": 25850, "ce_ltp": 100.0, "pe_ltp": 95.0, "ce_oi": 500000, "pe_oi": 650000}],
        }
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"), \
             patch("engines.options_selector.scan_options", return_value=fake_opt), \
             patch.object(P.OC, "fetch", return_value=fake_oc), \
             patch("engines.learning.evaluate_candidate", return_value=(True, "ok")), \
             patch("engines.learning.M.now_ist", return_value=datetime(2026, 12, 22, 11, 0)):
            res = P.ensure_daily_trade(force=True, full_capital=True)
        self.assertTrue(res.get("ok"))
        self.assertEqual(res["source"], "index_option_agent")
        self.assertEqual(res["order"]["position"]["qty"], 133)

    def test_atomic_multi_leg_spread_and_close_group(self):
        state = {"initial_capital": 500000.0, "cash": 500000.0,
                 "positions": [], "closed_trades": [], "agent_log": []}
        legs = [
            {"underlying": "NIFTY", "strike": 25000, "opt_type": "CE", "side": "BUY", "qty": 1, "entry": 180.0, "lot_size": 75},
            {"underlying": "NIFTY", "strike": 25200, "opt_type": "CE", "side": "SHORT", "qty": 1, "entry": 90.0, "lot_size": 75},
        ]
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"):
            res = P.place_strategy_order("NIFTY", "BULL_CALL_SPREAD", legs, reason="Trend spread")
        self.assertTrue(res.get("ok"))
        self.assertEqual(len(res["positions"]), 2)
        grp = res["strategy_group"]
        self.assertTrue(grp)
        self.assertEqual(len(state["positions"]), 2)

        # Reject if underlying is a stock (atomic — zero legs added)
        bad_legs = [
            {"underlying": "RELIANCE", "strike": 2500, "opt_type": "CE", "side": "BUY", "qty": 1, "entry": 180.0},
            {"underlying": "RELIANCE", "strike": 2600, "opt_type": "CE", "side": "SHORT", "qty": 1, "entry": 90.0},
        ]
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"):
            bad = P.place_strategy_order("RELIANCE", "BAD_SPREAD", bad_legs)
        self.assertIn("error", bad)
        self.assertEqual(len(state["positions"]), 2)

        # Close entire spread group at once
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"), \
             patch.object(P, "_live_price", side_effect=[210.0, 95.0]):
            closed = P.close_strategy_group(grp)
        self.assertTrue(closed.get("ok"))
        self.assertEqual(len(closed["closed"]), 2)
        self.assertEqual(len(state["positions"]), 0)
        # Leg 1: (210-180)*75 = +2250; Leg 2: (90-95)*75 = -375 -> Net +1875
        self.assertEqual(closed["total_realised_pnl"], 1875.0)

    def test_update_position_risk_and_step_trailing_sl(self):
        state = {
            "initial_capital": 1000000.0, "cash": 1000000.0,
            "positions": [{
                "id": "tr2", "sym": "NIFTY 25000 CE", "instrument": "option",
                "underlying": "NIFTY", "strike": 25000, "opt_type": "CE", "lot_size": 75,
                "side": "BUY", "qty": 1, "entry": 100.0, "sl": 80.0, "initial_sl": 80.0,
                "target": 160.0, "reason": "Manual",
            }],
            "closed_trades": [], "agent_log": [],
        }
        now = datetime(2026, 12, 22, 11, 30)
        # At +1R (ltp=122 >= 120): SL moves to breakeven (100.0), trail_stage=1
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"), \
             patch.object(P, "_position_mark", return_value=(122.0, "option_chain", "live", 1)):
            P.check_auto_exits(now_ist=now)
        self.assertEqual(state["positions"][0]["sl"], 100.0)
        self.assertEqual(state["positions"][0]["trail_stage"], 1)

        # At +2R (ltp=142 >= 140): SL locks +1R profit (120.0), trail_stage=2
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"), \
             patch.object(P, "_position_mark", return_value=(142.0, "option_chain", "live", 1)):
            P.check_auto_exits(now_ist=now)
        self.assertEqual(state["positions"][0]["sl"], 120.0)
        self.assertEqual(state["positions"][0]["trail_stage"], 2)

        # Live manual modification via update_position_risk
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"):
            upd = P.update_position_risk("tr2", sl=125.0, target=180.0)
        self.assertTrue(upd.get("ok"))
        self.assertEqual(state["positions"][0]["sl"], 125.0)
        self.assertEqual(state["positions"][0]["target"], 180.0)

    def test_daily_loss_guardrail_blocks_auto_entry_and_analytics(self):
        today = P.M.now_ist().date().isoformat()
        state = {
            "initial_capital": 1000000.0, "cash": 965000.0,
            "positions": [],
            "closed_trades": [
                {"sym": "NIFTY 25000 CE", "underlying": "NIFTY", "opt_type": "CE", "instrument": "option",
                 "closed_at": f"{today} 10:15:00", "realised_pnl": -35000.0},
                {"sym": "BANKNIFTY 52000 PE", "underlying": "BANKNIFTY", "opt_type": "PE", "instrument": "option",
                 "closed_at": "2026-12-21 14:10:00", "realised_pnl": 12000.0},
            ],
            "agent_log": [],
        }
        rg = P.daily_pnl_guardrail(state)
        self.assertTrue(rg["tripped"])
        self.assertEqual(rg["daily_pnl"], -35000.0)

        ia = P.index_analytics(state["closed_trades"])
        by_idx = {r["index"]: r for r in ia["by_index"]}
        self.assertEqual(by_idx["NIFTY"]["pnl"], -35000.0)
        self.assertEqual(by_idx["BANKNIFTY"]["wins"], 1)
        self.assertEqual(ia["by_opt_type"]["CE"]["trades"], 1)
        self.assertEqual(ia["by_opt_type"]["PE"]["wins"], 1)

        with patch.object(P, "_load", return_value=state), \
             patch.object(P, "daily_trade_status", return_value={"traded_today": False}), \
             patch.object(P.M, "market_status", return_value="open"):
            res = P.ensure_daily_trade(force=False)
        self.assertFalse(res.get("ok"))
        self.assertIn("Daily max-loss guardrail", res.get("error", ""))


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
            "sym": "NIFTY 25000 CE", "side": "BUY", "instrument": "option",
            "opened_at": f"{today} 10:00:00", "closed_at": f"{today} 10:30:00",
            "realised_pnl": -8000.0, "reason": "Auto-Agent Index #1 (2.0% chg)",
            "close_reason": "Auto-Exit: Stop-Loss Hit",
        }
        lesson = self.E4.record_trade_lesson(closed)
        self.assertIsNotNone(lesson["mistake"])
        self.assertIsNotNone(lesson["blocked_until"])

        ok, why = self.E4.evaluate_candidate(
            {"sym": "NIFTY 25000 CE", "side": "BUY", "instrument": "option", "chg_pct": 1.5},
            now_ist=datetime(2026, 12, 22, 11, 0),
        )
        self.assertFalse(ok)
        self.assertIn("NIFTY_CE:BUY", why)

        ok2, _ = self.E4.evaluate_candidate(
            {"sym": "BANKNIFTY 52000 PE", "side": "BUY", "instrument": "option", "chg_pct": 1.5},
            now_ist=datetime(2026, 12, 22, 11, 0),
        )
        self.assertTrue(ok2)

    def test_trailing_sl_moves_to_breakeven_at_plus_1r(self):
        state = {
            "initial_capital": 1000000.0, "cash": 1000000.0,
            "positions": [{"id": "tr1", "sym": "NIFTY 25000 CE", "side": "BUY", "qty": 10,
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
            "sym": "NIFTY 25000 CE", "side": "BUY", "instrument": "option",
            "opened_at": f"{today} 10:15:00", "closed_at": f"{today} 10:45:00",
            "realised_pnl": -5000.0, "reason": "Auto-Agent (4.8% chg)",
            "close_reason": "Auto-Exit: Stop-Loss Hit",
        })
        self.E4.record_trade_lesson({
            "sym": "BANKNIFTY 52000 CE", "side": "BUY", "instrument": "option",
            "opened_at": f"{today} 10:20:00", "closed_at": f"{today} 10:50:00",
            "realised_pnl": -3200.5, "reason": "Auto-Agent (4.1% chg)",
            "close_reason": "Auto-Exit: Stop-Loss Hit",
        })
        st = self.E4.paper_learning_status()
        self.assertEqual(st["mistake_counts"]["CHASED_EXTENDED_MOVE"], 2)
        self.assertAlmostEqual(st["mistake_pnl"]["CHASED_EXTENDED_MOVE"], 8200.5, places=2)


class TestPreMarketReadinessAndAlerts(unittest.TestCase):
    def test_pre_market_check_reports_all_subchecks(self):
        fake_oc = {"chain": [{"strike": 25000}]}
        with patch.object(P.F, "quote", return_value={"ltp": 25000.0, "status": "live"}), \
             patch.object(P.OC, "fetch", return_value=fake_oc), \
             patch.object(P, "_learning_status", return_value={"enabled": True, "total_reviewed": 3, "blocked_rules": ["r1"]}):
            res = P.pre_market_check()
        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], "ready")
        self.assertEqual(res["universe_policy"], "INDEX_OPTIONS_ONLY")
        self.assertEqual(res["checks"]["index_universe"]["count"], 6)
        self.assertEqual(res["checks"]["self_learning"]["active_guardrails"], 1)

    def test_notify_event_is_safe_noop_on_error(self):
        with patch("sm.alerts.telegram_configured", side_effect=RuntimeError("unconfigured")):
            P._notify_event("Test", "Body")

    def test_analyze_option_trade_returns_8_checks_and_blocks_on_guardrail(self):
        fake_oc = {
            "spot": 25000.0, "chg_pct": 0.9, "pcr_oi": 1.22, "max_pain": 24950,
            "support": 24800, "resistance": 25200, "lot_size": 75, "expiry": "2026-12-24",
            "status": "live", "chain": [{"strike": 25000, "ce_ltp": 120.0, "pe_ltp": 110.0, "ce_oi": 800000, "pe_oi": 950000}],
        }
        clean_state = {"initial_capital": 1000000.0, "cash": 1000000.0,
                       "positions": [], "closed_trades": [], "agent_log": []}
        with patch.object(P, "_load", return_value=clean_state), \
             patch.object(P.OC, "fetch", return_value=fake_oc), \
             patch("engines.learning.evaluate_candidate", return_value=(True, "ok")):
            an = P.analyze_option_trade("NIFTY", opt_type="CE", strike=25000, side="BUY", full_capital=True)
        self.assertTrue(an["ok"])
        self.assertEqual(len(an["checks"]), 8)
        self.assertEqual(an["verdict"], "APPROVED")
        self.assertEqual(an["recommended_order"]["qty"], 111)  # 10,00,000 / (120 * 75) = 111

        today = P.M.now_ist().date().isoformat()
        tripped_state = {
            "initial_capital": 1000000.0, "cash": 960000.0, "positions": [], "agent_log": [],
            "closed_trades": [{"sym": "NIFTY 25000 CE", "closed_at": f"{today} 10:00:00", "realised_pnl": -40000.0}],
        }
        with patch.object(P, "_load", return_value=tripped_state), \
             patch.object(P.OC, "fetch", return_value=fake_oc), \
             patch("engines.learning.evaluate_candidate", return_value=(True, "ok")):
            an2 = P.analyze_option_trade("NIFTY", opt_type="CE", strike=25000, side="BUY", full_capital=True)
        self.assertEqual(an2["verdict"], "BLOCKED")
        self.assertTrue(any("Daily" in r for r in an2["blocking_reasons"]))

    def test_option_learning_blocks_counter_pcr_late_theta_and_widens_sl(self):
        import tempfile
        from engines import learning as E4
        with tempfile.TemporaryDirectory() as tmp:
            orig = E4.LEARNING_FILE
            E4.LEARNING_FILE = Path(tmp) / "paper_learning.json"
            try:
                today = P.M.now_ist().date().isoformat()
                # 1) Counter-trend PCR trap -> enables block_counter_pcr
                l1 = E4.record_trade_lesson({
                    "sym": "NIFTY 25000 CE", "side": "BUY", "instrument": "option", "opt_type": "CE",
                    "opened_at": f"{today} 10:30:00", "closed_at": f"{today} 11:00:00",
                    "realised_pnl": -6000.0, "reason": "PCR 0.72 bearish", "close_reason": "Stop-Loss Hit",
                })
                self.assertEqual(l1["mistake"], "COUNTER_TREND_PCR_TRAP")
                ok_pcr, why_pcr = E4.evaluate_candidate(
                    {"sym": "BANKNIFTY 52000 CE", "side": "BUY", "instrument": "option", "opt_type": "CE", "pcr": 0.75},
                    now_ist=datetime(2026, 12, 22, 11, 30),
                )
                self.assertFalse(ok_pcr)
                self.assertIn("PCR", why_pcr)

                # 2) Late theta decay entry -> trims entry_end_ist to 14:15
                l2 = E4.record_trade_lesson({
                    "sym": "FINNIFTY 24000 PE", "side": "BUY", "instrument": "option", "opt_type": "PE",
                    "opened_at": f"{today} 14:40:00", "closed_at": f"{today} 15:10:00",
                    "realised_pnl": -4500.0, "reason": "Late entry", "close_reason": "EOD Square-Off",
                })
                self.assertEqual(l2["mistake"], "THETA_DECAY_LATE_ENTRY")
                ok_late, _ = E4.evaluate_candidate(
                    {"sym": "SENSEX 82000 CE", "side": "BUY", "instrument": "option", "opt_type": "CE", "pcr": 1.15},
                    now_ist=datetime(2026, 12, 22, 14, 30),
                )
                self.assertFalse(ok_late)

                # 3) Repeated fast stop-outs (<12m) -> widens option_sl_pct from 25 -> 28
                for idx_sym in ("MIDCPNIFTY 12500 CE", "SENSEX 82000 PE"):
                    l3 = E4.record_trade_lesson({
                        "sym": idx_sym, "side": "BUY", "instrument": "option", "opt_type": idx_sym.split()[-1],
                        "opened_at": f"{today} 10:15:00", "closed_at": f"{today} 10:22:00",
                        "realised_pnl": -3000.0, "reason": "Quick stop", "close_reason": "Auto-Exit: Stop-Loss Hit",
                    })
                    self.assertEqual(l3["mistake"], "FAST_STOP_OUT_TIGHT_SL")
                self.assertEqual(E4.get_adaptive_params()["option_sl_pct"], 28.0)
            finally:
                E4.LEARNING_FILE = orig


if __name__ == "__main__":
    unittest.main()
