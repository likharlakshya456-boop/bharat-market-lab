import time
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from sm import option_chain as OC
from sm import quote_contract as Q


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


def _nse_unavailable(url, timeout=15):
    raise RuntimeError("NSE disabled in this test; exercise the Upstox fallback")


class TestOptionChainFetch(unittest.TestCase):
    def setUp(self):
        OC._cache.clear()
        OC._expiry_cache.clear()
        OC._nse_expiry_cache.clear()
        self.real = OC._get_json
        self.real_nse = OC._get_nse_json
        OC._get_json = fake_get
        OC._get_nse_json = _nse_unavailable

    def tearDown(self):
        OC._get_json = self.real
        OC._get_nse_json = self.real_nse
        OC._cache.clear()
        OC._expiry_cache.clear()
        OC._nse_expiry_cache.clear()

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


# ---------------------------------------------------------------------------
# Reported-shape fixture: NIFTY spot 25,931.50, 25,550 CE printed at 351.90
# while its intrinsic value was 381.50, one ITM IV at 0.0, provider full-chain
# totals that disagree with the returned window, and a max-pain strike that
# differs between the full strike map and the displayed strikes.
# Test fixture values only — never production data.
# ---------------------------------------------------------------------------
SPOT = 25931.50
PREV = 25921.80
EXPIRY_ISO = "2026-12-15"
EXPIRY_RAW = "15-12-2026"

# strike, ce ltp, ce oi, ce prev oi, ce iv, pe ltp, pe oi, pe prev oi, pe iv
REAL_SPEC = [
    (25400, 540.00, 1500, 1400, 13.5, 8.00, 900, 800, 16.0),
    (25500, 450.00, 3000, 2900, 12.0, 25.00, 1200, 1150, 18.0),
    (25550, 351.90, 4000, 3800, 0.0, 60.00, 1800, 1700, 17.5),
    (25700, 240.00, 2500, 2400, 11.0, 190.00, 2200, 2000, 14.0),
    (25800, 150.00, 5000, 4800, 12.5, 270.00, 2600, 2500, 15.0),
    (25900, 90.00, 4200, 4000, 13.0, 380.00, 5200, 5000, 14.5),
    (26000, 40.00, 8000, 7000, 14.0, 480.00, 3000, 2900, 16.0),
    (26100, 15.00, 6500, 6000, 15.0, 580.00, 1500, 1400, None),
    (26200, 5.00, 5000, 4500, 900.0, 680.00, 900, 800, 19.0),
]


def _ms(dt):
    return int(dt.timestamp() * 1000)


def _spec_map(spec):
    chain = {}
    for strike, ce_ltp, ce_oi, ce_prev, ce_iv, pe_ltp, pe_oi, pe_prev, pe_iv in spec:
        chain[str(float(strike))] = {
            "callOptionData": _side(ce_ltp, ce_oi, ce_prev, iv=ce_iv),
            "putOptionData": _side(pe_ltp, pe_oi, pe_prev, iv=pe_iv),
        }
    return chain


def make_fake(chain, *, spot=SPOT, prev=PREV, last_updated=None, ltt=None,
              ext_call=40000, ext_put=30000, urls=None):
    """Fake Upstox transport. Every call is recorded in `urls` when supplied."""
    def fake(url, timeout=15):
        if urls is not None:
            urls.append(url)
        if "fnOUnderlierSymbolsWithExpiry" in url:
            return {"data": {"symbolExpiryDataList": [{
                "underlierIk": "NSE_INDEX|Nifty 50", "underlierName": "NIFTY 50",
                "expiries": [EXPIRY_RAW, "22-12-2026"],
            }]}}
        if "strategy-chains" in url:
            extended = {"assetLtpc": {"ltp": spot, "cp": prev, "ltt": ltt}}
            if ext_call is not None:
                extended["totalCallOi"] = ext_call
            if ext_put is not None:
                extended["totalPutOi"] = ext_put
            return {"data": {
                "strategyChainType": "PC_CHAIN", "assetKey": "NSE_INDEX|Nifty 50",
                "expiry": EXPIRY_RAW,
                "strategyChainData": {"strikeMap": chain,
                                      "lastUpdated": last_updated},
                "optionChainExtendedData": {**extended, "indiaVixLtpc": {"ltp": 14.5}},
            }}
        raise AssertionError("unexpected URL: " + url)
    return fake


