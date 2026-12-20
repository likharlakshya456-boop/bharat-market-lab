import unittest
from datetime import date, datetime
from unittest import mock

from sm import market as M
from sm import strategy_live as SL


class TestLastTradingDay(unittest.TestCase):
    def test_weekend_returns_friday(self):
        t = datetime(2026, 12, 20, 13, 0, tzinfo=M.IST)   # Sunday
        with mock.patch.object(M, "holidays", return_value=set()):
            self.assertEqual(M.last_trading_day(t), date(2026, 12, 18))

    def test_before_first_bar_closes_on_a_trading_day_returns_previous_session(self):
        t = datetime(2026, 12, 18, 9, 0, tzinfo=M.IST)    # Friday pre-open
        with mock.patch.object(M, "holidays", return_value=set()):
            self.assertEqual(M.last_trading_day(t), date(2026, 12, 17))
        t = datetime(2026, 12, 18, 9, 16, tzinfo=M.IST)   # first 5m bar still forming
        with mock.patch.object(M, "holidays", return_value=set()):
            self.assertEqual(M.last_trading_day(t), date(2026, 12, 17))

    def test_after_first_bar_closes_on_a_trading_day_returns_today(self):
        t = datetime(2026, 12, 18, 9, 21, tzinfo=M.IST)   # first 5m bar closed
        with mock.patch.object(M, "holidays", return_value=set()):
            self.assertEqual(M.last_trading_day(t), date(2026, 12, 18))
        t = datetime(2026, 12, 18, 16, 0, tzinfo=M.IST)   # Friday after close
        with mock.patch.object(M, "holidays", return_value=set()):
            self.assertEqual(M.last_trading_day(t), date(2026, 12, 18))

    def test_holiday_is_skipped(self):
        t = datetime(2026, 12, 21, 10, 0, tzinfo=M.IST)   # Monday holiday
        with mock.patch.object(M, "holidays", return_value={"2026-12-21"}):
            self.assertEqual(M.last_trading_day(t), date(2026, 12, 18))


class TestStaleBars(unittest.TestCase):
    def test_friday_bars_on_sunday_are_the_latest_session(self):
        self.assertIsNone(SL.bars_are_stale(date(2026, 12, 18), date(2026, 12, 18)))

    def test_older_bars_are_flagged_with_expected_session(self):
        msg = SL.bars_are_stale(date(2026, 12, 17), date(2026, 12, 18))
        self.assertIn("stale bars", msg)
        self.assertIn("expected 2026-12-18", msg)


if __name__ == "__main__":
    unittest.main()
