"""The rules of a step of ``twap`` by an execution profile, ALG-R15 to ALG-R19 (docs/ALGORITHM.md),
each over drawn runs: 1,000, or as many as ``LOGIC_CASES`` says; ``LOGIC_SEED`` draws others.

A run is made up: the profile, the order, the quote, what the venue does with an order (it fills,
it fills a part, it loses the answer) and a step of the venue that grows. Every step is taken
through the core's own check, as a run takes it. In a smooth run every order fills at once, no
rule holds an order back and the step does not grow: there each part of the order goes out at the
slice in which it is due.
"""

from __future__ import annotations

import os
import random
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from itertools import islice
from typing import Any

import pytest
from test_profile import SESSIONS, clock, profile
from vector_trading.connectors.models import Constraints, Quote, Side
from vector_trading.services.execution import Finish, Place, StepView, TakeBack, Wait, follow
from vector_trading.services.execution.profiles.model import ExecutionProfile
from vector_trading.services.execution.rules import Fill, Work, WorkOrder
from vector_trading.services.execution.step_check import RefusedStep, ask
from vector_trading.services.execution.trading_clock import Schedule, schedule

from vth.community_equitysi.twap import TwapAlgo

ALGO = TwapAlgo()
SYMBOL = "BTCUSDT"
Look = tuple[StepView, Any]


# ---------------------------------------------------------------------- drawing a run


@dataclass(frozen=True)
class Case:
    """One run: its profile and time, the order, the venue, and the look at which its step grows."""

    profile: ExecutionProfile
    plan: Schedule
    side: Side
    qty: Decimal
    limit: Decimal | None
    rules: Constraints
    price: Decimal
    grows: int | None
    factor: int
    smooth: bool

    def constraints(self, look: int) -> Constraints:
        if self.grows is None or look < self.grows:
            return self.rules
        return replace(self.rules, step_size=self.rules.step_size * self.factor)

    def about(self) -> str:
        timing, size = self.profile.timing, self.profile.size
        return (
            f"{self.side.value} {self.qty} at step {self.rules.step_size}, "
            f"{self.plan.slices} slices every {timing.pace}, largest {size.share_of_order}, "
            f"price {self.profile.price}"
        )


def drawn(rng: random.Random, *, smooth: bool) -> Case:
    """A run of 1 to 8 slices, most often over the break of the day."""
    while True:
        pace, slots = rng.choice((7, 60, 300)), rng.randint(1, 8)
        window, last = pace * slots, rng.random() < 0.7
        passive, always = rng.random() < 0.7, not smooth and rng.random() < 0.25
        shares = [one for one in ("0.1", "0.35", "0.5", "1") if Decimal(one) * slots >= 1]
        example = profile(
            hours="always" if always else SESSIONS,
            window=f"{window}s",
            pace=f"{pace}s",
            after=f"{window + (pace if last else 0) + rng.choice((0, 60, 600))}s",
            before_close="none" if always or smooth else rng.choice(("none", "5m", "95m")),
            at_end="last-order" if last else "cancel",
            last_before=f"{pace}s" if last else "none",
            first="passive" if passive else "cross",
            rest_for=f"{pace // rng.choice((1, 2))}s" if passive else "none",
            behind=rng.choice(("none", "1", "2")),
            share="1" if smooth else rng.choice(shares),
        )
        if smooth:
            decided = clock("09:00:00") + timedelta(seconds=rng.randint(0, 9_000))
        elif rng.random() < 0.7:
            decided = clock("11:30:00") - timedelta(seconds=rng.randint(0, 900))
        else:
            decided = clock("13:00:00") + timedelta(seconds=rng.randint(-3_600, 5_400))
        plan = schedule(example.timing, decided)
        if plan is not None:
            break
    step = Decimal(rng.choice(("1", "0.001", "100")))
    tick, price = Decimal("0.1"), Decimal(1500)
    least = step if smooth else step * rng.choice((1, 1, 1, 2, 3))
    value = Decimal(0) if smooth or rng.random() < 0.8 else step * price * 2
    rules = Constraints(SYMBOL, tick, step, least, Decimal(10**9), value)
    limit = None if smooth else rng.choice((None, None, price, price + tick, price - tick))
    grows = None if smooth or rng.random() < 0.6 else rng.randint(1, 12)
    return Case(
        profile=example,
        plan=plan,
        side=rng.choice((Side.BUY, Side.SELL)),
        qty=step * rng.randint(1, rng.choice((5, 40, 1_000))),
        limit=limit,
        rules=rules,
        price=price,
        grows=grows,
        factor=rng.choice((2, 3, 7, 10)),
        smooth=smooth,
    )


