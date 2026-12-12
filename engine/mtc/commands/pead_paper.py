"""mtc pead-paper: paper-trade the PEAD book once a day by deterministic replay.

    mtc pead-paper run    --start 2026-12-14 [--book config/pead-paper.toml] [--prices data/bars-daily]
    mtc pead-paper status [--reports reports/pead-paper]

A run, once a day after the close and after the day's bars are recorded:

  1. Kill switch: state/KILL or state/KILL.<strategy> stops the run (exit 3).
  2. Stale-data guard: the calendar symbol (SPY) must have a bar for the last complete NYSE
     session, and at least --min-coverage of the symbols that traded the session before must
     have one too. Otherwise nothing runs and the status is STALE (exit 2).
  3. Replay: the engine, in paper mode with the realistic fill simulator, runs the book from
     the paper start date to the latest session. Before the start, bars only warm up history
     and the breakpoints are seeded with the trailing year of signals, so day one ranks
     surprises the way the backtest does. The new ledger replaces the old one in one rename:
     a crash mid-run leaves yesterday's state untouched, and a restart loses nothing, because
     every run rebuilds the strategy's state from the start date.
  4. Report: one row per run in <reports>/<strategy>/daily.csv, and latest.md with positions,
     the orders queued for the next open, and the stop-rule check. If the paper drawdown
     passes --max-drawdown, the strategy's kill file is written and the status is STOP.

Signals come from the XBRL history store and the live press-release store together
(UnionSignals): the earliest availability of each report wins.

Prices: paper runs on Alpaca bars (docs/DATA.md: Yahoo is for research only). Pointing
--prices at the research (Yahoo) folder needs --research-prices, and the run is then marked
DRY RUN everywhere it reports.

Nothing here sends an order to a broker: fills are simulated against the next day's real bar.
"""
from __future__ import annotations

import csv
import json
import os
import sys
import tempfile
from datetime import date, datetime, time, timedelta
from pathlib import Path

CALENDAR_SYMBOL = "SPY"
WARMUP_DAYS = 90                # calendar days of bars before the start: ADV and price history
SEED_DAYS = 365                 # trailing signals used to seed the breakpoints


def _etnow() -> datetime:
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("America/New_York")).replace(tzinfo=None)


def _at_close(bars):
    """Alpaca stamps daily bars at midnight Eastern; the engine (and the backtests) expect a daily
    bar at the 16:00 close, so a signal that arrives during the day is seen that evening."""
    for b in bars:
        if b.ts.time() == time(0, 0):
            b = type(b)(b.symbol, b.ts.replace(hour=16), b.open, b.high, b.low, b.close, b.volume)
        yield b


def _last_days(prices: Path, symbols) -> dict[str, date]:
    from ..data import read_columns
    out = {}
    for s in symbols:
        p = prices / f"{s}.csv"
        if not p.exists():
            continue
        cols = read_columns(p)
        if cols and len(cols[0]):
            out[s] = (datetime(1970, 1, 1) + timedelta(seconds=cols[0][-1])).date()
    return out


def guard(prices: Path, symbols: list[str], now: datetime, min_coverage: float) -> tuple[list[str], date]:
    """Problems that make today's data unusable, and the session the data should reach."""
    from ..calendar import last_complete_session, previous_session
    want = last_complete_session(now)
    problems = []
    last = _last_days(prices, set(symbols) | {CALENDAR_SYMBOL})
    cal = last.get(CALENDAR_SYMBOL)
    if cal is None:
        problems.append(f"no {CALENDAR_SYMBOL} bars in {prices}")
    elif cal < want:
        problems.append(f"{CALENDAR_SYMBOL} last bar {cal}, expected {want}: the price feed is stale")
    prev = previous_session(want)
    active = [s for s, d in last.items() if s != CALENDAR_SYMBOL and d >= prev]
    if active:
        cov = sum(last[s] >= want for s in active) / len(active)
        if cov < min_coverage:
            problems.append(f"only {cov:.0%} of {len(active)} symbols have a bar for {want} "
                            f"(need {min_coverage:.0%})")
    return problems, want


def seed_rows(stores, kind: str, start: datetime, end: datetime) -> list[tuple[datetime, float]]:
    """(availability, value) for every report of `kind` in [start, end), earliest store copy wins."""
    from ..signals.store import _FMT
    best: dict[str, tuple] = {}
    for st in stores:
        q = "SELECT item_id, symbol, ts, value FROM signals WHERE kind=? AND ts>=? AND ts<?"
        for item, sym, ts, value in st.db.execute(q, (kind, start.strftime(_FMT), end.strftime(_FMT))):
            if value is None or value != value:
                continue
            k = (item, sym)
            if k not in best or ts < best[k][0]:
                best[k] = (ts, float(value))
    return sorted((datetime.strptime(ts, _FMT), v) for ts, v in best.values())


