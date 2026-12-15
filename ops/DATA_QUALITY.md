# Data quality contract

This document is the operator reference for **where every market number came
from, how old it is, and what it is allowed to mean**. It describes the code in
`sm/quote_contract.py`, `sm/option_chain.py`, `sm/global_market.py`,
`sm/feed.py`, `sm/health.py` and `sm/breakers.py`.

Bharat Market Lab is a **paper-only research and education** product. Nothing
here is a quote guarantee, an execution price, or investment advice. The site
never places orders, never signs anyone in to a broker, and never presents a
derived statistic as an official exchange print.

## 1. Status vocabulary

One vocabulary is shared by quotes, indices, global instruments, option-chain
snapshots and health rows.

| Status | Meaning | Usable in a derived score? |
| --- | --- | --- |
| `fresh` | Within the source/session freshness window. | Yes |
| `delayed` | Older than the fresh window but inside the delayed window. | Yes, but must be disclosed |
| `closed` | An official close / last print for a closed session, within `CLOSED_MAX_AGE_SEC`. `is_live` is always false. | Yes, for that session |
| `stale` | Older than the relevant delayed window, or a closed value older than the closed window. The raw value may still be shown, explicitly labelled. | **No** |
| `unavailable` | The provider did not give a usable value at all (missing quote, empty response, all sources failed). | **No** |
| `invalid` | A value arrived but is not a valid market number (zero/negative price, infinite value, corrupt change). Raw provider value is preserved for diagnosis. | **No** |
| `unverified` | Neither a trustworthy source timestamp nor a receipt timestamp exists, so age cannot be stated. | **No** |

`USABLE_STATUSES = fresh, delayed, closed`.

`is_live` is stricter than `fresh`: it requires `status == "fresh"` **and** an
open session **and** a quoted value. A closed-session official close is never
"live", even when it is only a minute old.

## 2. Timestamps and provenance

Every quote-shaped payload carries:

| Field | Meaning |
| --- | --- |
| `source_time` | The provider's own quote/bar instant, UTC ISO, only when trustworthy. `None` when the provider gives none. |
| `source_time_ist` | Same instant rendered in IST. |
| `fetch_time` | When **this server received** the value, UTC ISO. Never a substitute for `source_time`. |
| `age_sec` | Age from `source_time` when present, otherwise server receipt age. Clamped at zero. |
| `freshness_basis` | `source_time`, `fetch_time_only`, or `none`. Tells the reader which clock `age_sec` used. |
| `source_time_quality` | Provider hint such as `provider`, `provider_live`, `daily_bar_close`, `unavailable`. Diagnostic only. |
| `value_kind` | `last_trade`, `official_close`, `session_snapshot`, `indicative`, etc. |
| `served_at` | When this response was assembled. Useful for comparing two endpoints captured at different moments. |

Rules:

- Naive datetimes, unzoned strings, date-only strings (`YYYY-MM-DD`), zero and
  non-finite epochs are **rejected**, not guessed into a timezone.
- Provider epochs in milliseconds are converted once, at the boundary.
- `unverified` is reserved for the case where **no** timestamp exists. Do not
  use it for "I forgot to pass a time".
- Raw provider time fields that failed validation may be kept in internal
  diagnostics (`provider_time_raw`), but are not presented as quote times.

### Upstox public quotes

Upstox's public quote endpoint supplies `lastTradeTime` without a timezone,
`timestamp` that is not a reliable exchange instant, and `ohlc.ts` that is the
day start. None of those is a trustworthy quote instant. Those quotes therefore
carry `source_time=None`, `source_time_quality="unavailable"` and
`freshness_basis="fetch_time_only"`; age is server receipt age and the UI says
so. The raw provider fields stay available for diagnosis only.

## 3. Freshness thresholds

Default windows (seconds), measured on `age_sec`:

| Session | Fresh up to | Delayed up to | Beyond |
| --- | --- | --- | --- |
| `open` | 60 | 300 | stale |
| `pre-open` | 120 | 900 | stale |
| `closed` | 900 | 21600 | stale |
| `unknown` | 120 | 900 | stale |

Per-source overrides for active sessions:

| Source | Open | Pre-open |
| --- | --- | --- |
| Upstox | 30 / 180 | 60 / 300 |
| Yahoo | 120 / 600 | 180 / 900 |
| NSE | 180 / 900 | default |

Closed sessions have an absolute cap: a closed value older than
`CLOSED_MAX_AGE_SEC` (default **4 days**) is `stale`, even though the exchange
is shut. A Friday close is still the latest official close on Sunday; a
month-old cached print is not.

Environment overrides (names only; values belong in `.env`):

`BML_FRESH_OPEN_SEC`, `BML_DELAYED_OPEN_SEC`, `BML_FRESH_PREOPEN_SEC`,
`BML_DELAYED_PREOPEN_SEC`, `BML_FRESH_CLOSED_SEC`, `BML_DELAYED_CLOSED_SEC`,
`BML_CLOSED_MAX_AGE_SEC`.

