"""The rules of ``twap``, each checked against the order itself and not against the core's code."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any

import harness
import pytest
from harness import Order, constraints_of, parent_of, plan_of, run_of, snapshots_of
from vector_trading.services.execution import (
    Child,
    Constraints,
    Decision,
    ExecutionError,
    ExecutionParam,
    Finish,
    OrderType,
    ParentState,
    Refuse,
    Send,
    Snapshot,
    TimeInForce,
    Wait,
    run_algo,
)

from vth.community_equitysi.twap import TwapAlgo

ALGO = TwapAlgo()


def quantities(order: Order) -> list[Decimal] | str:
    """The planned quantities, or the code of the refusal."""
    try:
        return [item.qty for item in plan_of(ALGO, order)]
    except ExecutionError as error:
        return error.code


def test_alg_r2_each_slice_is_the_floor_and_the_rest_is_last() -> None:
    assert quantities(harness.simple(qty="10", slices=3)) == [3, 3, 4]
    planned = 0
    for _, order in harness.cases("ALG-R2", ALGO.name):
        order |= {"interval": order["interval"] or 60, "options": {}, "limit": None}
        step, n = Decimal(order["step"]), order["span"] // order["interval"]
        lots = Fraction(order["qty"]) / Fraction(order["step"])
        if n == 0 or lots.denominator != 1:
            continue
        each = int(lots) // n
        expected = [each * step] * (n - 1) + [(int(lots) - each * (n - 1)) * step]
        got = quantities(order)
        if each == 0 or each * step < Decimal(order["min_qty"]):
            expected = "EXEC_SLICE_TOO_SMALL"
        else:
            planned += 1
            sent = [item.child.qty for item in run_of(ALGO, order) if isinstance(item, Send)]
            assert sent == expected[: len(sent)], f"ALG-R2: {order}: expected {expected}, {sent=}"
        assert got == expected, f"ALG-R2: {order}: expected {expected}, got {got}"
    assert planned > 0


def test_alg_r8_a_quantity_off_the_step_is_refused() -> None:
    order = harness.simple(qty="10", slices=3)
    ALGO.validate(parent_of(order, "twap"), constraints_of(order))
    assert quantities(order | {"qty": "10.5"}) == "EXEC_PARAM"
    for rng, order in harness.cases("ALG-R8", ALGO.name):
        order |= {"interval": 60, "span": 600, "options": {}, "limit": None}
        step = Decimal(order["step"])
        whole = Decimal(order["qty"]) // step * step
        off = step * rng.choice((1, 5, 9, rng.randint(1, 99_999))) / 100_000
        ALGO.validate(parent_of(order | {"qty": str(whole)}, "twap"), constraints_of(order))
        bad = order | {"qty": str(whole + off)}
        with pytest.raises(ExecutionParam) as refusal:
            ALGO.validate(parent_of(bad, "twap"), constraints_of(bad))
        assert refusal.value.details["field"] == "qty", f"ALG-R8: {bad}: {refusal.value}"


#: The text of the refusal of ALG-R14: the quantity, the step, the smallest quantity, what helps.
TEXT = re.compile(
    r"algorithm 'twap' cannot send a slice of (\S+) for BTCUSDT: step_size is (\S+) and min_qty is "
    r"(\S+); use a longer --interval or a larger order\."
)


def decided(algo: Any, order: Order, index: int, rules: Constraints) -> Decision | str:
    """The decision about slice ``index`` when it is due and the market has ``rules``."""
    parent = parent_of(order, "twap")
    state = ParentState(parent, 1, (), Decimal(0), parent.qty, index)
    due = parent.window.start + parent.window.require_interval("twap") * index
    try:
        return algo.decide(Snapshot(due, rules, None, (), Decimal(100)), state)
    except ValueError as error:
        return f"ValueError: {error}"


def changes() -> Iterator[tuple[Order, int, Order]]:
    """1,000 orders that can be planned, the slice at which the market changes and its new step and
    smallest quantity: around the slice, around the whole order, or the same as before."""
    for rng, order in harness.cases("ALG-R14", ALGO.name):
        n = order["span"] // (order["interval"] or 60) or 1
        step = Decimal(order["step"])
        lots = max(n, int(Decimal(order["qty"]) // step))
        order |= {"interval": 60, "span": 60 * n, "options": {}, "limit": None}
        order |= {"qty": str(lots * step), "min_qty": str(step), "min_notional": "0"}
        each = lots // n
        larger = rng.choice((1, 1, 2, 3, 5, each, each + 1, lots, lots + 1, rng.randint(1, lots)))
        least = rng.choice((0, 1, larger, larger, each, each + 1, lots - each * (n - 1) + 1))
        yield order, rng.randrange(n), {"step": str(larger * step), "min_qty": str(least * step)}


def broken_r14(algo: Any) -> list[str]:
    """Every decision of ``algo`` that breaks ALG-R14, over the orders of ``changes``."""
    found = []
    for order, at, change in changes():
        qty, n = Fraction(order["qty"]), order["span"] // order["interval"]
        for index in range(n):
            now = order if index < at else order | change
            step, least = Fraction(now["step"]), Fraction(now["min_qty"])
            even = qty / n // step * step
            part = qty - even * (n - 1) if index == n - 1 and even else even
            got = decided(algo, order, index, constraints_of(now))
            if part == 0 or part < least:
                text = TEXT.fullmatch(got.message) if isinstance(got, Refuse) else None
                right = text is not None and got.code == "EXEC_SLICE_TOO_SMALL"
                right = right and [Fraction(item) for item in text.groups()] == [part, step, least]
                expected = "refused"
            else:
                right = isinstance(got, Send) and (got.child.index, got.child.qty) == (index, part)
                expected = f"{Decimal(part.numerator) / part.denominator} is sent"
            if not right:
                found.append(
                    f"ALG-R14: qty {qty}, {n} slices, slice {index} on step {now['step']} and "
                    f"min_qty {now['min_qty']}: expected {expected}, got {got}"
                )
            if expected == "refused":
                break
    return found


def test_alg_r14_a_larger_step_stops_the_run() -> None:
    order = harness.simple(qty="9", slices=3)
    first = decided(ALGO, order, 0, constraints_of(order))
    assert isinstance(first, Send)
    assert first.child.qty == 3
    second = decided(ALGO, order, 1, constraints_of(order | {"step": "5"}))
    assert isinstance(second, Refuse), f"ALG-R14: step 5 at the second slice: {second}"
    assert second.code == "EXEC_SLICE_TOO_SMALL"
    found = broken_r14(ALGO)
    assert not found, f"{len(found)} decisions differ\n" + "\n".join(found[:3])


@pytest.mark.parametrize(
    ("step", "expected"),
    [("2.5", "2.5"), ("2.999", "2.999"), ("3", "3"), ("3.001", None), ("5", None), ("10", None)],
)
def test_alg_r14_the_step_at_the_limit(step: str, expected: str | None) -> None:
    """A step of exactly the slice changes nothing. One above it stops every slice, the last too."""
    order = harness.simple(qty="9", slices=3)
    rules = constraints_of(order | {"step": step})
    for index in (0, 1):
        got = decided(ALGO, order, index, rules)
        sent = str(got.child.qty) if isinstance(got, Send) else None
        assert sent == expected, f"step {step}, slice {index}: {got}"
    assert isinstance(decided(ALGO, order, 2, rules), Send if expected else Refuse)


@pytest.mark.parametrize(("least", "sent"), [("2", True), ("3", True), ("3.001", False)])
def test_alg_r14_min_qty_at_the_limit(least: str, sent: bool) -> None:
    order = harness.simple(qty="9", slices=3)
    for index in range(3):
        got = decided(ALGO, order, index, constraints_of(order | {"min_qty": least}))
        assert isinstance(got, Send if sent else Refuse), f"min_qty {least}, slice {index}: {got}"


def run_changed(order: Order, at: int, **change: str) -> list[Decision]:
    """The whole run when the market has ``change`` from reading ``at`` on. ``run_algo`` refuses a
    child that is not the planned one, as the runtime does."""
    snapshots = snapshots_of(order)
    late = [replace(item, constraints=constraints_of(order | change)) for item in snapshots[at:]]
    return run_algo(ALGO, parent_of(order, "twap"), [*snapshots[:at], *late])


def told(decisions: list[Decision]) -> list[str]:
    """Each child's quantity, and the code of a refusal."""
    return [
        str(item.child.qty) if isinstance(item, Send) else getattr(item, "code", str(item))
        for item in decisions
    ]


