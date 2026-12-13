# Brief: build the backend for app.matthtc.com

Paste this whole file into your coding agent, or work through it yourself. It says what to
build, what it must never do, and how to know it's done. The API contract is
[API.md](API.md) in this folder. The front end (`portal/`) already calls it exactly as written,
so match it field for field.

---

## Your job

Build the backend for Matthiessen Trading Company's members' portal. It runs on Mac minis on
our desk. It lets members:

- sign up with an invite code and log in;
- submit trading strategies, which are pointers to a git commit;
- after a founder has reviewed a strategy, run backtests, sweeps and paper replays of it
  **on our machines**;
- ask the firm's **local AI models** questions;
- **store** their results and small datasets.

Founders also use it to review submissions, issue invites, set quotas and pause everything.

The overriding requirement: **members' code and files are untrusted, and nothing they send may
be able to touch the host Macs**: no reading other files, no network, no persistence, no
starving the machine. Assume one member is malicious and another is careless. Both must fail
safely.

## What already exists (reuse it, don't rebuild it)

The engine repo is `github.com/zachmb/matthiessen`; read its `docs/` first.

- **`engine/`:** the trading and research engine (Python 3.11+, standard library plus numpy).
  Members' strategies are engine strategies, and jobs run engine commands:
  - `mtc signals-backtest` for a backtest;
  - `mtc sweep` or `mtc cluster sweep` for a parameter grid;
  - `mtc event-study` for an event study;
  - `mtc pead-paper run` for a paper replay.

  Results are JSON and SQLite ledgers.
- **The compute cluster (`docs/CLUSTER.md`):** a coordinator with a SQLite queue, workers on each research mini, and a
  data-version hash that makes workers refuse jobs whose code or data don't match. Plug your
  job runner into it, or copy its approach. Don't invent a second scheduler without a reason.
- **Local AI (`docs/LOCAL-AI.md`):** model servers (MLX or Ollama on the Macs, vLLM or llama.cpp on the PCs)
  behind a LiteLLM router on port 4000, with the aliases `fast`, `default`, `coder` and `big`. Your
  backend is a client of the router, using its own router key with a budget.
- **Paper reports:** `mtc pead-paper` writes `reports/pead-paper/<strategy>/daily.csv` and
  `latest.json`. The paper endpoints in API.md use the same fields.
- **The prod mini** holds broker keys and live ledgers. **Your backend never runs on it**, never
  reads its files and never gets its credentials. Use a research mini.

## Non-negotiable rules

Each rule must be enforced in code and covered by a test (see "Done means").

1. **No member code on the host.** Member code, including git checkouts, uploads, parsers of
   uploaded files and anything a job imports, runs only inside the sandbox described below.
   The API process never imports, `exec`s, unpickles, `eval`s or shells out with member input.
2. **No code runs before a founder has reviewed it.** A job that runs a member's code needs
   the strategy's status to be `backtest`, `paper` or `live`, and it always uses the stored
   commit SHA, never a branch name or "latest".
3. **The sandbox has no network.** Code-fetching is a separate step that does have network
   access (rule 7). Jobs run with networking off.
4. **The sandbox sees almost nothing.** It gets only the job's code (read-only), a read-only
   snapshot of the data it needs, and one empty writable output directory with a size cap. It
   sees no home directory, `~/.ssh`, SSH agent socket, Docker socket, env files, keys, tokens
   or other jobs.
5. **Hard limits on every job:**
   - CPU cores;
   - memory, with swap set equal to memory so the job can't swap;
   - process count (stops fork bombs);
   - open files;
   - output disk;
   - wall-clock timeout.

   When a limit is hit, the job is killed, marked `timed_out` or `failed`, and nothing on the
   host is affected.
6. **Outputs are data, not code.** Keep only the allowed artifact types (API.md), with size
   caps. Parse JSON with a schema and never unpickle anything. Downloads are sent as
   attachments with `nosniff` and a `sandbox` CSP.
7. **Fetching code safely:**
   - Clone inside a throwaway container that has network access but no secrets and no host mounts.
   - Use `https` only, disallow other protocols, and don't fetch submodules or LFS.
   - Check out the exact 40-character SHA and verify it.
   - Allow 50 MB at most, and reject symlinks that point outside the tree.
   - Hand the result over as a tarball.

   Never run `git` on untrusted repos directly on the host: git has had malicious-repo CVEs.
8. **Secrets stay out of the sandbox, the logs and git:**
   - Session secrets, the router key, the cluster token and tunnel credentials live in one env
     file (mode 600) or the Keychain.
   - Logs never contain passwords, cookies or keys.
9. **The API listens on `127.0.0.1` only.** The only way in from the internet is the tunnel
   (see "Network"). There are no open ports on the router or the Mac's firewall.
