# Member portal API (app.matthtc.com)

The front end in `portal/` is static files on Vercel. Every request it makes goes to
`/api/...` on its own origin. Vercel forwards `/api/*` to the backend at `https://mtc-api.andrew.id/api/*`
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
- **Lists:** endpoints that can return many items take `?limit=` (default 50, at most 100)
  and `?cursor=`, and return `next_cursor` (`null` on the last page).
- **Quotas:** every user has daily limits on compute, AI tokens and storage. A request that
  would go over is refused with `429` and a message saying which limit and when it resets.

## Sign-in: the portal vouches for the email (the main way in)

The portal no longer shows its own login form. Members get past the password page at
app.matthtc.com by typing their email and the firm's shared portal password; after that, every
`/api/*` request Vercel forwards to you carries three headers:

| Header | Value |
|---|---|
| `X-MTC-Gate-Email` | the member's email, lowercased |
| `X-MTC-Gate-Time` | unix seconds when Vercel sent the request |
| `X-MTC-Gate-Sig` | base64url (no `=` padding) of HMAC-SHA256 over `"<email>\n<time>"`, keyed with `GATE_BACKEND_SECRET` |

Zach sends you `GATE_BACKEND_SECRET` privately. Put it in the backend's env, never in git.

On every request:
1. If all three headers are present, recompute the signature and compare in constant time
   (`hmac.compare_digest`). Reject with 401 if it doesn't match or if `|now - time| > 300`.
2. If it matches, the caller is that email. If there's no user with that email yet, create one
   (`role: "member"`, `name` = the part before `@`). Record an audit entry the first time.
3. If the headers are missing, fall back to the `mtc_session` cookie (the auth below), which
   founders can still use for scripts. If neither works, answer 401 with a human `error`
   message: the portal shows it.

```python
import hmac, hashlib, base64, time
def gate_email(h, secret: bytes):
    email, t, sig = h.get("x-mtc-gate-email"), h.get("x-mtc-gate-time"), h.get("x-mtc-gate-sig")
    if not (email and t and sig) or not t.isdigit() or abs(time.time() - int(t)) > 300:
        return None
    want = base64.urlsafe_b64encode(hmac.new(secret, f"{email}\n{t}".encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
    return email if hmac.compare_digest(want, sig) else None
```

**Who is a founder?** The email isn't verified: anyone with the shared password can type any
address. Everyone who signs in this way is a `member` by default. Only promote an email to
`founder` by hand in the database, and remember that whoever knows the shared password could
type a founder's email. Until Zach decides otherwise, keep founder-only actions (reviews, admin,
pause) to the few founder emails, and log every one of them to the audit log with the time and
the request's `X-Forwarded-For`.

The portal checks `GET /api/me` first; when it answers 200 the member is in.

## Auth (password accounts, now the fallback)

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
 "school": "UIUC", "joined": "2026-12-12T18:00:00",
 "quotas": {"cpu_hours_day": 20, "cpu_hours_used": 3.2, "concurrent_jobs": 2,
            "ai_tokens_day": 2000000, "ai_tokens_used": 41000,
            "storage_mb": 1024, "storage_used_mb": 12.5, "resets_at": "2026-12-13T00:00:00"}}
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

## Jobs: running code on the firm's machines

A job is one piece of work on the cluster: a backtest, an event study, a parameter sweep or a
paper replay. The backend queues it, runs it in a sandbox on a research machine and keeps the
result. The browser never runs anything, and never talks to the cluster directly.

**Who can start what:**
- Jobs that use only firm code (`event_study` on a firm signal, `firm_backtest` of a firm
  strategy) can be started by any member, within their quota.
- Jobs that run a member's code (`backtest`, `sweep` or `paper_replay` of a strategy) can be
  started only when that strategy's status is `backtest`, `paper` or `live`. Reaching those
  statuses means a founder has reviewed the code at that exact commit. A job always runs the
  strategy's stored commit, never a newer one.
- Founders can start anything.

### Job object
```json
{
  "id": "j_901", "type": "backtest", "status": "running",
  "owner": {"id": "u_123", "name": "Ada Lovelace"},
  "strategy_id": "s_42", "commit": "40-hex-sha", "data_version": "sha256:...",
  "params": {"start": "2014-01-01", "end": "2026-12-10"},
  "created": "...", "started": "...", "finished": null,
  "limits": {"cpus": 4, "memory_gb": 8, "timeout_s": 3600, "disk_mb": 2048},
  "usage": {"cpu_seconds": 812.4, "max_memory_mb": 2310, "wall_seconds": 240},
  "machine": "research-2",
  "error": null,
  "summary": null
}
```
- **`status`** is one of `queued`, `preparing`, `running`, `succeeded`, `failed`, `cancelled`,
  `timed_out` or `rejected`. `rejected` means the job failed a check before it ran, such as
  the commit not matching or a quota.
- **`summary`** is set once the job succeeds. For a backtest it is a Backtest object (see above).
- **`error`** is a message for people. Stack traces go in the log, not here.

### `POST /api/jobs`
```json
{"type": "backtest | sweep | paper_replay | event_study | firm_backtest",
 "strategy_id": "s_42",
 "params": {"start": "2014-01-01", "end": "2026-12-10"}}
```
- **`params` per type:**
  - `backtest`: `start`, `end`.
  - `sweep`: `grid`, which maps a parameter name to a list of at most 10 values, with at most 200 combinations in all.
  - `paper_replay`: `start`.
  - `event_study`: `kind`, `universe`, `horizons`, `quantiles`.
  - `firm_backtest`: `strategy`, which names one of the firm configs.
- **Response:** `202` with the Job.
- **Validation:** check params against a schema and reject unknown keys. Members get at most
  `concurrent_jobs` jobs queued or running at once.

