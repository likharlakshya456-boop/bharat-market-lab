import unittest
from pathlib import Path

from sm import news_sentiment as NS

DATA = Path(__file__).resolve().parent.parent / "data" / "classification.json"


def item(title):
    return NS.analyse_item({"title": title, "source": "test", "time": "", "link": ""})


class TestScoring(unittest.TestCase):
    def test_clear_positive(self):
        r = item("Infosys shares surge 5% after strong results")
        self.assertEqual(r["sentiment"], "positive")

    def test_clear_negative(self):
        r = item("Company shares plunge 8% after fraud probe and downgrade")
        self.assertEqual(r["sentiment"], "negative")
        self.assertLess(r["score"], 0)

    def test_neutral_when_nothing_matches(self):
        r = item("Board meeting scheduled for next week")
        self.assertEqual(r["sentiment"], "neutral")
        self.assertEqual(r["score"], 0.0)

    def test_negation_flips_sign(self):
        plain = item("Shares fall 3%")
        negated = item("Shares do not fall 3%")
        self.assertLess(plain["score"], 0)
        self.assertGreater(negated["score"], 0)

    def test_intensifier_increases_magnitude(self):
        plain = item("Shares surge")
        strong = item("Shares surge sharply")
        self.assertGreaterEqual(strong["score"], plain["score"])

    def test_question_is_neutral(self):
        r = item("Will the Sensex crash tomorrow?")
        self.assertEqual(r["sentiment"], "neutral")
        self.assertTrue(r["question"])

    def test_market_direction_phrases(self):
        self.assertEqual(item("Sensex ends higher, Nifty gains 200 points")["sentiment"], "positive")
        self.assertEqual(item("Sensex ends lower, Nifty falls 200 points")["sentiment"], "negative")


@unittest.skipUnless(DATA.exists(), "classification cache missing")
class TestEntities(unittest.TestCase):
    def test_company_and_sector_tagged(self):
        r = item("Reliance Industries beats estimates as profit rises")
        stocks = [e for e in r["for"] if e["kind"] == "stock"]
        self.assertTrue(any(e["symbol"] == "RELIANCE" for e in stocks))
        self.assertTrue(any(e["kind"] == "sector" for e in r["for"]))
        self.assertEqual(stocks[0]["direction"], "positive")

    def test_alias_resolves(self):
        r = item("Infosys plunges after weak guidance")
        syms = [e["symbol"] for e in r["for"] if e["kind"] == "stock"]
        self.assertIn("INFY", syms)

    def test_always_has_a_subject(self):
        r = item("Markets closed for a holiday")
        self.assertTrue(r["for"])
        self.assertEqual(r["for"][0]["kind"], "market")


class TestIndiaImpact(unittest.TestCase):
    def test_crude_up_is_bad_for_india(self):
        r = item("Crude oil surges 4% as OPEC cuts output")
        self.assertEqual(r["sentiment"], "positive")     # oil itself went up
        self.assertEqual(r["india"], "negative")         # India is an importer
        self.assertTrue(any(e["kind"] == "macro" and e["name"] == "Crude oil" for e in r["for"]))

    def test_rupee_weakness_is_bad_for_india(self):
        r = item("Rupee weakens 20 paise against the dollar")
        self.assertEqual(r["india"], "negative")

    def test_rate_cut_is_good_for_india(self):
        r = item("RBI cuts repo rate by 25 bps, banks rally")
        self.assertEqual(r["sentiment"], "positive")
        self.assertEqual(r["india"], "positive")
        self.assertTrue(any(e["kind"] == "macro" and e["name"] == "Interest rates" for e in r["for"]))

    def test_fed_hike_is_bad_for_india(self):
        r = item("Fed signals another rate hike, FII outflows accelerate")
        self.assertEqual(r["india"], "negative")


class TestAggregate(unittest.TestCase):
    def test_summary_counts_add_up(self):
        items = [
            {"title": "Infosys surges after strong results", "time": "1"},
            {"title": "Company plunges after fraud probe", "time": "2"},
            {"title": "Board meeting next week", "time": "3"},
            {"title": "Crude oil surges 4%", "time": "4"},
        ]
        out = NS.analyse(items)
        s = out["summary"]
        self.assertEqual(s["total"], 4)
        self.assertEqual(s["positive"] + s["negative"] + s["neutral"], 4)
        self.assertEqual(len(out["items"]), 4)
        self.assertIn("india", s)
        self.assertIsInstance(s["sectors"], list)

    def test_net_is_bounded(self):
        items = [{"title": "shares surge record high beats estimates upgrade", "time": str(i)}
                 for i in range(20)]
        s = NS.analyse(items)["summary"]
        self.assertLessEqual(abs(s["net"]), 100.0)
        self.assertEqual(s["label"], "POSITIVE")

    def test_empty_input_is_safe(self):
        out = NS.analyse([])
        self.assertEqual(out["summary"]["total"], 0)
        self.assertEqual(out["items"], [])


if __name__ == "__main__":
    unittest.main()
