"""Tests for engines/best_strategy.py — Best Strategy Selector for Paper Trading.

All external dependencies (feed, market clock, intelligence engine, feature
builder, strategy library, scorer) are mocked so tests are deterministic and
never make network calls.
"""

import unittest
from unittest.mock import patch, MagicMock
import pandas as pd
import numpy as np

from engines import best_strategy as BS


def _make_df(n=100):
    """Synthetic 5m DataFrame with IST index, regular session."""
    idx = pd.date_range("2026-12-17 09:15", periods=n, freq="5min", tz="Asia/Kolkata")
    closes = 100.0 + np.cumsum(np.random.randn(n) * 0.3)
    return pd.DataFrame({
        "open": closes - 0.2,
        "high": closes + 0.4,
        "low": closes - 0.4,
        "close": closes,
        "volume": np.random.randint(1000, 10000, n),
    }, index=idx)


def _make_feat(signal_last=True, stop_dist=8.0, side="LONG"):
    """Feature dict where the last bar carries a signal (or not)."""
    n = 100
    c = np.full(n, 100.0)
    o = np.full(n, 99.8)
    h = np.full(n, 100.4)
    l = np.full(n, 99.6)
    sig = np.zeros(n, bool)
    if signal_last:
        sig[-1] = True
    stp = np.full(n, np.nan)
    if side == "LONG":
        stp[-1] = 100.0 - stop_dist
    else:
        stp[-1] = 100.0 + stop_dist
    return {
        "o": o, "h": h, "l": l, "c": c, "v": np.full(n, 5000),
        "day": np.zeros(n, int), "k": np.arange(n),
        "first": np.r_[True, np.zeros(n - 1, bool)],
        "last": np.r_[np.zeros(n - 1, bool), True],
        "mins": np.arange(n) * 5,
        "n": n, "sign": 1,
        "atr": np.full(n, 1.0), "rng": np.full(n, 0.8), "body": np.full(n, 0.4),
        "vwap": np.full(n, 100.0),
        "ema9": np.full(n, 100.0), "ema21": np.full(n, 100.0), "ema50": np.full(n, 100.0),
        "rsi": np.full(n, 55.0), "rsi2": np.full(n, 55.0),
        "macd": np.full(n, 0.5), "macds": np.full(n, 0.3),
        "bbu": np.full(n, 101.0), "bbl": np.full(n, 99.0), "bbm": np.full(n, 100.0),
        "bbw": np.full(n, 0.04), "kcu": np.full(n, 101.5), "kcl": np.full(n, 98.5),
        "squeeze": np.zeros(n, bool),
        "st_dir": np.full(n, 1), "st_line": np.full(n, 100.0),
        "pdi": np.full(n, 30.0), "mdi": np.full(n, 20.0), "adx": np.full(n, 30.0),
        "dch": np.full(n, 101.0), "dcl": np.full(n, 99.0),
        "ha_bull": np.zeros(n, bool), "ha_bear": np.zeros(n, bool),
        "ha_nowick_bull": np.zeros(n, bool), "ha_bull_prev": np.zeros(n, bool),
        "dopen": np.full(n, 100.0), "hod": np.full(n, 101.0), "lod": np.full(n, 99.0),
        "hod_prev": np.full(n, 100.0), "lod_prev": np.full(n, 99.0),
        "or15h": np.full(n, 101.0), "or15l": np.full(n, 99.0),
        "or30h": np.full(n, 101.0), "or30l": np.full(n, 99.0),
        "pdh": np.full(n, 101.0), "pdl": np.full(n, 99.0), "pdc": np.full(n, 100.0),
        "cpr_top": np.full(n, 101.0), "cpr_bot": np.full(n, 99.0),
        "r1": np.full(n, 101.0), "s1": np.full(n, 99.0),
        "gap": np.full(n, 0.5), "chg": np.full(n, 0.5),
        "dup": np.zeros(n, bool), "ddn": np.zeros(n, bool),
        "datr_pct": np.full(n, 1.0), "d_ret5": np.full(n, 0.5),
        "nr7": np.zeros(n, bool), "rvol": np.full(n, 1.5),
        "vavg": np.full(n, 5000.0),
        "bull_engulf": np.zeros(n, bool), "bear_engulf": np.zeros(n, bool),
        "hammer": np.zeros(n, bool), "star": np.zeros(n, bool),
        "inside": np.zeros(n, bool), "inside_prev": np.zeros(n, bool),
        "marubozu_bull": np.zeros(n, bool), "marubozu_bear": np.zeros(n, bool),
        "soldiers": np.zeros(n, bool), "crows": np.zeros(n, bool),
        "morning_star": np.zeros(n, bool), "evening_star": np.zeros(n, bool),
        "swh": np.full(n, np.nan), "swl": np.full(n, np.nan),
        "low3": np.full(n, 99.0), "high3": np.full(n, 101.0),
        "low6": np.full(n, 99.0), "high6": np.full(n, 101.0),
        "ix_up": np.ones(n, bool), "ix_dn": np.zeros(n, bool),
        "ix_chg": np.zeros(n), "rs": np.zeros(n),
        "ts": np.arange(n, dtype="int64") * 300 + 1797400000,
        "sig": sig, "stop": stp,
    }


