# Member portal API (app.matthtc.com)

The front end in `portal/` is static files on Vercel. Every request it makes goes to
`/api/...` on its own origin. Vercel forwards `/api/*` to the backend at `https://api.matthtc.com/api/*`
(`portal/vercel.json`). The backend runs on a Mac mini, reached through a Cloudflare Tunnel or
Tailscale Funnel, so no port is opened on the mini.

Because the browser sees one origin, the backend needs **no CORS** and its session cookie is
first-party.

## Conventions

- JSON in and out, `Content-Type: application/json`. Times are ISO 8601 strings; money is
  dollars as numbers.
- Errors return a 4xx or 5xx status with `{"error": "human-readable message"}`. The front end
  shows the message as is, so write it for a person.
- **Session:** a successful login or signup sets
  `mtc_session=<random 32+ bytes>; HttpOnly; Secure; SameSite=Strict; Path=/; Max-Age=1209600`.
  Store sessions server-side and send only the random id in the cookie, not a JWT. Logout
  deletes the session.
- **CSRF:** every request that changes state (`POST`, `PUT`, `DELETE`) carries the header
  `X-MTC: 1`. Reject such requests without it (403). With the SameSite=Strict cookie, this
  is enough.
- `401` means not logged in; the front end then shows the login page. `403` means logged in
  but not allowed.
- **Roles:** `member` or `founder`. Founders can see and review every strategy.
- **Rate limits:** login and signup at 10 a minute per IP and per email. Answer `429` with an
  `error` message when the limit is hit.

## Auth

### `POST /api/auth/signup`
```json
{"invite_code": "ABCD-1234", "name": "Ada Lovelace", "email": "ada@illinois.edu", "password": "..."}
```
Requirements:
- Invite codes are single-use and issued by founders.
- Passwords are at least 12 characters, stored with argon2id or scrypt.
- `email` is unique, compared case-insensitively.

Returns `201` with the user object (as for `/api/me`) and sets the session.

### `POST /api/auth/login`
```json
{"email": "ada@illinois.edu", "password": "..."}
```
`200` with the user object and the session cookie. If the email or password is wrong, return `401` with the same message
whichever one was wrong.

### `POST /api/auth/logout`
`204`. Clears the session.

### `GET /api/me`
```json
{"id": "u_123", "name": "Ada Lovelace", "email": "ada@illinois.edu", "role": "member",
 "school": "UIUC", "joined": "2026-12-12T18:00:00"}
```

## Strategies

A strategy is a member's proposal. Its life:
`submitted -> in_review -> (changes_requested | rejected | backtest) -> paper -> live`.
Members create submissions and edit them while the status is `submitted` or `changes_requested`. Founders move the status on.

The portal never runs code, and the backend must not run member code either, except in the
cluster's sandboxed worker. A submission is a pointer to a git commit plus a config.

### Strategy object
```json
{
  "id": "s_42",
  "name": "micro-pead",                       // slug: [a-z0-9-]{3,40}, unique per owner
  "title": "Post-earnings drift in micro-caps",
  "owner": {"id": "u_123", "name": "Ada Lovelace"},
  "status": "in_review",
  "hypothesis": "Why it should make money and who is on the other side.",
  "data": "Which data, from when, point in time how.",
  "test_plan": {                              // pre-registered: fixed before any result is seen
    "metric": "net long-minus-benchmark Sharpe",
    "threshold": "deflated Sharpe >= 0.95",
    "in_sample": "2014-2020",
    "out_of_sample": "2021-2026",
    "trials": 1
  },
  "repo_url": "https://github.com/someone/repo",
  "commit": "40-hex-sha",
  "entry": "package.module:ClassName",
  "params_toml": "kind = \"sue\"\nhold_days = 60\n",
  "created": "2026-12-12T18:00:00",
  "updated": "2026-12-12T18:00:00",
  "reviews": [{"by": "Zach", "at": "2026-12-13T10:00:00", "decision": "changes_requested",
               "note": "Count the parameter variants you tried."}],
  "backtest": null,                           // or a Backtest object, once a founder has run it
  "paper": null                               // or {"start": "2026-12-14", "status": "OK"}
}
```

### `GET /api/strategies`
Members get their own strategies; founders get all of them. The response is
`{"strategies": [Strategy, ...]}`, newest first. `reviews` and `params_toml` may be left out of the list.

### `POST /api/strategies`
Body: the editable fields, which are `name`, `title`, `hypothesis`, `data`, `test_plan`,
`repo_url`, `commit` and `entry`; `params_toml` is optional. The response is `201` with the Strategy, whose
status is `submitted`.

Validate the following, and reject with `400` and a message:
- `repo_url` is https.
- `commit` is 40 hex characters.
- `entry` matches `^[A-Za-z_][\w.]*:[A-Za-z_]\w*$`.
- `params_toml` parses.
- Every text field has a length cap.

### `GET /api/strategies/{id}`
The full Strategy. `404` if it doesn't exist, or if it isn't yours and you aren't a founder.
A 404 in both cases avoids revealing which ids exist.

### `PUT /api/strategies/{id}`
The same body as POST. Allowed only for the owner, and only while the status is `submitted` or
`changes_requested`; otherwise `409`. Editing after `changes_requested` sets the status back to
`submitted`.

### `POST /api/strategies/{id}/review` (founders)
```json
{"decision": "in_review | changes_requested | rejected | backtest | paper | live", "note": "..."}
```
Appends a review and sets the status. A move to `live` still needs the founder-reviewed edit
of `allocations.toml` in the engine repo: the portal records the decision but doesn't enact it.

### Backtest object
```json
{"ran_at": "2026-12-13T12:00:00", "start": "2014-01-01", "end": "2026-12-10",
 "net_ann_return": 0.053, "ann_vol": 0.063, "sharpe": 0.85, "deflated_sharpe": 0.96,
 "max_drawdown": 0.124, "trials_counted": 30, "notes": "..."}
```

### `GET /api/strategies/{id}/paper`
The paper record. It uses the same fields as `engine/reports/pead-paper/<name>/daily.csv`, written by
`mtc pead-paper`. Return `404` if the strategy isn't on paper.
```json
{
  "start": "2026-12-14", "status": "OK", "dry_run": false,
  "daily": [{"session": "2026-12-14", "equity": 12.5, "day_pnl": 12.5, "drawdown": 0.0,
             "names": 3, "long_dollars": 1599.0, "hedge_dollars": -1280.0, "fills_today": 4}],
  "positions": {"OXM": 24, "IWM": -6},
  "queued": [["DOX", "buy", 12]]
}
```

## Firm (all logged-in users)

### `GET /api/firm/paper`
The firm book's paper record (`pead-v1`), in the same shape as above. Members see it as the
example of what a passing strategy's paper run looks like.

## Health

### `GET /api/health`
`200 {"ok": true, "version": "..."}`, with no login needed. The front end calls it to tell the
user whether the backend is connected.
