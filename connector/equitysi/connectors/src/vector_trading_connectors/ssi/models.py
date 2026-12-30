"""SSI FastConnect payload parsing into the core connector models.

The cash Trading API returns ``{"message", "status", "data"}`` with camelCase fields and JSON
numbers; the client parses those numbers with ``parse_float=Decimal`` so a value never passes
through ``float``. Everything here is a pure function: venue word -> normalized value.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Final

from vector_trading.connectors.models import (
    Instrument,
    OrderState,
    OrderStatus,
    OrderType,
    Position,
    Side,
)

__all__ = [
    "EXCHANGES",
    "OPEN_STATUSES",
    "STATUS_MAP",
    "ExchangeRule",
    "SymbolsError",
    "exchange_rule",
    "instrument",
    "map_status",
    "ms_datetime",
    "number",
    "parse_account_number",
    "parse_order_state",
    "parse_positions",
    "parse_symbols",
    "price_tick",
    "token_expiry",
]

EXCHANGES: Final = ("hose", "hnx", "upcom")

#: SSI ``orderStatus`` word -> normalized status (SSI OrderStatus data map, pinned in NOTES.md).
STATUS_MAP: Final[dict[str, OrderStatus]] = {
    "WA": OrderStatus.PENDING,  # waiting approval
    "RS": OrderStatus.PENDING,  # ready to send to the exchange
    "SD": OrderStatus.NEW,  # sent to the exchange
    "QU": OrderStatus.NEW,  # queue in the exchange (SSI writes "Qu")
    "PF": OrderStatus.PARTIALLY_FILLED,
    "FF": OrderStatus.FILLED,
    "FFPC": OrderStatus.FILLED,  # filled, remainder cancelled
    "WM": OrderStatus.NEW,  # waiting modify: the live order keeps its old terms
    "WC": OrderStatus.NEW,  # waiting cancel: still live until CL
    "CL": OrderStatus.CANCELED,
    "RJ": OrderStatus.REJECTED,
    "EX": OrderStatus.EXPIRED,
    "SOR": OrderStatus.PENDING,  # stop order ready, not activated
    "SOS": OrderStatus.NEW,  # stop order sent and active
    "IAV": OrderStatus.PENDING,  # pre-session order
    "SOI": OrderStatus.PENDING,  # pre-session stop order
}

OPEN_STATUSES: Final = frozenset(
    {
        OrderStatus.PENDING,
        OrderStatus.NEW,
        OrderStatus.PARTIALLY_FILLED,
        OrderStatus.UNKNOWN,
    }
)

_SYMBOL = re.compile(r"^[A-Z][A-Z0-9]{1,9}$")
#: An account number typed by a person: letters, digits and ``-``, with a digit in it. So a sign, a
#: fraction, ``NaN`` and a word are none.
_ACCOUNT_NUMBER = re.compile(r"(?=.*[0-9])[A-Za-z0-9][A-Za-z0-9-]{0,31}")


@dataclass(frozen=True)
class ExchangeRule:
    """One exchange's order rules; ``band`` is documented but not representable in Constraints."""

    exchange: str
    tick_size: Decimal
    lot_size: Decimal
    max_qty: Decimal
    min_notional: Decimal
    price_band: str
    source: str


#: Static rules (see NOTES.md for the citations): HOSE reports its finest tick because Instrument
#: carries one tick and the venue applies three bands by price.
_RULES: Final[dict[str, ExchangeRule]] = {
    "hose": ExchangeRule(
        exchange="hose",
        tick_size=Decimal("10"),
        lot_size=Decimal("100"),
        max_qty=Decimal("500000"),
        min_notional=Decimal("0"),
        price_band="+/-7%",
        source="HOSE trading rules; core profile vn_stock_hose",
    ),
    "hnx": ExchangeRule(
        exchange="hnx",
        tick_size=Decimal("100"),
        lot_size=Decimal("100"),
        max_qty=Decimal("500000"),
        min_notional=Decimal("0"),
        price_band="+/-10%",
        source="HNX trading rules; core profile vn_stock_hnx",
    ),
    "upcom": ExchangeRule(
        exchange="upcom",
        tick_size=Decimal("100"),
        lot_size=Decimal("100"),
        max_qty=Decimal("500000"),
        min_notional=Decimal("0"),
        price_band="+/-15%",
        source="HNX/UPCOM trading rules; core profile vn_stock_upcom",
    ),
}


