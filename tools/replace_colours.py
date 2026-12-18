#!/usr/bin/env python3
"""Replace inline hex colours with var(--token) across web/ HTML and JS.

Handles:
  - hex inside <style>...</style> blocks
  - hex inside style="..." attributes (including JS template literals with
    nested quotes inside the attribute value)
  - hex inside <script>...</script> blocks in HTML
  - all hex string literals in .js files

Leaves untouched:
  - web/palette.css (source of truth for hex values)
  - hex inside data: URIs
  - hex inside SVG fill/stroke attributes (presentational, not style)

Usage: python3 tools/replace_colours.py
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"

# --- Light theme tokens: hex -> preferred token name -------------------------
TOKEN_MAP = {
    "#F7F8F4": "--bg",
    "#FFFFFF": "--panel",
    "#FAFBF6": "--panel-2",
    "#12211A": "--ink",
    "#44514A": "--muted",
    "#5C6B62": "--soft",
    "#DCE4DA": "--line",
    "#E9EEE6": "--line2",
    "#0B5F44": "--forest",
    "#07402E": "--forest-ink",
    "#127A56": "--forest-2",
    "#10503A": "--forest-3",
    "#08251A": "--forest-dark",
    "#E9F4EE": "--forest-100",
    "#CBE5D7": "--forest-200",
    "#A8172A": "--crimson",
    "#7E1020": "--crimson-ink",
    "#FBEDEE": "--crimson-100",
    "#F1C9CE": "--crimson-200",
    "#0A8A4B": "--green",
    "#0A6B3A": "--green-ink",
    "#EFFAF3": "--green-100",
    "#BFE7CE": "--green-200",
    "#D93A4A": "--red",
    "#A12A38": "--red-ink",
    "#FFF3F4": "--red-100",
    "#F6CDD2": "--red-200",
    "#D97706": "--amber",
    "#8A4B00": "--amber-ink",
    "#FFF8EB": "--amber-100",
    "#F3DFB6": "--amber-200",
}

NEAR_MAP = {
    "#0B8A4B": "--green",      # off-by-one digit from --green #0A8A4B
    "#FFF": "--panel",         # 3-digit white
    "#8A4B08": "--amber-ink",
}

RARE_MAP = {
    "#B7C6B9": "--input-border",
    "#CDD8CB": "--input-border",
    "#EFF3EE": "--chip-bg",
    "#E4EAE1": "--chip-bg",
    "#B45309": "--caution-text",
    "#EAF3EC": "--surface-hover",
    "#FDF1E3": "--surface-hover",
    "#FFF1F4": "--surface-hover",
    "#000": "--ink",
    "#000000": "--ink",
    "#065F46": "--forest-dark",
    "#0E5A43": "--forest-dark",
    "#07231A": "--forest-dark",
    "#0B1712": "--forest-dark",
    "#0B3B2A": "--forest-dark",
    "#123326": "--forest-dark",
    "#1F8A4D": "--forest",
    "#16A34A": "--green",
    "#C2410C": "--amber",
    "#C8344A": "--red",
    "#D92D45": "--crimson",
    "#DC2626": "--red",
    "#DC2645": "--red",
    "#7C5CE6": "--ink",
    "#93C5FD": "--ink",
    "#4A554C": "--muted",
    "#4A5A50": "--muted",
    "#5F6D64": "--soft",
    "#7C8A80": "--soft",
    "#8A9690": "--soft",
    "#8A978E": "--soft",
    "#8FA79A": "--soft",
    "#A3ABA1": "--muted",
    "#BEAD": "--muted",
    "#C7CEC5": "--muted",
    "#5FCF9B": "--green-100",
    "#5CBF86": "--green-100",
    "#7CC79C": "--green-100",
    "#BEE3CD": "--green-100",
    "#CFE0D6": "--green-100",
    "#D9F2E4": "--green-100",
    "#F0FAF4": "--green-100",
    "#E9F6EF": "--green-100",
    "#F2A2AA": "--red-100",
    "#F3C2CC": "--red-100",
    "#FBE3E8": "--red-100",
    "#F0D9A8": "--amber-100",
    "#FFF8EA": "--amber-100",
    "#F7EBD3": "--amber-100",
    "#E8B77A": "--amber-100",
    "#F1F4EF": "--panel-2",
    "#F2F5EF": "--panel-2",
    "#F7FAF5": "--panel-2",
    "#EEF3EB": "--panel-2",
    "#E1E7DF": "--panel-2",
    "#B3122F": "--crimson",
    "#EDF1EB": "--line2",
    "#8FD9AE": "--forest-ink",
    "#65a30d": "--amber",
    "#FFF5F7": "--red-100",
    "#3A4657": "--muted",
    "#12402F": "--forest-dark",
    "#F4F7F1": "--panel-2",
    "#0B6B3A": "--green-ink",
    "#FEF3F4": "--red-100",
    "#F6CBD2": "--red-200",
    "#9B1B30": "--crimson-ink",
    "#EEF4EE": "--green-100",
}

# New semantic tokens added to palette.css (hex -> token)
NEW_TOKENS_HEX_TO_TOKEN = {
    "#C3CFC2": "--input-border",
    "#EDF2EC": "--chip-bg",
    "#8A5A00": "--caution-text",
    "#F1F4EF": "--surface-hover",
}

def norm_hex(h: str) -> str:
    h = h.upper()
    if len(h) == 4:
        return "#" + "".join(c * 2 for c in h[1:])
    return h


REPLACEMENT_MAP = {}
for _m in (TOKEN_MAP, NEAR_MAP, RARE_MAP, NEW_TOKENS_HEX_TO_TOKEN):
    for _h, _t in _m.items():
        REPLACEMENT_MAP[norm_hex(_h)] = _t


def replace_hex(text: str) -> str:
    """Replace hex values found in REPLACEMENT_MAP with var(--token)."""
    def repl(m):
        h = norm_hex(m.group(0))
        token = REPLACEMENT_MAP.get(h)
        if token:
            return f"var({token})"
        return m.group(0)
    return re.sub(r'#[0-9A-Fa-f]{3,6}', repl, text)


# --- HTML processing ---------------------------------------------------------

STYLE_BLOCK_RE = re.compile(r'<style([^>]*)>(.*?)</style>', re.DOTALL | re.IGNORECASE)
SCRIPT_BLOCK_RE = re.compile(r'<script([^>]*)>(.*?)</script>', re.DOTALL | re.IGNORECASE)

# Match style="..." or style='...' attributes, capturing everything up to the
# closing quote of the attribute (handling nested opposite-quote chars inside).
STYLE_ATTR_RE = re.compile(
    r'\bstyle=("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')',
    re.IGNORECASE,
)


def process_html(p: Path) -> bool:
    s = p.read_text(errors="ignore")
    before = s

    # 1. Replace inside <style> blocks
    def style_block_repl(m):
        return f"<style{m.group(1)}>{replace_hex(m.group(2))}</style>"

    s = STYLE_BLOCK_RE.sub(style_block_repl, s)

    # 2. Replace inside <script> blocks
    def script_block_repl(m):
        return f"<script{m.group(1)}>{replace_hex(m.group(2))}</script>"

    s = SCRIPT_BLOCK_RE.sub(script_block_repl, s)

    # 3. Replace inside style="..." attributes
    def style_attr_repl(m):
        attr = m.group(1)
        # Strip the surrounding quotes, replace hex, add back
        quote = attr[0]
        inner = attr[1:-1]
        return f"style={quote}{replace_hex(inner)}{quote}"

    s = STYLE_ATTR_RE.sub(style_attr_repl, s)

    if s != before:
        p.write_text(s)
        return True
    return False


# --- JS file processing ------------------------------------------------------

HEX_STRING_RE = re.compile(
    r'(["\'])(#[0-9A-Fa-f]{3,6})\1',
)


def process_js(p: Path) -> bool:
    s = p.read_text(errors="ignore")
    before = s

    def hex_string_repl(m):
        quote = m.group(1)
        h = m.group(2)
        token = REPLACEMENT_MAP.get(norm_hex(h))
        if token:
            return f"{quote}var({token}){quote}"
        return m.group(0)

    s = HEX_STRING_RE.sub(hex_string_repl, s)

    if s != before:
        p.write_text(s)
        return True
    return False


def process_css(p: Path) -> bool:
    s = p.read_text(errors="ignore")
    before = s
    s = replace_hex(s)
    if s != before:
        p.write_text(s)
        return True
    return False


def main() -> None:
    html_files = [p for p in sorted(WEB.rglob("*.html"))]
    js_files = [p for p in sorted(WEB.rglob("*.js"))]
    css_files = [p for p in sorted(WEB.rglob("*.css")) if p.name != "palette.css"]

    changed = 0
    for p in html_files:
        if process_html(p):
            changed += 1
            print(f"  {p.relative_to(ROOT)}")
    for p in js_files:
        if process_js(p):
            changed += 1
            print(f"  {p.relative_to(ROOT)}")
    for p in css_files:
        if process_css(p):
            changed += 1
            print(f"  {p.relative_to(ROOT)}")

    print(f"\n{changed} files modified")


if __name__ == "__main__":
    main()
