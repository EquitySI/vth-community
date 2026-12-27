"""The Bybit LIVE half's contract case over the mock and fixtures of ``_bybit``.

The flow, mapping, fixtures and mock are in ``_bybit``, a copy of ``shared/bybit`` of the repository
that ``make vendor`` writes (Spec 34, section 6); this module only points the contract suite at
:class:`BybitLive` with a ``LIVE`` config and a mock that answers only on the LIVE host. Every
behaviour runs unmodified from core; ``make_connector`` gives behaviour 22d a second connector on
such a mock, which has no route for a path with ``//``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any, cast

import httpx
import pytest
from vector_trading.connectors.base import Connector
from vector_trading.connectors.models import ConnectorConfig, Environment

from .._bybit.testing import (
    API_KEY,
    API_SECRET,
    MARKER,
    BybitMock,
    fixture,
)
from .._bybit.testing import (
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

    def make_connector(self, config: ConnectorConfig) -> Connector:
        """Behaviour 22d's second connector, on a mock of its own: no request leaves the process."""
        mock = live_mock()
        http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
        return cast("Connector", self.connector_class(config, http=http, clock=mock.client_clock))
