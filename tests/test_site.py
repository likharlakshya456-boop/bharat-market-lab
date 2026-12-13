import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import contact as SITE


class ContactValidationTests(unittest.TestCase):
    def setUp(self):
        SITE.reset_limits()
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "msgs.jsonl"

    def tearDown(self):
        self.dir.cleanup()

    def test_rejects_missing_fields(self):
        res = SITE.submit({}, ip="1.1.1.1", path=self.path)
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["errors"]), 3)
        self.assertFalse(self.path.exists())

    def test_rejects_bad_email(self):
        for bad in ("nope", "a@b", "a b@c.com", "@x.com"):
            res = SITE.submit({"name": "A", "email": bad, "message": "hello there"}, ip="1.1.1.1", path=self.path)
            self.assertFalse(res["ok"], bad)

    def test_rejects_short_message(self):
        res = SITE.submit({"name": "A", "email": "a@b.com", "message": "hi"}, ip="1.1.1.1", path=self.path)
        self.assertFalse(res["ok"])

    def test_stores_valid_message(self):
        res = SITE.submit({"name": " Test  User ", "email": " U@Example.com ",
                           "message": "The PCR on Option Lab looked stale at 10:05 IST."},
                          ip="2.2.2.2", path=self.path,
                          now=datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc))
        self.assertTrue(res["ok"])
        self.assertTrue(res["stored"])
        self.assertIn("not configured", res["delivery"])
        rows = [json.loads(x) for x in self.path.read_text().splitlines()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Test  User")
        self.assertEqual(rows[0]["email"], "U@Example.com")
        self.assertEqual(rows[0]["ip"], "2.2.2.2")
        self.assertTrue(rows[0]["time"].startswith("2026-12-14T09:00"))

    def test_control_characters_stripped(self):
        res = SITE.submit({"name": "A\x00B", "email": "a@b.com", "message": "hello\x07 world"},
                          ip="3.3.3.3", path=self.path)
        self.assertTrue(res["ok"])
        row = json.loads(self.path.read_text().splitlines()[0])
        self.assertEqual(row["name"], "AB")
        self.assertEqual(row["message"], "hello world")

    def test_long_message_capped(self):
        res = SITE.submit({"name": "A", "email": "a@b.com", "message": "x" * 9000},
                          ip="3.3.3.3", path=self.path)
        self.assertFalse(res["ok"])  # over the limit is an error, not silent truncation
        res = SITE.submit({"name": "A", "email": "a@b.com", "message": "y" * 4000},
                          ip="3.3.3.3", path=self.path)
        self.assertTrue(res["ok"])
        row = json.loads(self.path.read_text().splitlines()[0])
        self.assertEqual(len(row["message"]), 4000)

    def test_rate_limit(self):
        SITE.reset_limits()
        ok = 0
        for _ in range(SITE.RATE_LIMIT):
            r = SITE.submit({"name": "A", "email": "a@b.com", "message": "hello there"},
                            ip="9.9.9.9", path=self.path)
            ok += 1 if r["ok"] else 0
        self.assertEqual(ok, SITE.RATE_LIMIT)
        blocked = SITE.submit({"name": "A", "email": "a@b.com", "message": "hello again"},
                              ip="9.9.9.9", path=self.path)
        self.assertFalse(blocked["ok"])
        self.assertIn("Too many", blocked["errors"][0])
        # another IP is unaffected
        other = SITE.submit({"name": "B", "email": "b@c.com", "message": "hello there"},
                            ip="8.8.8.8", path=self.path)
        self.assertTrue(other["ok"])

    def test_email_delivery_reported(self):
        sent = {}

        def fake_send(subject, text):
            sent["subject"] = subject
            sent["text"] = text
            return {"ok": True, "via": "smtp"}

        res = SITE.submit({"name": "A", "email": "a@b.com", "message": "hello there"},
                          ip="4.4.4.4", path=self.path, send=fake_send)
        self.assertTrue(res["ok"])
        self.assertEqual(res["delivery"], "emailed via smtp")
        self.assertIn("a@b.com", sent["text"])

    def test_email_failure_still_stored(self):
        def boom(subject, text):
            raise RuntimeError("smtp down")

        res = SITE.submit({"name": "A", "email": "a@b.com", "message": "hello there"},
                          ip="5.5.5.5", path=self.path, send=boom)
        self.assertTrue(res["ok"])
        self.assertIn("saved on the server", res["delivery"])
        self.assertEqual(len(self.path.read_text().splitlines()), 1)

    def test_recent_newest_first(self):
        for i in range(3):
            SITE.submit({"name": f"U{i}", "email": "a@b.com", "message": f"message number {i}"},
                        ip=f"7.7.7.{i}", path=self.path)
        rows = SITE.recent(limit=10, path=self.path)
        self.assertEqual([r["name"] for r in rows], ["U2", "U1", "U0"])

    def test_recent_missing_file(self):
        self.assertEqual(SITE.recent(path=Path(self.dir.name) / "none.jsonl"), [])


class SitePageTests(unittest.TestCase):
    """The marketing pages must exist and reference the shared chrome + motion."""

    WEB = Path(__file__).resolve().parent.parent / "web"

    def test_pages_exist_with_chrome(self):
        for name in ("landing", "features", "tour", "automation", "about", "contact"):
            p = self.WEB / f"{name}.html"
            self.assertTrue(p.exists(), f"{name}.html missing")
            text = p.read_text()
            self.assertIn("motion.css", text, f"{name}: no motion css")
            self.assertTrue("<footer" in text or 'id="site-footer"' in text, f"{name}: no footer")

    def test_new_pages_use_shared_site_assets(self):
        for name in ("features", "tour", "automation", "about", "contact"):
            text = (self.WEB / f"{name}.html").read_text()
            self.assertIn('id="site-header"', text, f"{name}: no header slot")
            self.assertIn("/site.js", text, f"{name}: site.js not loaded")
            self.assertIn("/palette.css", text, f"{name}: palette not linked")

    def test_landing_uses_the_project_palette(self):
        text = (self.WEB / "landing.html").read_text()
        self.assertIn("/palette.css", text)
        palette = (self.WEB / "palette.css").read_text()
        for token in ("--indigo: #4F46E5", "--green: #0B8A4B", "--red: #DC2645",
                      "--amber: #D97706", "--bg: #F5F7FB"):
            self.assertIn(token, palette)
        # data colour must be semantic, not a second decorative theme
        for helper in (".up {", ".down {", ".flat {"):
            self.assertIn(helper, palette)

    def test_shots_referenced_exist(self):
        text = (self.WEB / "tour.html").read_text()
        for f in ("home", "smart", "intraday", "option", "sector", "global", "lab", "control"):
            self.assertIn(f"/shots/{f}.jpg", text)
            self.assertTrue((self.WEB / "shots" / f"{f}.jpg").exists())


if __name__ == "__main__":
    unittest.main()
