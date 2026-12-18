#!/bin/bash
# Deploy the static site + /api proxy to Cloudflare Pages.
# Project: bharat-market-lab (permanent URL https://bharat-market-lab.pages.dev)
#
#   bash ops/deploy_pages.sh                     # PREVIEW (safe default)
#   bash ops/deploy_pages.sh --production        # production (owner-authorized only)
#
# Preview deploys use a preview branch and never touch production secrets.
# Production deploys sync the API_ORIGIN secret from data/tunnel-domain.txt
# (named tunnel) or data/live-url.txt (quick tunnel); a trycloudflare origin
# is only accepted with ALLOW_EPHEMERAL_ORIGIN=1 and is refused by the proxy
# otherwise. Requires: npx wrangler login (once).
set -euo pipefail
cd "$(dirname "$0")/.."
export WRANGLER_HIDE_BANNER=true

MODE="preview"
BRANCH="preview-$(date +%Y%m%d-%H%M%S)"
if [ "${1:-}" = "--production" ]; then
  MODE="production"
  BRANCH="main"
elif [ -n "${1:-}" ]; then
  echo "unknown option: $1 (use --production to deploy production)" >&2
  exit 2
fi

PUB="$(mktemp -d)"
trap 'rm -rf "$PUB"' EXIT
cp -R web/. "$PUB"/
mkdir -p "$PUB/functions/api"
cp "functions/api/[[path]].js" "$PUB/functions/api/[[path]].js"
cp web/landing.html "$PUB/index.html"

# Task 7/9 root assets live outside web/ (vendored charts, OG card, icons,
# manifest). Ship them too, or every <link rel=icon>/og:image/vendor script 404s.
if [ -d vendor ]; then cp -R vendor "$PUB/vendor"; fi
for asset in og-1200x630.png favicon.svg favicon-32.png apple-touch-icon.png icon-192.png icon-512.png manifest.webmanifest; do
  if [ -f "$asset" ]; then cp "$asset" "$PUB/$asset"; fi
done

# Static paper-book snapshot: a quick-tunnel origin cannot be reached by Pages
# Functions (verified 530), so the trades page falls back to this file with an
# explicit "snapshot" label rather than showing no trades at all.
python3 - "$PUB/paper-book.json" <<'PY'
import json, sys, time
from pathlib import Path
src = Path("data/paper_portfolio.json")
out = Path(sys.argv[1])
try:
    book = json.loads(src.read_text())
except Exception:
    book = {"positions": [], "closed_trades": [], "initial_capital": 0, "cash": 0}
out.write_text(json.dumps({"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                           "time_basis": "deploy_time_snapshot",
                           "portfolio": book}, indent=2))
PY

# Indexing policy: staging/preview stays noindex until the owner launches on a
# real domain (SEO_INDEXABLE=1 + PUBLIC_SITE_URL at that point).
SITE_URL="${PUBLIC_SITE_URL:-https://bharat-market-lab.pages.dev}"
if [ "${SEO_INDEXABLE:-0}" = "1" ]; then
  ROBOTS_LINES="User-agent: *\nAllow: /\nSitemap: ${SITE_URL}/sitemap.xml"
  HEADERS_ROBOTS=""
else
  ROBOTS_LINES="User-agent: *\nDisallow: /"
  HEADERS_ROBOTS="
  X-Robots-Tag: noindex, nofollow"
fi
printf "$ROBOTS_LINES\n" > "$PUB/robots.txt"
cat > "$PUB/_headers" <<HDR
/*${HEADERS_ROBOTS}
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin
  X-Frame-Options: SAMEORIGIN
  Permissions-Policy: camera=(), microphone=(), geolocation=()
/shots/*
  Cache-Control: public, max-age=86400
HDR

# Task 9 security headers live in the repo-root _headers; prefer them when
# present (they carry CSP/HSTS/vendor caching the generated fallback lacks).
# The noindex robots tag is merged into the existing /* block when not
# indexable: a second /* block overrides the first in Pages' _headers
# handling, silently dropping CSP/HSTS/etc. (verified with wrangler dev).
if [ -f _headers ]; then
  if [ "${SEO_INDEXABLE:-0}" != "1" ]; then
    awk 'BEGIN{done=0} /^\/\*$/{print; if(!done){print "  X-Robots-Tag: noindex, nofollow"; done=1} next} {print}' \
      _headers > "$PUB/_headers"
  else
    cp _headers "$PUB/_headers"
  fi
fi

{
  echo '<?xml version="1.0" encoding="UTF-8"?>'
  echo '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
  for p in / /terminal.html /tools.html /calendar.html /watchlists.html /replay.html /journal.html /trades.html /glossary.html /providers.html /features.html /tour.html /about.html /contact.html; do
    echo "  <url><loc>${SITE_URL}${p}</loc></url>"
  done
  echo '</urlset>'
} > "$PUB/sitemap.xml"

# Without a 404.html Cloudflare Pages answers unknown paths with index.html
# (HTTP 200), which made /.env and /.git/config look "found" to crawlers.
cat > "$PUB/404.html" <<'NOTFOUND'
<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex"><title>Not found · Bharat Market Lab</title><link rel="stylesheet" href="/palette.css"></head>
<body style="font-family:system-ui,sans-serif;background:var(--bg);color:var(--ink);max-width:640px;margin:12vh auto;padding:0 20px">
<h1 style="font-size:22px">Not found</h1>
<p>This page does not exist here. The market tools and the terminal are linked from the home page.</p>
<p><a href="/">Bharat Market Lab home</a> · <a href="/tools.html">Market tools</a> · <a href="/health.html">Source health</a></p>
</body></html>
NOTFOUND

echo "deploy mode: $MODE (branch $BRANCH), indexing: ${SEO_INDEXABLE:-0}"
DEPLOY_OUT="$(npx -y wrangler@latest pages deploy "$PUB" --project-name bharat-market-lab --branch "$BRANCH" --commit-dirty=true 2>&1 | tee /dev/stderr | grep -oE 'https://[a-z0-9.-]+\.pages\.dev' | tail -1 || true)"
echo "deployment URL: ${DEPLOY_OUT:-unknown}"

if [ "$MODE" != "production" ]; then
  echo "preview only: production origin secret untouched"
  exit 0
fi

ORIGIN=""
if [ -f data/tunnel-domain.txt ]; then
  ORIGIN="https://$(tr -d '[:space:]' < data/tunnel-domain.txt)"
elif [ -f data/live-url.txt ]; then
  ORIGIN="$(tr -d '[:space:]' < data/live-url.txt)"
fi

if [ -n "$ORIGIN" ]; then
  printf '%s\n' "$ORIGIN" | npx -y wrangler@latest pages secret put API_ORIGIN --project-name bharat-market-lab
  echo "API_ORIGIN secret synced"
else
  echo "WARNING: no origin found (data/live-url.txt missing); /api returns a JSON 503 until configured" >&2
fi
