"""``twap`` by an execution profile (EquitySI/vth-community#114): the issue's example, step by
step, and what the run does with an order of few lots and with a venue step that grows.

Each step is the one vth takes: the core shows ``next_step`` its view and judges the answer by the
hard rules before a run would send it (``step_check.ask``). The venue and the prices are made up.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from string import Template
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from harness import plan_of, simple
from vector_trading.connectors.models import Constraints, Quote, Side
from vector_trading.services.execution import (
    ExecutionSliceTooSmall,
    Finish,
    Place,
    Step,
    TakeBack,
    Wait,
)
from vector_trading.services.execution.profiles.model import ExecutionProfile
from vector_trading.services.execution.profiles.read import read_profile
from vector_trading.services.execution.rules import Fill, Work, WorkOrder
from vector_trading.services.execution.step_check import RefusedStep, ask, view_of
from vector_trading.services.execution.trading_clock import Schedule, schedule

from vth.community_equitysi.twap import TwapAlgo

ALGO = TwapAlgo()
HANOI = ZoneInfo("Asia/Ho_Chi_Minh")
BID, ASK = Decimal("1500.0"), Decimal("1500.1")
#: A futures contract in lots of 1.
VN30F = Constraints("VN30F1M", Decimal("0.1"), Decimal(1), Decimal(1), Decimal(500), Decimal(0))
SESSIONS = (
    "{timezone: Asia/Ho_Chi_Minh, days: [mon, tue, wed, thu, fri], "
    'sessions: ["09:00-11:30", "13:00-14:30"]}'
)
#: The example: ten minutes of trading, a slice a minute, a break at 11:30.
FILE = Template("""\
schema: vt.exec.profile.v1
id: try
version: 1.0.0
title: Ten minutes over the break
summary: Even slices over ten minutes of trading, passive first, the rest before the close.
algorithm: {name: twap, version: "2", options: {}}
timing:
  hours: $hours
  window: $window
  pace: $pace
  latest_end: {after: $after, before_close: $before_close}
  pauses: none
  at_end: $at_end
  last_order_before: $last_before
price: {first: $first, rest_for: $rest_for, cross_when_behind: $behind}
size: {largest_slice: {share_of_order: $share, value: none}, volume_share: none}
data: {max_quote_age: 3s}
""")
EXAMPLE: dict[str, str] = {
    "hours": SESSIONS,
    "window": "10m",
    "pace": "1m",
    "after": "14m",
    "before_close": "5m",
    "at_end": "last-order",
    "last_before": "1m",
    "first": "passive",
    "rest_for": "20s",
    "behind": "1",
    "share": "0.2",
}


def profile(**changes: str) -> ExecutionProfile:
    return read_profile(FILE.substitute(EXAMPLE | changes))


def clock(text: str) -> datetime:
    """A time of Monday 2026-01-05 as the exchange's clock shows it."""
    return datetime.combine(date(2026, 1, 5), time.fromisoformat(text), HANOI).astimezone(UTC)


#: The decision of the example: four minutes of trading before the break.
DECIDED = clock("11:26:00")


def trading(text: str) -> datetime:
    """The moment at ``m:ss`` of trading time after the decision of the example."""
    minutes, seconds = map(int, text.split(":"))
    passed = timedelta(minutes=minutes, seconds=seconds)
    before_break = timedelta(minutes=4)
    if passed < before_break:
        return DECIDED + passed
    return clock("13:00:00") + (passed - before_break)


def quote(at: datetime) -> Quote:
    return Quote("VN30F1M", BID, ASK, Decimal(5), Decimal(5), at)


def sent(
    at: str, qty: int = 1, *, filled: int = 0, state: str = "settled", cross: bool = False
) -> WorkOrder:
    """An order that was sent at ``m:ss`` of trading time."""
    when = trading(at)
    price = ASK if cross else BID
    fills = (Fill(when, Decimal(filled)),) if filled else ()
    name = f"run-{at}"
    return WorkOrder(name, when, Decimal(qty), price, price, state, Decimal(filled), fills, cross)


# ------------------------------------------------------------------ the table of the issue

