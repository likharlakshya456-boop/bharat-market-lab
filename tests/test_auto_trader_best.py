"""Tests for the daily at-open best-strategy paper-trading routine.

Verifies:
  * best_strategy setups are placed as paper orders at the market open;
  * the daily-once guard prevents re-placing on later cycles;
  * per-trade (0.5%) and total (3%) risk caps and no-leverage still hold;
  * LONG/DIRECTION maps to BUY (paper.py only accepts BUY/SHORT);
  * no real order path is used (only /api/paper/order);
  * tests never write to the live log or daily-state file.
"""

import unittest
from unittest.mock import patch, MagicMock
from datetime import datetime
from pathlib import Path

import auto_trader as AT


def _pf(equity=100000.0):
    return {"equity": equity, "positions": [], "closed_trades": [],
            "unrealised_pnl": 0.0}


def _setup(sym, side, entry, sl, qty, score=80, strategy="BOS"):
    return {
        "sym": sym, "side": side, "direction": side,
        "entry": entry, "sl": sl, "target": entry * 1.02,
        "t2": entry * 1.02, "qty": qty, "quant_score": score,
        "net_rr": 2.0, "strategy": strategy,
    }


class TestDeployBest(unittest.TestCase):

    def setUp(self):
        self.bodies = []
        self.temp_state = Path("/private/var/folders/8y/33l0cvc10yg7prg720t2vh9w0000gn/T/opencode/bml_daily_state_test.json")

        def api(path, body=None):
            if path == "/api/paper/order":
                self.bodies.append(body)
                return {"ok": True}
            if path == "/api/paper/portfolio":
                return _pf()
            return {}

        self.api = MagicMock(side_effect=api)
        self.log_patch = patch.object(AT, "log", MagicMock())
        self.api_patch = patch.object(AT, "_api", self.api)
        self.state_patch = patch.object(AT, "DAILY_STATE", self.temp_state)
        self.log_patch.start()
        self.api_patch.start()
        self.state_patch.start()

    def tearDown(self):
        self.log_patch.stop()
        self.api_patch.stop()
        self.state_patch.stop()
        if self.temp_state.exists():
            self.temp_state.unlink()

    def _run(self, setups, regime="BULLISH", evaluated=5, pf=None):
        out = {"regime": regime, "execution_mode": "MANUAL_ONLY",
               "evaluated": evaluated, "top": setups, "scanned_at": "x"}
        with patch.object(AT.BS, "best_strategy", MagicMock(return_value=out)):
            return AT.deploy_best(pf or _pf(), dry=False)

    def test_places_best_setups_as_paper_orders(self):
        placed = self._run([_setup("RELIANCE", "LONG", 1000.0, 990.0, 50)])
        self.assertEqual(placed, 1)
        self.assertEqual(len(self.bodies), 1)
        b = self.bodies[0]
        self.assertEqual(b["sym"], "RELIANCE")
        self.assertEqual(b["side"], "BUY")          # LONG -> BUY mapping
        self.assertEqual(b["qty"], 50)
        self.assertIn("Best strategy", b["reason"])

    def test_short_maps_to_short(self):
        self._run([_setup("INFY", "SHORT", 1000.0, 1010.0, 50)])
        self.assertEqual(self.bodies[0]["side"], "SHORT")

    def test_per_trade_and_total_risk_caps(self):
        # 3 setups, each asking for qty 500 at Rs100/1 stop -> risk Rs500 each.
        setups = [_setup(f"S{i}", "LONG", 100.0, 99.0, 500) for i in range(3)]
        self._run(setups)
        total_risk = sum(abs(b["entry"] - b["sl"]) * b["qty"] for b in self.bodies)
        self.assertLessEqual(total_risk, 100000 * AT.MAX_TOTAL_RISK_PCT / 100 + 1e-6)
        for b in self.bodies:
            self.assertLessEqual(abs(b["entry"] - b["sl"]) * b["qty"],
                                 100000 * AT.MAX_RISK_PCT_PER_TRADE / 100 + 1e-6)

    def test_no_leverage(self):
        setups = [_setup("X", "LONG", 100.0, 99.5, 100000)]
        self._run(setups)
        notional = sum(b["entry"] * b["qty"] for b in self.bodies)
        self.assertLessEqual(notional, 100000 + 1e-6)

    def test_daily_once_guard(self):
        """A second deploy_best call the same day must place nothing."""
        setups = [_setup("RELIANCE", "LONG", 1000.0, 990.0, 50)]
        first = self._run(setups)
        second = self._run(setups)
        self.assertEqual(first, 1)
        self.assertEqual(second, 0)
        self.assertEqual(len(self.bodies), 1)

    def test_daily_state_records_done(self):
        self._run([_setup("RELIANCE", "LONG", 1000.0, 990.0, 50)])
        import json
        state = json.loads(self.temp_state.read_text())
        today = datetime.now().date().isoformat()
        self.assertEqual(state.get(f"best_{today}"), "done")

    def test_no_signals_with_evaluated_records_none(self):
        placed = self._run([], evaluated=5)
        self.assertEqual(placed, 0)
        import json
        state = json.loads(self.temp_state.read_text())
        today = datetime.now().date().isoformat()
        self.assertEqual(state.get(f"best_{today}"), "none")

    def test_no_signals_without_evaluated_does_not_record(self):
        """Bars warming at open -> do not mark done; allow a retry."""
        self._run([], evaluated=0)
        self.assertFalse(self.temp_state.exists())

    def test_never_uses_real_order_endpoint(self):
        self._run([_setup("RELIANCE", "LONG", 1000.0, 990.0, 50)])
        for call in self.api.call_args_list:
            self.assertIn("/api/paper/", call.args[0])


