"""`your-login-my-execution`: send half of the parent at the start of the window and the rest at its
midpoint (Spec 35 section 12, Spec 41 section 2.3).

An algorithm is pure: `validate`, `plan` and `decide` read their arguments and return a value. They
read no clock (the snapshot carries `at`), open no connection and import neither
`vector_trading.connectors`, `httpx`, `socket`, `time` nor `random`; `lint_algo` refuses all of
them. The runtime, not the algorithm, sends the child order.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any, Protocol

from vector_trading.services.execution import (
    EXEC_CONTRACT_REVISION,
    Child,
    Decision,
    ExecutionParam,
    Finish,
    HistoryPlanner,
    OrderType,
    ParentOrder,
    ParentState,
    PriceRule,
    Send,
    Slice,
    Snapshot,
    TimeInForce,
    Wait,
)

__all__ = ["HalfAndRest"]


class _Constraints(Protocol):
    """The part of the core's `Constraints` this algorithm reads."""

    @property
    def step_size(self) -> Decimal: ...


class HalfAndRest:
    """Two market children: a half on a whole lot step, then the rest."""

    name = "your-login-my-execution"  # lower-case letters, digits and hyphens; not a built-in name
    #: The version of the algorithm in the core's contract, not the plugin's (pyproject.toml).
    version = "0.1.0"
    options_schema: Mapping[str, str] = MappingProxyType({})  # kinds: int decimal str enum
    contract_revision = EXEC_CONTRACT_REVISION
    plan_with_history: HistoryPlanner | None = None

    def validate(self, parent: ParentOrder, constraints: _Constraints) -> None:
        """Refuse a parent this algorithm cannot plan; `ExecutionParam` names the field."""
        if parent.limit_price is not None:
            raise ExecutionParam(
                f"algorithm '{self.name}' sends market children; do not pass a limit price.",
                details={"field": "limit_price", "value": str(parent.limit_price)},
            )
        if parent.qty % constraints.step_size != 0:
            raise ExecutionParam(
                f"qty {parent.qty} is not a multiple of step_size {constraints.step_size}.",
                details={"field": "qty", "value": str(parent.qty)},
            )
        self._first(parent, constraints)

    def plan(self, parent: ParentOrder, constraints: _Constraints) -> tuple[Slice, ...]:
        """The whole parent up front, deterministically."""
        first = self._first(parent, constraints)
        return (
            Slice(0, self._due(parent, 0), first, PriceRule.MARKET, None),
            Slice(1, self._due(parent, 1), parent.qty - first, PriceRule.MARKET, None),
        )

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        """The one decision for this snapshot: wait for the next slice, send it, or finish."""
        parent = state.parent
        index = state.next_index
        if index >= 2:
            return Finish("plan-complete")
        if snapshot.at >= parent.window.end:
            return Finish("window-end")
        due = self._due(parent, index)
        if snapshot.at < due:
            return Wait(due)
        first = self._first(parent, snapshot.constraints)
        qty = first if index == 0 else parent.qty - first
        return Send(Child(index, qty, None, OrderType.MARKET, TimeInForce.DAY))

    def _due(self, parent: ParentOrder, index: int) -> datetime:
        window = parent.window
        return window.start if index == 0 else window.start + (window.end - window.start) / 2

    def _first(self, parent: ParentOrder, constraints: Any) -> Decimal:
        step = constraints.step_size
        first = (parent.qty / 2 // step) * step
        if first <= 0 or first >= parent.qty:
            raise ExecutionParam(
                f"a parent of {parent.qty} cannot be split in two lots of {step} or more.",
                details={"field": "qty", "value": str(parent.qty)},
            )
        return first
