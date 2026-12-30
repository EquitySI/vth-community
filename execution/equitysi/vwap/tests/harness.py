"""Random orders, what an algorithm makes of each, and the saved answers of the core (ALG-R1).

The entries ``twap`` and ``best-bid-ask`` have this file too. Here the bars close at the price of
the order's own market, because ``vwap`` 1.0.1 reads the last close. ``saved/orders.json`` holds
1,000 orders and what the core's own class made of them. It was written once, with the core commit
that it names:

    python tests/harness.py <algorithm> <core commit>

It is a record of the core's code, so it is never written again to make a failing test pass. Only
the answers that ``vwap`` 1.0.1 changes on purpose were made anew: ``test_equality.py`` counts them.
Every order is made up. Quantities and prices are decimal text; times are seconds after the
window's start.
"""

from __future__ import annotations

import json
import os
import random
import sys
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

from vector_trading.connectors.models import Quote
from vector_trading.services.execution import (
    BUILTIN_ALGOS,
    Bar,
    Constraints,
    Decision,
    ExecutionError,
    ParentOrder,
    Refuse,
    Send,
    Side,
    Slice,
    Snapshot,
    Wait,
    Window,
    content_hash,
    history_planner,
    run_algo,
)

Order = dict[str, Any]
SAVED = Path(__file__).parent / "saved" / "orders.json"
COUNT = 1_000
SYMBOL = "BTCUSDT"
DAY = 86_400
STEPS = ("1", "0.1", "0.001")
TICKS = ("0.01", "0.05", "0.1", "1")
#: The last start is so late that a long window ends after midnight UTC.
STARTS = ("2026-01-05T09:00:00+00:00", "2026-01-05T02:15:00+00:00", "2026-01-05T23:30:00+00:00")


def seed_of(algo: str) -> str:
    """The seed of the 1,000 orders of one algorithm."""
    return f"vth-community issue 52, {algo}"


# ---------------------------------------------------------------------- drawing an order


def often(rng: random.Random, percent: int) -> bool:
    return rng.randint(1, 100) <= percent


def _count(rng: random.Random) -> int:
    """1 to 60 slices, most often a few."""
    return rng.choice(
        (1, 2, 3, rng.randint(1, 6), rng.randint(1, 6), rng.randint(4, 20), rng.randint(4, 20))
        + ((60, rng.randint(21, 59)) if often(rng, 60) else ())
    )


