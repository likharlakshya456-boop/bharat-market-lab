import unittest
from unittest import mock

import engines.options_engine as OE
from engines.options_engine import bs_greeks, select_contract, evaluate_option_trade


def _oc(**over):
    """Minimal fresh option-chain dict shaped like sm.option_chain.fetch()."""
    row = {
        "strike": 25000, "ce_ltp": 145.0, "ce_oi": 250000, "ce_iv": 13.5,
        "ce_below_intrinsic": False, "ce_intrinsic": 0.0, "ce_ltp_raw": 145.0,
        "pe_ltp": 135.0, "pe_oi": 260000, "pe_iv": 14.5,
        "pe_below_intrinsic": False, "pe_intrinsic": 0.0, "pe_ltp_raw": 135.0,
    }
    base = {
        "sym": "NIFTY", "spot": 25000.0, "atm": 25000,
        "chain": [row],
        "snapshot_status": "fresh", "spot_status": "fresh",
        "snapshot_age_sec": 5, "spot_age_sec": 5,
        "pcr": 1.04, "pcr_scope": "provider_full_chain",
        "max_pain": 25000, "max_pain_scope": "provider_strike_map",
        "support": 24900, "resistance": 25100,
        "expiry": "01-01-2030", "expiry_iso": "2030-01-01",
        "lot_size": 75, "source": "upstox",
    }
    base.update(over)
    return base


