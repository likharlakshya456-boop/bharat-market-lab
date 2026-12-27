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
    # constant light labels on always-dark brand surfaces (both themes)
    ("on-dark", "forest-dark", 7.0, "CTA label on dark forest panel"),
    ("on-dark", "forest-3", 4.5, "CTA label on forest gradient end"),
    ("on-brand-accent", "forest-dark", 4.5, "accent word on dark forest panel"),
    # theme-aware labels on solid fills (must pass in BOTH themes)
    ("on-brand", "forest", 4.5, "button label on forest fill"),
    ("on-brand", "forest-2", 4.5, "button label on forest gradient end"),
    ("on-brand", "green", 3.0, "button label on green fill (large/bold)"),
    ("on-brand", "crimson", 3.0, "button label on crimson fill (large/bold)"),
]


def _strip_media(css):
    """Remove @media blocks (balanced braces) so conditional overrides do not
    masquerade as the base theme values."""
    out, i = [], 0
    while True:
        m = re.search(r"@media[^{]*\{", css[i:])
        if not m:
            out.append(css[i:])
            return "".join(out)
        start = i + m.start()
        out.append(css[i:start])
        depth, j = 0, i + m.end() - 1
        while j < len(css):
            if css[j] == "{":
                depth += 1
            elif css[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        i = j + 1


def _blocks(css):
    css = _strip_media(css)
    root = re.search(r":root\s*\{(.*?)\}", css, re.S)
    dark = re.search(r'\[data-theme="dark"\]\s*\{(.*?)\}', css, re.S)
    if not root:
        raise SystemExit("palette.css: :root block required")
    return root.group(1), (dark.group(1) if dark else None)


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


def hygiene():
    """Static text-visibility traps the token audit cannot see."""
    issues = []
    web = ROOT / "web"
    selfref = re.compile(r"(--[\w-]+)\s*:\s*var\(\s*(--[\w-]+)\s*\)")
    amber_text = re.compile(r"color:\s*var\(--amber\)")
    tiny = 0
    for p in sorted(list(web.glob("*.html")) + list(web.glob("*.css"))):
        s = p.read_text(errors="ignore")
        for m in selfref.finditer(s):
            if m.group(1) == m.group(2):
                issues.append(f"{p.name}: self-referential {m.group(1)}:var({m.group(2)}) "
                              "(CSS cycle -> variable becomes invalid -> text falls back to black)")
        for _ in amber_text.finditer(s):
            issues.append(f"{p.name}: color:var(--amber) as text (use --amber-ink; --amber is a mark/fill)")
        tiny += len(re.findall(r"font-size:\s*(?:[0-8](?:\.\d+)?|9|9\.\d)px", s))
        tiny += len(re.findall(r"font:\d+\s+(?:[0-8](?:\.\d+)?|9|9\.\d)px", s))
    for i in issues:
        print("FAIL hygiene:", i)
    if tiny:
        print(f"FAIL hygiene: {tiny} sub-10px text declaration(s) (floor is 10px everywhere)")
        issues.append("sub-10px text")
    # labels coloured with the page-panel token flip invisible on brand fills
    # in one theme or the other; labels on fills must use --on-brand/--on-dark.
    panel_label = re.compile(r"color:\s*var\(--panel\)")
    for p in sorted(list(web.glob("*.html")) + list(web.glob("*.css"))):
        if p.name == "palette.css":
            continue
        for _ in panel_label.finditer(p.read_text(errors="ignore")):
            msg = f"{p.name}: color:var(--panel) label on a fill (use --on-brand/--on-dark)"
            print("FAIL hygiene:", msg)
            issues.append(msg)
    return issues


def main():
    css = PALETTE.read_text()
    light_block, dark_block = _blocks(css)
    light = _tokens(light_block)
    fails = audit(light, "light")
    if dark_block:
        dark = dict(light)
        dark.update(_tokens(dark_block))
        fails += audit(dark, "dark")
    for theme, fg, bg, r, minimum, where, err in fails:
        print(f"FAIL [{theme}] --{fg} on --{bg}: {r:.2f}:1 < {minimum}:1 "
              f"({where}){(' ' + err) if err else ''}")
    issues = hygiene()
    if fails or issues:
        print(f"{len(fails)} contrast pair(s) and {len(issues)} hygiene issue(s)")
        return 1
    scope = "light and dark" if dark_block else "light"
    print(f"OK: {len(PAIRS)} text pairs pass in {scope}; no visibility traps")
    return 0


if __name__ == "__main__":
    sys.exit(main())