def replay(book: Path, name: str, prices: Path, stores, start: date, state: Path, symbols=None,
           through: date | None = None):
    """Rebuild the paper ledger for `name` from `start` and swap it in atomically."""
    from .. import config as config_mod
    from ..brokers import paper_broker
    from ..data import feed
    from ..engine import Engine
    from ..ledger import Ledger
    from ..signals.store import UnionSignals

    firm = config_mod.load(book)
    if name not in firm.strategies:
        raise SystemExit(f"unknown strategy {name!r} in {book}")
    if firm.strategies[name].stage not in ("paper", "live"):
        raise SystemExit(f"{name} is at stage {firm.strategies[name].stage!r}; paper runs need stage = \"paper\"")
    out_dir = state / "pead-paper"
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / f"{name}.db"
    for old in out_dir.glob(f".{name}.*.db"):          # left by a run that was stopped mid-replay
        old.unlink(missing_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{name}.", suffix=".db", dir=out_dir)
    os.close(fd)
    os.unlink(tmp)
    signals = UnionSignals(*stores)
    signals.freeze()                    # a replay is a batch over closed data: the stores can't change under it
    ledger = Ledger(tmp, mode="paper")
    eng = Engine(firm, paper_broker(firm), ledger, mode="paper", state_dir=state, only=[name], signals=signals)
    strat = eng.strats[name]
    start_dt = datetime.combine(start, time(0, 0))
    if hasattr(strat, "seed_breakpoints"):
        kind = strat.params.get("kind", "sue")
        # up to 2 days before the start: later reports are picked up as new by the first bars
        strat.seed_breakpoints(seed_rows(stores, kind, start_dt - timedelta(days=SEED_DAYS),
                                         start_dt - timedelta(days=2)))
    if symbols is None:
        symbols = sorted(p.stem for p in prices.glob("*.csv"))
    last_ts, traded = None, 0
    end = datetime.combine(through, time(23, 59, 59)) if through else None
    for bar in _at_close(feed(prices, symbols, start_dt - timedelta(days=WARMUP_DAYS), end)):
        if bar.ts < start_dt:
            eng.warm(bar)
            continue
        eng.step(bar)
        last_ts, traded = bar.ts, traded + 1
    eng.flush()
    if last_ts is not None:
        ledger.snapshot(last_ts.date(), eng.active)
        # What the book will send at the next open, from the signals known now. The next run
        # replays from the start again, so these orders are a preview, not state.
        from ..calendar import next_session
        from ..engine import PRE_OPEN_TIME
        eng.pre_open(datetime.combine(next_session(last_ts.date()), PRE_OPEN_TIME))
        ledger.set_meta("last_ts", last_ts.isoformat())
    ledger.set_meta("replayed_at", datetime.now().isoformat(timespec="seconds"))
    ledger.db.commit()
    ledger.db.close()
    os.replace(tmp, final)
    return final, eng, traded


def _drawdown(eq: list[float]) -> float:
    peak, dd = 0.0, 0.0
    for e in eq:
        peak = max(peak, e)
        dd = max(dd, peak - e)
    return dd


def report(db: Path, eng, name: str, session: date, reports: Path, status: str, dry: bool,
           max_dd: float) -> dict:
    from ..ledger import Ledger
    L = Ledger(db, mode="paper")
    curve = L.equity_curve(name)
    eq = [e for _, e in curve]
    day_pnl = eq[-1] - eq[-2] if len(eq) > 1 else (eq[-1] if eq else 0.0)
    pos = {sym: q for (_, sym), q in L.positions(name).items()}
    hedge = eng.strats[name].hedge if hasattr(eng.strats[name], "hedge") else None
    long_dollars = sum(q * L.last.get(s, 0.0) for s, q in pos.items() if q > 0 and s != hedge)
    hedge_dollars = pos.get(hedge, 0.0) * L.last.get(hedge, 0.0) if hedge else 0.0
    fills = [f for f in L.fills(name) if str(f[7])[:10] == session.isoformat()]
    queued = sorted(((o.symbol, o.side.value, o.remaining) for o in eng.gateway.inflight.values()),
                    key=lambda x: x[0])
    dd = _drawdown(eq)
    if status == "OK" and dd > max_dd:
        status = "STOP"
    row = {"run_at": datetime.now().isoformat(timespec="seconds"), "session": session.isoformat(),
           "status": status, "dry_run": dry, "equity": round(eq[-1], 2) if eq else 0.0,
           "day_pnl": round(day_pnl, 2), "drawdown": round(dd, 2), "names": len([s for s in pos if s != hedge]),
           "long_dollars": round(long_dollars, 2), "hedge_dollars": round(hedge_dollars, 2),
           "fills_today": len(fills), "orders_queued": len(queued), "days": len(eq)}
    out = reports / name
    out.mkdir(parents=True, exist_ok=True)
    daily = out / "daily.csv"
    new = not daily.exists()
    with daily.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(row))
        if new:
            w.writeheader()
        w.writerow(row)
    (out / "latest.json").write_text(json.dumps({**row, "positions": pos, "queued": queued}, indent=1))
    tag = " (DRY RUN on research prices: not a paper record)" if dry else ""
    lines = [f"# {name} paper, session {session}{tag}", "",
             f"Status **{status}**. Equity ${row['equity']:,.2f} over {row['days']} days; today ${day_pnl:,.2f}; "
             f"drawdown ${dd:,.2f} (stop at ${max_dd:,.0f}).", "",
             f"Long book ${long_dollars:,.0f} in {row['names']} names; hedge ${hedge_dollars:,.0f}"
             + (f" ({hedge})" if hedge else "") + ".", "",
             "## Orders queued for the next open", ""]
    lines += [f"- {side} {qty:g} {sym}" for sym, side, qty in queued] or ["- none"]
    lines += ["", "## Positions", ""]
    lines += [f"- {s}: {q:g}" for s, q in sorted(pos.items())] or ["- none"]
    (out / "latest.md").write_text("\n".join(lines) + "\n")
    return row


