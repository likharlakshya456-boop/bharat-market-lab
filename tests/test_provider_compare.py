"""Provider comparison: alignment, tolerances and honest non-comparability."""
from __future__ import annotations

import unittest
from unittest import mock

from sm import provider_compare as PC


def q(symbol="NIFTY", ltp=24000.0, pct=0.50, status="fresh", session="open",
      source="nse", fetch=1765000000.0, source_time=None, freshness="fetch_time_only",
      **extra):
    row = {
        "symbol": symbol, "ltp": ltp, "pct": pct, "status": status,
        "session": session, "source": source, "fetch_time": fetch,
        "source_time": source_time, "freshness_basis": freshness,
    }
    row.update(extra)
    return row


class CompareQuotesTests(unittest.TestCase):
    def test_aligned_indices_within_tolerance(self):
        left = q(ltp=24000.10, pct=0.50, fetch=1765000000.0)
        right = q(ltp=24000.00, pct=0.50, source="yahoo", fetch=1765000030.0)
        out = PC.compare_quotes(left, right, "index", now=1765000060.0, label="NIFTY 50")
        self.assertEqual(out["status"], "within_tolerance")
        self.assertEqual(out["label"], "NIFTY 50")
        self.assertAlmostEqual(out["absolute_diff"], 0.10, places=4)
        self.assertAlmostEqual(out["percent_diff"], 0.0004, places=4)
        self.assertEqual(out["timestamp_delta_sec"], 30.0)
        self.assertEqual(out["reference_side"], "right")
        self.assertEqual(out["provider_calls"] if "provider_calls" in out else 0, 0)

    def test_outside_tolerance_is_flagged_not_resolved(self):
        left = q(ltp=24050.0, pct=0.90)
        right = q(ltp=24000.0, pct=0.50, source="yahoo")
        out = PC.compare_quotes(left, right, "index", now=1765000060.0)
        self.assertEqual(out["status"], "outside_tolerance")
        self.assertFalse(out["within_tolerance"])
        self.assertIn("absolute_difference_exceeds_tolerance", out["warnings"])
        self.assertIn("pct_difference_exceeds_tolerance", out["warnings"])
        self.assertIn("outside_tolerance", out["status"])

    def test_delayed_pair_still_comparable_with_warning(self):
        left = q(ltp=100.0, pct=1.0, status="delayed", session="open", symbol="INFY")
        right = q(ltp=100.02, pct=1.0, status="delayed", session="open", symbol="INFY",
                  source="yahoo")
        out = PC.compare_quotes(left, right, "equity", now=1765000060.0)
        self.assertEqual(out["status"], "within_tolerance")
        self.assertIn("left_delayed", out["warnings"])
        self.assertIn("right_delayed", out["warnings"])

    def test_stale_pair_is_not_comparable(self):
        left = q(ltp=100.0, status="stale", session="open", symbol="INFY")
        right = q(ltp=100.0, session="open", symbol="INFY", source="yahoo")
        out = PC.compare_quotes(left, right, "equity", now=1765000060.0)
        self.assertEqual(out["status"], "not_comparable")
        self.assertEqual(out["not_comparable_reason"], "left_status_stale")
        self.assertIsNone(out["absolute_diff"])

    def test_wrong_symbol_is_not_comparable(self):
        left = q(ltp=1500.0, session="open", symbol="INFY")
        right = q(ltp=1500.0, session="open", symbol="TCS", source="yahoo")
        out = PC.compare_quotes(left, right, "equity", now=1765000060.0)
        self.assertEqual(out["status"], "not_comparable")
        self.assertEqual(out["not_comparable_reason"], "symbol_mismatch")

    def test_session_mismatch_is_not_comparable(self):
        left = q(session="open")
        right = q(session="closed", status="closed", freshness="provider_time")
        out = PC.compare_quotes(left, right, "index", now=1765000060.0)
        self.assertEqual(out["status"], "not_comparable")
        self.assertEqual(out["not_comparable_reason"], "session_mismatch")

    def test_missing_timestamp_is_not_comparable(self):
        left = q(fetch=None, source_time=None, freshness="none")
        right = q(fetch=None, source_time=None, freshness="none")
        out = PC.compare_quotes(left, right, "index", now=1765000060.0)
        self.assertEqual(out["status"], "not_comparable")
        self.assertEqual(out["not_comparable_reason"], "missing_timestamp")

    def test_open_samples_outside_alignment_window_are_not_comparable(self):
        left = q(fetch=1765000000.0)
        right = q(fetch=1765000200.0, source="yahoo")
        out = PC.compare_quotes(left, right, "index", now=1765000300.0)
        self.assertEqual(out["status"], "not_comparable")
        self.assertIn("timestamps_not_aligned", out["not_comparable_reason"])

    def test_fetch_time_only_is_a_warning_not_live_claim(self):
        left = q(source_time=None, freshness="fetch_time_only")
        right = q(source_time=None, freshness="fetch_time_only", source="yahoo")
        out = PC.compare_quotes(left, right, "index", now=1765000060.0)
        self.assertEqual(out["status"], "within_tolerance")
        self.assertIn("left_fetch_time_only", out["warnings"])
        self.assertIn("right_fetch_time_only", out["warnings"])
        self.assertIn("is_live", out["left"])

    def test_closed_pair_is_qualified(self):
        left = q(status="closed", session="closed", fetch=1765000000.0,
                 freshness="provider_time", is_live=False)
        right = q(status="closed", session="closed", fetch=1765000300.0,
                  source="yahoo", freshness="provider_time", is_live=False)
        out = PC.compare_quotes(left, right, "index", now=1765000400.0)
        self.assertEqual(out["status"], "within_tolerance")
        self.assertIn("left_closed", out["warnings"])
        self.assertIn("right_closed", out["warnings"])
        self.assertIn("closed_samples_taken_at_different_times", out["warnings"])

    def test_missing_side_is_not_comparable(self):
        out = PC.compare_quotes({}, {}, "index", now=1765000060.0)
        self.assertEqual(out["status"], "not_comparable")
        self.assertEqual(out["not_comparable_reason"], "missing_provider_sample")

    def test_zero_reference_price_has_no_percent_diff(self):
        left = q(ltp=0.01)
        right = q(ltp=0.0)
        out = PC.compare_quotes(left, right, "index", now=1765000060.0)
        # The absolute floor still governs; a zero denominator never divides.
        self.assertEqual(out["status"], "within_tolerance")
        self.assertIsNone(out["percent_diff"])


