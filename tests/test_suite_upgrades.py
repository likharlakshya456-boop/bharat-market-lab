"""Tests for the 6 suite upgrades:
1. Intraday OI & ATM Straddle Tracker (sm/oi_tracker.py + /api/oi/intraday)
2. Multi-Chart Cockpit & Shared Indicators (web/charts.html, web/indicators.js)
3. FII / DII Institutional Flow Desk (sm/fii_dii.py + /api/fii-dii)
4. Live F&O Intraday Scanner (sm/scanner.py + /api/scanner)
5. Instant Telegram & Desktop Sound Alerts (sm/alerts.py + /api/alerts/telegram/*)
6. Macro & Results Event Radar + VIX IV-Rank / Regime (sm/macro_radar.py + /api/macro-radar)
"""

import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest import mock

import app
from sm import alerts as AL
from sm import fii_dii as FII
from sm import macro_radar as MR
from sm import oi_tracker as OIT
from sm import scanner as SCN

IST = timezone(timedelta(hours=5, minutes=30))


class TestOiTracker(unittest.TestCase):
    def _sample_chain(self, spot=24500.0, ce_oi=100000, pe_oi=120000, ce_ltp=150.0, pe_ltp=140.0):
        return {
            "spot": spot,
            "atm": 24500,
            "expiry": "2026-04-30",
            "total_ce_oi": ce_oi,
            "total_pe_oi": pe_oi,
            "pcr": round(pe_oi / ce_oi, 2),
            "support": 24400,
            "resistance": 24600,
            "max_pain": 24500,
            "source": "nse_live",
            "chain": [
                {"strike": 24450, "ce_ltp": 190.0, "pe_ltp": 110.0, "ce_iv": 13.0, "pe_iv": 13.5},
                {"strike": 24500, "ce_ltp": ce_ltp, "pe_ltp": pe_ltp, "ce_iv": 13.2, "pe_iv": 13.6},
                {"strike": 24550, "ce_ltp": 115.0, "pe_ltp": 180.0, "ce_iv": 13.4, "pe_iv": 13.9},
            ],
        }

    def test_extract_point_and_enrich_series(self):
        t1 = datetime(2026, 4, 20, 9, 18, tzinfo=IST)
        t2 = datetime(2026, 4, 20, 9, 21, tzinfo=IST)
        p1 = OIT.extract_point(self._sample_chain(24500, 100000, 120000, 150.0, 140.0), now_ist=t1)
        p2 = OIT.extract_point(self._sample_chain(24540, 105000, 132000, 155.0, 120.0), now_ist=t2)
        self.assertIsNotNone(p1)
        self.assertEqual(p1["straddle"], 290.0)
        self.assertEqual(p1["bucket"], "09:18")
        self.assertEqual(p2["straddle"], 275.0)
        enriched, summary = OIT.enrich_series([p1, p2])
        self.assertEqual(len(enriched), 2)
        self.assertEqual(enriched[1]["ce_oi_add"], 5000)
        self.assertEqual(enriched[1]["pe_oi_add"], 12000)
        self.assertEqual(enriched[1]["straddle_chg"], -15.0)
        self.assertEqual(summary["spot_chg"], 40.0)
        self.assertEqual(summary["straddle_last"], 275.0)

    def test_record_snapshot_and_series_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(OIT, "DATA_DIR", Path(tmp)):
                t1 = datetime(2026, 4, 20, 9, 18, tzinfo=IST)
                t2 = datetime(2026, 4, 20, 9, 21, tzinfo=IST)
                OIT.record_snapshot("NIFTY", chain=self._sample_chain(24500, 100000, 120000, 150.0, 140.0), now_ist=t1)
                OIT.record_snapshot("NIFTY", chain=self._sample_chain(24530, 104000, 130000, 148.0, 125.0), now_ist=t2)
                out = OIT.series("NIFTY", date="2026-04-20", live_sample=False)
                self.assertEqual(out["sym"], "NIFTY")
                self.assertEqual(out["count"], 2)
                self.assertEqual(out["points"][-1]["pe_oi_add"], 10000)


