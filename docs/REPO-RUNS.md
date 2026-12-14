# How the firm runs your repo

Every repo in the `matthiessentc` GitHub organization is backtested on the firm's machine each
time its default branch changes. The results are ranked on the Repos page at app.matthtc.com.
This page says what runs and what your code can see.

## The sandbox

- **Isolation.** Your code runs in a container with no network and a read-only filesystem. It
  runs as an unprivileged user, with limits on CPU, memory, disk and time.
- **Writable folders.** Only `/out` (your working copy and outputs) and a small `/tmp`.
- **No secrets.** There are no keys of any kind in the container, so there's nothing to leak and
  nothing to call.
- **Hold-out cut.** The data stops before the hold-out start (2021-01-01 unless a founder says
  otherwise). No price, signal or filing from the hold-out years is in the container, so these
  runs can't burn your out-of-sample test.
- **Backtests only.** Only `mtc backtest` is run. Nothing goes to a broker, `stage` in your
  config is ignored, and a run never moves a strategy toward paper. That still goes through
  Submit and a founder's review.
- **Packages.** The Python packages available are the engine, `numpy`, `pandas` and `scipy`. You
  can't `pip install` anything, because there's no network.

## What runs, by default

The runner finds every `[strategy.<name>]` block in `config/*.toml` whose `path` points at a
module inside your repo, such as `strategies.myidea:MyIdea` for `strategies/myidea.py`. It
backtests each one over the firm's prices with the firm's `signals.db`, from 2012 to the
hold-out start.

## Choosing what runs: `mtc-run.toml`

Put this at the root of your repo to control the run:

```toml
start = "2012-01-01"          # optional; end defaults to the day before the hold-out
end = "2020-12-31"

[[prepare]]                   # optional: steps that run first, in order (e.g. build your signals)
cmd = ["python", "research/H004/build_signals.py"]
timeout_s = 1800

[[backtest]]
config = "config/h004.toml"
strategy = "h004-accruals"    # optional: default is every strategy in the config
signals_db = "out/h004.db"    # optional: a file a prepare step wrote; default is the firm's
```

Your scripts find things through environment variables, not hard-coded paths:

| Variable | What |
|---|---|
| `MTC_ENGINE` | the engine source (`import mtc` already works) |
| `MTC_DATA` | the data snapshot root (read-only) |
| `MTC_PRICES` | daily bars, one `SYMBOL.csv` each |
| `MTC_SIGNALS_DB` | the firm's signal store |
| `MTC_EDGAR` | the SEC cache: companyfacts and submissions, as the engine's `EdgarClient` lays them out |
| `MTC_OUT` | your writable working copy; relative paths in `mtc-run.toml` are under it |

Use `EdgarClient(os.environ["MTC_EDGAR"], cache_only=True)`, because there is no network.

## What you get back

For each strategy, the runner reports:
- annual return on capital (the config's `limits.max_gross`);
- Sharpe;
- deflated Sharpe (DSR) at your repo's trial count;
- alpha, t-stat and beta against SPY;
- maximum drawdown and the number of trades.

The full log and any `.json`, `.csv`, `.txt`, `.md` or `.png` files your run writes to `out/` are
kept on the job page.

## What counts as a trial

Every distinct (strategy, params, config) the runner has ever backtested from your repo counts as
a trial, across all commits. Pushing ten tweaks of the same idea makes ten trials, and your DSR
pays for them. Pre-register in HYPOTHESES.md and log in TRIALS.md as usual. The runner's count is
a floor, not a substitute.
