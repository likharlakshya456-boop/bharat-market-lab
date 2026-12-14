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

## Manual accessibility checklist (what automation cannot reliably catch)

- Tab through every page: focus is always visible, nothing traps focus; the command palette, lightbox and risk panel open and close with Enter/Escape.
- Screen reader pass: heading order, labelled controls, and status regions (`aria-live`) announce market/alert changes.
- Zoom to 200% and check 390 px width: no horizontal scroll, no clipped text.
- `prefers-reduced-motion: reduce`: reveal/marquee/canvas animation is disabled.
- Colour is never the only signal (gains/losses also carry `+/-` and `↑/↓`).
- Forms: labels are tied to inputs and validation errors are announced (contact form).
- Mobile navigation: hamburger has `aria-expanded`/`aria-controls`, and closes on link, Escape and outside click.

## Honest states

- Feed warming/offline and stale data are labelled in the UI; age is
  server-measured (`/api/pulse` carries `age` and `age_state`).
- Cached research (e.g. the CHoCH backtest) reports `as_of`, `age_days` and
  `stale` instead of implying it is live.
- Unconfigured sign-in/payments show "temporarily unavailable" and keep the
  free terminal usable.
- A provider 401 (Dhan) is shown as "needs re-authentication", cached for
  5 minutes, and never echoes provider credentials.