## 4. Numbers and display

- `change` and `pct` are Decimal-backed (`last − prev`, then
  `100 × (last/prev − 1)`), so binary floating point cannot turn a flat tape
  into `-0.0`.
- Negative zero is normalised to `+0.0` in every numeric field.
- Missing or invalid inputs are `None`, never `0`. A missing price does not
  become "unchanged"; a missing previous close does not fabricate a change.
- `pct_display` is the only display string the API promises:
  - `None → "—"`
  - zero → `"0.00%"`
  - `|move| < 0.01%` → basis points, e.g. `"−0.31 bp"` (never `-0.00%`)
  - otherwise two decimals with an explicit sign, e.g. `"+0.04%"`, `"−0.25%"`
- Front-end fallbacks mirror these rules. If a page ever has to format a raw
  number itself, it must still suppress `-0.00%` and show `—` for `None`.

## 5. Surface-by-surface

### Indices, landing board, terminal, `/api/tick`

`sm/feed.index_quote()` is the single source for NIFTY, BANKNIFTY and SENSEX
quotes. `/api/pulse`, `/api/tick`, `/api/sm/quote` and the terminal board all
read the same stored row and recompute status at read time. This prevents the
landing page and the terminal from showing different values for the same
benchmark.

- `pct`, `change`, `prev_close`, `pct_display`, `pct_bps`, `source`,
  `source_time`, `fetch_time`, `age_sec`, `status`, `freshness_basis`,
  `value_kind`, `is_live`.
- A row with no `ltp` is omitted from `/api/pulse` indices rather than shown as
  zero; `/api/tick` returns it with `ltp=None`, status `unavailable`.
- The board's aggregate status is the worst row status. One stale index cannot
  be hidden by calling the payload "live".
- Terminal pulse cards always print a freshness word (`live · 12s old`,
  `delayed · 2m old`, `stale … — not current`). A row with no status says
  `status unknown — not current` rather than silently showing a number.
- Landing heat sectors use the equal-weighted constituent average described
  below. `/api/horizon` and `/api/sector` use official sector indices — the
  pages state which basis they are showing and must not mix them.

### Sector breadth (landing `/api/pulse`)

- `basis="constituent_average"`, `official=false`.
- Counts only constituents with a usable printed `pct`; unpriced names are
  excluded rather than counted as flat.
- Payload reports `n` (priced), `n_priced`, `n_total`, `n_unpriced`,
  `up`, `down`, `unchanged`, plus `pct_display`.
- A sector with no priced constituents has `pct=None`, `pct_display="—"`;
  the landing page skips it from the heat grid and discloses the skipped count.
- This is **calculated breadth, not an official NSE/BSE sector index**.

### Official sector views (`/api/horizon`, `/api/sector`)

- `breadth_basis="official_sector_index"`, `official_sector_indices=true`.
- The index value comes from the provider's sector index; stock rows carry
  their own quote envelopes.
- `stale_sectors` / `stale_stocks` count rows not usable as current.
- `served_at` is included so a page can show when the response was assembled.
- Stock rows with no price stay `unavailable`; they are not assigned a move.

### Global markets (`/api/global`)

Source: Yahoo chart endpoints, one request per instrument, bounded parallelism,
no retries on rate limits.

- Each instrument keeps its own `source_time`, `fetch_time`, `age_sec`,
  `status`, `freshness_basis`, `value_kind`, `is_live`.
- Yahoo's chart meta often has `marketState=None`. When it does, the session is
  inferred from `currentTradingPeriod.regular`: before the next start the last
  print is a completed `closed` session (usable for a few days), inside the
  period it is `open`. After the end, the print counts as today's `closed`
  official close only when `regularMarketTime` is at/after that period's start;
  if it predates the period (the provider never updated for today) the session
  stays `unknown` and freshness marks the quote `stale` instead of dressing an
  old print up as a close.
- Futures such as ES/NQ/YM can omit the forming daily bar. The code compares
  the live quote date with the last daily bar date before deciding whether the
  live price or the last closed bar is "today". When the live quote is newer,
  `source_time_quality="provider_live"`.
- If today's bar is present and its close exactly matches Yahoo's live quote,
  the live quote instant is used as `source_time` (the bar timestamp is only the
  session start). If the two prices disagree, the conservative bar timestamp is
  kept and `source_time_quality="daily_bar_close"`. The `last`/`prev` pair is
  never mixed across the two cases.
- The global board passes an explicit, documented freshness window because
  public Yahoo global quotes are routinely delayed by several minutes: fresh
  within **180 s**, delayed up to **1200 s (20 min)**, stale beyond. Normal
  quotes keep the source/session table above. Names:
  `BML_GLOBAL_FRESH_SEC`, `BML_GLOBAL_DELAYED_SEC`.