def draws(rule: str) -> Iterator[random.Random]:
    """The random numbers of one property test: one stream, as many runs as ``LOGIC_CASES`` says."""
    rng = random.Random(f"{rule} {os.environ.get('LOGIC_SEED', '')}")
    for _ in range(int(os.environ.get("LOGIC_CASES", "1000"))):
        yield rng


# ---------------------------------------------------------------------- the venue and the walk


def quote_of(rng: random.Random, case: Case, at: datetime) -> Quote:
    age = 0 if case.smooth else rng.choice((0, 0, 0, 1, 4))
    move = 0 if case.smooth else case.rules.tick_size * rng.choice((0, 0, 1, -1))
    bid = case.price + move
    ask_price = bid + case.rules.tick_size
    when = at - timedelta(seconds=age)
    return Quote(SYMBOL, bid, ask_price, Decimal(5), Decimal(5), when)


def filled(
    rng: random.Random, case: Case, order: WorkOrder, at: datetime, *, whole: bool
) -> WorkOrder:
    """``order`` with the rest, or some of its lots, filled now."""
    left, lot = order.qty - order.filled, case.rules.step_size
    part = left if whole else lot * rng.randint(0, int(left / lot))
    if part == 0:
        return order
    fills = (*order.fills, Fill(at, part))
    return replace(order, filled=order.filled + part, fills=fills)


def happens(rng: random.Random, case: Case, order: WorkOrder, at: datetime) -> WorkOrder:
    """What the venue does with an order between two looks."""
    if order.state == "open" and rng.random() < 0.25:
        order = filled(rng, case, order, at, whole=rng.random() < 0.5)
        return replace(order, state="settled") if order.filled == order.qty else order
    if order.state == "unknown" and rng.random() < 0.5:
        return replace(order, state="settled")
    return order


def sent(rng: random.Random, case: Case, step: Place, number: int, at: datetime) -> WorkOrder:
    name, price = f"run-{number}", step.price
    order = WorkOrder(name, at, step.qty, price, price, "open", cross=step.cross)
    if case.smooth:
        return replace(filled(rng, case, order, at, whole=True), state="settled")
    if not step.cross:
        return order
    order = filled(rng, case, order, at, whole=rng.random() < 0.7)
    return replace(order, state=rng.choice(("settled", "settled", "settled", "unknown", "open")))


def walk(rng: random.Random, case: Case, algo: Any) -> tuple[list[Look], RefusedStep | None]:
    """Every question of one run to ``algo``, with its answer; and the answer that the core refused,
    which ends the run."""
    looks: list[Look] = []

    class Recorded:
        name, version, contract_revision = "twap", "2.0.0", 2

        def next_step(self, view: StepView) -> Any:
            answer = algo.next_step(view)
            looks.append((view, answer))
            return answer

    orders: list[WorkOrder] = []
    at = case.plan.start
    for look in range(200):
        if not case.smooth:
            orders = [happens(rng, case, order, at) for order in orders]
        work = Work(
            at,
            case.side,
            case.qty,
            case.limit,
            case.constraints(look),
            quote_of(rng, case, at),
            tuple(orders),
        )
        step = ask(Recorded(), case.profile, case.plan, work)  # type: ignore[arg-type]
        if isinstance(step, RefusedStep):
            return looks, step
        if isinstance(step, Finish):
            break
        if isinstance(step, Wait):
            early = not case.smooth and rng.random() < 0.3
            at = at + (step.until - at) / 2 if early else step.until
        elif isinstance(step, TakeBack):
            orders = [
                replace(order, state="settled" if rng.random() < 0.8 else "unknown")
                if order.client_order_id == step.client_order_id
                else order
                for order in orders
            ]
        else:
            orders.append(sent(rng, case, step, len(orders), at))
        if not case.smooth:
            at += timedelta(seconds=rng.choice((0, 0, 1)))
    return looks, None


# ---------------------------------------------------------------------- the rules


def due_now(view: StepView) -> Fraction:
    """What an even pace has due: the order x slice / slices, down to the step, all at the last."""
    qty, step = Fraction(view.qty), Fraction(view.constraints.step_size)
    if view.slice >= view.slices:
        return qty
    return qty * view.slice // (view.slices * step) * step


