import time
import unittest
from datetime import datetime, timezone

from sm import global_market as GM
from sm import quote_contract as Q


def _ts(y, m, d, h=0):
    return int(datetime(y, m, d, h, tzinfo=timezone.utc).timestamp())


def make(chg_map=None, last_map=None):
    """Build board items with injected moves, so the scoring maths is tested offline."""
    chg_map = chg_map or {}
    last_map = last_map or {}
    items = []
    for sym, label, short, group, typ, w, sig, dp, kind, why in GM.INSTRUMENTS:
        last = last_map.get(sym, 100.0)
        pct = chg_map.get(sym, 0.0)
        items.append({
            "sym": sym, "label": label, "short": short, "group": group,
            "typ": typ, "w": w, "sig": sig, "dp": dp, "kind": kind, "why": why,
            "last": last, "prev": last, "chg": 0.0, "chg_pct": pct, "ts": 0,
        })
    return items


class TestPrevSession(unittest.TestCase):
    """The 11 Dec bug: futures' forming daily bar is missing, so the naive read
    reported the previous session's fall as today's move."""

    def test_futures_without_todays_bar_uses_live_vs_yesterday(self):
        bars = [(_ts(2026, 12, 7), 7231.25),
                (_ts(2026, 12, 8), 7261.50),
                (_ts(2026, 12, 9), 7264.25),
                (_ts(2026, 12, 10), 7053.00)]          # today's (11 Dec) bar absent
        last, prev, ts = GM._prev_session(bars, 7028.50, _ts(2026, 12, 11, 10))
        self.assertEqual(prev, 7053.00)                 # 10 Dec close, not 9 Dec
        self.assertEqual(last, 7028.50)
        self.assertAlmostEqual((last / prev - 1) * 100, -0.35, places=2)
        self.assertEqual(ts, _ts(2026, 12, 11, 10))

    def test_cash_index_with_todays_close_uses_prior_bar(self):
        bars = [(_ts(2026, 12, 9), 25921.20),
                (_ts(2026, 12, 10), 25963.35),
                (_ts(2026, 12, 11), 25719.45)]          # today's settled close
        last, prev, ts, basis = GM._prev_session_detail(
            bars, 25719.45, _ts(2026, 12, 11, 21))
        self.assertEqual(last, 25719.45)
        self.assertEqual(prev, 25963.35)
        # The bar timestamp is the session start; the live quote confirms the
        # price and gives the honest freshness instant.
        self.assertEqual(ts, _ts(2026, 12, 11, 21))
        self.assertEqual(basis, "live_bar_confirmed")

    def test_forming_bar_present_uses_bar_over_live(self):
        bars = [(_ts(2026, 12, 9), 100.0),
                (_ts(2026, 12, 10), 101.0),
                (_ts(2026, 12, 11), 102.0)]             # today's partial bar present
        last, prev, _, basis = GM._prev_session_detail(
            bars, 102.0, _ts(2026, 12, 11, 10))
        self.assertEqual(last, 102.0)
        self.assertEqual(prev, 101.0)
        self.assertEqual(basis, "live_bar_confirmed")

    def test_disagreeing_live_quote_keeps_conservative_bar_timestamp(self):
        bars = [(_ts(2026, 12, 9), 100.0),
                (_ts(2026, 12, 10), 101.0),
                (_ts(2026, 12, 11), 102.0)]             # bar close 102
        last, prev, ts, basis = GM._prev_session_detail(
            bars, 103.5, _ts(2026, 12, 11, 10))         # live says 103.5
        self.assertEqual((last, prev), (102.0, 101.0))  # bar pair kept, not mixed
        self.assertEqual(ts, _ts(2026, 12, 11))         # session-start timestamp
        self.assertEqual(basis, "daily_bar")

    def test_missing_live_falls_back_to_bars(self):
        bars = [(_ts(2026, 12, 9), 100.0), (_ts(2026, 12, 10), 101.0)]
        last, prev, ts, basis = GM._prev_session_detail(bars, None, None)
        self.assertEqual((last, prev), (101.0, 100.0))
        self.assertEqual(basis, "daily_bar")
        self.assertEqual(ts, _ts(2026, 12, 10))