class TestOptionsEngine(unittest.TestCase):
    def test_bs_greeks(self):
        g = bs_greeks(25000, 25000, t_years=7 / 365.0, iv=0.15, opt_type="CE")
        self.assertIsNotNone(g["delta"])
        self.assertGreater(g["delta"], 0.45)
        self.assertLess(g["delta"], 0.65)
        self.assertLess(g["theta"], 0)

    def test_bs_greeks_invalid_inputs_are_none_not_zero(self):
        for kwargs in ({"iv": 0.0}, {"iv": -0.1}, {"t_years": 0.0},
                       {"spot": 0.0}, {"strike": 0.0}):
            args = {"spot": 25000, "strike": 25000, "t_years": 7 / 365.0,
                    "r": 0.065, "iv": 0.15, "opt_type": "CE"}
            args.update(kwargs)
            g = bs_greeks(**args)
            self.assertEqual(set(g.values()), {None}, kwargs)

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
        # No provider IV in the row -> None, never a made-up 15% default.
        self.assertIsNone(c["iv"])

    def test_select_contract_passes_through_flags_and_raw(self):
        mock_oc = {
            "atm": 25550,
            "chain": [{
                "strike": 25550, "ce_ltp": 351.90, "ce_oi": 100, "ce_iv": 0.0,
                "ce_below_intrinsic": True, "ce_intrinsic": 381.50,
                "ce_ltp_raw": 351.90,
            }],
        }
        c = select_contract(mock_oc, "CE")
        self.assertEqual(c["iv"], 0.0)            # raw value kept; engine gates plausibility
        self.assertTrue(c["below_intrinsic"])
        self.assertEqual(c["intrinsic"], 381.50)
        self.assertEqual(c["premium_raw"], 351.90)

    def _eval(self, oc, **kw):
        with mock.patch.object(OE.OC, "fetch", return_value=oc):
            return evaluate_option_trade("NIFTY", **kw)

    def test_stale_snapshot_refuses_to_generate_a_setup(self):
        for status in ("stale", "invalid", "unavailable", "unverified"):
            out = self._eval(_oc(snapshot_status=status), direction="CE")
            self.assertEqual(out["execution_mode"], "MANUAL_ONLY")
            self.assertIn("no setup is generated", out["error"])
            self.assertIn(f"option_chain_snapshot_{status}", out["missing_data"])
            self.assertNotIn("quant_score", out)

    def test_stale_spot_refuses_to_generate_a_setup(self):
        out = self._eval(_oc(spot_status="stale"), direction="CE")
        self.assertEqual(out["execution_mode"], "MANUAL_ONLY")
        self.assertIn("Underlying spot is stale", out["error"])
        self.assertEqual(out["missing_data"], ["underlying_spot_stale"])
        self.assertNotIn("quant_score", out)

    def test_closed_official_snapshot_is_allowed_for_review(self):
        out = self._eval(_oc(snapshot_status="closed", spot_status="closed"), direction="CE")
        self.assertNotIn("error", out)
        self.assertEqual(out["snapshot_status"], "closed")
        self.assertEqual(out["spot_status"], "closed")
        self.assertEqual(out["execution_mode"], "MANUAL_ONLY")

    def test_below_intrinsic_contract_is_refused(self):
        row = {
            "strike": 25550, "ce_ltp": 351.90, "ce_oi": 100, "ce_iv": 13.5,
            "ce_below_intrinsic": True, "ce_intrinsic": 381.50, "ce_ltp_raw": 351.90,
        }
        out = self._eval(_oc(spot=25931.50, atm=25550, chain=[row]), direction="CE")
        self.assertEqual(out["execution_mode"], "MANUAL_ONLY")
        self.assertEqual(out["strike"], 25550)
        self.assertIn("below intrinsic", out["error"])
        self.assertEqual(out["premium_raw"], 351.90)
        self.assertEqual(out["missing_data"], ["contract_premium_below_intrinsic"])
        self.assertNotIn("lots", out)

    def test_missing_iv_does_not_assume_15_percent(self):
        row = {
            "strike": 25000, "ce_ltp": 145.0, "ce_oi": 250000, "ce_iv": None,
            "ce_below_intrinsic": False, "ce_intrinsic": 0.0, "ce_ltp_raw": 145.0,
        }
        out = self._eval(_oc(chain=[row]), direction="CE")
        self.assertNotIn("error", out)
        self.assertIsNone(out["greeks"])
        self.assertIsNone(out["iv"])
        self.assertEqual(out["iv_source"], "unavailable")
        self.assertEqual(out["greeks_basis"], "unavailable")
        self.assertIn("iv_unavailable", out["missing_data"])
        self.assertIn("greeks_unavailable", out["missing_data"])
        # No greeks points when volatility is unknown.
        self.assertEqual(out["quant_score"], 100)

    def test_provider_iv_feeds_greeks_and_scores_higher(self):
        out = self._eval(_oc(), direction="CE")
        self.assertNotIn("error", out)
        self.assertEqual(out["iv"], 13.5)
        self.assertEqual(out["iv_source"], "upstox_provider")
        self.assertEqual(out["greeks_basis"], "black_scholes_european_provider_iv")
        self.assertIsNotNone(out["greeks"])
        self.assertGreater(out["greeks"]["delta"], 0.45)
        self.assertEqual(out["quant_score"], 115)
        self.assertNotIn("iv_unavailable", out["missing_data"])
        self.assertEqual(out["missing_data"], ["aggressor_order_flow_unavailable"])

    def test_undefined_pcr_is_reported_missing_and_earns_no_chain_points(self):
        out = self._eval(_oc(pcr=None, pcr_scope=None), direction="CE")
        self.assertNotIn("error", out)
        self.assertIsNone(out["pcr"])
        self.assertIn("pcr_unavailable", out["missing_data"])
        self.assertEqual(out["quant_score"], 100)    # greeks yes, 0 of 15 chain points

    def test_insufficient_capital_returns_missing_data(self):
        out = self._eval(_oc(), direction="CE", capital=1000.0)
        self.assertEqual(out["execution_mode"], "MANUAL_ONLY")
        self.assertIn("position_size_below_one_lot", out["missing_data"])
        self.assertNotIn("quant_score", out)

    def test_fetch_error_is_reported_not_papered_over(self):
        with mock.patch.object(OE.OC, "fetch", return_value={"error": "boom"}):
            out = evaluate_option_trade("NIFTY", direction="CE")
        self.assertEqual(out["execution_mode"], "MANUAL_ONLY")
        self.assertEqual(out["missing_data"], ["option_chain_unavailable"])


if __name__ == "__main__":
    unittest.main()
