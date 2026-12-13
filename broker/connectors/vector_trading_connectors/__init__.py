"""Venue connectors for vector-trading: one subpackage per venue.

The package registers itself through one entry point, ``connectors()``. Importing it must work
with no venue installed and must not import ``vector_trading``.
"""

from __future__ import annotations

import importlib
import pkgutil
from typing import Any

__version__ = "0.1.0"


def connectors() -> list[type[Any]]:
    """Import each venue subpackage that exists and return its ``CONNECTOR`` class (C1)."""
    found: list[type[Any]] = []
    for info in sorted(pkgutil.iter_modules(__path__), key=lambda item: item.name):
        if not info.ispkg:
            continue
        module = importlib.import_module(f"{__name__}.{info.name}")
        found.append(module.CONNECTOR)
    return found
