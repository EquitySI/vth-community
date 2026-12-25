"""The contract of the algorithm (`check_algo`) and one run over scripted snapshots, offline."""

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
from vth.community_your_login.my_execution import HalfAndRest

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


def test_it_refuses_a_quantity_off_the_step() -> None:
    with pytest.raises(ExecutionParam, match="not a multiple of step_size") as refused:
        HalfAndRest().validate(parent(qty=Decimal("1.05")), CONSTRAINTS)
    assert refused.value.code == "EXEC_PARAM"
    assert refused.value.details == {"field": "qty", "value": "1.05"}


def test_it_plans_an_odd_number_of_lots_on_the_step() -> None:
    order = parent(qty=Decimal("1.1"))
    HalfAndRest().validate(order, CONSTRAINTS)
    plan = HalfAndRest().plan(order, CONSTRAINTS)
    assert [part.qty for part in plan] == [Decimal("0.5"), Decimal("0.6")]
