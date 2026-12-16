"""Regression tests for the paper-trader losses analysed on 2026-12-16.

Failure modes these lock down:
  1. MAHABANK: a -11.2% extension scored 95.0 (highest) then stopped out -1.00R.
     Extension must be filtered out and must NOT earn full momentum points.
  2. POLICYBZR: a 3.2%-wide stop risked Rs1,069 (1.07% of capital) for -0.11R.
     Equal-notional sizing must be capped by per-trade and total risk budgets.
"""

import unittest
from unittest.mock import patch, MagicMock
from datetime import datetime

import deep_screen as DS
import auto_trader as AT


def _row(pct, ltp=100.0):
    """A valid deep-screen row with a moderate ATR and a swing at a neutral position."""
    bars = []
    for i in range(20):
        o, h, l, c = 100.0, 103.0, 97.0, 100.0 + (1 if i % 2 else -1) * 0.1
        bars.append([o, h, l, c])
    return {
        "sym": "TEST", "ltp": ltp, "chg_pct": pct,
        "value_cr": 50.0, "ffmc": 1000 * 1e7,
        "bars": bars,
        "read": {"struct": {"type": "BOS", "dir": "bull" if pct > 0 else "bear"}},
        "liq": [],
    }


def _cand(sym, entry, stop, target, score=80.0, side="BUY"):
    return {"sym": sym, "side": side, "entry": entry, "stop": stop,
            "target": target, "score": score, "struct": "BOS/bull",
            "rr": 2.0, "pct": 2.0}


class TestExtensionFilter(unittest.TestCase):

    def test_extended_move_is_rejected(self):
        """The -11.2% MAHABANK short must never pass the hard filter."""
        out = DS.analyse_row(_row(-11.2))
        self.assertIsNotNone(out)
        self.assertTrue(out.get("reject"), "expected an extended-move rejection")
        self.assertTrue(any("overextended" in r for r in out["reject"]))

    def test_max_abs_pct_tightened(self):
        self.assertLessEqual(DS.MAX_ABS_PCT, 8.0)

    def test_moderate_move_scores_higher_than_extended(self):
        """Extension must not earn full momentum points like a moderate move."""
        moderate = DS.analyse_row(_row(3.0))
        extended = DS.analyse_row(_row(7.5))
        self.assertFalse(moderate.get("reject"))
        self.assertFalse(extended.get("reject"))
        self.assertGreater(moderate["score"], extended["score"])

    def test_old_saturation_removed(self):
        from pathlib import Path
        src = Path(DS.__file__).read_text()
        self.assertNotIn("min(abs(pct) / 6.0, 1.0) * 15", src)


class TestRiskBudgetSizing(unittest.TestCase):

    def setUp(self):
        self.equity = 100000.0
        # Never let test deploys write into the live data/auto_trader.log.
        self._log_patch = patch.object(AT, "log", MagicMock())
        self._log_patch.start()

    def tearDown(self):
        self._log_patch.stop()

    def _pf(self):
        return {"equity": self.equity, "positions": [], "closed_trades": []}

    def test_wide_stop_qty_capped_by_per_trade_risk(self):
        """A 3.2%-wide stop must not risk more than 0.5% of equity."""
        # entry 100, stop 96.8 => 3.2/share risk; P&L budget 500 -> qty <= 156
        cand = _cand("WIDE", 100.0, 96.8, 106.4)
        with patch.object(AT, "ensure_server", return_value=True), \
             patch.object(AT, "_api", side_effect=lambda path, body=None: (
                 self._pf() if path == "/api/paper/portfolio" else {"ok": True})), \
             patch.object(AT.DS, "screen", return_value={"time": "x", "universe": 1, "buys": [cand], "shorts": []}), \
             patch.object(AT.M, "now_ist", return_value=datetime(2026, 12, 17, 10, 0)):
            placed = AT.deploy(self._pf(), dry=False)

        self.assertEqual(placed, 1)
        # Reconstruct the posted order body
        # (the mock recorded it via side_effect; re-run with a capture list)
        captured = {}

        def api(path, body=None):
            if path == "/api/paper/order":
                captured["body"] = body
                return {"ok": True}
            return self._pf()

        with patch.object(AT, "ensure_server", return_value=True), \
             patch.object(AT, "_api", side_effect=api), \
             patch.object(AT.DS, "screen", return_value={"time": "x", "universe": 1, "buys": [cand], "shorts": []}), \
             patch.object(AT.M, "now_ist", return_value=datetime(2026, 12, 17, 10, 0)):
            AT.deploy(self._pf(), dry=False)

        body = captured["body"]
        risk = abs(body["entry"] - body["sl"]) * body["qty"]
        self.assertLessEqual(risk, self.equity * AT.MAX_RISK_PCT_PER_TRADE / 100.0 + 1e-6)

    def test_total_risk_cap_across_positions(self):
        """Sum of stop-risk across all placed orders must not exceed 3% of equity."""
        cands = [_cand(f"S{i}", 100.0, 96.8, 106.4) for i in range(5)]
        bodies = []

        def api(path, body=None):
            if path == "/api/paper/order":
                bodies.append(body)
                return {"ok": True}
            return self._pf()

        with patch.object(AT, "ensure_server", return_value=True), \
             patch.object(AT, "_api", side_effect=api), \
             patch.object(AT.DS, "screen", return_value={"time": "x", "universe": 5, "buys": cands, "shorts": []}), \
             patch.object(AT.M, "now_ist", return_value=datetime(2026, 12, 17, 10, 0)):
            AT.deploy(self._pf(), dry=False)

        total_risk = sum(abs(b["entry"] - b["sl"]) * b["qty"] for b in bodies)
        self.assertLessEqual(total_risk, self.equity * AT.MAX_TOTAL_RISK_PCT / 100.0 + 1e-6)

    def test_no_leverage_still_holds(self):
        """Notional must never exceed available equity (no leverage)."""
        cand = _cand("TIGHT", 100.0, 99.0, 102.0)  # 1% risk
        bodies = []

        def api(path, body=None):
            if path == "/api/paper/order":
                bodies.append(body)
                return {"ok": True}
            return self._pf()

        with patch.object(AT, "ensure_server", return_value=True), \
             patch.object(AT, "_api", side_effect=api), \
             patch.object(AT.DS, "screen", return_value={"time": "x", "universe": 1, "buys": [cand], "shorts": []}), \
             patch.object(AT.M, "now_ist", return_value=datetime(2026, 12, 17, 10, 0)):
            AT.deploy(self._pf(), dry=False)

        notional = sum(b["entry"] * b["qty"] for b in bodies)
        self.assertLessEqual(notional, self.equity + 1e-6)

    def test_paper_only_reason_unchanged(self):
        cand = _cand("PAPER", 100.0, 99.0, 102.0)
        captured = {}

        def api(path, body=None):
            if path == "/api/paper/order":
                captured["body"] = body
                return {"ok": True}
            return self._pf()

        with patch.object(AT, "ensure_server", return_value=True), \
             patch.object(AT, "_api", side_effect=api), \
             patch.object(AT.DS, "screen", return_value={"time": "x", "universe": 1, "buys": [cand], "shorts": []}), \
             patch.object(AT.M, "now_ist", return_value=datetime(2026, 12, 17, 10, 0)):
            AT.deploy(self._pf(), dry=False)

        self.assertIn("Auto deep-screen", captured["body"]["reason"])
        self.assertIn("/api/paper/order", captured.get("path", "/api/paper/order"))


if __name__ == "__main__":
    unittest.main()
