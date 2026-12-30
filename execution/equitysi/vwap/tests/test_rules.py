"""The rules of ``vwap``, each checked against the order itself and not against the core's code."""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction
from typing import Any

import harness
import pytest
from harness import DAY, Order, constraints_of, parent_of, plan_of, run_of, shares_of, snapshots_of
from vector_trading.services.execution import (
    ExecutionError,
    ExecutionParam,
    Refuse,
    Send,
    Slice,
    run_algo,
)

from vth.community_equitysi.vwap import VwapAlgo

ALGO = VwapAlgo()
#: A weight has 18 places and is rounded down.
WEIGHT = Fraction(1, 10**18)


def plan(order: Order) -> tuple[Slice, ...] | str:
    """The plan, or the code of the refusal."""
    try:
        return plan_of(ALGO, order)
    except ExecutionError as error:
        return error.code


def profile(sessions: int, *volumes: int) -> list[list[Any]]:
    """Bars of ``sessions`` earlier days, one bar in each bucket of a minute."""
    return [
        [60 * (index + 1) - DAY * day, str(volume)]
        for day in range(sessions, 0, -1)
        for index, volume in enumerate(volumes)
    ]


def usable(order: Order) -> Order:
    """The order with valid options, on the step and without a limit price."""
    options = {k: v for k, v in order["options"].items() if (k, v) == ("fallback", "twap")}
    if order["options"].get("lookback_days") in range(3, 21):
        options["lookback_days"] = order["options"]["lookback_days"]
    step = Decimal(order["step"])
    changes = {"interval": 1, "span": max(1, order["span"])} if order["interval"] is None else {}
    if (order["interval"] or 1) > order["span"]:
        changes = {"interval": order["span"]}
    qty = str(Decimal(order["qty"]) // step * step)
    return order | {"options": options, "limit": None, "qty": qty} | changes


def test_alg_r3_each_slice_is_the_floor_of_its_weight_and_the_rest_is_last() -> None:
    order = harness.simple(qty="10", slices=3, bars=profile(3, 25, 50, 25))
    assert [item.qty for item in plan(order)] == [2, 5, 3]
    assert [item.weight for item in plan(order)] == [Decimal(w) for w in ("0.25", "0.5", "0.25")]
    planned = 0
    for _, drawn in harness.cases("ALG-R3", ALGO.name):
        order = usable(drawn) | {"min_qty": "0"}
        sessions, shares = shares_of(order)
        got = plan(order)
        if sessions < 3 or shares is None:
            continue
        if isinstance(got, str):  # one slice is empty
            assert harness.smallest_of(order, "vwap") <= Decimal(order["step"])
            assert got == "EXEC_SLICE_TOO_SMALL", f"ALG-R3: {order}: {got}"
            continue
        planned += 1
        for item, share in zip(got, shares, strict=True):
            near = abs(Fraction(item.weight) - share)
            assert near <= WEIGHT * len(got), f"ALG-R3: {order}: weight {item.weight}, not {share}"
        assert sum(item.weight for item in got) == 1
        step, lots = Decimal(order["step"]), Fraction(order["qty"]) / Fraction(order["step"])
        whole = [int(lots * Fraction(item.weight)) for item in got[:-1]]
        expected = [part * step for part in [*whole, int(lots) - sum(whole)]]
        quantities = [item.qty for item in got]
        assert quantities == expected, f"ALG-R3: {order}: expected {expected}, got {quantities}"
        sent = [item.child.qty for item in run_of(ALGO, order) if isinstance(item, Send)]
        assert sent == expected[: len(sent)], f"ALG-R3: {order}: expected {expected}, {sent=}"
    assert planned > 0


def test_alg_r9_each_slice_is_the_floor_of_its_exact_share_and_the_rest_is_last() -> None:
    order = harness.simple(qty="9", slices=3, bars=profile(3, 5, 5, 5))
    assert [str(item.qty) for item in plan(order)] == ["3", "3", "3"], "ALG-R9: 9 in 3 slices"
    planned = 0
    for _, drawn in harness.cases("ALG-R9", ALGO.name):
        # From 02:15 on the longest window, 15 hours, ends on the same UTC day.
        order = usable(drawn) | {"min_qty": "0", "min_notional": "0", "start": harness.STARTS[1]}
        sessions, shares = shares_of(order)
        got = plan(order)
        if sessions < 3 or shares is None:
            continue
        step, lots = Decimal(order["step"]), Fraction(order["qty"]) / Fraction(order["step"])
        whole = [int(lots * share) for share in shares[:-1]]
        expected = [part * step for part in [*whole, int(lots) - sum(whole)]]
        if min(expected) <= 0:
            assert got == "EXEC_SLICE_TOO_SMALL", f"ALG-R9: {order}: {got}"
            continue
        planned += 1
        quantities = [item.qty for item in got]
        assert quantities == expected, f"ALG-R9: {order}: expected {expected}, got {quantities}"
        sent = [item.child.qty for item in run_of(ALGO, order) if isinstance(item, Send)]
        assert sent == expected[: len(sent)], f"ALG-R9: {order}: expected {expected}, {sent=}"
    assert planned > 500


def test_alg_r4_fewer_than_three_sessions_plan_nothing_without_the_fallback() -> None:
    two = harness.simple(qty="10", slices=3, bars=profile(2, 25, 50, 25))
    fallback = two | {"options": {"fallback": "twap"}}
    assert plan(two) == "EXEC_NO_PROFILE"
    assert [item.qty for item in plan(fallback)] == [3, 3, 4]
    assert ALGO.profile(parent_of(fallback, "vwap"), snapshots_of(fallback)[0].history) == "uniform"
    seen = {True: 0, False: 0}
    for _, drawn in harness.cases("ALG-R4", ALGO.name):
        order = usable(drawn) | {"min_qty": "0"}
        sessions, shares = shares_of(order)
        n = order["span"] // order["interval"]
        few, history = sessions < 3, snapshots_of(order)[0].history
        parent = parent_of(order, "vwap")
        if "fallback" in order["options"]:
            expected = "uniform" if few or shares is None else "volume"
            assert ALGO.profile(parent, history) == expected, f"ALG-R4: {order}"
            got = plan(order)
            assert got != "EXEC_NO_PROFILE", f"ALG-R4: {order}: refused in spite of the fallback"
            if few and not isinstance(got, str):
                weights = [abs(Fraction(item.weight) - Fraction(1, n)) for item in got]
                assert max(weights) <= WEIGHT * n, f"ALG-R4: {order}: weights not uniform"
        else:
            refused = plan(order) == "EXEC_NO_PROFILE"
            assert refused == (few or shares is None), f"ALG-R4: {order}: {sessions} sessions"
            seen[few] += 1
    assert min(seen.values()) > 0


def test_alg_r4_a_decision_without_the_profile_is_refused() -> None:
    """The plan had its profile and the history is gone when the first slice is due."""
    order = harness.simple(qty="10", slices=3, bars=profile(3, 25, 50, 25))
    early = snapshots_of(order | {"readings": [[-1, "100", None]]})
    late = snapshots_of(order | {"bars": profile(2, 25, 50, 25)})
    decision = run_algo(ALGO, parent_of(order, "vwap"), [*early, *late])[-1]
    assert isinstance(decision, Refuse)
    assert decision.code == "EXEC_NO_PROFILE"


def test_alg_r8_a_quantity_off_the_step_is_refused() -> None:
    order = harness.simple(qty="10", slices=3, bars=profile(3, 25, 50, 25))
    ALGO.validate(parent_of(order, "vwap"), constraints_of(order))
    assert plan(order | {"qty": "10.5"}) == "EXEC_PARAM"
    for rng, drawn in harness.cases("ALG-R8", ALGO.name):
        order = usable(drawn)
        off = Decimal(order["step"]) * rng.choice((1, 5, 9, rng.randint(1, 99_999))) / 100_000
        ALGO.validate(parent_of(order, "vwap"), constraints_of(order))
        bad = order | {"qty": str(Decimal(order["qty"]) + off)}
        with pytest.raises(ExecutionParam) as refusal:
            ALGO.validate(parent_of(bad, "vwap"), constraints_of(bad))
        assert refusal.value.details["field"] == "qty", f"ALG-R8: {bad}: {refusal.value}"
