"""Shared quote contract + API envelope tests (fixture values only, no network)."""
import math
import time
import unittest
from datetime import datetime, timezone
from unittest import mock

import app as A
from sm import quote_contract as Q

NOW = 1_000_000.0


class QuoteContractTests(unittest.TestCase):
    def test_thresholds_are_per_source_and_session(self):
        self.assertEqual(Q.thresholds_for("upstox", "open"), {"fresh": 30, "delayed": 180})
        self.assertEqual(Q.thresholds_for("yahoo", "open"), {"fresh": 120, "delayed": 600})
        self.assertEqual(Q.thresholds_for("nse", "open"), {"fresh": 180, "delayed": 900})
        self.assertEqual(Q.thresholds_for("other", "closed"), {"fresh": 900, "delayed": 21600})
        self.assertEqual(Q.thresholds_for(None, "bogus"), {"fresh": 120, "delayed": 900})
        self.assertEqual(Q.thresholds_for("upstox", "pre-open"), {"fresh": 60, "delayed": 300})
        self.assertGreater(Q.CLOSED_MAX_AGE_SEC, 86400)

    def test_parse_ts_rejects_naive_and_date_only_strings(self):
        self.assertIsNone(Q.parse_ts(None))
        self.assertIsNone(Q.parse_ts(""))
        self.assertIsNone(Q.parse_ts("2026-12-14"))                  # date only
        self.assertIsNone(Q.parse_ts("2026-12-14T15:30:00"))         # naive, no timezone
        self.assertIsNone(Q.parse_ts(datetime(2026, 12, 14, 15, 30)))
        self.assertIsNone(Q.parse_ts(0))
        self.assertIsNone(Q.parse_ts(-5))
        self.assertIsNone(Q.parse_ts(True))
        self.assertIsNone(Q.parse_ts(float("nan")))
        self.assertEqual(Q.parse_ts(1797244200000), 1797244200.0)    # epoch ms
        self.assertEqual(Q.parse_ts(1797244200), 1797244200.0)
        self.assertEqual(Q.parse_ts("2026-12-14T15:30:00+05:30"), 1797242400.0)
        self.assertEqual(Q.parse_ts("2026-12-14T10:00:00Z"), 1797242400.0)

    def test_classify_unverified_when_no_time_exists(self):
        c = Q.classify(None, None, "open")
        self.assertEqual(c["status"], "unverified")
        self.assertIsNone(c["age_sec"])
        self.assertEqual(c["freshness_basis"], "none")
        self.assertIsNone(c["source_time"])

    def test_classify_fetch_time_only_uses_receipt_age_and_source_thresholds(self):
        fetch = NOW
        for age, want in ((0, "fresh"), (30, "fresh"), (31, "delayed"),
                          (180, "delayed"), (181, "stale")):
            c = Q.classify(None, fetch, "open", "last_trade", "upstox",
                           now=fetch + age)
            self.assertEqual(c["status"], want, age)
            self.assertEqual(c["age_sec"], age)
            self.assertEqual(c["freshness_basis"], "fetch_time_only")
            self.assertIsNone(c["source_time"])
        # Yahoo tolerates a slower update cadence.
        self.assertEqual(Q.classify(None, fetch, "open", "last_trade", "yahoo", now=fetch + 60)["status"], "fresh")
        self.assertEqual(Q.classify(None, fetch, "open", "last_trade", "yahoo", now=fetch + 121)["status"], "delayed")
        self.assertEqual(Q.classify(None, fetch, "open", "last_trade", "yahoo", now=fetch + 601)["status"], "stale")
        # Unknown sources use the session-wide defaults.
        self.assertEqual(Q.classify(None, fetch, "open", "last_trade", None, now=fetch + 60)["status"], "fresh")
        self.assertEqual(Q.classify(None, fetch, "open", "last_trade", None, now=fetch + 301)["status"], "stale")

    def test_window_override_is_opt_in_and_validated(self):
        # The global board passes a feed-specific window; normal quotes do not.
        c = Q.classify(None, NOW, "open", "last_trade", "yahoo", now=NOW + 700,
                       window={"fresh": 180, "delayed": 1200})
        self.assertEqual(c["status"], "delayed")
        self.assertEqual(c["age_sec"], 700)
        c2 = Q.classify(None, NOW, "open", "last_trade", "yahoo", now=NOW + 1300,
                        window={"fresh": 180, "delayed": 1200})
        self.assertEqual(c2["status"], "stale")
        # Invalid overrides are ignored, not silently applied.
        c3 = Q.classify(None, NOW, "open", "last_trade", "upstox", now=NOW + 40,
                        window={"fresh": 0, "delayed": 0})
        self.assertEqual(c3["status"], "delayed")        # normal upstox 30/180
        c4 = Q.classify(None, NOW, "open", "last_trade", "upstox", now=NOW + 200,
                        window={"fresh": 300, "delayed": 60})
        self.assertEqual(c4["status"], "stale")          # unordered override ignored

    def test_classify_source_time_takes_precedence_over_fetch_time(self):
        src, fetch = NOW - 500, NOW - 5
        c = Q.classify(src, fetch, "open", "last_trade", "yahoo", now=NOW)
        self.assertEqual(c["age_sec"], 500)
        self.assertEqual(c["status"], "delayed")        # yahoo delayed window is 600s
        self.assertEqual(c["freshness_basis"], "source_time")
        self.assertEqual(c["source_time"], src)
        # Naive source strings are ignored, not guessed at.
        c2 = Q.classify("2026-12-14 15:30:00", fetch, "open", "last_trade", "yahoo", now=NOW)
        self.assertEqual(c2["freshness_basis"], "fetch_time_only")
        self.assertIsNone(c2["source_time"])

    def test_classify_closed_session_is_closed_within_max_age_then_stale(self):
        for vk in ("official_close", "last_trade", "session_snapshot"):
            c = Q.classify(NOW - 3600, NOW, "closed", vk, "upstox", now=NOW)
            self.assertEqual(c["status"], "closed", vk)
            self.assertEqual(c["freshness_basis"], "source_time")
        c = Q.classify(NOW - 5 * 86400, NOW, "closed", "official_close", "upstox", now=NOW)
        self.assertEqual(c["status"], "stale")
        # Receipt-based closed values follow the same window.
        c2 = Q.classify(None, NOW, "closed", "official_close", "upstox", now=NOW + 3600)
        self.assertEqual(c2["status"], "closed")
        self.assertEqual(c2["freshness_basis"], "fetch_time_only")
        c3 = Q.classify(None, NOW, "closed", "official_close", "upstox", now=NOW + 5 * 86400)
        self.assertEqual(c3["status"], "stale")
        # An hour-old source print during an open session is stale, never closed.
        c4 = Q.classify(NOW - 3600, NOW, "open", "official_close", "upstox", now=NOW)
        self.assertEqual(c4["status"], "stale")

    def test_decimal_change_and_pct_change(self):
        self.assertEqual(Q.change(25931.50, 25921.80), 9.7)
        self.assertAlmostEqual(Q.pct_change(25931.50, 25921.80), 0.037420, places=5)
        self.assertEqual(Q.round_to(Q.pct_change(25931.50, 25921.80), 4), 0.0374)
        # A tiny negative move rounds to +0.0, never -0.0.
        tiny = Q.pct_change(84602.55, 84605.19)
        self.assertLess(tiny, 0)
        self.assertEqual(math.copysign(1.0, tiny), -1.0)        # raw value keeps its sign
        rounded = Q.round_to(tiny, 2)
        self.assertEqual(rounded, 0.0)
        self.assertEqual(math.copysign(1.0, rounded), 1.0)      # display rounding does not
        self.assertEqual(Q.change(100, 100), 0.0)
        self.assertEqual(math.copysign(1.0, Q.change(100, 100)), 1.0)
        self.assertEqual(Q.pct_change(100, 100), 0.0)
        self.assertIsNone(Q.change(None, 1))
        self.assertIsNone(Q.change("junk", 1))
        self.assertIsNone(Q.pct_change(1, 0))
        self.assertIsNone(Q.pct_change(1, None))
        self.assertIsNone(Q.pct_change(float("nan"), 1))
        self.assertEqual(Q.signed_bps(1.5), 150.0)
        self.assertIsNone(Q.signed_bps(None))

    def test_pct_display_never_shows_negative_zero(self):
        self.assertEqual(Q.pct_display(None), "—")
        self.assertEqual(Q.pct_display(0), "0.00%")
        self.assertEqual(Q.pct_display(-0.0), "0.00%")
        self.assertEqual(Q.pct_display(0.004), "+0.40 bp")
        self.assertEqual(Q.pct_display(-0.00312), "−0.31 bp")
        self.assertEqual(Q.pct_display(0.01), "+0.01%")
        self.assertEqual(Q.pct_display(-0.01), "−0.01%")
        self.assertEqual(Q.pct_display(0.5), "+0.50%")
        self.assertEqual(Q.pct_display(-1.234), "−1.23%")

    def test_make_quote_missing_or_invalid_price_is_not_coerced(self):
        q = Q.make_quote("X", None, 100.0, source="upstox", session="open",
                         fetch_time=NOW, now=NOW + 5)
        self.assertEqual(q["status"], "unavailable")
        self.assertIsNone(q["ltp"])
        self.assertIsNone(q["change"])
        self.assertIsNone(q["pct"])
        self.assertFalse(q["is_live"])
        self.assertEqual(q["pct_display"], "—")
        self.assertEqual(q["prev_close"], 100.0)
        self.assertEqual(q["quality"], [])
        bad = Q.make_quote("X", 0, 100.0, source="upstox", session="open",
                           fetch_time=NOW, now=NOW)
        self.assertEqual(bad["status"], "invalid")
        self.assertIsNone(bad["ltp"])
        self.assertIn("non_positive_price", bad["quality"])
        neg = Q.make_quote("X", -5, 100.0, source="upstox", session="open",
                           fetch_time=NOW, now=NOW)
        self.assertEqual(neg["status"], "invalid")

    def test_make_quote_missing_prev_keeps_price_without_inventing_change(self):
        q = Q.make_quote("X", 100.0, None, source="upstox", session="open",
                         fetch_time=NOW, now=NOW + 1)
        self.assertEqual(q["status"], "fresh")
        self.assertEqual(q["ltp"], 100.0)
        self.assertIsNone(q["prev_close"])
        self.assertIsNone(q["change"])
        self.assertIsNone(q["pct"])
        self.assertEqual(q["pct_display"], "—")
        self.assertIn("prev_close_missing", q["quality"])
        self.assertTrue(q["is_live"])

    def test_make_quote_no_source_time_is_fetch_time_only(self):
        q = Q.make_quote("NIFTY", 25931.50, 25921.80, source="upstox", session="open",
                         fetch_time=NOW - 5, now=NOW)
        self.assertEqual(q["status"], "fresh")
        self.assertIsNone(q["source_time"])
        self.assertIsNone(q["source_time_ist"])
        self.assertEqual(q["freshness_basis"], "fetch_time_only")
        self.assertEqual(q["source_time_quality"], "unavailable")
        self.assertEqual(q["age_sec"], 5)
        self.assertIsNotNone(q["fetch_time"])
        self.assertEqual(q["change"], 9.7)
        self.assertEqual(q["pct_display"], "+0.04%")
        self.assertEqual(q["pct_bps"], 3.742)
        self.assertTrue(q["is_live"])

    def test_make_quote_live_requires_fresh_open_last_trade(self):
        base = dict(source="upstox", fetch_time=NOW, now=NOW + 5)
        self.assertTrue(Q.make_quote("X", 100, 99, session="open",
                                     value_kind="last_trade", **base)["is_live"])
        self.assertFalse(Q.make_quote("X", 100, 99, session="pre-open",
                                      value_kind="last_trade", **base)["is_live"])
        self.assertFalse(Q.make_quote("X", 100, 99, session="closed",
                                      value_kind="official_close", **base)["is_live"])
        closed = Q.make_quote("X", 100, 99, session="closed",
                              value_kind="official_close", **base)
        self.assertEqual(closed["status"], "closed")
        self.assertFalse(Q.make_quote("X", 100, 99, session="open",
                                      value_kind="official_close", **base)["is_live"])
        stale = Q.make_quote("X", 100, 99, source="upstox", session="open",
                             fetch_time=NOW - 400, now=NOW)
        self.assertEqual(stale["status"], "stale")
        self.assertFalse(stale["is_live"])

    def test_make_quote_source_time_quality_and_age(self):
        q = Q.make_quote("X", 100, 99, source="yahoo", session="open",
                         source_time=NOW - 40, fetch_time=NOW - 2, now=NOW)
        self.assertEqual(q["freshness_basis"], "source_time")
        self.assertEqual(q["age_sec"], 40)
        self.assertEqual(q["source_time_quality"], "provider")
        self.assertEqual(q["status"], "fresh")

    def test_summarise_counts_and_oldest_age(self):
        items = [
            {"status": "fresh", "age_sec": 5, "source_time": "t"},
            {"status": "delayed", "age_sec": 100, "source_time": None},
            {"status": "stale", "age_sec": 900, "source_time": None},
            {"status": "unavailable", "age_sec": None, "source_time": None},
            {"status": "closed", "age_sec": 4000, "source_time": "t"},
            {"status": "unverified", "age_sec": None, "source_time": None},
        ]
        s = Q.summarise(items)
        self.assertEqual(s["total"], 6)
        self.assertEqual(s["counts"]["fresh"], 1)
        self.assertEqual(s["counts"]["stale"], 1)
        self.assertEqual(s["stale_or_unavailable"], 2)
        self.assertEqual(s["oldest_age_sec"], 4000)
        self.assertEqual(s["missing_source_time"], 4)
        self.assertFalse(s["all_current"])
        ok = Q.summarise([{"status": "fresh", "age_sec": 1, "source_time": "t"},
                          {"status": "closed", "age_sec": 900, "source_time": "t"}])
        self.assertTrue(ok["all_current"])
        self.assertEqual(ok["stale_or_unavailable"], 0)


