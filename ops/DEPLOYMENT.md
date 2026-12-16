# Deployment & operations

This document describes how Bharat Market Lab runs and how to take it from a
local Mac + quick tunnel to a stable public deployment. It lists environment
variables by **name and purpose only** — never commit their values.

## Architecture

| Piece | What it is |
| --- | --- |
| App server | `app.py` — one Python stdlib HTTP server (no framework), serving the terminal, the marketing pages, and all `/api/*` JSON routes. Binds `HOST:PORT` (default `127.0.0.1:8810`) and is meant to sit behind a tunnel/reverse proxy. |
| Market data | Public NSE/Yahoo/Upstox data through `sm/` and `sx/`, computed locally. Optional Dhan account reads are read-only. Nothing is ever ordered. |
| Paper trading | `paper.py` writes only to `data/paper_portfolio.json` (paper only, `MANUAL_ONLY`). |
| Research tools | `/tools.html` and six static tool pages. Watchlists, journal entries and the terminal layout are browser-local; no private-data API exists. Calendar, replay and provider pages read cached server data through GET routes only. |
| Accounts/payments | `account.py` (SQLite at `data/app.db`) and `pay.py` (Razorpay orders + signature verification). |
| Supervision (this Mac) | LaunchAgents `com.bharatmarketlab.{server,tunnel,awake,autotrader,watchdog}` with `KeepAlive` + `RunAtLoad`. |
| Public entry | Cloudflare tunnel. Today a **quick tunnel** (random `*.trycloudflare.com` address); a named tunnel gives a fixed domain. |

