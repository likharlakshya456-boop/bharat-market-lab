"""Unknown GET /api routes must answer JSON, never the site shell."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app  # noqa: E402


class ApiFallbackTests(unittest.TestCase):
    def test_unknown_api_path_payload_is_json_error(self):
        for path in ("/api/", "/api/nonexistent-route", "/api/tick/extra"):
            body = app.api_get_not_found(path)
            self.assertEqual(body["error"], "not found")
            self.assertEqual(body["path"], path)

    def test_get_fallback_precedes_static_serving(self):
        src = (ROOT / "app.py").read_text()
        self.assertIn(
            'if u.path.startswith("/api"):\n'
            "            # Unknown GET API route: always JSON, never the static/HTML\n"
            "            # fallback (a JSON client must never receive the site shell).\n"
            "            return self.send_json(api_get_not_found(u.path), 404)",
            src,
        )
        # the fallback sits before the static-file handler is reached
        self.assertLess(src.index("api_get_not_found(u.path)"),
                        src.index("return super().do_GET()"))

    def test_pages_function_rejects_non_json_upstream(self):
        src = (ROOT / "functions" / "api" / "[[path]].js").read_text()
        self.assertIn("api backend returned a non-JSON response", src)
        self.assertIn("trycloudflare.com", src)
        self.assertIn('url.pathname.startsWith("/api/")', src)
        self.assertIn("env.API_ORIGIN", src)


if __name__ == "__main__":
    unittest.main()
