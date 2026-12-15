"""A wrapper that lets a strategy warm up on history but trade only from a given date.
Used by `mtc backtest --trade-from DATE` for forward (shadow paper) books: the strategy sees bars
from --start so its lookbacks are full, but every order that would fill before DATE is cancelled.
From DATE on, orders reach the simulated broker exactly as they would without the wrapper.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

from ..types import Bar, Fill, Order, OrderStatus
from .base import Broker


class TradeFromBroker(Broker):
    def __init__(self, inner: Broker, start: date):
        self.inner, self.start = inner, start
        self.name = f"{inner.name}+from{start.isoformat()}"
        self.held: dict[str, list[Order]] = defaultdict(list)
        self._cancelled: list[str] = []

    def submit(self, order: Order) -> None:
        order.status = OrderStatus.SUBMITTED
        self.held[order.symbol].append(order)

    def on_bar(self, bar: Bar) -> list[Fill]:
        orders, self.held[bar.symbol] = self.held.get(bar.symbol, []), []
        if bar.ts.date() < self.start:
            for o in orders:                      # would fill before the start: never happened
                o.status = OrderStatus.CANCELLED
                self._cancelled.append(o.id)
        else:
            for o in orders:
                self.inner.submit(o)              # fills at this bar, as it would have without us
        return self.inner.on_bar(bar)

    def cancel(self, order_id: str) -> None:
        for sym, orders in self.held.items():
            if any(o.id == order_id for o in orders):
                for o in orders:
                    if o.id == order_id:
                        o.status = OrderStatus.CANCELLED
                self.held[sym] = [o for o in orders if o.id != order_id]
                self._cancelled.append(order_id)
                return
        self.inner.cancel(order_id)

    def drain_cancels(self) -> list[str]:
        out, self._cancelled = self._cancelled + self.inner.drain_cancels(), []
        return out

    def positions(self) -> dict[str, float]:
        return self.inner.positions()
