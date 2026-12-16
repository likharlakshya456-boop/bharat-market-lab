#!/bin/bash
# Deploy the static Pages mirror + /api proxy to Cloudflare Pages.
# Production: https://bharat-market-lab.pages.dev (project: bharat-market-lab)
#
# The publish dir is web/ plus functions/ (the /api proxy). Its index.html is
# the landing page so "/" matches the local server route. The proxy origin
# (API_ORIGIN secret) is synced from data/live-url.txt (quick tunnel) or
# data/tunnel-domain.txt (named tunnel). Requires: npx wrangler login (once).
set -euo pipefail
cd "$(dirname "$0")/.."
export WRANGLER_HIDE_BANNER=true

PUB="$(mktemp -d)"
trap 'rm -rf "$PUB"' EXIT
cp -R web/. "$PUB"/
mkdir -p "$PUB/functions/api"
cp "functions/api/[[path]].js" "$PUB/functions/api/[[path]].js"
cp web/landing.html "$PUB/index.html"
# Staging policy: this deployment stays out of search engines until a real
# production domain with canonical metadata exists (see ops/LAUNCH_CHECKLIST.md).
cat > "$PUB/_headers" <<'HDR'
/*
  X-Robots-Tag: noindex, nofollow
HDR
cat > "$PUB/robots.txt" <<'ROB'
User-agent: *
Disallow: /
ROB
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

ORIGIN=""
if [ -f data/tunnel-domain.txt ]; then
  ORIGIN="https://$(tr -d '[:space:]' < data/tunnel-domain.txt)"
elif [ -f data/live-url.txt ]; then
  ORIGIN="$(tr -d '[:space:]' < data/live-url.txt)"
fi

npx -y wrangler@latest pages deploy "$PUB" --project-name bharat-market-lab --branch main --commit-dirty=true

if [ -n "$ORIGIN" ]; then
  printf '%s\n' "$ORIGIN" | npx -y wrangler@latest pages secret put API_ORIGIN --project-name bharat-market-lab
  echo "API_ORIGIN secret synced"
else
  echo "WARNING: no tunnel origin found (data/live-url.txt missing); /api proxy will return 502 until ops/live_watchdog.py syncs it"
fi
