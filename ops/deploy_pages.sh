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
