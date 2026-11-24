"""Parsing of DNSE OpenAPI payloads into the core models.

DNSE sends numbers as JSON numbers. ``loads`` parses every fraction straight into ``Decimal``
(never through ``float``) and every integer as ``int``; ``dec`` turns either into ``Decimal``.
Venue identifiers (order ids, sub-account ids, codes) stay strings.

Units (NOTES.md "Field mapping"): trading endpoints (orders, executions, ppse, balances,
positions) speak VND; market-data endpoints (``/price/{symbol}/secdef``) speak thousands of VND,
so a secdef price is multiplied by ``MARKET_DATA_PRICE_SCALE``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from vector_trading.connectors.models import (  # type: ignore[import-untyped, unused-ignore]
    Fill,
    Instrument,
    OrderState,
    OrderStatus,
    OrderType,
    Position,
    Side,
)

__all__ = [
    "LOT_SIZE",
    "MARKETS",
    "MARKET_DATA_PRICE_SCALE",
    "ORDER_STATUSES",
    "TICK_SIZE",
    "Band",
    "TradingSession",
    "dec",
    "fill_id",
    "instrument",
    "is_open",
    "loads",
    "order_side",
    "order_state",
    "parse_fills",
    "parse_time",
    "position",
]

#: ``marketId`` of the three cash-equity exchanges -> the normalized market name.
MARKETS: dict[str, str] = {"STO": "hose", "STX": "hnx", "UPX": "upcom"}

#: Round lot on the G1 (round-lot) board of all three exchanges.
LOT_SIZE = Decimal("100")

#: The coarsest price step of every HOSE tier (10 / 50 / 100 VND) and the HNX/UPCoM step
#: (100 VND). A multiple of it is valid at any price, so the local check never passes an
#: off-tick price; finer HOSE prices below 50,000 VND are refused locally (NOTES.md).
TICK_SIZE = Decimal("100")

#: HOSE caps one order at 500,000 shares. HNX/UPCoM caps are not in the pinned source, so they
#: carry 0 ("no local cap") and the venue enforces its own.
MAX_QTY: dict[str, Decimal] = {
    "hose": Decimal("500000"),
    "hnx": Decimal("0"),
    "upcom": Decimal("0"),
}

#: secdef prices are quoted in thousands of VND; orders are in VND.
MARKET_DATA_PRICE_SCALE = Decimal("1000")

#: DNSE ``orderStatus`` words of NORMAL orders -> the normalized status. Anything else is UNKNOWN.
#: ``PendingReplace`` and ``PendingCancel`` stay UNKNOWN: the order may still fill, so it stays
#: visible in ``open_orders`` for reconciliation instead of being guessed.
ORDER_STATUSES: dict[str, OrderStatus] = {
    "Pending": OrderStatus.PENDING,
    "PendingNew": OrderStatus.PENDING,
    "New": OrderStatus.NEW,
    "PartiallyFilled": OrderStatus.PARTIALLY_FILLED,
    "Filled": OrderStatus.FILLED,
    "Canceled": OrderStatus.CANCELED,
    "Cancelled": OrderStatus.CANCELED,
    "Rejected": OrderStatus.REJECTED,
    "Expired": OrderStatus.EXPIRED,
    "DoneForDay": OrderStatus.EXPIRED,
    "PendingReplace": OrderStatus.UNKNOWN,
    "PendingCancel": OrderStatus.UNKNOWN,
}

_OPEN = (
    OrderStatus.PENDING,
    OrderStatus.NEW,
    OrderStatus.PARTIALLY_FILLED,
    OrderStatus.UNKNOWN,
)
_SIDES = {"NB": Side.BUY, "NS": Side.SELL}
#: ``orderType`` words with a normalized limit/market meaning. ``ATO``/``ATC`` (session
#: auctions) and anything else have no core equivalent: they keep LIMIT as the safe normalized
#: value and put the raw word in ``reject_reason`` instead of being silently treated as a
#: venue-known limit order.
_LIMIT_ORDER_TYPES = {"LO", "PLO"}
_MARKET_ORDER_TYPES = {"MOK", "MAK", "MTL"}


def loads(text: str | bytes) -> Any:
    """Decode a DNSE body; fractions become ``Decimal``, never ``float``."""
    return json.loads(text, parse_float=Decimal)


def dec(value: Any, name: str) -> Decimal:
    """A venue number as ``Decimal``: from ``int``, ``Decimal`` or a numeric string."""
    if isinstance(value, bool) or value is None:
        raise ValueError(f"DNSE field '{name}' is not a number.")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str) and value.strip():
        return Decimal(value.strip())
    raise ValueError(f"DNSE field '{name}' is not a number.")


def parse_time(value: Any) -> datetime:
    """``2026-03-24T03:15:22.226297778Z`` (nanoseconds allowed) as aware UTC."""
    if not isinstance(value, str) or not value:
        raise ValueError("DNSE timestamp is missing.")
    text = value.strip().replace("Z", "+00:00")
    head, sep, tail = text.partition(".")
    if sep:
        # The fraction starts with digits; the zone follows it (+00:00, +07:00 or empty).
        match = re.match(r"(\d+)(.*)", tail)
        if match is not None:
            digits, zone = match.groups()
            text = f"{head}.{digits[:6].ljust(6, '0')}{zone}"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def order_side(raw: Any) -> Side:
    """``NB``/``NS`` -> BUY/SELL."""
    side = _SIDES.get(str(raw))
    if side is None:
        raise ValueError("DNSE order side is neither NB nor NS.")
    return side


def is_open(status: OrderStatus) -> bool:
    """Whether ``open_orders`` must return an order in this status."""
    return status in _OPEN


@dataclass(frozen=True)
class Band:
    """The day's price band of one symbol from ``secdef``, in VND."""

    symbol: str
    floor: Decimal
    ceiling: Decimal
    reference: Decimal
    halted: bool

    @classmethod
    def from_secdef(cls, symbol: str, payload: Any) -> Band | None:
        """The round-lot (G1) row of a secdef response; ``None`` when there is none."""
        rows = payload if isinstance(payload, list) else [payload]
        for row in rows:
            if not isinstance(row, dict) or row.get("symbol") != symbol:
                continue
            if row.get("boardId") not in (None, "G1"):
                continue
            halted = row.get("securityStatus") == "HALT" or (
                row.get("symbolTradingSanctionStatusCode") in ("SUS", "DTL")
            )
            floor, ceiling, reference = (
                row.get("floorPrice"),
                row.get("ceilingPrice"),
                row.get("basicPrice"),
            )
            if floor is None or ceiling is None or reference is None:
                return None
            return cls(
                symbol=symbol,
                floor=dec(floor, "floorPrice") * MARKET_DATA_PRICE_SCALE,
                ceiling=dec(ceiling, "ceilingPrice") * MARKET_DATA_PRICE_SCALE,
                reference=dec(reference, "basicPrice") * MARKET_DATA_PRICE_SCALE,
                halted=halted,
            )
        return None

    def contains(self, price: Decimal) -> bool:
        """Whether ``price`` lies inside ``[floor, ceiling]``."""
        return self.floor <= price <= self.ceiling


