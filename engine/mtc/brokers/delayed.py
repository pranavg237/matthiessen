"""A wrapper that holds every order for N extra bars of its symbol before the simulated broker
sees it. Used by `mtc backtest --entry-delay N` to check a strategy isn't relying on trading at
the first possible open (a common sign of look-ahead): with N=1, an order decided after bar t's
close fills at bar t+2's open instead of t+1's.
"""
from __future__ import annotations

from collections import defaultdict

from ..types import Bar, Fill, Order, OrderStatus
from .base import Broker


class DelayedBroker(Broker):
    def __init__(self, inner: Broker, bars: int):
        self.inner, self.bars = inner, max(0, int(bars))
        self.name = f"{inner.name}+delay{self.bars}"
        self.held: dict[str, list[list]] = defaultdict(list)    # symbol -> [[order, bars_left]]
        self._cancelled: list[str] = []

    def submit(self, order: Order) -> None:
        if self.bars == 0:
            return self.inner.submit(order)
        order.status = OrderStatus.SUBMITTED
        self.held[order.symbol].append([order, self.bars])

    def on_bar(self, bar: Bar) -> list[Fill]:
        fills = self.inner.on_bar(bar)
        release, keep = [], []
        for item in self.held.get(bar.symbol, []):
            item[1] -= 1
            (release if item[1] <= 0 else keep).append(item)
        self.held[bar.symbol] = keep
        for o, _ in release:
            self.inner.submit(o)          # fills on the inner broker's terms from the next bar on
        return fills

    def cancel(self, order_id: str) -> None:
        for sym, items in self.held.items():
            if any(o.id == order_id for o, _ in items):
                for o, _ in items:
                    if o.id == order_id:
                        o.status = OrderStatus.CANCELLED
                self.held[sym] = [it for it in items if it[0].id != order_id]
                self._cancelled.append(order_id)
                return
        self.inner.cancel(order_id)

    def drain_cancels(self) -> list[str]:
        out, self._cancelled = self._cancelled + self.inner.drain_cancels(), []
        return out

    def positions(self) -> dict[str, float]:
        return self.inner.positions()
