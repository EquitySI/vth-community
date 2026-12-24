"""Helpers that turn a connector class into a ``ConnectorContract`` test class.

A venue ships ``src/vector_trading_connectors/<venue>/testing.py`` with a ``ContractCase`` subclass of
``ConnectorContract`` (credentials, answers, fixture transport). The package tests discover the
venue through the entry point and run that class; this module also builds cases over the core
fake connectors, which the mutation test uses to prove the harness can fail.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from vector_trading.connectors.contract import ConnectorContract, ContractTransport
from vector_trading.connectors.models import ConnectorConfig, Environment

if TYPE_CHECKING:
    from vector_trading.connectors.base import Connector

MARKER = ConnectorContract.secret_marker


class FakeBackedContract(ConnectorContract):
    """The contract over a connector built like the core fakes (``transport`` attribute)."""

    connector_class: type[Connector]

    def credentials(self) -> dict[str, str]:
        return {"api_key": f"key-{MARKER}", "api_secret": f"secret-{MARKER}"}

    def bad_credentials(self) -> dict[str, str]:
        return {"api_key": f"key-{MARKER}", "api_secret": "wrong"}

    @pytest.fixture
    def config(self) -> ConnectorConfig:
        return ConnectorConfig(
            connector_id=self.connector_class.id,
            account="main",
            environment=Environment.SANDBOX,
            fields=self.credentials(),
        )

    @pytest.fixture
    def connector(self, config: ConnectorConfig) -> Connector:
        return self.connector_class(config)

    @pytest.fixture
    def transport(self, connector: Connector) -> ContractTransport:
        transport: ContractTransport = connector.transport  # type: ignore[attr-defined]
        return transport
