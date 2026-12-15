"""`kimnt93-demo-rust`: send half of the parent at the start of the window and the rest at its
midpoint (Spec 35 section 12, Spec 41 section 2.3), with the lot arithmetic in Rust.

The compiled module `_native` (native/lib.rs, built by maturin into the wheel) computes the lots of
the first child. Run from the source folder, as the checker's contract step and the tests do, the
module is not built: the same function in Python (`_first_lots`) stands in, and the tests hold the
two to the same answers.

An algorithm is pure: `validate`, `plan` and `decide` read their arguments and return a value. They
read no clock (the snapshot carries `at`), open no connection and import neither
`vector_trading.connectors`, `httpx`, `socket`, `time` nor `random`; `lint_algo` refuses all of
them. The runtime, not the algorithm, sends the child order.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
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

__all__ = ["NATIVE", "HalfAndRest", "first_lots"]

#: The most lots the Rust function takes (a u64).
MAX_LOTS = 2**64 - 1


def _first_lots(total: int) -> int | None:
    """native/lib.rs `first_lots` in Python: half of ``total`` lots, rounded down, or ``None``."""
    first = total // 2
    return first or None


first_lots: Callable[[int], int | None]
try:
    from ._native import first_lots
except ImportError:  # the source folder: nothing is built there
    first_lots = _first_lots
    NATIVE = False
else:
    NATIVE = True


class _Constraints(Protocol):
    """The part of the core's `Constraints` this algorithm reads."""

    @property
    def step_size(self) -> Decimal: ...


class HalfAndRest:
    """Two market children: a half on a whole lot step, then the rest."""

    name = "kimnt93-demo-rust"  # lower-case letters, digits and hyphens; not a built-in name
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
        lots = int(parent.qty // step)
        first = first_lots(lots) if 0 <= lots <= MAX_LOTS else None
        if first is None:
            raise ExecutionParam(
                f"a parent of {parent.qty} cannot be split in two lots of {step} or more.",
                details={"field": "qty", "value": str(parent.qty)},
            )
        return first * step
