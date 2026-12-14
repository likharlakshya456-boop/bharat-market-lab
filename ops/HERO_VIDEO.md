# Hero video asset — record and brief

## What ships

| File | Size | Source / licence |
| --- | --- | --- |
| `web/hero-loop.webm` | 202,001 bytes (8.0 s, 854×480, VP9, 24 fps, **no audio stream**) | Self-generated locally by `ops/make_hero_loop.py` (ffmpeg `geq` contour field). No stock footage, no third-party embed, no hotlink — the project owns the asset outright. |
| `web/hero-loop-poster.jpg` | 13,797 bytes (first frame) | Extracted from the same generated clip. |

Recipe: slow emerald contour linework on ivory with a faint crimson secondary
contour; the phase completes a full 2π cycle per loop so it is seamless. No
text, numbers, tickers, logos, people, terminals, or market events are depicted
— nothing in the asset can be mistaken for data.

## How it is used (and when it is not)

- Markup: `<video autoplay muted loop playsinline aria-hidden tabindex="-1" preload="metadata">`
  with **no `src`/`poster` in HTML**. Both are assigned by JavaScript only when
  all gates pass: `prefers-reduced-motion` is off, `Save-Data` is off, the
  connection is not 2g/3g, and the viewport is wider than 640 px.
- On small screens, reduced-motion, or data-saver, the element is removed
  before any fetch — the CSS/SVG-canvas hero (`#hero-canvas`) is the complete
  fallback and the layout is identical without the video.
- If the file fails to load, the `error` handler removes the element; the
  canvas remains. Text contrast is unaffected: the asset is light-on-ivory at
  45% opacity behind the existing content column.
- The video pauses when the tab is hidden. It never blocks first paint: the
  hero text, board, and canvas render independently of it.

## Measured cost

- Desktop: +202 KB WebM + 14 KB poster, fetched after first paint
  (`preload="metadata"`, played muted). Mobile/reduced-motion: **0 bytes**.
- Reproduce/regenerate: `python3 ops/make_hero_loop.py` (needs ffmpeg).

## If a richer asset is ever wanted

Commission or shoot: quiet, cinematic, abstract Indian financial-district or
market-data landscape; no recognizable people, logos, exchange marks, screens
with legible (fake) tickers/numbers; 6–10 s seamless loop, no audio, muted,
low contrast so text dominates; deliver VP9 WebM ≤ 300 KB at ≤ 854×480 plus a
JPEG poster, with a written licence (source, licence name, date) recorded in
this file before it replaces the generated loop.