def alg_r15(case: Case, view: StepView, answer: Any) -> str | None:
    """The step is the core's even pace, the same each time the view is given."""
    curve = follow(view, [1] * view.slices)
    again = TwapAlgo().next_step(view)
    if answer == follow(view) == curve == again == ALGO.next_step(view):
        return None
    return f"{answer} is not the even pace {curve}, or not the same twice ({again})"


def alg_r17(case: Case, view: StepView, answer: Any) -> str | None:
    """Made up for: at most what is missing of what is due and the largest slice, one at a time."""
    if not isinstance(answer, Place):
        return None
    step = Fraction(view.constraints.step_size)
    missing = due_now(view) - Fraction(view.filled)
    largest = Fraction(case.qty) * Fraction(case.profile.size.share_of_order) // step * step
    if view.orders or view.unknown:
        return f"{answer.qty} goes out while an order is open or its result not known"
    if Fraction(answer.qty) > min(missing, largest, Fraction(view.may_place)):
        return f"{answer.qty} is more than the {missing} missing or the largest slice {largest}"
    return None


def alg_r18(case: Case, view: StepView, answer: Any) -> str | None:
    """What is left: the run finishes only when nothing that the venue takes is left."""
    left = Fraction(view.qty) - Fraction(view.filled)
    least = None if view.smallest is None else Fraction(view.smallest)
    done = left <= 0 or (least is not None and left < least)
    if isinstance(answer, Finish):
        return None if done else f"it finishes with {left} left, the smallest order is {least}"
    if done and not view.orders and not view.unknown:
        return f"it does not finish with {left} left: {answer}"
    if isinstance(answer, Place) and (least is None or Fraction(answer.qty) < least):
        return f"{answer.qty} is below the smallest order {least}"
    return None


def alg_r19(case: Case, view: StepView, answer: Any) -> str | None:
    """The step of the venue: every order is a whole number of the step it has now."""
    step = view.constraints.step_size
    if isinstance(answer, Place) and Fraction(answer.qty) % Fraction(step):
        return f"{answer.qty} is no whole number of steps of {step}"
    return None


Check = Callable[[Case, StepView, Any], "str | None"]


def broken(rule: str, check: Check, algo: Any) -> Iterator[str]:
    """Each step of a drawn run in which ``algo`` breaks ``rule``."""
    for rng in draws(rule):
        case = drawn(rng, smooth=False)
        for view, answer in walk(rng, case, algo)[0]:
            found = check(case, view, answer)
            if found is not None:
                yield f"{rule}: {case.about()}, {view.elapsed} after the start: {found}"