The watchdog (`ops/live_watchdog.py`, every minute) restarts the server or the
tunnel if they stop answering and records the current public URL in
`data/live-url.txt`. The tunnel address itself is only permanent with a named
tunnel + domain (see the README's "Always-live site" section).

## Environment variables

Set these in `.env` (gitignored). Names and purpose only:

| Name | Purpose |
| --- | --- |
| `HOST`, `PORT` | Bind address/port of the app server. |
| `PUBLIC_ORIGIN` | Canonical public origin (e.g. `https://your-domain.example`). Enables the canonical `Link` header. |
| `SEO_INDEXABLE` | `1` only on production with a real https origin. Otherwise pages send `X-Robots-Tag: noindex, nofollow, noarchive`. |
| `APP_SECRET` | Cookie/session signing secret. Change for production. |
| `GOOGLE_CLIENT_ID` | Google Identity Services client for sign-in. |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` | Payment checkout + signature/webhook verification. |
| `DHAN_CLIENT_ID`, `DHAN_ACCESS_TOKEN` | Optional read-only Dhan account/ticks. Expired tokens show an explicit re-authentication state. |
| `ALERT_EMAIL_TO` | Alert recipient. Alerts are off when unset. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM` | SMTP delivery (macOS falls back to Mail.app when unset). |
| `ALERTS_ADMIN_TOKEN` | Operator token for alert administration when no user login exists (sent as `X-Alert-Token`). |

## Deployment checklist (permanent domain)

1. **Domain** — register it, add the zone to Cloudflare (free plan).
2. **TLS** — terminates at Cloudflare; origin stays local HTTP on `127.0.0.1`.
3. **Named tunnel** — `cloudflared tunnel login` (browser, once), then
   `bash ops/setup_named_tunnel.sh <domain>`, then switch the tunnel
   LaunchAgent to `ops/com.bharatmarketlab.tunnel.named.plist` (README).
4. **Canonical + SEO** — set `PUBLIC_ORIGIN=https://<domain>`; set
   `SEO_INDEXABLE=1` only when you want search engines to index it.
5. **Process supervision** — LaunchAgents already `KeepAlive`; the watchdog
   restarts failures within ~1–2 minutes. Check `data/watchdog.log`.
6. **Backups** — copy `data/app.db`, `data/paper_portfolio.json`,
   `data/contact_messages.jsonl` and `data/entry_ready_alerts.json` off-machine
   regularly; they hold accounts, the paper book and messages.
7. **Monitoring** — poll `GET /api/ready` (200 = server + feed fresh, 503 =
   degraded with a reason) from an external monitor; tail `data/server.err.log`.
8. **Secrets** — rotate Dhan/Razorpay/Google credentials periodically; never
   commit `.env`; alert tokens are compared in constant time server-side.

## Stable-hosting requirements (before public launch)

The current public URL is a temporary Cloudflare quick tunnel and **will
change**. Nothing below deploys automatically; this is the checklist to
complete when a stable domain is chosen:

1. **Stable domain + TLS** — register the domain, add it to Cloudflare, and
   terminate TLS at the edge (origin stays on `127.0.0.1`). Use the named
   tunnel (`ops/setup_named_tunnel.sh`); never put a `*.trycloudflare.com`
   URL in canonicals, Open Graph tags, or investor links.
2. **SEO switch** — only with the real https origin: set
   `PUBLIC_ORIGIN=https://<domain>` and `SEO_INDEXABLE=1`. Until then every
   page sends `X-Robots-Tag: noindex, nofollow, noarchive`.
3. **Process supervision** — the LaunchAgents `KeepAlive` the server, tunnel,
   autotrader, and watchdog; the watchdog restarts failures within ~1–2
   minutes and records state in `data/watchdog.log`. On a non-Mac host,
   replicate with systemd-style units running the same commands.
4. **Health checks (privacy-safe)** — poll `GET /api/ready` externally
   (200 = serving fresh data, 503 = degraded with an honest reason) and
   `GET /api/pulse` for `age_state`. Neither exposes secrets, environment
   values, recipient addresses, or stack traces.
5. **Logging without secrets** — tail `data/server.err.log` and
   `data/watchdog.log`; never log tokens, cookies, SMTP settings, or
   recipient addresses. Provider errors surface as states ("needs
   re-authentication"), never as raw credentials.
6. **Provider-failure monitoring** — each feed degrades independently:
   a failed optional provider (e.g. Dhan 401) must show its own unavailable
   state while core market views keep working; alert on sustained
   `age_state: stale` from `/api/ready`, not on single slow polls.
7. **Backups** — copy `data/app.db`, `data/paper_portfolio.json`,
   `data/contact_messages.jsonl`, and `data/entry_ready_alerts.json`
   off-machine on a schedule.

## Smart Money polling budget (Phase 1)

Routine refreshes use `GET /api/sm/live?smart=1&paths=0` — tuple rows for the
whole universe, top-20 reads only, indices trimmed — measured at
**154,906 bytes raw / 48,758 bytes gzipped** (was ~5.26 MB raw / ~1.20 MB
gzipped every 4 seconds). Downsampled intraday paths for the top tiles and
indices ride a separate resync (`smart=1&paths=1`, every 5 minutes:
182,628 raw / 58,598 gzipped). Per-symbol chart/history detail stays lazy on
`/api/sm/chart`. The page polls every 12 s while the market is open and every
60 s when closed, never overlaps requests, makes no requests in hidden tabs,
and backs off failures 12 s → 120 s (reset on success). Simulated 5-minute
open-market session (26 requests: paths resync at 0 s and 300 s, 24 routine
polls between): **4,083,000 bytes raw / 1,287,388 bytes gzipped total**,
versus ~400 MB raw / ~92 MB gzipped for 75 old 4-second full polls. A closed
5-minute session costs 5 requests (~0.80 MB raw / 0.25 MB gzipped).

## Research tool routes and budgets

These routes back `/calendar.html`, `/watchlists.html`, `/replay.html`,
`/journal.html` and `/providers.html`. All are GET-only, same-origin, and read
from caches or in-memory snapshots; none accepts an arbitrary URL or performs a
provider download.

| Route | Returns | Notes |
| --- | --- | --- |
| `GET /api/calendar?month=YYYY-MM` | Venue sessions, today, next transition, verified NSE holiday list, optional month grid | ~12 KB. Reads `data/holidays.json`; no provider call. BSE holidays are `unknown`. |
| `GET /api/symbols` | Supported index + F&O symbol catalogue | ~50 KB / ~497 symbols. Cached 5 minutes server-side. |
| `GET /api/replay/symbols?tf=5m\|60m` | Symbols with local bar files | ~8 KB for 101 symbols. No history download. |
| `GET /api/replay/sessions?sym=…&tf=…` | Complete sessions plus excluded sessions with missing slots | Only a complete exchange grid is playable. |
| `GET /api/replay/bars?sym=…&tf=…&date=YYYY-MM-DD` | Cached bars for one complete session | Strict symbol/timeframe/date validation; missing slots are returned separately, never interpolated. |
| `GET /api/providers/compare` | Comparison of quotes already in memory | Reports `provider_calls: 0`. Called only when the user presses Sample. |
| `GET /api/tick?syms=…` | Existing quote envelopes for up to 150 symbols | Reused by watchlists and journal snapshots; visible-symbol requests only. |

Measured static payloads: terminal 74 KB; tool pages 4.9–19.5 KB; tool scripts
9–31 KB; shared `bml_local.js` and `tools.css` are cached by the browser. The
new pages add no full-universe download. Only two visible-page timers exist:
watchlists refresh the active list every 15 s (single-flight, hidden-tab pause)
and the calendar reloads its ~12 KB payload every 60 s while visible. Replay
uses a timer only while playing; provider comparison has no loop.

Watchlist contents, journal entries and dashboard layout never leave the
browser. Quote requests contain symbols only — no notes, thesis, tags or entry
prices. CSV/JSON export and import run in the browser; CSV formula prefixes are
neutralised and imports validate schema, version and size before replacing
local data. The tool pages send a restrictive `Content-Security-Policy` meta
tag (`script-src 'self'`), use external scripts and have no inline event
handlers.

## Vercel Preview status

**No Vercel Preview has been created.** This repository has no `vercel.json`
or `.vercel/project.json`, and no Vercel account/project access or explicit
Preview authorization was provided. Do not claim a Preview URL until those
exist and a deployment is explicitly approved.

Compatibility assessment:

| Layer | Vercel fit | Why |
| --- | --- | --- |
| Marketing + tool HTML/CSS/JS | Static hosting is suitable | Files in `web/` have no build step. |
| `/api/*` JSON routes | Not as-is | They live in one long-running Python `ThreadingHTTPServer` (`app.py`), not separate serverless handlers. |
| Market feed + caches | Not suitable for Vercel Functions | Background NSE/Yahoo/Upstox polling, provider breakers, local `data/bars`, holiday and option caches need a persistent process and disk; serverless filesystems are ephemeral. |
| Accounts/payments/paper data | Must stay on the persistent host | SQLite (`data/app.db`), paper book and contact log are local files. |

If a Preview is later authorized, the safe split is static `web/` on Vercel with
`/api/*` proxied to the persistent server, or moving the whole app to a
VM/container host that supports long-running processes and disk. A serverless
port of the feed/cache is not planned. Production requires the release gates
above, a real domain, `SEO_INDEXABLE` left off until then, and explicit
authorization.

## Manual accessibility checklist (what automation cannot reliably catch)

- Tab through every page: focus is always visible, nothing traps focus; the command palette, lightbox and risk panel open and close with Enter/Escape.
- Screen reader pass: heading order, labelled controls, and status regions (`aria-live`) announce market/alert changes.
- Zoom to 200% and check 390 px width: no horizontal scroll, no clipped text.
- `prefers-reduced-motion: reduce`: reveal/marquee/canvas animation is disabled.
- Colour is never the only signal (gains/losses also carry `+/-` and `↑/↓`).
- Forms: labels are tied to inputs and validation errors are announced (contact form).
- Mobile navigation: hamburger has `aria-expanded`/`aria-controls`, and closes on link, Escape and outside click.
- Research tools: watchlist tabs and row controls, the dashboard arrange dialog and replay controls are keyboard operable; replay pauses in a hidden tab; quote rows state source, timestamp and status in words, not colour alone.
- Imports: the preview and confirmation step is announced; cancelled imports leave local data unchanged.

## Honest states

- Feed warming/offline and stale data are labelled in the UI; age is
  server-measured (`/api/pulse` carries `age` and `age_state`).
- Cached research (e.g. the CHoCH backtest) reports `as_of`, `age_days` and
  `stale` instead of implying it is live.
- Unconfigured sign-in/payments show "temporarily unavailable" and keep the
  free terminal usable.
- A provider 401 (Dhan) is shown as "needs re-authentication", cached for
  5 minutes, and never echoes provider credentials.

## Cloudflare Pages deployment

Permanent static URL: `https://bharat-market-lab.pages.dev/` (project
`bharat-market-lab`, direct uploads, no Git integration).

    bash ops/deploy_pages.sh                 # Preview (default, safe)
    bash ops/deploy_pages.sh --production    # Production only with owner authorization

Every deploy publishes `web/` + `functions/` (the `/api` proxy) with the
landing page as `index.html`, a real `404.html`, `robots.txt`, `sitemap.xml`,
`_headers` (noindex while staging, nosniff, Referrer-Policy, X-Frame-Options,
Permissions-Policy) and a `/shots/*` cache rule. `SEO_INDEXABLE=1` plus
`PUBLIC_SITE_URL` switches to an indexable launch policy.

### /api proxy and the stable-origin rule

`functions/api/[[path]].js` proxies only `/api/*` to the `API_ORIGIN` secret.
It requires a **stable HTTPS origin**; `*.trycloudflare.com` origins are
refused with a JSON 503 unless `ALLOW_EPHEMERAL_ORIGIN=1` is explicitly set
for staging. Upstream HTML or invalid JSON becomes a JSON 502, an unreachable
backend a JSON 503, and unknown origin routes a JSON 404 (from `app.py`).
Bodies are capped at 1 MiB, responses are `no-store`, and request cookies/CF
headers are not forwarded.

Known limitations (verified 2026-12-16):
- The Mac server currently sits behind a **quick tunnel** whose URL changes on
  every restart (network blocks QUIC/UDP, so the tunnel restarts often).
  `ops/live_watchdog.py` keeps `data/live-url.txt` and the Pages secret in
  sync, but a secret change was not observed to take effect on the existing
  deployment without a redeploy. A **named tunnel on a real domain** removes
  this whole class of failure (`setup_named_tunnel.sh`).
- Until a stable origin exists, `/api/*` on the permanent URL may return the
  proxy's JSON 503/502 envelopes; the UI then shows FEED OFFLINE and links
  Source Health. No value is ever fabricated.

## Manual accessibility checklist (what automation cannot reliably catch)

- Tab through every page: focus is always visible, nothing traps focus; the command palette, lightbox and risk panel open and close with Enter/Escape.
- Screen reader pass: heading order, labelled controls, and status regions (`aria-live`) announce market/alert changes.
- Zoom to 200% and check 390 px width: no horizontal scroll, no clipped text.
- `prefers-reduced-motion: reduce`: reveal/marquee/canvas animation is disabled.
- Colour is never the only signal (gains/losses also carry `+/-` and `↑/↓`).
- Forms: labels are tied to inputs and validation errors are announced (contact form).
- Mobile navigation: hamburger has `aria-expanded`/`aria-controls`, and closes on link, Escape and outside click.
- Research tools: watchlist tabs and row controls, the dashboard arrange dialog and replay controls are keyboard operable; replay pauses in a hidden tab; quote rows state source, timestamp and status in words, not colour alone.
- Imports: the preview and confirmation step is announced; cancelled imports leave local data unchanged.

## Honest states

- Feed warming/offline and stale data are labelled in the UI; age is
  server-measured (`/api/pulse` carries `age` and `age_state`).
- Cached research (e.g. the CHoCH backtest) reports `as_of`, `age_days` and
  `stale` instead of implying it is live.
- Unconfigured sign-in/payments show "temporarily unavailable" and keep the
  free terminal usable.
- A provider 401 (Dhan) is shown as "needs re-authentication", cached for
  5 minutes, and never echoes provider credentials.

## Cloudflare Pages — permanent live URL

`https://bharat-market-lab.pages.dev/` is the permanent production URL.
Cloudflare Pages serves the static `web/` assets plus a Pages Function
(`functions/api/[[path]].js`) that proxies `/api/*` to this Mac's live
server via the Cloudflare tunnel, so the full app — feeds, APIs, tools and
browser-local watchlists/journal — is live at the permanent address. The
proxy origin lives in the `API_ORIGIN` Pages secret (never in code);
`ops/live_watchdog.py` re-syncs it automatically whenever the quick-tunnel
URL changes (marker file `data/pages-proxy.enabled`). The Mac must be
online for APIs to answer; when it is not, the function returns an honest
502 JSON error and static pages still load.

Redeploy after publishing changes (`bash ops/deploy_pages.sh`): it builds a
publish dir from `web/` + `functions/`, swaps in the landing page as
`index.html` (matching the local `/` route), deploys, and syncs the
`API_ORIGIN` secret from `data/live-url.txt` / `data/tunnel-domain.txt`.
Requires a one-time `npx wrangler login`.

Release checks before any redeploy:

    python ops/smoke_public.py --base http://localhost:8810   # deterministic shapes
    python ops/smoke_public.py                                # public deployment
    python ops/validate_market_data.py                        # read-only live sample
    python -m unittest discover -s tests && node --test tests/js/*.test.mjs

`sitemap.xml` is intentionally absent while the deployment is noindexed; see
`ops/LAUNCH_CHECKLIST.md` for what must be true before a public launch.

A named tunnel on a real domain remains the simpler long-term origin (fixed
address, no secret rotation); the proxy exists because that needs a domain
on the account. Browser-local storage stays per-origin, as before.
