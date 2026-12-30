"""The rules of ``vwap``, each checked against the order itself and not against the core's code.

A property gives the list of its broken cases, so a test can ask it about a planted fault too."""

from __future__ import annotations

import functools
import random
import re
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any

import exact
import harness
import pytest
import released
from harness import DAY, STEPS, Order, constraints_of, parent_of, plan_of, run_of, snapshots_of
from vector_trading.connectors.models import OrderStatus
from vector_trading.services.execution import (
    Bar,
    ChildState,
    Constraints,
    Decision,
    ExecutionError,
    ExecutionNoProfile,
    ExecutionParam,
    ExecutionSliceTooSmall,
    ParentOrder,
    ParentState,
    Refuse,
    Send,
    Side,
    Slice,
    Window,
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


# ---------------------------------------------------------------------- ALG-R11

#: 23:00 to 01:00 in two slices, with the volumes 10 and 30 on each of the three days before.
MIDNIGHT = harness.simple(
    qty="8",
    slices=2,
    start="2026-01-05T23:00:00+00:00",
    span=7_200,
    interval=3_600,
    bars=[[at - DAY * day, v] for day in (3, 2, 1) for at, v in ((3_600, "10"), (7_200, "30"))],
    readings=[[0, "100", None], [3_600, "100", None], [7_199, "100", None]],
)


def windows() -> Iterator[Order]:
    """1,000 windows that start at any minute of a day and last up to 30 hours. The bars lie on and
    beside the edges of the sessions, between them, and on the day of the window itself; the plan is
    asked for at the end of the window, so that it sees them all."""
    rng = random.Random("ALG-R11")
    for _ in range(1_000):
        interval = rng.choice((600, 1_800, 3_600, 7_200, 10_800, 43_200))
        n = rng.randint(1, min(12, 108_000 // interval))
        n = DAY // interval if harness.often(rng, 10) else n
        span = interval * n + rng.choice((0, 0, 0, 1, interval // 2))
        volumes: dict[int, int] = {}
        for days in range(1, rng.choice((3, 3, 4, 5, 6, 2)) + 1):
            for index in range(n):
                end = interval * (index + 1) - DAY * days
                volumes[end - rng.choice((0, 0, 1, interval - 1))] = rng.randint(1, 9)
                volumes[end - rng.randrange(interval)] = rng.randint(1, 9)
            if harness.often(rng, 8):  # an empty bucket
                gone = interval * rng.randrange(n) - DAY * days
                volumes = {at: v for at, v in volumes.items() if not gone < at <= gone + interval}
            for edge in (-DAY * days, span - DAY * days, span - DAY * days + 1):
                if harness.often(rng, 40):
                    volumes[edge] = rng.randint(100, 900)
        if harness.often(rng, 60):  # the day of the window itself
            volumes |= dict.fromkeys((0, 1, interval // 2, interval, span), 5_000)
        minute = rng.choice((0, rng.randrange(1_440), rng.randrange(1_380, 1_440)))
        yield harness.simple(
            qty=str(n * rng.randint(20, 90)),
            slices=1,
            start=f"2026-01-05T{minute // 60:02}:{minute % 60:02}:00+00:00",
            span=span,
            interval=interval,
            options=rng.choice(({}, {}, {"lookback_days": 3}, {"lookback_days": 20})),
            bars=[[at, str(volumes[at])] for at in sorted(volumes)],
            readings=[[span + 1, "100", None]],
        )


def inside_a_day(order: Order) -> bool:
    start = datetime.fromisoformat(order["start"])
    return (start + timedelta(seconds=order["span"])).date() == start.date()


def broken_r11(algo: Any) -> list[str]:
    """Each window whose plan does not come from the sessions of ALG-R11."""
    found = []
    for order in windows():
        sessions, shares = exact.shares_of(order)
        got = plan(order, algo)
        told = f"ALG-R11: {order['start']}, {order['span']} s in {order['interval']} s"
        if sessions < 3 or shares is None:
            if got != "EXEC_NO_PROFILE":
                found.append(f"{told}: {sessions} sessions, {shares}, and yet {got}")
            continue
        expected = exact.quantities_of(order["qty"], order["step"], shares)
        if min(expected) <= 0:
            right = got == "EXEC_SLICE_TOO_SMALL"
        elif not isinstance(got, str):
            near = [abs(Fraction(i.weight) - share) for i, share in zip(got, shares, strict=True)]
            right = [i.qty for i in got] == expected and max(near) <= WEIGHT * len(got)
        else:
            right = False
        if not right:
            found.append(f"{told}: expected {expected}, got {got}")
    return found


def weights_of(module: Any, order: Order) -> Any:
    """``profile_weights`` of ``module``, or the text and the details of its refusal."""
    lookback = order["options"].get("lookback_days", 5)
    try:
        return module.profile_weights(
            parent_of(order, "vwap"), snapshots_of(order)[0].history, lookback
        )
    except ExecutionNoProfile as error:
        return str(error), error.details


def test_alg_r11_a_window_over_midnight() -> None:
    own_day = [[1_800, "5000"], [3_600, "5000"]]  # 23:30 and 00:00 of the window's own day
    for order in (MIDNIGHT, MIDNIGHT | {"bars": [*MIDNIGHT["bars"], *own_day]}):
        at_the_end = order | {"readings": order["readings"][-1:]}
        assert [str(i.weight) for i in plan(at_the_end)] == [f"0.{'25':0<18}", f"0.{'75':0<18}"]
        assert told(run_of(ALGO, order)) == ["2", "6", "plan-complete"]
    assert plan(MIDNIGHT, RELEASED) == "EXEC_NO_PROFILE"
    found = broken_r11(ALGO)
    assert not found, f"{len(found)} windows differ\n" + "\n".join(found[:3])
    late = [order for order in windows() if not inside_a_day(order)]
    assert len([order for order in late if not isinstance(plan(order), str)]) > 200
    same = [order for order in windows() if inside_a_day(order)]
    assert len(same) > 200
    for order in same:
        ours, theirs = weights_of(package, order), weights_of(released, order)
        assert ours == theirs, f"ALG-R11: {order}: 1.0.0 {theirs}, got {ours}"


def test_alg_r11_a_bar_inside_a_second_counts_as_in_1_0_0() -> None:
    """A window may start inside a second. Its sessions are cut to whole seconds as before."""
    start = datetime(2026, 1, 5, 9, 0, 0, 500_000, tzinfo=UTC)
    window = Window(start, start + timedelta(minutes=2), timedelta(minutes=1))
    parent = ParentOrder("a", "fake:main", "BTCUSDT", Side.BUY, Decimal(9), None, window, "vwap")
    history = tuple(
        (start - timedelta(days=day) + timedelta(seconds=at), Decimal(100), Decimal(volume))
        for day in (3, 2, 1)
        for at, volume in ((-0.5, 900), (0.5, 900), (59.5, 1), (60.5, 2), (119.5, 5), (121.5, 900))
    )
    ours = package.profile_weights(parent, history, 5)
    assert ours == released.profile_weights(parent, history, 5)
    assert ours == ((Decimal("0.375"), Decimal("0.625")), 3)


@pytest.mark.parametrize(("longer", "planned"), [(-1, True), (0, True), (1, False)])
def test_alg_r11_a_window_of_24_hours_is_the_longest(longer: int, planned: bool) -> None:
    bars = [[21_600 * i - DAY * day, "1"] for day in (4, 3, 2, 1) for i in range(1, 5)]
    order = harness.simple(qty="6", slices=1, span=DAY + longer, interval=21_600, bars=bars)
    n = 3 if longer < 0 else 4
    expected = {3: [2, 2, 2], 4: [1, 1, 1, 3]}[n]
    got = plan(order | {"options": {"lookback_days": 3}})
    # The bar at the start of the window is not before it, so session 1 of 24 hours has no last bar.
    if longer == 0:
        assert got == "EXEC_NO_PROFILE"
        bars.append([-1, "1"])
        got = plan(order | {"bars": sorted(bars), "options": {"lookback_days": 3}})
    assert got == "EXEC_NO_PROFILE" if not planned else [item.qty for item in got] == expected
    fallback = plan(order | {"options": {"fallback": "twap", "lookback_days": 3}})
    assert [item.qty for item in fallback] == expected


class Fed:
    """A planted fault of ALG-R11: the plugin reads other bars than it should."""

    def __init__(self, change: Callable[[Bar, datetime], Bar | None]) -> None:
        self.change = change

    def __getattr__(self, name: str) -> Any:
        return getattr(ALGO, name)

    def plan_with_history(
        self, parent: ParentOrder, rules: Constraints, history: tuple[Bar, ...]
    ) -> tuple[Slice, ...]:
        changed = [self.change(bar, parent.window.start) for bar in history]
        return ALGO.plan_with_history(parent, rules, tuple(bar for bar in changed if bar))


R11_FAULTS: dict[str, Any] = {
    "a session is a UTC day, not the shifted window": RELEASED,
    "a bar of the window's own day counts": Fed(
        lambda bar, start: bar if bar[0] < start else (bar[0] - timedelta(days=1), *bar[1:])
    ),
    "the bar at the start of a session counts": Fed(
        lambda bar, start: (
            (bar[0] + timedelta(seconds=1), *bar[1:]) if (start - bar[0]).seconds == 0 else bar
        )
    ),
    "the bar at the end of a session does not count": Fed(
        lambda bar, start: (bar[0] + timedelta(seconds=1), *bar[1:])
    ),
    "the last session is not read": Fed(
        lambda bar, start: bar if bar[0] < start - timedelta(days=1) else None
    ),
}


@pytest.mark.parametrize("name", R11_FAULTS)
def test_alg_r11_a_planted_fault_is_noticed(name: str) -> None:
    assert len(broken_r11(R11_FAULTS[name])) > 10


# ---------------------------------------------------------------------- ALG-R12


def broken_r12(algo: Any) -> list[str]:
    """Each ``lookback_days`` from 0 to 21, with and without the fallback, that breaks ALG-R12."""
    order = harness.simple(qty="12", slices=3, bars=profile(20, 25, 50, 25))
    found = []
    for lookback in range(22):
        for fallback in (False, True):
            options: Order = {"lookback_days": lookback} | (
                {"fallback": "twap"} if fallback else {}
            )
            if 3 <= lookback <= 20:
                expected: Any = [3, 6, 3]
            elif lookback in (1, 2) and fallback:
                expected = [4, 4, 4]
            else:
                expected = "EXEC_PARAM", "lookback_days", str(lookback)
            text = ""
            try:
                got: Any = [item.qty for item in plan_of(algo, order | {"options": options})]
            except ExecutionError as error:
                got = error.code, error.details.get("field"), error.details.get("value")
                text = str(error)
            right = got == expected
            if lookback in (1, 2) and not fallback:
                right = right and "3 to 20; 1 and 2 only with fallback=twap" in text
            if not right:
                found.append(f"ALG-R12: {options}: expected {expected}, got {got} {text}")
    return found


def test_alg_r12_the_lookback() -> None:
    assert broken_r12(ALGO) == []


def test_alg_r12_the_fallback_itself_is_checked_first() -> None:
    """A wrong fallback is told as the wrong fallback, as in 1.0.0."""
    order = harness.simple(qty="12", slices=3, options={"lookback_days": 2, "fallback": "market"})
    for algo in (ALGO, RELEASED):
        with pytest.raises(ExecutionParam) as refusal:
            plan_of(algo, order)
        assert refusal.value.details == {"field": "fallback", "value": "market"}


class Asked:
    """A planted fault of ALG-R12: the plugin is asked with other options."""

    def __init__(self, change: Callable[[Order], Order]) -> None:
        self.change = change

    def __getattr__(self, name: str) -> Any:
        return getattr(ALGO, name)

    def validate(self, parent: ParentOrder, rules: Constraints) -> None:
        ALGO.validate(self._changed(parent), rules)

    def plan_with_history(
        self, parent: ParentOrder, rules: Constraints, history: tuple[Bar, ...]
    ) -> tuple[Slice, ...]:
        return ALGO.plan_with_history(self._changed(parent), rules, history)

    def _changed(self, parent: ParentOrder) -> ParentOrder:
        return replace(parent, options=self.change(dict(parent.options)))


R12_FAULTS: dict[str, Any] = {
    "1 and 2 are accepted without the fallback": RELEASED,
    "1 and 2 are read as 3": Asked(
        lambda options: (
            options | {"lookback_days": options["lookback_days"] or 3}
            if options["lookback_days"] not in (1, 2)
            else options | {"lookback_days": 3}
        )
    ),
    "1 and 2 take the fallback that nobody asked for": Asked(
        lambda options: options | {"fallback": "twap"}
    ),
    "1 and 2 are refused with the fallback too": Asked(
        lambda options: (
            {"lookback_days": options["lookback_days"]}
            if options["lookback_days"] in (1, 2)
            else options
        )
    ),
}


@pytest.mark.parametrize("name", R12_FAULTS)
def test_alg_r12_a_planted_fault_is_noticed(name: str) -> None:
    assert len(broken_r12(R12_FAULTS[name])) >= 2


# ---------------------------------------------------------------------- ALG-R13

Valued = tuple[Order, ParentOrder, Constraints, tuple[Bar, ...]]


def valued() -> Iterator[Valued]:
    """1,000 orders with a smallest value around that of their smallest slice. Every bar has a close
    of its own, some bars are of the window itself, and one order in five has no bar before it."""
    rng = random.Random("ALG-R13")
    for _ in range(1_000):
        n, step = rng.randint(1, 6), Decimal(rng.choice(STEPS))
        volumes = [rng.randint(1, 9) for _ in range(n)]
        price = Decimal(rng.randint(20, 4_000)) / 20
        limit = rng.choice((None, price, price + rng.randint(1, 40), max(price / 2, Decimal(1))))
        order = harness.simple(qty=str(n * rng.randint(10, 60) * step), slices=n, step=str(step))
        order |= {"min_qty": "0", "limit": None if limit is None else str(limit // 1)}
        order["bars"] = [*profile(3, *volumes), [0, "1"], [30, "1"]]
        order["options"] = {"fallback": "twap"} if harness.often(rng, 50) else {}
        if harness.often(rng, 20):
            order |= {"bars": [[0, "1"], [30, "1"]], "options": {"fallback": "twap"}}
        parent = parent_of(order, "vwap")
        late = order | {"readings": [[60 * n, None, None]]}
        close = {at: price + rng.randint(-9, 9) * price / 20 for at, _ in order["bars"]}
        history = tuple(
            (bar[0], close[at], bar[2])
            for (at, _), bar in zip(order["bars"], snapshots_of(late)[0].history, strict=True)
        )
        shares = exact.profile_of(order)
        assert shares is not None
        smallest = min(exact.quantities_of(order["qty"], order["step"], shares))
        near = smallest * rng.choice([*close.values(), parent.limit_price or price])
        if harness.often(rng, 50):
            near = smallest * (lower(parent, history) or price)
        value = near + rng.choice((0, 0, 1, -1, rng.randint(-50, 50))) * step / 1_000
        order["min_notional"] = str(max(value, Decimal(0)))
        yield order, parent, constraints_of(order), history


def lower(parent: ParentOrder, history: tuple[Bar, ...]) -> Decimal | None:
    """The lower of the limit price and the last close before the window, or the one there is."""
    before = [bar for bar in history if bar[0] < parent.window.start]
    prices = [max(before, key=lambda bar: bar[0])[1]] if before else []
    return min([*prices, *([parent.limit_price] if parent.limit_price else [])], default=None)


def broken_r13(algo: Any) -> list[str]:
    """Each order that is planned with a slice below the smallest value, or refused without one."""
    found = []
    for order, parent, rules, history in valued():
        shares = exact.profile_of(order)
        assert shares is not None
        expected = exact.quantities_of(order["qty"], order["step"], shares)
        price, smallest = lower(parent, history), min(expected)
        small = price is not None and smallest * price < rules.min_notional
        want: Any = expected
        if small:
            want = "EXEC_SLICE_TOO_SMALL", str(smallest), str(rules.min_notional)
        try:
            algo.validate(parent, rules)
            got: Any = [item.qty for item in algo.plan_with_history(parent, rules, history)]
        except ExecutionError as error:
            got = error.code, error.details["qty"], error.details["min_notional"]
        if got != want:
            found.append(
                f"ALG-R13: {order['qty']} at {price}, smallest value {rules.min_notional}: "
                f"expected {want}, got {got}"
            )
    return found


#: 1 at 10 on step 0.1, and a smallest value of 5.
VALUE = harness.simple(qty="1", slices=2, step="0.1", min_qty="0.1", min_notional="5")
VALUE |= {"readings": [[0, "10", None], [60, "10", None]]}


def test_alg_r13_the_smallest_value() -> None:
    even = VALUE | {"bars": profile(3, 5, 5)}
    uneven = VALUE | {"bars": profile(3, 9, 1)}
    assert told(run_of(ALGO, even)) == ["0.5", "0.5"]
    assert told(run_of(RELEASED, uneven)) == ["0.9", "EXEC_SLICE_TOO_SMALL"]
    with pytest.raises(ExecutionSliceTooSmall) as refusal:
        run_of(ALGO, uneven)
    assert "plans a slice of 0.1 for BTCUSDT, below the venue minimums" in str(refusal.value)
    found = broken_r13(ALGO)
    assert not found, f"{len(found)} orders differ\n" + "\n".join(found[:3])
    prices = [lower(parent, history) for _, parent, _, history in valued()]
    assert 50 < prices.count(None) < 500


def test_alg_r13_the_refusal_names_the_largest_count_at_that_price() -> None:
    """0.2 is worth 2 at 10. A value of 5 needs a slice of 0.5, and 1 holds two of them."""
    order = VALUE | {"span": 240, "bars": profile(3, 1, 1, 1, 1)}
    with pytest.raises(ExecutionSliceTooSmall) as refusal:
        plan_of(ALGO, order)
    assert refusal.value.details == {
        "qty": "0.2",
        "n": 4,
        "max_n": 2,
        "min_qty": "0.1",
        "min_notional": "5",
    }


def test_a_slice_below_min_qty_is_refused_in_the_words_of_1_0_0() -> None:
    order = VALUE | {"bars": profile(3, 5, 5), "limit": "2", "tick": "1", "min_qty": "0.6"}
    told_by = []
    for algo in (ALGO, RELEASED):
        with pytest.raises(ExecutionSliceTooSmall) as refusal:
            plan_of(algo, order)
        told_by.append((str(refusal.value), refusal.value.details))
    assert told_by[0] == told_by[1]
    assert told_by[0][1]["max_n"] == 0  # 1 at the limit price of 2 is worth 2, below 5


def test_the_planner_without_history_has_no_profile() -> None:
    order, texts = harness.simple(qty="9", slices=3), []
    for algo in (ALGO, RELEASED):
        with pytest.raises(ExecutionNoProfile) as refusal:
            algo.plan(parent_of(order, "vwap"), constraints_of(order))
        texts.append(str(refusal.value))
    assert texts[0] == texts[1]


def test_alg_r13_the_check_at_the_send_stays() -> None:
    """A price can move: 0.5 is worth 5 when the plan is made and 4.5 at the second slice. And
    without any price before the window only this check can tell."""
    order = VALUE | {"bars": profile(3, 5, 5), "readings": [[0, "10", None], [60, "9", None]]}
    assert told(run_of(ALGO, order)) == ["0.5", "EXEC_SLICE_TOO_SMALL"]
    blind = order | {"bars": [], "options": {"fallback": "twap"}}
    assert told(run_of(ALGO, blind)) == ["0.5", "EXEC_SLICE_TOO_SMALL"]


def test_alg_r13_the_planner_without_history_takes_the_limit() -> None:
    order = VALUE | {"limit": "10", "tick": "1", "options": {"fallback": "twap"}}
    parent = parent_of(order, "vwap")
    assert len(ALGO.plan(parent, constraints_of(order))) == 2
    with pytest.raises(ExecutionSliceTooSmall):
        ALGO.plan(parent, constraints_of(order | {"min_notional": "5.01"}))
    no_limit = parent_of(order | {"limit": None}, "vwap")
    assert len(ALGO.plan(no_limit, constraints_of(order | {"min_notional": "5.01"}))) == 2


@pytest.mark.parametrize("close", ["0", "-3"])
def test_alg_r13_a_last_close_of_0_or_less_is_worth_nothing(close: str) -> None:
    order = VALUE | {"bars": profile(3, 5, 5)}
    parent = parent_of(order, "vwap")
    history = tuple((at, Decimal(close), vol) for at, _, vol in snapshots_of(order)[0].history)
    with pytest.raises(ExecutionSliceTooSmall) as refusal:
        ALGO.plan_with_history(parent, constraints_of(order), history)
    assert refusal.value.details["max_n"] == 0
    no_smallest_value = constraints_of(order | {"min_notional": "0"})
    assert len(ALGO.plan_with_history(parent, no_smallest_value, history)) == 2


def last_close(history: tuple[Bar, ...]) -> Decimal | None:
    return history[-1][1] if history else None


R13_FAULTS: dict[str, Callable[[ParentOrder, tuple[Bar, ...]], Decimal | None]] = {
    "the value is looked at only at the send": lambda parent, history: None,
    "the limit price is taken, not the lower one": lambda parent, history: (
        parent.limit_price or lower(parent, history)
    ),
    "the last close is taken, not the lower one": lambda parent, history: lower(
        replace(parent, limit_price=None), history
    ),
    "the higher price is taken": lambda parent, history: max(
        filter(None, (parent.limit_price, lower(replace(parent, limit_price=None), history))),
        default=None,
    ),
    "a close of the window itself is taken": lambda parent, history: min(
        filter(None, (parent.limit_price, last_close(history))), default=None
    ),
    "the first close is taken": lambda parent, history: lower(parent, history[:1]),
}


@pytest.mark.parametrize("name", R13_FAULTS)
def test_alg_r13_a_planted_fault_is_noticed(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(package, "_plan_price", R13_FAULTS[name])
    assert len(broken_r13(ALGO)) > 10


# ---------------------------------------------------------------------- the last slice

#: The text of the refusal: the quantity, the step, the smallest quantity and what helps.
TEXT = re.compile(
    r"algorithm 'vwap' cannot send a slice of (\S+) for BTCUSDT: step_size is (\S+) and min_qty is "
    r"(\S+); use a longer --interval or a larger order\."
)


def decided(algo: Any, order: Order, index: int, planned: list[Decimal]) -> Decision | str:
    """The decision about slice ``index`` when it is due, after the children ``planned``."""
    parent = parent_of(order, "vwap")
    children = tuple(
        ChildState(number, f"order-1-{number:04}", qty, None, OrderStatus.FILLED)
        for number, qty in enumerate(planned[:index])
    )
    sent = sum(planned[:index], Decimal(0))
    state = ParentState(parent, 1, children, sent, parent.qty - sent, index)
    snapshot = snapshots_of(order | {"readings": [[60 * index, "100", None]]})[0]
    try:
        return algo.decide(snapshot, state)
    except ValueError as error:
        return f"ValueError: {error}"


def broken_last(algo: Any) -> list[str]:
    """Each last slice that is decided wrongly: 1,000 random orders with a plan on step 1, and a
    step of now that is the same, or around the last share or the whole order."""
    found = []
    rng = random.Random("the last slice")
    for _ in range(1_000):
        n = rng.randint(1, 6)
        volumes = [rng.randint(1, 9) * rng.choice((1, 1, 10)) for _ in range(n)]
        qty = rng.randint(1, 20) * rng.choice((n, sum(volumes), 1))
        shares = [Fraction(volume, sum(volumes)) for volume in volumes]
        planned = exact.quantities_of(str(qty), "1", shares)
        if min(planned) <= 0:
            continue
        last = int(planned[-1])
        step = rng.choice((1, 1, 2, 3, last, last + 1, qty, qty + 1, rng.randint(1, qty)))
        order = harness.simple(qty=str(qty), slices=n, step=str(step), bars=profile(3, *volumes))
        got = decided(algo, order, n - 1, planned)
        now = exact.quantities_of(str(qty), str(step), shares)
        share = qty * shares[-1] // step * step
        if now[-1] == planned[-1] and last % step == 0:
            expected = f"{last} is sent"  # the plan's own slice, as 1.0.0 sent it
            right = isinstance(got, Send) and got.child.qty == last
        elif share == 0:
            expected = "refused"
            text = TEXT.fullmatch(got.message) if isinstance(got, Refuse) else None
            right = text is not None and [Fraction(t) for t in text.groups()] == [0, step, 1]
            right = right and got.code == "EXEC_SLICE_TOO_SMALL"
        else:
            # Another slice above 0: the runtime stops it with EXEC_PLUGIN, as core Spec 35 says.
            expected = f"{now[-1]}, not the planned {last}"
            right = isinstance(got, Send) and got.child.qty == now[-1]
        if not right:
            found.append(f"last slice: {qty} by {volumes}, step {step}: want {expected}, got {got}")
    return found


def run_changed(order: Order, at: int, algo: Any = ALGO, **change: str) -> list[Decision]:
    """The whole run when the market has ``change`` from reading ``at`` on. ``run_algo`` refuses a
    child that is not the planned one, as the runtime does."""
    snapshots = snapshots_of(order)
    late = [replace(item, constraints=constraints_of(order | change)) for item in snapshots[at:]]
    return run_algo(algo, parent_of(order, "vwap"), [*snapshots[:at], *late])


NINE = harness.simple(qty="9", slices=3, bars=profile(3, 5, 5, 5))


def test_a_larger_step_at_the_last_slice_stops_the_run() -> None:
    """The rest on the last slice would be the whole order, 9: refused, and the text says 0."""
    assert told(run_changed(NINE, 0)) == ["3", "3", "3"]
    decisions = run_changed(NINE, 2, step="5")
    assert told(decisions) == ["3", "3", "EXEC_SLICE_TOO_SMALL"]
    assert TEXT.fullmatch(decisions[-1].message).groups() == ("0", "5", "1")
    even = harness.simple(qty="12", slices=3, bars=profile(3, 5, 5, 5))
    with pytest.raises(AssertionError, match="qty 12 does not match slice 2"):
        run_changed(even, 2, algo=RELEASED, step="5")
    found = broken_last(ALGO)
    assert not found, f"{len(found)} orders differ\n" + "\n".join(found[:3])


def test_a_last_share_below_one_step_is_sent_with_the_rest() -> None:
    """The step did not change: 10 by the volumes 50, 50, 1 is 4, 4, 2, and the last share alone is
    0. 1.0.0 sent it and so does 1.0.1."""
    order = harness.simple(qty="10", slices=3, bars=profile(3, 50, 50, 1))
    assert told(run_of(ALGO, order)) == told(run_of(RELEASED, order)) == ["4", "4", "2"]


@pytest.mark.parametrize(
    ("step", "expected"),
    [
        ("1", ["3", "3", "3"]),
        ("3", ["3", "3", "3"]),
        ("3.001", ["3", "3", "EXEC_SLICE_TOO_SMALL"]),
        ("9", ["3", "3", "EXEC_SLICE_TOO_SMALL"]),
        ("10", ["3", "3", "EXEC_SLICE_TOO_SMALL"]),
    ],
)
def test_the_step_of_the_last_slice_at_its_limits(step: str, expected: list[str]) -> None:
    assert told(run_changed(NINE, 2, step=step)) == expected


def test_a_larger_step_before_the_last_slice_is_refused_in_the_words_of_1_0_0() -> None:
    for least in ("0", "1"):
        for index in (0, 1):
            order = NINE | {"step": "5", "min_qty": least}
            ours, theirs = (
                decided(algo, order, index, [Decimal(3)] * 3) for algo in (ALGO, RELEASED)
            )
            assert isinstance(ours, Refuse)
            assert ours == theirs


def test_the_whole_order_is_never_the_last_slice() -> None:
    """Not even when nobody says what was sent before: 12 lies on a step of 6, its slices do not."""
    order = harness.simple(qty="12", slices=3, step="6", bars=profile(3, 5, 5, 5))
    assert told([decided(ALGO, order, 2, [])]) == ["EXEC_SLICE_TOO_SMALL"]


@pytest.mark.parametrize("step", ["0", "-1"])
def test_a_step_of_0_or_less_is_an_error_as_in_1_0_0(step: str) -> None:
    """The core refuses such an instrument before the plugin sees it."""
    order = NINE | {"step": step}
    for algo in (ALGO, RELEASED):
        assert decided(algo, order, 0, []) == f"ValueError: step must be > 0, got {step}."


def test_a_step_that_grows_and_comes_back_stops_nothing() -> None:
    first, second, third = snapshots_of(NINE)
    larger = constraints_of(NINE | {"step": "5"})
    early = replace(first, at=third.at - timedelta(seconds=1), constraints=larger)
    decisions = run_algo(ALGO, parent_of(NINE, "vwap"), [first, second, early, third])
    assert [item.child.qty for item in decisions if isinstance(item, Send)] == [3, 3, 3]
    assert not any(isinstance(item, Refuse) for item in decisions)


def test_a_larger_min_qty_on_the_same_step_stops_the_run_as_in_1_0_0() -> None:
    """11 is 3, 3, 5. With a smallest quantity of 4 at the second slice the last one is not sent."""
    order = NINE | {"qty": "11"}
    for algo in (ALGO, RELEASED):
        assert told(run_changed(order, 0, algo)) == ["3", "3", "5"]
        assert told(run_changed(order, 1, algo, min_qty="3")) == ["3", "3", "5"]
        assert told(run_changed(order, 1, algo, min_qty="4")) == ["3", "EXEC_SLICE_TOO_SMALL"]
        assert told(run_changed(order, 2, algo, min_qty="4")) == ["3", "3", "5"]
        assert told(run_changed(order, 2, algo, min_qty="6")) == ["3", "3", "EXEC_SLICE_TOO_SMALL"]


LAST_FAULTS: dict[str, Callable[..., bool]] = {
    "the whole order is sent as the last slice": lambda state, quantities, step: False,
    "a last share below one step is always refused": lambda state, quantities, step: True,
    "only an order off the step is noticed": lambda state, quantities, step: (
        state.parent.qty % step != 0
    ),
    "the children that were sent are not compared": lambda state, quantities, step: (
        state.parent.qty % step != 0 or min(quantities[:-1], default=Decimal(1)) <= 0
    ),
}


@pytest.mark.parametrize("name", LAST_FAULTS)
def test_the_last_slice_a_planted_fault_is_noticed(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(package, "_step_changed", LAST_FAULTS[name])
    assert len(broken_last(ALGO)) > 10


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
        sessions, shares = exact.shares_of(order)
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