def parts(case: Case) -> list[tuple[int, Fraction]]:
    """The part of the order that falls due in each slice: floor(Q k / n) - floor(Q (k - 1) / n)
    whole steps, computed apart from the core's clock; no part of 0."""
    n, step = case.plan.slices, Fraction(case.rules.step_size)
    lots = Fraction(case.qty) / step
    due = [lots * k // n for k in range(n + 1)]
    return [(k, (due[k] - due[k - 1]) * step) for k in range(1, n + 1) if due[k] > due[k - 1]]


def broken_r16(algo: Any) -> Iterator[str]:
    """Each smooth run in which ``algo`` does not send exactly each part at its slice."""
    for rng in draws("ALG-R16"):
        case = drawn(rng, smooth=True)
        looks, refused = walk(rng, case, algo)
        got = [(view.slice, Fraction(step.qty)) for view, step in looks if isinstance(step, Place)]
        if refused is not None or got != parts(case):
            said = "" if refused is None else f", refused: {refused.message}"
            yield f"ALG-R16: {case.about()}: {got} and not {parts(case)}{said}"


def test_alg_r15_every_step_is_the_even_pace_of_the_core_and_the_core_takes_it() -> None:
    found = []
    for rng in draws("ALG-R15"):
        case = drawn(rng, smooth=False)
        looks, refused = walk(rng, case, ALGO)
        found += filter(None, (alg_r15(case, view, answer) for view, answer in looks))
        if refused is not None:
            found.append(f"{case.about()}: vth refuses the step: {refused.message}")
    assert not found, f"{len(found)} steps\n" + "\n".join(found[:3])


def test_alg_r16_each_part_goes_out_at_the_slice_in_which_it_is_due() -> None:
    found = list(islice(broken_r16(ALGO), 3))
    assert not found, "\n".join(found)


@pytest.mark.parametrize("check", [alg_r17, alg_r18, alg_r19], ids=["r17", "r18", "r19"])
def test_alg_r17_to_r19_hold_over_drawn_runs(check: Check) -> None:
    rule = check.__name__.upper().replace("_", "-")
    found = list(islice(broken(rule, check, ALGO), 3))
    assert not found, "\n".join(found)


def test_the_drawn_runs_reach_what_the_rules_are_about() -> None:
    """Orders with fewer lots than slices, orders after the break, grown steps, orders that cross
    and rest, and runs that finish. Its own 300 runs, whatever ``LOGIC_CASES`` says."""
    rng, seen = random.Random("reach"), set[str]()
    smooth = [drawn(rng, smooth=True) for _ in range(300)]
    assert sum(case.qty < case.rules.step_size * case.plan.slices for case in smooth) > 30
    for _ in range(300):
        case = drawn(rng, smooth=False)
        looks = walk(rng, case, ALGO)[0]
        for view, answer in looks:
            if isinstance(answer, Place):
                seen.add("cross" if answer.cross else "rest")
                missing = due_now(view) - Fraction(view.filled)
                seen.add("behind" if missing > Fraction(view.may_place) else "on time")
                if view.constraints.step_size != case.rules.step_size:
                    seen.add("a grown step")
                if view.at - case.plan.start > view.elapsed:
                    seen.add("after the break")
            elif isinstance(answer, Finish):
                seen.add(answer.reason)
    assert seen >= {
        "cross",
        "rest",
        "behind",
        "on time",
        "a grown step",
        "after the break",
        "the order is filled",
        "the rest is below the smallest order",
    }


# ---------------------------------------------------------------------- each rule can fail


class Fault:
    """``twap`` with ``instead`` in the place of its answer."""

    def __init__(self, instead: Callable[[StepView, Any], Any]) -> None:
        self.instead = instead

    def next_step(self, view: StepView) -> Any:
        return self.instead(view, ALGO.next_step(view))


def missing_at_once(view: StepView, got: Any) -> Any:
    """All that is missing in one order, past the largest slice."""
    if not isinstance(got, Place):
        return got
    return replace(got, qty=view.due - view.filled)


def beside_an_open_order(view: StepView, got: Any) -> Any:
    if not view.orders or view.smallest is None or view.passive_price is None:
        return got
    return Place(view.smallest, view.passive_price, cross=False)


def crossing_always(view: StepView, got: Any) -> Any:
    if not isinstance(got, Place) or view.cross_price is None:
        return got
    return Place(got.qty, view.cross_price, cross=True)


def finishing_early(view: StepView, got: Any) -> Any:
    left = view.qty - view.filled
    if view.orders or view.unknown or left * 2 >= view.qty:
        return got
    return Finish("enough")


def a_crumb(view: StepView, got: Any) -> Any:
    """An order of one step while the venue's smallest order is larger."""
    step, least = view.constraints.step_size, view.smallest
    if not isinstance(got, Wait) or least is None or least <= step or view.orders or view.unknown:
        return got
    return got if view.passive_price is None else Place(step, view.passive_price, cross=False)


def on_a_finer_step(view: StepView, got: Any) -> Any:
    """Rounds to 0.001, whatever the step of the venue is."""
    return follow(replace(view, constraints=replace(view.constraints, step_size=Decimal("0.001"))))


def front_loaded(view: StepView, got: Any) -> Any:
    return follow(view, [2] + [1] * (view.slices - 1))


def back_loaded(view: StepView, got: Any) -> Any:
    return follow(view, [1] * (view.slices - 1) + [2])


@pytest.mark.parametrize(
    ("rule", "check", "fault"),
    [
        ("ALG-R15", alg_r15, crossing_always),
        ("ALG-R15", alg_r15, front_loaded),
        ("ALG-R17", alg_r17, missing_at_once),
        ("ALG-R17", alg_r17, beside_an_open_order),
        ("ALG-R18", alg_r18, finishing_early),
        ("ALG-R18", alg_r18, a_crumb),
        ("ALG-R19", alg_r19, on_a_finer_step),
    ],
    ids=lambda value: getattr(value, "__name__", value),
)
def test_a_planted_fault_is_noticed(
    rule: str, check: Check, fault: Callable[[StepView, Any], Any]
) -> None:
    assert len(list(islice(broken(rule, check, Fault(fault)), 11))) > 10


@pytest.mark.parametrize("fault", [front_loaded, back_loaded], ids=lambda f: f.__name__)
def test_a_planted_fault_of_r16_is_noticed(fault: Callable[[StepView, Any], Any]) -> None:
    assert len(list(islice(broken_r16(Fault(fault)), 11))) > 10
