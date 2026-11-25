"""``iceberg``: a fixed visible clip on the window grid, the remainder on the last clip.

The core ships five algorithms (``market``, ``limit``, ``best-bid-ask``, ``twap``, ``vwap``);
none sizes a child from an absolute visible clip. This one shows ``clip_qty`` at the parent's
limit price, waits the window's interval, cancels the unfilled tip through the runtime and shows
the next clip. The unsent parent quantity is the only hidden part. It is a scheduler, not a
strategy: no signal, no forecast, no view of the touch.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from types import MappingProxyType
from typing import Any, Protocol, cast

from vector_trading.services.execution import (
    EXEC_CONTRACT_REVISION,
    Child,
    Decision,
    ExecutionAlgo,
    ExecutionParam,
    ExecutionSliceTooSmall,
    Finish,
    HistoryPlanner,
    ParentOrder,
    ParentState,
    PriceRule,
    Refuse,
    Send,
    Slice,
    Snapshot,
    Wait,
)

from vector_trading_exec._options import parse_options

__all__ = ["ALGORITHM", "IcebergAlgo"]

#: The visible clip in this package's options; one option, one type (Spec 35 section 12).
_SCHEMA: Mapping[str, str] = MappingProxyType({"clip_qty": "decimal"})


class InstrumentConstraints(Protocol):
    """The read-only subset of core's ``Constraints`` a slicing algorithm reads.

    Spec 35 section 12 forbids an external algorithm from importing
    ``vector_trading.connectors``; core's frozen ``Constraints`` satisfies this structural
    subset, and a frozen dataclass is readable but not settable, so every member is a property.
    """

    @property
    def symbol(self) -> str: ...

    @property
    def tick_size(self) -> Decimal: ...

    @property
    def step_size(self) -> Decimal: ...

    @property
    def min_qty(self) -> Decimal: ...

    @property
    def max_qty(self) -> Decimal: ...

    @property
    def min_notional(self) -> Decimal: ...


@dataclass(frozen=True)
class _Schedule:
    """The plan-time view ``validate``, ``plan`` and ``decide`` share."""

    clip: Decimal
    count: int
    interval: timedelta
    limit: Decimal


def _param(field: str, value: Any, message: str) -> ExecutionParam:
    return ExecutionParam(message, details={"field": field, "value": str(value)})


def _clip_count(qty: Decimal, clip: Decimal) -> int:
    """``ceil(qty / clip)`` in exact Decimal integer arithmetic."""
    whole = qty // clip
    return int(whole) + (1 if qty % clip else 0)


def _tip(index: int, qty: Decimal, price: Decimal) -> Child:
    """The LIMIT/GTC tip; core's ``Child`` normalizes the enum member strings.

    Spec 35 section 12 forbids an external algorithm from importing
    ``vector_trading.connectors``, and the execution package does not re-export ``OrderType``
    and ``TimeInForce``. The strings are the values core's ``Child`` coerces; if core exports
    the enums, replace the casts with the members.
    """
    return Child(
        index=index,
        qty=qty,
        price=price,
        order_type=cast(Any, "LIMIT"),
        tif=cast(Any, "GTC"),
    )


class IcebergAlgo(ExecutionAlgo):
    """A fixed visible clip at the parent limit, one per window interval, remainder last."""

    name = "iceberg"
    version = "1.0.0"
    options_schema: Mapping[str, str] = _SCHEMA
    contract_revision = EXEC_CONTRACT_REVISION
    plan_with_history: HistoryPlanner | None = None

    # ---------------------------------------------------------------- public seam

    def validate(self, parent: ParentOrder, constraints: InstrumentConstraints) -> None:
        """Refuse a parent that cannot be planned; ``EXEC_PARAM`` names the field."""
        self._schedule(parent, constraints)

    def plan(self, parent: ParentOrder, constraints: InstrumentConstraints) -> tuple[Slice, ...]:
        """The whole parent up front: ``clip_qty`` repeated, the remainder on the last slice."""
        schedule = self._schedule(parent, constraints)
        last = parent.qty - schedule.clip * (schedule.count - 1)
        return tuple(
            Slice(
                index=index,
                due_at=parent.window.start + schedule.interval * index,
                qty=last if index == schedule.count - 1 else schedule.clip,
                price_rule=PriceRule.LIMIT,
                price=schedule.limit,
            )
            for index in range(schedule.count)
        )

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        """Wait for the next due clip, send it, or finish; never read a clock or a touch."""
        parent = state.parent
        schedule = self._schedule(parent, snapshot.constraints)
        index = state.next_index
        if index >= schedule.count:
            return Finish("plan-complete")
        if snapshot.at >= parent.window.end:
            return Finish("window-end")
        due = parent.window.start + schedule.interval * index
        if snapshot.at < due:
            return Wait(due)
        qty = (
            schedule.clip
            if index < schedule.count - 1
            else parent.qty - schedule.clip * (schedule.count - 1)
        )
        reference = snapshot.reference_price
        if (
            reference is not None
            and snapshot.constraints.min_notional > 0
            and qty * reference < snapshot.constraints.min_notional
        ):
            return Refuse(
                "EXEC_SLICE_TOO_SMALL",
                f"algorithm 'iceberg' clip {index} of {qty} at reference {reference} is below "
                f"min_notional {snapshot.constraints.min_notional} for {parent.symbol}; "
                "nothing was submitted.",
            )
        return Send(child=_tip(index, qty, schedule.limit))

    # ---------------------------------------------------------------- pure rules

    def _clip(self, parent: ParentOrder) -> Decimal:
        values = parse_options(self.name, self.options_schema, parent.options)
        raw = values.get("clip_qty")
        if raw is None:
            raise _param(
                "clip_qty",
                None,
                "algorithm 'iceberg' needs the 'clip_qty' option (the visible clip).",
            )
        if not isinstance(raw, Decimal):
            raise _param("clip_qty", raw, "option 'clip_qty' of 'iceberg' must be a decimal.")
        if raw <= 0:
            raise _param("clip_qty", raw, "option 'clip_qty' of 'iceberg' must be > 0.")
        return raw

    def _check_parent(
        self, parent: ParentOrder, constraints: InstrumentConstraints, clip: Decimal
    ) -> None:
        if parent.symbol != constraints.symbol:
            raise _param(
                "symbol",
                parent.symbol,
                f"the parent is for '{parent.symbol}' but the instrument is "
                f"'{constraints.symbol}'.",
            )
        step = constraints.step_size
        if step <= 0:
            raise _param("step_size", step, f"step_size must be > 0, got {step}.")
        if parent.qty % step != 0:
            lower = (parent.qty // step) * step
            upper = lower + step
            raise _param(
                "qty",
                parent.qty,
                f"qty {parent.qty} is not a multiple of step_size {step}; the nearest multiples "
                f"are {lower} and {upper}. A parent is never rounded silently.",
            )
        limit = parent.limit_price
        if limit is None:
            raise _param(
                "limit_price",
                None,
                "algorithm 'iceberg' needs a parent limit_price: a visible tip must have a "
                "price to rest at. Pass --limit-price or use another algorithm.",
            )
        tick = constraints.tick_size
        if tick <= 0:
            raise _param("tick_size", tick, f"tick_size must be > 0, got {tick}.")
        if limit % tick != 0:
            raise _param(
                "limit_price",
                limit,
                f"limit_price {limit} is not a multiple of tick_size {tick}.",
            )
        if clip % step != 0:
            raise _param(
                "clip_qty",
                clip,
                f"clip_qty {clip} is not a multiple of step_size {step}.",
            )
        if clip < constraints.min_qty:
            raise _param(
                "clip_qty",
                clip,
                f"clip_qty {clip} is below min_qty {constraints.min_qty}.",
            )
        if constraints.max_qty > 0 and clip > constraints.max_qty:
            raise _param(
                "clip_qty",
                clip,
                f"clip_qty {clip} is above max_qty {constraints.max_qty}.",
            )
        if clip >= parent.qty:
            raise _param(
                "clip_qty",
                clip,
                f"clip_qty {clip} is not below the parent qty {parent.qty}; an iceberg needs at "
                "least two clips. Use the 'limit' algorithm for one order, or a smaller clip.",
            )

    def _schedule(self, parent: ParentOrder, constraints: InstrumentConstraints) -> _Schedule:
        clip = self._clip(parent)
        interval = parent.window.require_interval(self.name)
        self._check_parent(parent, constraints, clip)
        count = _clip_count(parent.qty, clip)
        fit = int((parent.window.end - parent.window.start) // interval)
        if count > fit:
            raise ExecutionParam(
                f"algorithm 'iceberg' needs {count} clips for {parent.symbol} at clip_qty "
                f"{clip}, but the window fits {fit} at an interval of "
                f"{int(interval.total_seconds())}s. Use a larger clip_qty or a shorter interval.",
                details={
                    "field": "clip_qty",
                    "value": str(clip),
                    "slices": count,
                    "fit": fit,
                    "interval": int(interval.total_seconds()),
                },
            )
        last = parent.qty - clip * (count - 1)
        if last < constraints.min_qty:
            raise ExecutionSliceTooSmall(
                f"algorithm 'iceberg' plans a final clip of {last} for {parent.symbol}, below "
                f"min_qty {constraints.min_qty}; choose a clip_qty that leaves the final clip "
                "at or above the venue minimum.",
                details={
                    "qty": str(last),
                    "clip_qty": str(clip),
                    "slices": count,
                    "min_qty": str(constraints.min_qty),
                },
            )
        limit = parent.limit_price
        if limit is None:  # _check_parent refused; this keeps the return total for the type.
            raise _param("limit_price", None, "algorithm 'iceberg' needs a parent limit_price.")
        return _Schedule(clip=clip, count=count, interval=interval, limit=limit)


ALGORITHM = IcebergAlgo()
