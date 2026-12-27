"""The contract of the connector: `check_connector`, then the behaviours of Spec 33 section 9."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import httpx
import pytest
from vector_trading.connectors.base import Connector
from vector_trading.connectors.models import ConnectorConfig
from vector_trading.extensions.testing import check_connector
from vth.community_equitysi.okx_sandbox import OkxSandbox
from vth.community_equitysi.okx_sandbox._okx import testing


def test_the_connector_meets_the_contract() -> None:
    check_connector(OkxSandbox)


class TestContract(testing.ContractCase):
    """The core's contract suite on `okx-sandbox`, over the venue's stand-in."""

    connector_class = OkxSandbox

    @pytest.fixture
    def connector(self, config: ConnectorConfig, mock: testing.OkxMock) -> Iterator[Connector]:
        http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
        yield OkxSandbox(config, http=http, clock=mock.client_clock)
        asyncio.run(http.aclose())
