"""Calendar/session tests with fixture holidays only (no network, no clock guessing)."""
import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from sm import market_calendar as C


def _now(y, m, d, hh, mm, ss=0):
    return datetime(y, m, d, hh, mm, ss, tzinfo=C.IST)


HOL = {
    "days": ["2026-01-15", "2026-01-26", "2026-03-03"],
    "fetched_at": "2026-01-01T10:00:00+05:30",
    "fetched_at_ist": "2026-01-01T10:00:00+05:30",
    "status": "verified",
    "stale": False,
    "source": C.HOLIDAY_SOURCE,
    "covered_years": [2026],
}


class CalendarStatusTests(unittest.TestCase):
    def test_equity_pre_open_open_and_close_boundaries(self):
        self.assertEqual(C.status_for("NSE_CM", _now(2026, 1, 2, 8, 59), HOL)["status"], "closed")
        pre = C.status_for("NSE_CM", _now(2026, 1, 2, 9, 5), HOL)
        self.assertEqual(pre["status"], "pre-open")
        self.assertEqual(pre["session"]["id"], "pre_open")
        self.assertEqual(C.status_for("NSE_CM", _now(2026, 1, 2, 9, 15), HOL)["status"], "open")
        self.assertEqual(C.status_for("NSE_CM", _now(2026, 1, 2, 15, 29, 59), HOL)["status"], "open")
        after = C.status_for("NSE_CM", _now(2026, 1, 2, 15, 30), HOL)
        self.assertEqual(after["status"], "closed")
        self.assertEqual(after["reason"], "After the regular session")

    def test_utc_input_is_converted_to_ist(self):
        # 03:50 UTC == 09:20 IST
        utc = datetime(2026, 1, 2, 3, 50, tzinfo=timezone.utc)
        st = C.status_for("NSE_CM", utc, HOL)
        self.assertEqual(st["status"], "open")
        self.assertIn("+05:30", st["as_of"])

    def test_weekend_and_holiday_are_closed(self):
        sat = C.status_for("NSE_CM", _now(2026, 1, 3, 10, 0), HOL)
        self.assertEqual(sat["status"], "closed")
        self.assertEqual(sat["holiday"]["status"], "weekend")
        hol = C.status_for("NSE_CM", _now(2026, 1, 15, 10, 0), HOL)
        self.assertEqual(hol["status"], "closed")
        self.assertEqual(hol["holiday"]["status"], "holiday")
        self.assertFalse(hol["is_trading_day"])

    def test_out_of_coverage_year_is_unknown_not_a_holiday(self):
        st = C.status_for("NSE_CM", _now(2027, 1, 4, 10, 0), HOL)
        self.assertEqual(st["status"], "unknown")
        self.assertIsNone(st["holiday"]["is_holiday"])
        self.assertIn("does not cover 2027", st["holiday"]["reason"])

    def test_unknown_calendar_venue_is_unknown_on_weekday(self):
        st = C.status_for("BSE_CM", _now(2026, 1, 2, 10, 0), HOL)
        self.assertEqual(st["status"], "unknown")
        self.assertIsNone(st["holiday"]["is_holiday"])
        self.assertIn("No verified holiday calendar", st["holiday"]["reason"])
        # A known weekend still closes, because that is structural, not a holiday guess.
        self.assertEqual(C.status_for("BSE_CM", _now(2026, 1, 3, 10, 0), HOL)["status"], "closed")

    def test_fno_has_no_pre_open_but_same_regular_hours(self):
        st = C.status_for("NSE_FO", _now(2026, 1, 2, 9, 5), HOL)
        self.assertEqual(st["status"], "closed")
        self.assertEqual(st["reason"], "Before the first session")
        self.assertEqual(st["next_transition"]["status"], "open")
        self.assertEqual(st["next_transition"]["at_ist"], "2026-01-02 09:15 IST")

    def test_next_transition_skips_weekend_and_holiday(self):
        # Friday after close -> Monday pre-open (no weekend/holiday in between)
        st = C.status_for("NSE_CM", _now(2026, 1, 2, 16, 0), HOL)
        self.assertEqual(st["next_transition"]["at_ist"], "2026-01-05 09:00 IST")
        self.assertEqual(st["next_transition"]["status"], "pre-open")
        # Thursday after close -> Friday, but 15 Jan is a holiday, so -> 16 Jan.
        st = C.status_for("NSE_CM", _now(2026, 1, 14, 16, 0), HOL)
        self.assertEqual(st["next_transition"]["at_ist"], "2026-01-16 09:00 IST")

    def test_next_open_is_not_the_same_as_next_transition(self):
        pre = C.status_for("NSE_CM", _now(2026, 1, 2, 9, 5), HOL)
        self.assertEqual(pre["next_transition"]["status"], "open")
        self.assertEqual(pre["next_transition"]["at_ist"], "2026-01-02 09:15 IST")
        self.assertEqual(pre["next_open"]["at_ist"], "2026-01-02 09:15 IST")
        closed = C.status_for("NSE_CM", _now(2026, 1, 2, 16, 0), HOL)
        self.assertEqual(closed["next_transition"]["status"], "pre-open")
        self.assertEqual(closed["next_open"]["at_ist"], "2026-01-05 09:15 IST")

    def test_naive_datetime_is_rejected(self):
        with self.assertRaises(ValueError):
            C.status_for("NSE_CM", datetime(2026, 1, 2, 10, 0), HOL)