class TestFiiDii(unittest.TestCase):
    def test_parse_cash_rows(self):
        raw = [
            {"category": "DII", "date": "17-Apr-2026", "buyValue": "14,200.50", "sellValue": "11,100.25", "netValue": "3,100.25"},
            {"category": "FII/FPI", "date": "17-Apr-2026", "buyValue": "12,000.00", "sellValue": "13,850.00", "netValue": "-1,850.00"},
        ]
        row = FII.parse_cash_rows(raw)
        self.assertIsNotNone(row)
        self.assertEqual(row["date"], "2026-04-17")
        self.assertEqual(row["fii_net"], -1850.0)
        self.assertEqual(row["dii_net"], 3100.25)

    def test_parse_fao_participant_csv(self):
        csv_text = (
            "Participant wise Open Interest\n"
            "Client Type,Future Index Long,Future Index Short,Future Stock Long,Future Stock Short,"
            "Option Index Call Long,Option Index Call Short,Option Index Put Long,Option Index Put Short\n"
            "Client,200000,180000,1500000,500000,100000,90000,80000,120000\n"
            "FII,60000,140000,800000,700000,250000,200000,300000,150000\n"
            "TOTAL,260000,320000,2300000,1200000,350000,290000,380000,270000\n"
        )
        parsed = FII.parse_fao_participant_csv(csv_text, "2026-04-17")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["fii_idx_fut_net"], -80000)
        self.assertEqual(parsed["fii_long_pct"], 30.0)
        self.assertEqual(len(parsed["participants"]), 2)

    def test_honest_unavailable_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(FII, "CASH_HISTORY_FILE", Path(tmp) / "cash.json"), \
                 mock.patch.object(FII, "FAO_CACHE_FILE", Path(tmp) / "fao.json"), \
                 mock.patch.object(FII, "_fetch_live_cash", return_value=None):
                FII._MEM_CACHE.update(ts=0.0, payload=None)
                res = FII.payload(force=True)
                self.assertEqual(res["status"], "unavailable")
                self.assertIsNone(res["cash"])
                self.assertEqual(res["history"], [])


class TestScanner(unittest.TestCase):
    def test_evaluate_row_flags(self):
        row = {
            "sym": "RELIANCE",
            "name": "Reliance Industries",
            "sector": "ENERGY",
            "ltp": 1420.0,
            "pct": 2.8,
            "from_open": 1.2,
            "pdh": 1410.0,
            "pdl": 1370.0,
            "liq": ["PDH"],
            "volume": 25000000,
            "value_cr": 3550.0,
            "bars": [
                [1400, 1408, 1398, 1405],
                [1405, 1412, 1403, 1410],
                [1410, 1415, 1408, 1414],
            ],
        }
        meta = {"open": 1402.0, "prev": 1381.0}
        stats = {"vol60": 10000000, "high52": 1450.0}
        item = SCN.evaluate_row(row, meta, stats, {}, nifty_pct=0.5)
        self.assertIsNotNone(item)
        self.assertEqual(item["orb_break"], "ORB_HIGH")
        self.assertEqual(item["pd_break"], "PDH_BREAK")
        self.assertTrue(item["vol_surge"])
        self.assertEqual(item["gap_tag"], "GAP_UP")
        self.assertTrue(item["near_52w"])
        self.assertAlmostEqual(item["rs_vs_nifty"], 2.3, places=2)
        self.assertIn("ORB_HIGH", item["tags"])
        self.assertIn("VOL_2X", item["tags"])
        self.assertIn("NEAR_52W", item["tags"])


class TestMacroRadar(unittest.TestCase):
    def test_compute_vix_regime_branches(self):
        closes = [11.0, 12.0, 14.0, 16.0, 18.0, 22.0]
        low = MR.compute_vix_regime(11.5, closes)
        self.assertEqual(low["regime"], "LOW_VOL")
        self.assertLess(low["iv_rank"], 25.0)

        high = MR.compute_vix_regime(20.5, closes)
        self.assertEqual(high["regime"], "HIGH_VOL")
        self.assertGreater(high["iv_rank"], 60.0)

        mid = MR.compute_vix_regime(15.0, closes)
        self.assertEqual(mid["regime"], "BALANCED")

        none_v = MR.compute_vix_regime(None, [])
        self.assertEqual(none_v["regime"], "UNAVAILABLE")
        self.assertEqual(none_v["status"], "unavailable")

    def test_parse_nse_events(self):
        raw = [
            {"symbol": "TCS", "company": "Tata Consultancy Services", "date": "25-Apr-2026", "purpose": "Financial Results", "bm_desc": "Q4 audited results"},
            {"symbol": "OLDCO", "company": "Old Co", "date": "01-Jan-2025", "purpose": "Financial Results", "bm_desc": "Past"},
            {"symbol": "INFY", "company": "Infosys", "date": "28-Apr-2026", "purpose": "Dividend", "bm_desc": "Final dividend"},
        ]
        parsed = MR.parse_nse_events(raw, today_iso="2026-04-20", fno_syms={"TCS", "INFY", "OLDCO"})
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["sym"], "TCS")
        self.assertEqual(parsed[0]["category"], "Results")
        self.assertEqual(parsed[1]["category"], "Dividend")


