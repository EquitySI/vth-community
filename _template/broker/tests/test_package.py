"""The conformance tests of the template: `check_connector`, then the behaviours of Spec 33 section 9."""

from __future__ import annotations

import pytest
from vector_trading.connectors.base import Connector
from vector_trading.connectors.contract import ConnectorContract, ContractTransport
from vector_trading.connectors.models import ConnectorConfig, Environment
from vector_trading.extensions.testing import check_connector

from vth_broker_example import TemplateConnector

MARKER = ConnectorContract.secret_marker


def test_the_connector_meets_the_contract() -> None:
    check_connector(TemplateConnector)


class TestContract(ConnectorContract):
    """The shared behaviours: every venue connector passes the same tests."""

    def credentials(self) -> dict[str, str]:
        return {"api_key": f"key-{MARKER}", "api_secret": f"secret-{MARKER}"}

    def bad_credentials(self) -> dict[str, str]:
        return {"api_key": f"key-{MARKER}", "api_secret": "wrong"}

    @pytest.fixture
    def config(self) -> ConnectorConfig:
        return ConnectorConfig(
            connector_id="example",
            account="main",
            environment=Environment.LIVE,
            fields=self.credentials(),
        )

    @pytest.fixture
    def connector(self, config: ConnectorConfig) -> Connector:
        return TemplateConnector(config, root=None)  # root=None: the account stays in memory

    @pytest.fixture
    def transport(self, connector: Connector) -> ContractTransport:
        return connector.transport  # type: ignore[attr-defined,no-any-return]
