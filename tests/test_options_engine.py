import unittest
from engines.options_engine import bs_greeks, select_contract, evaluate_option_trade


class TestOptionsEngine(unittest.TestCase):
    def test_bs_greeks(self):
        g = bs_greeks(25000, 25000, t_years=7 / 365.0, iv=0.15, opt_type="CE")
        self.assertIsNotNone(g["delta"])
        self.assertGreater(g["delta"], 0.45)
        self.assertLess(g["delta"], 0.65)
        self.assertLess(g["theta"], 0)

    def test_select_contract(self):
        mock_oc = {
            "atm": 25000,
            "chain": [
                {"strike": 24900, "ce_ltp": 210, "ce_oi": 100000, "pe_ltp": 90, "pe_oi": 200000},
                {"strike": 25000, "ce_ltp": 145, "ce_oi": 250000, "pe_ltp": 135, "pe_oi": 260000},
            ],
        }
        c = select_contract(mock_oc, "CE")
        self.assertEqual(c["strike"], 25000)
        self.assertEqual(c["premium"], 145.0)


if __name__ == "__main__":
    unittest.main()