def exchange_rule(exchange: str) -> ExchangeRule:
    """The rules of one exchange; the caller has validated the name."""
    return _RULES[exchange]


#: HOSE's tick changes with the price; the core Instrument carries one tick, so the connector
#: reports the finest (10) and enforces the band here. ACBS/HOSE rule table: <10,000 -> 10,
#: 10,000..49,950 -> 50, >=50,000 -> 100.
_HOSE_TICK = (
    (Decimal("10000"), Decimal("10")),
    (Decimal("50000"), Decimal("50")),
)


def price_tick(exchange: str, price: Decimal) -> Decimal:
    """The venue tick for ``price`` on ``exchange``; HOSE is tiered, HNX/UPCOM are flat."""
    if exchange != "hose":
        return exchange_rule(exchange).tick_size
    for boundary, tick in _HOSE_TICK:
        if price < boundary:
            return tick
    return Decimal("100")


class SymbolsError(ValueError):
    """A malformed ``symbols`` list; ``entry`` is the place of the wrong one, from 1."""

    def __init__(self, message: str, entry: int) -> None:
        super().__init__(message)
        self.entry = entry


def parse_account_number(raw: str) -> str:
    """The account number in ``raw``; ``ValueError``, which repeats no value, for anything else."""
    number = raw.strip()
    if _ACCOUNT_NUMBER.fullmatch(number) is None:
        raise ValueError("an account number is 1 to 32 letters, digits and '-', with a digit")
    return number


def parse_symbols(raw: str) -> tuple[tuple[str, str], ...]:
    """Parse a ``symbols`` list: ``SSI:hose,PVS:hnx,ACB:upcom``; ``SymbolsError`` when malformed."""
    if not raw.strip():
        return ()
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for place, entry in enumerate(raw.split(","), start=1):
        item = entry.strip()
        if not item:
            raise SymbolsError("the symbols option has an empty entry", place)
        symbol, separator, exchange = item.partition(":")
        symbol = symbol.strip().upper()
        exchange = exchange.strip().lower()
        if not separator or not _SYMBOL.match(symbol):
            raise SymbolsError(f"symbol entry '{item}' is not SYMBOL:exchange", place)
        if exchange not in EXCHANGES:
            raise SymbolsError(
                f"exchange of '{symbol}' must be one of {', '.join(EXCHANGES)}", place
            )
        if symbol in seen:
            raise SymbolsError(f"symbol '{symbol}' appears twice", place)
        seen.add(symbol)
        found.append((symbol, exchange))
    return tuple(found)


def instrument(symbol: str, exchange: str) -> Instrument:
    """Build the normalized instrument of one configured symbol."""
    rule = exchange_rule(exchange)
    return Instrument(
        symbol=symbol,
        base=symbol,
        quote="VND",
        kind="stock",
        market=exchange,
        tick_size=rule.tick_size,
        step_size=rule.lot_size,
        min_qty=rule.lot_size,
        max_qty=rule.max_qty,
        min_notional=rule.min_notional,
    )


def number(value: Any, field: str) -> Decimal:
    """Parse a venue number without a float; int, str and Decimal are accepted."""
    if isinstance(value, bool):
        raise ValueError(f"{field} is a boolean, not a number")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str) and value.strip():
        try:
            return Decimal(value.strip())
        except InvalidOperation:
            raise ValueError(f"{field} is not a decimal") from None
    raise ValueError(f"{field} is not a JSON number the connector can parse")


