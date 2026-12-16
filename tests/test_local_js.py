"""Run the browser-local helper suite under Node, skipping if Node is absent."""
from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class LocalHelperNodeTests(unittest.TestCase):
    def test_bml_local_suite(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        proc = subprocess.run(
            [node, "--test", "tests/js/bml_local.test.mjs"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=90,
        )
        if proc.returncode != 0:
            self.fail("node --test failed\nSTDOUT:\n" + proc.stdout + "\nSTDERR:\n" + proc.stderr)
        self.assertIn("pass 20", proc.stdout)

    def test_pages_proxy_function_suite(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        proc = subprocess.run(
            [node, "--test", "tests/js/pages_function.test.mjs"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=90,
        )
        if proc.returncode != 0:
            self.fail("node --test failed\nSTDOUT:\n" + proc.stdout + "\nSTDERR:\n" + proc.stderr)
        self.assertIn("pass 10", proc.stdout)


if __name__ == "__main__":
    unittest.main()
