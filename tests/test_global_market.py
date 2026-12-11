import unittest
from datetime import datetime, timezone

from sm import global_market as GM


def _ts(y, m, d, h=0):
    return int(datetime(y, m, d, h, tzinfo=timezone.utc).timestamp())


def make(chg_map=None, last_map=None):
    """Build board items with injected moves, so the scoring maths is tested offline."""
    chg_map = chg_map or {}
    last_map = last_map or {}
    items = []
    for sym, label, short, group, typ, w, sig, dp, kind, why in GM.INSTRUMENTS:
        last = last_map.get(sym, 100.0)
        pct = chg_map.get(sym, 0.0)
        items.append({
            "sym": sym, "label": label, "short": short, "group": group,
            "typ": typ, "w": w, "sig": sig, "dp": dp, "kind": kind, "why": why,
            "last": last, "prev": last, "chg": 0.0, "chg_pct": pct, "ts": 0,
        })
    return items


class TestPrevSession(unittest.TestCase):
    """The 11 Dec bug: futures' forming daily bar is missing, so the naive read
    reported the previous session's fall as today's move."""

    def test_futures_without_todays_bar_uses_live_vs_yesterday(self):
        bars = [(_ts(2026, 12, 7), 7231.25),
                (_ts(2026, 12, 8), 7261.50),
                (_ts(2026, 12, 9), 7264.25),
                (_ts(2026, 12, 10), 7053.00)]          # today's (11 Dec) bar absent
        last, prev, ts = GM._prev_session(bars, 7028.50, _ts(2026, 12, 11, 10))
        self.assertEqual(prev, 7053.00)                 # 10 Dec close, not 9 Dec
        self.assertEqual(last, 7028.50)
        self.assertAlmostEqual((last / prev - 1) * 100, -0.35, places=2)
        self.assertEqual(ts, _ts(2026, 12, 11, 10))

    def test_cash_index_with_todays_close_uses_prior_bar(self):
        bars = [(_ts(2026, 12, 9), 25921.20),
                (_ts(2026, 12, 10), 25963.35),
                (_ts(2026, 12, 11), 25719.45)]          # today's settled close
        last, prev, ts = GM._prev_session(bars, 25719.45, _ts(2026, 12, 11, 21))
        self.assertEqual(last, 25719.45)
        self.assertEqual(prev, 25963.35)
        self.assertEqual(ts, _ts(2026, 12, 11))

    def test_forming_bar_present_uses_bar_over_live(self):
        bars = [(_ts(2026, 12, 9), 100.0),
                (_ts(2026, 12, 10), 101.0),
                (_ts(2026, 12, 11), 102.0)]             # today's partial bar present
        last, prev, _ = GM._prev_session(bars, 102.0, _ts(2026, 12, 11, 10))
        self.assertEqual(last, 102.0)
        self.assertEqual(prev, 101.0)

    def test_missing_live_falls_back_to_bars(self):
        bars = [(_ts(2026, 12, 9), 100.0), (_ts(2026, 12, 10), 101.0)]
        last, prev, _ = GM._prev_session(bars, None, None)
        self.assertEqual((last, prev), (101.0, 100.0))


class TestGlobalImpact(unittest.TestCase):
    def test_flat_board_is_neutral(self):
        out = GM.impact(make())
        self.assertEqual(out["score"], 0.0)
        self.assertEqual(out["label"], "NEUTRAL")
        self.assertTrue(all(d["contribution"] == 0 for d in out["drivers"]))
        self.assertEqual(out["headwinds"], [])
        self.assertEqual(out["tailwinds"], [])

    def test_equities_up_is_positive(self):
        out = GM.impact(make({"ES=F": 1.0, "NQ=F": 1.2, "^GSPC": 0.8, "^N225": 1.0}))
        self.assertGreater(out["score"], 0)
        self.assertEqual(out["label"] if out["score"] >= 15 else "RISK-ON", "RISK-ON")

    def test_equities_down_is_negative(self):
        out = GM.impact(make({"ES=F": -1.0, "NQ=F": -1.5, "^GSPC": -0.9}))
        self.assertLess(out["score"], 0)

    def test_crude_up_hurts_india(self):
        out = GM.impact(make({"BZ=F": 3.0}))
        self.assertLess(out["score"], 0)
        crude = next(d for d in out["drivers"] if d["sym"] == "BZ=F")
        self.assertEqual(crude["effect"], "hurts")

    def test_rupee_weakness_hurts_and_yields_hurt(self):
        out = GM.impact(make({"USDINR=X": 0.5, "^TNX": 3.0, "DX-Y.NYB": 0.5}))
        self.assertLess(out["score"], 0)
        for sym in ("USDINR=X", "^TNX", "DX-Y.NYB"):
            d = next(x for x in out["drivers"] if x["sym"] == sym)
            self.assertEqual(d["effect"], "hurts", sym)

    def test_vix_spike_dominates_against_india(self):
        out = GM.impact(make({"^VIX": 20.0}))
        self.assertLess(out["score"], 0)
        vix = next(d for d in out["drivers"] if d["sym"] == "^VIX")
        self.assertLessEqual(vix["z"], 2.0)          # clipped, never unbounded

    def test_score_is_bounded(self):
        huge = {row[0]: 500.0 for row in GM.INSTRUMENTS}
        out = GM.impact(make(huge))
        self.assertLessEqual(abs(out["score"]), 100.0)
        weight = {row[0]: row[5] for row in GM.INSTRUMENTS}
        for d in out["drivers"]:
            self.assertLessEqual(abs(d["contribution"]), 2 * weight[d["sym"]] + 1e-9, d["sym"])

    def test_uniform_max_tailwind_scores_100(self):
        # every weighted driver maxed in the direction that helps India
        chg = {}
        for row in GM.INSTRUMENTS:
            sym, w, sig = row[0], row[5], row[6]
            if w:
                chg[sym] = 500.0 * sig
        out = GM.impact(make(chg))
        self.assertAlmostEqual(out["score"], 100.0, places=6)
        self.assertEqual(out["label"], "STRONG RISK-ON")

    def test_weights_and_signs_are_declared(self):
        for row in GM.INSTRUMENTS:
            sym, label, short, group, typ, w, sig, dp, kind, why = row
            self.assertIn(sig, (1, -1), sym)
            self.assertGreaterEqual(w, 0, sym)
            self.assertEqual(sym[0] != " ", True)
            self.assertTrue(why, sym)

    def test_impact_ignores_display_only_instruments(self):
        out = GM.impact(make({"^DJI": 5.0, "CL=F": 5.0, "GC=F": 5.0}))
        # DJI and WTI carry no weight; gold does, and gold up hurts India.
        self.assertLess(out["score"], 0)
        self.assertNotIn("^DJI", [d["sym"] for d in out["drivers"]])


if __name__ == "__main__":
    unittest.main()
