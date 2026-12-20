import unittest
from unittest.mock import patch

import pandas as pd

import app as APP
from sm import feed as F


class TestLiveChartAccuracy(unittest.TestCase):
    def _sample_intraday_df(self):
        # 2026-12-18 09:15..09:30 IST (03:45..04:00 UTC) and 2026-12-19 09:15..09:20 IST
        idx = pd.to_datetime(
            [
                "2026-12-18 03:45:00+00:00",
                "2026-12-18 03:50:00+00:00",
                "2026-12-19 03:45:00+00:00",
                "2026-12-19 03:50:00+00:00",
            ]
        )
        return pd.DataFrame(
            {
                "open": [80000.0, 80050.0, 80100.0, 80120.0],
                "high": [80080.0, 80100.0, 80150.0, 80160.0],
                "low": [79980.0, 80020.0, 80090.0, 80110.0],
                "close": [80050.0, 80080.0, 80120.0, 80140.0],
                "volume": [100.0, 120.0, 150.0, 180.0],
            },
            index=idx,
        )

    def test_sensex_shift_only_latest_ist_session(self):
        df = self._sample_intraday_df()
        # Official BSE/Upstox Sensex print is +100 above Yahoo's 80140
        q = {
            "ltp": 80240.0,
            "session": "closed",
            "time": int(pd.Timestamp("2026-12-19 10:00:00+00:00").timestamp()),
        }
        out = F._reconcile_chart_bars(df, "SENSEX", "5m", q)
        # Prior session (Dec 18) MUST remain untouched
        self.assertEqual(float(out.iloc[0]["close"]), 80050.0)
        self.assertEqual(float(out.iloc[1]["close"]), 80080.0)
        # Latest session (Dec 19) shifted by +100
        self.assertEqual(float(out.iloc[2]["close"]), 80220.0)
        self.assertEqual(float(out.iloc[3]["close"]), 80240.0)

    def test_intraday_open_session_appends_new_forming_bar(self):
        df = self._sample_intraday_df()
        # Market is open and current time is 09:26 IST (03:56 UTC) -> new 09:25 IST (03:55 UTC) 5m bar
        qt = int(pd.Timestamp("2026-12-19 03:56:10+00:00").timestamp())
        q = {"ltp": 25800.5, "session": "open", "time": qt}
        out = F._reconcile_chart_bars(df, "NIFTY", "5m", q)
        self.assertEqual(len(out), len(df) + 1)
        self.assertEqual(out.index[-1], pd.Timestamp("2026-12-19 03:55:00+00:00"))
        self.assertEqual(float(out.iloc[-1]["close"]), 25800.5)
        self.assertEqual(float(out.iloc[-1]["open"]), 25800.5)

    def test_intraday_closed_session_never_appends_after_hours_bar(self):
        df = self._sample_intraday_df()
        qt = int(pd.Timestamp("2026-12-19 12:00:00+00:00").timestamp())
        q = {"ltp": 80155.0, "session": "closed", "time": qt}
        out = F._reconcile_chart_bars(df, "NIFTY", "5m", q)
        self.assertEqual(len(out), len(df))
        self.assertEqual(float(out.iloc[-1]["close"]), 80155.0)
        self.assertEqual(float(out.iloc[-1]["high"]), 80160.0)

    def test_daily_open_session_appends_today_bar_when_yahoo_lags(self):
        idx = pd.to_datetime(["2026-12-17 03:45:00+00:00", "2026-12-18 03:45:00+00:00"])
        df = pd.DataFrame(
            {
                "open": [1000.0, 1010.0],
                "high": [1020.0, 1030.0],
                "low": [995.0, 1005.0],
                "close": [1015.0, 1025.0],
                "volume": [10000.0, 12000.0],
            },
            index=idx,
        )
        qt = int(pd.Timestamp("2026-12-19 05:00:00+00:00").timestamp())
        q = {"ltp": 1042.0, "open": 1030.0, "high": 1045.0, "low": 1028.0, "volume": 5000, "session": "open", "time": qt}
        out = F._reconcile_chart_bars(df, "RELIANCE", "1d", q)
        self.assertEqual(len(out), 3)
        self.assertEqual(float(out.iloc[-1]["open"]), 1030.0)
        self.assertEqual(float(out.iloc[-1]["high"]), 1045.0)
        self.assertEqual(float(out.iloc[-1]["low"]), 1028.0)
        self.assertEqual(float(out.iloc[-1]["close"]), 1042.0)

    def test_dhan_ws_tick_takes_priority_during_open_session(self):
        now = 1766116500.0
        with patch.object(F.M, "market_status", return_value="open"), \
             patch.object(F.Q, "now_epoch", return_value=now), \
             patch.object(F.DF, "get_ticks", return_value={"13": {"ltp": 25812.35, "ts": now - 0.5}}):
            q = F.quote("NIFTY", fast=True)
        self.assertEqual(q["source"], "dhan")
        self.assertEqual(q["ltp"], 25812.35)
        self.assertEqual(q["status"], "fresh")

    def test_app_chart_delegates_to_calibrated_feed_chart(self):
        sentinel = {"sym": "RELIANCE", "tf": "5m", "ltp": 1412.5, "source": "upstox", "candles": []}
        with patch.object(APP.F, "chart", return_value=sentinel) as m:
            res = APP.chart("RELIANCE", "5m")
        m.assert_called_once_with("RELIANCE", "5m")
        self.assertEqual(res, sentinel)


if __name__ == "__main__":
    unittest.main()
