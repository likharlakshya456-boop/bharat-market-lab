"""Low-latency engine tests: HTTP/1.1 keep-alive, RAM cache <40ms, SWR, ETag 304, SSE & tick wakeups."""

import http.client
import json
import threading
import time
import unittest
from unittest import mock

import app as A
from sm import feed as F


class TestLowLatencyEngine(unittest.TestCase):
    def setUp(self):
        with A._HOT_LOCK:
            A._HOT_ENTRIES.clear()
            A._HOT_INFLIGHT.clear()

    def test_handler_uses_http11_keep_alive(self):
        self.assertEqual(A.Handler.protocol_version, "HTTP/1.1")
        self.assertTrue(A.FastHTTPServer.allow_reuse_address)
        self.assertTrue(A.FastHTTPServer.daemon_threads)

    def _make_handler(self, headers=None):
        hdrs = dict(headers or {"Accept-Encoding": "gzip"})

        class FakeHandler:
            def __init__(self):
                self.headers = hdrs
                self._req_t0 = time.perf_counter()
                self.status = None
                self.hdrs = {}
                self.wfile = self
                self.body = b""

            def send_response(self, c):
                self.status = c

            def send_header(self, k, v):
                self.hdrs[k] = v

            def end_headers(self):
                pass

            def write(self, b):
                self.body += b

        return FakeHandler()

    def test_hot_ram_cache_serves_under_40ms_and_honours_etag_304(self):
        import gzip

        # Make payload > 1024 bytes so gzip-1 pre-compression activates
        payload = {
            "ok": True,
            "indices": {"NIFTY": {"price": 24500.0, "path": [24400.0 + i for i in range(200)]}},
        }
        # 1. Cold build populates pre-serialized + pre-gzipped RAM entry
        h1 = self._make_handler({"Accept-Encoding": "gzip"})
        A.serve_hot(h1, ("pulse_test",), ttl=5.0, builder=lambda: payload)
        self.assertEqual(h1.status, 200)
        etag = h1.hdrs.get("ETag")
        self.assertTrue(etag)
        self.assertIn("app-cold", h1.hdrs.get("Server-Timing", ""))
        self.assertEqual(h1.hdrs.get("Content-Encoding"), "gzip")
        self.assertEqual(json.loads(gzip.decompress(h1.body).decode()), payload)

        # 2. Hot RAM cache hit must serve in < 40 ms
        h2 = self._make_handler({"Accept-Encoding": "gzip"})
        t0 = time.perf_counter()
        A.serve_hot(h2, ("pulse_test",), ttl=5.0, builder=lambda: payload)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertEqual(h2.status, 200)
        self.assertIn("app-ram", h2.hdrs.get("Server-Timing", ""))
        self.assertLess(elapsed_ms, 40.0, f"RAM cache hit took {elapsed_ms:.2f}ms")

        # 3. Conditional request with If-None-Match -> 304 Not Modified with empty body in < 40 ms
        h3 = self._make_handler({"Accept-Encoding": "gzip", "If-None-Match": etag})
        t0 = time.perf_counter()
        A.serve_hot(h3, ("pulse_test",), ttl=5.0, builder=lambda: payload)
        elapsed_304_ms = (time.perf_counter() - t0) * 1000.0
        self.assertEqual(h3.status, 304)
        self.assertEqual(h3.body, b"")
        self.assertLess(elapsed_304_ms, 40.0)

    def test_stale_while_revalidate_never_blocks_request(self):
        calls = {"n": 0}
        gate = threading.Event()

        def slow_builder():
            calls["n"] += 1
            if calls["n"] > 1:
                gate.wait(timeout=2.0)
            return {"ok": True, "n": calls["n"]}

        A.prewarm_hot(("swr_test",), slow_builder)
        # Age the entry past ttl (0.01s) but within stale_max (60s)
        with A._HOT_LOCK:
            A._HOT_ENTRIES[("swr_test",)]["at"] -= 5.0

        class FakeHandler:
            headers = {"Accept-Encoding": "identity"}
            def __init__(self):
                self._req_t0 = time.perf_counter()
                self.status = None
                self.hdrs = {}
                self.wfile = self
                self.body = b""
            def send_response(self, c): self.status = c
            def send_header(self, k, v): self.hdrs[k] = v
            def end_headers(self): pass
            def write(self, b): self.body += b

        h = FakeHandler()
        t0 = time.perf_counter()
        A.serve_hot(h, ("swr_test",), ttl=0.5, builder=slow_builder, stale_max=60.0)
        ms = (time.perf_counter() - t0) * 1000.0
        gate.set()
        self.assertEqual(h.status, 200)
        self.assertLess(ms, 40.0, f"SWR blocked for {ms:.2f}ms")
        self.assertIn("app-swr", h.hdrs.get("Server-Timing", ""))
        self.assertEqual(json.loads(h.body.decode())["n"], 1)

    def test_feed_wait_for_update_wakes_immediately_on_notify(self):
        v0 = F.state_version()
        woke = {}

        def waiter():
            t0 = time.perf_counter()
            woke["v"] = F.wait_for_update(v0, timeout=5.0)
            woke["ms"] = (time.perf_counter() - t0) * 1000.0

        th = threading.Thread(target=waiter, daemon=True)
        th.start()
        time.sleep(0.02)
        F._notify_update()
        th.join(timeout=1.0)
        self.assertGreater(woke.get("v", 0), v0)
        self.assertLess(woke.get("ms", 9999), 200.0)

    def test_sweep_choch_stale_while_revalidate_returns_cached_instantly(self):
        fake_payload = {"regime": "BULL", "execution_mode": "MANUAL_ONLY", "evaluated": 5, "setups": [], "errors": []}
        with A._SWEEP_LOCK:
            orig = dict(A._SWEEP_CACHE)
            A._SWEEP_CACHE.update(t=time.time() - 60.0, v=fake_payload, inflight=False)
        try:
            with mock.patch.object(A, "_refresh_sweep_choch_bg") as bg:
                t0 = time.perf_counter()
                out = A.sweep_choch_payload(allow_stale=True)
                ms = (time.perf_counter() - t0) * 1000.0
                self.assertEqual(out, fake_payload)
                self.assertLess(ms, 40.0)
                time.sleep(0.02)
                self.assertTrue(bg.called)
        finally:
            with A._SWEEP_LOCK:
                A._SWEEP_CACHE.clear()
                A._SWEEP_CACHE.update(orig)

    def test_news_swr_serves_under_40ms_without_blocking(self):
        from sx import news as N

        key = ("swr_news_test", 30)
        sample = [{"time": "2026-12-27T10:00:00+00:00", "title": "Nifty hits high", "source": "Test", "link": "", "tag": "NEWS"}]
        with N._LOCK:
            N._CACHE[key] = (time.time() - (N.TTL_SEC + 10.0), sample)
            N._INFLIGHT.discard(key)
        gate = threading.Event()
        with mock.patch.object(N.M, "get", side_effect=lambda *a, **k: (gate.wait(2.0), b"<rss/>")[1]):
            t0 = time.perf_counter()
            items = N.search("swr_news_test", days=30, limit=10)
            ms = (time.perf_counter() - t0) * 1000.0
            gate.set()
        self.assertEqual(items, sample)
        self.assertLess(ms, 40.0, f"News SWR blocked for {ms:.2f}ms")


if __name__ == "__main__":
    unittest.main()
