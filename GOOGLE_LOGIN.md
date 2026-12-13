# Google login — one-time setup (about 3 minutes)

The code is complete. Google login goes live the moment the server has a
**Google OAuth Client ID**. Google only issues that to the owner of a Google
account, so this one step is yours:

1. Open <https://console.cloud.google.com/apis/credentials> (sign in with the
   Google account you want to own the app).
2. Create/select a project (any name, e.g. `bharat-market-lab`).
3. **Create credentials → OAuth client ID → Web application.**
4. Under **Authorized JavaScript origins**, add every origin you serve from:
   - `http://localhost:8810` (local)
   - your public URL, e.g. `https://def-contracting-backgrounds-cables.trycloudflare.com`
     (note: quick-tunnel URLs change on restart — add the permanent one, e.g.
     `https://indianmarketlive.com`, once the domain is live)
5. Copy the **Client ID** (looks like `123456789012-abcXYZ.apps.googleusercontent.com`).
   The client *secret* is **not** needed by this app.
6. Put it in `.env` (next to the Dhan keys):

   ```
   GOOGLE_CLIENT_ID=123456789012-abcXYZ.apps.googleusercontent.com
   ```

7. Restart the server:
   `launchctl kickstart -k gui/$(id -u)/com.bharatmarketlab.server`
8. Open `/login.html`, sign in, and confirm:
   - the top bar on `/landing.html` shows your photo + name,
   - `curl http://localhost:8810/api/auth/me` returns your user,
   - `data/users.json` now contains your account.

## How it works

- The browser's Google button returns an ID token; the server verifies it
  against Google's tokeninfo endpoint (audience = your Client ID, issuer,
  expiry, `email_verified`) before creating any session — a forged token
  cannot sign in.
- Sessions are HMAC-signed, HttpOnly cookies (7 days). The signing secret
  auto-generates into `data/.session_secret` (gitignored, mode 600), or set
  `SESSION_SECRET` yourself.
- Per-user data today: profile + personal watchlist
  (`/api/user/watchlist`). Users live in `data/users.json`.
- Optional hardening: `AUTH_REQUIRED=1` makes paper-trading write endpoints
  return 401 unless signed in. Default off so local automation is unaffected.
- Unknown Client ID = login page honestly says "not configured" instead of
  pretending. The terminal works fine without sign-in.

Execution remains **MANUAL_ONLY**: sign-in touches no broker, ever.