### `GET /api/jobs`
Your jobs, or every job for founders, newest first. The response is `{"jobs": [...], "next_cursor": ...}`.
Filters: `?strategy_id=`, `?status=`.

### `GET /api/jobs/{id}`
The Job. Returns `404` unless it's yours, or you are a founder.

### `GET /api/jobs/{id}/log?offset=0`
Returns `{"text": "...", "next_offset": 18234, "done": false}`.
- The front end polls every 2 seconds while `done` is false.
- Keep at most 1 MB of log per job; anything over that is dropped from the middle.
- Strip ANSI escape codes. The front end shows the text as plain text.

### `POST /api/jobs/{id}/cancel`
`202`. The sandbox is stopped and the status becomes `cancelled`.

### `GET /api/jobs/{id}/artifacts`
Returns `{"artifacts": [{"name": "report.json", "bytes": 48213, "sha256": "...", "content_type": "application/json"}]}`.
Only these file types are kept: `.json`, `.csv`, `.txt`, `.md` and `.png`. Each file is at most 50 MB, and a
job's files total at most 200 MB.

### `GET /api/jobs/{id}/artifacts/{name}`
The file, sent with `Content-Disposition: attachment`, `X-Content-Type-Options: nosniff` and
`Content-Security-Policy: sandbox`. `name` must be one of the listed names exactly. Don't treat
it as a path.

## Data

### `GET /api/datasets`
Firm datasets (metadata only), plus your own uploads:
```json
{"datasets": [
  {"id": "firm:prices-daily", "owner": "firm", "title": "US daily bars", "rows": 8681601,
   "start": "2012-01-03", "end": "2026-12-10", "version": "sha256:...", "downloadable": false,
   "notes": "Research only; licensing does not allow redistribution."},
  {"id": "d_7", "owner": {"id": "u_123", "name": "Ada Lovelace"}, "title": "My factor file",
   "bytes": 1048576, "status": "ready", "columns": ["date", "symbol", "value"], "downloadable": true}
]}
```
Firm data is usable in jobs but can't be downloaded: vendor terms don't allow redistributing
price data.

### `POST /api/datasets`
`multipart/form-data` with a `title` field and a `file` field. The file is CSV or Parquet, at most 50 MB, and must
fit within the user's storage quota.
- The response is `201` with status `validating`. The status becomes `ready` or `rejected` (with a reason) after the
  file is parsed **inside the sandbox**, since parsing an untrusted file is itself a risk.
- The upload is stored under a random id. Never use the uploaded filename as a path.

### `GET /api/datasets/{id}/download`
Your own uploads only (`403` for firm data). Sent as an attachment, like artifacts.

### `DELETE /api/datasets/{id}`
Your own uploads only. `204`.

## AI (the firm's local models)

The backend sits in front of the LiteLLM router (docs/LOCAL-AI.md in the engine repo). The
browser never reaches the router or a model server.

### `GET /api/ai/models`
```json
{"models": [{"alias": "fast", "description": "small and quick", "context_tokens": 32768, "available": true},
            {"alias": "big", "description": "slow, best answers", "context_tokens": 32768, "available": false}]}
```

### `POST /api/ai/chat`
```json
{"model": "default", "messages": [{"role": "system", "content": "..."}, {"role": "user", "content": "..."}],
 "temperature": 0.2, "max_tokens": 1024, "stream": false}
```
- **Without streaming:** `200` with `{"model": "default", "content": "...", "usage": {"prompt_tokens": 812, "completion_tokens": 240}}`.
- **With `stream: true`:** `text/event-stream`. Events look like `data: {"delta": "..."}`, followed by a final
  `data: {"done": true, "usage": {...}}`.
- **Limits:**
  - `model` must be one of the listed aliases;
  - `max_tokens` is at most 4096;
  - the prompt is at most 64k characters;
  - a request times out after 120 s;
  - tokens count against the user's quota.
- **No tools or function calling,** and nothing in a reply is ever run.

### `GET /api/ai/usage`
`{"tokens_today": 41000, "requests_today": 37, "limit": 2000000, "resets_at": "..."}`

## Cluster status

### `GET /api/cluster`
For the compute page. It lists machine names and capacity; never include IP addresses, usernames or paths.
```json
{"machines": [{"name": "research-1", "kind": "mac-mini", "online": true, "cpu_cores": 10,
               "memory_gb": 64, "memory_used_gb": 41.2, "jobs_running": 2, "models": ["default", "fast"]}],
 "queue": {"queued": 3, "running": 4}, "paused": {"jobs": false, "ai": false}}
```

## Admin (founders)

- **`POST /api/admin/invites`** with `{"count": 5, "note": "spring recruits"}` returns
  `{"codes": ["ABCD-1234", ...]}`. Codes are random, single-use and expire after 30 days.
- **`GET /api/admin/invites`** lists unused and used codes, with who used each one.
- **`GET /api/admin/users`** returns `{"users": [...]}` with their quotas and usage.
- **`POST /api/admin/users/{id}`** takes `{"disabled": true}`, `{"role": "founder"}` or
  `{"quotas": {...}}`. Disabling a user ends their sessions and cancels their jobs.
- **`POST /api/admin/pause`** takes `{"jobs": true, "ai": false}`. It stops new jobs and/or AI
  requests firm-wide. Running jobs finish unless `{"cancel_running": true}` is also sent.
- **`GET /api/admin/audit`** lists every founder action, login, job start and failed
  authorization, newest first and paginated.

## Health

### `GET /api/health`
`200 {"ok": true, "version": "..."}`, with no login needed. The front end calls it to tell the
user whether the backend is connected.
