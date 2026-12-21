"""The touch a LIVE half inherits from core: declared, served and a read.

The endpoint, the mapping and the fixture are core's (Spec 34, section 6); a live half only
declares ``supports_quote`` and inherits ``quote()``. Without the declaration a LIVE
``best-bid-ask`` refuses ``EXEC_NO_QUOTE`` while the same venue's sandbox half serves a touch, a
packaging gap rather than a venue difference (Spec 35 C20). SSI publishes no touch and keeps its
flag false. Every request is replayed through core's mock; nothing opens a socket.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx
import pytest
from vector_trading.connectors.base import Connector
from vector_trading.connectors.models import ConnectorConfig, Environment, Quote

from vector_trading_connectors.binance.live import BinanceLive
from vector_trading_connectors.binance.testing import (
    API_KEY as BINANCE_KEY,
)
from vector_trading_connectors.binance.testing import (
    API_SECRET as BINANCE_SECRET,
)
from vector_trading_connectors.binance.testing import (
    BinanceMock,
)
from vector_trading_connectors.binance.testing import fixture as binance_fixture
from vector_trading_connectors.bybit.live import BybitLive
from vector_trading_connectors.bybit.testing import (
    API_KEY as BYBIT_KEY,
)
from vector_trading_connectors.bybit.testing import (
    API_SECRET as BYBIT_SECRET,
)
from vector_trading_connectors.bybit.testing import fixture as bybit_fixture
from vector_trading_connectors.bybit.testing import live_mock as bybit_live_mock
from vector_trading_connectors.dnse.live import DnseLive
from vector_trading_connectors.dnse.testing import (
    API_KEY as DNSE_KEY,
)
from vector_trading_connectors.dnse.testing import (
    API_SECRET as DNSE_SECRET,
)
from vector_trading_connectors.dnse.testing import (
    DnseMock,
)
from vector_trading_connectors.dnse.testing import fixture as dnse_fixture
from vector_trading_connectors.okx.live import OkxLive
from vector_trading_connectors.okx.testing import (
    API_KEY as OKX_KEY,
)
from vector_trading_connectors.okx.testing import (
    API_SECRET as OKX_SECRET,
)
from vector_trading_connectors.okx.testing import (
    PASSPHRASE,
    OkxMock,
)
from vector_trading_connectors.okx.testing import fixture as okx_fixture
from vector_trading_connectors.ssi import SsiConnector

#: ``(bid, ask, bid_size, ask_size)`` as the venue's own fixture publishes them.
Touch = tuple[Decimal, Decimal, Decimal, Decimal]


def _config(venue: str, fields: dict[str, str]) -> ConnectorConfig:
    return ConnectorConfig(
        connector_id=venue,
        account="main",
        environment=Environment.LIVE,
        fields=fields,
    )


def _binance() -> tuple[Connector, Any, httpx.AsyncClient]:
    mock = BinanceMock()
    http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
    connector = BinanceLive(
        _config("binance", {"api_key": BINANCE_KEY, "api_secret": BINANCE_SECRET}),
        http=http,
        clock=mock.client_clock,
    )
    return connector, mock, http


def _okx() -> tuple[Connector, Any, httpx.AsyncClient]:
    mock = OkxMock(environment=Environment.LIVE)  # a LIVE request must carry no demo marker
    http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
    connector = OkxLive(
        _config(
            "okx",
            {"api_key": OKX_KEY, "api_secret": OKX_SECRET, "passphrase": PASSPHRASE},
        ),
        http=http,
        clock=mock.client_clock,
    )
    return connector, mock, http


def _dnse() -> tuple[Connector, Any, httpx.AsyncClient]:
    mock = DnseMock()
    canonical = DnseLive.base_urls[Environment.LIVE]
    http = httpx.AsyncClient(base_url=canonical, transport=httpx.MockTransport(mock.handler))
    connector = DnseLive(
        _config("dnse", {"api_key": DNSE_KEY, "api_secret": DNSE_SECRET}),
        http=http,
        clock=mock.clock,
    )
    return connector, mock, http


def _bybit() -> tuple[Connector, Any, httpx.AsyncClient]:
    mock = bybit_live_mock()  # answers only as api.bybit.com
    http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
    connector = BybitLive(
        _config("bybit", {"api_key": BYBIT_KEY, "api_secret": BYBIT_SECRET}),
        http=http,
        clock=mock.client_clock,
    )
    return connector, mock, http


def _binance_touch() -> Touch:
    body = binance_fixture("book_ticker")["response"]["body"]
    return (
        Decimal(str(body["bidPrice"])),
        Decimal(str(body["askPrice"])),
        Decimal(str(body["bidQty"])),
        Decimal(str(body["askQty"])),
    )


def _okx_touch() -> Touch:
    row = okx_fixture("ticker")["response"]["body"]["data"][0]
    return (
        Decimal(str(row["bidPx"])),
        Decimal(str(row["askPx"])),
        Decimal(str(row["bidSz"])),
        Decimal(str(row["askSz"])),
    )


def _bybit_touch() -> Touch:
    row = bybit_fixture("tickers")["response"]["body"]["result"]["list"][0]
    return (
        Decimal(str(row["bid1Price"])),
        Decimal(str(row["ask1Price"])),
        Decimal(str(row["bid1Size"])),
        Decimal(str(row["ask1Size"])),
    )


def _dnse_touch() -> Touch:
    # The fixture publishes market-data prices in thousands of VND (core's DNSE NOTES); the touch
    # is the highest bid and the lowest offer with the size at that level.
    row = dnse_fixture("quotes_latest")["response"]["body"]["quotes"][0]
    bid = max(row["bid"], key=lambda level: Decimal(str(level["price"])))
    offer = min(row["offer"], key=lambda level: Decimal(str(level["price"])))
    scale = Decimal(1000)
    return (
        Decimal(str(bid["price"])) * scale,
        Decimal(str(offer["price"])) * scale,
        Decimal(str(bid["quantity"])),
        Decimal(str(offer["quantity"])),
    )


@dataclass(frozen=True)
class Case:
    venue: str
    cls: type[Connector]
    symbol: str
    build: Callable[[], tuple[Connector, Any, httpx.AsyncClient]]
    touch: Callable[[], Touch]


CASES = (
    Case("binance", BinanceLive, "BTCUSDT", _binance, _binance_touch),
    Case("okx", OkxLive, "BTC-USDT", _okx, _okx_touch),
    Case("dnse", DnseLive, "ACB", _dnse, _dnse_touch),
    Case("bybit", BybitLive, "BTCUSDT", _bybit, _bybit_touch),
)


@pytest.mark.parametrize("case", CASES, ids=[case.venue for case in CASES])
def test_live_quote_declares_and_serves_the_core_fixture(case: Case) -> None:
    assert case.cls.capabilities.supports_quote is True
    assert "quote" not in vars(case.cls), (
        "the touch is core's method; a live half must not define it"
    )

    async def body() -> None:
        connector, mock, http = case.build()
        try:
            assert connector.capabilities.supports_quote is True
            await connector.connect()
            writes = mock.writes
            quote = await connector.quote(case.symbol)
            assert isinstance(quote, Quote)
            assert quote.symbol == case.symbol
            assert (quote.bid, quote.ask, quote.bid_size, quote.ask_size) == case.touch()
            assert mock.writes == writes == 0, "a touch is a read; it must not count a venue write"
        finally:
            await http.aclose()

    asyncio.run(body())


def test_live_quote_stays_false_for_ssi() -> None:
    """FastConnect Trading publishes no touch (``ssi/NOTES.md``); a copy-paste must not add one."""
    assert SsiConnector.capabilities.supports_quote is False
    assert "quote" not in vars(SsiConnector)
