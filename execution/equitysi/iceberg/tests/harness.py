"""Shared fixtures for the algorithm tests: one parent, one instrument, scripted snapshots."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from vector_trading.connectors.models import Constraints, Side
from vector_trading.services.execution import ParentOrder, Snapshot, Window

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
SYMBOL = "BTCUSDT"
LIMIT = Decimal("100.00")
WINDOW = Window(T0, T0 + timedelta(minutes=30), timedelta(minutes=5))
CONSTRAINTS = Constraints(
    symbol=SYMBOL,
    tick_size=Decimal("0.01"),
    step_size=Decimal("0.1"),
    min_qty=Decimal("0.1"),
    max_qty=Decimal("1000"),
    min_notional=Decimal("10"),
)


def parent(**changes: Any) -> ParentOrder:
    """A valid BUY parent: 1.0 over 30 minutes, 0.3 clips, limit 100.00."""
    values: dict[str, Any] = {
        "parent_id": "iceberg-1",
        "account": "fake:main",
        "symbol": SYMBOL,
        "side": Side.BUY,
        "qty": Decimal("1.0"),
        "limit_price": LIMIT,
        "window": WINDOW,
        "algo": "iceberg",
        "options": {"clip_qty": "0.3"},
    }
    values.update(changes)
    return ParentOrder(**values)


def snapshot(
    at: datetime = T0,
    *,
    reference: Decimal | None = Decimal("100"),
) -> Snapshot:
    """A snapshot with no touch and a fixed reference price; an iceberg needs neither."""
    return Snapshot(
        at=at, constraints=CONSTRAINTS, quote=None, history=(), reference_price=reference
    )