class TestSessionInference(unittest.TestCase):
    """Yahoo's chart meta often has marketState=None; the trading period still
    distinguishes an open session from a completed close."""

    def test_market_state_is_preferred(self):
        self.assertEqual(GM._session_from_meta({"marketState": "REGULAR"}, now=100), "open")
        self.assertEqual(GM._session_from_meta({"marketState": "PRE"}, now=100), "pre-open")
        self.assertEqual(GM._session_from_meta({"marketState": "POST"}, now=100), "closed")

    def test_period_before_start_is_closed_and_inside_is_open(self):
        meta = {"currentTradingPeriod": {"regular": {"start": 1000, "end": 2000}}}
        self.assertEqual(GM._session_from_meta(meta, now=500), "closed")
        self.assertEqual(GM._session_from_meta(meta, now=1500), "open")
        # After the close, a print from that session is today's official close.
        self.assertEqual(GM._session_from_meta(
            {**meta, "regularMarketTime": 1900}, now=2500), "closed")

    def test_after_close_print_before_the_period_is_not_dressed_up_as_a_close(self):
        meta = {"currentTradingPeriod": {"regular": {"start": 1000, "end": 2000}},
                "regularMarketTime": 900}
        self.assertEqual(GM._session_from_meta(meta, now=2500), "unknown")

    def test_inside_period_with_only_previous_session_print_is_closed(self):
        # Yahoo sometimes exposes a period that spans a weekend/holiday with
        # no live print yet; the last print predates the period start.
        meta = {"currentTradingPeriod": {"regular": {"start": 1000, "end": 2000}},
                "regularMarketTime": 900}
        self.assertEqual(GM._session_from_meta(meta, now=1500), "closed")
        self.assertEqual(GM._session_from_meta(
            {**meta, "regularMarketTime": 1200}, now=1500), "open")

    def test_missing_or_bad_period_is_unknown(self):
        self.assertEqual(GM._session_from_meta({}, now=100), "unknown")
        self.assertEqual(GM._session_from_meta(
            {"currentTradingPeriod": {"regular": {"start": "x", "end": 2}}},
            now=100), "unknown")
        self.assertEqual(GM._session_from_meta(
            {"currentTradingPeriod": {"regular": {"start": 0, "end": 0}}},
            now=100), "unknown")


