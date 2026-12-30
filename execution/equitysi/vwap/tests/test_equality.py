"""ALG-R1: for the same order the plugin gives the plan, the child orders and the refusals of the
core's class, which is its version 1.0.0 (``released.py``); but for the orders that 1.0.1 changes on
purpose. 1,000 saved orders; the answers of those that changed were made anew."""

from __future__ import annotations

import ast
import functools
import inspect
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any

import exact
import harness
import pytest
import released
from harness import Order, answer, plan_of, read, refused
from vector_trading.services.execution import BUILTIN_ALGOS

from vth.community_equitysi.vwap import VwapAlgo

NAME = "vwap"
CORE = BUILTIN_ALGOS.get(NAME)
SAVED = read()
ORDERS: list[tuple[Order, Order]] = [(order, found) for order, found in SAVED["orders"]]

needs_core = pytest.mark.skipif(CORE is None, reason=f"the installed core has no {NAME}")


def differences(algo: Any) -> list[str]:
    """Each saved order that ``algo`` answers in another way than the core did."""
    found = []
    for number, (order, expected) in enumerate(ORDERS):
        got = answer(algo, order)[0]
        if got != expected:
            keys = sorted(k for k in {*got, *expected} if got.get(k) != expected.get(k))
            told = "; ".join(f"{k}: expected {expected.get(k)}, got {got.get(k)}" for k in keys)
            found.append(f"ALG-R1: order {number}, qty {order['qty']}, {told}"[:600])
    return found


@functools.cache
def answers(algo: type) -> list[tuple[Order, list[Any]]]:
    """What ``algo`` makes of each saved order, with the texts of its refusals."""
    return [answer(algo(), order) for order, _ in ORDERS]


def test_alg_r1_the_plugin_gives_the_saved_answers() -> None:
    wrong = [
        f"ALG-R1: order {number}, qty {order['qty']}: expected {saved}, got {got}"[:600]
        for number, ((order, saved), (got, _)) in enumerate(
            zip(ORDERS, answers(VwapAlgo), strict=True)
        )
        if got != saved
    ]
    assert not wrong, f"{len(wrong)} of {len(ORDERS)} orders differ\n" + "\n".join(wrong[:3])


#: The saved answers that 1.0.1 made anew, and why. An order can have two reasons.
MADE_ANEW = {
    "a new answer": 75,
    "a new plan": 26,
    "a share that was cut": 14,
    "a window that reaches 00:00 UTC": 29,
    "a lookback below 3": 12,
    "a slice below the smallest value": 29,
}


def reasons(order: Order) -> set[str]:
    """Why 1.0.1 may answer an order in another way than 1.0.0, read from the order alone."""
    found = set()
    lookback, fallback = order["options"].get("lookback_days", 5), order["options"].get("fallback")
    if lookback in (1, 2) and fallback != "twap":
        found.add("a lookback below 3")
    if order["interval"] is None or not 0 < order["interval"] <= order["span"]:
        return found
    if not isinstance(lookback, int) or not 1 <= lookback <= 20:
        return found
    start = datetime.fromisoformat(order["start"])
    if (start + timedelta(seconds=order["span"])).date() != start.date():
        found.add("a window that reaches 00:00 UTC")
    shares = exact.profile_of(order)
    if shares is None:
        return found
    quantities = exact.quantities_of(order["qty"], order["step"], shares)
    cut = [Fraction(int(share * 10**18), 10**18) for share in shares]
    if quantities != exact.quantities_of(order["qty"], order["step"], cut):
        found.add("a share that was cut")
    before = [bar for bar in harness.snapshots_of(order)[-1].history if bar[0] < start]
    prices = [bar[1] for bar in before[-1:]] + [Decimal(order["limit"] or "Infinity")]
    if min(quantities) * min(prices) < Decimal(order["min_notional"]):
        found.add("a slice below the smallest value")
    return found


def test_only_the_orders_that_1_0_1_names_get_another_answer() -> None:
    """1.0.0 is asked too. Where its answer differs, down to a text, there is a reason; every other
    saved answer is the one of 1.0.0. A plan made anew has the exact share in each slice."""
    seen: Counter[str] = Counter()
    pairs = zip(answers(VwapAlgo), answers(released.VwapAlgo), strict=True)
    for number, ((order, saved), (new, old)) in enumerate(zip(ORDERS, pairs, strict=True)):
        if new != old:
            assert reasons(order), f"order {number}: no reason for {old} to become {new}"
        if saved == old[0]:
            continue
        seen.update(["a new answer", *reasons(order)])
        if "plan" in saved:
            shares = exact.profile_of(order)
            assert shares is not None
            quantities = exact.quantities_of(order["qty"], order["step"], shares)
            assert [Decimal(item[2]) for item in saved["plan"]] == quantities, f"order {number}"
            seen["a new plan"] += 1
    assert dict(seen) == MADE_ANEW


@needs_core
def test_1_0_0_is_the_core_s_code_but_for_the_imports() -> None:
    def body(module: Any) -> str:
        tree = ast.parse(inspect.getsource(module))
        kept = [node for node in tree.body if not isinstance(node, ast.Import | ast.ImportFrom)]
        return ast.dump(ast.Module(kept, []))

    assert type(CORE).__module__.startswith("vector_trading.")
    assert body(released) == body(inspect.getmodule(type(CORE)))


def test_alg_r1_a_rest_on_the_first_slice_is_noticed() -> None:
    """The comparison itself: a plugin that gives 4, 3, 3 where the core gives 3, 3, 4 fails."""
    plans = [found["plan"] for _, found in ORDERS if "plan" in found]
    uneven = [plan for plan in plans if plan[0][2] != plan[-1][2]]
    assert len(uneven) > 100
    assert len(differences(harness.RestFirst(VwapAlgo()))) == len(uneven)


def test_the_saved_orders_cover_what_the_issue_lists() -> None:
    assert SAVED["algorithm"] == NAME
    assert SAVED["seed"] == harness.seed_of(NAME)
    assert len(ORDERS) == 1_000
    seen: Counter[str] = Counter()
    for order, found in ORDERS:
        seen.update(set(harness.traits(order, NAME)))
        seen["refused"] += refused(found) is not None
    missing = {name: seen[name] for name in harness.TRAITS[NAME] if seen[name] < 10}
    assert not missing
    assert seen["refused"] >= 100
    slices = {len(found["plan"]) for _, found in ORDERS if "plan" in found}
    assert {1, 60} <= slices
    assert max(slices) == 60


def test_plan_of_asks_for_the_plan_as_the_run_does() -> None:
    """The harness itself: one order by hand, qty 10 on step 1 in 3 slices is 3, 3, 4."""
    order = harness.simple(qty="10", slices=3, options={"fallback": "twap"})
    assert [str(item.qty) for item in plan_of(VwapAlgo(), order)] == ["3", "3", "4"]
