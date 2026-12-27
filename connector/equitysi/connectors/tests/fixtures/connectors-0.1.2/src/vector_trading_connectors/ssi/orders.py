"""SSI order entry and reconciliation: idempotency, signed place/cancel, order book and fills.

``SsiConnector`` delegates here. SSI has no client-order-id echo: ``requestID`` is eight digits and
is not returned by ``orderBook``, so an acknowledged submit is bound to a venue order id by its
attributes and submission time (documented in ``NOTES.md`` and in the ack warning). Fills are
derived from the cumulative ``filledQty`` because the cash API has no execution feed.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Final

from vector_trading.connectors.base import check_constraints
from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConstraintViolation,
    DuplicateOrder,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    Fill,
    FillsPage,
    Instrument,
    OrderAck,
    OrderRequest,
    OrderState,
    OrderStatus,
    OrderType,
    Side,
    TimeInForce,
)

from .models import (
    OPEN_STATUSES,
    map_status,
    ms_datetime,
    number,
    parse_order_state,
    price_tick,
)
from .transport import CANCEL_ORDER, NEW_ORDER, ORDER_BOOK, SsiTransport

__all__ = ["SsiOrders", "request_id_for"]

logger = logging.getLogger(__name__)

_FILLS_PAGE_SIZE: Final = 2
_REQUEST_ID_SPACE: Final = 100_000_000
_CASH_MARKET: Final = "VN"
_USER_AGENT: Final = "vector-trading-connectors/0.1.0 (ssi)"
_CURSOR: Final = "ssi:"
_ORDER_ID_WARNING: Final = (
    "SSI does not echo the request id in its order book; the venue order id appears after the "
    "next open_orders poll and cancel binds it by symbol, side, price and quantity."
)


def request_id_for(client_order_id: str, salt: int = 0) -> str:
    """The eight-digit SSI ``requestID`` derived from a ``client_order_id``.

    SSI requires eight digits and returns the value only in the acknowledgement, never in the
    order book. A derived id is stable across retries of the same intent (the venue can recognise
    a duplicate) at the cost of a 10^8 space; ``salt`` resolves a collision.
    """
    digest = hashlib.sha256(f"{client_order_id}\x00{salt}".encode()).digest()
    return f"{int.from_bytes(digest[:4], 'big') % _REQUEST_ID_SPACE:08d}"


def _buy_sell(side: Side) -> str:
    return "B" if side is Side.BUY else "S"


@dataclass
class _Record:
    """What one accepted submit left behind: the idempotency key and the venue binding."""

    content: tuple[Any, ...]
    ack: OrderAck
    request_id: str
    symbol: str
    side: Side
    price: Decimal
    qty: Decimal
    submitted_at: datetime
    venue_order_id: str | None = None
    cancelled: bool = False


class SsiOrders:
    """The order ledger of one SSI account; the connector owns authentication and timing."""

    def __init__(
        self,
        *,
        transport: SsiTransport,
        account_no: Callable[[], str],
        device_id: str,
        token: Callable[[str], Awaitable[str]],
        clock: Callable[[], datetime],
        instrument_of: Callable[[str], Instrument],
    ) -> None:
        self._transport = transport
        self._account_no = account_no
        self._device_id = device_id
        self._token = token
        self._clock = clock
        self._instrument_of = instrument_of
        self._records: dict[str, _Record] = {}
        self._request_ids: dict[str, str] = {}
        self._rows: dict[str, Mapping[str, Any]] = {}
        self._cid_by_order: dict[str, str] = {}
        self._accounted: dict[str, Decimal] = {}
        self._fills: list[Fill] = []
        self._issued: set[str] = set()

    # ------------------------------------------------------------------ submit

    async def submit(self, order: OrderRequest) -> OrderAck:
        """Sign and place a limit order; the ack's venue id appears after the next poll."""
        account_no = self._account_no()
        found = self._validate_order(order)
        check_constraints(found, order)
        existing = self._records.get(order.client_order_id)
        if existing is not None:
            if existing.content == order.content_key():
                return _duplicate(existing.ack)
            raise DuplicateOrder(
                f"client_order_id '{order.client_order_id}' was already sent with different "
                "content. Choose a new id for a new intent.",
                client_order_id=order.client_order_id,
            )
        request_id = self._request_id(order.client_order_id)
        assert order.limit_price is not None  # noqa: S101 - _validate_order guarantees it
        payload: dict[str, Any] = {
            "account": account_no,
            "requestID": request_id,
            "instrumentID": found.symbol,
            "market": _CASH_MARKET,
            "buySell": _buy_sell(order.side),
            "orderType": "LO",
            "price": order.limit_price,
            "quantity": int(order.qty),
            "stopOrder": False,
            "stopPrice": 0,
            "stopType": "",
            "stopStep": 0,
            "lossStep": 0,
            "profitStep": 0,
            "channelID": "TA",
            "deviceId": self._device_id,
            "userAgent": _USER_AGENT,
        }
        body = await self._transport.send(
            "POST",
            NEW_ORDER,
            context="order",
            payload=payload,
            token=await self._token("trade"),
            signed=True,
        )
        echoed = self._transport.data(body).get("requestID")
        if isinstance(echoed, (int, Decimal)):
            echoed = str(echoed)
        if echoed is not None and echoed != request_id:
            raise VenueUnavailable(
                "SSI acknowledged a different request id than the one sent. Do not resubmit; "
                "reconcile with open_orders first."
            )
        submitted = self._clock()
        ack = OrderAck(
            client_order_id=order.client_order_id,
            venue_order_id=None,
            status=OrderStatus.PENDING,
            submitted_at=submitted,
            warnings=(_ORDER_ID_WARNING,),
        )
        self._records[order.client_order_id] = _Record(
            content=order.content_key(),
            ack=ack,
            request_id=request_id,
            symbol=found.symbol,
            side=order.side,
            price=order.limit_price,
            qty=order.qty,
            submitted_at=submitted,
        )
        return ack

    def _validate_order(self, order: OrderRequest) -> Instrument:
        if order.type is not OrderType.LIMIT:
            raise ConnectorConfigError(
                f"SSI cash trading takes LIMIT/LO orders only, got {order.type.value}. "
                "Place a limit order; the session order types are not normalized.",
                field="type",
            )
        if order.tif is not TimeInForce.DAY:
            raise ConnectorConfigError(
                f"SSI LO orders are day orders, got tif {order.tif.value}. Use DAY.", field="tif"
            )
        if order.reduce_only:
            raise ConnectorConfigError(
                "SSI cash trading has no reduce-only order. Clear reduce_only.",
                field="reduce_only",
            )
        if order.limit_price is None or order.limit_price <= 0:
            raise ConnectorConfigError(
                "an SSI LO order needs a positive limit_price.", field="limit_price"
            )
        if order.qty != order.qty.to_integral_value():
            raise ConnectorConfigError(
                f"qty {order.qty} must be a whole number of shares.", field="qty"
            )
        found = self._instrument_of(order.symbol)
        assert order.limit_price is not None  # noqa: S101 - checked above
        tick = price_tick(found.market, order.limit_price)
        if order.limit_price % tick != 0:
            raise ConstraintViolation(
                f"{found.symbol}: limit_price {order.limit_price} is not a multiple of the "
                f"{found.market.upper()} tick {tick} for that price.",
                field="limit_price",
                problems=[
                    {
                        "field": "limit_price",
                        "message": (
                            f"limit_price must be a multiple of {tick} on "
                            f"{found.market.upper()} for this price band."
                        ),
                    }
                ],
            )
        return found

    def _request_id(self, client_order_id: str) -> str:
        for salt in range(64):
            candidate = request_id_for(client_order_id, salt)
            owner = self._request_ids.get(candidate)
            if owner is None or owner == client_order_id:
                self._request_ids[candidate] = client_order_id
                return candidate
        raise ConnectorConfigError(
            f"no free eight-digit SSI request id for '{client_order_id}'. "
            "Use a different client_order_id.",
            field="client_order_id",
        )

    # ------------------------------------------------------------------ cancel

    async def cancel(self, client_order_id: str) -> None:
        """Sign a cancel for a proven target: a bound client order or an open venue order id.

        A fresh process has no client-id binding (SSI never returns ``requestID``), so its
        ``open_orders`` rows carry the venue order id; ``cancel(venue_order_id)`` is the persisted
        path. When identical orders make attribution impossible, no cancel is sent.
        """
        account_no = self._account_no()
        record = self._records.get(client_order_id)
        await self._poll_orders(account_no)
        if record is not None:
            if record.cancelled:
                raise UnknownOrderState(
                    f"order '{client_order_id}' was already cancelled. Reconcile with open_orders.",
                    client_order_id=client_order_id,
                )
            if record.venue_order_id is None:
                ambiguous = self._ambiguity()
                if client_order_id in ambiguous:
                    candidates = self._candidate_clients(client_order_id)
                    venue_ids = ambiguous[client_order_id]
                    named = ", ".join(venue_ids) if venue_ids else "another identical submission"
                    error = UnknownOrderState(
                        f"client order '{client_order_id}' cannot be attributed: SSI does not "
                        "return requestID, and its symbol, side, price and quantity also match "
                        f"{named}. Cancel by the venue order id shown by open_orders or in the "
                        "SSI portal.",
                        client_order_id=client_order_id,
                    )
                    error.details["candidates"] = candidates
                    raise error
                raise UnknownOrderState(
                    f"SSI's order book does not show '{client_order_id}' yet, so it has no venue "
                    "order id to cancel. Poll open_orders; do not resubmit.",
                    client_order_id=client_order_id,
                )
            row = self._rows.get(record.venue_order_id)
            if row is None or map_status(str(row.get("orderStatus", ""))) not in OPEN_STATUSES:
                raise UnknownOrderState(
                    f"order '{client_order_id}' is already terminal at SSI. "
                    "Reconcile with open_orders and fills_since.",
                    client_order_id=client_order_id,
                )
            await self._send_cancel(
                account_no,
                venue_order_id=record.venue_order_id,
                client_order_id=client_order_id,
                symbol=record.symbol,
                side=record.side,
            )
            record.cancelled = True
            return
        row = self._rows.get(client_order_id)
        if row is None:
            raise UnknownOrderState(
                f"SSI's order book has no order '{client_order_id}'. Pass an open venue order id "
                "from open_orders, or an order this session submitted.",
                client_order_id=client_order_id,
            )
        status = map_status(str(row.get("orderStatus", "")))
        if status not in OPEN_STATUSES:
            raise UnknownOrderState(
                f"order '{client_order_id}' is already terminal at SSI. "
                "Reconcile with open_orders and fills_since.",
                client_order_id=client_order_id,
            )
        try:
            symbol = str(row.get("instrumentID", "")).strip().upper()
            side = self._row_side(row)
        except ValueError as exc:
            raise UnknownOrderState(
                f"SSI's row for '{client_order_id}' is unreadable ({exc}). Reconcile with "
                "open_orders.",
                client_order_id=client_order_id,
            ) from None
        if not symbol:
            raise UnknownOrderState(
                f"SSI's row for '{client_order_id}' has no symbol. Reconcile with open_orders.",
                client_order_id=client_order_id,
            )
        await self._send_cancel(
            account_no,
            venue_order_id=client_order_id,
            client_order_id=client_order_id,
            symbol=symbol,
            side=side,
        )
        bound = self._cid_by_order.get(client_order_id)
        if bound is not None and bound in self._records:
            self._records[bound].cancelled = True

    async def _send_cancel(
        self,
        account_no: str,
        *,
        venue_order_id: str,
        client_order_id: str,
        symbol: str,
        side: Side,
    ) -> None:
        payload: dict[str, Any] = {
            "account": account_no,
            "requestID": self._request_id(client_order_id + "#cancel"),
            "orderID": venue_order_id,
            "marketID": _CASH_MARKET,
            "instrumentID": symbol,
            "buySell": _buy_sell(side),
            "deviceId": self._device_id,
            "userAgent": _USER_AGENT,
        }
        try:
            await self._transport.send(
                "POST",
                CANCEL_ORDER,
                context="cancel",
                payload=payload,
                token=await self._token("trade"),
                signed=True,
            )
        except UnknownOrderState as exc:
            raise UnknownOrderState(str(exc), client_order_id=client_order_id) from exc

    # ------------------------------------------------------------------ order book

    async def _poll_orders(self, account_no: str) -> list[Mapping[str, Any]]:
        body = await self._transport.send(
            "GET",
            ORDER_BOOK,
            context="query",
            params={"account": account_no},
            token=await self._token("read"),
        )
        raw = self._transport.data(body).get("orders")
        if not isinstance(raw, list):
            raise VenueUnavailable(
                "SSI's order book answer has no orders list. Retry later; the venue may have "
                "changed the response shape."
            )
        rows: list[Mapping[str, Any]] = [row for row in raw if isinstance(row, dict)]
        self._rows = {}
        for row in rows:
            order_id = row.get("orderID")
            if isinstance(order_id, str) and order_id:
                self._rows[order_id] = row
        self._bind()
        return rows

    @staticmethod
    def _record_key(record: _Record) -> tuple[str, str, Decimal, Decimal]:
        return (record.symbol, _buy_sell(record.side), record.price, record.qty)

    def _candidate_clients(self, client_order_id: str) -> list[str]:
        """The client ids whose submitted content this venue cannot tell apart (D9)."""
        record = self._records.get(client_order_id)
        if record is None:
            return []
        key = self._record_key(record)
        return sorted(
            other for other, item in self._records.items() if self._record_key(item) == key
        )

    @staticmethod
    def _row_key(row: Mapping[str, Any]) -> tuple[str, str, Decimal, Decimal] | None:
        try:
            if str(row.get("orderType", "")).strip().upper() != "LO":
                return None
            return (
                str(row.get("instrumentID", "")).strip().upper(),
                str(row.get("buySell", "")).strip().upper(),
                number(row.get("price"), "price"),
                number(row.get("quantity"), "quantity"),
            )
        except ValueError:
            return None

    @staticmethod
    def _within(record: _Record, row: Mapping[str, Any]) -> bool:
        try:
            placed = ms_datetime(row.get("inputTime"))
        except ValueError:
            return False
        return (
            record.submitted_at - timedelta(minutes=2)
            <= placed
            <= record.submitted_at + timedelta(minutes=10)
        )

    def _bind(self) -> None:
        """Bind only a unique pair: one unbound record and one unbound row with equal attributes.

        SSI does not return ``requestID`` in ``orderBook``, so two identical orders are
        indistinguishable. Anything but a unique pair stays unbound and is reported ``UNKNOWN``;
        time never breaks the tie (``modifiedTime`` moves on fills, which is exactly the bug this
        avoids).
        """
        groups: dict[tuple[str, str, Decimal, Decimal], list[tuple[str, _Record]]] = {}
        for client_id, record in self._records.items():
            if record.venue_order_id is None:
                groups.setdefault(self._record_key(record), []).append((client_id, record))
        for key, group in groups.items():
            if len(group) != 1:
                continue
            client_id, record = group[0]
            candidates = [
                order_id
                for order_id, row in self._rows.items()
                if order_id not in self._cid_by_order
                and self._row_key(row) == key
                and self._within(record, row)
            ]
            if len(candidates) != 1:
                continue
            record.venue_order_id = candidates[0]
            self._cid_by_order[candidates[0]] = client_id

    def _ambiguity(self) -> dict[str, list[str]]:
        """Unbound client orders whose attributes match more than one possible venue order."""
        groups: dict[tuple[str, str, Decimal, Decimal], list[tuple[str, _Record]]] = {}
        for client_id, record in self._records.items():
            if record.venue_order_id is None:
                groups.setdefault(self._record_key(record), []).append((client_id, record))
        found: dict[str, list[str]] = {}
        for key, group in groups.items():
            candidates = sorted(
                order_id
                for order_id, row in self._rows.items()
                if order_id not in self._cid_by_order
                and self._row_key(row) == key
                and any(self._within(record, row) for _, record in group)
            )
            if len(group) > 1 or len(candidates) > 1:
                for client_id, _ in group:
                    found[client_id] = candidates
        return found

    def _record_state(self, client_id: str) -> OrderState:
        record = self._records[client_id]
        return OrderState(
            client_order_id=client_id,
            venue_order_id=None,
            symbol=record.symbol,
            side=record.side,
            type=OrderType.LIMIT,
            qty=record.qty,
            filled_qty=Decimal("0"),
            avg_fill_price=None,
            limit_price=record.price,
            status=OrderStatus.UNKNOWN,
            updated_at=record.submitted_at,
        )

    async def open_orders(self) -> list[OrderState]:
        """Orders still open, with ``UNKNOWN`` wherever SSI cannot prove the attribution.

        A venue row the connector cannot attribute is listed by its venue order id, never by a
        guessed client id; an ambiguous submitted order is listed once as ``UNKNOWN`` with no
        venue id. The venue row remains the handle for ``cancel``.
        """
        await self._poll_orders(self._account_no())
        ambiguous = self._ambiguity()
        states: list[OrderState] = []
        for row in self._rows.values():
            state = self._state(row)
            if state.status in OPEN_STATUSES:
                states.append(state)
        for client_id, ids in ambiguous.items():
            if ids and all(
                map_status(str(self._rows[order_id].get("orderStatus", ""))) not in OPEN_STATUSES
                for order_id in ids
            ):
                continue
            states.append(self._record_state(client_id))
        for client_id, record in self._records.items():
            if record.venue_order_id is None and client_id not in ambiguous:
                states.append(self._record_state(client_id))
        return sorted(states, key=lambda item: (item.updated_at, item.client_order_id))

    def _state(self, row: Mapping[str, Any]) -> OrderState:
        order_id = str(row.get("orderID", ""))
        client_id = self._cid_by_order.get(order_id, order_id)
        try:
            return parse_order_state(row, client_order_id=client_id)
        except ValueError as exc:
            raise VenueUnavailable(
                f"SSI returned an order row the connector could not read ({exc}). Retry later."
            ) from None

    # ------------------------------------------------------------------ fills

    async def fills_since(self, cursor: str | None) -> FillsPage:
        """Fills derived from the order book's cumulative ``filledQty``, oldest first.

        SSI has no execution feed for cash accounts. Each new increment of an order's
        ``filledQty`` becomes one ``Fill`` at the order's average fill price; a page holds two so
        the resume cursor is exercised (Spec 33 section 5.4). The cursor is ``ssi:<count>``.
        """
        start = self._parse_cursor(cursor)
        rows = await self._poll_orders(self._account_no())
        for row in sorted(rows, key=self._fill_order):
            order_id = row.get("orderID")
            if not isinstance(order_id, str) or not order_id:
                continue
            try:
                filled = number(row.get("filledQty", 0), "filledQty")
                average = number(row.get("avgPrice", 0), "avgPrice")
                limit = number(row.get("price", 0), "price")
                at = ms_datetime(row.get("modifiedTime") or row.get("inputTime"))
                side = self._row_side(row)
            except ValueError as exc:
                raise VenueUnavailable(
                    f"SSI returned a fill row the connector could not read ({exc}). Retry later."
                ) from None
            previous = self._accounted.get(order_id, Decimal("0"))
            self._accounted[order_id] = filled
            if filled <= previous:
                continue
            price = average if average > 0 else limit
            if price <= 0:
                logger.warning("ssi order %s filled without a price; skipped its fill", order_id)
                continue
            self._fills.append(
                Fill(
                    fill_id=f"{order_id}-{format(filled, 'f')}",
                    client_order_id=self._cid_by_order.get(order_id, order_id),
                    symbol=str(row.get("instrumentID", "")).upper(),
                    side=side,
                    qty=filled - previous,
                    price=price,
                    fee=Decimal("0"),
                    fee_currency="VND",
                    at=at,
                )
            )
        end = min(start + _FILLS_PAGE_SIZE, len(self._fills))
        if end == start:
            return FillsPage(fills=(), cursor=cursor)
        issued = f"{_CURSOR}{end}"
        self._issued.add(issued)
        return FillsPage(fills=tuple(self._fills[start:end]), cursor=issued)

    def _parse_cursor(self, cursor: str | None) -> int:
        if cursor is None:
            return 0
        if cursor not in self._issued:
            raise ConnectorConfigError(
                f"fills cursor '{cursor}' was not issued by connector 'ssi'. "
                "Pass the cursor from the previous page.",
                field="cursor",
            )
        return int(cursor[len(_CURSOR) :])

    @staticmethod
    def _fill_order(row: Mapping[str, Any]) -> tuple[int, str]:
        raw = row.get("modifiedTime") or row.get("inputTime")
        order_id = str(row.get("orderID", ""))
        if isinstance(raw, str) and raw.isdigit():
            return (int(raw), order_id)
        if isinstance(raw, int) and not isinstance(raw, bool):
            return (raw, order_id)
        if isinstance(raw, Decimal):
            return (int(raw), order_id)
        return (0, order_id)

    @staticmethod
    def _row_side(row: Mapping[str, Any]) -> Side:
        value = str(row.get("buySell", "")).strip().upper()
        if value == "B":
            return Side.BUY
        if value == "S":
            return Side.SELL
        raise ValueError("the fill row has no B/S side")


def _duplicate(ack: OrderAck) -> OrderAck:
    """The stored ack with ``duplicate`` set, without a second venue write."""
    return replace(ack, duplicate=True)
