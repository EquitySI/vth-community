# ruff: noqa: S101  # a pytest helper module: its checks are asserts
"""The Bybit LIVE half's contract case over core's mock and fixtures.

The flow, mapping, fixtures and mock are core's (Spec 34, section 6); this module only points the
contract suite at :class:`BybitLive` with a ``LIVE`` config and a mock that answers only on the
LIVE host. Behaviours 1, 22, 27 and 28 run unmodified from core; only the base-URL probe is
overridden, because core's asserts the demo URL and this one keeps a mock transport.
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
from vector_trading.connectors.venues.bybit.testing import (
    API_KEY,
    API_SECRET,
    MARKER,
    BybitMock,
    fixture,
)
from vector_trading.connectors.venues.bybit.testing import (
    ContractCase as CoreBybitContract,
)

from .live import BybitLive

__all__ = [
    "API_KEY",
    "API_SECRET",
    "MARKER",
    "BybitMock",
    "ContractCase",
    "fixture",
]


def live_mock() -> BybitMock:
    """Core's mock answering as ``api.bybit.com``: any other host gets a refusal."""
    return BybitMock(environment=Environment.LIVE)


class ContractCase(CoreBybitContract):
    """The core contract suite over ``BybitLive`` and the core ``BybitMock`` in LIVE."""

    connector_class: type[Any] = BybitLive

    @pytest.fixture
    def mock(self) -> BybitMock:
        return live_mock()

    @pytest.fixture
    def config(self) -> ConnectorConfig:
        # The same page size as the core half: three market fills need two pages.
        return ConnectorConfig(
            connector_id="bybit",
            account="main",
            environment=Environment.LIVE,
            fields=self.credentials(),
            options={"fills_page_size": "2"},
        )

    @pytest.fixture
    def connector(self, config: ConnectorConfig, mock: BybitMock) -> Iterator[BybitLive]:
        http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
        yield BybitLive(config, http=http, clock=mock.client_clock)
        asyncio.run(http.aclose())

    def test_22d_base_url_is_normalized(  # type: ignore[override]
        self,
        connector: Connector,
        config: ConnectorConfig,
    ) -> None:
        """C9 with the mock transport; the probe never opens a socket."""
        canonical = connector.resolve_base_url(config.environment)
        assert canonical == "https://api.bybit.com"
        for suffix in ("/", "//"):
            dirty = replace(config, base_url=f"{canonical}{suffix}")
            probe = live_mock()
            http = httpx.AsyncClient(transport=httpx.MockTransport(probe.handler))
            variant = self.connector_class(dirty, http=http, clock=probe.client_clock)
            try:
                assert variant.resolve_base_url(config.environment) == canonical
                asyncio.run(self._exercise_every_request(variant))
                assert probe.requests, "the probe must exercise the mock"
                assert all("//v5" not in item.path for item in probe.requests)
                assert set(probe.hosts) == {"api.bybit.com"}
            finally:
                asyncio.run(http.aclose())
