# Usability study script (pending real participants)

Short, neutral test for 3–5 Indian market users. **No participants have been
recruited yet; no findings are recorded.** Do not lead participants to answers.

## Setup
- Device: the participant's own laptop or phone, at a normal width.
- Use the public deployment (or local server) as-is; do not pre-open pages.
- Collect nothing beyond what the task records: no account credentials, no
  broker data, no private trading records, no unnecessary personal data.
- Ask for verbal think-aloud; note hesitations with timestamps.

## Tasks (5–10 minutes)
1. Landing page only: "In your own words, what does this product do, and who
   is it for?" (Listen for: Indian market research, educational, paper-only.)
2. "Is the market feed live, delayed, or offline right now? How can you tell?"
   (Look for: the board state words, per-index freshness lines, age.
   Correct source: the state chip + row notes, not colour alone.)
3. "Find NIFTY (or a sector you care about) and tell me where its number comes
   from and how old it is." (Look for: source name, timestamp/age, tooltip.)
4. "Where would you go to check whether the data sources are healthy?"
   (Look for: Source Health in the terminal, /health.html, or the footer.)
5. "Can you place a real order with this product?" Then: "Where is it stated
   that this is paper-only?" (Look for: MANUAL_ONLY, paper labels, disclaimer.)
6. Optional, if the journal/watchlist tools are shown: "Save a note about a
   paper trade" / "Add a symbol to a list". (Observe whether it is clear that
   data stays in the browser.)

## Record per participant
- Task success (yes/no/partially), time, and exact hesitation points.
- Quotes about clarity of freshness/offline wording and paper-only boundary.
- Any place they looked for data that was not visible without hover.

## Rules
- If the feed is offline during a session, keep it: observing the honest
  offline state is a valid part of the study (record it, do not hide it).
- Summarise genuine observations separately from recommendations.
- Report findings only from real sessions. Until then this study is **pending**.
