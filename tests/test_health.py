import time
import unittest
from unittest import mock

from sm import breakers as B
from sm import feed as F
from sm import global_market as GM
from sm import health as H
from sm import option_chain as OC
from sm import quote_contract as Q


class TestHealthHelpers(unittest.TestCase):
    def test_latency_classification(self):
        self.assertEqual(H._classify(120.0), "ok")
        self.assertEqual(H._classify(2999.0), "ok")
        self.assertEqual(H._classify(3000.0), "slow")
        self.assertEqual(H._classify(9000.0), "slow")

    def test_file_status_by_age(self):
        self.assertEqual(H._file_status(None, 100), "down")
        self.assertEqual(H._file_status(1, 100), "ok")
        self.assertEqual(H._file_status(100, 100), "ok")
        self.assertEqual(H._file_status(101, 100), "slow")
        self.assertEqual(H._file_status(200, 100), "slow")
        self.assertEqual(H._file_status(201, 100), "down")

    def test_human_age(self):
        self.assertEqual(H._human(None), "missing")
        self.assertEqual(H._human(30), "30s")
        self.assertEqual(H._human(120), "2m")
        self.assertEqual(H._human(7200), "2.0h")
        self.assertEqual(H._human(3 * 86400), "3.0d")

    def test_summary_verdicts(self):
        ok = [{"status": "ok", "critical": True}, {"status": "ok", "critical": False}]
        self.assertEqual(H._summarise(ok)["verdict"], "ALL SYSTEMS GO")

        slow = [{"status": "slow", "critical": False}, {"status": "ok", "critical": True}]
        self.assertEqual(H._summarise(slow)["verdict"], "DEGRADED")

        down = [{"status": "down", "critical": False}, {"status": "ok", "critical": True}]
        self.assertEqual(H._summarise(down)["verdict"], "DEGRADED")

        critical = [{"status": "down", "critical": True, "key": "yahoo"}]
        self.assertEqual(H._summarise(critical)["verdict"], "OUTAGE")

        partial = [{"status": "down", "critical": True, "key": "nse"},
                   {"status": "ok", "critical": True, "key": "yahoo"}]
        self.assertEqual(H._summarise(partial)["verdict"], "PARTIAL OUTAGE")


class TestHealthRunner(unittest.TestCase):
    def test_probe_success_and_failure_are_isolated(self):
        ok = H._run({"key": "a", "label": "A", "group": "G", "critical": True,
                     "affects": "", "note": "", "probe": lambda: "fine"})
        self.assertEqual(ok["status"], "ok")
        self.assertEqual(ok["detail"], "fine")

        def boom():
            raise RuntimeError("nope")
        bad = H._run({"key": "b", "label": "B", "group": "G", "critical": False,
                      "affects": "", "note": "", "probe": boom})
        self.assertEqual(bad["status"], "down")
        self.assertIn("nope", bad["detail"])

    def test_off_is_not_down(self):
        def off():
            raise H.Off("token valid · Data API inactive")
        row = H._run({"key": "d", "label": "D", "group": "Broker", "critical": False,
                      "affects": "", "note": "", "probe": off})
        self.assertEqual(row["status"], "off")

    def test_snapshot_with_stub_sources(self):
        real = H.SOURCES
        H.SOURCES = [
            {"key": "good", "label": "Good", "group": "Test", "critical": True,
             "affects": "everything", "note": "", "probe": lambda: "ok"},
            {"key": "bad", "label": "Bad", "group": "Test", "critical": True,
             "affects": "something", "note": "", "probe": lambda: (_ for _ in ()).throw(RuntimeError("dead"))},
        ]
        try:
            snap = H.snapshot(force=True)
        finally:
            H.SOURCES = real
        keys = {i["key"]: i for i in snap["items"]}
        self.assertEqual(keys["good"]["status"], "ok")
        self.assertEqual(keys["bad"]["status"], "down")
        self.assertEqual(snap["summary"]["verdict"], "PARTIAL OUTAGE")
        self.assertTrue(any(i["group"] == "Local caches" for i in snap["items"]))
        self.assertIn("note", snap)
        self.assertIn("data_freshness", snap)
        self.assertIsInstance(snap["providers"], list)
        self.assertIn("checks", snap["data_freshness"])


