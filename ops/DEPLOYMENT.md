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