class TestGlobalImpact(unittest.TestCase):
    def test_flat_board_is_neutral(self):
        out = GM.impact(make())
        self.assertEqual(out["score"], 0.0)
        self.assertEqual(out["label"], "NEUTRAL")
        self.assertTrue(all(d["contribution"] == 0 for d in out["drivers"]))
        self.assertEqual(out["headwinds"], [])
        self.assertEqual(out["tailwinds"], [])

    def test_equities_up_is_positive(self):
        out = GM.impact(make({"ES=F": 1.0, "NQ=F": 1.2, "^GSPC": 0.8, "^N225": 1.0}))
        self.assertGreater(out["score"], 0)
        self.assertEqual(out["label"] if out["score"] >= 15 else "RISK-ON", "RISK-ON")
        # Displayed driver contributions add up to the reported score.
        self.assertAlmostEqual(
            sum(d["score_contribution"] for d in out["drivers"]),
            out["score"], delta=0.1)

    def test_equities_down_is_negative(self):
        out = GM.impact(make({"ES=F": -1.0, "NQ=F": -1.5, "^GSPC": -0.9}))
        self.assertLess(out["score"], 0)

    def test_crude_up_hurts_india(self):
        out = GM.impact(make({"BZ=F": 3.0}))
        self.assertLess(out["score"], 0)
        crude = next(d for d in out["drivers"] if d["sym"] == "BZ=F")
        self.assertEqual(crude["effect"], "hurts")

    def test_rupee_weakness_hurts_and_yields_hurt(self):
        out = GM.impact(make({"USDINR=X": 0.5, "^TNX": 3.0, "DX-Y.NYB": 0.5}))
        self.assertLess(out["score"], 0)
        for sym in ("USDINR=X", "^TNX", "DX-Y.NYB"):
            d = next(x for x in out["drivers"] if x["sym"] == sym)
            self.assertEqual(d["effect"], "hurts", sym)

    def test_vix_spike_dominates_against_india(self):
        out = GM.impact(make({"^VIX": 20.0}))
        self.assertLess(out["score"], 0)
        vix = next(d for d in out["drivers"] if d["sym"] == "^VIX")
        self.assertLessEqual(vix["z"], 2.0)          # clipped, never unbounded

    def test_score_is_bounded(self):
        huge = {row[0]: 500.0 for row in GM.INSTRUMENTS}
        out = GM.impact(make(huge))
        self.assertLessEqual(abs(out["score"]), 100.0)
        weight = {row[0]: row[5] for row in GM.INSTRUMENTS}
        for d in out["drivers"]:
            self.assertLessEqual(abs(d["contribution"]), 2 * weight[d["sym"]] + 1e-9, d["sym"])

    def test_uniform_max_tailwind_scores_100(self):
        # every weighted driver maxed in the direction that helps India
        chg = {}
        for row in GM.INSTRUMENTS:
            sym, w, sig = row[0], row[5], row[6]
            if w:
                chg[sym] = 500.0 * sig
        out = GM.impact(make(chg))
        self.assertAlmostEqual(out["score"], 100.0, places=6)
        self.assertEqual(out["label"], "STRONG RISK-ON")

    def test_weights_and_signs_are_declared(self):
        for row in GM.INSTRUMENTS:
            sym, label, short, group, typ, w, sig, dp, kind, why = row
            self.assertIn(sig, (1, -1), sym)
            self.assertGreaterEqual(w, 0, sym)
            self.assertEqual(sym[0] != " ", True)
            self.assertTrue(why, sym)

    def test_impact_ignores_display_only_instruments(self):
        out = GM.impact(make({"^DJI": 5.0, "CL=F": 5.0, "GC=F": 5.0}))
        # DJI and WTI carry no weight; gold does, and gold up hurts India.
        self.assertLess(out["score"], 0)
        self.assertNotIn("^DJI", [d["sym"] for d in out["drivers"]])


TOTAL_WEIGHT = sum(row[5] for row in GM.INSTRUMENTS)


