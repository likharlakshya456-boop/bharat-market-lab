import io
import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch

import app

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
PUB = ROOT / "publish_bundle"


class _FakeHandler(app.Handler):
    """In-memory Handler subclass for testing do_GET without binding sockets."""

    def __init__(self, path):
        self.path = path
        self.headers = {}
        self.rfile = io.BytesIO()
        self.wfile = io.BytesIO()
        self.status_code = None
        self.resp_headers = {}
        self.directory = str(WEB)
        self.close_connection = False

    def send_response(self, code, message=None):
        self.status_code = code

    def send_header(self, keyword, value):
        self.resp_headers[keyword.lower()] = value

    def end_headers(self):
        pass


class TestSeoAndApiAudit(unittest.TestCase):
    def test_404_page_exists_and_noindex(self):
        p = WEB / "404.html"
        self.assertTrue(p.is_file(), "web/404.html must exist to prevent soft-404")
        txt = p.read_text(encoding="utf-8")
        self.assertIn('name="robots" content="noindex, nofollow"', txt)
        self.assertIn("404", txt)

    def test_unknown_path_returns_404_not_200(self):
        h = _FakeHandler("/this-page-does-not-exist")
        h.do_GET()
        self.assertEqual(h.status_code, 404)
        self.assertIn("text/html", h.resp_headers.get("content-type", ""))
        self.assertIn(b"404", h.wfile.getvalue())

    def test_landing_redirects_301_to_root(self):
        for p in ("/landing", "/landing.html"):
            h = _FakeHandler(p)
            h.do_GET()
            self.assertEqual(h.status_code, 301)
            self.assertEqual(h.resp_headers.get("location"), "/")

    def test_index_is_homepage_not_terminal_duplicate(self):
        idx = (WEB / "index.html").read_text(encoding="utf-8")
        term = (WEB / "terminal.html").read_text(encoding="utf-8")
        self.assertNotEqual(idx, term)
        self.assertNotIn("Live Terminal · Bharat Market Lab", idx)
        self.assertIn("Bharat Market Lab · India-First Market Research Terminal", idx)
        self.assertNotIn("Indian Market Live", idx)

    def test_all_user_pages_have_extensionless_canonical_and_og_url(self):
        skip = {"404.html", "google965a783a14883ff4.html"}
        for p in sorted(WEB.glob("*.html")):
            if p.name in skip:
                continue
            txt = p.read_text(encoding="utf-8")
            cm = re.search(r'<link\s+rel="canonical"\s+href="([^"]+)"', txt)
            om = re.search(r'<meta\s+property="og:url"\s+content="([^"]+)"', txt)
            self.assertIsNotNone(cm, f"{p.name} missing rel=canonical")
            self.assertIsNotNone(om, f"{p.name} missing og:url")
            self.assertEqual(cm.group(1), om.group(1), f"{p.name} canonical != og:url")
            self.assertFalse(cm.group(1).endswith(".html"), f"{p.name} canonical must not end in .html: {cm.group(1)}")

    def test_charts_fii_scanner_have_canonicals(self):
        for name in ("charts.html", "fii.html", "scanner.html"):
            txt = (WEB / name).read_text(encoding="utf-8")
            self.assertRegex(txt, rf'<link\s+rel="canonical"\s+href="[^"]+/{name[:-5]}"')

    def test_sitemap_complete_and_extensionless(self):
        txt = (PUB / "sitemap.xml").read_text(encoding="utf-8")
        locs = re.findall(r"<loc>([^<]+)</loc>", txt)
        self.assertGreaterEqual(len(locs), 29)
        for loc in locs:
            self.assertFalse(loc.endswith(".html"), f"sitemap loc should be extensionless: {loc}")
        paths = [re.sub(r"^https?://[^/]+", "", loc) for loc in locs]
        for required in ("/", "/terminal", "/trades", "/health", "/control", "/charts", "/fii", "/scanner", "/pricing", "/privacy"):
            self.assertIn(required, paths, f"sitemap missing {required}")
        self.assertNotIn("/landing", paths)

    def test_unified_branding_no_indian_market_live(self):
        for p in sorted(WEB.glob("*.html")):
            self.assertNotIn("Indian Market Live", p.read_text(encoding="utf-8"), f"{p.name} has stale brand name")
        self.assertNotIn("Indian Market Live", (WEB / "site.js").read_text(encoding="utf-8"))

    def test_api_feed_and_api_discovery_endpoints(self):
        h1 = _FakeHandler("/api")
        h1.do_GET()
        self.assertEqual(h1.status_code, 200)
        d1 = json.loads(h1.wfile.getvalue().decode())
        self.assertEqual(d1.get("execution_mode"), "MANUAL_ONLY")
        self.assertIn("feed", d1.get("endpoints", {}))
        self.assertIn("health", d1.get("endpoints", {}))

        with patch.object(app.F, "snapshot", return_value={"market": "closed", "indices": {}, "stocks": []}):
            h2 = _FakeHandler("/api/feed")
            h2.do_GET()
            self.assertEqual(h2.status_code, 200)
            d2 = json.loads(h2.wfile.getvalue().decode())
            self.assertEqual(d2.get("market"), "closed")


if __name__ == "__main__":
    unittest.main()
