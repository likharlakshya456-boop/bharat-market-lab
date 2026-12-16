"""Historical replay fixture tests: complete grid, visible gaps, disabled sessions."""
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from sm import replay as R


def frame(day, bars=75, tf="5m", tz= R.IST):
    step = R.TF_INFO[tf]["minutes"]
    start = datetime(day.year, day.month, day.day, 9, 15, tzinfo=tz)
    idx = [start + timedelta(minutes=step * i) for i in range(bars)]
    return pd.DataFrame(
        {"open": [100 + i * 0.1 for i in range(bars)],
         "high": [101 + i * 0.1 for i in range(bars)],
         "low": [99 + i * 0.1 for i in range(bars)],
         "close": [100.5 + i * 0.1 for i in range(bars)],
         "volume": [1000] * bars},
        index=pd.DatetimeIndex(idx),
    )


class ReplayTests(unittest.TestCase):
    def setUp(self):
        R.reset_cache()
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        (self.root / "5m").mkdir()
        (self.root / "60m").mkdir()
        df = pd.concat([frame(date(2026, 1, 2)), frame(date(2026, 1, 5))])
        df.to_pickle(self.root / "5m" / "TEST.pkl")
        # 5 Jan: remove 11:00 and 11:05 so the gap is visible and the session disabled
        bad = frame(date(2026, 1, 6))
        bad = bad.drop(pd.Timestamp(datetime(2026, 1, 6, 11, 0, tzinfo=R.IST)),
                       errors="ignore")
        bad = bad.drop(pd.Timestamp(datetime(2026, 1, 6, 11, 5, tzinfo=R.IST)),
                       errors="ignore")
        pd.concat([df, bad]).to_pickle(self.root / "5m" / "TEST.pkl")
        # A weekend session must never be offered.
        pd.concat([pd.read_pickle(self.root / "5m" / "TEST.pkl"),
                   frame(date(2026, 1, 3))]).to_pickle(self.root / "5m" / "TEST.pkl")
        frame(date(2026, 1, 2), bars=7, tf="60m").to_pickle(self.root / "60m" / "TEST.pkl")

    def tearDown(self):
        R.reset_cache()
        self.dir.cleanup()

    def test_symbols_are_local_and_sorted(self):
        out = R.symbols_payload("5m", root=self.root)
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["symbols"][0]["sym"], "TEST")
        self.assertEqual(R.symbols_payload("1d", root=self.root).get("error"), "unsupported timeframe")

    def test_sessions_split_complete_incomplete_and_weekend(self):
        out = R.sessions_payload("TEST", "5m", root=self.root)
        self.assertTrue(out["available"])
        self.assertEqual([s["date"] for s in out["sessions"]], ["2026-01-05", "2026-01-02"])
        self.assertEqual(out["coverage"]["valid_sessions"], 2)
        excluded = {s["date"]: s for s in out["excluded"]}
        self.assertIn("2026-01-06", excluded)
        self.assertEqual(excluded["2026-01-06"]["missing_count"], 2)
        self.assertFalse(excluded["2026-01-06"]["complete"])
        self.assertTrue(excluded["2026-01-03"]["weekend"])
        self.assertIn("2026-01-06T11:00:00", excluded["2026-01-06"]["missing_slots"][0])

    def test_complete_session_returns_actual_bars_only(self):
        out = R.bars_payload("TEST", "5m", "2026-01-05", root=self.root)
        self.assertTrue(out["available"])
        self.assertFalse(out["is_live"])
        self.assertIn("not live", out["banner"])
        self.assertEqual(len(out["bars"]), 75)
        self.assertEqual(out["missing_slots"], [])
        self.assertEqual(out["bars"][0]["time"], "2026-01-05T09:15:00+05:30")
        self.assertEqual(out["bars"][-1]["time"], "2026-01-05T15:25:00+05:30")

    def test_incomplete_session_is_disabled_and_gap_is_named(self):
        out = R.bars_payload("TEST", "5m", "2026-01-06", root=self.root)
        self.assertFalse(out["available"])
        self.assertEqual(out["error"], "incomplete_dataset")
        self.assertEqual(out["session"]["missing_count"], 2)
        self.assertIn("2026-01-06T11:00:00+05:30", out["session"]["missing_slots"])

    def test_weekend_session_is_not_found(self):
        out = R.bars_payload("TEST", "5m", "2026-01-03", root=self.root)
        self.assertFalse(out["available"])
        self.assertEqual(out["error"], "incomplete_dataset")
        self.assertTrue(out["session"]["weekend"])

    def test_invalid_date_and_traversal_are_rejected(self):
        self.assertEqual(R.bars_payload("TEST", "5m", "not-a-date", root=self.root)["error"],
                         "invalid_session_date")
        self.assertIn("unsupported symbol", R.sessions_payload("../TEST", "5m", root=self.root)["error"])
        self.assertIn("unsupported timeframe", R.sessions_payload("TEST", "1m", root=self.root)["error"])

    def test_60m_grid(self):
        out = R.bars_payload("TEST", "60m", "2026-01-02", root=self.root)
        self.assertTrue(out["available"])
        self.assertEqual(len(out["bars"]), 7)
        self.assertEqual(out["bars"][-1]["time"], "2026-01-02T15:15:00+05:30")

    def test_naive_bar_index_is_unverified(self):
        p = self.root / "5m" / "NAIVE.pkl"
        f = frame(date(2026, 1, 2))
        f.index = f.index.tz_localize(None)
        f.to_pickle(p)
        out = R.sessions_payload("NAIVE", "5m", root=self.root)
        self.assertFalse(out["available"])
        self.assertEqual(out["error"], "dataset_unverified_time")


if __name__ == "__main__":
    unittest.main()