class TestOptionChainAccuracy(unittest.TestCase):
    def setUp(self):
        OC._cache.clear()
        OC._expiry_cache.clear()
        OC._nse_expiry_cache.clear()
        self.real = OC._get_json
        self.real_nse = OC._get_nse_json
        OC._get_nse_json = _nse_unavailable

    def tearDown(self):
        OC._get_json = self.real
        OC._get_nse_json = self.real_nse
        OC._cache.clear()
        OC._expiry_cache.clear()
        OC._nse_expiry_cache.clear()

    def _fetch(self, **fake_kw):
        chain = fake_kw.pop("chain", _spec_map(REAL_SPEC))
        around = fake_kw.pop("strikes_around", 2)
        now = time.time()
        fake_kw.setdefault("last_updated", int((now - 10) * 1000))
        fake_kw.setdefault("ltt", int((now - 10) * 1000))
        OC._get_json = make_fake(chain, **fake_kw)
        OC._cache.clear()
        return OC.fetch("NIFTY", strikes_around=around, expiry=EXPIRY_RAW)

    def test_spot_change_uses_decimal_arithmetic(self):
        d = self._fetch()
        self.assertNotIn("error", d)
        self.assertEqual(d["spot"], SPOT)
        self.assertEqual(d["prev_close"], PREV)
        self.assertEqual(d["change"], 9.7)
        self.assertEqual(d["pct"], 0.0374)             # 4 dp, computed with Decimal
        self.assertGreater(d["pct"], 0)

    def test_below_intrinsic_is_flagged_but_provider_print_is_kept(self):
        d = self._fetch(strikes_around=8)
        row = next(r for r in d["chain"] if r["strike"] == 25550)
        self.assertEqual(row["ce_intrinsic"], 381.50)
        self.assertTrue(row["ce_below_intrinsic"])
        self.assertEqual(row["ce_ltp"], 351.90)      # raw print, not replaced
        self.assertEqual(row["ce_ltp_raw"], 351.90)
        self.assertEqual(d["flags"]["below_intrinsic_rows"], 1)
        # A sane ITM premium must not be flagged.
        sane = next(r for r in d["chain"] if r["strike"] == 25400)
        self.assertFalse(sane["ce_below_intrinsic"])

    def test_zero_and_missing_iv_are_none_with_raw_values(self):
        d = self._fetch(strikes_around=8)
        zero = next(r for r in d["chain"] if r["strike"] == 25550)
        self.assertIsNone(zero["ce_iv"])
        self.assertEqual(zero["ce_iv_raw"], 0.0)
        self.assertTrue(zero["ce_iv_invalid"])
        missing = next(r for r in d["chain"] if r["strike"] == 26100)
        self.assertIsNone(missing["pe_iv"])
        self.assertIsNone(missing["pe_iv_raw"])
        self.assertTrue(missing["pe_iv_invalid"])
        absurd = next(r for r in d["chain"] if r["strike"] == 26200)
        self.assertIsNone(absurd["ce_iv"])
        self.assertEqual(absurd["ce_iv_raw"], 900.0)
        self.assertTrue(absurd["ce_iv_invalid"])
        valid = next(r for r in d["chain"] if r["strike"] == 25900)
        self.assertEqual(valid["ce_iv"], 13.0)
        self.assertFalse(valid["ce_iv_invalid"])
        self.assertEqual(d["flags"]["invalid_or_missing_iv_rows"], 3)

    def test_pcr_uses_provider_full_chain_and_reports_returned_scope(self):
        d = self._fetch(ext_call=40000, ext_put=30000)
        self.assertEqual(d["pcr"], 0.75)
        self.assertEqual(d["pcr_scope"], "provider_full_chain")
        self.assertEqual(d["total_ce_oi"], 40000)
        self.assertEqual(d["total_pe_oi"], 30000)
        # Returned window is strike 25,700..26,100: 14,500 puts / 26,200 calls.
        self.assertEqual(d["pcr_returned"], 0.55)
        self.assertEqual(d["pcr_returned_scope"], "returned_strikes_only")
        self.assertNotEqual(d["pcr"], d["pcr_returned"])

    def test_pcr_falls_back_to_rows_when_provider_totals_absent(self):
        d = self._fetch(ext_call=None, ext_put=None)
        self.assertEqual(d["pcr_scope"], "sum_of_strike_map_rows")
        self.assertEqual(d["total_ce_oi"], 39700)
        self.assertEqual(d["total_pe_oi"], 19300)
        self.assertEqual(d["pcr"], 0.49)

    def test_zero_call_oi_makes_pcr_none_not_zero(self):
        chain = {
            "25900.0": {
                "callOptionData": _side(0, 0, 0),
                "putOptionData": _side(380.0, 5000, 4800),
            },
            "26000.0": {
                "callOptionData": _side(0, 0, 0),
                "putOptionData": _side(480.0, 3000, 2900),
            },
        }
        d = self._fetch(chain=chain, ext_call=0, ext_put=5000)
        self.assertIsNone(d["pcr"])
        self.assertEqual(d["pcr_scope"], "provider_full_chain")
        d2 = self._fetch(chain=chain, ext_call=None, ext_put=None)
        self.assertIsNone(d2["pcr"])
        self.assertEqual(d2["total_ce_oi"], 0)

    def test_max_pain_full_map_differs_from_returned_window(self):
        # 25 Bank-Nifty-like strikes; heavy OI outside the displayed 15 rows
        # pulls the full-map max pain to 64,000 while the returned rows say
        # 64,250. Both are reported with explicit scopes.
        strikes = [60000 + i * 250 for i in range(25)]
        chain = {}
        for k in strikes:
            ce, pe = 100, 100
            if k == 66000:
                ce = 50000
            if k == 64000:
                pe = 50000
            if k == 64750:
                ce = 5000
            if k == 61250:
                pe = 5000
            chain[str(float(k))] = {
                "callOptionData": _side(120.0, ce, ce),
                "putOptionData": _side(90.0, pe, pe),
            }
        OC._get_json = make_fake(chain, spot=64391.65, prev=64552.90,
                                 last_updated=int((time.time() - 10) * 1000),
                                 ltt=int((time.time() - 10) * 1000))
        d = OC.fetch("NIFTY", strikes_around=8, expiry=EXPIRY_RAW)
        self.assertEqual(d["strike_rows_total"], 25)
        self.assertEqual(d["max_pain"], 64000)
        self.assertEqual(d["max_pain_scope"], "provider_strike_map")
        self.assertEqual(d["max_pain_returned"], 64250)
        self.assertEqual(d["max_pain_returned_scope"], "returned_strikes_only")
        self.assertNotEqual(d["max_pain"], d["max_pain_returned"])

    def test_unknown_explicit_expiry_errors_without_fetching_a_chain(self):
        urls = []
        OC._get_json = make_fake(_spec_map(REAL_SPEC), urls=urls)
        d = OC.fetch("NIFTY", expiry="01-01-2030")
        self.assertIn("error", d)
        self.assertIn("not listed", d["error"])
        self.assertFalse(any("strategy-chains" in u for u in urls))

    def test_rows_have_no_invented_per_contract_timestamp(self):
        d = self._fetch()
        self.assertTrue(d["chain"])
        for row in d["chain"]:
            self.assertIsNone(row["source_time"])
            self.assertEqual(row["time_basis"], "chain_snapshot")
        self.assertEqual(d["row_time_basis"], "chain_snapshot")
        self.assertEqual(d["window"]["n"], len(d["chain"]))
        self.assertEqual(d["window"]["lo"], 25700)
        self.assertEqual(d["window"]["hi"], 26100)
        self.assertEqual(d["levels_scope"], "strike_map_side_constrained")
        self.assertEqual(d["support"], 25900)
        self.assertEqual(d["resistance"], 26000)

    def test_malformed_rows_are_skipped_and_junk_never_becomes_zero(self):
        def bad_side(md, an=None):
            return {"marketData": md, "analytics": an or {}}
        chain = {
            "junk": {"callOptionData": _side(10, 10, 10)},
            "0": {"callOptionData": _side(10, 10, 10)},
            "-100": {"callOptionData": _side(10, 10, 10)},
            "25600.0": {
                "callOptionData": bad_side({"ltp": "junk", "oi": "-5",
                                            "prevOi": None, "volume": "abc"},
                                           {"iv": "abc"}),
                "putOptionData": None,
            },
            "25700.0": {},
            "25800.0": {
                "callOptionData": bad_side({"ltp": 0, "oi": 10}),
                "putOptionData": bad_side({"ltp": -5, "oi": 20},
                                          {"iv": float("inf")}),
            },
        }
        d = self._fetch(chain=chain, spot=25700.0, prev=25650.0,
                        ext_call=None, ext_put=None)
        self.assertNotIn("error", d)
        self.assertEqual(d["strike_rows_total"], 3)
        self.assertEqual([r["strike"] for r in d["chain"]], [25600, 25700, 25800])
        ce = next(r for r in d["chain"] if r["strike"] == 25600)
        self.assertIsNone(ce["ce_ltp"])
        self.assertEqual(ce["ce_ltp_raw"], "junk")
        self.assertEqual(ce["ce_oi"], 0)             # negative clipped, not negative
        self.assertEqual(ce["ce_volume"], 0)
        self.assertIsNone(ce["ce_iv"])
        self.assertEqual(ce["ce_iv_raw"], "abc")
        self.assertTrue(ce["ce_iv_invalid"])
        both = next(r for r in d["chain"] if r["strike"] == 25800)
        self.assertIsNone(both["ce_ltp"])             # 0 -> None
        self.assertEqual(both["ce_ltp_raw"], 0)
        self.assertIsNone(both["pe_ltp"])             # -5 -> None
        self.assertEqual(both["pe_ltp_raw"], -5)
        self.assertIsNone(both["pe_iv"])              # inf -> None
        self.assertTrue(both["pe_iv_invalid"])

    def test_open_snapshot_and_spot_are_classified_fresh(self):
        now = time.time()
        with mock.patch.object(OC.M, "market_status", return_value="open"):
            d = self._fetch(last_updated=int((now - 10) * 1000),
                            ltt=int((now - 10) * 1000),
                            ext_call=10, ext_put=10,
                            chain={"25800.0": {"callOptionData": _side(150, 10, 10),
                                               "putOptionData": _side(270, 10, 10)}})
        self.assertEqual(d["snapshot_status"], "fresh")
        self.assertEqual(d["snapshot_freshness_basis"], "source_time")
        self.assertEqual(d["spot_status"], "fresh")
        self.assertLess(d["snapshot_age_sec"], 60)

    def test_old_snapshot_is_stale_in_an_open_session(self):
        now = time.time()
        with mock.patch.object(OC.M, "market_status", return_value="open"):
            d = self._fetch(last_updated=int((now - 3600) * 1000),
                            ltt=int((now - 3600) * 1000),
                            ext_call=10, ext_put=10,
                            chain={"25800.0": {"callOptionData": _side(150, 10, 10),
                                               "putOptionData": _side(270, 10, 10)}})
        self.assertEqual(d["snapshot_status"], "stale")
        self.assertEqual(d["spot_status"], "stale")
        self.assertGreater(d["snapshot_age_sec"], 3000)

    def test_closed_session_is_closed_within_window_and_stale_beyond_it(self):
        now = time.time()
        chain = {"25800.0": {"callOptionData": _side(150, 10, 10),
                             "putOptionData": _side(270, 10, 10)}}
        with mock.patch.object(OC.M, "market_status", return_value="closed"):
            recent = self._fetch(last_updated=int((now - 3600) * 1000),
                                 ltt=int((now - 3600) * 1000),
                                 ext_call=10, ext_put=10, chain=chain)
            old = self._fetch(last_updated=int((now - 5 * 86400) * 1000),
                              ltt=int((now - 5 * 86400) * 1000),
                              ext_call=10, ext_put=10, chain=chain)
        self.assertEqual(recent["snapshot_status"], "closed")
        self.assertEqual(recent["spot_status"], "closed")
        self.assertEqual(old["snapshot_status"], "stale")
        self.assertEqual(old["spot_status"], "stale")

    def test_provider_full_chain_totals_are_flagged_as_such(self):
        d = self._fetch()
        self.assertEqual(d["source"], "upstox")
        self.assertEqual(d["source_time_quality"], "provider")
        self.assertEqual(d["lot_size"], 75)
        self.assertIn("fetched_at", d)
        self.assertEqual(d["flags"]["ohlc_not_supplied"], True)

    def test_cached_snapshot_recomputes_age_without_fetching(self):
        now = time.time()
        saved = dict(OC._cache)
        res = {
            "snapshot_time": Q.iso_utc(now - 15),
            "snapshot_time_utc": Q.iso_utc(now - 15),
            "snapshot_time_ist": Q.iso_ist(now - 15),
            "fetched_at": Q.iso_utc(now - 15),
            "snapshot_status": "fresh", "snapshot_age_sec": 1,
            "spot_status": "fresh", "source": "upstox", "expiry": "15-12-2026",
        }
        try:
            OC._cache.clear()
            self.assertIsNone(OC.cached_snapshot("NIFTY"))
            OC._cache[("NIFTY", "2026-12-15")] = (now - 15, res)
            with mock.patch.object(OC.M, "market_status", return_value="open"):
                meta = OC.cached_snapshot("NIFTY")
        finally:
            OC._cache.clear()
            OC._cache.update(saved)
        self.assertEqual(meta["snapshot_status"], "fresh")
        self.assertGreaterEqual(meta["snapshot_age_sec"], 14)
        self.assertLess(meta["snapshot_age_sec"], 30)
        self.assertEqual(meta["expiry"], "15-12-2026")


