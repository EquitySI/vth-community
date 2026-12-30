"""The rules of ``twap``, each checked against the order itself and not against the core's code."""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from fractions import Fraction
from typing import Any

import harness
import pytest
from harness import Order, constraints_of, parent_of, plan_of, run_of
from vector_trading.services.execution import (
    Constraints,
    Decision,
    ExecutionError,
    ExecutionParam,
    ParentState,
    Refuse,
    Send,
    Snapshot,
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
                right = isinstance(got, Refuse) and got.code == "EXEC_SLICE_TOO_SMALL"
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
