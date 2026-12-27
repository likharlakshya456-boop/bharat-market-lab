# Bharat Market Lab — Motion Contract

Motion confirms truth; it never fabricates or decorates data.

## Core Principles
1. **Honesty first**: No count-up numbers on live quotes, no drifting fake candlesticks, no bouncing cards, no white button sheen glare, no parallax tilt, no confetti, no auto-playing video.
2. **Data colour stays data-only**: Green/red/amber flashes fire only on genuine value changes while a feed is open and fresh. Never flash or pulse stale, closed, or offline data.
3. **One easing family, three duration tiers, compositor-only properties**:
   - Primitive tokens (`web/motion.css`): `--ms-90` (90ms), `--ms-180` (180ms), `--ms-240` (240ms), `--ms-420` (420ms), `--ease-enter: cubic-bezier(.16, 1, .3, 1)`, `--ease-exit: cubic-bezier(.4, 0, 1, 1)`.
   - Semantic tokens: `--motion-press`, `--motion-hover`, `--motion-panel`, `--motion-drawer`, `--motion-route`, `--motion-data` (380ms), `--motion-stagger-step` (24ms).
   - Allowed animated properties: `transform`, `opacity`, `clip-path`, `stroke-dashoffset`, and SVG geometry via rAF morphing. Never animate `width`, `height`, `top`, `left`, `margin`, `padding`, or `transition: all`.
   - Zero external animation dependencies (native CSS, WAAPI, View Transitions, and scroll-driven `animation-timeline: view()`).
4. **Live Reduced-Motion & Calm Mode**:
   - `window.bmlMotion` tracks `prefers-reduced-motion: reduce` live via `matchMedia(...).addEventListener("change", ...)`, user-toggled Calm mode (`localStorage("bml-calm")`), and `navigator.connection.saveData`.
   - Reduced motion / Calm mode suppresses all spatial motion, draws, pulses, and View Transitions while permitting `<=120ms` non-vestibular opacity/colour feedback (WCAG 2.3.3) and keeping 100% of content visible.
   - Tick flashes (`window.bmlFlash`) are throttled to `>=360ms` per cell so no cell can exceed 3 flashes/sec (WCAG 2.3.1).
5. **Performance & Continuity**:
   - `will-change: transform` is scoped to `:hover` / `:focus-visible` inside `@media (hover: hover)` only.
   - Live sparklines draw once on first data (`.bspark.is-initial`) and smoothly morph in place on subsequent polls (`window.bmlMotion.morphPolyline`) without replacing DOM nodes or restarting `bml-draw`.
   - Cross-document View Transitions (`@view-transition { navigation: auto; }`) and same-document terminal host transitions (`document.startViewTransition`) are progressively enhanced and capped at `220ms`.

## Verification
```bash
/opt/homebrew/bin/node --check web/motion.js
python3 tools/check_contrast.py
python3 -m unittest discover -s tests
```
