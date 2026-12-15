"""The backtest robustness options behind the repo report card (docs/REPO-RUNS.md)."""
import contextlib
import io
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from mtc import cli
from mtc.brokers.delayed import DelayedBroker
from mtc.brokers.paper import PaperBroker
from mtc.types import Bar, Order, Side

T0 = datetime(2024, 1, 2, 16)


def bar(sym, d, px):
    return Bar(sym, T0 + timedelta(days=d), px, px, px, px, 1_000_000)


class DelayedBrokerTest(unittest.TestCase):
    def test_delay_one_fills_a_bar_later(self):
        for delay, fill_day in ((0, 1), (1, 2), (2, 3)):
            b = DelayedBroker(PaperBroker(0, 0), delay)
            b.on_bar(bar("X", 0, 100))
            b.submit(Order("s", "X", Side.BUY, 10))
            got = None
            for d in range(1, 6):
                f = b.on_bar(bar("X", d, 100 + d))
                if f and got is None:
                    got = d
            self.assertEqual(got, fill_day, f"delay {delay}")

    def test_delay_counts_bars_of_the_orders_symbol(self):
        b = DelayedBroker(PaperBroker(0, 0), 1)
        b.submit(Order("s", "X", Side.BUY, 1))
        self.assertEqual(b.on_bar(bar("Y", 1, 50)), [])
        self.assertEqual(b.on_bar(bar("X", 1, 100)), [])      # released, not filled yet
        self.assertEqual(len(b.on_bar(bar("X", 2, 101))), 1)

    def test_cancel_while_held(self):
        b = DelayedBroker(PaperBroker(0, 0), 2)
        o = Order("s", "X", Side.BUY, 1)
        b.submit(o)
        b.cancel(o.id)
        self.assertEqual(b.drain_cancels(), [o.id])
        for d in range(1, 5):
            self.assertEqual(b.on_bar(bar("X", d, 100)), [])


class BacktestFlagsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp())
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["synth", "--out", str(cls.d / "bars"), "--days", "300"])

    def run_bt(self, *extra):
        db = self.d / f"bt{abs(hash(extra))}.db"
        db.unlink(missing_ok=True)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            cli.main(["--state", str(self.d / "state"), "backtest", "--data", str(self.d / "bars"),
                      "--db", str(db), *extra])
        con = sqlite3.connect(db)
        rows = con.execute("SELECT symbol, fee FROM fills").fetchall()
        con.close()
        return rows

    def test_cost_mult_doubles_fees(self):
        base, dbl = self.run_bt(), self.run_bt("--cost-mult", "2")
        self.assertTrue(base)
        self.assertGreater(sum(f for _, f in dbl), 1.5 * sum(f for _, f in base))

    def test_exclude_drops_symbol(self):
        rows = self.run_bt("--exclude", "AAA")
        self.assertTrue(rows)
        self.assertNotIn("AAA", {s for s, _ in rows})

    def test_entry_delay_changes_fills(self):
        self.assertNotEqual(self.run_bt(), self.run_bt("--entry-delay", "1"))


if __name__ == "__main__":
    unittest.main()
