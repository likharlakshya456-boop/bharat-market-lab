"""WCAG contrast gate for the single palette (web/palette.css).

Parses the :root (light) and [data-theme="dark"] token blocks, resolves
var() aliases, and checks every foreground/background pair the site
actually uses as text. Fails (exit 1) when a pair drops below its minimum:

  4.5:1  normal-size text
  3.0:1  large text / UI boundaries / data marks

Colour is data here: a failing pair is fixed in palette.css, never by
recolouring a single page.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PALETTE = ROOT / "web" / "palette.css"

# (foreground, background, min ratio, where it is used)
PAIRS = [
    # body + headings
    ("ink", "bg", 7.0, "body text on the page ground"),
    ("ink", "panel", 7.0, "body text on cards"),
    ("ink", "panel-2", 7.0, "body text on tinted panels"),
    # secondary text
    ("muted", "bg", 4.5, "secondary copy on ground"),
    ("muted", "panel", 4.5, "secondary copy on cards"),
    ("soft", "bg", 4.5, "tertiary labels on ground"),
    ("soft", "panel", 4.5, "tertiary labels on cards"),
    ("soft-2", "bg", 4.5, "quiet labels on ground"),
    # brand text
    ("forest", "bg", 4.5, "brand text/links on ground"),
    ("forest", "panel", 4.5, "brand text on cards"),
    ("forest-ink", "bg", 4.5, "strong brand text on ground"),
    ("forest-ink", "forest-100", 4.5, "brand text on brand tint"),
    ("crimson", "bg", 4.5, "eyebrows / accents on ground"),
    ("crimson", "panel", 4.5, "accents on cards"),
    ("crimson-ink", "crimson-100", 4.5, "accent text on accent tint"),
    # primary button: white/dark label on the green gradient ends
    ("panel", "forest", 4.5, "primary button label on --forest"),
    ("panel", "forest-2", 4.5, "primary button label on --forest-2"),
    # data direction
    ("green", "panel", 3.0, "advance number (large)"),
    ("green-ink", "panel", 4.5, "advance text on cards"),
    ("green-ink", "green-100", 4.5, "advance text on tint"),
    ("red", "panel", 3.0, "decline number (large)"),
    ("red-ink", "panel", 4.5, "decline text on cards"),
    ("red-ink", "red-100", 4.5, "decline text on tint"),
    ("red-text", "bg", 4.5, "decline body text on ground"),
    ("red-text", "panel", 4.5, "decline body text on cards"),
    ("amber", "panel", 3.0, "caution mark (large)"),
    ("amber-ink", "panel", 4.5, "caution text on cards"),
    ("amber-ink", "amber-100", 4.5, "caution text on tint"),
    ("amber-text", "bg", 4.5, "caution body text on ground"),
    ("amber-text", "panel", 4.5, "caution body text on cards"),
]


def _blocks(css):
    root = re.search(r":root\s*\{(.*?)\}", css, re.S)
    dark = re.search(r'\[data-theme="dark"\]\s*\{(.*?)\}', css, re.S)
    if not root or not dark:
        raise SystemExit("palette.css: :root and [data-theme=dark] blocks required")
    return root.group(1), dark.group(1)


def _tokens(block):
    return {m.group(1): m.group(2).strip().strip('"')
            for m in re.finditer(r"--([\w-]+)\s*:\s*([^;\n]+);", block)}


def _resolve(tokens, name, seen=None):
    seen = seen or set()
    if name in seen:
        raise ValueError(f"var cycle at --{name}")
    seen.add(name)
    v = tokens.get(name)
    if v is None:
        raise KeyError(f"--{name} not defined")
    m = re.fullmatch(r"var\(--([\w-]+)\)", v.strip())
    return _resolve(tokens, m.group(1), seen) if m else v


def _rgb(hexstr):
    h = hexstr.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        raise ValueError(f"not a hex colour: {hexstr}")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _lum(rgb):
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(fg_hex, bg_hex):
    l1, l2 = sorted((_lum(_rgb(fg_hex)), _lum(_rgb(bg_hex))), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


def audit(tokens, theme):
    fails = []
    for fg, bg, minimum, where in PAIRS:
        try:
            f = _resolve(tokens, fg)
            b = _resolve(tokens, bg)
            r = ratio(f, b)
        except Exception as e:  # missing token is a failure too
            fails.append((theme, fg, bg, 0.0, minimum, where, str(e)))
            continue
        if r + 1e-9 < minimum:
            fails.append((theme, fg, bg, r, minimum, where, ""))
    return fails


def main():
    css = PALETTE.read_text()
    light_block, dark_block = _blocks(css)
    light = _tokens(light_block)
    dark = dict(light)
    dark.update(_tokens(dark_block))
    fails = audit(light, "light") + audit(dark, "dark")
    for theme, fg, bg, r, minimum, where, err in fails:
        print(f"FAIL [{theme}] --{fg} on --{bg}: {r:.2f}:1 < {minimum}:1 "
              f"({where}){(' ' + err) if err else ''}")
    if fails:
        print(f"{len(fails)} contrast pair(s) below the floor")
        return 1
    print(f"OK: {len(PAIRS)} text pairs pass in light and dark")
    return 0


if __name__ == "__main__":
    sys.exit(main())
