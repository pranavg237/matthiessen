# Operations (founders)

## Repos

- **This repo (public):** framework, docs, toy examples. No secrets, no real strategies.
- **A private repo, e.g. `zachmb/matthiessen-strategies`:** real strategies and the real
  `allocations.toml`. Install the engine from this repo (`pip install -e`) and point `mtc` at
  the private config with `--config`. Protect `main` and require founder review on
  `allocations.toml` with CODEOWNERS, same as here.

## Daily

| When | What |
|---|---|
| After the close | Recorder appends today's bars. `mtc paper` and `mtc live` run (launchd, see infra/). |
| After the run | `mtc report --db state/live.db` and `mtc report --db state/paper.db`. Discord has halts and crashes. |
| Anything odd | `mtc kill` first, investigate second. |

## Kill switch

```sh
mtc kill                     # stop ALL trading
mtc kill some-strategy       # stop one strategy
mtc unkill [some-strategy]   # resume
```

It's a file in `state/` (`KILL` or `KILL.<name>`), so it works even if the engine is stuck:
`touch engine/state/KILL` does the same thing. The firm loss limit sets it automatically and it
stays on until someone turns it off.

The kill switch stops new orders. To also close positions, set the strategy's targets to zero
(or use `Gateway.flatten`) before killing it.

## Safety checks in the engine

- **Daily loss halt:** a strategy past its `daily_loss_limit` stops for the rest of the day. The
  halt is rebuilt from the ledger's `halt` events when the engine starts, so a crash or restart
  doesn't clear it.
- **Volume cap:** with `max_adv_pct` in a strategy's limits (e.g. `2`), the risk engine rejects
  any order worth more than that share of the symbol's 20-session average dollar volume. It also
  rejects orders in symbols it has no volume history for. This is checked before a broker sees
  the order, so it holds live, not only in the simulator. `0` (the default) turns it off.
- **Stale data:** `mtc pead-paper` refuses to run if SPY has no bar for the last complete NYSE
  session (`mtc/calendar.py`), or if fewer than 90% of the symbols that traded the session
  before have one.

## PEAD paper run

The PEAD book (docs/EDGE.md) is paper-traded with `mtc pead-paper`. Each run replays the book
from a fixed start date on Alpaca daily bars, then writes `reports/pead-paper/pead-v1/`:
`daily.csv` gets one row per run, and `latest.md` lists positions, tomorrow's orders and the stop check.
Replaying means a restart never loses strategy state, and the same day re-run gives the same
answer. Fills are simulated against the next day's real bar; no order goes to a broker.

Setup on the prod box, once:

1. Alpaca **paper** keys in `/opt/mtc/env` (`APCA_API_KEY_ID`, `APCA_API_SECRET_KEY`, mode 600).
   Set `MTC_PEAD_PAPER_START` to the first paper session (a weekday after setup) and keep it
   fixed for the life of the run.
2. Full-market volume: the script asks Alpaca for `feed=sip`. If the plan refuses it, the run
   fails and posts to Discord. IEX-only volume (the free feed) is a small share of real volume, so
   the $1M/day liquidity filter would drop most stocks. Either confirm that delayed SIP
   history works on the free plan, or buy Alpaca's Unlimited data plan.
3. Keep `mtc edgar-live` running (it writes `state/live-signals.db`). The history store
   `data/research/signals.db` seeds the breakpoints.
4. Install `infra/com.matthiessen.pead-paper.plist` (17:15 local, Mon-Fri), which runs
   `infra/pead-paper-daily.sh`.

Stop rules: if the paper drawdown passes `--max-drawdown` (default $12,000, about 1.2x the
backtest's worst), the run writes `state/KILL.pead-v1` and reports STOP. Judge the run after 60+
sessions: compare realized costs and daily P&L with the backtest (5.3%/yr, vol 6.3% on $80k).

A dry run on research data is allowed for testing and is marked DRY RUN everywhere:
`mtc pead-paper run --start 2026-11-02 --prices data/research/prices --research-prices`.

## Promoting a strategy

1. `mtc review NAME --db state/paper.db` must pass.
2. Member opens a PR changing `stage` (and limits) in `allocations.toml`.
3. A founder approves. Start live allocations small and raise them only when live slippage and
   P&L track paper.

## Payouts

```sh
mtc payouts --period 2026-12 --db state/live.db
```

Each live strategy's owner gets `profit_share` × (net P&L − previous high-water mark), if
positive. Results are stored, so running a period twice doesn't double-pay. Pay from the
company account and report on 1099s. See LEGAL-CHECKLIST.md before the first payout.

## Secrets

Live keys exist only on the production box, in its environment or Keychain, never in a repo.
Members never get broker access. Brokerage accounts should have withdrawals restricted to the
company bank account.
