"""Run the core ``ConnectorContract`` for every connector registered through the entry point.

A venue ships ``<venue package>/testing.py`` defining ``ContractCase`` (a ``ConnectorContract``
subclass). A registered venue without one, or one that fails the contract, fails here. With no
venue installed the suite prints "no venues installed" and passes.
"""

from __future__ import annotations

import importlib
import sys
from collections.abc import Callable, Iterator
from importlib import metadata
from pathlib import Path
from typing import Any

import pytest
from beside import install_sandboxes
from vector_trading.connectors import registry
from vector_trading.connectors.contract import ConnectorContract
from vector_trading.connectors.errors import ConnectorEnvironmentUnavailable
from vector_trading.connectors.models import Environment, FieldSpec
from vector_trading.connectors.service import ConnectorService
from vector_trading.connectors.venues import KNOWN_LIVE, split

from vector_trading_connectors.bybit import test_bybit

GROUP = "vector_trading.connectors"

#: Each venue that has a test environment.
WITH_SANDBOX = ("binance", "bybit", "dnse", "okx")


@pytest.fixture(scope="module")
def sandbox_site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return install_sandboxes(tmp_path_factory.mktemp("plugins") / "site")


@pytest.fixture
def sandbox(venue: str, sandbox_site: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[type[Any]]:
    """The connector ``<venue>-sandbox`` (test money only) of its plugin, installed for this test."""
    monkeypatch.syspath_prepend(str(sandbox_site))
    yield registry.discover()[f"{venue}-sandbox", Environment.SANDBOX]
    registry.clear()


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


# ---------------------------------------------------------------------- one id, one environment


def _by_id() -> dict[str, type[Any]]:
    return {cls.id: cls for cls in CLASSES}


def test_the_package_ships_exactly_the_live_ids_core_knows() -> None:
    assert sorted(_by_id()) == sorted(KNOWN_LIVE)
    assert set(KNOWN_LIVE.values()) == {"vector-trading-connectors"}


@pytest.mark.parametrize("venue", sorted(KNOWN_LIVE))
def test_a_live_connector_serves_only_live_under_the_venue_id(venue: str) -> None:
    cls = _by_id()[venue]
    assert cls.capabilities.environments == (Environment.LIVE,)
    split.validate(cls)
    assert split.kind_and_venue(cls) == ("live", venue)
    assert set(cls.base_urls) == {Environment.LIVE}
    assert registry.resolve(venue, Environment.LIVE) is cls
    assert registry.default_environment(venue) is Environment.LIVE
    assert "sandbox" not in f"{cls.name} {cls.description}".lower()


@pytest.mark.parametrize("venue", sorted(KNOWN_LIVE))
def test_a_new_sandbox_account_never_gets_a_live_connector(venue: str, tmp_path: Path) -> None:
    with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
        registry.resolve(venue, Environment.SANDBOX)
    assert caught.value.details["served"] == ["LIVE"]
    if venue in WITH_SANDBOX:
        assert f"{venue}-sandbox" in str(caught.value)

    service = ConnectorService(tmp_path)
    with pytest.raises(ConnectorEnvironmentUnavailable):
        service.add_account(f"{venue}:test", environment=Environment.SANDBOX, fields={})
    assert service.store.load(venue, "test") is None


@pytest.mark.parametrize("venue", WITH_SANDBOX)
def test_an_account_made_before_the_split_stays_on_the_sandbox(
    venue: str, sandbox: type[Any]
) -> None:
    """A stored ``(venue, SANDBOX)`` document must never reach the live class (Spec 34, 12.4)."""
    resolved = registry.resolve_account(venue, Environment.SANDBOX)
    assert issubclass(resolved, sandbox)
    assert not issubclass(resolved, _by_id()[venue])
    assert resolved.capabilities.environments == (Environment.SANDBOX,)


@pytest.mark.parametrize("venue", WITH_SANDBOX)
def test_the_live_id_and_the_sandbox_id_do_not_cross(venue: str, sandbox: type[Any]) -> None:
    assert (sandbox.id, sandbox.capabilities.environments) == (
        f"{venue}-sandbox",
        (Environment.SANDBOX,),
    )
    assert not issubclass(sandbox, _by_id()[venue])
    assert not issubclass(_by_id()[venue], sandbox)
    with pytest.raises(ConnectorEnvironmentUnavailable):
        registry.resolve(sandbox.id, Environment.LIVE)


def _field_shape(spec: FieldSpec) -> dict[str, Any]:
    """Everything of a field that decides what is asked and stored; the wording is left out."""
    shape = spec.to_dict()
    shape.pop("help", None)
    return shape


@pytest.mark.parametrize("venue", WITH_SANDBOX)
def test_a_live_descriptor_asks_and_offers_what_the_sandbox_does(
    venue: str, sandbox: type[Any]
) -> None:
    """The live connector writes its own words, not its own rules.

    Its base is the same code as that of the sandbox connector, so the credential fields, the auth
    plan and every capability but the environment and the notes stay equal.
    """
    live = _by_id()[venue]
    assert [_field_shape(item) for item in live.fields] == [
        _field_shape(item) for item in sandbox.fields
    ]
    assert [(step.id, step.kind) for step in live.auth_steps] == [
        (step.id, step.kind) for step in sandbox.auth_steps
    ]
    for mine, theirs in zip(live.auth_steps, sandbox.auth_steps, strict=True):
        assert [_field_shape(item) for item in mine.fields] == [
            _field_shape(item) for item in theirs.fields
        ]
    offered = live.capabilities.to_dict()
    reference = sandbox.capabilities.to_dict()
    for key in ("environments", "notes"):
        offered.pop(key)
        reference.pop(key)
    assert offered == reference


@pytest.mark.parametrize("venue", WITH_SANDBOX)
def test_both_classes_of_a_venue_name_its_live_and_its_test_hosts(
    venue: str, sandbox: type[Any]
) -> None:
    """The wire code of a venue has the whole host table (C14), in this package and in the plugin."""
    live = _by_id()[venue]
    for environment in (Environment.SANDBOX, Environment.LIVE):
        assert live.hosts[environment]
        assert live.hosts[environment] == sandbox.hosts[environment]


@pytest.mark.parametrize("venue", ["bybit"])
@pytest.mark.parametrize(
    "check",
    [
        test_bybit.test_the_descriptor_is_its_own_and_names_no_test_environment_in_its_name,
        test_bybit.test_the_registry_lists_the_live_id_apart_from_the_sandbox_id,
    ],
)
def test_the_bybit_tests_that_need_the_sandbox_connector(
    check: Callable[[], None], sandbox: type[Any]
) -> None:
    """In their own module they skip, because the core serves no ``bybit-sandbox``."""
    check()