class TestTelegramAlerts(unittest.TestCase):
    def test_redact_masks_telegram_token(self):
        s = "failed calling endpoint bot123456789:AAH_SecretToken_9999/sendMessage"
        red = AL.redact(s)
        self.assertNotIn("AAH_SecretToken_9999", red)
        self.assertIn("[redacted]", red)

    def test_send_telegram_unconfigured(self):
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""}):
            self.assertFalse(AL.telegram_configured())
            res = AL.send_telegram("hello")
            self.assertFalse(res["ok"])
            self.assertFalse(res["configured"])
            self.assertIn("TELEGRAM_BOT_TOKEN", res["error"])


class TestUpgradeRoutes(unittest.TestCase):
    def _dispatch(self, method, path, body=b"", headers=None):
        h = app.Handler.__new__(app.Handler)
        h.path = path
        h.command = method
        h.request_version = "HTTP/1.1"
        h.headers = dict(headers or {})
        if body and "Content-Length" not in h.headers:
            h.headers["Content-Length"] = str(len(body))
        h.rfile = io.BytesIO(body)
        h.wfile = io.BytesIO()
        h.client_address = ("127.0.0.1", 0)
        h.close_connection = False
        sent = {"code": None, "headers": {}}

        def _send_response(code, message=None):
            sent["code"] = code

        def _send_header(key, value):
            sent["headers"].setdefault(key, []).append(value)

        def _end_headers():
            pass

        h.send_response = _send_response
        h.send_header = _send_header
        h.end_headers = _end_headers
        h.log_message = lambda *a, **kw: None
        if method == "GET":
            h.do_GET()
        else:
            h.do_POST()
        return sent["code"], h.wfile.getvalue().decode("utf-8", errors="replace")

    def test_static_pages_exist_and_contain_expected_markers(self):
        web = Path(app.__file__).resolve().parent / "web"
        for fname, needle in [
            ("charts.html", "Multi-Chart Cockpit"),
            ("fii.html", "FII / DII"),
            ("scanner.html", "Live F&amp;O Intraday Scanner"),
            ("indicators.js", "BMLIndicators"),
        ]:
            body = (web / fname).read_text(encoding="utf-8")
            self.assertIn(needle, body, fname)

    def test_api_endpoints_return_valid_json(self):
        with mock.patch.object(OIT, "series", return_value={"sym": "NIFTY", "count": 0, "points": []}):
            code, body = self._dispatch("GET", "/api/oi/intraday?sym=NIFTY")
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(body)["sym"], "NIFTY")

        with mock.patch.object(FII, "payload", return_value={"status": "unavailable", "cash": None, "history": []}):
            code, body = self._dispatch("GET", "/api/fii-dii")
            self.assertEqual(code, 200)
            self.assertIn("status", json.loads(body))

        with mock.patch.object(SCN, "scan", return_value={"filter": "orb", "rows": [], "counts": {}}):
            code, body = self._dispatch("GET", "/api/scanner?filter=orb")
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(body)["filter"], "orb")

        with mock.patch.object(MR, "payload", return_value={"vix": {"regime": "BALANCED"}, "events": []}):
            code, body = self._dispatch("GET", "/api/macro-radar")
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(body)["vix"]["regime"], "BALANCED")

        code, body = self._dispatch("GET", "/api/alerts/telegram/status")
        self.assertEqual(code, 200)
        self.assertIn("configured", json.loads(body))

    def test_telegram_test_requires_same_origin(self):
        code, _ = self._dispatch(
            "POST",
            "/api/alerts/telegram/test",
            body=b"{}",
            headers={"Content-Type": "application/json", "Origin": "null", "Host": "127.0.0.1:8787"},
        )
        self.assertEqual(code, 403)


if __name__ == "__main__":
    unittest.main()
