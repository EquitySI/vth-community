"""The Binance LIVE half's contract case over the mock and fixtures of ``_binance``.

The flow, mapping, fixtures and mock are in ``_binance``, a copy of ``shared/binance`` of the
repository that ``make vendor`` writes (Spec 34, section 6); this module only points the contract
suite at :class:`BinanceLive` with a ``LIVE`` config. Every behaviour runs unmodified from core;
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

from .._binance.testing import (
    API_KEY,
    API_SECRET,
    MARKER,
    BinanceMock,
    fixture,
)
from .._binance.testing import (
    ContractCase as CoreBinanceContract,
)
from .live import BinanceLive

__all__ = [
    "API_KEY",
    "API_SECRET",
    "MARKER",
    "BinanceMock",
    "ContractCase",
    "fixture",
]


class ContractCase(CoreBinanceContract):
    """The core contract suite over ``BinanceLive`` and the core ``BinanceMock``."""

    connector_class: type[Any] = BinanceLive

    @pytest.fixture
    def config(self) -> ConnectorConfig:
        # The same page size as the core half: three market fills need two pages.
        return ConnectorConfig(
            connector_id="binance",
            account="main",
            environment=Environment.LIVE,
            fields=self.credentials(),
            options={"fills_page_size": "2"},
        )

    @pytest.fixture
    def connector(self, config: ConnectorConfig, mock: BinanceMock) -> Iterator[BinanceLive]:
        http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
        yield BinanceLive(config, http=http, clock=mock.client_clock)
        asyncio.run(http.aclose())

    def make_connector(self, config: ConnectorConfig) -> Connector:
        """Behaviour 22d's second connector, on a mock of its own: no request leaves the process."""
        mock = BinanceMock()
        http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
        return cast("Connector", self.connector_class(config, http=http, clock=mock.client_clock))