10. **Least privilege on the Mac:**
    - Run the backend as a dedicated non-admin macOS user (e.g. `mtcapi`).
    - Turn on FileVault, and turn on the firewall with stealth mode.
    - Keep automatic security updates on.
    - Allow SSH only over Tailscale, with keys.
11. **Fail closed.** If the sandbox can't be set up, quotas can't be checked or the database
    can't be read, refuse the request with a clear message. Don't run the job anyway.
12. **The portal never trades.** No endpoint places orders, touches broker keys or edits
    `allocations.toml`. Promotion to live stays a founder-reviewed git change in the engine repo.
13. **Everything sensitive is audited:**
    - logins and failed logins;
    - founder actions;
    - job starts and cancels;
    - quota changes;
    - every authorization failure.

    The audit table is append-only.

## Architecture

```
browser ── https ──▶ app.matthtc.com (Vercel, static)  ── /api/* rewrite ──▶  public tunnel URL
                                                                                   │
                       research mini (user mtcapi)                                 ▼
             ┌──────────────────────────────────────────────────────────────────────────┐
             │ API service  127.0.0.1:8100  (auth, validation, quotas, audit, SQLite)   │
             │   │ enqueue                    │ proxy (own key, budget)                 │
             │   ▼                            ▼                                         │
             │ job runner ──▶ Linux VM ──▶ container per job   LiteLLM router :4000      │
             │ (cluster worker)  (only /Users/Shared/mtc-jobs mounted)                   │
             └──────────────────────────────────────────────────────────────────────────┘
```

### API service
Python is suggested, to share code with the engine: FastAPI with pydantic models for every
request and response, `argon2-cffi` for passwords and uvicorn. Other stacks are fine if they
meet the contract. Bind to `127.0.0.1:8100`.

### Network
Vercel forwards `/api/*` to the URL in `portal/vercel.json`, currently
`https://api.matthtc.com`. Pick one of these and tell us the URL:

- **Tailscale Funnel (simplest):** `tailscale funnel 8100` gives an
  `https://<machine>.<tailnet>.ts.net` URL. We put that URL in `vercel.json` and need no DNS change.
- **Cloudflare Tunnel on `api.matthtc.com`:** this needs matthtc.com's DNS moved to Cloudflare
  (free). Email forwarding then has to be set up again with Cloudflare Email Routing. Talk to
  Zach first.
- **Never:** port forwarding on a home router.

Things to check through the Vercel proxy:
- **Cookies:** `Set-Cookie` should reach the browser for `app.matthtc.com`. Send no `Domain` attribute.
- **Streaming:** check whether server-sent events stream or get buffered. The front end can
  fall back to `stream: false`.
- **Body size:** check the largest request body that passes. Vercel may cap proxied bodies at
  about 4.5 MB. If it does, cap uploads at 4 MB or add a signed direct-upload URL, and tell us
  which.

The whole of `app.matthtc.com`, including `/api/*`, sits behind a portal password
(`portal/middleware.js`: 5 wrong tries per IP per week, then a signed cookie). Requests that
come through Vercel have therefore passed that gate first. It's an extra layer, not your auth:
the backend is also reachable directly at the tunnel URL. So auth and quotas must stand on
their own, and per-IP rate limits are best-effort only (`X-Forwarded-For` can be faked there).
Per-account limits are the real ones.

### Sandbox (macOS)
Containers on macOS run inside a Linux VM, and that VM is the main boundary, so set it up deliberately.

- **VM:** use Colima (free, built on Lima) or another Linux VM, running Docker or Podman inside it.
- **Mounts:** **turn off the default home-directory mount.** Mount only `/Users/Shared/mtc-jobs`
  (job inputs and outputs) and the read-only data snapshot directory.
- **Image:** one runner image, built from a pinned engine commit plus numpy and pinned by
  digest. Members' strategies may import only the standard library, numpy and `mtc`. There's no
  `pip install` at job time; adding a package is a founder decision that means rebuilding the
  image.
- **Run each job as:**
  ```
  docker run --rm --network none --read-only \
    --user 65534:65534 --cap-drop ALL --security-opt no-new-privileges \
    --cpus 4 --memory 8g --memory-swap 8g --pids-limit 256 --ulimit nofile=1024 \
    --tmpfs /tmp:rw,noexec,nosuid,size=512m \
    -v /jobs/<id>/code:/code:ro -v /data/<version>:/data:ro -v /jobs/<id>/out:/out:rw \
    mtc-runner@sha256:<digest> timeout --signal=KILL <limit> mtc ...
  ```
  Put `/jobs/<id>/out` on a size-limited volume, such as a loopback filesystem or an XFS project
  quota inside the VM. Kill the job when it fills.
