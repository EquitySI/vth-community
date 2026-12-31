"""The tokens of a turn that has several messages of the model, under the names of vth."""

from __future__ import annotations

import math
from typing import Any

FIELDS = (
    ("input", "input_tokens"),
    ("output", "output_tokens"),
    ("cacheRead", "cache_read_tokens"),
    ("cacheWrite", "cache_write_tokens"),
    ("totalTokens", "total_tokens"),
)


def _number(value: Any) -> int | float:
    """`value` when it can be added up, else 0: a record may hold any JSON value."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return value if isinstance(value, int) or math.isfinite(value) else 0


def added(total: dict[str, Any] | None, usage: Any) -> dict[str, Any] | None:
    """`total` with the tokens and the cost of one more message; `None` until a message has some."""
    if not isinstance(usage, dict):
        return total
    sums = total or {"total_cost_usd": 0.0, **{name: 0 for _, name in FIELDS}}
    for theirs, name in FIELDS:
        sums[name] += int(_number(usage.get(theirs)))
    cost = usage.get("cost")
    if isinstance(cost, dict):
        sums["total_cost_usd"] = round(sums["total_cost_usd"] + _number(cost.get("total")), 12)
    if "reasoning" in usage:
        more = int(_number(usage["reasoning"]))
        sums["reasoning_tokens"] = sums.get("reasoning_tokens", 0) + more
    return sums
