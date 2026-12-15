"""The contract of the algorithm (`check_algo`), one run over scripted snapshots, offline, and the
native function against its Python stand-in."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from vector_trading.connectors.models import Constraints, Side
from vector_trading.extensions.testing import check_algo
from vector_trading.services.execution import (
    ExecutionParam,
    Finish,
    ParentOrder,
    Send,
    Snapshot,
    Wait,
    Window,
    run_algo,
)
from vth.community_kimnt93 import demo_rust
from vth.community_kimnt93.demo_rust import HalfAndRest

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
CONSTRAINTS = Constraints(
    symbol="BTCUSDT",
    tick_size=Decimal("0.01"),
    step_size=Decimal("0.1"),
    min_qty=Decimal("0.1"),
    max_qty=Decimal("1000"),
    min_notional=Decimal("10"),
)


def parent(**changes: object) -> ParentOrder:
    values: dict[str, object] = {
        "parent_id": "demo-1",
        "account": "fake:main",
        "symbol": "BTCUSDT",
        "side": Side.BUY,
        "qty": Decimal("1.0"),
        "limit_price": None,
        "window": Window(T0, T0 + timedelta(minutes=30)),
        "algo": HalfAndRest.name,
        "options": {},
    }
    values.update(changes)
    return ParentOrder(**values)  # type: ignore[arg-type]


def snapshot(at: datetime) -> Snapshot:
    return Snapshot(
        at=at, constraints=CONSTRAINTS, quote=None, history=(), reference_price=Decimal("100")
    )


def test_the_algorithm_meets_the_contract() -> None:
    check_algo(HalfAndRest)


def test_it_sends_a_half_then_the_rest() -> None:
    at = [T0, T0 + timedelta(minutes=5), T0 + timedelta(minutes=15), T0 + timedelta(minutes=16)]
    decisions = run_algo(HalfAndRest(), parent(), [snapshot(t) for t in at])
    assert [type(d) for d in decisions] == [Send, Wait, Send, Finish]
    assert decisions[0].child.qty == Decimal("0.5")
    assert decisions[1].until == T0 + timedelta(minutes=15)
    assert decisions[2].child.qty == Decimal("0.5")


def test_the_same_inputs_give_the_same_decisions() -> None:
    at = [T0, T0 + timedelta(minutes=15)]
    first = run_algo(HalfAndRest(), parent(), [snapshot(t) for t in at])
    assert run_algo(HalfAndRest(), parent(), [snapshot(t) for t in at]) == first


def test_it_refuses_a_limit_price_and_a_parent_it_cannot_split() -> None:
    with pytest.raises(ExecutionParam, match="limit price"):
        HalfAndRest().validate(parent(limit_price=Decimal("100")), CONSTRAINTS)
    with pytest.raises(ExecutionParam, match="two lots"):
        HalfAndRest().validate(parent(qty=Decimal("0.1")), CONSTRAINTS)


@pytest.mark.parametrize("total", [0, 1, 2, 3, 10, 11, 2**63, 2**64 - 1])
def test_the_lots_of_the_first_child(total: int) -> None:
    want = total // 2 or None
    assert demo_rust._first_lots(total) == want
    assert demo_rust.first_lots(total) == want  # the Rust module when built, else the stand-in


def test_a_parent_beyond_the_native_range_is_refused() -> None:
    with pytest.raises(ExecutionParam, match="two lots"):
        HalfAndRest().validate(parent(qty=Decimal(2**64) * Decimal("0.1")), CONSTRAINTS)