class TestHealthBackoffAndFreshness(unittest.TestCase):
    def test_backoff_counts_as_degraded_or_outage(self):
        degraded = [{"status": "backoff", "critical": False, "key": "dhan"},
                    {"status": "ok", "critical": True, "key": "yahoo"}]
        s = H._summarise(degraded)
        self.assertEqual(s["verdict"], "DEGRADED")
        self.assertEqual(s["backoff"], 1)
        self.assertEqual(s["critical_backoff"], [])

        partial = [{"status": "backoff", "critical": True, "key": "nse"},
                   {"status": "ok", "critical": True, "key": "yahoo"}]
        s2 = H._summarise(partial)
        self.assertEqual(s2["verdict"], "PARTIAL OUTAGE")
        self.assertEqual(s2["critical_backoff"], ["nse"])

        outage = [{"status": "backoff", "critical": True, "key": "yahoo"}]
        self.assertEqual(H._summarise(outage)["verdict"], "OUTAGE")

    def test_run_maps_breaker_open_to_backoff_without_latency(self):
        def probe():
            raise B.BreakerOpen("dhan", 42.0)
        row = H._run({"key": "dhan", "label": "Dhan", "group": "Broker",
                      "critical": False, "affects": "", "note": "", "probe": probe})
        self.assertEqual(row["status"], "backoff")
        self.assertIsNone(row["ms"])
        self.assertIn("dhan", row["detail"])

    def test_dhan_probe_reports_backoff_when_provider_backs_off(self):
        with mock.patch.object(H.DF, "status", return_value={
                "backoff": True, "retry_after_sec": 11.0, "connected": False, "error": "x"}):
            row = H._run({"key": "dhan", "label": "Dhan", "group": "Broker",
                          "critical": False, "affects": "", "note": "", "probe": H._dhan})
        self.assertEqual(row["status"], "backoff")
        self.assertIn("11s", row["detail"])

    def test_global_board_health_uses_weighted_inputs(self):
        now = time.time()

        def raw(sym, weight, age, session="open"):
            return {
                "sym": sym, "label": sym, "short": sym, "group": "Test", "typ": 0.8,
                "w": weight, "sig": 1, "dp": 2, "kind": "idx", "why": "test",
                "instrument_type": "index", "last": 100.0, "prev": 99.0,
                "source": "yahoo", "source_time_quality": "provider_live",
                "_src_epoch": now - age, "_fetch_epoch": now - age, "_session": session,
                "_value_kind": "official_close" if session == "closed" else "last_trade",
                "_invalid": False,
            }

        pulse = {"time": Q.iso_utc(now - 5), "age": 5, "age_state": "fresh",
                 "market": "closed", "indices": {}}
        saved_cache = dict(GM._cache)
        saved_meta = dict(H._probe_meta)
        try:
            with mock.patch.object(F, "pulse", return_value=pulse), \
                    mock.patch.dict(GM._cache, {
                        "at": now - 10,
                        "items": [raw("ES=F", 18, 700),
                                  raw("^DJI", 0, 14 * 3600, session="closed")],
                    }, clear=False):
                H._probe_meta.clear()
                f = H._freshness_section(now)
            checks = {c["key"]: c for c in f["checks"]}
            board = checks["global_board"]
            # The weightless overnight close is not a data-quality failure for
            # the score, and its 14h age must not be reported as the board age.
            self.assertEqual(board["status"], "delayed")
            self.assertEqual(board["age_sec"], 700)
            with mock.patch.object(F, "pulse", return_value=pulse), \
                    mock.patch.dict(GM._cache, {
                        "at": now - 10,
                        "items": [raw("ES=F", 18, 700), raw("USDINR=X", 10, 4000)],
                    }, clear=False):
                H._probe_meta.clear()
                f2 = H._freshness_section(now)
            board2 = {c["key"]: c for c in f2["checks"]}["global_board"]
            self.assertEqual(board2["status"], "stale")
            self.assertEqual(board2["age_sec"], 4000)
        finally:
            GM._cache.clear()
            GM._cache.update(saved_cache)
            H._probe_meta.clear()
            H._probe_meta.update(saved_meta)

    def test_freshness_section_is_separate_from_reachability(self):
        now = time.time()

        def idx(status, age):
            return {"status": status, "age_sec": age,
                    "source_time": None if age < 60 else Q.iso_utc(now - age),
                    "fetch_time": Q.iso_utc(now - age),
                    "freshness_basis": "fetch_time_only" if age < 60 else "source_time",
                    "source": "upstox", "value_kind": "last_trade"}
        pulse = {"time": Q.iso_utc(now - 5), "age": 5, "age_state": "fresh",
                 "market": "open",
                 "indices": {"NIFTY": idx("fresh", 5),
                             "BANKNIFTY": idx("stale", 4000),
                             "SENSEX": idx("fresh", 5)}}
        saved_cache = dict(GM._cache)
        saved_meta = dict(H._probe_meta)
        try:
            with mock.patch.object(F, "pulse", return_value=pulse), \
                    mock.patch.object(OC, "cached_snapshot", return_value=None), \
                    mock.patch.dict(GM._cache, {"at": 0.0, "items": None}, clear=False):
                H._probe_meta.clear()
                f = H._freshness_section(now)
        finally:
            GM._cache.clear()
            GM._cache.update(saved_cache)
            H._probe_meta.clear()
            H._probe_meta.update(saved_meta)
        checks = {c["key"]: c for c in f["checks"]}
        self.assertEqual(checks["terminal_tape"]["status"], "fresh")
        self.assertEqual(checks["index_nifty"]["status"], "fresh")
        self.assertEqual(checks["index_nifty"]["basis"], "fetch_time_only")
        self.assertEqual(checks["index_banknifty"]["status"], "stale")
        self.assertEqual(checks["global_board"]["status"], "unknown")
        self.assertEqual(checks["option_chain"]["status"], "unavailable")
        self.assertEqual(f["counts"]["stale"], 1)
        self.assertEqual(f["counts"]["unavailable"], 1)
        self.assertFalse(f["all_current"])
        self.assertIn("note", f)

    def test_freshness_uses_the_cached_chain_not_a_stale_probe_meta(self):
        now = time.time()
        pulse = {"time": Q.iso_utc(now - 5), "age": 5, "age_state": "fresh",
                 "market": "open", "indices": {}}
        meta = {"snapshot_time": Q.iso_utc(now - 20), "snapshot_status": "fresh",
                "snapshot_age_sec": 20, "source": "upstox", "expiry": "15-12-2026"}
        saved_cache = dict(GM._cache)
        saved_meta = dict(H._probe_meta)
        try:
            with mock.patch.object(F, "pulse", return_value=pulse), \
                    mock.patch.object(OC, "cached_snapshot", return_value=meta), \
                    mock.patch.dict(GM._cache, {"at": 0.0, "items": None}, clear=False):
                H._probe_meta["optionchain"] = {
                    "snapshot_status": "stale", "snapshot_age_sec": 5000,
                    "source": "upstox", "expiry": "15-12-2026",
                }
                f = H._freshness_section(now)
        finally:
            GM._cache.clear()
            GM._cache.update(saved_cache)
            H._probe_meta.clear()
            H._probe_meta.update(saved_meta)
        checks = {c["key"]: c for c in f["checks"]}
        self.assertEqual(checks["option_chain"]["status"], "fresh")
        self.assertEqual(checks["option_chain"]["age_sec"], 20)


if __name__ == "__main__":
    unittest.main()
