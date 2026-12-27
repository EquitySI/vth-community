"""The contract of the connector: `check_connector`, then the behaviours of Spec 33 section 9."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import httpx
import pytest
from vector_trading.connectors.base import Connector
from vector_trading.connectors.models import ConnectorConfig
from vector_trading.extensions.testing import check_connector
from vth.community_equitysi.dnse_sandbox import DnseSandbox
from vth.community_equitysi.dnse_sandbox._dnse import testing


def test_the_connector_meets_the_contract() -> None:
    check_connector(DnseSandbox)


class TestContract(testing.ContractCase):
    """The core's contract suite on `dnse-sandbox`, over the venue's stand-in."""

    connector_class = DnseSandbox

    @pytest.fixture
    def connector(
        self, config: ConnectorConfig, mock: testing.DnseMock, clock: testing.MockClock
    ) -> Iterator[Connector]:
        self._contract_mock = mock
        http = httpx.AsyncClient(
            base_url=DnseSandbox.base_urls[config.environment],
            transport=httpx.MockTransport(mock.handler),
        )
        connector = DnseSandbox(config, http=http, clock=clock)
        mock.attach(connector)
        yield connector
        asyncio.run(http.aclose())
