"""The rules of ``vwap``, each checked against the order itself and not against the core's code.

A property gives the list of its broken cases, so a test can ask it about a planted fault too."""

from __future__ import annotations

import functools
import random
from collections.abc import Callable
from decimal import Decimal
from fractions import Fraction
from typing import Any

import exact
import harness
import pytest
import released
from harness import DAY, STEPS, Order, constraints_of, parent_of, plan_of, run_of, snapshots_of
from vector_trading.services.execution import (
    Decision,
    ExecutionError,
    ExecutionParam,
    Refuse,
    Send,
    Slice,
    floor_to_step,
    run_algo,
)

import vth.community_equitysi.vwap as package
from vth.community_equitysi.vwap import VwapAlgo

ALGO = VwapAlgo()
#: 1.0.0, which breaks each rule of 1.0.1: the fault that people had.
RELEASED = released.VwapAlgo()
#: A weight has 18 places and is rounded down.
WEIGHT = Fraction(1, 10**18)


def plan(order: Order, algo: Any = ALGO) -> tuple[Slice, ...] | str:
    """The plan, or the code of the refusal. A plan reads the history of the first reading only."""
    try:
        return plan_of(algo, order | {"readings": order["readings"][:1]})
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
    """The order with valid options, on the step and without a limit price or a smallest slice."""
    options = {k: v for k, v in order["options"].items() if (k, v) == ("fallback", "twap")}
    if order["options"].get("lookback_days") in range(3, 21):
        options["lookback_days"] = order["options"]["lookback_days"]
    step = Decimal(order["step"])
    changes = {"interval": 1, "span": max(1, order["span"])} if order["interval"] is None else {}
    if (order["interval"] or 1) > order["span"]:
        changes = {"interval": order["span"]}
    qty = str(Decimal(order["qty"]) // step * step)
    changes |= {"min_qty": "0", "min_notional": "0"}
    return order | {"options": options, "limit": None, "qty": qty} | changes


def told(decisions: list[Decision]) -> list[str]:
    """Each child's quantity, and the code or the reason of what ends the run."""
    return [
        str(item.child.qty)
        if isinstance(item, Send)
        else getattr(item, "code", "") or getattr(item, "reason", str(item))
        for item in decisions
    ]


# ---------------------------------------------------------------------- ALG-R9


@functools.cache
def r9_orders() -> list[tuple[Order, list[Fraction], list[Decimal]]]:
    """The random orders with a profile, their exact shares and their quantities. From 02:15 on the
    longest window, 15 hours, ends on the same UTC day, so 1.0.0 reads the same sessions."""
    found = []
    for _, drawn in harness.cases("ALG-R9", ALGO.name):
        order = usable(drawn) | {"start": harness.STARTS[1]}
        sessions, shares = exact.shares_of(order)
        if sessions >= 3 and shares is not None:
            found.append((order, shares, exact.quantities_of(order["qty"], order["step"], shares)))
    return found


def broken_r9(algo: Any) -> list[str]:
    """Each order whose plan or stored weights break ALG-R9."""
    found = []
    for order, shares, expected in r9_orders():
        got = plan(order, algo)
        if isinstance(got, str) or min(expected) <= 0:
            if got != "EXEC_SLICE_TOO_SMALL" or min(expected) > 0:
                found.append(f"ALG-R9: {order}: expected {expected}, got {got}")
            continue
        if [item.qty for item in got] != expected:
            found.append(f"ALG-R9: {order}: expected {expected}, got {[i.qty for i in got]}")
        near = [abs(Fraction(i.weight) - share) for i, share in zip(got, shares, strict=True)]
        if max(near) > WEIGHT * len(got) or sum(item.weight for item in got) != 1:
            found.append(f"ALG-R9: {order}: the weights {[i.weight for i in got]}, not {shares}")
    return found


def test_alg_r9_each_slice_is_the_floor_of_its_exact_share_and_the_rest_is_last() -> None:
    order = harness.simple(qty="9", slices=3, bars=profile(3, 5, 5, 5))
    assert [str(item.qty) for item in plan(order)] == ["3", "3", "3"], "ALG-R9: 9 in 3 slices"
    uneven = harness.simple(qty="10", slices=3, bars=profile(3, 25, 50, 25))
    assert [item.qty for item in plan(uneven)] == [2, 5, 3]
    assert [item.weight for item in plan(uneven)] == [Decimal(w) for w in ("0.25", "0.5", "0.25")]
    assert len([1 for _, _, expected in r9_orders() if min(expected) > 0]) > 500
    found = broken_r9(ALGO)
    assert not found, f"{len(found)} orders differ\n" + "\n".join(found[:3])


def test_alg_r9_the_children_are_the_planned_slices() -> None:
    for order, _, expected in r9_orders():
        if min(expected) > 0:
            sent = [item.child.qty for item in run_of(ALGO, order) if isinstance(item, Send)]
            assert sent == expected[: len(sent)], f"ALG-R9: {order}: expected {expected}, {sent=}"


def cut(share: Fraction, places: int) -> Decimal:
    """``share`` with ``places`` decimal places, rounded down."""
    return Decimal(int(share * 10**places)).scaleb(-places)


R9_FAULTS: dict[str, Callable[[Decimal, Fraction, Decimal], Decimal]] = {
    "the share is cut to 18 places": lambda qty, share, step: floor_to_step(
        qty * cut(share, 18), step
    ),
    "the share is cut to 27 places": lambda qty, share, step: floor_to_step(
        qty * cut(share, 27), step
    ),
    "the slice is rounded to the nearest step": lambda qty, share, step: (
        round(Fraction(qty) * share / Fraction(step)) * step
    ),
    "the slice is one step short": lambda qty, share, step: (
        floor_to_step(qty * cut(share, 18), step) - step
    ),
}


@pytest.mark.parametrize("name", R9_FAULTS)
def test_alg_r9_a_planted_fault_is_noticed(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(package, "_share_of", R9_FAULTS[name])
    assert len(broken_r9(ALGO)) > 5


def test_alg_r9_1_0_0_and_a_rest_on_the_first_slice_are_noticed() -> None:
    assert len(broken_r9(RELEASED)) > 5
    assert len(broken_r9(harness.RestFirst(ALGO))) > 100


# ---------------------------------------------------------------------- ALG-R10


def broken_r10(algo: Any) -> list[str]:
    """Each order for which the uniform profile does not give the quantities of ``twap``: 1,000
    random ones, from fewer steps than slices up, without bars or with two sessions of them."""
    found = []
    rng = random.Random("ALG-R10")
    for _ in range(1_000):
        n, step = rng.choice((1, 2, 3, 6, 7, 9, rng.randint(1, 60))), Decimal(rng.choice(STEPS))
        lots = n * rng.choice((1, 1, 2, 3, rng.randint(1, 10**6))) + rng.choice((0, 0, 0, -1, 1))
        order = harness.simple(qty=str(max(1, lots) * step), slices=n, step=str(step))
        order |= {"min_qty": "0", "options": {"fallback": "twap"}}
        order["bars"] = profile(rng.choice((0, 2)), *[rng.randint(1, 9) for _ in range(n)])
        each = floor_to_step(Decimal(order["qty"]) / Decimal(n), step)
        expected = [str(each)] * (n - 1) + [str(Decimal(order["qty"]) - each * (n - 1))]
        got = plan(order, algo)
        if isinstance(got, str):
            right = got == "EXEC_SLICE_TOO_SMALL" and each == 0
        else:
            right = [str(item.qty) for item in got] == expected and each > 0
        if not right:
            found.append(f"ALG-R10: {order['qty']} in {n}, step {step}: want {expected}, got {got}")
    return found


def test_alg_r10_the_uniform_profile_gives_the_quantities_of_twap() -> None:
    order = harness.simple(qty="3", slices=3, options={"fallback": "twap"})
    assert [str(item.qty) for item in plan(order)] == ["1", "1", "1"]
    assert told(run_of(ALGO, order)) == ["1", "1", "1"]
    assert plan(order, RELEASED) == "EXEC_SLICE_TOO_SMALL"
    # The planner without history, which the runtime does not use for this algorithm.
    slices = ALGO.plan(parent_of(order, "vwap"), constraints_of(order))
    assert [str(item.qty) for item in slices] == ["1", "1", "1"]
    found = broken_r10(ALGO)
    assert not found, f"{len(found)} orders differ\n" + "\n".join(found[:3])


def test_alg_r10_a_planted_fault_is_noticed(monkeypatch: pytest.MonkeyPatch) -> None:
    assert len(broken_r10(RELEASED)) > 100
    assert len(broken_r10(harness.RestFirst(ALGO))) > 100
    monkeypatch.setattr(package, "_share_of", R9_FAULTS["the share is cut to 18 places"])
    assert len(broken_r10(ALGO)) > 100


# ---------------------------------------------------------------------- ALG-R4 and ALG-R8


def test_alg_r4_fewer_than_three_sessions_plan_nothing_without_the_fallback() -> None:
    two = harness.simple(qty="10", slices=3, bars=profile(2, 25, 50, 25))
    fallback = two | {"options": {"fallback": "twap"}}
    assert plan(two) == "EXEC_NO_PROFILE"
    assert [item.qty for item in plan(fallback)] == [3, 3, 4]
    assert ALGO.profile(parent_of(fallback, "vwap"), snapshots_of(fallback)[0].history) == "uniform"
    seen = {True: 0, False: 0}
    for _, drawn in harness.cases("ALG-R4", ALGO.name):
        order = usable(drawn)
        sessions, shares = harness.shares_of(order)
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