- `as_of` is the server fetch time for the board; `served_at` is the response
  time. Freshness is recomputed on every response, including cache hits, so a
  cached board cannot keep claiming fresh after its quotes age out.
- Closed-session instruments are `closed` / `official_close`, never live.
- Impact score eligibility: weighted drivers need a valid `last`/`prev` pair
  and a `USABLE_STATUS` (`fresh`, `delayed`, `closed`). `stale`, `unavailable`,
  `invalid` and `unverified` drivers are excluded and listed with a reason.
  Remaining weights are renormalised.
- If usable weight coverage is below **60%**, the score is withheld:
  `available=false`, `score=null`, `label="UNAVAILABLE"`, and the meaning says
  the score is withheld. The UI shows `—`, not a neutral 0.
- Each driver also carries `score_contribution`, which is its weighted z scaled
  exactly like the final score (`50 × contribution / used weight`). The
  displayed per-driver points add up to the reported score within rounding
  tolerance; raw `contribution` is kept for diagnosis.
- The score formula and the sign/weight of every driver are disclosed on the
  page. It is a lean on the global backdrop, not a forecast.

### Option chain (`/api/optionchain`, `engines/options_engine.py`)

Source: Upstox strategy chain. Snapshot TTL is 12 seconds. The provider's
`lastUpdated` (or the underlying's `ltt`) is the snapshot time; each contract
row has no provider timestamp, so rows carry `source_time=None` and
`time_basis="chain_snapshot"` and belong to the snapshot, not to an invented
per-contract tick.

Row rules:

- `ltp` missing, zero or negative → `None`; the raw provider value is kept in
  `ce_ltp_raw` / `pe_ltp_raw`.
- IV missing, zero/negative, or outside the plausible range **0.01–500%**
  → `None`; raw value kept in `ce_iv_raw` / `pe_iv_raw`;
  `ce_iv_invalid` / `pe_iv_invalid` set. A zero IV is never used as "at the
  money" or replaced with a default.
- Intrinsic value is computed from spot and strike. A premium below intrinsic
  is flagged (`ce_below_intrinsic` / `pe_below_intrinsic`) but the provider
  print is **preserved**, never silently replaced.
- Junk or non-positive strikes are skipped. Negative OI/volume clips to zero;
  junk numbers become `None`, not zero.
- PCR uses provider full-chain totals when both are present
  (`pcr_scope="provider_full_chain"`), else the sum of strike-map rows
  (`"sum_of_strike_map_rows"`). If call OI is zero, PCR is `None`; it is not
  rendered as a bearish 0.0. A second PCR restricted to the returned strikes is
  reported as `pcr_returned` / `pcr_returned_scope="returned_strikes_only"`.
- Max pain is computed on the **full provider strike map** (`max_pain`,
  `max_pain_scope="provider_strike_map"`) and separately on the **displayed
  window** (`max_pain_returned`, `max_pain_returned_scope="returned_strikes_only"`).
  They can legitimately differ; the UI must show the scope.
- Support/resistance use OI on the correct side of spot only
  (`levels_scope="strike_map_side_constrained"`); no OI on that side means
  `None`.
- Requesting an explicit expiry that the provider does not list is an error;
  the code does not silently substitute another expiry.
- Snapshot and spot freshness use the shared contract. The UI shows snapshot
  status/time/age/source/fetched/basis, and flags rows with `below intrinsic`
  or `IV n/a`. It does not claim a live chain when the snapshot is closed or
  stale.

The options engine refuses to generate a setup when the snapshot or spot status
is `stale`, `invalid`, `unavailable` or `unverified`, and refuses a contract
below intrinsic. It reports `missing_data` entries instead of filling gaps.
Missing IV means greeks are `None` (`iv_source="unavailable"`,
`greeks_basis="unavailable"`); there is **no 15% default IV**. Every result is
`execution_mode="MANUAL_ONLY"`.

### Health (`/api/health`)

Three separate questions, never conflated:

1. **Source reachability** (`items`, `summary`): can we reach each provider
   right now? `backoff` means the circuit breaker is open, not proof the
   provider is down.
2. **Data freshness** (`data_freshness`): how old is the data actually being
   served? Checks cover the terminal tape cycle, the three index envelopes, the
   global board cache (without triggering a fetch) and the cached option-chain
   snapshot (`OC.cached_snapshot`, age/status recomputed at read time from the
   provider snapshot instant; the last probe meta is only a fallback). The
   global-board check follows the
   **weighted** inputs: a closed overnight market is not a failure, and a stale
   weightless row cannot make the whole board look broken. Its age is the
   oldest weighted input age, not the oldest decorative row.
3. **Provider circuit breakers** (`providers`): per-provider state, failure
   counts, cooldown and last error.

`/api/health` may return a cached payload; freshness and breaker views are
recomputed at read time without provider calls. `?refresh=1` forces probes.
`backoff` counts as degraded, and a critical provider in `backoff` counts as a
partial outage. Health never exposes secrets, tokens, cookies or stack traces;
`/api/alerts/status` exposes only safe counts and a boolean error flag.

### Circuit breakers (`sm/breakers.py`)

- One in-memory breaker per provider (`yahoo`, `upstox`, `nse`, `dhan`, `news`,
  `tickertape`, `screener`, `wikipedia`, …).
- Default failure threshold **3**, base cooldown **60 s**, rate-limit cooldown
  **120 s**, maximum cooldown **600 s**.
- Rate-limit responses (`429`) and authentication failures (`401`/`403`) open
  the breaker immediately with at least the rate-limit cooldown; they are not
  retried in a tight loop.
- Otherwise the first open after 3 failures uses
  `base × 2^(failures−1)`, capped at 600 s — i.e. **240 s** at the default
  threshold, not 60 s. Subsequent failure streaks back off exponentially.
- After the cooldown, exactly one half-open probe is allowed. Success closes
  the breaker and resets the cooldown; failure re-opens it with the next
  backoff.
- Breaker state is **separate** from data freshness. A closed breaker does not
  make old data fresh; an open breaker does not prove the provider is down.
- Environment names: `BML_BREAKER_FAILS`, `BML_BREAKER_COOLDOWN_SEC`,
  `BML_BREAKER_RATELIMIT_SEC`, `BML_BREAKER_MAX_COOLDOWN_SEC`.

## 6. Safe comparison procedure

Use this when checking the site against a provider screenshot or another
display. It is read-only; never place an order or trigger an alert to "test"
a value.

1. **Freeze the moment.** Capture `served_at` from the API response and the
   provider timestamp together. Do not compare a quote from 10:00 with a
   provider print from 10:05.
2. **Read the basis first.** If `freshness_basis="fetch_time_only"`, the age is
   server receipt age, not an exchange tick. Upstox public index quotes always
   look like this.
3. **Check status before value.** A `stale` or `closed` value can be the last
   real print, but it is not a current live quote. Compare like with like.
4. **Compare the same scope.** In options, `pcr` is the full provider chain
   while `pcr_returned` is the displayed window; `max_pain` is the full strike
   map while `max_pain_returned` is the window. Never compare one to the other
   without saying which scope you used.
5. **Compare the same breadth.** Landing sector heat is equal-weighted
   constituent breadth; `/api/horizon` and `/api/sector` show official sector
   indices. They are allowed to differ.
6. **Recompute, don't trust the display.** For an index: `change = last − prev`
   and `pct = 100 × (last/prev − 1)`. For breadth: average only the priced
   constituents and confirm `n_priced`. For impact: confirm every driver's
   status is usable and that the weights were renormalised.
7. **Record differences honestly.** If a provider print and the site disagree,
   note the source, scope, status and time of each. Do not "fix" a discrepancy
   by copying a live value into a fixture or by loosening a status label.

## 7. Tests and fixtures

- Test command: `python -m unittest discover -s tests`.
- Tests use synthetic fixtures and fake transports; they make **no provider
  calls**. Fixture values are test-only and must never be pasted into
  production data, a cache file, or a default.
- Regression tests cover: status vocabulary and thresholds; naive/date-only
  timestamp rejection; negative-zero and basis-point display; fetch-time-only
  quotes; closed-session classification; index aliases and per-row envelopes;
  priced-only sector breadth; global impact exclusion/coverage; option-chain
  intrinsic/IV/PCR/max-pain scopes, malformed rows and stale/closed snapshots;
  engine refusal and no default IV; breaker thresholds, half-open probes and
  Dhan 401 short-circuiting; health `backoff` and freshness separation.
- `web/index.html` is a byte-identical mirror of `web/terminal.html`; keep them
  in sync (`diff -q web/terminal.html web/index.html`).

## 8. Known limits

- NSE direct endpoints can return `403` from some networks. The site then uses
  the remaining providers and labels missing data; it does not fabricate NSE
  values.
- Upstox WebSocket needs a valid Upstox OAuth token. Without it, the terminal
  uses supported REST quotes and the health page shows the gap.
- Dhan ticks/account reads require a valid token and an active Data API plan.
  An expired token returns `401`/`DH-901`; the breaker backs off and health
  shows `backoff` rather than retrying forever.
- Google sign-in and Razorpay checkout are scaffolding only until real
  credentials are configured. Payments, subscriptions, sign-in, real orders,
  email alerts and deployment are **not** enabled by this data-quality work.
- Yahoo data, Upstox snapshots and NSE sector indices are third-party data;
  licensing and redistribution terms remain the operator's responsibility.
