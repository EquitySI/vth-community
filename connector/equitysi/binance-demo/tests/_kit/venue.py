"""A venue as the sandbox proof reads it: its one host, the caps of the order and its requests."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from vector_trading.connectors.base import Connector
from vector_trading.connectors.models import TimeInForce


@dataclass(frozen=True)
class Wire:
    """A venue's order requests: written here, apart from the connector, as the fence reads them."""

    create: tuple[str, str]
    cancel: tuple[str, str]
    #: Every order endpoint, as a masked path; a repeated id must reach none.
    orders: str
    #: Where a create request carries the order: ``query`` or ``json``.
    carrier: str
    #: The keys of symbol, side, type, price and quantity, then the words for BUY and LIMIT.
    keys: tuple[str, str, str, str, str]
    words: tuple[str, str]
    #: Writes of the sign-in, each allowed once.
    sign_in: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Venue:
    connector: type[Connector]
    host: str
    symbol: str
    currency: str
    #: The account's own caps: the service refuses a larger order.
    max_value: Decimal
    aim_value: Decimal
    distance: Decimal
    tif: TimeInForce
    wire: Wire
    marker: Mapping[str, str] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.connector.id.removesuffix("-sandbox").upper()


def crypto(connector: type[Connector], host: str, symbol: str, wire: Wire, **extra: Any) -> Venue:
    return Venue(
        connector,
        host,
        symbol,
        "USDT",
        max_value=Decimal("100"),
        aim_value=Decimal("10"),
        distance=Decimal("0.20"),
        tif=TimeInForce.GTC,
        wire=wire,
        **extra,
    )