class OptionSectionTests(unittest.TestCase):
    def test_no_cached_snapshot_is_not_loaded_and_makes_no_request(self):
        with mock.patch.object(PC.OC, "cached_snapshot", return_value=None) as cached:
            out = PC._option_section(1765000060.0)
        self.assertEqual(out["status"], "not_loaded")
        self.assertIn("never starts a provider request", out["note"])
        cached.assert_called_once()

    def test_cached_snapshot_compares_spot_only(self):
        meta = {
            "spot": 24010.0, "prev_close": 23900.0, "expiry": "2026-12-17",
            "window": 10, "strike_rows_total": 41, "snapshot_status": "delayed",
            "snapshot_time": 1765000000.0, "fetched_at": 1765000010.0,
            "spot_source": "upstox_chain", "snapshot_freshness_basis": "provider_time",
            "flags": {"below_intrinsic": 2},
        }
        index = q(ltp=24000.0, pct=0.46, source="nse", source_time=1765000015.0,
                  freshness="provider_time", session="open")
        with mock.patch.object(PC.OC, "cached_snapshot", return_value=meta), \
             mock.patch.object(PC, "_feed_index", return_value=index), \
             mock.patch.object(PC.M, "market_status", return_value="open"):
            out = PC._option_section(1765000060.0)
        self.assertEqual(out["status"], "sampled")
        self.assertEqual(out["scope"]["expiry"], "2026-12-17")
        self.assertFalse(out["scope"]["premiums_compared"])
        self.assertEqual(out["flags"], {"below_intrinsic": 2})
        self.assertIn(out["comparison"]["status"],
                      ("within_tolerance", "outside_tolerance", "not_comparable"))


class SampleTests(unittest.TestCase):
    def test_sample_reports_zero_provider_calls_and_not_comparable_sensex(self):
        with mock.patch.object(PC, "_feed_index", return_value=q(ltp=24000.0)), \
             mock.patch.object(PC, "_nse_index", return_value=None), \
             mock.patch.object(PC.OC, "cached_snapshot", return_value=None), \
             mock.patch.object(PC.B, "snapshot", return_value=[]), \
             mock.patch.object(PC.L, "S", {}):
            out = PC.sample(now=1765000060.0)
        self.assertEqual(out["provider_calls"], 0)
        self.assertEqual(out["mode"], "read_existing_snapshots")
        self.assertEqual(len(out["comparisons"]), 3)
        self.assertEqual(out["comparisons"][2]["label"], "SENSEX")
        self.assertEqual(out["comparisons"][2]["status"], "not_comparable")
        self.assertEqual(out["options"]["status"], "not_loaded")
        self.assertIn("not a live comparison loop", out["notes"][0])


if __name__ == "__main__":
    unittest.main()
