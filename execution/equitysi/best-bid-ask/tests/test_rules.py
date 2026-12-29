"""The rules of ``best-bid-ask``, each checked against the order itself and not against the core's
code."""

from __future__ import annotations

import math
from collections.abc import Iterator
from decimal import Decimal
from fractions import Fraction
from typing import Any

import harness
import pytest
from harness import Order, constraints_of, parent_of, run_of
from vector_trading.services.execution import Decision, ExecutionParam, Refuse, Send, Wait

from vth.community_equitysi.best_bid_ask import BestBidAskAlgo

ALGO = BestBidAskAlgo()


def usable(order: Order) -> Order:
    """The order with valid options, on the step and on the tick, and large enough."""
    step, tick, interval = Decimal(order["step"]), Decimal(order["tick"]), order["interval"] or 1
    if interval > order["span"]:
        interval = order["span"]
    lots = max(Decimal(order["qty"]) // step, Decimal(order["span"] // interval))
    limit = order["limit"]
    return order | {
        "interval": interval,
        "options": {"touch": "take" if order["options"].get("touch") == "take" else "join"},
        "qty": str(lots * step),
        "limit": None if limit is None else str(Decimal(limit) // tick * tick),
        "min_qty": "0",
    }


def runs(rule: str) -> Iterator[tuple[Order, list[tuple[Decision, Any]]]]:
    """Every drawn order with each decision of its run and the quote that the decision read."""
    for _, drawn in harness.cases(rule, ALGO.name):
        order = usable(drawn)
        quotes = [reading[2] for reading in order["readings"]]
        yield order, list(zip(run_of(ALGO, order), quotes, strict=False))


def one(side: str, touch: str, bid: str, ask: str, limit: str | None = None) -> Decision:
    """The decision for one slice of 10 on tick 0.05."""
    readings = [[0, "100", [bid, ask]]]
    order = harness.simple(
        qty="10", slices=1, side=side, limit=limit, options={"touch": touch}, readings=readings
    )
    return run_of(ALGO, order)[0]


def rounded(price: str, tick: str, up: bool) -> Fraction:
    """``price`` on the tick, in fractions."""
    ticks = Fraction(price) / Fraction(tick)
    return (math.ceil(ticks) if up else math.floor(ticks)) * Fraction(tick)


def test_alg_r5_a_child_is_never_priced_worse_than_the_limit() -> None:
    assert one("BUY", "take", "100.00", "100.10", "100.05").child.price == Decimal("100.05")
    assert one("SELL", "take", "100.00", "100.10", "100.05").child.price == Decimal("100.05")
    clamped = 0
    for order, decisions in runs("ALG-R5"):
        if order["limit"] is None:
            continue
        limit, buy = Fraction(order["limit"]), order["side"] == "BUY"
        for decision, quote in decisions:
            if not isinstance(decision, Send):
                continue
            price = Fraction(decision.child.price)
            worse = price > limit if buy else price < limit
            assert not worse, f"ALG-R5: {order}: limit {limit}, child at {price}"
            touch = quote[1 if buy == (order["options"]["touch"] == "take") else 0]
            free = rounded(touch, order["tick"], up=touch == quote[1])
            clamped += price != free
            assert price == (min if buy else max)(free, limit), f"ALG-R5: {order}: {quote} {price}"
    assert clamped > 0


def test_alg_r6_join_rounds_the_touch_to_the_passive_side() -> None:
    assert one("BUY", "join", "100.07", "100.20").child.price == Decimal("100.05")
    assert one("SELL", "join", "100.00", "100.07").child.price == Decimal("100.10")
    off_tick = 0
    for drawn, _ in runs("ALG-R6"):
        order = drawn | {"limit": None, "options": {"touch": "join"}}
        buy = order["side"] == "BUY"
        for decision, reading in zip(run_of(ALGO, order), order["readings"], strict=False):
            if not isinstance(decision, Send):
                continue
            touch = reading[2][0 if buy else 1]
            expected = rounded(touch, order["tick"], up=not buy)
            off_tick += expected != Fraction(touch)
            price = decision.child.price
            assert Fraction(price) == expected, f"ALG-R6: {order}: {touch}: {expected}, got {price}"
    assert off_tick > 0


def test_alg_r7_nothing_is_sent_without_a_touch_whose_bid_is_below_its_ask() -> None:
    assert isinstance(one("BUY", "join", "100.00", "100.05"), Send)
    for bid, ask in (("100.10", "100.05"), ("100.05", "100.05")):
        decision = one("BUY", "join", bid, ask)
        assert isinstance(decision, Refuse)
        assert decision.code == "EXEC_NO_QUOTE"
    seen = {True: 0, False: 0}
    for order, decisions in runs("ALG-R7"):
        for decision, quote in decisions:
            good = quote is not None and 0 < Fraction(quote[0]) < Fraction(quote[1])
            if isinstance(decision, Send | Refuse):
                seen[good] += 1
            if not good:
                assert not isinstance(decision, Send), f"ALG-R7: {order}: {quote}: {decision}"
                if isinstance(decision, Refuse):
                    assert decision.code == "EXEC_NO_QUOTE", f"ALG-R7: {order}: {decision}"
            elif not isinstance(decision, Wait) and Fraction(quote[0]) >= Fraction(order["tick"]):
                assert not isinstance(decision, Refuse), f"ALG-R7: {order}: {quote}: {decision}"
    assert min(seen.values()) > 0


def test_alg_r8_a_quantity_off_the_step_is_refused() -> None:
    order = harness.simple(qty="10", slices=3)
    ALGO.validate(parent_of(order, "best-bid-ask"), constraints_of(order))
    with pytest.raises(ExecutionParam):
        run_of(ALGO, order | {"qty": "10.5"})
    for rng, drawn in harness.cases("ALG-R8", ALGO.name):
        order = usable(drawn)
        off = Decimal(order["step"]) * rng.choice((1, 5, 9, rng.randint(1, 99_999))) / 100_000
        ALGO.validate(parent_of(order, "best-bid-ask"), constraints_of(order))
        bad = order | {"qty": str(Decimal(order["qty"]) + off)}
        with pytest.raises(ExecutionParam) as refusal:
            ALGO.validate(parent_of(bad, "best-bid-ask"), constraints_of(bad))
        assert refusal.value.details["field"] == "qty", f"ALG-R8: {bad}: {refusal.value}"
