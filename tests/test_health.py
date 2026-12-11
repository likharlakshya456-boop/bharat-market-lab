import unittest

from sm import health as H


class TestHealthHelpers(unittest.TestCase):
    def test_latency_classification(self):
        self.assertEqual(H._classify(120.0), "ok")
        self.assertEqual(H._classify(2999.0), "ok")
        self.assertEqual(H._classify(3000.0), "slow")
        self.assertEqual(H._classify(9000.0), "slow")

    def test_file_status_by_age(self):
        self.assertEqual(H._file_status(None, 100), "down")
        self.assertEqual(H._file_status(1, 100), "ok")
        self.assertEqual(H._file_status(100, 100), "ok")
        self.assertEqual(H._file_status(101, 100), "slow")
        self.assertEqual(H._file_status(200, 100), "slow")
        self.assertEqual(H._file_status(201, 100), "down")

    def test_human_age(self):
        self.assertEqual(H._human(None), "missing")
        self.assertEqual(H._human(30), "30s")
        self.assertEqual(H._human(120), "2m")
        self.assertEqual(H._human(7200), "2.0h")
        self.assertEqual(H._human(3 * 86400), "3.0d")

    def test_summary_verdicts(self):
        ok = [{"status": "ok", "critical": True}, {"status": "ok", "critical": False}]
        self.assertEqual(H._summarise(ok)["verdict"], "ALL SYSTEMS GO")

        slow = [{"status": "slow", "critical": False}, {"status": "ok", "critical": True}]
        self.assertEqual(H._summarise(slow)["verdict"], "DEGRADED")

        down = [{"status": "down", "critical": False}, {"status": "ok", "critical": True}]
        self.assertEqual(H._summarise(down)["verdict"], "DEGRADED")

        critical = [{"status": "down", "critical": True, "key": "yahoo"}]
        self.assertEqual(H._summarise(critical)["verdict"], "OUTAGE")

        partial = [{"status": "down", "critical": True, "key": "nse"},
                   {"status": "ok", "critical": True, "key": "yahoo"}]
        self.assertEqual(H._summarise(partial)["verdict"], "PARTIAL OUTAGE")


class TestHealthRunner(unittest.TestCase):
    def test_probe_success_and_failure_are_isolated(self):
        ok = H._run({"key": "a", "label": "A", "group": "G", "critical": True,
                     "affects": "", "note": "", "probe": lambda: "fine"})
        self.assertEqual(ok["status"], "ok")
        self.assertEqual(ok["detail"], "fine")

        def boom():
            raise RuntimeError("nope")
        bad = H._run({"key": "b", "label": "B", "group": "G", "critical": False,
                      "affects": "", "note": "", "probe": boom})
        self.assertEqual(bad["status"], "down")
        self.assertIn("nope", bad["detail"])

    def test_off_is_not_down(self):
        def off():
            raise H.Off("token valid · Data API inactive")
        row = H._run({"key": "d", "label": "D", "group": "Broker", "critical": False,
                      "affects": "", "note": "", "probe": off})
        self.assertEqual(row["status"], "off")

    def test_snapshot_with_stub_sources(self):
        real = H.SOURCES
        H.SOURCES = [
            {"key": "good", "label": "Good", "group": "Test", "critical": True,
             "affects": "everything", "note": "", "probe": lambda: "ok"},
            {"key": "bad", "label": "Bad", "group": "Test", "critical": True,
             "affects": "something", "note": "", "probe": lambda: (_ for _ in ()).throw(RuntimeError("dead"))},
        ]
        try:
            snap = H.snapshot(force=True)
        finally:
            H.SOURCES = real
        keys = {i["key"]: i for i in snap["items"]}
        self.assertEqual(keys["good"]["status"], "ok")
        self.assertEqual(keys["bad"]["status"], "down")
        self.assertEqual(snap["summary"]["verdict"], "PARTIAL OUTAGE")
        self.assertTrue(any(i["group"] == "Local caches" for i in snap["items"]))
        self.assertIn("note", snap)


if __name__ == "__main__":
    unittest.main()