class TradingSession:
    """The minted ``tradingToken`` and its expiry. The value never reaches a repr or a log."""

    __slots__ = ("_token", "expires_at")

    def __init__(self, token: str, expires_at: datetime) -> None:
        self._token = token
        self.expires_at = expires_at

    def live(self, now: datetime) -> bool:
        """Whether the token is still inside its 8 h window."""
        return now < self.expires_at

    def header(self) -> dict[str, str]:
        """The ``trading-token`` header of a trading request."""
        return {"trading-token": self._token}

    def holds(self, text: str) -> bool:
        """Whether ``text`` contains the token or is a fragment of it.

        Used to keep venue messages and codes secret-free; a partial token is still a leak.
        """
        if not self._token or not text:
            return False
        return self._token in text or (len(text) >= 8 and text in self._token)

    def __repr__(self) -> str:
        return f"TradingSession(token=<redacted>, expires_at={self.expires_at.isoformat()})"

    __str__ = __repr__


def instrument(row: Any) -> Instrument | None:
    """One ``/market/instruments`` row; ``None`` unless it is a stock on HOSE, HNX or UPCoM."""
    if not isinstance(row, dict):
        return None
    market = MARKETS.get(str(row.get("marketId")))
    symbol = row.get("symbol")
    if market is None or row.get("securityGroupId") != "ST" or not isinstance(symbol, str):
        return None
    if not symbol.strip():
        return None
    return Instrument(
        symbol=symbol,
        base=symbol,
        quote="VND",
        kind="stock",
        market=market,
        tick_size=TICK_SIZE,
        step_size=LOT_SIZE,
        min_qty=LOT_SIZE,
        max_qty=MAX_QTY[market],
        min_notional=Decimal("0"),
    )


