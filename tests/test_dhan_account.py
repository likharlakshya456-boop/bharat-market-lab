import unittest

from sm import dhan_feed as DF


class TestDhanAccount(unittest.TestCase):
    def setUp(self):
        DF._ACCT_CACHE.update(at=0.0, data=None)
        self.real = DF._get
        DF._load_env = lambda: None
        import os
        os.environ["DHAN_CLIENT_ID"] = "1112374995"
        os.environ["DHAN_ACCESS_TOKEN"] = "test-token"

    def tearDown(self):
        DF._get = self.real
        DF._ACCT_CACHE.update(at=0.0, data=None)

    def _fake(self, path):
        if path == "/fundlimit":
            return {"availabelBalance": 2749.58, "sodLimit": 2749.58, "collateralAmount": 0.0,
                    "utilizedAmount": 0.0, "withdrawableBalance": 2749.58}
        if path == "/positions":
            return [
                {"tradingSymbol": "KOLTEPATIL", "exchangeSegment": "NSE_EQ", "productType": "INTRADAY",
                 "netQty": 21, "buyAvg": 518.85, "sellAvg": 525.0, "lastTradedPrice": 0,
                 "realizedProfit": 129.15, "unrealizedProfit": 0.0},
                {"tradingSymbol": "CLOSEDONE", "netQty": 0, "realizedProfit": 50.0},
            ]
        if path == "/orders":
            return [{"orderId": "1", "tradingSymbol": "KOLTEPATIL", "transactionType": "SELL",
                     "quantity": 21, "filledQty": 21, "price": 0, "averagePrice": 525.0,
                     "orderStatus": "TRADED", "orderType": "MARKET", "createTime": "2026-12-10T10:00:00"}]
        raise AssertionError(path)

    def test_account_sums_realised_and_skips_flat(self):
        DF._get = self._fake
        a = DF.account(force=True)
        self.assertTrue(a["connected"])
        self.assertEqual(a["funds"]["available"], 2749.58)
        self.assertEqual(len(a["positions"]), 1)          # flat position dropped
        self.assertEqual(a["positions"][0]["qty"], 21)
        self.assertEqual(a["summary"]["realised"], 179.15)   # closed rows still count
        self.assertEqual(a["summary"]["closed_positions"], 1)
        self.assertEqual(a["summary"]["open_positions"], 1)
        self.assertEqual(a["summary"]["pending_orders"], 0)
        self.assertTrue(a["manual_only"])

    def test_account_handles_broker_error(self):
        def boom(path):
            raise RuntimeError("HTTP 401")
        DF._get = boom
        a = DF.account(force=True)
        self.assertFalse(a["connected"])
        self.assertIn("funds", a["errors"])

    def test_account_is_cached(self):
        calls = {"n": 0}

        def counting(path):
            calls["n"] += 1
            return self._fake(path)
        DF._get = counting
        DF.account(force=True)
        n = calls["n"]
        DF.account()
        self.assertEqual(calls["n"], n)


if __name__ == "__main__":
    unittest.main()
