"""UI state rules: an unavailable feed never asserts a market session.

These are structural checks over the terminal source; the behavioural
evidence (browser: MARKET OPEN when healthy, DATA RETRYING when /api is
blocked) is recorded in the task report.
"""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


class TerminalStateTests(unittest.TestCase):
    def test_unknown_session_is_not_reported_as_closed(self):
        src = (WEB / "terminal.html").read_text()
        self.assertNotIn('data.market || "closed"', src)
        self.assertIn('["open", "pre-open", "closed"].includes(data.market)', src)
        self.assertIn("SESSION UNKNOWN · NO FEED", src)

    def test_json_error_envelope_is_not_treated_as_data(self):
        src = (WEB / "terminal.html").read_text()
        self.assertIn('if (!res.ok) throw new Error("live " + res.status)', src)
        self.assertIn("r.ok ? r.json() : null", src)

    def test_failed_feed_clears_loading_placeholders(self):
        src = (WEB / "terminal.html").read_text()
        self.assertIn("FEED UNAVAILABLE · RETRYING", src)
        self.assertIn("unavailable · retrying", src)
        self.assertIn("Live signal feed unavailable — no values are substituted.", src)
        self.assertIn("No setups can be evaluated while the feed is unavailable.", src)

    def test_terminal_mirror_is_identical(self):
        self.assertEqual((WEB / "terminal.html").read_text(), (WEB / "index.html").read_text())

    def test_landing_never_labels_failed_board_as_live(self):
        src = (WEB / "landing.html").read_text()
        self.assertIn("FEED OFFLINE", src)
        self.assertIn("feed offline", src)
        # the pulsing dot only applies to the .live class, set solely when the
        # feed is open and fresh -- static markup must not carry it
        self.assertNotIn('<span class="pill live"', src)
        self.assertNotIn('<div class="state open"', src)

    def test_marketing_copy_does_not_promise_never_stale(self):
        for name in ("landing.html", "features.html"):
            src = (WEB / name).read_text()
            self.assertNotIn("never go stale", src, name)
            self.assertNotIn("in real time", src, name)


if __name__ == "__main__":
    unittest.main()
