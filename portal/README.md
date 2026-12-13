# Member portal (app.matthtc.com)

The members' area: log in, submit a strategy with a pre-registered test plan, follow its
review, backtest and paper record, and see the firm's paper book.

- **Front end (this folder):** static HTML/CSS/JS with no build step, no framework and no CDNs. It is a Vercel
  project of its own (`matthtc-app`, scope `deo-favente-corp`) on `app.matthtc.com`.
- **Back end:** runs on the firm's Mac mini. It implements [docs/API.md](docs/API.md) and is reachable at
  `https://mtc-api.andrew.id` (through a tunnel, so no open ports). It trusts the email from the
  password page through signed headers: see "Sign-in" in docs/API.md.
  Vercel proxies `app.matthtc.com/api/*` to it (`vercel.json`), so the browser sees one origin:
  first-party session cookie, no CORS.
- **Demo:** `https://app.matthtc.com/?demo=1` runs against a fake backend in the browser, under a
  "DEMO DATA" banner. Login `demo@example.edu` / `demo-password`, invite code `DEMO`.

**Password gate:** `middleware.js` puts the whole site, including `/api/*`, behind one portal
password. It allows 3 wrong tries per visitor IP and 50 in total, in a rolling 7 days, and a
correct password gives a signed 30-day cookie. The password's scrypt hash and the cookie key
live only in Vercel env vars (`GATE_PASSWORD_HASH`, `GATE_SECRET`). Failed tries are stored in
the private Blob store `matthtc-gate` under `fails/`; delete them there to lift a lockout. The form also asks
for an email. It isn't checked (the password is shared), only recorded: see who entered with
`vercel env pull .env.local --environment production && node tools/logins.mjs [days]`. To
change the password, replace `GATE_PASSWORD_HASH` (format `scrypt$N$r$p$salt_b64$hash_b64`) and
redeploy.

Run it locally with `python3 -m http.server -d portal 8000` and open `http://localhost:8000/?demo=1`.

Deploy: `cd portal && vercel deploy --prod --yes --scope deo-favente-corp`. Like the main site,
it doesn't deploy on git push.

Security notes for the back end:
- Session cookie `HttpOnly; Secure; SameSite=Strict`, plus the `X-MTC: 1` header check on writes.
- Passwords hashed with argon2id or scrypt; rate-limit login and signup.
- Never run member code from the portal. Submissions point to a commit, and backtests run only in
  the cluster's sandboxed workers, after a founder moves the strategy to `backtest`.
- The front end escapes everything it displays and sends a strict CSP (no inline scripts or
  styles), but the back end should still store text as given and treat it as untrusted.