def cmd_run(a, root: Path) -> None:
    from ..risk import KillSwitch
    from ..signals.store import SignalStore

    state = Path(a.state)
    prices = Path(a.prices)
    research_dir = (root / "data" / "research").resolve()
    dry = prices.resolve().is_relative_to(research_dir)
    if dry and not a.research_prices:
        sys.exit(f"{prices} is research (Yahoo) data, which paper must not run on (docs/DATA.md). "
                 "Record Alpaca bars, or pass --research-prices for a dry run.")
    kill = KillSwitch(state)
    if kill.killed(a.strategy):
        print(f"KILLED: {a.strategy} has a kill file in {state}; nothing ran")
        sys.exit(3)
    now = datetime.fromisoformat(a.now) if a.now else _etnow()
    symbols = sorted(p.stem for p in prices.glob("*.csv"))
    problems, session = guard(prices, symbols, now, a.min_coverage)
    reports = Path(a.reports)
    if problems:
        out = reports / a.strategy
        out.mkdir(parents=True, exist_ok=True)
        (out / "latest.md").write_text(f"# {a.strategy} paper, session {session}\n\nStatus **STALE**: "
                                       + "; ".join(problems) + ". Nothing ran.\n")
        print("STALE: " + "; ".join(problems))
        sys.exit(2)
    stores = [SignalStore(a.history_db)] if Path(a.history_db).exists() else []
    if Path(a.live_db).exists():
        stores.append(SignalStore(a.live_db))
    if not stores:
        sys.exit("no signal store: give --history-db and/or --live-db")
    start = date.fromisoformat(a.start)
    db, eng, traded = replay(Path(a.book), a.strategy, prices, stores, start, state, symbols, through=session)
    row = report(db, eng, a.strategy, session, reports, "OK", dry, a.max_drawdown)
    if row["status"] == "STOP":
        kill.kill(a.strategy, f"paper drawdown ${row['drawdown']:,.0f} past ${a.max_drawdown:,.0f}")
    print(f"{row['status']}{' (dry run)' if dry else ''}: session {row['session']}, equity ${row['equity']:,.2f}, "
          f"today ${row['day_pnl']:,.2f}, {row['names']} names, {row['orders_queued']} orders queued; "
          f"{traded} bars replayed -> {reports / a.strategy / 'latest.md'}")


def cmd_status(a, root: Path) -> None:
    p = Path(a.reports) / a.strategy / "latest.md"
    print(p.read_text() if p.exists() else f"no paper report yet at {p}")


def register(sub, root):
    root = Path(root)
    s = sub.add_parser("pead-paper", help="daily paper run of the PEAD book (replay from the start date)")
    s.add_argument("action", choices=["run", "status"])
    s.add_argument("--book", default=str(root / "config" / "pead-paper.toml"))
    s.add_argument("--strategy", default="pead-v1")
    s.add_argument("--start", help="first paper session (YYYY-MM-DD); fixed for the life of the paper run")
    s.add_argument("--prices", default=str(root / "data" / "bars-daily"), help="Alpaca daily bars")
    s.add_argument("--research-prices", action="store_true",
                   help="allow the Yahoo research folder, for a dry run only")
    s.add_argument("--history-db", default=str(root / "data" / "research" / "signals.db"))
    s.add_argument("--live-db", default=str(root / "state" / "live-signals.db"))
    s.add_argument("--reports", default=str(root / "reports" / "pead-paper"))
    s.add_argument("--min-coverage", type=float, default=0.90)
    s.add_argument("--max-drawdown", type=float, default=12000.0,
                   help="dollars; past this the strategy is killed (backtest worst: about $9,900)")
    s.add_argument("--now", help="engine time to judge staleness against (default: now, US/Eastern)")

    def fn(a):
        if a.action == "run":
            if not a.start:
                sys.exit("--start is required for run")
            cmd_run(a, root)
        else:
            cmd_status(a, root)
    s.set_defaults(fn=fn)
