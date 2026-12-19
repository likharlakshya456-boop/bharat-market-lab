import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


class TestThemeQuality(unittest.TestCase):
    def test_no_sub_10px_text_anywhere(self):
        for p in sorted(list(WEB.glob("*.html")) + list(WEB.glob("*.css"))):
            s = p.read_text()
            tiny = re.findall(r"font(?:-size)?:\s*(?:\d+\s+)?(8|8\.5|9|9\.5)px", s)
            self.assertEqual(tiny, [], f"{p.name}: {len(tiny)} sub-10px declarations")

    def test_no_panel_token_labels(self):
        for p in sorted(list(WEB.glob("*.html")) + list(WEB.glob("*.css"))):
            if p.name == "palette.css":
                continue
            self.assertNotIn("color:var(--panel)", p.read_text(),
                             f"{p.name}: label on a fill must use --on-brand/--on-dark")

    def test_palette_accessibility_hooks(self):
        css = (WEB / "palette.css").read_text()
        self.assertIn(":focus-visible", css)
        self.assertIn("::selection", css)
        self.assertIn("prefers-contrast: more", css)
        self.assertIn("--on-brand", css)
        self.assertIn("--on-dark", css)

    def test_contrast_gate_covers_label_pairs(self):
        gate = (ROOT / "tools" / "check_contrast.py").read_text()
        for pair in ('("on-dark", "forest-dark"', '("on-brand", "forest"'):
            self.assertIn(pair, gate)

    def test_hero_is_quiet(self):
        landing = (WEB / "landing.html").read_text()
        m = re.search(r"#hero-canvas\{[^}]*opacity:([\d.]+)\}", landing)
        self.assertIsNotNone(m)
        self.assertLessEqual(float(m.group(1)), 0.5)


if __name__ == "__main__":
    unittest.main()
