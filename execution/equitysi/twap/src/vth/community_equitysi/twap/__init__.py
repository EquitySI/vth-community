"""``twap``: the interval grid, equal slices, remainder last (Spec 35 section 8)."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from types import MappingProxyType

from vector_trading.services.execution import (
    Constraints,
    Decision,
    ExecutionSliceTooSmall,
    Finish,
    HistoryPlanner,
    ParentOrder,
    ParentState,
    PriceRule,
    Refuse,
    Slice,
    Snapshot,
    Step,
    StepView,
    Wait,
    check_parent,
    floor_to_step,
    follow,
    grid,
    parse_options,
    resolve_standard,
    standard_slices,
)

__all__ = ["TwapAlgo"]


class TwapAlgo:
    """``n = floor(span / interval)`` slices, ``floor_to_step(qty / n)`` each, remainder last."""

    name = "twap"
    version = "2.0.0"
    options_schema: Mapping[str, str] = MappingProxyType({})
    # 2, written out: the class has ``next_step``. The core's EXEC_CONTRACT_REVISION stays 1.
    contract_revision = 2
    plan_with_history: HistoryPlanner | None = None

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        parse_options(self.name, self.options_schema, parent.options)
        check_parent(parent, constraints)
        grid(parent, self.name)

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        if parent.limit_price is not None:
            rule = PriceRule.LIMIT
            price = parent.limit_price
        else:
            rule = PriceRule.MARKET
            price = None
        return standard_slices(parent, constraints, algo=self.name, price_rule=rule, price=price)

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
        step = snapshot.constraints.step_size
        planned = floor_to_step(parent.qty / Decimal(n), step)
        qty = parent.qty - planned * (n - 1) if index == n - 1 else planned
        if planned <= 0 or qty < snapshot.constraints.min_qty:
            # With a planned slice of 0 the rest on the last slice is the whole order: not sent.
            return Refuse(
                ExecutionSliceTooSmall.code,
                f"algorithm 'twap' cannot send a slice of {qty if planned > 0 else planned} for "
                f"{parent.symbol}: step_size is {step} and min_qty is "
                f"{snapshot.constraints.min_qty}; use a longer --interval or a larger order.",
            )
        if parent.limit_price is not None:
            rule = PriceRule.LIMIT
            price = parent.limit_price
        else:
            rule = PriceRule.MARKET
            price = None
        slice_ = Slice(index=index, due_at=due, qty=qty, price_rule=rule, price=price)
        return resolve_standard(parent, slice_, snapshot, planned_count=n)

    def next_step(self, view: StepView) -> Step:
        """The step of now in a run by an execution profile: an even pace, which the core works out
        (Spec 44 section 11). Time, size, volume and price are the core's and the profile's."""
        return follow(view)