def _bars(rng: random.Random, n: int, interval: int) -> list[list[Any]]:
    """The volume bars of 2, 3 or 5 earlier sessions, now and then with an empty bucket."""
    shape = [1] * n if often(rng, 20) else [rng.randint(1, 9) for _ in range(n)]
    sessions = rng.choice((2, 3, 3, 5, 5, 5, 5, rng.choice((0, 6))))
    hole = (rng.randint(1, sessions), rng.randrange(n)) if sessions and often(rng, 9) else None
    bars: dict[int, str] = {}
    day = 0
    for session in range(1, sessions + 1):
        day += rng.choice((1, 1, 1, 1, 3))
        for index in range(n):
            end = interval * (index + 1) - DAY * day
            if (session, index) == hole:
                if often(rng, 50):
                    bars[end] = "0"
                continue
            if interval > 2 and often(rng, 10):
                bars[end - 1] = "0.5"
            bars[end] = str(shape[index] * rng.choice((10, 10, 10, 7, 13)))
        if often(rng, 20):  # before the window of that day: no bucket has it
            bars[-DAY * day - rng.randint(0, 600)] = "900"
    if often(rng, 25):  # bars of the day itself, some while the run goes on: never in the profile
        bars |= dict.fromkeys((-interval, interval // 2, interval), "5000")
    return [[at, bars[at]] for at in sorted(bars)]


def shares_of(order: Order) -> tuple[int, list[Fraction] | None]:
    """How many earlier sessions the profile of ``vwap`` may use, and the exact share of the volume
    in each bucket; ``None`` when there is no session or a bucket is empty. Written from Spec 35
    section 8 and in fractions, apart from the code under test."""
    start, interval = datetime.fromisoformat(order["start"]), order["interval"]
    n = order["span"] // interval
    lookback = order["options"].get("lookback_days", 5)
    totals: dict[int, dict[int, Fraction]] = {}
    for at, volume in order["bars"]:
        end = start + timedelta(seconds=at)
        day = (start.date() - end.date()).days
        after = at + DAY * day  # seconds after the start of that day's window
        if day >= 1 and 0 < after <= n * interval:
            buckets = totals.setdefault(day, {})
            index = -(-after // interval) - 1
            buckets[index] = buckets.get(index, Fraction(0)) + Fraction(volume)
    used = [totals[day] for day in sorted(totals)[:lookback]]
    if not used or any(session.get(index, 0) <= 0 for session in used for index in range(n)):
        return len(used), None
    volumes = [sum(session[index] for session in used) for index in range(n)]
    return len(used), [Fraction(volume, sum(volumes)) for volume in volumes]


def smallest_of(order: Order, algo: str) -> Decimal:
    """The smallest slice of the order, from the exact shares."""
    n = order["span"] // order["interval"]
    shares = (shares_of(order)[1] if algo == "vwap" else None) or [Fraction(1, n)] * n
    lots = Fraction(order["qty"]) / Fraction(order["step"])
    parts = [int(lots * share) for share in shares[:-1]]
    return min([*parts, int(lots - sum(parts))]) * Decimal(order["step"])


def _quote(rng: random.Random, base: Decimal, tick: Decimal, bad: bool) -> list[str] | None:
    """A bid and an ask near ``base``, often exactly on it and often off the tick."""
    if bad:
        kind = rng.randint(1, 5)
        if kind == 1:
            return None
        if kind == 2:
            return [str(base + tick), str(base)]
        if kind == 3:
            return [str(base), str(base)]
        if kind == 4:
            return ["0", str(base)]
        return [str(tick / 5), str(tick / 2)]  # below one tick
    spread = tick * rng.choice((1, 1, 2, 5)) / rng.choice((1, 1, 5))
    where = rng.randint(1, 4)
    if where == 1:
        bid = base
    elif where == 2:
        bid = base - spread
    else:
        bid = base + tick * rng.randint(-3, 3) + tick * rng.choice((0, 2, 4, 7)) / 10
    if bid <= 0:
        bid = base
    return [str(bid), str(bid + spread)]


def _readings(
    rng: random.Random, algo: str, n: int, interval: int, span: int, base: Decimal, tick: Decimal
) -> list[list[Any]]:
    """What the run reads: ``[seconds, reference price, quote]``, one per slice, some before its
    due time, and one after the last slice."""
    times = [-rng.randint(1, 30)] if often(rng, 30) else []
    late = rng.choice((0, 0, 0, 1, interval // 2, interval - 1))
    for index in range(n):
        if index and interval > 1 and often(rng, 8):
            times.append(interval * index - 1)
        times.append(interval * index + late)
    if often(rng, 12):  # the run sleeps until the window is over
        times = [*times[: rng.randint(0, len(times) - 1)], span]
    elif often(rng, 70):
        times.append(times[-1])
    times.sort()
    prices = algo == "best-bid-ask" or often(rng, 15)
    bad = rng.randrange(len(times)) if often(rng, 22) else None
    lost = rng.randrange(len(times)) if often(rng, 4) else None
    return [
        [
            at,
            None if number == lost else str(base),
            _quote(rng, base, tick, number == bad) if prices else None,
        ]
        for number, at in enumerate(times)
    ]


def _options(rng: random.Random, algo: str) -> Order:
    options: Order = {}
    if algo == "best-bid-ask" and often(rng, 75):
        options["touch"] = "middle" if often(rng, 3) else rng.choice(("join", "take", "take"))
    if algo == "vwap":
        if often(rng, 40):
            options["lookback_days"] = rng.choice((3, 3, 4, 5, 6, 20))
        if often(rng, 5):
            options["lookback_days"] = rng.choice((0, 1, 2, 21, "3"))
        if often(rng, 35):
            options["fallback"] = "market" if often(rng, 3) else "twap"
    if often(rng, 1):
        options["speed"] = 1
    return options


def draw(rng: random.Random, algo: str) -> Order:
    """One order of ``algo`` and its market, most often one that the algorithm can plan."""
    step, tick = Decimal(rng.choice(STEPS)), Decimal(rng.choice(TICKS))
    n, interval = _count(rng), rng.choice((1, 7, 60, 300, 900))
    span = interval * n + (rng.choice((0, 0, 0, 1, interval - 1)) if interval > 1 else 0)
    if interval > 1 and often(rng, 1):
        span = interval - 1  # a window shorter than one interval
    base = tick * rng.randint(20, 2_000)
    lots = n * rng.randint(1, 60 if algo == "vwap" else 30)
    lots = max(1, lots + rng.choice((0, 0, 1, 1, -1, rng.randint(0, n))))
    order: Order = {
        "side": rng.choice(("BUY", "SELL")),
        "qty": str(step * lots),
        "limit": None if often(rng, 45) else str(base),
        "step": str(step),
        "tick": str(tick),
        "min_qty": "0",
        "min_notional": "0",
        "start": rng.choice((STARTS[0], STARTS[0], STARTS[1], STARTS[1], STARTS[2])),
        "span": span,
        "interval": interval,
        "options": _options(rng, algo),
        "bars": _bars(rng, n, interval) if algo == "vwap" else [],
        "readings": _readings(rng, algo, n, interval, span, base, tick),
    }
    least = step
    if span >= interval and not isinstance(order["options"].get("lookback_days"), str):
        least = smallest_of(order, algo)
    order["min_qty"] = str(rng.choice((step, step, step, least, least, Decimal(0))))
    if often(rng, 5):  # just missed
        order["min_qty"] = str(least + rng.choice((step, step / 10)))
    order["min_notional"] = str(rng.choice((Decimal(0), Decimal(0), step * base, least * base)))
    if often(rng, 5):
        order["min_notional"] = str(least * base + step * tick / 10)
    if often(rng, 5):
        order["qty"] = str(step * lots + step / rng.choice((2, 10)))
    if order["limit"] is not None and often(rng, 3):
        order["limit"] = str(base + tick / 2)
    if often(rng, 1):
        order["interval"] = None
    return order


def simple(*, qty: str, slices: int, **changes: Any) -> Order:
    """A plain BUY of ``slices`` slices on step 1 and tick 0.05, one reading for each."""
    order: Order = {
        "side": "BUY",
        "qty": qty,
        "limit": None,
        "step": "1",
        "tick": "0.05",
        "min_qty": "1",
        "min_notional": "0",
        "start": STARTS[0],
        "span": 60 * slices,
        "interval": 60,
        "options": {},
        "bars": [],
        "readings": [[60 * index, "100", ["100.00", "100.05"]] for index in range(slices)],
    }
    return order | changes


def cases(rule: str, algo: str) -> Iterator[tuple[random.Random, Order]]:
    """The random orders of one property test: 1,000, or as many as ``LOGIC_CASES`` says."""
    rng = random.Random(f"{rule} {os.environ.get('LOGIC_SEED', '')}")
    for _ in range(int(os.environ.get("LOGIC_CASES", "1000"))):
        yield rng, draw(rng, algo)


# ---------------------------------------------------------------------- what the orders cover

_ALL = (
    *("BUY", "SELL", "a limit", "no limit", *(f"step {step}" for step in STEPS)),
    *("on the step", "one step beside", "off the step"),
    *("min_qty met", "min_qty missed", "min_notional met", "min_notional missed"),
)
#: What the issue wants among the orders of each algorithm (its Behaviour 5).
TRAITS = {
    "twap": _ALL,
    "vwap": (*_ALL, "2 sessions", "3 sessions", "5 sessions", "an empty bucket"),
    "best-bid-ask": (*_ALL, "a missing quote", "an inverted quote", "a quote on the limit"),
}


def traits(order: Order, algo: str) -> Iterator[str]:
    """Which of ``TRAITS`` an order has, read from the order itself."""
    qty, step, limit = Decimal(order["qty"]), Decimal(order["step"]), order["limit"]
    yield order["side"]
    yield "no limit" if limit is None else "a limit"
    yield f"step {step}"
    for _, _, quote in order["readings"]:
        if quote is None:
            yield "a missing quote"
        elif Decimal(quote[0]) > Decimal(quote[1]):
            yield "an inverted quote"
        elif limit is not None and Decimal(limit) in map(Decimal, quote):
            yield "a quote on the limit"
    if qty % step:
        yield "off the step"
        return
    n = 0 if order["interval"] is None else order["span"] // order["interval"]
    if n == 0 or isinstance(order["options"].get("lookback_days"), str):
        return
    if n > 1:
        beside = min(qty % (n * step), n * step - qty % (n * step))
        yield {0: "on the step", step: "one step beside"}.get(beside, "between")
    if algo == "vwap":
        sessions, shares = shares_of(order)
        yield f"{sessions} sessions"
        if sessions and shares is None:
            yield "an empty bucket"
    least = smallest_of(order, algo)
    over = Decimal(order["min_qty"]) - least
    if least and over <= step:
        yield "min_qty met" if over == 0 else "min_qty missed" if over > 0 else "min_qty below"
    value = Decimal(order["min_notional"]) - least * Decimal(order["readings"][0][1] or 0)
    if least and value <= step * Decimal(order["tick"]):
        yield "min_notional met" if value == 0 else "min_notional missed" if value > 0 else "below"


# ---------------------------------------------------------------------- the models of an order


def number(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


def constraints_of(order: Order) -> Constraints:
    return Constraints(
        symbol=SYMBOL,
        tick_size=Decimal(order["tick"]),
        step_size=Decimal(order["step"]),
        min_qty=Decimal(order["min_qty"]),
        max_qty=Decimal("1000000000"),
        min_notional=Decimal(order["min_notional"]),
    )


def parent_of(order: Order, algo: str) -> ParentOrder:
    start = datetime.fromisoformat(order["start"])
    interval = order["interval"]
    return ParentOrder(
        parent_id="order-1",
        account="fake:main",
        symbol=SYMBOL,
        side=Side(order["side"]),
        qty=Decimal(order["qty"]),
        limit_price=number(order["limit"]),
        window=Window(
            start,
            start + timedelta(seconds=order["span"]),
            None if interval is None else timedelta(seconds=interval),
        ),
        algo=algo,
        options=order["options"],
    )


def snapshots_of(order: Order) -> list[Snapshot]:
    """The readings of the order; each one sees the bars that ended before it."""
    start, rules = datetime.fromisoformat(order["start"]), constraints_of(order)
    close = next((Decimal(price) for _, price, _ in order["readings"] if price), Decimal(100))
    bars: list[Bar] = [
        (start + timedelta(seconds=at), close, Decimal(volume)) for at, volume in order["bars"]
    ]
    snapshots = []
    for seconds, reference, quote in order["readings"]:
        at = start + timedelta(seconds=seconds)
        touch = None
        if quote is not None:
            touch = Quote(SYMBOL, Decimal(quote[0]), Decimal(quote[1]), Decimal(1), Decimal(1), at)
        history = tuple(bar for bar in bars if bar[0] < at)
        snapshots.append(Snapshot(at, rules, touch, history, number(reference)))
    return snapshots


# ---------------------------------------------------------------------- the answer to an order


def plan_of(algo: Any, order: Order) -> tuple[Slice, ...]:
    """The plan as the runtime asks for it: ``validate``, then the planner that reads history when
    there is one. A refusal is raised."""
    parent, rules = parent_of(order, algo.name), constraints_of(order)
    algo.validate(parent, rules)
    planner = history_planner(algo)
    if planner is None:
        return algo.plan(parent, rules)
    return planner(parent, rules, snapshots_of(order)[0].history)


def run_of(algo: Any, order: Order) -> list[Decision]:
    """Every decision of the whole run. A refusal of the plan is raised."""
    return run_algo(algo, parent_of(order, algo.name), snapshots_of(order))


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _written(decision: Decision, start: datetime) -> list[Any]:
    if isinstance(decision, Send):
        child = decision.child
        kind = [child.order_type.value, child.tif.value]
        return ["send", child.index, str(child.qty), _text(child.price), *kind]
    if isinstance(decision, Wait):
        return ["wait", (decision.until - start).total_seconds()]
    if isinstance(decision, Refuse):
        return ["refuse", decision.code]
    return ["finish", decision.reason]


def answer(algo: Any, order: Order) -> tuple[Order, list[Any]]:
    """What ``algo`` makes of the order, and the texts and details of its refusals. The answer is
    the plan (index, due time, quantity, price rule, price and weight of each slice), its content
    hash and every decision of the run; or the code of the refusal."""
    start = datetime.fromisoformat(order["start"])
    try:
        slices = plan_of(algo, order)
        decisions = run_of(algo, order)
    except ExecutionError as error:
        return {"refused": error.code}, [type(error).__name__, str(error), error.details]
    plan = [
        [
            item.index,
            (item.due_at - start).total_seconds(),
            str(item.qty),
            item.price_rule.value,
            _text(item.price),
            _text(item.weight),
        ]
        for item in slices
    ]
    found = {
        "plan": plan,
        "hash": content_hash(parent_of(order, algo.name), slices),
        "run": [_written(decision, start) for decision in decisions],
    }
    return found, [item.message for item in decisions if isinstance(item, Refuse)]


def refused(found: Order) -> str | None:
    """The code of the refusal, of the plan or of a later decision; ``None`` when there is none."""
    if "refused" in found:
        return str(found["refused"])
    last = found["run"][-1]
    return str(last[1]) if last[0] == "refuse" else None


class RestFirst:
    """A planted fault: ``algo`` with the rest on the first slice instead of the last."""

    def __init__(self, algo: Any) -> None:
        self._algo, self._plan = algo, ()
        planner = history_planner(algo)
        self.plan_with_history = None if planner is None else self._turned(planner)
        self.plan = self._turned(algo.plan)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._algo, name)

    def _turned(self, planner: Any) -> Any:
        def plan(*args: Any) -> tuple[Slice, ...]:
            slices = planner(*args)
            quantities = [slices[-1].qty, *(item.qty for item in slices[1:-1]), slices[0].qty]
            self._plan = tuple(
                replace(item, qty=qty) for item, qty in zip(slices, quantities, strict=False)
            )
            return self._plan

        return plan

    def decide(self, snapshot: Snapshot, state: Any) -> Decision:
        decision = self._algo.decide(snapshot, state)
        if not isinstance(decision, Send):
            return decision
        qty = self._plan[decision.child.index].qty
        return Send(replace(decision.child, qty=qty))


# ---------------------------------------------------------------------- the saved file


def read() -> Order:
    """``algorithm``, ``core``, ``seed`` and ``orders``, each an ``[order, answer]``."""
    return json.loads(SAVED.read_text(encoding="utf-8"))


def _lines(text: str) -> Iterator[str]:
    """``text`` in lines of about 1,500 characters, broken after a comma."""
    *parts, last = text.split(",")
    line = ""
    for part in parts:
        line += part + ","
        if len(line) > 1_500:
            yield line
            line = ""
    yield line + last


def main(algo: str, core: str) -> None:
    rng = random.Random(seed_of(algo))
    rows = []
    for _ in range(COUNT):
        order = draw(rng, algo)
        rows.append([order, answer(BUILTIN_ALGOS[algo], order)[0]])
    head = json.dumps({"algorithm": algo, "core": core, "seed": seed_of(algo)})[:-1]
    body = ",\n".join("\n".join(_lines(json.dumps(row, separators=(",", ":")))) for row in rows)
    SAVED.parent.mkdir(exist_ok=True)
    SAVED.write_text(f'{head}, "orders": [\n{body}\n]}}\n', encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
