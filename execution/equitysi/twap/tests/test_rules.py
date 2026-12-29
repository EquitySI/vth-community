"""The rules of ``twap``, each checked against the order itself and not against the core's code."""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

import harness
import pytest
from harness import Order, constraints_of, parent_of, plan_of, run_of
from vector_trading.services.execution import ExecutionError, ExecutionParam, Send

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
