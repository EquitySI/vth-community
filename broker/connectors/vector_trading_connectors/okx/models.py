"""Parsing of OKX v5 spot payloads into the core connector models.

OKX sends every price, quantity, balance and fee as a JSON string. The client parses the body
with ``parse_float=Decimal``, so even a bare JSON number reaches :func:`dec` as a ``Decimal`` and
never as a ``float``. Nothing here decides whether an order is allowed (core, C7); it only maps.

The pinned document is ``https://www.okx.com/docs-v5/en/`` (2026-11-24). Two venue quirks are
recorded here because they change a normalized field:

- ``maxMktSz`` is denominated in *USDT* for SPOT, not in the base currency, so it cannot become
  ``Instrument.max_qty`` (a base quantity). ``maxLmtSz`` is the base-denominated maximum.
- OKX publishes no per-instrument minimum notional. ``min_notional`` is therefore 0; the venue
  still rejects a too-small order with 51020/50122 at execution time.
"""

from __future__ import annotations

import base64
import calendar
import hashlib
import hmac
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.models import (
    Fill,
    Instrument,
    OrderState,
    OrderStatus,
    OrderType,
    Position,
    Side,
    TimeInForce,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

__all__ = [
    "CURSOR_RE",
    "STATUS_MAP",
    "TIF_ORD_TYPE",
    "BalanceBook",
    "dec",
    "format_cursor",
    "iso_millis",
    "map_status",
    "ms_to_dt",
    "parse_balance",
    "parse_cursor",
    "parse_fill",
    "parse_instrument",
    "parse_order_state",
    "plain",
    "sign",
    "signing_payload",
    "venue_client_order_id",
]

#: OKX order state -> normalized status. Any word not listed here is ``UNKNOWN``; it is never
#: guessed into FILLED. ``mmp_canceled`` is a documented terminal cancellation.
STATUS_MAP: dict[str, OrderStatus] = {
    "live": OrderStatus.NEW,
    "partially_filled": OrderStatus.PARTIALLY_FILLED,
    "filled": OrderStatus.FILLED,
    "canceled": OrderStatus.CANCELED,
    "mmp_canceled": OrderStatus.CANCELED,
}

#: Core time in force -> OKX ``ordType`` for a LIMIT order. OKX has no day order: DAY is sent as
#: GTC and the acknowledgement carries a warning.
TIF_ORD_TYPE: dict[TimeInForce, str] = {
    TimeInForce.GTC: "limit",
    TimeInForce.DAY: "limit",
    TimeInForce.IOC: "ioc",
    TimeInForce.FOK: "fok",
}

#: ``ordType`` words that are limit-shaped and therefore carry ``px``.
LIMIT_ORD_TYPES = frozenset({"limit", "ioc", "fok", "post_only"})

#: OKX ``clOrdId``: 1..32 case-sensitive alphanumerics.
_ID_AS_IS = re.compile(r"^[A-Za-z0-9]{1,32}$")
_DIGEST_LENGTH = 32

#: A resume token this connector issued: ``okx1:<ts millis>:<billId>``.
CURSOR_RE = re.compile(r"^okx1:(\d{1,20}):(\d{1,20})$")

#: OKX reports cash in these currencies; their balances are the account's spendable cash.
STABLE_CURRENCIES = frozenset({"USD", "USDT", "USDC"})


def dec(value: Any, name: str = "value") -> Decimal:
    """A ``Decimal`` from a venue string, int or ``Decimal``; a ``float`` is refused."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (bool, float)) or value is None:
        raise ValueError(f"{name}: expected a decimal string, got {type(value).__name__}")
    try:
        return Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise ValueError(f"{name}: not a decimal") from exc


def plain(value: Decimal) -> str:
    """A ``Decimal`` as a plain decimal string for a request (never an exponent)."""
    return format(value.normalize(), "f")


def ms_to_dt(millis: Any) -> datetime:
    """OKX epoch milliseconds -> aware UTC datetime."""
    whole = int(millis)
    return datetime.fromtimestamp(whole // 1000, UTC) + timedelta(milliseconds=whole % 1000)


def dt_to_ms(moment: datetime) -> int:
    """Aware UTC datetime -> epoch milliseconds without a float."""
    utc = moment.astimezone(UTC)
    return calendar.timegm(utc.utctimetuple()) * 1000 + utc.microsecond // 1000


def iso_millis(moment: datetime) -> str:
    """OKX ``OK-ACCESS-TIMESTAMP``: ISO 8601 UTC with millisecond precision."""
    utc = moment.astimezone(UTC)
    return utc.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc.microsecond // 1000:03d}Z"


def signing_payload(timestamp: str, method: str, request_path: str, body: str) -> str:
    """The exact pre-hash string of OKX REST authentication."""
    return f"{timestamp}{method.upper()}{request_path}{body}"


def sign(secret: str, payload: str) -> str:
    """``base64(HMAC-SHA256(secret, payload))`` as OKX expects it."""
    digest = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def venue_client_order_id(client_order_id: str) -> str:
    """Deterministic OKX ``clOrdId`` for a core ``client_order_id``.

    An id that already fits ``[A-Za-z0-9]{1,32}`` is sent as is. Any other id becomes the first
    32 characters of the unpadded base32 of its SHA-256, so a retry after a crash derives the
    same value and OKX sees the same order.
    """
    if _ID_AS_IS.fullmatch(client_order_id):
        return client_order_id
    digest = hashlib.sha256(client_order_id.encode("utf-8")).digest()
    return base64.b32encode(digest).decode("ascii").rstrip("=")[:_DIGEST_LENGTH]


def map_status(raw: object) -> OrderStatus:
    """Normalize an OKX order state; anything unlisted is ``UNKNOWN``, never guessed."""
    return STATUS_MAP.get(str(raw), OrderStatus.UNKNOWN)


def parse_instrument(row: Mapping[str, Any]) -> Instrument | None:
    """One ``public/instruments`` row as an ``Instrument``; ``None`` when unusable.

    Only ``SPOT`` rows in the ``live`` state are kept. ``suspend``, ``preopen``, ``post_only``,
    ``rebase``, ``test`` and ``settling`` cannot take the market and limit orders this connector
    sends. A zero ``tickSz`` or ``lotSz`` cannot be represented by the core model, so such a row
    is skipped. ``maxLmtSz`` is the base-denominated maximum; ``maxMktSz`` is USDT-denominated for
    SPOT and is deliberately not used. ``min_notional`` is 0 because OKX publishes no
    per-instrument minimum notional.
    """
    if str(row.get("instType")) != "SPOT" or str(row.get("state")) != "live":
        return None
    symbol = str(row.get("instId") or "")
    base = str(row.get("baseCcy") or "")
    quote = str(row.get("quoteCcy") or "")
    if not symbol or not base or not quote:
        return None
    try:
        tick = dec(row.get("tickSz"), "tickSz")
        step = dec(row.get("lotSz"), "lotSz")
        min_qty = dec(row.get("minSz"), "minSz")
    except ValueError:
        return None
    if tick <= 0 or step <= 0 or min_qty < 0:
        return None
    max_qty = Decimal(0)
    raw_max = row.get("maxLmtSz")
    if raw_max not in (None, ""):
        try:
            max_qty = dec(raw_max, "maxLmtSz")
        except ValueError:
            max_qty = Decimal(0)
    if max_qty < 0 or (max_qty > 0 and max_qty < min_qty):
        return None
    return Instrument(
        symbol=symbol,
        base=base,
        quote=quote,
        kind="spot",
        market="spot",
        tick_size=tick,
        step_size=step,
        min_qty=min_qty,
        max_qty=max_qty,
        min_notional=Decimal(0),
    )


def parse_order_state(
    row: Mapping[str, Any], resolve_id: Callable[[str], str] | None = None
) -> OrderState:
    """One ``trade/order`` or ``trade/orders-pending`` row as an ``OrderState``.

    ``resolve_id`` maps the venue ``clOrdId`` back to the core ``client_order_id`` when the
    session knows it; otherwise the venue id is reported as is. A row with no ``clOrdId`` reports
    its ``ordId``, because the core model requires a non-empty client id.
    """
    venue_cid = str(row.get("clOrdId") or "")
    ord_id = str(row.get("ordId") or "")
    core_id = resolve_id(venue_cid) if resolve_id and venue_cid else venue_cid
    if not core_id:
        core_id = ord_id
    if not core_id:
        raise ValueError("an OKX order row needs clOrdId or ordId")
    raw_type = str(row.get("ordType") or "")
    raw_px = row.get("px")
    price: Decimal | None = None
    if raw_px not in (None, ""):
        price = dec(raw_px, "px")
    if raw_type == "market":
        order_type = OrderType.MARKET
    elif raw_type in LIMIT_ORD_TYPES:
        order_type = OrderType.LIMIT
    else:
        # An unknown non-market ordType with a price is limit-shaped; without one it is market.
        order_type = OrderType.LIMIT if price is not None and price > 0 else OrderType.MARKET
    filled = dec(row.get("accFillSz") or "0", "accFillSz")
    raw_avg = row.get("avgPx")
    average: Decimal | None = None
    if raw_avg not in (None, ""):
        parsed = dec(raw_avg, "avgPx")
        if parsed > 0:
            average = parsed
    reason = str(row.get("cancelSourceReason") or "") or None
    return OrderState(
        client_order_id=core_id,
        venue_order_id=ord_id or None,
        symbol=str(row.get("instId") or ""),
        side=Side(str(row.get("side") or "").upper()),
        type=order_type,
        qty=dec(row.get("sz") or "0", "sz"),
        filled_qty=filled,
        avg_fill_price=average,
        limit_price=price if order_type is OrderType.LIMIT and price is not None else None,
        status=map_status(row.get("state")),
        updated_at=ms_to_dt(row.get("uTime") or row.get("cTime") or 0),
        reject_reason=reason,
    )


def parse_fill(row: Mapping[str, Any], client_order_id: str) -> Fill:
    """One ``trade/fills-history`` row as a ``Fill``.

    The fill id is ``<instId>:<billId>``. OKX reports a fee as a negative number for a charge;
    the core model carries a cost, so the absolute value is used.
    """
    symbol = str(row.get("instId") or "")
    bill_id = str(row.get("billId") or "")
    if not symbol or not bill_id:
        raise ValueError("an OKX fill row needs instId and billId")
    fee = dec(row.get("fee") or "0", "fee")
    if fee < 0:
        fee = -fee
    return Fill(
        fill_id=f"{symbol}:{bill_id}",
        client_order_id=client_order_id,
        symbol=symbol,
        side=Side(str(row.get("side") or "").upper()),
        qty=dec(row.get("fillSz"), "fillSz"),
        price=dec(row.get("fillPx"), "fillPx"),
        fee=fee,
        fee_currency=str(row.get("feeCcy") or ""),
        at=ms_to_dt(row.get("fillTime") or row.get("ts") or 0),
    )


def parse_cursor(cursor: str) -> tuple[int, int]:
    """Parse a cursor this connector issued: ``(ts, billId)``.

    A cursor the venue did not issue is ``CONNECTOR_CONFIG`` with ``field: "cursor"``.
    """
    match = CURSOR_RE.fullmatch(cursor)
    if match is None:
        raise ConnectorConfigError(
            "the cursor was not issued by this connector. Use the cursor of a previous "
            "fills_since page, or None to start at the oldest fill.",
            field="cursor",
        )
    return int(match.group(1)), int(match.group(2))


def format_cursor(ts: int, bill_id: int) -> str:
    """The resume token after the fill at ``(ts, billId)``."""
    return f"okx1:{ts}:{bill_id}"


@dataclass(frozen=True)
class BalanceBook:
    """The normalized view of one ``account/balance`` row."""

    currency: str
    cash: Decimal
    equity: Decimal
    buying_power: Decimal
    positions: tuple[Position, ...]
    at: datetime
    warnings: tuple[str, ...]


def parse_balance(row: Mapping[str, Any], now: datetime) -> BalanceBook:
    """One balance row normalized to cash, equity, buying power and per-currency positions.

    OKX's account is multi-currency and ``totalEq`` is denominated in USD, so ``currency`` is
    ``"USD"`` and ``equity`` is the venue's own ``totalEq`` (never recomputed). ``cash`` and
    ``buying_power`` are the stablecoin ``cashBal`` and ``availBal`` sums, because that is what
    can be spent on a spot order. A non-stable currency with no ``eqUsd``/``disEq`` value keeps
    its quantity and serializes ``market_price``/``market_value`` as null, named in ``warnings``;
    neither is invented as 0. OKX exposes no reliable spot cost basis; ``openAvgPx`` is used when
    present. With no mark and no cost basis, the core-required ``avg_price`` is 0 and a warning
    says so; ``equity`` stays a ``Decimal``.
    """
    warnings: list[str] = []
    stable_cash = Decimal(0)
    stable_available = Decimal(0)
    positions: list[Position] = []
    details = row.get("details")
    if not isinstance(details, list):
        details = []
    for item in details:
        if not isinstance(item, dict):
            continue
        ccy = str(item.get("ccy") or "")
        if not ccy:
            continue
        cash = _optional_dec(item.get("cashBal"), "cashBal")
        available = _optional_dec(item.get("availBal"), "availBal")
        equity = _optional_dec(item.get("eq"), "eq")
        if cash == 0 and available == 0 and equity == 0:
            continue
        if ccy in STABLE_CURRENCIES:
            stable_cash += cash
            stable_available += available
            continue
        quantity = cash if cash > 0 else equity
        if quantity <= 0:
            continue
        cost = _optional_dec(item.get("openAvgPx"), "openAvgPx")
        usd = _optional_dec(item.get("eqUsd"), "eqUsd")
        if usd <= 0:
            usd = _optional_dec(item.get("disEq"), "disEq")
        if usd <= 0:
            warnings.append(f"no USD mark for {ccy}: market_price and market_value are null")
            if cost <= 0:
                warnings.append(f"no cost basis for {ccy}: avg_price is 0, not a market value")
            positions.append(
                Position(
                    symbol=ccy,
                    qty=quantity,
                    avg_price=cost,
                    market_price=None,
                    market_value=None,
                )
            )
            continue
        mark = usd / quantity
        positions.append(
            Position(
                symbol=ccy,
                qty=quantity,
                avg_price=cost if cost > 0 else mark,
                market_price=mark,
                market_value=usd,
            )
        )
    total = _optional_dec(row.get("totalEq"), "totalEq")
    if total <= 0 and (stable_cash or positions):
        valued = sum(
            (item.market_value for item in positions if item.market_value is not None),
            Decimal(0),
        )
        total = stable_cash + valued
        warnings.append(
            "totalEq was empty: equity is the sum of valued balances; unmarked positions "
            "contribute nothing"
        )
    at_ms = row.get("uTime")
    at = ms_to_dt(at_ms) if at_ms not in (None, "") else now
    return BalanceBook(
        currency="USD",
        cash=stable_cash,
        equity=total,
        buying_power=stable_available,
        positions=tuple(sorted(positions, key=lambda item: item.symbol)),
        at=at,
        warnings=tuple(warnings),
    )


def _optional_dec(value: Any, name: str) -> Decimal:
    """A venue field that may be missing or empty; both mean zero."""
    if value is None or value == "":
        return Decimal(0)
    return dec(value, name)