NSE_STRIKES = [
    # strike, ce_ltp, ce_oi, ce_chg, ce_iv, pe_ltp, pe_oi, pe_chg, pe_iv
    (25600, 160.0, 1000, 25, 13.5, 55.0, 1800, -40, 16.0),
    (25700, 110.0, 1500, 50, 13.0, 95.0, 1400, 10, 15.5),
    (25750, 80.0, 2000, 75, 0.0, 130.0, 1600, 30, 15.0),
    (25800, 55.0, 2400, -20, 14.2, 180.0, 1200, 15, 16.5),
    (25900, 25.0, 900, 10, 14.8, 290.0, 600, -5, 17.0),
]


def _nse_side(ltp, oi, chg, iv, vol=1000):
    return {"lastPrice": ltp, "openInterest": oi, "changeinOpenInterest": chg,
            "impliedVolatility": iv, "totalTradedVolume": vol}


def make_fake_nse(rows=None, *, spot=25728.55, prev=25660.25, totals=(10000, 9000),
                  expiries=("22-Dec-2026", "29-Dec-2026"), capture=None):
    def fake(url, timeout=15):
        if capture is not None:
            capture.append(url)
        if "option-chain-contract-info" in url:
            return {"expiryDates": list(expiries)}
        if "option-chain-v3" in url:
            ts = (datetime.now(OC.M.IST) - timedelta(minutes=30)).strftime("%d-%b-%Y %H:%M:%S")
            data = []
            for strike, ce_ltp, ce_oi, ce_chg, ce_iv, pe_ltp, pe_oi, pe_chg, pe_iv in (rows or NSE_STRIKES):
                data.append({
                    "strikePrice": strike,
                    "CE": _nse_side(ce_ltp, ce_oi, ce_chg, ce_iv),
                    "PE": _nse_side(pe_ltp, pe_oi, pe_chg, pe_iv),
                })
            filtered = {}
            if totals is not None:
                filtered = {"CE": {"totOI": totals[0]}, "PE": {"totOI": totals[1]}}
            return {"records": {"data": data, "timestamp": ts, "underlyingValue": spot},
                    "filtered": filtered}
        raise AssertionError("unexpected NSE URL: " + url)
    return fake


