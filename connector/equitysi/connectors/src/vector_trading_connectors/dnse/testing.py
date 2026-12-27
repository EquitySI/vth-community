"""The DNSE LIVE half's contract case over the mock and fixtures of ``_dnse``.

The flow, mapping, fixtures and mock are in ``_dnse``, a copy of ``shared/dnse`` of the repository
that ``make vendor`` writes (Spec 34, section 6); this module only points the contract suite at
:class:`DnseLive` with a ``LIVE`` config. Behaviours 1, 22, 27 and 28 run unmodified from core,
including its offline base-URL probe.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from vector_trading.connectors.models import ConnectorConfig, Environment

from .._dnse.testing import (
    ACCOUNT_NO,
    API_KEY,
    API_SECRET,
    MARKER,
    OTP_CODE,
    TOKEN,
    DnseMock,
    MockClock,
    fixture,
)
from .._dnse.testing import (
    ContractCase as CoreDnseContract,
)
from .live import DnseLive

__all__ = [
    "ACCOUNT_NO",
    "API_KEY",
    "API_SECRET",
    "MARKER",
    "OTP_CODE",
    "TOKEN",
    "ContractCase",
    "DnseMock",
    "fixture",
]


class ContractCase(CoreDnseContract):
    """The core contract suite over ``DnseLive`` and the core ``DnseMock``."""

    connector_class: type[Any] = DnseLive
    _contract_mock: DnseMock

    @pytest.fixture
    def config(self) -> ConnectorConfig:
        return ConnectorConfig(
            connector_id="dnse",
            account="main",
            environment=Environment.LIVE,
            fields=self.credentials(),
            options={"fills_page_size": "2"},
        )

    @pytest.fixture
    def connector(
        self, config: ConnectorConfig, mock: DnseMock, clock: MockClock
    ) -> Iterator[DnseLive]:
        self._contract_mock = mock
        canonical = DnseLive.base_urls[Environment.LIVE]
        http = httpx.AsyncClient(
            base_url=canonical,
            transport=httpx.MockTransport(mock.handler),
        )
        connector = DnseLive(config, http=http, clock=clock)
        mock.attach(connector)
        yield connector
        asyncio.run(http.aclose())