class StockRowTests(unittest.TestCase):
    def tearDown(self):
        A.L.price = self._real_price

    def setUp(self):
        self._real_price = A.L.price
        self.now = time.time()

    def test_stock_row_carries_quote_envelope_and_display(self):
        A.L.price = lambda sym: {"ltp": 1500.0, "prev": 1490.0, "pct": 0.67,
                                 "source": "yahoo", "source_time": self.now,
                                 "fetch_time": self.now, "live": True}
        with mock.patch.object(A.M, "market_status", return_value="open"):
            row = A.stock_row("RELIANCE", {})
        self.assertEqual(row["sym"], "RELIANCE")
        self.assertEqual(row["ltp"], 1500.0)
        self.assertEqual(row["pct"], 0.67)
        self.assertEqual(row["pct_display"], "+0.67%")
        self.assertEqual(row["source"], "yahoo")
        self.assertEqual(row["freshness_basis"], "source_time")
        self.assertEqual(row["status"], "fresh")
        self.assertTrue(row["is_live"])
        self.assertIsNotNone(row["source_time"])
        self.assertIsNotNone(row["fetch_time"])
        self.assertLess(row["age_sec"], 60)
        self.assertEqual(row["value_kind"], "last_trade")

    def test_stock_row_without_price_is_unavailable_with_no_freshness_basis(self):
        A.L.price = lambda sym: {}
        with mock.patch.object(A.M, "market_status", return_value="open"):
            row = A.stock_row("NOSUCH", {})
        self.assertIsNone(row["ltp"])
        self.assertEqual(row["status"], "unavailable")
        self.assertEqual(row["freshness_basis"], "none")
        self.assertFalse(row["is_live"])
        self.assertEqual(row["pct_display"], "—")