def test_alg_r14_nothing_is_sent_after_the_change() -> None:
    order = harness.simple(qty="9", slices=3)
    assert told(run_changed(order, 0)) == ["3", "3", "3"]
    assert told(run_changed(order, 1, step="3")) == ["3", "3", "3"]
    assert told(run_changed(order, 1, step="5")) == ["3", "EXEC_SLICE_TOO_SMALL"]


def test_alg_r14_a_larger_step_at_the_last_slice_stops_the_run() -> None:
    """The rest on the last slice would be the whole order, 9: refused, and the text says 0."""
    order = harness.simple(qty="9", slices=3)
    decisions = run_changed(order, 2, step="5")
    assert told(decisions) == ["3", "3", "EXEC_SLICE_TOO_SMALL"]
    assert "a slice of 0 for" in decisions[-1].message


def test_alg_r14_a_larger_min_qty_on_the_same_step_stops_the_run() -> None:
    """The one change from 1.0.0 without a new step: qty 11 is 3, 3, 5, and min_qty 4 at the second
    slice stops the run there, so the last slice, 5, is not sent."""
    order = harness.simple(qty="11", slices=3)
    assert told(run_changed(order, 0)) == ["3", "3", "5"]
    decisions = run_changed(order, 1, min_qty="4")
    assert told(decisions) == ["3", "EXEC_SLICE_TOO_SMALL"]
    assert "a slice of 3 for" in decisions[-1].message
    assert told(run_changed(order, 2, min_qty="4")) == ["3", "3", "5"]


