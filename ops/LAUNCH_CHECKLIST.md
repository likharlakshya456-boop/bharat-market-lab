# Launch readiness checklist

Status as of 2026-12-16 (IST). Tick only with evidence; never claim a tick
without a command output or a verified URL.

## Backend / API
- [x] Origin server runs (`http://127.0.0.1:8810`), supervised by LaunchAgent
      `com.bharatmarketlab.server` (`KeepAlive`).
- [x] Pages `/api/*` proxy (`functions/api/[[path]].js`) deployed to
      `bharat-market-lab.pages.dev`; verified JSON for `/api/status`,
      `/api/health`, `/api/pulse`, `/api/tick`, `/api/global`,
      `/api/optionchain`.
- [x] Unknown `/api/*` GET routes answer JSON 404 from the origin
      (`ops/smoke_public.py`), and the proxy converts any non-JSON upstream
      body into a JSON 502 instead of passing HTML through.
- [ ] **Stable API origin** — owner must supply a domain on the Cloudflare
      account (named tunnel) or another stable HTTPS backend host. Until then
      the Pages proxy refuses the ephemeral tunnel origin (JSON 503) and the
      permanent URL shows FEED OFFLINE. Verified 2026-12-16: after re-syncing
      `API_ORIGIN` while the tunnel was healthy, production still answered
      530/1016, so do not rely on hot rotation; also seen: QUIC/UDP blocked on
      this network causing frequent tunnel restarts.
- [ ] Mac power/network resilience: the permanent URL is only as live as this
      Mac + quick tunnel. A named tunnel on a real domain is the durable fix.

## Environment variables (names only, values never committed)
- `API_ORIGIN` (Cloudflare Pages secret; current tunnel origin).
- Server side (unchanged): provider keys such as `DHAN_ACCESS_TOKEN`,
  `UPSTOX_ACCESS_TOKEN`, alert/SMTP settings, `ALERTS_ADMIN_TOKEN` where used.
- No variable value appears in browser code, logs, URLs or this repository.

## Source timestamp & freshness expectations
- Provider `source_time` is shown when present; when absent the UI says
  `fetch_time_only` and never claims a quote is definitely live.
- `fresh` ≤ per-source threshold, `delayed`, `stale`, `unavailable`,
  `closed` (official close) and `unknown` are distinct states.
- Index quotes currently carry no provider timestamp (Upstox adapter), so
  they are `fetch_time_only`; a healthy HTTP fetch is not proof of freshness.

## Provider outage behaviour
- Backend down → proxy JSON 502; UI shows FEED OFFLINE / DATA RETRYING and
  links Source Health; no fabricated or silently stale values (verified by
  blocking `/api/*` in the browser journey test).
- Dhan 401 is shown as re-authentication needed, cached, never echoing tokens.

## Mobile & accessibility
- [x] No horizontal overflow at 320/375/768/1024/1440 on landing + terminal;
      tool pages 320/375/1024/1100.
- [x] Keyboard focus visible (3px outline via real Tab keypress).
- [x] Reduced motion: marquee disabled, hero video never fetched.
- [x] Mobile menu opens with Tools link; 320px terminal verified.
- [ ] Manual screen-reader pass (VoiceOver/NVDA) on landing + terminal.
- [ ] Real-device check (iOS Safari, Android Chrome) on the public URL.

## Privacy / security
- [x] Journal/watchlist entries stay in localStorage; a marker written to the
      journal never appeared in any network request (browser test).
- [x] No `.env`, `.git`, source maps or tunnel URL served with real content
      (`ops/smoke_public.py`).
- [x] `/api` proxy only forwards the `/api/` prefix; origin comes solely from
      the server-side secret.
- [ ] Rate limiting on the public proxy (Cloudflare WAF/rate rules) before a
      real launch.

## Market-data licensing / terms
- [ ] Review terms for Upstox / NSE / Yahoo / news sources for public
      redistribution at the intended scale. Not done; owner action.

## Indexing policy
- [x] pages.dev is a staging deployment: serve `X-Robots-Tag: noindex`,
      `robots.txt` Disallow and a real `404.html` (added to
      `ops/deploy_pages.sh`; takes effect on next authorized deploy).
- Current live check: `X-Robots-Tag` absent and `/robots.txt` returns the SPA
      shell → still indexable until redeployed.

## Stable domain / canonical / sitemap (later public launch)
- [ ] Domain on the Cloudflare account + named tunnel (`setup_named_tunnel.sh`).
- [ ] Canonical `Link`/meta on the production origin; `SEO_INDEXABLE=1` and
      `PUBLIC_ORIGIN` set on the server; remove the staging noindex.
- [ ] Generate `sitemap.xml` for the real domain (robots currently points at none).

## Needs a market-open manual check
- [ ] Live index/option values during 09:15–15:30 IST compared against a
      provider screen (like-for-like symbol, value type, timestamp).
- [ ] Post-close behaviour: official close shown as `closed`, not stale/live.
- [ ] Holiday behaviour on the next NSE holiday (BSE coverage is `unknown`).
