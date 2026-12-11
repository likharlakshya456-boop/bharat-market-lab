import unittest

import pandas as pd

from sx import universe as U


def _bars(n=80, close=100.0):
    idx = pd.date_range("2026-01-01", periods=n, freq="D")
    return pd.DataFrame(
        {"close": [close + i * 0.5 for i in range(n)],
         "high": [close + i * 0.5 + 1 for i in range(n)],
         "volume": [1000 + i for i in range(n)]},
        index=idx,
    )


class TestEnsureHist(unittest.TestCase):
    """Names outside the bulk history must still get real w1/m1/m3/50-DMA stats."""

    def setUp(self):
        self._hist = U.U["hist"]
        self._y = U.yahoo_daily
        self._failed = dict(U._LAZY_FAILED)
        U.U["hist"] = {}
        U._LAZY_FAILED.clear()

    def tearDown(self):
        U.U["hist"] = self._hist
        U.yahoo_daily = self._y
        U._LAZY_FAILED.clear()
        U._LAZY_FAILED.update(self._failed)

    def test_fetches_missing_symbol_once_and_caches(self):
        calls = []

        def fake(y):
            calls.append(y)
            return _bars()

        U.yahoo_daily = fake
        U.ensure_hist("HPL")
        U.ensure_hist("HPL")
        self.assertEqual(calls, ["HPL.NS"])
        self.assertIn("HPL", U.U["hist"])

    def test_stats_are_populated_after_ensure(self):
        U.yahoo_daily = lambda y: _bars()
        self.assertEqual(U.stats("HPL"), {})
        U.ensure_hist("HPL")
        st = U.stats("HPL")
        self.assertIsNotNone(st.get("dma50"))
        self.assertIsNotNone(st.get("w1"))
        self.assertIsNotNone(st.get("m3"))

    def test_failure_is_remembered_for_the_day(self):
        calls = []

        def boom(y):
            calls.append(y)
            raise RuntimeError("429")

        U.yahoo_daily = boom
        U.ensure_hist("NOPE")
        U.ensure_hist("NOPE")
        self.assertEqual(len(calls), 1)
        self.assertIn("NOPE", U._LAZY_FAILED)

    def test_existing_symbol_does_not_refetch(self):
        U.U["hist"]["HPL"] = _bars()
        U.yahoo_daily = lambda y: (_ for _ in ()).throw(AssertionError("should not fetch"))
        U.ensure_hist("HPL")


if __name__ == "__main__":
    unittest.main()