class TestImpactCoverage(unittest.TestCase):
    def _statuses(self, items, statuses):
        for it in items:
            it["status"] = statuses.get(it["sym"], "fresh")
        return items

    def test_stale_driver_is_excluded_and_weights_renormalised(self):
        items = self._statuses(make({"BZ=F": 3.0}), {"BZ=F": "stale"})
        out = GM.impact(items)
        self.assertTrue(out["available"])
        self.assertEqual(out["score"], 0.0)      # every remaining driver is flat
        self.assertEqual(out["label"], "NEUTRAL")
        self.assertNotIn("BZ=F", [d["sym"] for d in out["drivers"]])
        ex = next(e for e in out["excluded"] if e["sym"] == "BZ=F")
        self.assertEqual(ex["status"], "stale")
        self.assertEqual(ex["reason"], "stale input excluded")
        self.assertEqual(ex["weight"], 14)
        self.assertAlmostEqual(out["coverage_pct"],
                               round((TOTAL_WEIGHT - 14) / TOTAL_WEIGHT * 100, 1))
        self.assertIn("Coverage:", out["note"])
        self.assertIn("1 input(s) excluded", out["note"])
        self.assertNotIn("Partial coverage", out["note"])

    def test_full_coverage_note_never_calls_itself_partial(self):
        items = self._statuses(make(), {})
        out = GM.impact(items)
        self.assertTrue(out["available"])
        self.assertEqual(out["coverage_pct"], 100.0)
        self.assertIn("Coverage: 100.0%", out["note"])
        self.assertNotIn("Partial coverage", out["note"])
        self.assertNotIn("input(s) excluded", out["note"])

    def test_unavailable_and_invalid_inputs_are_excluded(self):
        items = make()
        for it in items:
            if it["sym"] == "ES=F":
                it.update(status="unavailable", last=None)
            elif it["sym"] == "^TNX":
                it.update(status="fresh", chg_pct=None)    # usable status, corrupt move
            else:
                it["status"] = "fresh"
        out = GM.impact(items)
        self.assertTrue(out["available"])
        excluded = {e["sym"]: e for e in out["excluded"]}
        self.assertIn("ES=F", excluded)
        self.assertIn("^TNX", excluded)
        self.assertEqual(excluded["ES=F"]["reason"], "unavailable input excluded")
        self.assertEqual(excluded["^TNX"]["reason"], "missing or invalid change")
        self.assertNotIn("ES=F", [d["sym"] for d in out["drivers"]])

    def test_below_sixty_percent_coverage_withholds_the_score(self):
        items = self._statuses(make({"ES=F": 1.0, "NQ=F": -1.0, "BZ=F": 3.0, "^VIX": 20.0}),
                               {"ES=F": "stale", "NQ=F": "stale",
                                "BZ=F": "stale", "^VIX": "stale"})
        out = GM.impact(items)
        self.assertFalse(out["available"])
        self.assertIsNone(out["score"])
        self.assertEqual(out["label"], "UNAVAILABLE")
        self.assertIn("withheld", out["meaning"])
        self.assertLess(out["coverage_pct"], 60.0)
        self.assertEqual(out["min_coverage_pct"], 60)
        self.assertEqual(len(out["excluded"]), 4)

    def test_sixty_percent_coverage_is_still_scored(self):
        items = self._statuses(make({"ES=F": 1.0, "BZ=F": 3.0, "^VIX": 20.0, "^N225": 1.0}),
                               {"ES=F": "stale", "BZ=F": "stale",
                                "^VIX": "stale", "^N225": "stale"})
        out = GM.impact(items)
        self.assertTrue(out["available"])
        self.assertGreaterEqual(out["coverage_pct"], 60.0)
        self.assertEqual(out["score"], 0.0)
        self.assertEqual(len(out["excluded"]), 4)

    def test_closed_official_close_remains_usable(self):
        items = self._statuses(make({"ES=F": 1.0}), {"ES=F": "closed"})
        out = GM.impact(items)
        self.assertTrue(out["available"])
        self.assertNotIn("ES=F", [e["sym"] for e in out["excluded"]])
        es = next(d for d in out["drivers"] if d["sym"] == "ES=F")
        self.assertEqual(es["status"], "closed")
        self.assertGreater(es["contribution"], 0)


