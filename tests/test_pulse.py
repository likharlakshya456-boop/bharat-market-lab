"""The small live payload that powers the marketing site.

It must read exactly what the terminal reads: the same three indices, real
sector breadth, a trimmed sparkline path and a server-measured age. If it ever
drifts from the dashboard, the landing page and the terminal would disagree —
which is the one thing a data-honest site cannot do.
"""
import json
import math
import sys
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as A
from sm import feed as F
from sm import quote_contract as Q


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


from contextlib import contextmanager


@contextmanager
def _market(status="open"):
    """Patch both market modules: sm.feed and app import separate copies."""
    with mock.patch.object(F.M, "market_status", return_value=status), \
            mock.patch.object(A.M, "market_status", return_value=status):
        yield


SENSEX_LTP = 84602.55
SENSEX_PREV = 84605.19
NIFTY_LTP = 25931.50
NIFTY_PREV = 25921.80
BANKNIFTY_LTP = 64391.65
BANKNIFTY_PREV = 64552.90


def _assert_no_negative_zero(t, node, path="$"):
    """Walk a payload and fail on -0.0 floats or '-0.00%' strings."""
    if isinstance(node, float):
        t.assertFalse(node == 0.0 and math.copysign(1.0, node) < 0, path)
    elif isinstance(node, str):
        t.assertNotIn("-0.00%", node, path)
        t.assertNotIn("−0.00%", node, path)
    elif isinstance(node, dict):
        for k, v in node.items():
            _assert_no_negative_zero(t, v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _assert_no_negative_zero(t, v, f"{path}[{i}]")


def _idx_row(ltp, prev, fetch_epoch, *, source="upstox", source_time=None):
    pct = Q.pct_change(ltp, prev)
    return {"ltp": Q.round_to(ltp, 2), "prev": prev,
            "change": Q.round_to(Q.change(ltp, prev), 4),
            "pct": Q.round_to(pct, 6), "pct_bps": Q.round_to(Q.signed_bps(pct), 3),
            "source": source, "source_time": source_time,
            "fetch_time": Q.iso_utc(fetch_epoch), "path": []}


class PulseEnvelopeTests(unittest.TestCase):
    """Test-fixture values only. Each index and sector must carry honest provenance."""

    def setUp(self):
        self.saved = {"indices": F.STATE["indices"], "stocks": F.STATE["stocks"],
                      "time": F.STATE["time"]}
        self.now = time.time()
        with F.LOCK:
            F.STATE["indices"] = {
                "NIFTY": _idx_row(NIFTY_LTP, NIFTY_PREV, self.now - 5),
                "BANKNIFTY": _idx_row(BANKNIFTY_LTP, BANKNIFTY_PREV, self.now - 3600),
                "SENSEX": _idx_row(SENSEX_LTP, SENSEX_PREV, self.now - 5),
                "FINNIFTY": {"ltp": 27100.0, "pct": 3.0, "path": []},
            }
            F.STATE["stocks"] = {
                "B1": {"sym": "B1", "sector": "BANK", "pct": 1.0},
                "B2": {"sym": "B2", "sector": "BANK", "pct": 2.0},
                "B3": {"sym": "B3", "sector": "BANK", "pct": None},
                "B4": {"sym": "B4", "sector": "BANK"},
                "U1": {"sym": "U1", "sector": "REALTY", "pct": None, "ltp": None},
                "F1": {"sym": "F1", "sector": "FLAT", "pct": -0.001},
            }
            F.STATE["time"] = Q.iso_utc(self.now - 5)

    def tearDown(self):
        with F.LOCK:
            for k, v in self.saved.items():
                F.STATE[k] = v

    def _pulse(self, session="open"):
        with mock.patch.object(F.M, "market_status", return_value=session):
            return F.pulse()

    def test_index_envelopes_declare_source_age_and_freshness_basis(self):
        p = self._pulse("open")
        self.assertEqual(set(p["indices"]), {"NIFTY", "BANKNIFTY", "SENSEX"})
        self.assertEqual(p["breadth_basis"], "constituent_average")
        self.assertIs(p["official_sector_indices"], False)

        n = p["indices"]["NIFTY"]
        self.assertEqual(n["ltp"], NIFTY_LTP)
        self.assertEqual(n["prev_close"], NIFTY_PREV)
        self.assertEqual(n["change"], 9.7)
        self.assertEqual(n["pct_display"], "+0.04%")
        self.assertEqual(n["source"], "upstox")
        self.assertIsNone(n["source_time"])              # no trustworthy provider instant
        self.assertEqual(n["freshness_basis"], "fetch_time_only")
        self.assertIsNotNone(n["fetch_time"])
        self.assertEqual(n["status"], "fresh")
        self.assertTrue(n["is_live"])
        self.assertLess(n["age_sec"], 60)

        b = p["indices"]["BANKNIFTY"]
        self.assertEqual(b["status"], "stale")           # receipt an hour old while open
        self.assertFalse(b["is_live"])
        self.assertGreaterEqual(b["age_sec"], 3500)
        self.assertEqual(b["ltp"], BANKNIFTY_LTP)       # raw value kept, honestly labelled
        self.assertEqual(b["pct_display"], "−0.25%")

    def test_tiny_sensex_move_is_never_negative_zero(self):
        p = self._pulse("open")
        s = p["indices"]["SENSEX"]
        self.assertEqual(s["ltp"], SENSEX_LTP)
        self.assertGreater(s["pct"], -0.01)
        self.assertLess(s["pct"], 0)             # raw value keeps its real tiny negative sign
        self.assertEqual(s["pct_display"], "−0.31 bp")
        _assert_no_negative_zero(self, p)        # but no -0.0 float or -0.00% label

    def test_closed_session_labels_last_print_closed_not_live(self):
        with F.LOCK:
            F.STATE["time"] = Q.iso_utc(self.now - 3600)
            for k, (ltp, prev) in {"NIFTY": (NIFTY_LTP, NIFTY_PREV),
                                   "BANKNIFTY": (BANKNIFTY_LTP, BANKNIFTY_PREV),
                                   "SENSEX": (SENSEX_LTP, SENSEX_PREV)}.items():
                F.STATE["indices"][k] = _idx_row(ltp, prev, self.now - 3600)
        p = self._pulse("closed")
        for k in ("NIFTY", "BANKNIFTY", "SENSEX"):
            row = p["indices"][k]
            self.assertEqual(row["status"], "closed", k)
            self.assertFalse(row["is_live"], k)
        self.assertEqual(p["market"], "closed")

    def test_sector_breadth_uses_priced_constituents_only(self):
        p = self._pulse("open")
        secs = {s["name"]: s for s in p["sectors"]}
        bank = secs["BANK"]
        self.assertEqual(bank["pct"], 1.5)              # (1 + 2) / 2, unpriced excluded
        self.assertEqual(bank["pct_display"], "+1.50%")
        self.assertEqual((bank["up"], bank["down"], bank["n"]), (2, 0, 2))
        self.assertEqual((bank["n_priced"], bank["n_total"], bank["n_unpriced"]), (2, 4, 2))
        self.assertEqual(bank["basis"], "constituent_average")
        self.assertIs(bank["official"], False)
        self.assertEqual(bank["gainers"], [{"sym": "B2", "pct": 2.0}, {"sym": "B1", "pct": 1.0}])
        self.assertEqual(bank["losers"], [])

        realty = secs["REALTY"]
        self.assertIsNone(realty["pct"])
        self.assertEqual(realty["pct_display"], "—")
        self.assertEqual((realty["up"], realty["down"], realty["n"]), (0, 0, 0))
        self.assertEqual((realty["n_total"], realty["n_unpriced"]), (1, 1))
        self.assertEqual(realty["gainers"], [])
        self.assertEqual([s["name"] for s in p["sectors"]], ["BANK", "FLAT", "REALTY"])

        flat = secs["FLAT"]
        self.assertEqual(flat["pct"], 0.0)
        self.assertEqual(math.copysign(1.0, flat["pct"]), 1.0)
        self.assertEqual(flat["pct_display"], "0.00%")

    def test_smart_snapshot_sector_rows_keep_basis_metadata(self):
        with _market("open"):
            snap = F.snapshot(paths=False, smart=True)
        secs = {s["name"]: s for s in snap["sectors"]}
        self.assertEqual(secs["BANK"]["pct_display"], "+1.50%")
        self.assertEqual(secs["BANK"]["n_total"], 4)
        self.assertEqual(secs["BANK"]["basis"], "constituent_average")
        self.assertIs(secs["BANK"]["official"], False)
        self.assertIsNone(secs["REALTY"]["pct"])
        self.assertEqual(secs["REALTY"]["pct_display"], "—")


class TickEnvelopeTests(unittest.TestCase):
    """The Sector Map's /api/tick must resolve benchmark aliases and label freshness."""

    def setUp(self):
        self.saved = {"indices": F.STATE["indices"], "time": F.STATE["time"]}
        self.real_price = A.L.price
        self.real_index = A.L.index_value
        self.now = time.time()

    def tearDown(self):
        with F.LOCK:
            for k, v in self.saved.items():
                F.STATE[k] = v
        A.L.price = self.real_price
        A.L.index_value = self.real_index

    def _fresh_sector(self, name):
        return {"last": 100.0, "pct": 0.5, "source": "yahoo",
                "source_time": Q.iso_utc(self.now), "fetch_time": Q.iso_utc(self.now)}

    def _install_indices(self, bank_age=5):
        with F.LOCK:
            F.STATE["indices"] = {
                "NIFTY": _idx_row(NIFTY_LTP, NIFTY_PREV, self.now - 5),
                "BANKNIFTY": _idx_row(BANKNIFTY_LTP, BANKNIFTY_PREV, self.now - bank_age),
                "SENSEX": _idx_row(SENSEX_LTP, SENSEX_PREV, self.now - 5),
            }

    def test_tick_aliases_resolve_with_envelopes_and_status(self):
        self._install_indices()
        A.L.price = lambda sym: {}
        A.L.index_value = self._fresh_sector
        with _market("open"):
            t = A.tick(["NIFTY", "BANKNIFTY", "SENSEX"])
        expected = {"NIFTY": (NIFTY_LTP, NIFTY_PREV), "BANKNIFTY": (BANKNIFTY_LTP, BANKNIFTY_PREV),
                    "SENSEX": (SENSEX_LTP, SENSEX_PREV)}
        for k, (ltp, prev) in expected.items():
            row = t["stocks"][k]
            self.assertEqual(row["ltp"], ltp, k)
            self.assertEqual(row["prev"], prev, k)
            self.assertEqual(row["source"], "upstox", k)
            self.assertIsNone(row["source_time"], k)
            self.assertEqual(row["freshness_basis"], "fetch_time_only", k)
            self.assertEqual(row["status"], "fresh", k)
            self.assertTrue(row["is_live"], k)
            self.assertEqual(row["pct_display"], Q.pct_display(row["pct"]), k)
        self.assertEqual(t["market"], "open")
        self.assertEqual(t["status"], "fresh")
        self.assertTrue(t["is_live"])
        self.assertIsNotNone(Q.parse_ts(t["served_at"]))
        self.assertEqual(t["nifty"], {"v": Q.round_to(Q.pct_change(NIFTY_LTP, NIFTY_PREV), 2),
                                      "last": NIFTY_LTP})
        for row in t["sectors"].values():
            self.assertEqual(row["status"], "fresh")
            self.assertTrue(row["is_live"])
            self.assertEqual(row["last"], 100.0)        # index_value's `last` is read
            self.assertEqual(row["v"], 0.5)             # printed pct kept when prev absent
            self.assertEqual(row["source"], "yahoo")
            self.assertIsNotNone(row["source_time"])

    def test_one_stale_index_marks_the_tick_stale_without_hiding_it(self):
        self._install_indices(bank_age=3600)
        A.L.price = lambda sym: {}
        A.L.index_value = self._fresh_sector
        with _market("open"):
            t = A.tick(["BANKNIFTY"])
        row = t["stocks"]["BANKNIFTY"]
        self.assertEqual(row["ltp"], BANKNIFTY_LTP)
        self.assertEqual(row["status"], "stale")
        self.assertFalse(row["is_live"])
        self.assertGreaterEqual(row["age_sec"], 3500)
        self.assertEqual(t["status"], "stale")
        self.assertFalse(t["is_live"])

    def test_stock_and_missing_rows_are_enveloped_honestly(self):
        self._install_indices()
        A.L.index_value = self._fresh_sector

        def fake_price(sym):
            if sym == "RELIANCE":
                return {"ltp": 1500.0, "prev": 1490.0, "pct": 0.67, "live": True,
                        "source": "yahoo", "source_time": self.now,
                        "fetch_time": self.now}
            return {}
        A.L.price = fake_price
        with _market("open"):
            t = A.tick(["RELIANCE", "NOSUCH"])
        rel = t["stocks"]["RELIANCE"]
        self.assertEqual(rel["ltp"], 1500.0)
        self.assertEqual(rel["source"], "yahoo")
        self.assertEqual(rel["freshness_basis"], "source_time")
        self.assertAlmostEqual(rel["pct"], 0.6711, places=3)
        self.assertEqual(rel["pct_display"], "+0.67%")
        self.assertEqual(rel["status"], "fresh")
        self.assertTrue(rel["is_live"])
        missing = t["stocks"]["NOSUCH"]
        self.assertIsNone(missing["ltp"])
        self.assertEqual(missing["status"], "unavailable")
        self.assertFalse(missing["is_live"])
        self.assertEqual(missing["pct_display"], "—")


if __name__ == "__main__":
    unittest.main()
