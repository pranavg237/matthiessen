# Onboarding: your first strategy

Welcome. Here's how you go from an idea to trading it with firm money.

## 1. Set up

Make your own strategy repo. Nobody has to create it or approve it: on app.matthtc.com, Home (or
Firm → My repos) has a "Create your repo on GitHub" button that starts it from the firm's
template in the `matthiessentc` organization, with a working example strategy. The portal
connects it to you within a minute.

```sh
git clone https://github.com/matthiessentc/<your-repo>
git clone https://github.com/zachmb/matthiessen
cd matthiessen/engine
python3 -m mtc.cli synth        # sample data
python3 -m mtc.cli backtest     # make sure everything runs
```

You also get:
- a login on the research Mac minis (over Tailscale; a manager will send the invite)
- a personal key for the firm's AI models, which you make yourself on app.matthtc.com
  (Research → AI API keys). It's an OpenAI-compatible API at `https://app.matthtc.com/v1`.

Using Claude Code? Copy [`templates/CLAUDE.md`](../templates/CLAUDE.md) to the root of your
strategy repo. It gives Claude the firm's process and safety rules (no orders, no secrets, no
invented results, pre-register before testing).

## 2. Write a strategy

A strategy is one class. It sees each new bar and returns the positions it wants.

```python
from mtc.strategy import Strategy

class MyIdea(Strategy):
    def on_bar(self, bar, ctx):
        closes = ctx.history(bar.symbol, 20)       # last 20 closes, oldest first
        if len(closes) < 20:
            return None                             # not enough data yet: do nothing
        if closes[-1] < min(closes[:-1]):
            return {bar.symbol: 50}                 # want to be long 50
        return {bar.symbol: 0}                      # otherwise flat
```

Rules:
- Return target **positions**, not orders. The gateway works out the trades.
- Return `None` (or leave a symbol out) to keep your current position.
- Use only `bar` and `ctx`. No network calls, no reading files, no API keys.
- Read parameters from `self.params`, so they live in the config, not the code.
- Don't use future data. `ctx.history` only ever contains bars up to now.

See `strategies/examples/` for two complete examples.

## 3. Register it

Add a block to `config/allocations.toml`:

```toml
[strategy.yourname-myidea]
path = "strategies.yourname.myidea:MyIdea"
owner = "your-github-username"
stage = "backtest"
symbols = ["AAA"]
params = { size = 50 }
limits = { max_position = 50, max_order_qty = 50, max_gross = 10000, daily_loss_limit = 300 }
```

Once that block is pushed to your repo in the `matthiessentc` organization, the firm's machine
backtests it on every push and ranks it under Firm → Repos on app.matthtc.com. See
[REPO-RUNS.md](REPO-RUNS.md) for what runs and what the sandbox can see.

## 4. Backtest honestly

```sh
python3 -m mtc.cli backtest -s yourname-myidea
python3 -m mtc.cli backtest -s yourname-myidea --start 2026-01-01   # hold-out period
```

Read [Statistics & Overfitting](https://matthtc.com/statistics.html) first. Count every
variant you tried. A Sharpe of 2 from the best of 50 tries is probably nothing.

## 5. Forward book, then live

There's nothing to submit. When a pushed strategy passes all six report-card checks, the firm
starts a forward book for it by itself: your code at that commit, frozen, simulated on every new
trading day ([REPO-RUNS.md](REPO-RUNS.md), "Forward books"). Rankings on app.matthtc.com lead
with forward results.

The managers put a small live allocation behind strategies with a good forward record, and they
place every trade. Strategies that keep tracking their forward results get more capital.

## Money

You never put in your own money. Live strategies earn their owner a share of net profit above
the strategy's previous high-water mark, as set out in your written agreement.
