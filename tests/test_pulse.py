"""The small live payload that powers the marketing site.

It must read exactly what the terminal reads: the same three indices, real
sector breadth, a trimmed sparkline path and a server-measured age. If it ever
drifts from the dashboard, the landing page and the terminal would disagree —
which is the one thing a data-honest site cannot do.
"""
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as A
from sm import feed as F


class PulseTests(unittest.TestCase):
    def setUp(self):
        self.saved = {"indices": F.STATE["indices"], "stocks": F.STATE["stocks"], "time": F.STATE["time"]}
        self.real_price = A.L.price
        self.real_index = A.L.index_value
        with F.LOCK:
            F.STATE["indices"] = {
                "NIFTY": {"ltp": 25921.8, "pct": 0.79, "delay": 0, "path": [[i, i * 0.1] for i in range(100)]},
                "BANKNIFTY": {"ltp": 64552.9, "pct": 1.07, "delay": 0, "path": [[0, 0.0], [1, 0.5]]},
                "SENSEX": {"ltp": 84605.19, "pct": 0.91, "delay": 0, "path": []},
                "FINNIFTY": {"ltp": 27100.0, "pct": 3.0, "path": []},
            }
            F.STATE["stocks"] = {
                "HDFCBANK": {"sym": "HDFCBANK", "sector": "BANK", "pct": 1.0},
                "ICICIBANK": {"sym": "ICICIBANK", "sector": "BANK", "pct": 2.0},
                "SBIN": {"sym": "SBIN", "sector": "BANK", "pct": -1.0},
                "TCS": {"sym": "TCS", "sector": "IT", "pct": -2.0},
                "INFY": {"sym": "INFY", "sector": "IT", "pct": -4.0},
            }
            F.STATE["time"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.real = F.pulse()

    def tearDown(self):
        with F.LOCK:
            F.STATE["indices"] = self.saved["indices"]
            F.STATE["stocks"] = self.saved["stocks"]
            F.STATE["time"] = self.saved["time"]
        A.L.price = self.real_price
        A.L.index_value = self.real_index

    def test_only_the_three_home_indices(self):
        self.assertEqual(set(self.real["indices"]), {"NIFTY", "BANKNIFTY", "SENSEX"})
        self.assertNotIn("FINNIFTY", self.real["indices"])

    def test_path_is_trimmed_but_keeps_the_recent_shape(self):
        self.assertEqual(len(self.real["indices"]["NIFTY"]["path"]), 60)
        self.assertEqual(self.real["indices"]["NIFTY"]["path"][-1][1], 9.9)
        self.assertEqual(self.real["indices"]["SENSEX"]["path"], [])

    def test_sector_breadth_is_computed_from_the_universe(self):
        secs = {s["name"]: s for s in self.real["sectors"]}
        self.assertEqual(secs["BANK"]["pct"], 0.67)   # (1 + 2 - 1) / 3
        self.assertEqual(secs["BANK"]["up"], 2)
        self.assertEqual(secs["BANK"]["down"], 1)
        self.assertEqual(secs["BANK"]["n"], 3)
        self.assertEqual(secs["IT"]["pct"], -3.0)
        # sorted by move, descending: BANK leads IT
        self.assertEqual([s["name"] for s in self.real["sectors"]], ["BANK", "IT"])
        # the landing drawer previews a sector from these, so they must be
        # today's real movers from the same STATE, trimmed to three each
        self.assertEqual(secs["BANK"]["gainers"],
                         [{"sym": "ICICIBANK", "pct": 2.0}, {"sym": "HDFCBANK", "pct": 1.0}])
        self.assertEqual(secs["BANK"]["losers"][0], {"sym": "SBIN", "pct": -1.0})
        self.assertLessEqual(len(secs["IT"]["gainers"]), 3)

    def test_brief_snapshot_fits_the_hot_poll_budget(self):
        """The terminal's 12s poll must stay under 250 KB uncompressed."""
        saved = {k: F.STATE[k] for k in ("stocks", "indices", "time", "errors")}
        try:
            with F.LOCK:
                F.STATE["indices"] = {"NIFTY": {"ltp": 25900.0, "pct": 0.5,
                                               "path": [[i, i * 0.1] for i in range(2400)]}}
                F.STATE["stocks"] = {
                    f"S{i}": {"sym": f"S{i}", "sector": "BANK", "ltp": 100.0 + i,
                              "pct": float((i % 9) - 4), "chg_pct": float((i % 7) - 3),
                              "value_cr": float(i), "side": "bull" if i % 2 else "bear",
                              "rank": i, "path": [[j, j * 0.1] for j in range(240)],
                              "mcap": 123456789, "above50": True, "vol_ratio": 1.23,
                              "near_high": False}
                    for i in range(2400)}
            brief = F.snapshot(paths=False, brief=True)
            size = len(json.dumps(brief, default=str).encode())
            self.assertLess(size, 250_000, f"brief payload {size} bytes exceeds the 250 KB budget")
            self.assertTrue(brief["brief"])
            self.assertTrue(all("path" not in s for s in brief["stocks"]))
            self.assertNotIn("path", brief["indices"]["NIFTY"])
            self.assertLessEqual(len(brief["bull"]), 30)
        finally:
            with F.LOCK:
                for k, v in saved.items():
                    F.STATE[k] = v

    def test_smart_snapshot_is_compact_and_sized(self):
        """Smart Money's routine refresh must fit 250 KB raw / 100 KB gzipped,
        carry tuple rows (no per-stock history), and keep reads only for the
        top-20 tiles. Chart detail stays lazy on /api/sm/chart."""
        import gzip
        saved = {k: F.STATE[k] for k in ("stocks", "indices", "time", "errors")}
        try:
            with F.LOCK:
                F.STATE["indices"] = {"NIFTY": {"ltp": 25900.0, "pct": 0.5, "from_open": 0.1,
                                                "delay": 0, "expiry": "2026-12-15",
                                                "bars": [[i, i, i, i] for i in range(240)],
                                                "read": {"struct": {"dir": "bull", "type": "BOS"}},
                                                "path": [[i, i * 0.1] for i in range(2400)]}}
                F.STATE["stocks"] = {
                    f"S{i}": {"sym": f"S{i}", "sector": "BANK" if i % 2 else "IT",
                              "ltp": 100.0 + i, "pct": float((i % 9) - 4),
                              "from_open": float((i % 7) - 3), "disp": float((i % 5) - 2),
                              "side": "bull" if i % 2 else "bear", "rank": i,
                              "trail": None, "liq": ["PDH"] if i % 11 == 0 else [],
                              "src": "upstox",
                              "bars": [[j, j, j, j, j] for j in range(240)],
                              "read": {"struct": {"dir": "bull", "type": "BOS", "time": "09:20"},
                                       "ob": {"dist_pct": -1.2}, "fvg": {"dist_pct": 0.4},
                                       "ev": [[10, "BOS up"], [20, "sweep"]]},
                              "path": [[j, j * 0.1] for j in range(240)]}
                    for i in range(2400)}
            snap = F.snapshot(paths=False, smart=True)
            raw = json.dumps(snap, separators=(",", ":")).encode()
            self.assertLess(len(raw), 250_000, f"smart payload {len(raw)} bytes exceeds budget")
            self.assertLess(len(gzip.compress(raw, 6)), 100_000)
            self.assertTrue(snap["smart"])
            self.assertEqual(snap["age_state"], "fresh")
            row = snap["stocks"][0]
            self.assertIsInstance(row, list)
            self.assertEqual(len(row), len(F.SMART_ROW_FIELDS))
            self.assertEqual(snap["sector_names"][row[1]], "IT")  # S0 -> IT branch above
            self.assertNotIn("paths", snap)
            self.assertTrue(snap["reads"])
            for slim in snap["reads"].values():
                self.assertNotIn("bars", slim)
            with_paths = F.snapshot(paths=True, smart=True)
            self.assertIn("NIFTY", with_paths["paths"])
            self.assertNotIn("S2399", with_paths["paths"])  # only top tiles carry history
            self.assertLessEqual(len(with_paths["paths"]["NIFTY"]), 801)  # downsampled by 3
        finally:
            with F.LOCK:
                for k, v in saved.items():
                    F.STATE[k] = v

    def test_snapshot_carries_freshness_labels(self):
        snap = F.snapshot(paths=False)
        self.assertIn(snap["age_state"], {"fresh", "delayed", "stale"})
        brief = F.snapshot(paths=False, brief=True)
        self.assertEqual(brief["age_state"], snap["age_state"])

    def test_stale_and_delayed_transitions(self):
        from datetime import timedelta
        saved = F.STATE["time"]
        try:
            with F.LOCK:
                F.STATE["time"] = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(timespec="seconds")
            self.assertEqual(F.snapshot(paths=False, smart=True)["age_state"], "delayed")
            with F.LOCK:
                F.STATE["time"] = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(timespec="seconds")
            snap = F.snapshot(paths=False, smart=True)
            self.assertEqual(snap["age_state"], "stale")
            self.assertGreater(snap["age"], 600)
        finally:
            with F.LOCK:
                F.STATE["time"] = saved

    def test_age_is_server_measured(self):
        self.assertIsInstance(self.real["age"], int)
        self.assertGreaterEqual(self.real["age"], 0)
        self.assertLess(self.real["age"], 60)

    def test_payload_stays_small(self):
        # the landing page polls this; it must never grow into a full snapshot.
        # The budget includes the per-sector top-3 preview rows.
        import json
        self.assertLess(len(json.dumps(self.real)), 12000)


class TickConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.saved = F.STATE["indices"]
        self.real_price = A.L.price
        self.real_index = A.L.index_value
        A.L.price = lambda sym: {}

    def tearDown(self):
        with F.LOCK:
            F.STATE["indices"] = self.saved
        A.L.price = self.real_price
        A.L.index_value = self.real_index

    def test_tick_uses_the_same_nifty_as_the_dashboard(self):
        with F.LOCK:
            F.STATE["indices"] = {"NIFTY": {"ltp": 25921.8, "pct": 0.79}}
        A.L.index_value = lambda name: {"pct": -99.0, "last": 1.0}  # the old, lagging path
        self.assertEqual(A.tick(["NIFTY"])["nifty"], {"v": 0.79, "last": 25921.8})

    def test_tick_falls_back_honestly_when_the_board_is_empty(self):
        with F.LOCK:
            F.STATE["indices"] = {}
        A.L.index_value = lambda name: {"pct": -0.16, "last": 25921.8}
        self.assertEqual(A.tick([])["nifty"], {"v": -0.16, "last": 25921.8})

    def test_tick_does_not_mutate_the_board(self):
        with F.LOCK:
            F.STATE["indices"] = {"NIFTY": {"ltp": 25921.8, "pct": 0.79}}
        A.tick([])
        with F.LOCK:
            self.assertEqual(F.STATE["indices"]["NIFTY"], {"ltp": 25921.8, "pct": 0.79})


if __name__ == "__main__":
    unittest.main()
