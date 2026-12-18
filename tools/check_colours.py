#!/usr/bin/env python3
"""CI gate: fail if any raw #rrggbb hex colour appears outside web/palette.css.

Allowed: hex values inside web/palette.css (the single source of truth).
Forbidden: raw hex in any other .html, .js, .css file under web/ or tools/.

Usage: python3 tools/check_colours.py
       (exit 0 = clean, exit 1 = violations found)
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEX_RE = re.compile(r'#[0-9A-Fa-f]{3,6}(?![0-9A-Fa-f-])')

# Directories/files where raw hex is allowed
ALLOWED = {ROOT / "web" / "palette.css"}


def main() -> int:
    violations = []
    for root, _dirs, files in os.walk(ROOT):
        for name in files:
            p = Path(root) / name
            # Only scan source files, not built assets or images
            if p.suffix not in (".html", ".js", ".css"):
                continue
            if p in ALLOWED:
                continue
            # Skip node_modules, vendor, etc.
            if "node_modules" in p.parts or "vendor" in p.parts:
                continue
            try:
                text = p.read_text(errors="ignore")
            except (OSError, UnicodeError):
                continue
            for m in HEX_RE.finditer(text):
                # theme-color meta requires a hex value by HTML spec; exempt.
                start = max(0, m.start() - 60)
                before_hex = text[start:m.start()]
                if 'name="theme-color"' in before_hex or "name='theme-color'" in before_hex:
                    continue
                violations.append(f"{p.relative_to(ROOT)}:{m.start()}: {m.group(0)}")

    if violations:
        print("RAW HEX COLOURS FOUND OUTSIDE palette.css:")
        for v in violations:
            print(f"  {v}")
        print(f"\n{len(violations)} violation(s).")
        print("Replace with var(--token) or add a semantic token to palette.css.")
        return 1

    print("OK: no raw hex colours outside palette.css")
    return 0


if __name__ == "__main__":
    sys.exit(main())