#: Trading time, due, filled before, the orders of the run by then, the step.
TABLE: list[tuple[str, int, int, tuple[WorkOrder, ...], Step]] = [
    # 1 is due and nothing is filled: 1, passive.
    ("0:00", 1, 0, (), Place(Decimal(1), BID, cross=False)),
    # The first one is not filled: 2 are due and it is one slice behind, so 2, crossing.
    ("1:00", 2, 0, (sent("0:00"),), Place(Decimal(2), ASK, cross=True)),
    # The break is about to start: the resting order is taken back, though it rested only 14 s.
    (
        "3:59",
        4,
        3,
        (
            sent("1:00", 2, filled=2, cross=True),
            sent("2:00", filled=1),
            sent("3:45", state="open"),
        ),
        TakeBack("run-3:45"),
    ),
    # The market opens again: 5 are due, not the 10 of the clock: the largest slice, 2, crossing.
    (
        "4:00",
        5,
        3,
        (sent("1:00", 2, filled=2, cross=True), sent("2:00", filled=1), sent("3:45")),
        Place(Decimal(2), ASK, cross=True),
    ),
    # 10 are due and 9 filled: 1, passive.
    (
        "9:00",
        10,
        9,
        (
            sent("1:00", 2, filled=2, cross=True),
            sent("2:00", filled=1),
            sent("4:00", 2, filled=2, cross=True),
            sent("5:00", filled=1),
            sent("6:00", filled=1),
            sent("7:00", filled=1),
            sent("8:00", filled=1),
        ),
        Place(Decimal(1), BID, cross=False),
    ),
]


@pytest.mark.parametrize(("at", "due", "filled", "orders", "step"), TABLE)
def test_issue_114_the_table_step_by_step(
    at: str, due: int, filled: int, orders: tuple[WorkOrder, ...], step: Step
) -> None:
    example = profile()
    plan = schedule(example.timing, DECIDED)
    assert plan is not None
    work = Work(trading(at), Side.BUY, Decimal(10), None, VN30F, quote(trading(at)), orders)
    view = view_of(example, plan, work)
    assert (view.slices, view.due, view.filled) == (10, Decimal(due), Decimal(filled))
    assert ALGO.next_step(view) == step
    assert ask(ALGO, example, plan, work) == step


Fills = Callable[[WorkOrder], bool]
Rules = Callable[[datetime], Constraints]


def run_of(
    example: ExecutionProfile,
    *,
    qty: int,
    fills: Fills,
    rules: Rules = lambda at: VN30F,
) -> tuple[list[str], Decimal]:
    """A run of the example from its decision, looked at as a run looks: at the time a step waits
    for, and again right after an order was sent or taken back. An order that ``fills`` says yes to
    fills at once, any other one rests until it is taken back. Each step that is no wait, as
    ``m:ss of trading time, filled before, the step``; and what was filled at the end."""
    plan = schedule(example.timing, DECIDED)
    assert plan is not None
    orders: list[WorkOrder] = []
    at, log = plan.start, []
    for _ in range(1_000):
        work = Work(at, Side.BUY, Decimal(qty), None, rules(at), quote(at), tuple(orders))
        step = ask(ALGO, example, plan, work)
        assert not isinstance(step, RefusedStep), f"vth refuses it at {at}: {step.message}"
        if isinstance(step, Wait):
            at = step.until
            continue
        filled = sum((order.filled for order in orders), Decimal(0))
        log.append(f"{told(plan, at)} {filled} {words(step)}")
        if isinstance(step, Finish):
            return log, filled
        if isinstance(step, TakeBack):
            orders = [
                replace(order, state="settled")
                if order.client_order_id == step.client_order_id
                else order
                for order in orders
            ]
            continue
        assert isinstance(step, Place)
        order = WorkOrder(
            f"run-{len(orders)}", at, step.qty, step.price, step.price, "open", cross=step.cross
        )
        if fills(order):
            done = (Fill(at, step.qty),)
            order = replace(order, state="settled", filled=step.qty, fills=done)
        orders.append(order)
    raise AssertionError(f"the run does not end: {log[-5:]}")


def told(plan: Schedule, at: datetime) -> str:
    """The trading time from the start, as ``m:ss``."""
    minutes, seconds = divmod(int(plan.elapsed(at).total_seconds()), 60)
    return f"{minutes}:{seconds:02d}"


