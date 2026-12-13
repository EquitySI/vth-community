"""Execution algorithms for vector-trading, discovered through one entry point (Spec 35 §12).

``algorithms()`` imports every public module in this package and returns its ``ALGORITHM``.
Adding an algorithm is one file; there is no registry to edit and no second entry point.
Importing this module must not import ``vector_trading``: the core may be absent.
"""

from __future__ import annotations

import importlib
import pkgutil
from typing import Any

__version__ = "0.1.0"


def algorithms() -> list[Any]:
    """Import each public algorithm module and return its algorithm, sorted by module name."""
    found: list[Any] = []
    for info in sorted(pkgutil.iter_modules(__path__), key=lambda item: item.name):
        if info.name.startswith("_"):
            continue
        module = importlib.import_module(f"{__name__}.{info.name}")
        algorithm = getattr(module, "ALGORITHM", None)
        if algorithm is None:
            raise RuntimeError(
                f"{module.__name__} is a public module of {__name__} but declares no ALGORITHM; "
                "rename a helper module with a leading underscore or expose its algorithm."
            )
        found.append(algorithm)
    return found
