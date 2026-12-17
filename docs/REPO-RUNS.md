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
  config is ignored. There is nothing to submit: a strategy that passes the report card below gets
  a forward book by itself.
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

## The report card

A backtest number alone is easy to fool, so every strategy also gets six checks on the same
period and data. **A strategy is ranked only if it passes every check** (a skipped check doesn't
count against it). You can run the same checks yourself before you push:

| Check | How | Passes if |
|---|---|---|
| Both halves | split the period at its middle trading day | alpha vs SPY positive in each half |
| Entry one day late | `mtc backtest ... --entry-delay 1` | Sharpe and alpha still positive |
| Double costs | `mtc backtest ... --cost-mult 2` | alpha still positive |
| Without the top 5 names | `mtc backtest ... --exclude A,B,C,D,E` (the 5 symbols that made the most) | return still positive; skipped if fewer than 10 symbols traded |
| Alpha vs SPY | Newey-West, 5 lags | t >= 2 and information ratio >= 0.5 |
| Deflated Sharpe | at your repo's trial count | DSR >= 0.95 |

What each one catches:
- **Halves:** an edge that lived in one period and is gone.
- **Entry delay:** look-ahead. A real signal survives trading a day later; one that used
  information it couldn't have had usually doesn't.
- **Double costs:** an edge that only exists at optimistic trading costs.
- **Top 5:** a result carried by one or two lucky stocks.
- **Alpha and DSR:** the firm's usual bar, adjusted for how many variants you tried.

Most ideas fail at least one. That's the normal result, and finding it out is useful work.

## Forward books: the ranking that counts

When a strategy passes the report card, the firm starts a **forward book** for it: your exact code
and config at that commit, frozen, simulated on every new trading day after costs. No money or
broker is involved. The portal's Rankings page leads with forward results, and a book is ranked
there once it has 63 trading days (about three months).

- **Frozen:** later pushes don't change a running book. A newer version that also passes starts
  its own book, and you can retire old ones (at most 3 active per repo).
- **Replayed daily** from scratch with `mtc backtest ... --trade-from <start date>`: the strategy
  warms up on earlier data, but nothing before the start date counts. You can run the same thing
  yourself on any date range.
- **You get the numbers only:** return, Sharpe, alpha against SPY, drawdown and the curve, next to
  your backtest's. Logs aren't shown, because the replay reads data past the hold-out.

A backtest that looks great and a forward book that goes nowhere is the most common result in
this business. Months of forward results are what earn a strategy a manager's review for real
paper and live capital.

## What counts as a trial

Every distinct (strategy, params, config) the runner has ever backtested from your repo counts as
a trial, across all commits. Pushing ten tweaks of the same idea makes ten trials, and your DSR
pays for them. Pre-register in HYPOTHESES.md and log in TRIALS.md as usual. The runner's count is
a floor, not a substitute.
