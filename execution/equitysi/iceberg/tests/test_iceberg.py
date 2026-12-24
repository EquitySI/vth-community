"""The reference algorithm on core's harness: plan, decide, refusals and reproduction."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from harness import CONSTRAINTS, LIMIT, SYMBOL, T0, WINDOW, parent, snapshot
from vector_trading.services.execution import (
    ExecutionParam,
    ExecutionSliceTooSmall,
    FakeClock,
    Finish,
    Refuse,
    ScriptedSource,
    Send,
    Wait,
    Window,
    content_hash,
    run_algo,
)
from vector_trading.services.execution.plan import validate_plan

from vth.community_equitysi.iceberg._options import parse_options
from vth.community_equitysi.iceberg.iceberg import ALGORITHM


def test_plan_sums_to_the_parent_with_the_remainder_on_the_last_slice() -> None:
    order = parent()
    slices = ALGORITHM.plan(order, CONSTRAINTS)

    assert [item.index for item in slices] == [0, 1, 2, 3]
    assert [item.qty for item in slices] == [
        Decimal("0.3"),
        Decimal("0.3"),
        Decimal("0.3"),
        Decimal("0.1"),
    ]
    assert sum((item.qty for item in slices), Decimal("0")) == order.qty
    assert slices[-1].qty == order.qty - Decimal("0.3") * 3
    assert [item.due_at for item in slices] == [
        T0,
        T0 + timedelta(minutes=5),
        T0 + timedelta(minutes=10),
        T0 + timedelta(minutes=15),
    ]
    assert all(item.price_rule.value == "limit" and item.price == LIMIT for item in slices)
    assert all(item.weight is None for item in slices)
    validate_plan(order, slices, ALGORITHM.name)


def test_plan_has_no_remainder_when_the_clip_divides_the_parent() -> None:
    order = parent(options={"clip_qty": "0.2"})
    slices = ALGORITHM.plan(order, CONSTRAINTS)

    assert [item.qty for item in slices] == [Decimal("0.2")] * 5
    assert sum((item.qty for item in slices), Decimal("0")) == order.qty


def test_decide_waits_sends_and_finishes_on_the_scripted_source() -> None:
    order = parent()
    moments = [
        T0,
        T0 + timedelta(minutes=1),
        T0 + timedelta(minutes=5),
        T0 + timedelta(minutes=10),
        T0 + timedelta(minutes=15),
        WINDOW.end,
    ]
    source = ScriptedSource([snapshot(moment) for moment in moments], CONSTRAINTS)
    clock = FakeClock(T0)
    readings = []
    for moment in moments:
        clock.set(moment)
        readings.append(asyncio.run(source.snapshot(order.account, order.symbol, clock())))

    decisions = run_algo(ALGORITHM, order, readings)

    assert [type(item).__name__ for item in decisions] == [
        "Send",
        "Wait",
        "Send",
        "Send",
        "Send",
        "Finish",
    ]
    sends = [item for item in decisions if isinstance(item, Send)]
    assert [item.child.index for item in sends] == [0, 1, 2, 3]
    assert [item.child.qty for item in sends] == [
        Decimal("0.3"),
        Decimal("0.3"),
        Decimal("0.3"),
        Decimal("0.1"),
    ]
    assert all(item.child.order_type.value == "LIMIT" for item in sends)
    assert all(item.child.tif.value == "GTC" for item in sends)
    assert all(item.child.price == LIMIT for item in sends)

    wait = decisions[1]
    assert isinstance(wait, Wait)
    assert wait.until == T0 + timedelta(minutes=5)
    finish = decisions[-1]
    assert isinstance(finish, Finish)
    assert finish.reason == "plan-complete"


def test_the_wait_is_a_future_instant_the_fake_clock_can_reach() -> None:
    clock = FakeClock(T0 + timedelta(minutes=1))
    source = ScriptedSource(
        [snapshot(T0), snapshot(T0 + timedelta(minutes=1)), snapshot(T0 + timedelta(minutes=5))],
        CONSTRAINTS,
    )
    readings = []
    for moment in (T0, T0 + timedelta(minutes=1), T0 + timedelta(minutes=5)):
        clock.set(moment)
        readings.append(asyncio.run(source.snapshot("fake:main", SYMBOL, clock())))

    decisions = run_algo(ALGORITHM, parent(), readings)

    wait = decisions[1]
    assert isinstance(wait, Wait)
    clock.set(T0 + timedelta(minutes=1))
    asyncio.run(clock.sleep_until(wait.until))
    assert clock() == T0 + timedelta(minutes=5)


def test_finishes_at_the_window_end_when_a_slice_is_still_due() -> None:
    decisions = run_algo(ALGORITHM, parent(), [snapshot(T0), snapshot(WINDOW.end)])

    assert isinstance(decisions[0], Send)
    assert isinstance(decisions[1], Finish)
    assert decisions[1].reason == "window-end"


def test_a_clip_below_min_notional_is_refused_before_submit() -> None:
    decisions = run_algo(ALGORITHM, parent(), [snapshot(T0, reference=Decimal("10"))])

    assert len(decisions) == 1
    refusal = decisions[0]
    assert isinstance(refusal, Refuse)
    assert refusal.code == "EXEC_SLICE_TOO_SMALL"


def test_a_last_clip_below_min_notional_is_refused_after_earlier_sends() -> None:
    moments = [
        T0,
        T0 + timedelta(minutes=5),
        T0 + timedelta(minutes=10),
        T0 + timedelta(minutes=15),
    ]
    decisions = run_algo(
        ALGORITHM, parent(), [snapshot(moment, reference=Decimal("40")) for moment in moments]
    )

    assert [type(item).__name__ for item in decisions] == ["Send", "Send", "Send", "Refuse"]
    sends = decisions[:3]
    assert all(isinstance(item, Send) for item in sends)
    assert [item.child.qty for item in sends if isinstance(item, Send)] == [
        Decimal("0.3"),
        Decimal("0.3"),
        Decimal("0.3"),
    ]
    refusal = decisions[-1]
    assert isinstance(refusal, Refuse)
    assert refusal.code == "EXEC_SLICE_TOO_SMALL"
    assert "0.1" in refusal.message


@pytest.mark.parametrize(
    ("options", "field"),
    [
        ({}, "clip_qty"),
        ({"clip_qty": "abc"}, "clip_qty"),
        ({"clip_qty": "0"}, "clip_qty"),
        ({"clip_qty": "-0.3"}, "clip_qty"),
        ({"clip_qty": "NaN"}, "clip_qty"),
        ({"clip_qty": True}, "clip_qty"),
        ({"clip_qty": "0.25"}, "clip_qty"),
        ({"tip": "0.3"}, "tip"),
    ],
)
def test_a_bad_option_is_exec_param_naming_the_field(
    options: dict[str, object], field: str
) -> None:
    with pytest.raises(ExecutionParam) as caught:
        ALGORITHM.validate(parent(options=options), CONSTRAINTS)

    assert caught.value.code == "EXEC_PARAM"
    assert caught.value.details["field"] == field


def test_the_option_parser_refuses_a_float() -> None:
    # ParentOrder refuses a float before the algorithm sees it; the parser refuses it too.
    with pytest.raises(ExecutionParam) as caught:
        parse_options(ALGORITHM.name, ALGORITHM.options_schema, {"clip_qty": 0.25})
    assert caught.value.details["field"] == "clip_qty"


def test_a_float_clip_is_refused_by_the_parent_model() -> None:
    with pytest.raises(TypeError, match="float"):
        parent(options={"clip_qty": 0.25})


def test_refuses_a_parent_without_a_limit_price() -> None:
    with pytest.raises(ExecutionParam) as caught:
        ALGORITHM.validate(parent(limit_price=None), CONSTRAINTS)
    assert caught.value.details["field"] == "limit_price"


def test_refuses_a_window_without_an_interval() -> None:
    with pytest.raises(ExecutionParam) as caught:
        ALGORITHM.validate(parent(window=Window(WINDOW.start, WINDOW.end)), CONSTRAINTS)
    assert caught.value.details["field"] == "interval"


def test_refuses_more_clips_than_the_window_holds() -> None:
    with pytest.raises(ExecutionParam) as caught:
        ALGORITHM.validate(parent(options={"clip_qty": "0.1"}), CONSTRAINTS)
    assert caught.value.details["field"] == "clip_qty"
    assert caught.value.details["slices"] == 10
    assert caught.value.details["fit"] == 6
    assert caught.value.details["interval"] == 300


def test_refuses_a_clip_below_min_qty() -> None:
    constraints = replace(CONSTRAINTS, min_qty=Decimal("0.4"))
    with pytest.raises(ExecutionParam) as caught:
        ALGORITHM.validate(parent(options={"clip_qty": "0.3"}), constraints)
    assert caught.value.details["field"] == "clip_qty"


def test_refuses_a_tail_below_min_qty() -> None:
    constraints = replace(CONSTRAINTS, min_qty=Decimal("0.5"))
    with pytest.raises(ExecutionSliceTooSmall) as caught:
        ALGORITHM.validate(parent(options={"clip_qty": "0.6"}), constraints)
    assert caught.value.details["qty"] == "0.4"


def test_refuses_a_clip_at_or_above_the_parent() -> None:
    with pytest.raises(ExecutionParam) as caught:
        ALGORITHM.validate(parent(options={"clip_qty": "1.0"}), CONSTRAINTS)
    assert caught.value.details["field"] == "clip_qty"


def test_refuses_a_clip_above_the_venue_maximum() -> None:
    constraints = replace(CONSTRAINTS, max_qty=Decimal("0.2"))
    with pytest.raises(ExecutionParam) as caught:
        ALGORITHM.validate(parent(), constraints)
    assert caught.value.details["field"] == "clip_qty"


def test_refuses_a_qty_off_the_step() -> None:
    with pytest.raises(ExecutionParam) as caught:
        ALGORITHM.validate(parent(qty=Decimal("1.05")), CONSTRAINTS)
    assert caught.value.details["field"] == "qty"


def test_refuses_a_limit_price_off_the_tick() -> None:
    with pytest.raises(ExecutionParam) as caught:
        ALGORITHM.validate(parent(limit_price=Decimal("100.005")), CONSTRAINTS)
    assert caught.value.details["field"] == "limit_price"


def test_refuses_a_symbol_that_does_not_match_the_instrument() -> None:
    with pytest.raises(ExecutionParam) as caught:
        ALGORITHM.validate(parent(symbol="ETHUSDT"), CONSTRAINTS)
    assert caught.value.details["field"] == "symbol"


def test_the_same_inputs_make_the_same_plan_and_hash() -> None:
    first = ALGORITHM.plan(parent(), CONSTRAINTS)
    second = ALGORITHM.plan(parent(), CONSTRAINTS)

    assert first == second
    assert content_hash(parent(), first) == content_hash(parent(), second)
    assert len(content_hash(parent(), first)) == 64
    assert run_algo(ALGORITHM, parent(), [snapshot()]) == run_algo(
        ALGORITHM, parent(), [snapshot()]
    )


def test_a_different_clip_makes_a_different_plan() -> None:
    first = ALGORITHM.plan(parent(), CONSTRAINTS)
    other_order = parent(options={"clip_qty": "0.2"})
    other = ALGORITHM.plan(other_order, CONSTRAINTS)

    assert other != first
    assert content_hash(other_order, other) != content_hash(parent(), first)