def words(step: Any) -> str:
    if isinstance(step, Place):
        return f"{'cross' if step.cross else 'rest'} {step.qty} at {step.price}"
    return "take back" if isinstance(step, TakeBack) else f"finish: {step.reason}"


def crossing_or_in_minute(*minutes: int) -> Fills:
    """A venue that fills a crossing order, and a resting one that was sent in one of these minutes
    of trading time."""

    def fills(order: WorkOrder) -> bool:
        return order.cross or order.sent_at in {trading(f"{minute}:00") for minute in minutes}

    return fills


def test_issue_114_the_whole_run_of_the_example() -> None:
    """The order of 10 fills in ten minutes over the break. The first order of 0:00 never fills,
    and neither does the one of 3:00: each is put again after 20 s."""
    log, filled = run_of(profile(), qty=10, fills=crossing_or_in_minute(2, 5, 6, 7, 8, 9))
    assert log == [
        "0:00 0 rest 1 at 1500.0",
        "0:20 0 take back",
        "0:20 0 rest 1 at 1500.0",
        "0:40 0 take back",
        "0:40 0 rest 1 at 1500.0",
        "1:00 0 take back",
        "1:00 0 cross 2 at 1500.1",
        "2:00 2 rest 1 at 1500.0",
        "3:00 3 rest 1 at 1500.0",
        "3:20 3 take back",
        "3:20 3 rest 1 at 1500.0",
        "3:40 3 take back",
        "3:40 3 rest 1 at 1500.0",
        "3:59 3 take back",
        "4:00 3 cross 2 at 1500.1",
        "5:00 5 rest 1 at 1500.0",
        "6:00 6 rest 1 at 1500.0",
        "7:00 7 rest 1 at 1500.0",
        "8:00 8 rest 1 at 1500.0",
        "9:00 9 rest 1 at 1500.0",
        "9:00 10 finish: the order is filled",
    ]
    assert filled == 10


# ------------------------------------------------------- fewer lots than slices, a larger step


def test_an_order_of_3_lots_in_10_slices_goes_out_whole_one_lot_when_each_is_due() -> None:
    """Due is floor(3 k / 10): 0 up to slice 3, 1 from slice 4, 2 from slice 7, 3 at slice 10. The
    largest slice is 1, half of the order rounded down."""
    log, filled = run_of(profile(share="0.5"), qty=3, fills=lambda order: True)
    assert log == [
        "3:00 0 rest 1 at 1500.0",
        "6:00 1 rest 1 at 1500.0",
        "9:00 2 rest 1 at 1500.0",
        "9:00 3 finish: the order is filled",
    ]
    assert filled == 3


def test_without_a_profile_an_order_of_3_lots_in_10_slices_is_still_refused() -> None:
    with pytest.raises(ExecutionSliceTooSmall):
        plan_of(ALGO, simple(qty="3", slices=10))


def test_a_step_that_grows_during_the_run_keeps_every_later_order_on_the_new_step() -> None:
    """Order 100, and the venue's step is 7 from 2:00 on. What is due is rounded down to it, and
    the 3 that the new step cannot order are left."""

    def rules(at: datetime) -> Constraints:
        return replace(VN30F, step_size=Decimal(7)) if at >= trading("2:00") else VN30F

    log, filled = run_of(profile(), qty=100, fills=lambda order: True, rules=rules)
    assert log == [
        "0:00 0 rest 10 at 1500.0",
        "1:00 10 rest 10 at 1500.0",
        "2:00 20 rest 7 at 1500.0",
        "3:00 27 cross 7 at 1500.1",
        "4:00 34 cross 14 at 1500.1",
        "5:00 48 cross 7 at 1500.1",
        "6:00 55 cross 14 at 1500.1",
        "7:00 69 cross 7 at 1500.1",
        "8:00 76 cross 7 at 1500.1",
        "9:00 83 cross 14 at 1500.1",
        "9:00 97 finish: the rest is below the smallest order",
    ]
    assert filled == 97


def test_the_readme_shows_the_profile_of_this_example() -> None:
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    shown = readme.split("```yaml\n", 1)[1].split("```", 1)[0]
    assert read_profile(shown) == profile()