def _make_strategy_fn(sig_last=True, stop_dist=8.0, side="LONG"):
    """Strategy function returning (signal_array, stop_array)."""
    def fn(f):
        sig = np.zeros(f["n"], bool)
        if sig_last:
            sig[-1] = True
        stp = np.full(f["n"], np.nan)
        if side == "LONG":
            stp[-1] = float(f["c"][-1]) - stop_dist
        else:
            stp[-1] = float(f["c"][-1]) + stop_dist
        return sig, stp
    return fn


def _make_setup(score=75, entry=100.0, sl=92.0, side="LONG", qty=25):
    """score_and_size return value for an ENTRY_READY setup."""
    if side == "LONG":
        t1 = round(entry + (entry - sl) * 1.8, 2)
        t2 = round(entry + (entry - sl) * 2.0, 2)
        t3 = round(entry + (entry - sl) * 3.0, 2)
    else:
        t1 = round(entry - (sl - entry) * 1.8, 2)
        t2 = round(entry - (sl - entry) * 2.0, 2)
        t3 = round(entry - (sl - entry) * 3.0, 2)
    return {
        "sym": "TEST",
        "direction": side,
        "setup": "Test Strategy",
        "state": "ENTRY_READY",
        "execution_mode": "MANUAL_ONLY",
        "entry": entry,
        "sl": sl,
        "t1": t1,
        "t2": t2,
        "t3": t3,
        "qty": qty,
        "net_rr": 2.0,
        "quant_score": score,
        "edge": round(score / 120.0, 2),
        "fvg": None,
        "confluence": False,
        "missing_data": [],
    }