class TestOptionChainNsePrimary(unittest.TestCase):
    """NSE's official chain is primary for NSE indices; Upstox stays for BSE."""

    def setUp(self):
        OC._cache.clear()
        OC._expiry_cache.clear()
        OC._nse_expiry_cache.clear()
        self.real_nse = OC._get_nse_json
        self.real_ux = OC._get_json
        self.q = mock.patch.object(OC.NSE, "quote",
                                   return_value={"last": 25728.55, "prev": 25660.25})
        self.vix = mock.patch.object(OC.NSE, "india_vix", return_value=13.39)
        self.q.start()
        self.vix.start()

    def tearDown(self):
        self.q.stop()
        self.vix.stop()
        OC._get_nse_json = self.real_nse
        OC._get_json = self.real_ux
        OC._cache.clear()
        OC._expiry_cache.clear()
        OC._nse_expiry_cache.clear()

    def test_nse_chain_is_used_with_its_own_metadata(self):
        urls = []
        OC._get_nse_json = make_fake_nse(capture=urls)
        with mock.patch.object(OC.M, "market_status", return_value="closed"), \
             mock.patch.object(OC.M, "now_ist", return_value=datetime(2026, 12, 22, 11, 0, tzinfo=OC.M.IST)):
            d = OC.fetch("NIFTY", strikes_around=2)
        self.assertNotIn("error", d)
        self.assertEqual(d["source"], "nse")
        self.assertEqual(d["spot"], 25728.55)
        self.assertEqual(d["prev_close"], 25660.25)
        self.assertEqual(d["change"], 68.3)
        self.assertEqual(d["pct"], 0.2662)
        self.assertEqual(d["pcr"], 0.9)
        self.assertEqual(d["pcr_scope"], "provider_full_chain")
        self.assertEqual(d["total_ce_oi"], 10000)
        self.assertEqual(d["total_pe_oi"], 9000)
        self.assertEqual(d["support"], 25600)
        self.assertEqual(d["resistance"], 25800)
        self.assertEqual(d["expiry"], "22-12-2026")
        self.assertEqual(d["expiry_iso"], "2026-12-22")
        self.assertEqual(d["snapshot_status"], "closed")
        self.assertEqual(d["snapshot_freshness_basis"], "source_time")
        self.assertEqual(d["spot_status"], "closed")
        self.assertEqual(d["spot_source"], "nse_option_chain")
        self.assertEqual(d["india_vix"], 13.39)
        self.assertEqual(d["strike_rows_total"], 5)
        self.assertEqual(d["atm"], 25750)
        self.assertEqual([r["strike"] for r in d["chain"]], [25600, 25700, 25750, 25800, 25900])
        row = next(r for r in d["chain"] if r["strike"] == 25750)
        self.assertEqual(row["ce_chg_oi"], 75)
        self.assertEqual(row["pe_chg_oi"], 30)
        self.assertIsNone(row["ce_iv"])               # 0 IV stays None + flagged
        self.assertTrue(row["ce_iv_invalid"])
        self.assertFalse(row["ce_below_intrinsic"])   # 80 > intrinsic 21.45

    def test_nse_below_intrinsic_row_is_flagged(self):
        rows = [(25600, 100.0, 1000, 0, 13.5, 55.0, 1800, 0, 16.0)]
        OC._get_nse_json = make_fake_nse(rows=rows, totals=(1000, 1800))
        with mock.patch.object(OC.M, "market_status", return_value="closed"):
            d = OC.fetch("NIFTY", strikes_around=2)
        self.assertNotIn("error", d)
        ce = d["chain"][0]
        self.assertEqual(ce["ce_intrinsic"], 128.55)
        self.assertTrue(ce["ce_below_intrinsic"])
        self.assertEqual(ce["ce_ltp"], 100.0)
        self.assertEqual(d["flags"]["below_intrinsic_rows"], 1)

    def test_nse_pcr_falls_back_to_rows_without_provider_totals(self):
        OC._get_nse_json = make_fake_nse(totals=None)
        with mock.patch.object(OC.M, "market_status", return_value="closed"):
            d = OC.fetch("NIFTY", strikes_around=2)
        self.assertEqual(d["pcr_scope"], "sum_of_strike_map_rows")
        self.assertEqual(d["total_ce_oi"], sum(r[2] for r in NSE_STRIKES))
        self.assertEqual(d["total_pe_oi"], sum(r[6] for r in NSE_STRIKES))

    def test_nse_failure_falls_back_to_upstox(self):
        OC._get_nse_json = _nse_unavailable
        OC._get_json = fake_get
        with mock.patch.object(OC.M, "market_status", return_value="closed"):
            d = OC.fetch("NIFTY", expiry="22-12-2026")
        self.assertNotIn("error", d)
        self.assertEqual(d["source"], "upstox")

    def test_expiries_use_nse_for_nse_indices(self):
        OC._get_nse_json = make_fake_nse()
        d = OC.expiries("NIFTY")
        self.assertEqual(d["source"], "nse")
        self.assertEqual(d["expiries"], ["22-12-2026", "29-12-2026"])
        self.assertEqual(d["expiries_iso"], ["2026-12-22", "2026-12-29"])


if __name__ == "__main__":
    unittest.main()
