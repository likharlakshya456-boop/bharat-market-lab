"""Deterministic fixtures for the market-data validation helpers.

Covers every state the live validator can meet: open, closed, holiday,
delayed, stale, missing timestamp, provider timeout and partial data.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ops"))

import validate_market_data as V  # noqa: E402


def q(**kw):
    row = {"ltp": 25000.0, "prev": 24900.0, "change": 100.0, "pct": 0.401606,
           "pct_display": "+0.40%", "status": "fresh", "source_time": "2026-12-16T08:00:00+00:00",
           "fetch_time": "2026-12-16T08:00:02+00:00", "freshness_basis": "source_time",
           "is_live": True}
    row.update(kw)
    return row


class ArithmeticFixtures(unittest.TestCase):
    def test_consistent_row(self):
        self.assertEqual(V.check_quote_arithmetic(q()), [])

    def test_rounding_tolerance_accepted(self):
        row = q(ltp=25000.0, prev=24900.0, change=100.004, pct=0.401622, pct_display="+0.40%")
        self.assertEqual(V.check_quote_arithmetic(row), [])

    def test_wrong_change_flagged(self):
        issues = V.check_quote_arithmetic(q(change=99.0))
        self.assertTrue(any("change" in i for i in issues), issues)

    def test_wrong_pct_flagged(self):
        issues = V.check_quote_arithmetic(q(pct=5.0))
        self.assertTrue(any("pct" in i for i in issues), issues)

    def test_display_sign_mismatch_flagged(self):
        issues = V.check_quote_arithmetic(q(pct=-0.4, change=-99.6, pct_display="+0.40%"))
        self.assertTrue(any("sign" in i for i in issues), issues)

    def test_bp_display_scaled(self):
        row = q(ltp=25000.05, prev=25000.0, change=0.05, pct=0.0002, pct_display="+0.20 bp")
        self.assertEqual(V.check_quote_arithmetic(row), [])

    def test_partial_row_missing_ltp(self):
        issues = V.check_quote_arithmetic(q(ltp=None))
        self.assertTrue(any("missing ltp" in i for i in issues), issues)


class FreshnessFixtures(unittest.TestCase):
    def test_open_live(self):
        f = V.freshness_claim(q(), "open")
        self.assertEqual(f["claim"], "live")

    def test_closed_is_official_close_not_live(self):
        f = V.freshness_claim(q(status="closed", is_live=False), "closed")
        self.assertEqual(f["claim"], "closed_official")
        self.assertFalse(f["contradiction"])

    def test_holiday_never_claims_live(self):
        f = V.freshness_claim(q(status="closed", is_live=False), "closed")
        self.assertNotEqual(f["claim"], "live")

    def test_delayed(self):
        self.assertEqual(V.freshness_claim(q(status="delayed", is_live=False))["claim"], "delayed")

    def test_stale_with_live_flag_is_contradiction(self):
        f = V.freshness_claim(q(status="stale", is_live=True))
        self.assertTrue(f["contradiction"])

    def test_missing_timestamp_is_fetch_time_only_never_live(self):
        f = V.freshness_claim(q(source_time=None, freshness_basis="fetch_time_only"))
        self.assertEqual(f["claim"], "fresh_fetch_time_only")
        self.assertNotEqual(f["claim"], "live")

    def test_timeout_error_shape(self):
        f = V.freshness_claim({"status": "unavailable", "is_live": False})
        self.assertEqual(f["claim"], "unavailable")


class CrossRouteFixtures(unittest.TestCase):
    def test_aligned_agree(self):
        a = q(ltp=25000.0, prev=24900.0)
        b = q(ltp=25000.005, prev=24900.0)
        cmp = V.cross_route(a, b)
        self.assertTrue(cmp["comparable"] and cmp["ok"], cmp)

    def test_small_difference_within_tolerance(self):
        cmp = V.cross_route(q(ltp=25000.0), q(ltp=25000.01))
        self.assertTrue(cmp["comparable"] and cmp["ok"], cmp)

    def test_value_mismatch_flagged(self):
        cmp = V.cross_route(q(ltp=25000.0), q(ltp=25010.0))
        self.assertTrue(cmp["comparable"] and not cmp["ok"], cmp)

    def test_unaligned_snapshots_not_comparable(self):
        cmp = V.cross_route(q(fetch_time="2026-12-16T08:00:00+00:00"),
                            q(fetch_time="2026-12-16T08:03:00+00:00"))
        self.assertFalse(cmp["comparable"])
        self.assertIn("apart", cmp["reason"])

    def test_partial_missing_value(self):
        cmp = V.cross_route(q(ltp=None), q())
        self.assertFalse(cmp["comparable"])

    def test_wrong_symbol_mapping_missing_on_route(self):
        # a symbol absent on one route is reported as partial by the caller
        cmp = V.cross_route(q(), {})
        self.assertFalse(cmp["comparable"])


if __name__ == "__main__":
    unittest.main()
