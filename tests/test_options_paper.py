"""Tests for index-option selection and option paper P&L.

Covers: index-only scope (no fabricated stock options), direction from live
spot change, stale-snapshot refusal flows through from the options engine,
option-aware position sizing/P&L, and capital rebase.
"""

import unittest
from unittest.mock import patch, MagicMock

import paper as P
from engines import options_selector as OS


def _setup(sym="NIFTY", opt_type="CE", entry_premium=200.0, lots=1):
    return {
        "sym": sym, "direction": opt_type, "strike": 25650, "lot_size": 75,
        "entry_premium": entry_premium, "sl_premium": entry_premium * 0.75,
        "t1": entry_premium * 1.45, "t2": entry_premium * 1.5,
        "t3": entry_premium * 2.0, "lots": lots, "net_rr": 2.0,
        "quant_score": 90, "edge": 0.75, "spot": 25666.7, "pcr": 1.1,
        "spot_status": "live", "snapshot_status": "fresh", "max_loss": 3810,
    }


class TestOptionsSelector(unittest.TestCase):

    def _scan(self, pct_map, fetch_err=None, eval_map=None):
        """Mock OC.fetch per symbol and OE.evaluate_option_trade per (sym,dir)."""
        def fetch(sym):
            if fetch_err and sym in fetch_err:
                return {"error": fetch_err[sym]}
            return {"error": None, "pct": pct_map.get(sym, 0.0), "spot": 100.0}

        def evaluate(sym, direction, **kwargs):
            key = (sym, direction)
            if eval_map and key in eval_map:
                return eval_map[key]
            return _setup(sym, direction)

        with patch.object(OS.OC, "fetch", side_effect=fetch), \
             patch.object(OS.OE, "evaluate_option_trade", side_effect=evaluate):
            return OS.scan_options(capital=1000000.0, risk_pct=0.5, limit=10)

    def test_scope_is_index_options_only(self):
        out = self._scan({"NIFTY": 1.0})
        self.assertEqual(out["scope"], "index_options_only")
        self.assertIn("stock", out["note"].lower())

    def test_up_index_picks_ce_only(self):
        out = self._scan({"NIFTY": 1.0, "BANKNIFTY": -1.0})
        nifty = [s for s in out["top"] if s["sym"] == "NIFTY"]
        self.assertTrue(all(s["opt_type"] == "CE" for s in nifty))
        bank = [s for s in out["top"] if s["sym"] == "BANKNIFTY"]
        self.assertTrue(all(s["opt_type"] == "PE" for s in bank))

    def test_no_fabricated_stock_option(self):
        """A failing stock-like fetch is reported unavailable, never invented."""
        out = self._scan({"NIFTY": 1.0}, fetch_err={"SENSEX": "No data present"})
        self.assertTrue(any(u["sym"] == "SENSEX" for u in out["unavailable"]))
        self.assertFalse(any(s["sym"] == "SENSEX" for s in out["top"]))

    def test_stale_snapshot_refused(self):
        err = {"error": "Option chain snapshot is stale; no setup is generated from it."}
        out = self._scan({"NIFTY": 1.0}, eval_map={("NIFTY", "CE"): err})
        self.assertTrue(any("stale" in u["reason"] for u in out["unavailable"]))
        self.assertFalse(any(s["sym"] == "NIFTY" for s in out["top"]))

    def test_sorted_by_score_desc(self):
        out = self._scan({"NIFTY": 0.5, "BANKNIFTY": -0.5})
        scores = [s["quant_score"] for s in out["top"]]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_setups_carry_paper_fields(self):
        out = self._scan({"NIFTY": 1.0})
        s = out["top"][0]
        for k in ("instrument", "underlying", "opt_type", "strike", "lot_size",
                  "side", "qty", "entry", "sl", "target", "cost_per_lot"):
            self.assertIn(k, s)
        self.assertEqual(s["instrument"], "option")


class TestOptionPaperPnL(unittest.TestCase):

    def test_option_pnl_uses_lot_multiplier(self):
        pos = {"id": "x", "instrument": "option", "side": "BUY", "qty": 2, "entry": 200.0,
               "lot_size": 75, "cost_per_lot": 60}
        # entry 200 -> exit 220, 2 lots x 75 = 150 units, minus 2*60 costs
        with patch.object(P, "_live_price", return_value=220.0):
            state = {"positions": [pos], "closed_trades": [], "cash": 1000000.0,
                     "initial_capital": 1000000.0, "agent_log": []}
            with patch.object(P, "_load", return_value=state), patch.object(P, "_save"):
                r = P.close_position("x", exit_price=220.0)
        self.assertEqual(r["closed"]["realised_pnl"], 2880.0)

    def test_position_risk_option_aware(self):
        pos = {"instrument": "option", "entry": 200.0, "sl": 150.0, "qty": 1,
               "lot_size": 75, "cost_per_lot": 60}
        self.assertEqual(P.position_risk(pos), 50 * 75 + 60)

    def test_default_capital_is_ten_lakh(self):
        self.assertEqual(P.DEFAULT_CAPITAL, 1000000.0)

    def test_rebase_preserves_history(self):
        state = {"initial_capital": 100000.0, "cash": 100256.85, "positions": [],
                 "closed_trades": [{"sym": "X"}], "agent_log": []}
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"):
            r = P.rebase_capital(1000000.0)
        self.assertTrue(r["ok"])
        self.assertEqual(state["closed_trades"], [{"sym": "X"}])
        self.assertTrue(any(x.get("event") == "capital_rebase" for x in state["agent_log"]))

    def test_option_order_auto_fills_live_chain_ltp(self):
        state = {"initial_capital": 1000000.0, "cash": 1000000.0,
                 "positions": [], "closed_trades": [], "agent_log": []}
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"), \
             patch.object(P, "_option_mark", return_value=(142.5, "chain_ltp")):
            r = P.place_order("NIFTY 25850 CE", "BUY", 1, entry=None,
                              instrument="option", underlying="NIFTY",
                              opt_type="CE", strike=25850)
        self.assertTrue(r.get("ok"))
        self.assertEqual(r["position"]["entry"], 142.5)
        self.assertEqual(r["position"]["fill_basis"], "chain_ltp")
        self.assertEqual(r["position"]["lot_size"], 75)

    def test_option_order_refuses_when_chain_unavailable(self):
        state = {"initial_capital": 1000000.0, "cash": 1000000.0,
                 "positions": [], "closed_trades": [], "agent_log": []}
        with patch.object(P, "_load", return_value=state), patch.object(P, "_save"), \
             patch.object(P, "_option_mark", return_value=(0.0, "entry_fallback")):
            r = P.place_order("NIFTY 25850 CE", "BUY", 1, entry=None,
                              instrument="option", underlying="NIFTY",
                              opt_type="CE", strike=25850)
        self.assertIn("error", r)
        self.assertEqual(state["positions"], [])


if __name__ == "__main__":
    unittest.main()
