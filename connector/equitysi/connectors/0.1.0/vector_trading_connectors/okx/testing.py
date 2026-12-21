# ruff: noqa: S101  # a pytest helper module: its checks are asserts
"""The OKX LIVE half's contract case over core's mock and fixtures.

The flow, mapping, fixtures and mock are core's (Spec 34, section 6); this module only points the
contract suite at :class:`OkxLive` with a ``LIVE`` config. Behaviours 1, 22, 27 and 28 run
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
from vector_trading.connectors.venues.okx.testing import (
    API_KEY,
    API_SECRET,
    MARKER,
    PASSPHRASE,
    OkxMock,
    fixture,
)
from vector_trading.connectors.venues.okx.testing import ContractCase as CoreOkxContract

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

    def test_22d_base_url_is_normalized(  # type: ignore[override]
        self,
        connector: Connector,
        config: ConnectorConfig,
    ) -> None:
        """C9 with a live mock; the probe never opens a socket."""
        canonical = connector.resolve_base_url(config.environment)
        if canonical is None:
            pytest.skip("the connector resolves no base URL")
        assert not canonical.endswith("/")
        for suffix in ("/", "//"):
            dirty = replace(config, base_url=f"{canonical}{suffix}")
            probe = OkxMock(environment=Environment.LIVE)
            http = httpx.AsyncClient(
                base_url=canonical, transport=httpx.MockTransport(probe.handler)
            )
            variant = self.connector_class(dirty, http=http, clock=probe.client_clock)
            try:
                assert variant.resolve_base_url(config.environment) == canonical
                asyncio.run(self._exercise_every_request(variant))
            finally:
                asyncio.run(http.aclose())