class TestRunCycleRouting(unittest.TestCase):
    """The open window must route to best-strategy; other times to deep screen."""

    def setUp(self):
        self.temp_state = Path("/private/var/folders/8y/33l0cvc10yg7prg720t2vh9w0000gn/T/opencode/bml_daily_cycle_test.json")
        self.log_patch = patch.object(AT, "log", MagicMock())
        self.state_patch = patch.object(AT, "DAILY_STATE", self.temp_state)
        self.log_patch.start()
        self.state_patch.start()

    def tearDown(self):
        self.log_patch.stop()
        self.state_patch.stop()
        if self.temp_state.exists():
            self.temp_state.unlink()

    def test_open_window_uses_best_strategy(self):
        with patch.object(AT, "ensure_server", return_value=True), \
             patch.object(AT, "_api", return_value=_pf()), \
             patch.object(AT.M, "market_status", return_value="open"), \
             patch.object(AT.M, "is_trading_day", return_value=True), \
             patch.object(AT.M, "now_ist", return_value=datetime(2026, 12, 17, 9, 25)), \
             patch.object(AT, "deploy_best", return_value=3) as best, \
             patch.object(AT, "deploy", return_value=0) as deep:
            out = AT.run_cycle(dry=False)
            best.assert_called_once()
            deep.assert_not_called()
            self.assertIn("entries 3", out["action"])

    def test_after_open_window_uses_deep_screen(self):
        with patch.object(AT, "ensure_server", return_value=True), \
             patch.object(AT, "_api", return_value=_pf()), \
             patch.object(AT.M, "market_status", return_value="open"), \
             patch.object(AT.M, "is_trading_day", return_value=True), \
             patch.object(AT.M, "now_ist", return_value=datetime(2026, 12, 17, 10, 0)), \
             patch.object(AT, "deploy_best", return_value=0) as best, \
             patch.object(AT, "deploy", return_value=2) as deep:
            out = AT.run_cycle(dry=False)
            deep.assert_called_once()
            best.assert_not_called()
            self.assertIn("entries", out["action"])


if __name__ == "__main__":
    unittest.main()