def position(row: Any) -> Position | None:
    """One STOCK position with the venue's mark; closed or empty positions are ``None``."""
    if not isinstance(row, dict) or row.get("status") == "CLOSED":
        return None
    if row.get("marketType") not in (None, "STOCK"):
        return None
    qty = dec(row.get("openQuantity", 0), "openQuantity")
    if qty == 0:
        return None
    if row.get("side") == "NS":
        qty = -qty
    raw_mark = row.get("marketPrice")
    mark: Decimal | None = None
    if raw_mark is not None:
        mark = dec(raw_mark, "marketPrice")
        if mark <= 0:
            mark = None
    return Position(
        symbol=str(row.get("symbol")),
        qty=qty,
        avg_price=dec(row.get("costPrice", 0), "costPrice"),
        market_price=mark,
        market_value=None if mark is None else qty * mark,
    )


def order_state(
    row: dict[str, Any],
    client_order_id: str,
    clean: Callable[[Any], str | None] | None = None,
) -> OrderState:
    """One NORMAL STOCK order from the order book, detail or cancel response.

    The core ``OrderType`` has no ``UNKNOWN`` member. An unrecognised DNSE ``orderType`` is
    normalized to ``LIMIT`` (the safest value: its price is kept and it is never assumed to
    have filled) and the raw word is written to ``reject_reason`` so the order stays visibly
    unresolved in ``open_orders`` instead of being silently relabelled. ``clean`` is the
    connector's secret scrubber: the final ``reject_reason`` (error text plus any raw type word)
    passes through it so no venue string reaches an error or a log unsanitized.
    """
    status = ORDER_STATUSES.get(str(row.get("orderStatus")), OrderStatus.UNKNOWN)
    average = dec(row.get("averagePrice", 0), "averagePrice")
    filled = dec(row.get("fillQuantity", 0), "fillQuantity")
    raw_type = str(row.get("orderType"))
    unknown_type: str | None = None
    if raw_type in _LIMIT_ORDER_TYPES:
        order_type = OrderType.LIMIT
    elif raw_type in _MARKET_ORDER_TYPES:
        order_type = OrderType.MARKET
    else:
        order_type = OrderType.LIMIT
        unknown_type = raw_type
    error = row.get("error")
    reason = str(error) if status is OrderStatus.REJECTED and error else None
    if unknown_type is not None:
        note = f"unrecognised DNSE orderType '{unknown_type}'"
        reason = note if reason is None else f"{note}; {reason}"
    if clean is not None:
        reason = clean(reason)
    return OrderState(
        client_order_id=client_order_id,
        venue_order_id=str(row.get("id")),
        symbol=str(row.get("symbol")),
        side=order_side(row.get("side")),
        type=order_type,
        qty=dec(row.get("quantity"), "quantity"),
        filled_qty=filled,
        avg_fill_price=average if filled > 0 and average > 0 else None,
        limit_price=dec(row["price"], "price") if order_type is OrderType.LIMIT else None,
        status=status,
        updated_at=parse_time(row.get("modifiedDate") or row.get("createdDate")),
        reject_reason=reason,
    )


def fill_id(venue_order_id: str, cumulative: Decimal) -> str:
    """A fill is identified by its order and the cumulative quantity it brought the order to."""
    return f"{venue_order_id}-{cumulative.normalize():f}"


def parse_fills(payload: dict[str, Any], client_order_id: str) -> list[Fill]:
    """The fills of one ``/executions/{orderId}`` answer: every report that added quantity."""
    venue_order_id = str(payload.get("id"))
    reports = payload.get("reports") or []
    fills: dict[str, Fill] = {}
    for report in reports:
        if not isinstance(report, dict):
            continue
        last = dec(report.get("lastQuantity", 0), "lastQuantity")
        if last <= 0:
            continue
        cumulative = dec(report.get("fillQuantity", 0), "fillQuantity")
        price = dec(report.get("lastPrice", 0), "lastPrice")
        rate = dec(report.get("feeRate", payload.get("feeRate", 0)), "feeRate")
        identifier = fill_id(venue_order_id, cumulative)
        fills[identifier] = Fill(
            fill_id=identifier,
            client_order_id=client_order_id,
            symbol=str(payload.get("symbol")),
            side=order_side(payload.get("side")),
            qty=last,
            price=price,
            fee=last * price * rate,
            fee_currency="VND",
            at=parse_time(report.get("modifiedDate") or report.get("createdDate")),
        )
    return list(fills.values())
