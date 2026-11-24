"""Parsing of Binance spot payloads into the core connector models.

Binance sends every price, quantity and balance as a JSON string. The client parses the body with
``parse_float=Decimal``, so even a bare JSON number reaches ``dec()`` as a ``Decimal`` and never as
a ``float``. Nothing here decides whether an order is allowed (core, C7); it only maps.
"""

from __future__ import annotations

import base64
import hashlib
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from vector_trading.connectors.models import (
    Fill,
    Instrument,
    OrderState,
    OrderStatus,
    OrderType,
    Side,
    TimeInForce,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

__all__ = [
    "STATUS_MAP",
    "dec",
    "map_status",
    "ms_to_dt",
    "parse_fill",
    "parse_instrument",
    "parse_order_state",
    "plain",
    "venue_client_order_id",
]

#: Binance order status word -> normalized status. A word not listed here is ``UNKNOWN``.
#: ``PENDING_CANCEL`` is documented as unused; it is ambiguous, so it stays ``UNKNOWN``.
STATUS_MAP: dict[str, OrderStatus] = {
    "NEW": OrderStatus.NEW,
    "PENDING_NEW": OrderStatus.PENDING,
    "PARTIALLY_FILLED": OrderStatus.PARTIALLY_FILLED,
    "FILLED": OrderStatus.FILLED,
    "CANCELED": OrderStatus.CANCELED,
    "PENDING_CANCEL": OrderStatus.UNKNOWN,
    "REJECTED": OrderStatus.REJECTED,
    "EXPIRED": OrderStatus.EXPIRED,
    "EXPIRED_IN_MATCH": OrderStatus.EXPIRED,
}

#: Core ``TimeInForce`` -> Binance ``timeInForce``. Spot has no day order: ``DAY`` is sent as
#: ``GTC`` and the ack carries a warning (see NOTES.md).
TIF_MAP: dict[TimeInForce, str] = {
    TimeInForce.GTC: "GTC",
    TimeInForce.IOC: "IOC",
    TimeInForce.FOK: "FOK",
    TimeInForce.DAY: "GTC",
}

_ID_AS_IS = re.compile(r"^[A-Za-z0-9_-]{1,36}$")
_DIGEST_LENGTH = 32


def venue_client_order_id(client_order_id: str) -> str:
    """Deterministic ``newClientOrderId`` for a core ``client_order_id``.

    An id that already fits ``[A-Za-z0-9_-]{1,36}`` is sent as is. Any other id becomes the first
    32 characters of the unpadded base32 of its SHA-256, so a retry after a crash derives the same
    value and Binance sees the same order.
    """
    if _ID_AS_IS.fullmatch(client_order_id):
        return client_order_id
    digest = hashlib.sha256(client_order_id.encode("utf-8")).digest()
    return base64.b32encode(digest).decode("ascii").rstrip("=")[:_DIGEST_LENGTH]


def dec(value: Any, name: str = "value") -> Decimal:
    """A ``Decimal`` from a venue string, int or ``Decimal``; a ``float`` is refused."""
    if isinstance(value, Decimal):
        return value
    if value is None or isinstance(value, (bool, float)):
        raise ValueError(f"{name}: expected a decimal string, got {type(value).__name__}")
    try:
        return Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"{name}: not a decimal") from exc


def plain(value: Decimal) -> str:
    """A ``Decimal`` as a plain decimal string for a request (never an exponent)."""
    return format(value.normalize(), "f")


