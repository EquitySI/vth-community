# ruff: noqa: S101  # a pytest helper module: its checks are asserts
"""The Binance LIVE half's contract case over core's mock and fixtures.

The flow, mapping, fixtures and mock are core's (Spec 34, section 6); this module only points the
contract suite at :class:`BinanceLive` with a ``LIVE`` config. Behaviours 1, 22, 27 and 28 run
unmodified from core; only the base-URL probe is overridden to keep a mock transport.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import httpx
import pytest
from vector_trading.connectors.base import Connector
from vector_trading.connectors.models import ConnectorConfig, Environment
from vector_trading.connectors.venues.binance.testing import (
    API_KEY,
    API_SECRET,
    MARKER,
    BinanceMock,
    fixture,
)
from vector_trading.connectors.venues.binance.testing import (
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

    def test_22d_base_url_is_normalized(  # type: ignore[override]
        self,
        connector: Connector,
        config: ConnectorConfig,
    ) -> None:
        """C9 with the mock transport; the probe never opens a socket."""
        canonical = connector.resolve_base_url(config.environment)
        if canonical is None:
            pytest.skip("the connector resolves no base URL")
        assert not canonical.endswith("/")
        for suffix in ("/", "//"):
            dirty = replace(config, base_url=f"{canonical}{suffix}")
            probe = BinanceMock()
            http = httpx.AsyncClient(
                base_url=canonical, transport=httpx.MockTransport(probe.handler)
            )
            variant = self.connector_class(dirty, http=http, clock=probe.client_clock)
            try:
                assert variant.resolve_base_url(config.environment) == canonical
                asyncio.run(self._exercise_every_request(variant))
            finally:
                asyncio.run(http.aclose())