class TestBestStrategy(unittest.TestCase):

    def setUp(self):
        # Clear caches between tests
        BS._CACHE.clear()
        BS._FAILED.clear()

    def _patch_all(self, regime="BULLISH", signal_last=True, score=75, side="LONG"):
        """Patch all external dependencies and return the mocks."""
        feat = _make_feat(signal_last=signal_last, side=side)
        setup = _make_setup(score=score, side=side)

        m_scan = MagicMock(return_value={
            "regime": regime,
            "breadth": {"bullish": 5, "bearish": 3},
            "bullish": [{"sym": "RELIANCE", "chg_pct": 2.0, "ltp": 100.0}],
            "bearish": [{"sym": "INFY", "chg_pct": -2.0, "ltp": 100.0}],
        })
        m_candles = MagicMock(return_value=(_make_df(), None))
        m_market_status = MagicMock(return_value="open")
        m_minute_now = MagicMock(return_value=100)
        m_build = MagicMock(return_value=feat)
        m_mirror = MagicMock(side_effect=lambda df: df)
        m_strategies = MagicMock()
        m_strategies.__getitem__ = MagicMock(
            return_value=_make_strategy_fn(sig_last=signal_last, side=side))
        m_strategies.__contains__ = MagicMock(return_value=True)
        m_strategies.keys = MagicMock(return_value=list(BS.BULLISH_STRATEGIES))
        m_score = MagicMock(return_value=setup)

        patches = [
            patch.object(BS.E1, "scan", m_scan),
            patch.object(BS.F, "candles", m_candles),
            patch.object(BS.F, "STATE", {"slow_until": 0}),
            patch.object(BS.M, "market_status", m_market_status),
            patch.object(BS.M, "minute_now", m_minute_now),
            patch.object(BS.LF, "build", m_build),
            patch.object(BS.LF, "mirror", m_mirror),
            patch.object(BS, "STRATEGIES", m_strategies),
            patch.object(BS, "score_and_size", m_score),
        ]
        for p in patches:
            p.start()
        return m_scan, m_candles, m_build, m_mirror, m_strategies, m_score

    def _unpatch_all(self):
        patch.stopall()

    def tearDown(self):
        self._unpatch_all()

    def test_returns_expected_structure(self):
        self._patch_all(regime="BULLISH", signal_last=True, score=80)
        try:
            result = BS.best_strategy(capital=100000, risk_pct=1.0, limit=3)
        finally:
            self._unpatch_all()
        self.assertEqual(result["regime"], "BULLISH")
        self.assertEqual(result["execution_mode"], "MANUAL_ONLY")
        self.assertIsInstance(result["evaluated"], int)
        self.assertIsInstance(result["top"], list)
        self.assertIsInstance(result["scanned_at"], str)
        self.assertLessEqual(len(result["top"]), 3)

    def test_no_signals_returns_empty_top(self):
        self._patch_all(regime="BULLISH", signal_last=False, score=0)
        try:
            result = BS.best_strategy(capital=100000, risk_pct=1.0, limit=5)
        finally:
            self._unpatch_all()
        self.assertEqual(result["top"], [])
        self.assertEqual(result["evaluated"], 0)

    def test_setups_ranked_by_quant_score(self):
        """Results must be sorted by quant_score descending."""
        feat = _make_feat(signal_last=True)
        m_scan = MagicMock(return_value={
            "regime": "BULLISH",
            "breadth": {"bullish": 2, "bearish": 0},
            "bullish": [
                {"sym": "RELIANCE", "chg_pct": 2.0, "ltp": 100.0},
                {"sym": "INFY", "chg_pct": 1.5, "ltp": 100.0},
            ],
            "bearish": [],
        })
        m_candles = MagicMock(return_value=(_make_df(), None))
        m_market_status = MagicMock(return_value="open")
        m_minute_now = MagicMock(return_value=100)
        m_build = MagicMock(return_value=feat)
        m_mirror = MagicMock(side_effect=lambda df: df)
        m_strategies = MagicMock()
        m_strategies.__getitem__ = MagicMock(
            return_value=_make_strategy_fn(sig_last=True, side="LONG"))
        m_strategies.__contains__ = MagicMock(return_value=True)
        m_strategies.keys = MagicMock(return_value=list(BS.BULLISH_STRATEGIES))

        patches = [
            patch.object(BS.E1, "scan", m_scan),
            patch.object(BS.F, "candles", m_candles),
            patch.object(BS.F, "STATE", {"slow_until": 0}),
            patch.object(BS.M, "market_status", m_market_status),
            patch.object(BS.M, "minute_now", m_minute_now),
            patch.object(BS.LF, "build", m_build),
            patch.object(BS.LF, "mirror", m_mirror),
            patch.object(BS, "STRATEGIES", m_strategies),
        ]
        for p in patches:
            p.start()
        try:
            result = BS.best_strategy(capital=100000, risk_pct=1.0, limit=10)
        finally:
            patch.stopall()

        self.assertGreater(len(result["top"]), 0)
        scores = [s["quant_score"] for s in result["top"]]
        self.assertEqual(scores, sorted(scores, reverse=True))
        # Every setup should be ENTRY_READY with paper-trade fields
        for s in result["top"]:
            self.assertEqual(s["state"], "ENTRY_READY")
            self.assertEqual(s["execution_mode"], "MANUAL_ONLY")
            self.assertGreater(s["qty"], 0)

    def test_limit_respected(self):
        self._patch_all(regime="BULLISH", signal_last=True, score=80)
        try:
            result = BS.best_strategy(capital=100000, risk_pct=1.0, limit=2)
        finally:
            self._unpatch_all()
        self.assertLessEqual(len(result["top"]), 2)

    def test_bearish_regime_evaluates_short_side(self):
        self._patch_all(regime="BEARISH", signal_last=True, score=85, side="SHORT")
        try:
            result = BS.best_strategy(capital=100000, risk_pct=1.0, limit=5)
        finally:
            self._unpatch_all()
        self.assertEqual(result["regime"], "BEARISH")
        if result["top"]:
            self.assertEqual(result["top"][0]["side"], "SHORT")

    def test_neutral_regime_evaluates_both_sides(self):
        self._patch_all(regime="NEUTRAL", signal_last=True, score=70, side="LONG")
        try:
            result = BS.best_strategy(capital=100000, risk_pct=1.0, limit=5)
        finally:
            self._unpatch_all()
        self.assertEqual(result["regime"], "NEUTRAL")

    def test_setup_has_paper_trade_fields(self):
        self._patch_all(regime="BULLISH", signal_last=True, score=80)
        try:
            result = BS.best_strategy(capital=100000, risk_pct=1.0, limit=1)
        finally:
            self._unpatch_all()
        if result["top"]:
            s = result["top"][0]
            for field in ("sym", "side", "entry", "sl", "t1", "t2", "t3", "qty",
                          "quant_score", "edge", "strategy", "state",
                          "execution_mode"):
                self.assertIn(field, s)
            self.assertEqual(s["execution_mode"], "MANUAL_ONLY")
            self.assertEqual(s["state"], "ENTRY_READY")
            self.assertGreater(s["qty"], 0)
            self.assertGreater(s["quant_score"], 0)

    def test_caching_returns_same_result(self):
        self._patch_all(regime="BULLISH", signal_last=True, score=80)
        try:
            r1 = BS.best_strategy(capital=100000, risk_pct=1.0, limit=3)
            r2 = BS.best_strategy(capital=100000, risk_pct=1.0, limit=3)
        finally:
            self._unpatch_all()
        self.assertEqual(r1, r2)


if __name__ == "__main__":
    unittest.main()