def ms_to_dt(millis: Any) -> datetime:
    """Binance epoch milliseconds -> aware UTC datetime."""
    whole = int(millis)
    return datetime.fromtimestamp(whole // 1000, UTC) + timedelta(milliseconds=whole % 1000)


def map_status(raw: object) -> OrderStatus:
    """Normalize a Binance order status; anything unlisted is ``UNKNOWN``, never guessed."""
    return STATUS_MAP.get(str(raw), OrderStatus.UNKNOWN)


def _filters(symbol: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {str(item.get("filterType")): item for item in symbol.get("filters", [])}


def parse_instrument(symbol: Mapping[str, Any]) -> Instrument | None:
    """One ``exchangeInfo`` symbol as an ``Instrument``; ``None`` when it cannot be normalized.

    Only ``TRADING`` symbols are kept. ``tickSize`` or ``stepSize`` of 0 means the venue disabled
    that rule, and a core instrument needs both greater than 0, so such a symbol is skipped.
    ``min_notional`` is ``NOTIONAL.minNotional``, else ``MIN_NOTIONAL.minNotional``, else 0.
    """
    if symbol.get("status") != "TRADING" or symbol.get("isSpotTradingAllowed") is False:
        return None
    filters = _filters(symbol)
    price = filters.get("PRICE_FILTER")
    lot = filters.get("LOT_SIZE")
    if price is None or lot is None:
        return None
    tick = dec(price.get("tickSize"), "tickSize")
    step = dec(lot.get("stepSize"), "stepSize")
    if tick <= 0 or step <= 0:
        return None
    notional = filters.get("NOTIONAL") or filters.get("MIN_NOTIONAL")
    min_notional = dec(notional.get("minNotional"), "minNotional") if notional else Decimal(0)
    return Instrument(
        symbol=str(symbol["symbol"]),
        base=str(symbol["baseAsset"]),
        quote=str(symbol["quoteAsset"]),
        kind="spot",
        market="spot",
        tick_size=tick,
        step_size=step,
        min_qty=dec(lot.get("minQty"), "minQty"),
        max_qty=dec(lot.get("maxQty"), "maxQty"),
        min_notional=min_notional,
    )


def parse_order_state(
    payload: Mapping[str, Any], resolve_id: Callable[[str], str] | None = None
) -> OrderState:
    """One order object (``openOrders`` or ``order``) as an ``OrderState``.

    ``resolve_id`` maps the venue ``clientOrderId`` back to the core ``client_order_id`` when the
    session knows it; otherwise the venue id is reported as is.
    """
    venue_cid = str(payload["clientOrderId"])
    quantity = dec(payload["origQty"], "origQty")
    executed = dec(payload["executedQty"], "executedQty")
    quote_spent = dec(payload.get("cummulativeQuoteQty", "0"), "cummulativeQuoteQty")
    average = quote_spent / executed if executed > 0 and quote_spent >= 0 else None
    raw_type = str(payload.get("type", ""))
    price = dec(payload.get("price", "0"), "price")
    limit_like = "LIMIT" in raw_type
    return OrderState(
        client_order_id=resolve_id(venue_cid) if resolve_id else venue_cid,
        venue_order_id=str(payload["orderId"]),
        symbol=str(payload["symbol"]),
        side=Side(str(payload["side"])),
        type=OrderType.LIMIT if limit_like else OrderType.MARKET,
        qty=quantity,
        filled_qty=executed,
        avg_fill_price=average,
        limit_price=price if limit_like and price > 0 else None,
        status=map_status(payload.get("status")),
        updated_at=ms_to_dt(payload.get("updateTime", payload.get("transactTime", 0))),
    )


def parse_fill(trade: Mapping[str, Any], client_order_id: str) -> Fill:
    """One ``myTrades`` row as a ``Fill``. The fill id is ``<symbol>:<trade id>`` (unique)."""
    symbol = str(trade["symbol"])
    return Fill(
        fill_id=f"{symbol}:{trade['id']}",
        client_order_id=client_order_id,
        symbol=symbol,
        side=Side.BUY if trade["isBuyer"] else Side.SELL,
        qty=dec(trade["qty"], "qty"),
        price=dec(trade["price"], "price"),
        fee=dec(trade["commission"], "commission"),
        fee_currency=str(trade["commissionAsset"]),
        at=ms_to_dt(trade["time"]),
    )