def test_alg_r14_a_step_that_changes_back_before_the_slice_is_due_stops_nothing() -> None:
    order = harness.simple(qty="9", slices=3)
    first, second, third = snapshots_of(order)
    larger = constraints_of(order | {"step": "5"})
    early = replace(first, at=second.at - timedelta(seconds=1), constraints=larger)
    decisions = run_algo(ALGO, parent_of(order, "twap"), [first, early, second, third])
    assert [item.child.qty for item in decisions if isinstance(item, Send)] == [3, 3, 3]
    assert not any(isinstance(item, Refuse) for item in decisions)


class Fault:
    """A planted fault: ``TwapAlgo`` whose refusals are turned into ``instead``."""

    def __init__(self, instead: Callable[[Refuse, Snapshot, ParentState], Decision]) -> None:
        self.instead = instead

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        got = ALGO.decide(snapshot, state)
        return self.instead(got, snapshot, state) if isinstance(got, Refuse) else got


def sent(state: ParentState, qty: Decimal) -> Send:
    """A market child of ``qty`` for the next slice, whatever the rules say."""
    return Send(Child(state.next_index, qty, None, OrderType.MARKET, TimeInForce.DAY))


FAULTS: dict[str, Callable[[Refuse, Snapshot, ParentState], Decision]] = {
    "refuses at 0 only, not below min_qty": lambda got, now, state: ALGO.decide(
        replace(now, constraints=replace(now.constraints, min_qty=Decimal(0))), state
    ),
    "sends a child of 0": lambda got, now, state: sent(state, Decimal(0)),
    "sends a child of the new step": lambda got, now, state: sent(state, now.constraints.step_size),
    "sends the whole order as the last slice": lambda got, now, state: (
        sent(state, state.parent.qty)
        if now.at + state.parent.window.require_interval("twap") >= state.parent.window.end
        else got
    ),
    "waits for the next slice": lambda got, now, state: Wait(now.at + timedelta(seconds=1)),
    "ends as if the plan was complete": lambda got, now, state: Finish("plan-complete"),
    "refuses with another code": lambda got, now, state: Refuse("EXEC_PARAM", got.message),
    "does not name the quantity": lambda got, now, state: Refuse(
        got.code, re.sub(r"a slice of \S+", "a slice", got.message)
    ),
}


@pytest.mark.parametrize("name", FAULTS)
def test_alg_r14_a_planted_fault_is_noticed(name: str) -> None:
    assert len(broken_r14(Fault(FAULTS[name]))) > 10
