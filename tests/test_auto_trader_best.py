"""Tests for the OPTIONS-ONLY daily at-open paper-trading routine.

Verifies:
  * options setups are placed as paper orders with full option metadata;
  * no cash-equity entries are ever placed;
  * the daily-once guard prevents re-placing;
  * option-aware per-trade (0.5%) and total (3%) risk caps and no-leverage hold;
  * LONG/DIRECTION -> BUY is gone (options are long premium via BUY only);
  * run_cycle routes the open window to deploy_options, never to equity deploy.
"""

import unittest
from unittest.mock import patch, MagicMock
from datetime import datetime
from pathlib import Path

import auto_trader as AT


def _pf(equity=1000000.0):
    return {"equity": equity, "positions": [], "closed_trades": [],
            "unrealised_pnl": 0.0}


def _opt(sym, opt_type, entry, sl, lots, lot=75, strike=25650, score=80, cost=60):
    return {
        "sym": sym, "instrument": "option", "underlying": sym,
        "opt_type": opt_type, "strike": strike, "lot_size": lot,
        "cost_per_lot": cost, "side": "BUY", "qty": lots,
        "entry": entry, "sl": sl, "target": entry * 1.5,
        "quant_score": score, "net_rr": 2.0, "max_loss": 4000,
        "strategy": f"{sym} {opt_type} {strike}",
    }


class TestDeployOptions(unittest.TestCase):

    def setUp(self):
        self.bodies = []
        self.temp_state = Path("/private/var/folders/8y/33l0cvc10yg7prg720t2vh9w0000gn/T/opencode/bml_opt_daily_test.json")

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

    def _run(self, setups, evaluated=5, pf=None, unavailable=None):
        out = {"scope": "index_options_only", "execution_mode": "MANUAL_ONLY",
               "evaluated": evaluated, "top": setups,
               "unavailable": unavailable or [], "note": "stock options unavailable"}
        with patch.object(AT.OS, "scan_options", MagicMock(return_value=out)):
            return AT.deploy_options(pf or _pf(), dry=False)

    def test_places_option_with_full_metadata(self):
        placed = self._run([_opt("NIFTY", "CE", 200.0, 150.0, 1)])
        self.assertEqual(placed, 1)
        b = self.bodies[0]
        self.assertEqual(b["sym"], "NIFTY")
        self.assertEqual(b["side"], "BUY")
        self.assertEqual(b["instrument"], "option")
        self.assertEqual(b["opt_type"], "CE")
        self.assertEqual(b["underlying"], "NIFTY")
        self.assertEqual(b["strike"], 25650)
        self.assertEqual(b["lot_size"], 75)
        self.assertIn("Best option", b["reason"])

    def test_put_maps_to_buy_premium(self):
        self._run([_opt("BANKNIFTY", "PE", 150.0, 112.5, 1, lot=35)])
        self.assertEqual(self.bodies[0]["opt_type"], "PE")
        self.assertEqual(self.bodies[0]["side"], "BUY")

    def test_no_equity_entries(self):
        """A non-option setup in the top list must be skipped."""
        setups = [{"sym": "RELIANCE", "instrument": "equity", "side": "BUY",
                   "entry": 1000.0, "sl": 990.0, "target": 1020.0, "qty": 10}]
        placed = self._run(setups)
        self.assertEqual(placed, 0)
        self.assertEqual(len(self.bodies), 0)

    def test_option_aware_risk_caps(self):
        # entry 200, sl 150 => 50/unit * 75 lot + 60 = Rs3810 risk per lot.
        # 0.5% of 10L = 5000 -> max 1 lot each. 3% total = 30000 -> up to 7 lots.
        setups = [_opt(s, "CE", 200.0, 150.0, 5) for s in ("NIFTY", "BANKNIFTY", "FINNIFTY")]
        self._run(setups)
        total = sum(abs(b["entry"] - b["sl"]) * b["qty"] * b["lot_size"] for b in self.bodies)
        self.assertLessEqual(total, 1000000 * AT.MAX_TOTAL_RISK_PCT / 100 + 1e-6)
        for b in self.bodies:
            risk = abs(b["entry"] - b["sl"]) * b["qty"] * b["lot_size"] + b["qty"] * b["cost_per_lot"]
            self.assertLessEqual(risk, 1000000 * AT.MAX_RISK_PCT_PER_TRADE / 100 + 1e-6)

    def test_no_leverage(self):
        setups = [_opt("NIFTY", "CE", 200.0, 199.0, 100)]  # tiny risk, huge notional request
        self._run(setups)
        notional = sum(b["entry"] * b["qty"] * b["lot_size"] for b in self.bodies)
        self.assertLessEqual(notional, 1000000 + 1e-6)

    def test_daily_once_guard(self):
        setups = [_opt("NIFTY", "CE", 200.0, 150.0, 1)]
        self.assertEqual(self._run(setups), 1)
        self.assertEqual(self._run(setups), 0)
        self.assertEqual(len(self.bodies), 1)

    def test_no_signals_with_evaluated_records_none(self):
        self.assertEqual(self._run([], evaluated=5), 0)
        import json
        state = json.loads(self.temp_state.read_text())
        today = datetime.now().date().isoformat()
        self.assertEqual(state.get(f"opt_{today}"), "none")

    def test_only_paper_endpoint(self):
        self._run([_opt("NIFTY", "CE", 200.0, 150.0, 1)])
        for call in self.api.call_args_list:
            self.assertIn("/api/paper/", call.args[0])


class TestRunCycleOptionsRouting(unittest.TestCase):

    def setUp(self):
        self.temp_state = Path("/private/var/folders/8y/33l0cvc10yg7prg720t2vh9w0000gn/T/opencode/bml_opt_cycle_test.json")
        self.log_patch = patch.object(AT, "log", MagicMock())
        self.state_patch = patch.object(AT, "DAILY_STATE", self.temp_state)
        self.log_patch.start()
        self.state_patch.start()

    def tearDown(self):
        self.log_patch.stop()
        self.state_patch.stop()
        if self.temp_state.exists():
            self.temp_state.unlink()

    def _cycle(self, when, pf=None):
        with patch.object(AT, "ensure_server", return_value=True), \
             patch.object(AT, "_api", return_value=pf or _pf()), \
             patch.object(AT.M, "market_status", return_value="open"), \
             patch.object(AT.M, "is_trading_day", return_value=True), \
             patch.object(AT.M, "now_ist", return_value=when):
            return AT.run_cycle(dry=False)

    def test_open_window_uses_options(self):
        with patch.object(AT, "deploy_options", return_value=3) as opt, \
             patch.object(AT, "deploy", return_value=0) as eq:
            out = self._cycle(datetime(2026, 12, 17, 9, 25))
            opt.assert_called_once()
            eq.assert_not_called()
            self.assertIn("entries 3", out["action"])

    def test_outside_window_no_equity_entries(self):
        # 10:00 is INSIDE the widened entry window (09:20-15:00), so options run.
        with patch.object(AT, "deploy_options", return_value=0) as opt, \
             patch.object(AT, "deploy", return_value=0) as eq:
            out = self._cycle(datetime(2026, 12, 17, 10, 0))
            opt.assert_called_once()
            eq.assert_not_called()

    def test_after_close_no_entries(self):
        with patch.object(AT, "deploy_options", return_value=0) as opt, \
             patch.object(AT, "deploy", return_value=0) as eq:
            out = self._cycle(datetime(2026, 12, 17, 15, 5))
            opt.assert_not_called()
            eq.assert_not_called()
            self.assertIn("entries 0", out["action"])


if __name__ == "__main__":
    unittest.main()