class TestBoardFreshness(unittest.TestCase):
    def _raw(self, sym="ES=F", *, last=7000.0, prev=6990.0, src_age=5, fetch_age=2,
             session="open", invalid=False, error=None, weight=18):
        now = time.time()
        return {
            "sym": sym, "label": sym, "short": sym, "group": "Test", "typ": 0.8,
            "w": weight, "sig": 1, "dp": 2, "kind": "idx", "why": "test",
            "instrument_type": "index",
            "last": last, "prev": prev, "source": "yahoo",
            "source_time_quality": "provider_live",
            "_src_epoch": None if src_age is None else now - src_age,
            "_fetch_epoch": now - fetch_age, "_session": session,
            "_value_kind": "official_close" if session == "closed" else "last_trade",
            "_invalid": invalid, "error": error,
        }

    def test_annotate_recomputes_age_and_never_claims_fresh_after_aging_out(self):
        now = time.time()
        raw = self._raw(src_age=14 * 3600)
        out = GM._annotate([raw], now)[0]
        self.assertEqual(out["status"], "stale")       # source time wins over fetch
        self.assertGreaterEqual(out["age_sec"], 14 * 3600 - 5)
        self.assertEqual(out["freshness_basis"], "source_time")
        self.assertIsNotNone(out["source_time"])
        self.assertEqual(out["last"], 7000.0)          # raw value kept, labelled
        self.assertEqual(out["chg"], 10.0)
        self.assertFalse(out["is_live"])
        self.assertFalse(any(k.startswith("_") for k in out))

    def test_global_window_marks_ten_minute_quote_delayed_not_stale(self):
        now = time.time()
        out = GM._annotate([self._raw(src_age=700)], now)[0]
        self.assertEqual(out["status"], "delayed")      # within the 20-min board window
        self.assertEqual(out["freshness_basis"], "source_time")
        old = GM._annotate([self._raw(src_age=GM.GLOBAL_DELAYED_SEC + 60)], now)[0]
        self.assertEqual(old["status"], "stale")

    def test_annotate_without_source_time_is_fetch_time_only(self):
        now = time.time()
        raw = self._raw(src_age=None, fetch_age=2)
        out = GM._annotate([raw], now)[0]
        self.assertIsNone(out["source_time"])
        self.assertEqual(out["freshness_basis"], "fetch_time_only")
        self.assertEqual(out["status"], "fresh")
        self.assertLess(out["age_sec"], 60)

    def test_invalid_provider_row_is_unavailable_not_zero(self):
        now = time.time()
        raw = self._raw(invalid=True, error="HTTP 503", last=None)
        out = GM._annotate([raw], now)[0]
        self.assertEqual(out["status"], "unavailable")
        self.assertIsNone(out["ltp"])
        self.assertEqual(out["error"], "HTTP 503")
        self.assertIn("provider_error", out["quality"])

    def test_board_payload_marks_stale_material_inputs(self):
        now = time.time()
        good = self._raw("ES=F", src_age=5, weight=18)
        bad = self._raw("BZ=F", invalid=True, error="HTTP 503", last=None, weight=14)
        payload = GM._board_payload([good, bad], fetched_at=now - 5, now=now, cached=True)
        self.assertTrue(payload["cached"])
        self.assertEqual(payload["as_of"], now - 5)
        self.assertEqual(payload["served_at"], now)
        self.assertTrue(payload["stale"])
        self.assertTrue(payload["freshness"]["material_stale"])
        self.assertIn("timestamp_policy", payload)
        by_sym = {i["sym"]: i for i in payload["items"]}
        self.assertEqual(by_sym["ES=F"]["status"], "fresh")
        self.assertEqual(by_sym["BZ=F"]["status"], "unavailable")
        for it in payload["items"]:
            for key in ("source_time", "fetch_time", "age_sec", "status",
                        "freshness_basis", "value_kind", "is_live"):
                self.assertIn(key, it)

    def test_board_payload_all_fresh_and_current(self):
        now = time.time()
        payload = GM._board_payload([self._raw("ES=F", src_age=5),
                                     self._raw("NQ=F", src_age=10, weight=12)],
                                    fetched_at=now - 2, now=now, cached=False)
        self.assertFalse(payload["stale"])
        self.assertFalse(payload["freshness"]["material_stale"])
        self.assertTrue(payload["freshness"]["material"]["all_current"])
        self.assertFalse(payload["cached"])

    def test_closed_official_close_does_not_mark_the_board_stale(self):
        now = time.time()
        payload = GM._board_payload([self._raw("ES=F", src_age=3600, session="closed")],
                                    fetched_at=now - 3600, now=now, cached=True)
        self.assertEqual(payload["items"][0]["status"], "closed")
        self.assertEqual(payload["items"][0]["value_kind"], "official_close")
        self.assertFalse(payload["items"][0]["is_live"])
        self.assertFalse(payload["stale"])


if __name__ == "__main__":
    unittest.main()