class HolidayFileTests(unittest.TestCase):
    def setUp(self):
        C.reset_cache()
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "holidays.json"

    def tearDown(self):
        C.reset_cache()
        self.dir.cleanup()

    def test_unreadable_file_is_unavailable_not_empty_verified(self):
        data = C.holiday_data(self.path)
        self.assertEqual(data["status"], "unavailable")
        self.assertEqual(data["days"], [])
        self.assertIsNone(C.holiday_on(date(2026, 1, 2), "NSE_CM", data)["is_holiday"])

    def test_fixture_file_carries_provenance_and_coverage(self):
        self.path.write_text(json.dumps({"days": ["2026-01-15", "bad-date"], "fetched": 1767225600}))
        data = C.holiday_data(self.path)
        self.assertEqual(data["days"], ["2026-01-15"])
        self.assertEqual(data["covered_years"], [2026])
        self.assertEqual(data["source"], C.HOLIDAY_SOURCE)
        self.assertIn("fetched_at", data)
        self.assertNotEqual(data["status"], "unavailable")
        self.assertTrue(C.holiday_on(date(2026, 1, 15), "NSE_CM", data)["is_holiday"])
        self.assertFalse(C.holiday_on(date(2026, 1, 16), "NSE_CM", data)["is_holiday"])

    def test_month_grid_marks_weekend_holiday_and_coverage(self):
        self.path.write_text(json.dumps({"days": ["2026-01-15"], "fetched": 1767225600}))
        data = C.holiday_data(self.path)
        grid = C.month_grid(2026, 1, _now(2026, 1, 2, 10, 0), data)
        by_day = {d["date"]: d for d in grid["days"]}
        self.assertTrue(by_day["2026-01-03"]["weekend"])
        self.assertFalse(by_day["2026-01-03"]["trading_day"])
        self.assertTrue(by_day["2026-01-15"]["holiday"])
        self.assertFalse(by_day["2026-01-15"]["trading_day"])
        self.assertTrue(by_day["2026-01-16"]["trading_day"])
        self.assertTrue(by_day["2026-01-02"]["is_today"])
        grid27 = C.month_grid(2027, 1, _now(2026, 1, 2, 10, 0), data)
        self.assertFalse(grid27["days"][0]["covered"])   # Friday 1 Jan 2027, outside cache
        self.assertIsNone(grid27["days"][0]["trading_day"])

    def test_payload_contract_and_expiries_are_not_fetched(self):
        self.path.write_text(json.dumps({"days": ["2026-01-15"], "fetched": 1767225600}))
        data = C.holiday_data(self.path)
        from unittest import mock
        with mock.patch.object(C, "holiday_data", return_value=data):
            p = C.payload(_now(2026, 1, 2, 10, 0), "2026-01")
        self.assertEqual(p["timezone"], "Asia/Kolkata")
        self.assertEqual(p["primary_venue"], "NSE_CM")
        self.assertEqual(p["today"]["status"], "open")
        self.assertEqual(len(p["venues"]), 3)
        self.assertEqual(p["month"]["label"], "January 2026")
        self.assertEqual(p["expiries"]["status"], "not_loaded")
        self.assertEqual(p["expiries"]["provider"], "upstox")
        self.assertIn("fetched_at", p["holidays"])
        self.assertIn("next_transition", p["today"])
        self.assertIn("2026-01-15", [h["date"] for h in p["holidays"]["upcoming"]])


if __name__ == "__main__":
    unittest.main()
