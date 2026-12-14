#!/usr/bin/env python3
"""Generate the landing hero loop (web/hero-loop.webm + poster).

Self-created abstract contour animation: slow emerald linework on ivory with a
faint crimson secondary contour, no text, numbers, logos, people or audio.
Generated locally with ffmpeg's geq filter, so there is no third-party stock
to license. The phase is a full 2*pi cycle over the clip length, which makes
the loop seamless. Sizes, the recipe, and this provenance note are the
licensing record:

  web/hero-loop.webm        ~8 s, 854x480, VP9, muted (no audio stream)
  web/hero-loop-poster.jpg  first frame, JPEG

Re-run:  python3 ops/make_hero_loop.py   (requires ffmpeg on PATH)
The page never depends on this asset: the canvas animation behind it is the
fallback, and the video is only fetched on capable, non-reduced-motion
desktop connections (see web/landing.html).
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "web"
W, H, DUR, FPS = 854, 480, 8, 24

# contour field: ridges where |sin(field)| peaks; phase completes 2*pi in DUR
# seconds so the last frame flows back into the first.
FIELD = (
    "sin(X*0.014 + 1.9*sin(Y*0.016 + 1.1*sin(2*PI*T/{dur}))"
    " + 1.1*sin(Y*0.005 + 2*PI*T/{dur}))"
).format(dur=DUR)
LINE1 = "pow(1-abs({f}),7)".format(f=FIELD)
FIELD2 = (
    "sin(X*0.006 - Y*0.011 + 1.4*sin(2*PI*T/{dur} + 1.7))"
).format(dur=DUR)
LINE2 = "pow(1-abs({f}),10)*0.35".format(f=FIELD2)
# ivory base (247,248,244) blended toward forest (11,95,68) then crimson (168,23,42)
CHAN = {
    "r": "clip(247-236*0.55*{l1}-79*{l2},0,255)",
    "g": "clip(248-180*0.55*{l1}-225*{l2},0,255)",
    "b": "clip(244-176*0.55*{l1}-202*{l2},0,255)",
}
GEQ = ":".join("{k}='{v}'".format(k=k, v=v.format(l1=LINE1, l2=LINE2)) for k, v in CHAN.items())


def main():
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("ffmpeg not found on PATH; hero video skipped (canvas fallback remains)", file=sys.stderr)
        return 1
    webm = OUT / "hero-loop.webm"
    poster = OUT / "hero-loop-poster.jpg"
    subprocess.run(
        [ffmpeg, "-y", "-f", "lavfi", "-i",
         "color=c=0xf7f8f4:s={w}x{h}:r={fps}:d={dur},geq={geq}".format(w=W, h=H, fps=FPS, dur=DUR, geq=GEQ),
         "-c:v", "libvpx-vp9", "-b:v", "220k", "-an", "-pix_fmt", "yuv420p", str(webm)],
        check=True)
    subprocess.run(
        [ffmpeg, "-y", "-i", str(webm), "-frames:v", "1", "-q:v", "6", str(poster)],
        check=True)
    for p in (webm, poster):
        print(p.name, p.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