def ms_datetime(value: Any) -> datetime:
    """SSI epoch milliseconds (number or digit string) as an aware UTC datetime."""
    if isinstance(value, bool):
        raise ValueError("a timestamp is a boolean")
    if isinstance(value, str):
        if not value.strip().isdigit():
            raise ValueError("a timestamp string is not digits")
        milliseconds = int(value)
    elif isinstance(value, int):
        milliseconds = value
    elif isinstance(value, Decimal) and value == value.to_integral_value():
        milliseconds = int(value)
    else:
        raise ValueError("a timestamp is not epoch milliseconds")
    return datetime.fromtimestamp(milliseconds / 1000, tz=UTC)


def map_status(raw: str) -> OrderStatus:
    """One SSI order status word; an unknown word stays ``UNKNOWN``."""
    return STATUS_MAP.get(raw.strip().upper(), OrderStatus.UNKNOWN)


def _text(row: Mapping[str, Any], field: str) -> str:
    value = row.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"the order row has no {field}")
    return value.strip()


def _side(raw: str) -> Side:
    value = raw.upper()
    if value == "B":
        return Side.BUY
    if value == "S":
        return Side.SELL
    raise ValueError(f"the order side '{raw}' is not B or S")


def _order_type(raw: str) -> OrderType:
    return OrderType.LIMIT if raw.upper() in {"LO", "PLO", "GTD"} else OrderType.MARKET


def parse_order_state(row: Mapping[str, Any], *, client_order_id: str) -> OrderState:
    """One ``orderBook`` row as ``OrderState``.

    The venue does not echo the client request id, so the caller supplies the id it bound to the
    row (the venue order id when the order was not placed by this connector).
    """
    side = _side(_text(row, "buySell"))
    kind = _order_type(_text(row, "orderType"))
    price = number(row.get("price"), "price")
    filled = number(row.get("filledQty", 0), "filledQty")
    average = number(row.get("avgPrice", 0), "avgPrice")
    updated = row.get("modifiedTime") or row.get("inputTime")
    reject = row.get("rejectReason")
    return OrderState(
        client_order_id=client_order_id,
        venue_order_id=_text(row, "orderID"),
        symbol=_text(row, "instrumentID").upper(),
        side=side,
        type=kind,
        qty=number(row.get("quantity"), "quantity"),
        filled_qty=filled,
        avg_fill_price=average if average > 0 else None,
        limit_price=price if kind is OrderType.LIMIT and price > 0 else None,
        status=map_status(_text(row, "orderStatus")),
        updated_at=ms_datetime(updated),
        reject_reason=reject.strip() if isinstance(reject, str) and reject.strip() else None,
    )


def parse_positions(rows: Any) -> tuple[Position, ...]:
    """``stockPosition`` rows as normalized positions, sorted by symbol."""
    if rows is None:
        return ()
    if not isinstance(rows, list):
        raise ValueError("stockPositions is not a list")
    positions: list[Position] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("a stockPositions entry is not an object")
        qty = number(row.get("onHand", 0), "onHand")
        if qty == 0:
            continue
        market_price = number(row.get("marketPrice", 0), "marketPrice")
        positions.append(
            Position(
                symbol=_text(row, "instrumentID").upper(),
                qty=qty,
                avg_price=number(row.get("avgPrice", 0), "avgPrice"),
                market_price=market_price,
                market_value=market_price * qty,
            )
        )
    return tuple(sorted(positions, key=lambda item: item.symbol))


def token_expiry(token: str) -> datetime | None:
    """Read ``exp`` from the venue's JWT payload; ``None`` when it is not a readable JWT.

    The payload is not a secret (the signature is over it, and the token itself is never logged),
    and no verification happens here: this only schedules a renewal.
    """
    parts = token.split(".")
    if len(parts) != 3:
        return None
    payload = parts[1]
    padded = payload + "=" * (-len(payload) % 4)
    try:
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
        document = json.loads(decoded)
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(document, dict):
        return None
    expires = document.get("exp")
    if isinstance(expires, bool) or not isinstance(expires, int):
        return None
    return datetime.fromtimestamp(expires, tz=UTC)
