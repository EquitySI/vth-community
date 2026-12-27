"""The OKX LIVE half's contract case over the mock and fixtures of ``_okx``.

The flow, mapping, fixtures and mock are in ``_okx``, a copy of ``shared/okx`` of the repository
that ``make vendor`` writes (Spec 34, section 6); this module only points the contract suite at
:class:`OkxLive` with a ``LIVE`` config. Every behaviour runs unmodified from core;
``make_connector`` gives behaviour 22d a second connector on a mock.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any, cast

import httpx
import pytest
from vector_trading.connectors.base import Connector
from vector_trading.connectors.models import ConnectorConfig, Environment

from .._okx.testing import (
    API_KEY,
    API_SECRET,
    MARKER,
    PASSPHRASE,
    OkxMock,
    fixture,
)
from .._okx.testing import ContractCase as CoreOkxContract
from .live import OkxLive

__all__ = [
    "API_KEY",
    "API_SECRET",
    "MARKER",
    "PASSPHRASE",
    "ContractCase",
    "OkxMock",
    "fixture",
]


class ContractCase(CoreOkxContract):
    """The core contract suite over ``OkxLive`` and the core ``OkxMock``."""

    connector_class: type[Any] = OkxLive

    @pytest.fixture
    def mock(self) -> OkxMock:
        # The mock rejects a request that carries the demo marker in LIVE, which is the probe.
        return OkxMock(environment=Environment.LIVE)

    @pytest.fixture
    def config(self) -> ConnectorConfig:
        return ConnectorConfig(
            connector_id="okx",
            account="main",
            environment=Environment.LIVE,
            fields=self.credentials(),
            options={"fills_page_size": "2"},
        )

    @pytest.fixture
    def connector(self, config: ConnectorConfig, mock: OkxMock) -> Iterator[OkxLive]:
        http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
        yield OkxLive(config, http=http, clock=mock.client_clock)
        asyncio.run(http.aclose())

    def make_connector(self, config: ConnectorConfig) -> Connector:
        """Behaviour 22d's second connector, on a mock of its own: no request leaves the process."""
        mock = OkxMock(environment=Environment.LIVE)
        http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
        return cast("Connector", self.connector_class(config, http=http, clock=mock.client_clock))
