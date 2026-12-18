#!/usr/bin/env python3
"""Build responsive images for Bharat Market Lab screenshots.

For every web/shots/*.jpg emit:
  - <name>-400.webp   (q82)
  - <name>-800.webp   (q82)
  - <name>-1600.webp  (q82)
  - <name>-400.avif   (q60)
  - <name>-800.avif   (q60)
  - <name>-1600.avif  (q60)
  - <name>-800.jpg    (q82 JPEG fallback)

Originals are left untouched in git. Output goes next to the source so the
HTML can reference /shots/<name>-800.webp etc.

Run: python3 tools/build_images.py   (from the repo root)
"""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "web" / "shots"
WIDTHS = (400, 800, 1600)
WEBP_Q = 82
AVIF_Q = 60
JPEG_Q = 82


def run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True, capture_output=True)


def resize_png(src: Path, w: int) -> Path:
    """Return a temp PNG resized to width w (height proportional)."""
    tmp = SHOTS / f".{src.stem}-{w}.tmp.png"
    run(["magick", str(src), "-resize", f"{w}x>", "-depth", "8",
         str(tmp)])
    return tmp


def build(src: Path) -> list[Path]:
    stem = src.stem  # e.g. "home"
    outs: list[Path] = []
    for w in WIDTHS:
        base = SHOTS / f"{stem}-{w}"
        tmp = resize_png(src, w)
        try:
            # AVIF first (best), then WebP, then JPEG fallback.
            run(["avifenc", "--min", "0", "--max", str(AVIF_Q), "--speed", "4",
                 str(tmp), str(base.with_suffix(".avif"))])
            outs.append(base.with_suffix(".avif"))
            run(["cwebp", "-q", str(WEBP_Q),
                 str(tmp), "-o", str(base.with_suffix(".webp"))])
            outs.append(base.with_suffix(".webp"))
        finally:
            tmp.unlink(missing_ok=True)
        if w == 800:
            # JPEG fallback at the middle breakpoint only.
            run(["magick", str(src), "-resize", f"{w}x>", "-quality", str(JPEG_Q),
                 str(base.with_suffix(".jpg"))])
            outs.append(base.with_suffix(".jpg"))
    return outs


def main() -> None:
    if not SHOTS.exists():
        raise SystemExit(f"shots dir not found: {SHOTS}")
    jpgs = sorted(SHOTS.glob("*.jpg"))
    if not jpgs:
        raise SystemExit("no source JPEGs found")
    total = 0
    for src in jpgs:
        outs = build(src)
        for o in outs:
            total += o.stat().st_size
        print(f"{src.name}: {len(outs)} outputs")
    print(f"total new asset bytes: {total:,}  ({total/1024:.1f} KB)")


if __name__ == "__main__":
    main()