class HorizonEnvelopeTests(unittest.TestCase):
    """ /api/horizon sector rows: official index values with per-row freshness. """

    def setUp(self):
        self.now = time.time()
        self.it_row = {"last": 40000.0, "pct": -3.0, "source": "yahoo",
                       "source_time": None, "fetch_time": self.now - 3600,
                       "live": True}

        def fake_index(name):
            if name == "NIFTY 50":
                return {"last": 25931.50, "pct": 0.5, "source": "upstox",
                        "source_time": None, "fetch_time": self.now - 5}
            if name == "NIFTY BANK":
                return {"last": 50000.0, "pct": 1.2, "source": "yahoo",
                        "source_time": self.now - 5, "fetch_time": self.now - 2,
                        "live": True}
            if name == "NIFTY IT":
                return dict(self.it_row)
            return {"last": 1000.0, "pct": 0.1, "source": "upstox",
                    "source_time": None, "fetch_time": self.now - 5}

        self.patches = [
            mock.patch.object(A.L, "index_value", side_effect=fake_index),
            mock.patch.object(A, "ranks_now",
                              return_value=({"Bank": 1, "IT": 2},
                                            {"Bank": 1.5, "IT": -0.00312})),
            mock.patch.object(A, "sec_members", return_value=[]),
            mock.patch.object(A, "themes", return_value=[]),
            mock.patch.object(A, "nifty_hist", return_value=None),
            mock.patch.object(A, "all_series", return_value={}),
            mock.patch.object(A.N, "sector", return_value=[]),
            mock.patch.object(A.M, "market_status", return_value="open"),
            mock.patch.dict(A.L.S, {"day": {"snaps": []}, "stocks": {}}, clear=False),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()

    def test_sector_rows_declare_official_basis_and_per_row_freshness(self):
        h = A.horizon("today")
        self.assertEqual(h["breadth_basis"], "official_sector_index")
        self.assertIs(h["official_sector_indices"], True)
        self.assertIsNotNone(Q.parse_ts(h["served_at"]))
        self.assertEqual(h["status"], "stale")           # the IT row is an hour old
        self.assertEqual(h["stale_sectors"], 1)
        rows = {s["name"]: s for s in h["sectors"]}
        bank = rows["Bank"]
        self.assertEqual(bank["v"], 1.5)
        self.assertEqual(bank["pct_display"], "+1.50%")
        self.assertEqual(bank["source"], "yahoo")
        self.assertEqual(bank["status"], "fresh")
        self.assertEqual(bank["freshness_basis"], "source_time")
        self.assertEqual(bank["value_kind"], "last_trade")
        self.assertIsNotNone(bank["source_time"])
        self.assertIsNotNone(bank["fetch_time"])
        self.assertLess(bank["age_sec"], 60)
        it = rows["IT"]
        self.assertEqual(it["pct_display"], "−0.31 bp")   # never "-0.00%"
        self.assertEqual(it["status"], "stale")
        self.assertEqual(it["freshness_basis"], "fetch_time_only")
        self.assertIsNone(it["source_time"])
        self.assertGreaterEqual(it["age_sec"], 3500)
        unranked = rows.get("PSU Bank")
        self.assertIsNone(unranked["v"])
        self.assertEqual(unranked["pct_display"], "—")
        self.assertEqual(unranked["status"], "fresh")
        self.assertEqual(h["nifty"]["pct_display"], "+0.50%")
        self.assertEqual(h["nifty"]["last"], 25931.50)
        for row in h["sectors"]:
            for key in ("name", "v", "pct_display", "source", "source_time",
                        "fetch_time", "age_sec", "status", "freshness_basis", "value_kind"):
                self.assertIn(key, row)

    def test_all_current_rows_report_fresh(self):
        self.it_row = {"last": 40000.0, "pct": -3.0, "source": "yahoo",
                       "source_time": Q.iso_utc(self.now - 5),
                       "fetch_time": Q.iso_utc(self.now - 2), "live": True}
        h = A.horizon("today")
        self.assertEqual(h["status"], "fresh")
        self.assertEqual(h["stale_sectors"], 0)
        rows = {s["name"]: s for s in h["sectors"]}
        self.assertEqual(rows["IT"]["status"], "fresh")
        self.assertEqual(rows["IT"]["freshness_basis"], "source_time")


class SectorViewEnvelopeTests(unittest.TestCase):
    """ /api/sector official index envelope + stock row envelopes. """

    def setUp(self):
        self.now = time.time()
        self.ix_row = {"last": 50000.0, "pct": 1.2, "w1": 2.0, "m1": 3.0, "m3": 4.0,
                       "pe": 15.0, "live": True, "source": "yahoo",
                       "source_time": Q.iso_utc(self.now - 5),
                       "fetch_time": Q.iso_utc(self.now - 2)}
        self.patches = [
            mock.patch.object(A, "sec_members", return_value=["HDFCBANK", "ICICIBANK"]),
            mock.patch.object(A.L, "focus", return_value=None),
            mock.patch.object(A.L, "index_value", side_effect=self._index),
            mock.patch.object(A, "ranks_now", return_value=({"Bank": 3}, {"Bank": 1.2})),
            mock.patch.object(A, "all_series", return_value={}),
            mock.patch.object(A, "nifty_hist", return_value=None),
            mock.patch.object(A.N, "sector", return_value=[]),
            mock.patch.object(A.M, "market_status", return_value="open"),
            mock.patch.dict(A.L.S, {"day": {"snaps": []}, "members": {},
                                    "stocks": {}}, clear=False),
        ]
        for p in self.patches:
            p.start()
        self.real_price = A.L.price
        A.L.price = self._price

    def tearDown(self):
        A.L.price = self.real_price
        for p in reversed(self.patches):
            p.stop()

    def _index(self, name):
        if name == "NIFTY 50":
            return {"last": 25931.50, "pct": 0.5, "w1": 0.1, "m1": 1.0, "m3": 2.0}
        return dict(self.ix_row)

    def _price(self, sym):
        if sym == "HDFCBANK":
            return {"ltp": 1700.0, "prev": 1690.0, "pct": 0.59, "live": True,
                    "source": "yahoo", "source_time": self.now,
                    "fetch_time": self.now}
        if sym == "ICICIBANK":
            return {"ltp": 1300.0, "prev": 1310.0, "pct": -0.76, "live": True,
                    "source": "upstox", "source_time": None,
                    "fetch_time": self.now}
        return {}

    def test_sector_view_declares_official_index_and_envelopes(self):
        d = A.sector_view("Bank", "today")
        self.assertNotIn("error", d)
        self.assertEqual(d["breadth_basis"], "official_sector_index")
        self.assertIs(d["official_sector_indices"], True)
        self.assertIsNotNone(Q.parse_ts(d["served_at"]))
        self.assertEqual(d["stale_stocks"], 0)
        ix = d["ix"]
        self.assertEqual(ix["last"], 50000.0)
        self.assertEqual(ix["pct"], 1.2)
        self.assertEqual(ix["pct_display"], "+1.20%")
        self.assertEqual(ix["source"], "yahoo")
        self.assertEqual(ix["status"], "fresh")
        self.assertEqual(ix["freshness_basis"], "source_time")
        self.assertIsNotNone(ix["source_time"])
        self.assertIsNotNone(ix["fetch_time"])
        self.assertLess(ix["age_sec"], 60)
        self.assertIsNotNone(ix["w1"])
        self.assertEqual(ix["pe"], 15.0)
        rows = {r["sym"]: r for g in d["groups"] for r in g["stocks"]}
        self.assertEqual(d["n"], 2)
        hdfc = rows["HDFCBANK"]
        self.assertEqual(hdfc["pct_display"], "+0.59%")
        self.assertEqual(hdfc["status"], "fresh")
        self.assertEqual(hdfc["freshness_basis"], "source_time")
        self.assertTrue(hdfc["is_live"])
        icici = rows["ICICIBANK"]
        self.assertEqual(icici["pct_display"], "−0.76%")
        self.assertEqual(icici["status"], "fresh")
        self.assertEqual(icici["freshness_basis"], "fetch_time_only")
        self.assertIsNone(icici["source_time"])
        self.assertTrue(icici["is_live"])
        for row in rows.values():
            for key in ("source", "source_time", "fetch_time", "age_sec", "status",
                        "freshness_basis", "value_kind", "pct_display", "is_live"):
                self.assertIn(key, row)
        # No 50-day history in this fixture: None must not crash or count as "below".
        self.assertIsNone(rows["HDFCBANK"]["above50"])
        for g in d["groups"]:
            self.assertEqual(g["above50"], 0)
            self.assertEqual(g["above50_known"], 0)
        self.assertEqual(d["inside"]["above50"], 0)
        self.assertEqual(d["inside"]["above50_known"], 0)
        self.assertEqual(d["inside"]["n"], 2)

    def test_stale_sector_index_is_labelled_stale_not_live(self):
        stale_at = self.now - 3600
        self.ix_row = {**self.ix_row, "source_time": Q.iso_utc(stale_at),
                       "fetch_time": Q.iso_utc(stale_at)}
        d = A.sector_view("Bank", "today")
        ix = d["ix"]
        self.assertEqual(ix["last"], 50000.0)        # value preserved
        self.assertEqual(ix["status"], "stale")      # but labelled
        self.assertGreaterEqual(ix["age_sec"], 3500)
        self.assertEqual(ix["freshness_basis"], "source_time")

    def test_unknown_sector_is_an_honest_error(self):
        self.assertEqual(A.sector_view("No Such Sector", "today"), {"error": "unknown sector"})


if __name__ == "__main__":
    unittest.main()
