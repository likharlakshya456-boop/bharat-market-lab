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
        m = re.search(r"(?:#hero-canvas|\.hero-decor-svg)\{[^}]*opacity:([\d.]+)\}", landing)
        self.assertIsNotNone(m)
        self.assertLessEqual(float(m.group(1)), 0.5)

    def test_no_canvas_css_var_literals(self):
        # Match direct fillStyle/strokeStyle assignments to "var(--...)" that
        # are not passed through bmlCss()/cssCol()/cc()/_cc().
        pat = re.compile(r'(?:fillStyle|strokeStyle)\s*=\s*[^;\n]*["\']var\(--')
        safe = re.compile(r'(?:bmlCss|cssCol|_?cc)\s*\([^;\n]*["\']var\(--')
        hits = []
        for p in sorted(list(WEB.rglob("*.html")) + list(WEB.rglob("*.js"))):
            for i, line in enumerate(p.read_text(errors="ignore").splitlines(), 1):
                if pat.search(line) and not safe.search(line):
                    hits.append(f"{p.relative_to(WEB)}:{i}")
        self.assertEqual(hits, [], f"Canvas 2D cannot parse var(): {hits}")

    def test_terminal_avoids_unsafe_eval_and_uses_sr_only(self):
        term = (WEB / "terminal.html").read_text()
        self.assertNotIn("new Function(", term)
        self.assertIn("safeMount(", term)
        self.assertIn("background:var(--amber-100)", term)
        self.assertNotIn("visually-hidden", (WEB / "theme.js").read_text())
        self.assertIn("sr-only", (WEB / "theme.js").read_text())
        self.assertIn("window.bmlCss", (WEB / "theme.js").read_text())


if __name__ == "__main__":
    unittest.main()
