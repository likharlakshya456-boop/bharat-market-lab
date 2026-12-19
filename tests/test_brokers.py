import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sm import brokers as BR

ORDER = {"symbol": "RELIANCE", "side": "BUY", "kind": "EQ", "quantity": 1,
         "order_type": "MARKET", "product": "DELIVERY"}


class BrokerGateTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.audit = Path(self.tmp.name) / "audit.jsonl"
        self.sessions = Path(self.tmp.name) / "sessions.json"
        self.patches = [
            mock.patch.object(BR, "AUDIT_FILE", self.audit),
            mock.patch.object(BR, "SESSIONS_FILE", self.sessions),
        ]
        for p in self.patches:
            p.start()
        self.envpatch = mock.patch.dict(os.environ, {}, clear=True)
        self.envpatch.start()

    def tearDown(self):
        self.envpatch.stop()
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def audit_rows(self):
        if not self.audit.exists():
            return []
        return [json.loads(l) for l in self.audit.read_text().splitlines() if l.strip()]


class TestLiveGate(BrokerGateTestCase):
    def test_mode_zero_refuses_and_audits(self):
        os.environ["BML_LIVE_TRADING"] = "0"
        with mock.patch.object(BR.DHAN, "place", return_value={"order_id": "1"}) as m:
            with self.assertRaises(BR.LiveDisabled):
                BR.place("dhan", ORDER)
            m.assert_not_called()
        rows = self.audit_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["result"], "error")

    def test_mode_two_requires_typed_confirm(self):
        os.environ["BML_LIVE_TRADING"] = "2"
        with mock.patch.object(BR.DHAN, "place", return_value={"order_id": "9", "status": "submitted"}):
            with self.assertRaises(BR.ConfirmRequired):
                BR.place("dhan", ORDER)
            with self.assertRaises(BR.ConfirmRequired):
                BR.place("dhan", ORDER, confirm="yes")
            out = BR.place("dhan", ORDER, confirm="PLACE LIVE ORDER")
        self.assertTrue(out["ok"])
        self.assertEqual(out["order_id"], "9")
        self.assertEqual(out["mode_label"], "typed-confirm")

    def test_mode_one_places_with_checkbox_flow(self):
        os.environ["BML_LIVE_TRADING"] = "1"
        with mock.patch.object(BR.DHAN, "place", return_value={"order_id": "5", "status": "submitted"}):
            out = BR.place("dhan", ORDER)
        self.assertEqual(out["mode"], 1)
        rows = self.audit_rows()
        self.assertEqual(rows[-1]["result"], "placed")
        # Audit stores the normalized order (no credentials, ever).
        self.assertEqual(rows[-1]["order"],
                         {"symbol": "RELIANCE", "side": "BUY", "kind": "EQ", "exchange": "NSE",
                          "quantity": 1, "order_type": "MARKET", "product": "delivery",
                          "price": 0.0, "trigger_price": 0.0, "strike": 0.0, "option_type": ""})

    def test_unknown_broker_and_validation(self):
        os.environ["BML_LIVE_TRADING"] = "1"
        with self.assertRaises(BR.BrokerError):
            BR.place("nope", ORDER)
        with self.assertRaises(ValueError):
            BR.place("dhan", {**ORDER, "quantity": 0})
        with self.assertRaises(ValueError):
            BR.place("dhan", {**ORDER, "side": "HOLD"})
        with self.assertRaises(ValueError):
            BR.place("dhan", {**ORDER, "order_type": "LIMIT"})  # no price
        with self.assertRaises(ValueError):
            BR.place("dhan", {"symbol": "NIFTY", "kind": "OPT", "quantity": 50,
                              "order_type": "MARKET"})  # no expiry/strike/type


class TestValidate(unittest.TestCase):
    def test_normalizes_short_and_product_aliases(self):
        o = BR.validate_order({"symbol": "reliance", "side": "SHORT", "quantity": "10",
                               "order_type": "STOPLOSS_MARKET", "product": "MIS",
                               "trigger_price": 99.5})
        self.assertEqual(o["symbol"], "RELIANCE")
        self.assertEqual(o["side"], "SELL")
        self.assertEqual(o["order_type"], "SLM")
        self.assertEqual(o["product"], "intraday")
        self.assertEqual(o["price"], 0.0)

    def test_lot_check(self):
        BR._check_lot(50, 50)
        BR._check_lot(100, 50)
        with self.assertRaises(ValueError):
            BR._check_lot(40, 50)


