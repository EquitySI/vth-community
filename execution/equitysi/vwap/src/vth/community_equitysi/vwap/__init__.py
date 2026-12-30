"""``vwap``: TWAP's grid with weights from the prior sessions' volume profile (section 8)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from decimal import ROUND_DOWN, Decimal
from fractions import Fraction
from math import floor
from types import MappingProxyType
from typing import Any

from vector_trading.services.execution import (
    EXEC_CONTRACT_REVISION,
    Bar,
    Constraints,
    Decision,
    ExecutionNoProfile,
    ExecutionParam,
    ExecutionSliceTooSmall,
    Finish,
    History,
    HistoryPlanner,
    ParentOrder,
    ParentState,
    PriceRule,
    Refuse,
    Slice,
    Snapshot,
    Wait,
    check_parent,
    grid,
    largest_workable_n,
    parse_options,
    resolve_standard,
    slice_too_small,
    uniform_weights,
)

__all__ = ["VwapAlgo", "profile_weights"]

_WEIGHT_PLACES = Decimal("1e-18")
_DEFAULT_LOOKBACK = 5
_MAX_LOOKBACK = 20
_MIN_SESSIONS = 3
_DAY = timedelta(days=1)


def _profile(
    parent: ParentOrder, history: tuple[Bar, ...], lookback_days: int
) -> tuple[tuple[Decimal, ...], tuple[Fraction, ...], int]:
    """The weight of each bucket as the plan stores it, its exact share of the volume, and the
    usable-session count of one parent. A weight has 18 places, so a quantity comes from the share.

    Session ``k`` is the window ``k`` whole days earlier: the bars with
    ``start - k days < bar time <= end - k days``. Only bars strictly before ``window.start`` are
    read, so the profile is closed and causal (Spec 06 section 5). A session is usable when it has
    at least one bar in one of the parent's buckets; an empty bucket in a usable session is
    ``EXEC_NO_PROFILE`` with the bucket indexes, and so is a window longer than a day.
    """
    window_interval = parent.window.require_interval("vwap")
    start = parent.window.start
    span = parent.window.end - start
    if span > _DAY:
        raise ExecutionNoProfile(
            f"algorithm 'vwap' has no volume profile for {parent.symbol}: the window {span} is "
            "longer than 24 hours; use --fallback twap or a shorter window.",
            details={"symbol": parent.symbol, "sessions": 0, "empty_buckets": []},
        )
    n = int(span // window_interval)
    interval = int(window_interval.total_seconds())
    by_day: dict[int, list[tuple[int, Decimal]]] = {}
    for bar_at, _close, volume in history:
        if bar_at >= start:
            continue
        days_back, before = divmod(start - bar_at, _DAY)
        seconds = int((_DAY - before).total_seconds())  # after the start of its session
        if 0 < seconds <= n * interval:
            by_day.setdefault(days_back + 1, []).append(((seconds - 1) // interval, volume))
    sessions: list[list[Decimal]] = []
    traded = [Fraction(0)] * n
    empty: set[int] = set()
    for day in sorted(by_day)[:lookback_days]:
        volumes = [Decimal("0")] * n
        seen = [False] * n
        for index, volume in by_day[day]:
            volumes[index] += volume
            traded[index] += Fraction(volume)
            seen[index] = True
        for index, present in enumerate(seen):
            if not present or volumes[index] <= 0:
                empty.add(index)
        sessions.append(volumes)
    if len(sessions) < _MIN_SESSIONS:
        raise ExecutionNoProfile(
            f"algorithm 'vwap' needs at least {_MIN_SESSIONS} prior sessions for "
            f"{parent.symbol}, found {len(sessions)}; use --fallback twap or a later window.",
            details={
                "symbol": parent.symbol,
                "sessions": len(sessions),
                "empty_buckets": sorted(empty),
            },
        )
    if empty:
        raise ExecutionNoProfile(
            f"algorithm 'vwap' found an empty volume bucket for {parent.symbol} at "
            f"{', '.join(str(item) for item in sorted(empty))}; use --fallback twap.",
            details={
                "symbol": parent.symbol,
                "sessions": len(sessions),
                "empty_buckets": sorted(empty),
            },
        )
    count = Decimal(len(sessions))
    means = [
        sum((session[index] for session in sessions), Decimal("0")) / count for index in range(n)
    ]
    total = sum(means, Decimal("0"))
    if total <= 0:
        raise ExecutionNoProfile(
            f"algorithm 'vwap' read no volume for {parent.symbol} in the prior sessions; "
            "use --fallback twap.",
            details={
                "symbol": parent.symbol,
                "sessions": len(sessions),
                "empty_buckets": list(range(n)),
            },
        )
    weights = [(mean / total).quantize(_WEIGHT_PLACES, rounding=ROUND_DOWN) for mean in means[:-1]]
    weights.append(Decimal("1") - sum(weights, Decimal("0")))
    exact_total = sum(traded)
    return tuple(weights), tuple(volume / exact_total for volume in traded), len(sessions)


def profile_weights(
    parent: ParentOrder, history: tuple[Bar, ...], lookback_days: int
) -> tuple[tuple[Decimal, ...], int]:
    """The normalized bucket weights and the usable-session count of one parent."""
    weights, _shares, sessions = _profile(parent, history, lookback_days)
    return weights, sessions


def _share_of(qty: Decimal, share: Fraction, step: Decimal) -> Decimal:
    """``floor_to_step(qty * share)`` with nothing rounded before the floor."""
    if step <= 0:
        raise ValueError(f"step must be > 0, got {step}.")
    return floor(Fraction(qty) * share / Fraction(step)) * step


def _quantities(qty: Decimal, shares: tuple[Fraction, ...], step: Decimal) -> list[Decimal]:
    """The exact share of each slice on ``step``, and the rest of the order on the last slice."""
    quantities = [_share_of(qty, share, step) for share in shares[:-1]]
    return [*quantities, qty - sum(quantities, Decimal("0"))]


def _step_changed(state: ParentState, quantities: list[Decimal], step: Decimal) -> bool:
    """Whether ``quantities``, worked out on ``step``, are not those of the plan: the order is off
    the step, an earlier slice is 0, or a child was planned with another quantity."""
    planned = {child.index: child.qty for child in state.children}
    return state.parent.qty % step != 0 or any(
        qty <= 0 or planned.get(index, qty) != qty for index, qty in enumerate(quantities[:-1])
    )


def _plan_price(parent: ParentOrder, history: History) -> Decimal | None:
    """What values a slice before it is sent: the lower of the limit price and the last close before
    the window, the one there is, or ``None``."""
    closes = (close for bar_at, close, _volume in reversed(history) if bar_at < parent.window.start)
    prices = [price for price in (parent.limit_price, next(closes, None)) if price is not None]
    return min(prices, default=None)


class VwapAlgo:
    """Weights from the prior ``lookback_days`` sessions; an explicit ``fallback=twap``."""

    name = "vwap"
    version = "1.0.1"
    options_schema: Mapping[str, str] = MappingProxyType(
        {"lookback_days": "int", "fallback": "enum"}
    )
    contract_revision = EXEC_CONTRACT_REVISION
    plan_with_history: HistoryPlanner | None

    def __init__(self) -> None:
        """Bind the optional history-aware planner once; the algorithm stays stateless."""
        self.plan_with_history = self._plan_with_history

    def _options(self, parent: ParentOrder) -> tuple[int, str | None]:
        values = parse_options(self.name, self.options_schema, parent.options)
        lookback = values.get("lookback_days", _DEFAULT_LOOKBACK)
        if not isinstance(lookback, int) or not 1 <= lookback <= _MAX_LOOKBACK:
            raise ExecutionParam(
                f"option 'lookback_days' of 'vwap' must be an int between 1 and "
                f"{_MAX_LOOKBACK}, got {lookback!r}.",
                details={"field": "lookback_days", "value": str(lookback)},
            )
        fallback = values.get("fallback")
        if fallback is not None and fallback != "twap":
            raise ExecutionParam(
                f"option 'fallback' of 'vwap' must be 'twap', got {fallback!r}.",
                details={"field": "fallback", "value": str(fallback)},
            )
        if lookback < _MIN_SESSIONS and fallback is None:
            raise ExecutionParam(
                f"option 'lookback_days' of 'vwap' must be {_MIN_SESSIONS} to {_MAX_LOOKBACK}; "
                f"1 and 2 only with fallback=twap, got {lookback}.",
                details={"field": "lookback_days", "value": str(lookback)},
            )
        return lookback, fallback

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        self._options(parent)
        check_parent(parent, constraints)
        grid(parent, self.name)

    def _weights(
        self, parent: ParentOrder, history: tuple[Bar, ...]
    ) -> tuple[tuple[Decimal, ...], tuple[Fraction, ...], str]:
        """The stored weight and the exact share of each slice, and the name of the profile."""
        lookback, fallback = self._options(parent)
        try:
            weights, shares, _ = _profile(parent, history, lookback)
        except ExecutionNoProfile:
            if fallback != "twap":
                raise
            n = parent.window.slices
            return uniform_weights(n), (Fraction(1, n),) * n, "uniform"
        return weights, shares, "volume"

    def profile(self, parent: ParentOrder, history: tuple[Bar, ...]) -> str:
        """``touch`` is never this algorithm's; a real profile is ``volume``, a fallback uniform."""
        return self._weights(parent, history)[2]

    def profile_error_details(self, parent: ParentOrder, snapshot: Snapshot) -> dict[str, Any]:
        """The ``EXEC_NO_PROFILE`` details the runtime reports when ``decide`` refuses."""
        lookback, _fallback = self._options(parent)
        try:
            profile_weights(parent, snapshot.history, lookback)
        except ExecutionNoProfile as error:
            return dict(error.details)
        return {"symbol": parent.symbol, "sessions": None, "empty_buckets": []}

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        """Without history there is no profile; ``plan_with_history`` is the runtime's path."""
        _lookback, fallback = self._options(parent)
        if fallback != "twap":
            raise ExecutionNoProfile(
                f"algorithm 'vwap' cannot plan {parent.symbol} without its volume history; "
                "use --fallback twap or run the executor source.",
                details={"symbol": parent.symbol, "sessions": 0, "empty_buckets": []},
            )
        return self._slices(parent, constraints, ())

    def _plan_with_history(
        self, parent: ParentOrder, constraints: Constraints, history: History
    ) -> tuple[Slice, ...]:
        """The persisted plan: the volume profile, or the explicit uniform fallback."""
        return self._slices(parent, constraints, history)

    def _slices(
        self, parent: ParentOrder, constraints: Constraints, history: History
    ) -> tuple[Slice, ...]:
        times = grid(parent, self.name)
        weights, shares, _name = self._weights(parent, history)
        quantities = _quantities(parent.qty, shares, constraints.step_size)
        smallest = min(quantities)
        if smallest <= 0 or smallest < constraints.min_qty:
            raise self._too_small(parent, constraints, smallest, parent.limit_price)
        price = _plan_price(parent, history) if constraints.min_notional > 0 else None
        if price is not None and smallest * price < constraints.min_notional:
            raise self._too_small(parent, constraints, smallest, price)
        return tuple(
            Slice(
                index=index,
                due_at=due,
                qty=quantities[index],
                price_rule=PriceRule.LIMIT if parent.limit_price is not None else PriceRule.MARKET,
                price=parent.limit_price,
                weight=weights[index],
            )
            for index, due in enumerate(times)
        )

    def _too_small(
        self, parent: ParentOrder, constraints: Constraints, qty: Decimal, price: Decimal | None
    ) -> ExecutionSliceTooSmall:
        """The refusal of a plan whose smallest slice is ``qty``; ``price`` values a slice."""
        n = parent.window.slices
        if price is not None and price <= 0:
            max_n = 0  # no slice is worth anything at the last close
        else:
            max_n = largest_workable_n(
                qty=parent.qty,
                step=constraints.step_size,
                min_qty=constraints.min_qty,
                min_notional=constraints.min_notional,
                reference_price=price,
                n=n,
            )
        return slice_too_small(
            algo=self.name,
            qty=qty,
            n=n,
            max_n=max_n,
            min_qty=constraints.min_qty,
            min_notional=constraints.min_notional,
            symbol=parent.symbol,
        )

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        parent = state.parent
        interval = parent.window.require_interval(self.name)
        n = int((parent.window.end - parent.window.start) // interval)
        index = state.next_index
        if index >= n:
            return Finish("plan-complete")
        if snapshot.at >= parent.window.end:
            return Finish("window-end")
        due = parent.window.start + interval * index
        if snapshot.at < due:
            return Wait(due)
        try:
            weights, shares, _name = self._weights(parent, snapshot.history)
        except ExecutionNoProfile as error:
            return Refuse(error.code, str(error))
        step = snapshot.constraints.step_size
        quantities = _quantities(parent.qty, shares, step)
        qty = quantities[index]
        share = _share_of(parent.qty, shares[index], step)
        if index == n - 1 and share <= 0 and _step_changed(state, quantities, step):
            # The rest is not the planned slice: on a step above every share it is the whole order.
            # On the step of the plan a last share below one step is normal, the rest fills it up.
            return Refuse(
                ExecutionSliceTooSmall.code,
                f"algorithm 'vwap' cannot send a slice of {share} for {parent.symbol}: step_size "
                f"is {step} and min_qty is {snapshot.constraints.min_qty}; use a longer "
                "--interval or a larger order.",
            )
        if qty <= 0 or qty < snapshot.constraints.min_qty:
            refusal = ExecutionSliceTooSmall(
                f"algorithm 'vwap' plans a slice of {qty} for {parent.symbol}, below min_qty "
                f"{snapshot.constraints.min_qty}; use a longer --interval or a larger parent.",
                details={
                    "qty": str(qty),
                    "n": n,
                    "min_qty": str(snapshot.constraints.min_qty),
                    "min_notional": str(snapshot.constraints.min_notional),
                },
            )
            return Refuse(refusal.code, str(refusal))
        slice_ = Slice(
            index=index,
            due_at=due,
            qty=qty,
            price_rule=PriceRule.LIMIT if parent.limit_price is not None else PriceRule.MARKET,
            price=parent.limit_price,
            weight=weights[index],
        )
        return resolve_standard(parent, slice_, snapshot, planned_count=n)
