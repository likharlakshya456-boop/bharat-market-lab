import unittest
from datetime import date

from sm import option_chain as OC


def _side(ltp, oi, prev_oi, iv=14.0, volume=1000):
    return {
        "marketData": {"ltp": ltp, "oi": oi, "prevOi": prev_oi, "volume": volume,
                       "bidPrice": 0, "bidQty": 0, "askPrice": 0, "askQty": 0, "cp": 0},
        "analytics": {"iv": iv, "delta": 0.5, "gamma": 0, "theta": 0, "vega": 0},
    }


STRIKES = {
    # strike: (call OI, call prev OI, put OI, put prev OI)
    "25600.0": (100, 80, 800, 700),
    "25700.0": (500, 400, 400, 400),
    "25750.0": (200, 150, 300, 250),
    "25800.0": (900, 850, 100, 90),
    "25900.0": (50, 40, 40, 30),
}


def fake_get(url, timeout=15):
    if "fnOUnderlierSymbolsWithExpiry" in url:
        return {"data": {"symbolExpiryDataList": [{
            "underlierIk": "NSE_INDEX|Nifty 50", "underlierName": "NIFTY 50",
            "expiries": ["22-12-2026", "15-12-2026"],
        }]}}
    if "strategy-chains" in url:
        chain = {}
        for strike, (ce_oi, ce_prev, pe_oi, pe_prev) in STRIKES.items():
            chain[strike] = {
                "callOptionData": _side(120.0, ce_oi, ce_prev, iv=13.5),
                "putOptionData": _side(90.0, pe_oi, pe_prev, iv=17.0),
            }
        return {"data": {
            "strategyChainType": "PC_CHAIN", "assetKey": "NSE_INDEX|Nifty 50",
            "expiry": "15-12-2026",
            "strategyChainData": {"strikeMap": chain, "lastUpdated": 1796897701270},
            "optionChainExtendedData": {
                "totalCallOi": 1750, "totalPutOi": 1640,
                "assetLtpc": {"ltp": 25720.0, "cp": 25900.0},
                "indiaVixLtpc": {"ltp": 14.5},
            },
        }}
    raise AssertionError("unexpected URL: " + url)


class TestOptionChainHelpers(unittest.TestCase):
    def test_parse_expiry(self):
        self.assertEqual(OC._parse_expiry("10-12-2026"), date(2026, 12, 10))
        self.assertIsNone(OC._parse_expiry("not-a-date"))

    def test_strike_number(self):
        self.assertEqual(OC._strike_num("25700.0"), 25700)
        self.assertEqual(OC._strike_num("25700.5"), 25700.5)

    def test_unsupported_index(self):
        self.assertIn("Unsupported", OC.fetch("SUNPHARMA")["error"])

    def test_expiries_are_sorted(self):
        real = OC._get_json
        OC._expiry_cache.clear()
        OC._get_json = fake_get
        try:
            rows = OC._expiries("NIFTY")
        finally:
            OC._get_json = real
        self.assertEqual([iso for iso, _ in rows], ["2026-12-15", "2026-12-22"])

    def test_expiry_rolls_after_close(self):
        from datetime import datetime

        class FakeM:
            @staticmethod
            def now_ist():
                return datetime(2026, 12, 15, 16, 0)   # expiry day, after 15:30

        real_get, real_m = OC._get_json, OC.M
        OC._get_json = fake_get
        OC._expiry_cache.clear()
        OC.M = FakeM
        try:
            iso, raw = OC._pick_expiry("NIFTY", None)
        finally:
            OC._get_json = real_get
            OC.M = real_m
            OC._expiry_cache.clear()
        self.assertEqual(raw, "22-12-2026")             # rolls to next expiry, not today's

    def test_expiry_kept_intraday_on_expiry_day(self):
        from datetime import datetime

        class FakeM:
            @staticmethod
            def now_ist():
                return datetime(2026, 12, 15, 11, 0)   # expiry day, market open

        real_get, real_m = OC._get_json, OC.M
        OC._get_json = fake_get
        OC._expiry_cache.clear()
        OC.M = FakeM
        try:
            iso, raw = OC._pick_expiry("NIFTY", None)
        finally:
            OC._get_json = real_get
            OC.M = real_m
            OC._expiry_cache.clear()
        self.assertEqual(raw, "15-12-2026")


class TestOptionChainFetch(unittest.TestCase):
    def setUp(self):
        OC._cache.clear()
        OC._expiry_cache.clear()
        self.real = OC._get_json
        OC._get_json = fake_get

    def tearDown(self):
        OC._get_json = self.real
        OC._cache.clear()
        OC._expiry_cache.clear()

    def test_chain_math(self):
        d = OC.fetch("NIFTY", strikes_around=2, expiry="15-12-2026")
        self.assertNotIn("error", d)
        self.assertEqual(d["spot"], 25720.0)
        self.assertEqual(d["prev_close"], 25900.0)
        self.assertEqual(d["change"], -180.0)
        self.assertEqual(d["atm"], 25700)
        # 1640 puts / 1750 calls
        self.assertEqual(d["pcr"], 0.94)
        # Max put OI at/below spot; max call OI at/above spot
        self.assertEqual(d["support"], 25600)
        self.assertEqual(d["resistance"], 25800)
        self.assertEqual(d["max_pain"], 25700)
        self.assertEqual(d["expiry"], "15-12-2026")
        self.assertEqual(d["source"], "upstox")
        self.assertEqual(d["lot_size"], 75)
        self.assertEqual(d["india_vix"], 14.5)
        self.assertTrue(d["updated"].startswith("2026-12-10T"))

    def test_rows_and_change_in_oi(self):
        d = OC.fetch("NIFTY", strikes_around=2, expiry="15-12-2026")
        self.assertEqual([r["strike"] for r in d["chain"]], [25600, 25700, 25750, 25800])
        row = next(r for r in d["chain"] if r["strike"] == 25700)
        self.assertEqual(row["ce_chg_oi"], 100)     # 500 - 400
        self.assertEqual(row["pe_chg_oi"], 0)       # 400 - 400
        self.assertEqual(row["ce_iv"], 13.5)
        self.assertEqual(row["pe_iv"], 17.0)
        self.assertNotIn("_strike", row)

    def test_cache_serves_second_call(self):
        OC.fetch("NIFTY", expiry="15-12-2026")

        def explode(url, timeout=15):
            raise AssertionError("cache miss")
        OC._get_json = explode
        d = OC.fetch("NIFTY", expiry="15-12-2026")
        self.assertEqual(d["atm"], 25700)


if __name__ == "__main__":
    unittest.main()
