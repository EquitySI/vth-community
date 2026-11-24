"""Run the core ``ConnectorContract`` for every connector registered through the entry point.

A venue ships ``<venue package>/testing.py`` defining ``ContractCase`` (a ``ConnectorContract``
subclass). A registered venue without one, or one that fails the contract, fails here. With no
venue installed the suite prints "no venues installed" and passes.
"""

from __future__ import annotations

import importlib
import sys
from importlib import metadata
from typing import Any

from vector_trading.connectors.contract import ConnectorContract

GROUP = "vector_trading.connectors"


def discover_classes() -> list[type[Any]]:
    """Every connector class the installed entry points resolve to (C1: a callable of classes)."""
    found: list[type[Any]] = []
    for entry in sorted(metadata.entry_points(group=GROUP), key=lambda item: item.name):
        loaded = entry.load()
        if isinstance(loaded, type):
            found.append(loaded)
        else:
            found.extend(loaded())
    return found


def _case_for(cls: type[Any]) -> type[ConnectorContract] | None:
    # `vector_trading_connectors.<venue>.client` -> `vector_trading_connectors.<venue>`
    package = ".".join(cls.__module__.split(".")[:2])
    try:
        module = importlib.import_module(f"{package}.testing")
    except ModuleNotFoundError:
        return None
    case = getattr(module, "ContractCase", None)
    return case if isinstance(case, type) else None


CLASSES = discover_classes()
MISSING: list[str] = []

for _cls in CLASSES:
    _case = _case_for(_cls)
    if _case is None:
        MISSING.append(_cls.id)
        continue
    _name = "Test" + "".join(part.title() for part in _cls.id.split("-")) + "Contract"
    setattr(sys.modules[__name__], _name, type(_name, (_case,), {"connector_class": _cls}))


def test_every_venue_ships_a_contract_case() -> None:
    if not CLASSES:
        print("no venues installed")
    assert not MISSING, f"venues without testing.ContractCase: {MISSING}"


def test_discovery_is_the_single_entry_point() -> None:
    entries = list(metadata.entry_points(group=GROUP))
    assert [
        entry.name for entry in entries if entry.value.startswith("vector_trading_connectors")
    ] == ["cn"]


def test_registered_ids_are_unique() -> None:
    ids = [cls.id for cls in CLASSES]
    assert len(ids) == len(set(ids))


def test_discovered_classes_are_connectors() -> None:
    from vector_trading.connectors.base import Connector

    for cls in CLASSES:
        assert issubclass(cls, Connector), cls
