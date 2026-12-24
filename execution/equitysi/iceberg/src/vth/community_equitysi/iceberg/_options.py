"""The one option parser: unknown keys, wrong types and non-finite decimals are ``EXEC_PARAM``.

Spec 35 section 3: ``options`` is a JSON-native mapping validated against the algorithm's
``options_schema``; an unknown key, a wrong type or an out-of-range value is ``EXEC_PARAM``
naming the option. Core's built-in algorithms use a private copy of this rule; an external
package may not reach into ``algos.common``, so the rule is restated here once for every module
in this package.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from vector_trading.services.execution import ExecutionParam

__all__ = ["parse_options"]


def _param(field: str, value: Any, message: str) -> ExecutionParam:
    return ExecutionParam(message, details={"field": field, "value": str(value)})


def parse_options(
    algo: str, schema: Mapping[str, str], options: Mapping[str, Any]
) -> dict[str, Any]:
    """Validate and normalize one parent's options against ``schema``.

    A ``decimal`` accepts a ``Decimal``, an ``int`` or a decimal string, never a ``bool`` or a
    ``float``; a non-finite value is refused here rather than reaching the arithmetic.
    """
    unknown = sorted(set(options) - set(schema))
    if unknown:
        raise _param(
            unknown[0],
            options[unknown[0]],
            f"algorithm '{algo}' has no option '{unknown[0]}'. "
            f"Known options: {', '.join(sorted(schema)) or 'none'}.",
        )
    values: dict[str, Any] = {}
    for key in sorted(options):
        value = options[key]
        kind = schema[key]
        if kind == "int":
            if isinstance(value, bool) or not isinstance(value, int):
                raise _param(key, value, f"option '{key}' of '{algo}' must be an int.")
            values[key] = value
        elif kind == "decimal":
            if isinstance(value, (bool, float)):
                raise _param(key, value, f"option '{key}' of '{algo}' must be a decimal string.")
            if isinstance(value, Decimal):
                parsed = value
            elif isinstance(value, (int, str)):
                try:
                    parsed = Decimal(str(value))
                except ArithmeticError:
                    raise _param(
                        key, value, f"option '{key}' of '{algo}' is not a decimal."
                    ) from None
            else:
                raise _param(key, value, f"option '{key}' of '{algo}' must be a decimal string.")
            if not parsed.is_finite():
                raise _param(key, value, f"option '{key}' of '{algo}' must be finite.")
            values[key] = parsed
        elif kind == "str":
            if not isinstance(value, str) or not value:
                raise _param(key, value, f"option '{key}' of '{algo}' must be a non-empty string.")
            values[key] = value
        elif kind == "enum":
            if not isinstance(value, str):
                raise _param(key, value, f"option '{key}' of '{algo}' must be an enum string.")
            values[key] = value
        else:
            raise ExecutionParam(
                f"algorithm '{algo}' declares an unknown option kind '{kind}' for '{key}'.",
                details={"field": key, "value": kind, "algo": algo},
            )
    return values
