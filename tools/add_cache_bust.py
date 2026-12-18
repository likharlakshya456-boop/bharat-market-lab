"""Add ?v=1 cache-busting to palette.css, motion.css, motion.js, theme.js
references in all HTML files, so immutable caching still allows updates."""
from pathlib import Path
import re

WEB = Path("web")
ASSETS = ("palette.css", "motion.css", "motion.js", "theme.js")

def process(fname):
    p = WEB / fname
    s = p.read_text(errors="ignore")
    before = s
    for asset in ASSETS:
        # Match href="/asset" or src="/asset" without existing ?v=
        s = re.sub(
            rf'(href|src)="/{asset}"',
            rf'\1="/{asset}?v=1"',
            s
        )
    if s != before:
        p.write_text(s)
        print(f"  {fname}: updated")
    else:
        print(f"  {fname}: no change")

def main():
    for p in sorted(WEB.glob("*.html")):
        process(p.name)

if __name__ == "__main__":
    main()