- **Afterwards:** the runner copies the allowed artifacts out, checks their types and sizes,
  hashes them, stores them, and deletes the job directory.
- **Uploaded datasets** are validated the same way: a container with no network parses the file
  and writes a small JSON report (rows, columns, problems).

### Data
- Use SQLite in WAL mode with one writer process; Postgres is fine if you prefer.
- **Tables:** users, sessions, invites, strategies, reviews, jobs, job_events, artifacts,
  datasets, ai_usage, quotas and audit.
- **Files:** artifacts and uploads live under `/Users/Shared/mtc-portal/blobs/<sha256>`, with
  content-addressed names and never a user-supplied filename.
- **Firm data:** price files and signal stores are read only through the read-only snapshot
  mount, and members can't download them (licensing).
- **Backups:** nightly `sqlite3 .backup` plus the blobs folder, sent to an encrypted external
  disk (restic works). Keep 30 days, and test a restore once before launch.

### AI gateway
- **Requests:** check them against API.md, which sets limits on models, max tokens, prompt size
  and timeout. Then forward them to the router with the backend's own key.
- **Accounting:** count tokens per user per day, and refuse with `429` at the quota.
- **What to store:** store usage counts, not prompt text. Prompts may contain members'
  strategy ideas.
- **Never** give the model tools, and never run anything a model returns.

### Quotas (starting values, founders can change them)
| | member | founder |
|---|---|---|
| CPU-hours a day | 20 | unlimited |
| Jobs queued or running at once | 2 | 10 |
| Job limits | 4 CPUs, 8 GB, 1 h, 2 GB disk | 8 CPUs, 32 GB, 6 h, 10 GB |
| AI tokens a day | 2,000,000 | unlimited |
| Storage | 1 GB | 20 GB |

### Running it
- **launchd jobs:** one each for the API, the job runner and the tunnel, all with KeepAlive.
- **Logs:** under `/Users/Shared/mtc-portal/logs`, rotated.
- **Health:** `GET /api/health` reports the database, sandbox VM and router as up or down.
- **Pause:** `/api/admin/pause` and a `STOP` file both stop new jobs.

## Build in this order

1. Health, auth, sessions, invites, `/api/me` and the audit log. Get the front end logging in
   for real. Turn off demo mode by visiting the site without `?demo=1`.
2. Strategies and reviews, exactly as in API.md.
3. The sandbox on its own, with the escape tests below passing, before any job endpoint exists.
4. Jobs: the queue, the runner, logs, cancel and artifacts. Begin with `event_study` and
   `firm_backtest`, which run only firm code, and add member `backtest` after that.
5. AI gateway, then datasets, then cluster status and the rest of admin.
6. Backups, the launchd jobs, and a restore drill.

## Done means

### Contract
Every endpoint in API.md matches its documented shape, status codes and error messages. The
front end works end to end without `?demo=1`.

### Auth
- A wrong password gives the same message as an unknown email.
- After 10 failed logins in a minute, the next request gets `429`.
- A session cookie is `HttpOnly; Secure; SameSite=Strict`.
- A state-changing request without `X-MTC: 1` gets `403`.
- A member requesting another member's strategy, job, artifact or dataset gets `404`.

### Sandbox escape tests
Each test is a malicious strategy, and each must fail harmlessly and leave a clear job status:

| The strategy tries to | Result |
|---|---|
| Open a socket to the internet, or to `research-1:4000` | It fails |
| Read `/Users`, `~/.ssh` or the env file | Not found |
| Write outside `/out` | Read-only filesystem |
| Fork in a loop | The process cap stops it |
| Allocate 64 GB | Killed for memory |
| Write 20 GB to `/out` | Killed for disk |
| Loop forever | `timed_out` |
| Produce `evil.html` or `x.pkl` | Not kept as an artifact |
| Leave a background process running | Nothing survives the container |

A symlink in the repo that points at `/etc/passwd` must not be followed.

### No review, no run
- Starting a `backtest` of a strategy whose status is `submitted` gets `403`.
- Changing the stored commit sends the strategy back to review.

### Limits
- An AI request with `max_tokens` 100000 gets `400`.
- A member over their daily quota gets `429`.
- Pausing stops new jobs within one second.

### Operations
- A restart of every process loses no queued job and no session.
- The backup restores onto a clean machine.
- `/api/health` goes red when the router or the VM is down.

## Don't build

- Anything that places orders or reads broker keys.
- A way for members to run code without a founder's review, or with network access.
- Shell access, notebooks or a terminal in the browser. They may come later, each in its own
  sandbox, but not now.
- Downloads of firm price data.
- Your own model hosting: use the router.

## Questions

Ask Zach. Don't guess on anything that touches safety, money or members' data.