class TestAdapters(BrokerGateTestCase):
    def test_dhan_place_payload(self):
        os.environ.update({"DHAN_CLIENT_ID": "cid", "DHAN_ACCESS_TOKEN": "tok"})
        seen = {}

        def fake(mod, method, url, headers=None, body=None, form=None, timeout=15):
            seen.update(method=method, url=url, headers=headers, body=body)
            return {"orderId": "D123", "orderStatus": "PENDING"}

        with mock.patch.object(BR, "_dhan_resolve", return_value=("1333", "NSE_EQ", None)), \
                mock.patch.object(BR, "_http_json", fake):
            out = BR.DHAN.place(BR.validate_order(ORDER))
        self.assertEqual(out["order_id"], "D123")
        self.assertEqual(seen["url"], "https://api.dhan.co/v2/orders")
        self.assertEqual(seen["body"]["securityId"], "1333")
        self.assertEqual(seen["body"]["exchangeSegment"], "NSE_EQ")
        self.assertEqual(seen["body"]["productType"], "CNC")
        self.assertEqual(seen["body"]["quantity"], 1)
        self.assertEqual(seen["headers"]["client-id"], "cid")

    def test_kite_tradingsymbol_and_headers(self):
        os.environ.update({"KITE_API_KEY": "key123"})
        BR._save_session("kite", {"access_token": "tok123"})
        seen = {}

        def fake(mod, method, url, headers=None, body=None, form=None, timeout=15):
            seen.update(url=url, headers=headers, form=form)
            return {"data": {"order_id": "K9"}}

        opt = BR.validate_order({"symbol": "NIFTY", "kind": "OPT", "quantity": 75,
                                 "order_type": "MARKET", "product": "INTRADAY",
                                 "expiry": "2026-12-24", "strike": 25700, "option_type": "CE"})
        with mock.patch.object(BR, "_http_json", fake):
            out = BR.KITE.place(opt)
        self.assertEqual(out["order_id"], "K9")
        self.assertEqual(seen["form"]["tradingsymbol"], "NIFTY24DEC2625700CE")
        self.assertEqual(seen["form"]["exchange"], "NFO")
        self.assertEqual(seen["form"]["product"], "MIS")
        self.assertEqual(seen["headers"]["X-KyToken"], "key123:tok123")

    def test_upstox_place_uses_resolved_key(self):
        os.environ["UPSTOX_ACCESS_TOKEN"] = "utok"
        seen = {}

        def fake(mod, method, url, headers=None, body=None, form=None, timeout=15):
            seen.update(url=url, body=body, headers=headers)
            return {"data": {"order_id": "U7"}}

        with mock.patch.object(BR, "_upstox_key", return_value=("NSE_EQ|INE002A01018", None, "NSE_EQ")), \
                mock.patch.object(BR, "_http_json", fake):
            out = BR.UPSTOX.place(BR.validate_order(ORDER))
        self.assertEqual(out["order_id"], "U7")
        self.assertEqual(seen["body"]["instrumentKey"], "NSE_EQ|INE002A01018")
        self.assertEqual(seen["body"]["product"], "D")
        self.assertEqual(seen["headers"]["Authorization"], "Bearer utok")

    def test_angel_totp_rfc_vector(self):
        # RFC 4226/6238: secret ASCII "12345678901234567890", counter=1 (t=59s) -> 287082
        secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        self.assertEqual(BR._totp(secret, at=59), "287082")

    def test_angel_place_payload(self):
        os.environ.update({"ANGEL_API_KEY": "akey", "ANGEL_PUBLIC_IP": "203.0.113.7"})
        BR._save_session("angel", {"jwt": "jwt123"})
        seen = {}

        def fake(mod, method, url, headers=None, body=None, form=None, timeout=15):
            seen.update(url=url, body=body, headers=headers)
            return {"data": {"orderid": "A3"}}

        with mock.patch.object(BR, "_angel_token", return_value=("1333", None)), \
                mock.patch.object(BR, "_http_json", fake):
            out = BR.ANGEL.place(BR.validate_order(ORDER))
        self.assertEqual(out["order_id"], "A3")
        self.assertEqual(seen["body"]["symboltoken"], "1333")
        self.assertEqual(seen["body"]["producttype"], "DELIVERY")
        self.assertEqual(seen["body"]["ordertype"], "MARKET")
        self.assertEqual(seen["headers"]["X-ClientPublicIP"], "203.0.113.7")


class TestStatusAll(BrokerGateTestCase):
    def test_status_lists_all_brokers_unconfigured_without_secrets(self):
        st = BR.status_all()
        self.assertEqual(st["live_mode"], 0)
        ids = [b["id"] for b in st["brokers"]]
        self.assertEqual(ids, ["dhan", "kite", "upstox", "angel"])
        for b in st["brokers"]:
            self.assertFalse(b["configured"])
            self.assertTrue(b["missing"])
        blob = json.dumps(st)
        self.assertNotIn("tok", blob)


if __name__ == "__main__":
    unittest.main()
