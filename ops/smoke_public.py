#!/usr/bin/env python
"""Bharat Market Lab -- deployment smoke test.

Checks a running deployment (Cloudflare Pages or the local server) for the
failure classes that have actually bitten this project:

  * an API route answering with the site shell / HTML or a false 200
  * unknown API routes that are not JSON errors
  * static assets or key pages missing / wrong content type
  * sensitive files (.env, .git, source maps) exposed with real content
  * a staging deployment that is indexable or lacks robots policy

Deterministic and feed-independent: it never asserts a particular price,
only shapes, content types and honest error envelopes. Exit code 1 on any
FAIL; WARN lines are reported but do not fail unless --strict is given.

    python ops/smoke_public.py                          # pages.dev
    python ops/smoke_public.py --base http://localhost:8810
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request

DEFAULT_BASE = "https://bharat-market-lab.pages.dev"
API_PATHS = [
    "/api/status", "/api/health", "/api/pulse", "/api/tick?syms=NIFTY",
    "/api/global", "/api/nonexistent-route", "/api/",
]
STATIC_PATHS = [
    ("/", "text/html"), ("/tools.html", "text/html"),
    ("/site.js", "javascript"), ("/palette.css", "text/css"),
    ("/shots/home.jpg", "image/jpeg"),
]
SENSITIVE = ["/.env", "/.git/config", "/data/live-url.txt",
             "/bml_local.js.map", "/site.js.map"]
SECRET_PATTERNS = [
    (r"(?m)^\s*[A-Z][A-Z0-9_]{2,}=", "dotenv-style assignment"),
    (r"(?m)^\[core\]", "git config"),
    (r'"mappings"\s*:', "source map"),
    (r"https://[a-z0-9-]+\.trycloudflare\.com", "tunnel URL"),
]

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" :: {detail}" if detail else ""))
    return ok


def warn(name: str, detail: str) -> None:
    results.append((name, True, detail))
    print(f"WARN {name} :: {detail}")


def get(base: str, path: str, timeout: float = 60.0):
    req = urllib.request.Request(base.rstrip("/") + path, headers={"User-Agent": "bml-smoke"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, res.headers.get("Content-Type", ""), res.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get("Content-Type", ""), exc.read()
    except Exception as exc:  # network/timeout
        return 0, "", str(exc).encode()


def as_json(body: bytes):
    try:
        return json.loads(body.decode("utf-8"))
    except Exception:
        return None


def is_deliberate_error(doc) -> bool:
    return isinstance(doc, dict) and isinstance(doc.get("error"), str)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--strict", action="store_true", help="treat WARN as failure")
    ap.add_argument("--skip-optionchain", action="store_true")
    args = ap.parse_args()
    base = args.base

    print(f"smoke base: {base}")

    # --- API routes: JSON only, never the shell ---------------------------
    # Whether the backend is configured decides how strict the shape checks
    # are: with no backend, an honest JSON 503 envelope is the expected answer.
    status0, _, body0 = get(base, "/api/status")
    doc0 = as_json(body0) or {}
    backend_up = status0 == 200 and isinstance(doc0.get("ready"), bool)
    print(f"backend: {'UP' if backend_up else 'unavailable (JSON error envelope expected)'}")

    for path in API_PATHS:
        status, ctype, body = get(base, path)
        doc = as_json(body)
        html = "<!doctype html" in body[:200].decode("utf-8", "ignore").lower() or "text/html" in ctype.lower()
        check(f"{path} is JSON", not html and doc is not None,
              f"HTTP {status} ct={ctype!r} first={body[:60]!r}")
        if path in ("/api/nonexistent-route", "/api/"):
            ok = (status == 404 and is_deliberate_error(doc)) or (not backend_up and is_deliberate_error(doc))
            check(f"{path} is a JSON 404" + ("" if backend_up else " (or JSON backend-unavailable)"),
                  ok, f"HTTP {status} body={str(doc)[:80]}")
        else:
            check(f"{path} HTTP 200 or deliberate error",
                  status == 200 or (status >= 500 and is_deliberate_error(doc)),
                  f"HTTP {status}")

    # schemas for the routes the key pages use
    st = as_json(get(base, "/api/status")[2]) or {}
    if backend_up:
        check("/api/status exposes readiness", isinstance(st.get("ready"), bool), str(st)[:100])
    else:
        check("/api/status honest backend-unavailable envelope", is_deliberate_error(st), str(st)[:100])
    pu = as_json(get(base, "/api/pulse")[2]) or {}
    if is_deliberate_error(pu):
        check("/api/pulse deliberate error", True, pu["error"])
    else:
        need = ("time", "age_state", "market", "indices", "sectors")
        check("/api/pulse schema", all(k in pu for k in need),
              f"missing={[k for k in need if k not in pu]}")
    if backend_up:
        he = as_json(get(base, "/api/health")[2]) or {}
        check("/api/health schema", isinstance(he.get("items"), list), f"items={type(he.get('items')).__name__}")
        tk = as_json(get(base, "/api/tick?syms=NIFTY")[2]) or {}
        stocks = tk.get("stocks") if isinstance(tk, dict) else None
        check("/api/tick schema", isinstance(stocks, dict) and "NIFTY" in stocks, str(tk)[:100])
        gl = as_json(get(base, "/api/global")[2]) or {}
        check("/api/global schema", isinstance(gl.get("items"), list), str(gl)[:100])
    else:
        print("NOTE backend unavailable: route schemas not asserted; JSON error envelopes verified")
    if not args.skip_optionchain:
        status, ctype, body = get(base, "/api/optionchain", timeout=90)
        oc = as_json(body) or {}
        check("/api/optionchain JSON", "text/html" not in ctype.lower() and oc,
              f"HTTP {status}")
        if oc and not is_deliberate_error(oc):
            check("/api/optionchain has spot", oc.get("spot") is not None, str(oc.get("spot")))
            check("/api/optionchain carries scope",
                  any("scope" in k or "pcr" in k.lower() or "pain" in k.lower() for k in oc),
                  ",".join(list(oc)[:8]))

    # --- static assets -----------------------------------------------
    for path, want in STATIC_PATHS:
        status, ctype, body = get(base, path)
        check(f"{path} serves {want}", status == 200 and want in ctype.lower(),
              f"HTTP {status} ct={ctype!r} bytes={len(body)}")
    root_body = get(base, "/")[2].decode("utf-8", "ignore")
    check("/ is the Bharat Market Lab page",
          "Bharat Market Lab" in root_body and "not investment advice" in root_body.lower(),
          f"{len(root_body)} bytes")

    # --- sensitive files ---------------------------------------------
    for path in SENSITIVE:
        status, ctype, body = get(base, path)
        text = body.decode("utf-8", "ignore")
        leaked = [label for pat, label in SECRET_PATTERNS if re.search(pat, text)]
        check(f"{path} not exposed", not leaked, f"HTTP {status} leaked={leaked or 'none'}")
        if status == 200 and "text/html" in ctype.lower():
            warn(f"{path} SPA fallback", "missing path returns the site shell with 200; add 404.html at deploy")

    # --- indexing policy --------------------------------------------
    status, ctype, body = get(base, "/robots.txt")
    robots_ok = status == 200 and "text/plain" in ctype.lower()
    if robots_ok:
        check("robots.txt is served", True, body[:80].decode("utf-8", "ignore").replace("\n", " "))
    else:
        warn("robots.txt missing", f"HTTP {status} ct={ctype!r} (staging should be noindex)")
    status, ctype, body = get(base, "/sitemap.xml")
    text = body[:400].decode("utf-8", "ignore")
    sitemap_ok = status == 200 and ("xml" in ctype.lower()) and ("<urlset" in text or text.startswith("<?xml"))
    if sitemap_ok:
        check("sitemap.xml is served as XML", True, f"{len(body)} bytes")
    else:
        warn("sitemap.xml missing or HTML fallback", f"HTTP {status} ct={ctype!r} first={text[:60]!r}")
    req = urllib.request.Request(base.rstrip("/") + "/", headers={"User-Agent": "bml-smoke"})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            robots_hdr = res.headers.get("X-Robots-Tag", "")
    except Exception:
        robots_hdr = ""
    if robots_hdr:
        check("X-Robots-Tag present", True, robots_hdr)
    else:
        warn("X-Robots-Tag absent", "staging deployment is currently indexable")

    # --- unknown page -----------------------------------------------
    status, ctype, body = get(base, "/definitely-not-a-page-xyz")
    if status == 404:
        check("unknown page 404", True)
    else:
        warn("unknown page fallback", f"HTTP {status} ct={ctype!r} (SPA fallback)")

    fails = [r for r in results if not r[1]]
    warns = [r for r in results if r[1] and r[2].startswith(("missing", "staging", "absent"))]
    print(f"\nSUMMARY {len(results) - len(fails)}/{len(results)} checks passed, {len(warns)} warnings")
    if fails:
        print("FAILED: " + ", ".join(r[0] for r in fails))
        return 1
    if args.strict and warns:
        print("STRICT: warnings treated as failures")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
