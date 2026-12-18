#!/usr/bin/env python3
"""Replace /shots/X.jpg  tags with <picture> blocks (AVIF + WebP + JPEG).

Idempotent: safe to re-run. Operates on web/tour.html and web/landing.html.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHOTS = "web/shots"
W, H = 1600, 1120
SIZES = '(max-width:700px) 92vw, (max-width:1100px) 45vw, 520px'

# source -> alt text (preserved from originals)
ALTS = {
    "home": "Command Centre — indices, breadth and biggest moves",
    "smart": "Smart Money — order blocks and market structure",
    "intraday": "Intraday Lab — 5-minute sweep and CHoCH setups",
    "option": "Option Lab — PCR, Max Pain and strike ladder",
    "sector": "Sector Map — rotation and relative strength",
    "global": "Global Markets — world cues and impact score",
    "lab": "Swing Lab — strategy backtests and signals",
    "control": "Control Centre — risk, paper book and settings",
}

# First gallery image in landing.html is the LCP element.
LCP_SOURCE = "home"


def picture_block(name: str, loading: str, eager_preload: bool = False) -> str:
    avif = ", ".join(
        f"/shots/{name}-{w}.avif {w}w" for w in (400, 800, 1600)
    )
    webp = ", ".join(
        f"/shots/{name}-{w}.webp {w}w" for w in (400, 800, 1600)
    )
    jpg = f"/shots/{name}-800.jpg"
    alt = ALTS[name]
    preload = ""
    if eager_preload:
        preload = (
            f'\n<link rel="preload" as="image" imagesrcset="{avif}" imagesizes="{SIZES}" type="image/avif">\n'
            f'<link rel="preload" as="image" imagesrcset="{webp}" imagesizes="{SIZES}" type="image/webp">\n'
        )
    return (
        f"{preload}"
        f'<picture style="margin:0">\n'
        f'  <source srcset="{avif}" type="image/avif">\n'
        f'  <source srcset="{webp}" type="image/webp">\n'
        f'  <img src="{jpg}" alt="{alt}" width="{W}" height="{H}" '
        f'style="aspect-ratio:{W}/{H}" sizes="{SIZES}" '
        f'loading="{loading}" decoding="async">\n'
        f"</picture>"
    )


def transform(path: Path, lcp: str | None = None) -> int:
    s = path.read_text()
    before = s
    for name in ALTS:
        # Match the complete  tag for this shot, preserving nothing from it.
        pattern = re.compile(
            r'<img\s+src="/shots/' + name + r'\.jpg"[^>]*>',
            re.DOTALL,
        )
        if not pattern.search(s):
            continue
        eager = (lcp == name)
        loading = "eager" if eager else "lazy"
        new = picture_block(name, loading, eager_preload=eager)
        s = pattern.sub(new, s)
    changed = s != before
    if changed:
        path.write_text(s)
    remaining = len(re.findall(r'src="/shots/[a-z]+\.jpg"', s))
    return remaining


def main() -> None:
    for p in (ROOT / "web" / "tour.html", ROOT / "web" / "landing.html"):
        n = transform(p, lcp=LCP_SOURCE if p.name == "landing.html" else None)
        print(f"{p.name}: {n} image tags converted")


if __name__ == "__main__":
    main()
