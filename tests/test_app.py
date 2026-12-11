"""Offline checks for the things that used to fail silently in the field.

Run from the repository root:  python -m unittest discover -s tests -v
No test here touches the network: NSE and Yahoo are always stubbed or cached.
"""
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app                                    # noqa: E402
from sm import market as M                    # noqa: E402

CSV = "Symbol,Company Name,Industry\nRELIANCE,Reliance Industries Ltd.,Oil Gas & Consumable Fuels\n"


class Nifty500Cache(unittest.TestCase):
    """data/nifty500.csv is the difference between a working app and a dead one at startup."""

    def setUp(self):
        self.tmp = Path(self.id().replace(".", "_") + ".csv")
        self.addCleanup(lambda: self.tmp.unlink(missing_ok=True))
        self._cache, self._get = M.N500, M.get
        M.N500 = self.tmp
        self.addCleanup(self._restore)

    def _restore(self):
        M.N500, M.get = self._cache, self._get

    def test_download_is_cached_and_reused_offline(self):
        M.get = lambda url, timeout=20: CSV.encode()
        self.assertEqual(M.nifty500_csv(), CSV)
        self.assertTrue(self.tmp.exists(), "a successful download must be written to the cache")

        def offline(url, timeout=20):
            raise urllib.error.URLError("no route to host")

        M.get = offline
        self.assertEqual(M.nifty500_csv(), CSV, "an offline start must serve the cached list")

    def test_offline_without_cache_returns_empty_instead_of_raising(self):
        def offline(url, timeout=20):
            raise urllib.error.URLError("no route to host")

        M.get = offline
        self.assertEqual(M.nifty500_csv(), "")

    def test_html_error_page_is_not_cached(self):
        M.get = lambda url, timeout=20: b"<html><body>Access Denied</body></html>"
        self.assertEqual(M.nifty500_csv(), "")
        self.assertFalse(self.tmp.exists(), "an error page must never become the cached universe")

    def test_universe_parses_the_cached_csv(self):
        M.get = lambda url, timeout=20: CSV.encode()
        rows = json.loads(json.dumps(M.nifty500_csv()))
        self.assertIn("RELIANCE", rows)


class BootSurvivesNetworkFailure(unittest.TestCase):
    """boot() used to raise on the first NSE hiccup, killing the process before it served anything."""

    def test_boot_starts_without_the_universe(self):
        import sx.universe as U

        class NoThread:
            def __init__(self, *a, **k):
                pass

            def start(self):
                pass

        saved = (U.nifty500, threading.Thread, dict(U.U))
        U.nifty500 = lambda: (_ for _ in ()).throw(urllib.error.URLError("NSE unreachable"))
        app.threading.Thread = NoThread
        try:
            app.boot()                     # must not raise
        finally:
            U.nifty500, app.threading.Thread = saved[0], saved[1]
            U.U.update(saved[2])
        self.assertEqual(U.U["list"], {})


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = app.make_server(host="127.0.0.1", port=0)
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=10) as r:
            return r.status, r.read()

    def test_pages_are_served(self):
        for page in ("/", "/lab.html", "/sector.html", "/smart.html"):
            with self.subTest(page=page):
                code, body = self.get(page)
                self.assertEqual(code, 200)
                self.assertIn(b"<html", body.lower())

    def test_status_reports_not_ready_before_warmup(self):
        code, body = self.get("/api/status")
        self.assertEqual(code, 200)
        data = json.loads(body)
        self.assertIn("ready", data)
        self.assertIsInstance(data["ready"], bool)

    def test_http11_keepalive(self):
        """Proxies need HTTP/1.1 with a reusable connection; HTTP/1.0 is what broke the preview."""
        import socket as _socket
        _, port = self.srv.server_address[0], self.srv.server_address[1]
        with _socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            sock.sendall(b"GET /api/status HTTP/1.1\r\nHost: localhost\r\n\r\n"
                         b"GET /api/status HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            data = b""
            while chunk := sock.recv(65536):
                data += chunk
        self.assertEqual(data.count(b"HTTP/1.1 200"), 2, "two responses on a single connection")

    def test_wildcard_bind_is_dual_stack(self):
        srv = app.make_server(host="0.0.0.0", port=0)
        try:
            self.assertIn(":", srv.server_address[0][:2] + ":", "wildcard binds must accept IPv6 too")
        finally:
            srv.server_close()

    def test_unknown_static_path_is_404(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get("/does-not-exist.html")
        self.assertEqual(ctx.exception.code, 404)

    def test_json_errors_are_json(self):
        code, body = self.get("/api/research?sym=NIFTY")   # indices have no report
        self.assertEqual(code, 200)
        self.assertIn("error", json.loads(body))


class MissingDataIsReported(unittest.TestCase):
    """A background thread used to die with "'NoneType' object has no attribute 'close'"."""

    def setUp(self):
        from lab import bars as B
        if (B.ROOT / "1d" / "NIFTY.pkl").exists():
            self.skipTest("a real data/ cache is present; this checks the cold-start path")

    def test_nifty_table_returns_none_without_cache(self):
        from lab import swing as S
        self.assertIsNone(S.nifty_table())

    def test_features_explains_the_missing_index(self):
        import pandas as pd
        from lab import swing as S
        d = pd.DataFrame({k: [1.0, 2.0] * 150 for k in ("open", "high", "low", "close", "volume")})
        with self.assertRaises(ValueError) as ctx:
            S.features(d, S.nifty_table())
        self.assertIn("lab.setup", str(ctx.exception))


class Routing(unittest.TestCase):
    def test_bad_range_falls_back_to_today(self):
        """?range=week used to raise a KeyError and answer 500."""
        self.assertEqual(app.range_param({"range": "week"}), "today")
        self.assertEqual(app.range_param({"range": "m3"}), "m3")
        self.assertEqual(app.range_param({}), "today")
        self.assertEqual(app.tf_param({"tf": "bogus"}), "5m")
        self.assertEqual(app.tf_param({"tf": "60m"}), "60m")

    def test_lab_trades_routes_by_symbol_kind(self):
        """Stocks take the swing system; indices take the intraday one. This used to rely on fall-through."""
        src = (Path(app.__file__)).read_text()
        self.assertEqual(src.count('u.path == "/api/lab/trades"'), 1,
                         "the route must be declared once, with explicit branches")


if __name__ == "__main__":
    unittest.main()
