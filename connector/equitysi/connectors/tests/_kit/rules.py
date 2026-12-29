"""The rules SPL-R1 to SPL-R8 and RED-R1 on one connector class, each with its allowed and its
refused case, and the checks of REMB-R1, DNO-R1 to DNO-R3 and DNO-R7 to DNO-R9, which the tests of the
DNSE connectors call.

A plugin's ``tests/test_rules.py`` subclasses ``Rules`` once for each connector it has. A property runs
``CASES`` drawn cases from a fixed seed; a failure names the case. SPL-R9, the copies, is
``scripts/tests/test_vendor.py`` in EquitySI/vth-community.
"""

from __future__ import annotations

import importlib
import json
import logging
import random
import re
from collections.abc import Callable, Coroutine, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from email.utils import format_datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, ClassVar, Final

import httpx
import pytest

from vector_trading.connectors.demo_guard import ORDER_ROWS, Right
from vector_trading.connectors.errors import (
    ConstraintViolation,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    Environment,
    OrderRequest,
    OrderStatus,
    OrderType,
    Side,
    TimeInForce,
)
from vector_trading.connectors.service import ConnectorService

from .demo_only import DemoOnly
from .desk import CASES, SEED, Desk, Seat, fields_of, outcome, run, stand_in
from .record import counted_nonces, document, drawn, fails, lost, record

#: A symbol of the venue's other kind of instrument, a future, beside the desk's own.
FUTURES: Final = {"dnse": "VN30F1M"}


def as_it_was_saved(desk: Desk, connector_class: type[Any]) -> type[Any]:
    """``connector_class`` for the comparison with the saved requests; DNSE's is wrapped, no other.

    The saved walk of DNSE holds its reduce-only order as a plain order. That order is refused now,
    and without its three requests every later nonce and order number of the walk would differ. So
    here, and in no product code, an order with the mark is given twice: with it, which must be
    refused with no request (RED-R1), and only then without it, as it is in the saved walk. Every
    other order goes through as it is, so the whole walk can equal the saved file, which is never
    written again.
    """
    if desk.venue != "dnse":
        return connector_class

    class Wrapped(connector_class):  # type: ignore[misc]
        def __init__(self, config: Any, http: httpx.AsyncClient, clock: Any) -> None:
            super().__init__(config, http=http, clock=clock)
            self.asked = 0
            http.event_hooks = {"request": [self._count]}

        async def _count(self, _request: httpx.Request) -> None:
            self.asked += 1

        async def submit(self, order: OrderRequest) -> Any:
            if order.reduce_only:
                before = self.asked
                with pytest.raises(ConstraintViolation) as refused:
                    await super().submit(order)
                assert [p["field"] for p in refused.value.problems] == ["reduce_only"]
                assert self.asked == before
                order = replace(order, reduce_only=False)
            return await super().submit(order)

    return Wrapped


async def reduce_only_is_refused(desk: Desk, seat: Seat) -> None:
    """RED-R1: 1,000 drawn orders, each with the mark and then without it. With it, for each kind of
    instrument: refused, naming the field, and no request of any sort. Without it, on the desk's own
    symbol: one order request.
    """
    rng, symbols = random.Random(SEED), [desk.symbol, *filter(None, [FUTURES.get(desk.venue)])]
    for number in range(CASES):
        good, before = desk.draw(rng, f"case{number}"), len(seat.tape)
        marked = replace(good, reduce_only=True, symbol=symbols[number % len(symbols)])
        with pytest.raises(ConstraintViolation) as refused:
            await seat.connector.submit(marked)
        assert refused.value.code == "ORDER_CONSTRAINT", marked
        assert [p["field"] for p in refused.value.problems] == ["reduce_only"], marked
        assert len(seat.tape) == before, marked
        sent = len(seat.orders)
        await seat.connector.submit(good)
        assert len(seat.orders) == sent + 1, good


async def reduce_only_is_journaled(
    desk: Desk, service: ConnectorService, target: str, orders: Callable[[], int]
) -> None:
    """RED-R1 through the service that every vth command uses, on an account that may order: the
    marked order is refused and the account's journals hold it and its refusal; the next is sent."""
    marked = desk.order("marked", reduce_only=True)
    with pytest.raises(ConstraintViolation) as refused:
        await service.submit(target, marked, dry_run=False)
    assert refused.value.code == "ORDER_CONSTRAINT"
    assert orders() == 0
    assert service.send_journal(target).read()["marked"].request["reduce_only"] is True
    (row,) = (row for row in service.audit(target).read() if row["client_order_id"] == "marked")
    assert (row["action"], row["dry_run"], "result" in row) == ("submit", False, False)
    assert row["error"]["code"] == "ORDER_CONSTRAINT"
    assert row["error"]["message"].startswith("reduce_only is not available on ")
    said = await service.submit(target, desk.order("plain"), dry_run=False)
    assert said["ack"]["duplicate"] is False
    assert orders() == 1


def now_holds(mock: Any, desk: Desk, number: str, order: OrderRequest) -> None:
    """From now on DNSE's order ``number`` is ``order``: open, and nothing of it is filled."""
    assert order.limit_price is not None
    mock._orders[number].update(
        symbol=order.symbol, side=desk.words[order.side is Side.SELL], price=int(order.limit_price),
        quantity=int(order.qty), leaveQuantity=int(order.qty), orderStatus="New", fillQuantity=0,
        averagePrice=0, canceledQuantity=0,
    )  # fmt: skip
    mock._executions.pop(number, None)


def _another(desk: Desk, rng: random.Random, order: OrderRequest) -> OrderRequest:
    """``order`` with one to four of symbol, side, quantity and price changed."""
    changed, more = 1 + int(rng.random() * 15), 1 + int(rng.random() * 9)
    assert order.limit_price is not None
    return replace(
        order,
        symbol="HPG" if changed & 1 else order.symbol,
        side=(Side.SELL if order.side is Side.BUY else Side.BUY) if changed & 2 else order.side,
        qty=order.qty + desk.step * more if changed & 4 else order.qty,
        limit_price=order.limit_price + desk.tick * more if changed & 8 else order.limit_price,
    )


async def only_the_order_that_was_sent(
    desk: Desk, signed_in: Callable[..., Coroutine[Any, Any, Seat]], *, later: bool
) -> None:
    """REMB-R1: 1,000 drawn orders, in the process that sent them or, with ``later``, each in a new
    one that has the home's audit. While DNSE's number holds an order of another symbol, side,
    quantity or price: ``ORDER_UNKNOWN``, no cancel request, and its fill has DNSE's own name. While
    it holds the order that was sent: the fill has our id and one cancel request goes out. No read
    and no cancel makes an order request."""
    rng = random.Random(SEED)
    for case in range(CASES):
        if case % 50 == 0:
            first = await signed_in()
        order = desk.draw(rng, f"case{case}")
        number = str((await first.connector.submit(order)).venue_order_id)
        seat, sent = first, len(first.orders)
        if later:
            seat = await signed_in(mock=first.mock)
            seat.connector.remember_orders({order.client_order_id: (number, order)})
        for held, name, wanted in (
            (_another(desk, rng, order), f"dnse-{number}", ("ORDER_UNKNOWN", 0)),
            (order, order.client_order_id, ("ok", 1)),
        ):
            now_holds(seat.mock, desk, number, held)
            seat.fill_part(held, number, desk.step)
            (fill,) = (await seat.connector.fills_since(None)).fills
            before = len(seat.cancels)
            ended, _ = await outcome(seat.connector.cancel(order.client_order_id))
            assert (fill.client_order_id, fill.symbol) == (name, held.symbol), (order, held)
            assert (ended, len(seat.cancels) - before) == wanted, (order, held)
        assert (len(first.orders), later and len(seat.orders)) == (sent, 0), order
        first.mock._orders.clear()
        first.mock._executions.clear()


async def _two_orders_and_one_number_changes_hands(
    desk: Desk, service: ConnectorService, target: str, mock: Any
) -> None:
    """``c-1`` and ``c-2``, each BUY 100 ACB at 25,000. Then the number of ``c-1`` holds 300 HPG at
    26,000. Each has a fill and is still open."""
    orders = [desk.order("c-1"), desk.order("c-2")]
    numbers = []
    for order in orders:
        said = await service.submit(target, order, dry_run=False)
        numbers.append(said["ack"]["venue_order_id"])
    held = replace(orders[0], symbol="HPG", qty=Decimal(300), limit_price=Decimal(26000))
    now_holds(mock, desk, numbers[0], held)
    for number in numbers:
        mock.fill(number)
        mock._orders[number]["orderStatus"] = "PartiallyFilled"


async def through_the_service_only_the_order_that_was_sent(
    desk: Desk,
    serve: Callable[[], ConnectorService],
    prepare: Callable[[ConnectorService], Coroutine[Any, Any, Any]],
    sign_in: Callable[[ConnectorService], Coroutine[Any, Any, Any]],
    target: str,
    mock: Any,
    asked: Callable[[tuple[str, str]], int],
    *,
    later: bool,
) -> None:
    """REMB-R1 through the service that every vth command uses, in one process or, with ``later``,
    with a new one after the send. ``c-1``, whose number changed hands: ``ORDER_UNKNOWN``, 0 cancel
    requests, 0 fills of it in the journal. ``c-2``, still ours: its fill, and 1 cancel request."""

    async def use(service: ConnectorService) -> None:
        page = await service.fills(target)
        with pytest.raises(UnknownOrderState) as unknown:
            await service.cancel(target, "c-1")
        assert unknown.value.code == "ORDER_UNKNOWN"
        assert asked(desk.cancel) == 0
        kept, unreadable = service.fill_journal(target).read()
        assert unreadable == 0
        for fills in (page["fills"], kept):
            assert [f["symbol"] for f in fills if f["client_order_id"] == "c-1"] == []
            assert [f["symbol"] for f in fills if f["client_order_id"] == "c-2"] == [desk.symbol]
        assert (await service.cancel(target, "c-2"))["canceled"] is True
        assert (asked(desk.cancel), asked(desk.create)) == (1, 2)

    async with serve() as service:
        await prepare(service)
        await _two_orders_and_one_number_changes_hands(desk, service, target, mock)
        if not later:
            await use(service)
    if later:
        async with serve() as service:
            await sign_in(service)
            await use(service)


# ---------------------------------------------------------------------- DNO-R1 to DNO-R3, for DNSE

#: Takes a field out of an answer.
GONE: Final = object()
#: What the user is told when the two reads of an order do not fit, with what differs.
NOT_THE_SAME: Final = re.compile(
    r"DNSE's two answers about one order of account '[^']+' do not describe the same order "
    r"\((the )?(?P<what>[a-z ]+?)( differs)?\)\. Nothing was stored\. Read the fills again\."
)
#: The five compared fields under their name at DNSE, each with values that are not the order's:
#: another one, none, and one that cannot be read. The order is BUY 100 ACB at 25,000.
OTHERS: Final[dict[str, tuple[str, tuple[Any, ...]]]] = {
    "id": ("number", (1, "1", "", " ", None, True, 1001.0, [], GONE)),
    "symbol": ("symbol", ("HPG", "acb", "ACB ", "", None, 5, GONE)),
    "side": ("side", ("NS", "nb", "BUY", "", None, GONE)),
    "quantity": ("quantity", (300, 99.99, "101", 0, -100, "", "x", "NaN", True, None, GONE)),
    "price": ("price", (26000, 24999.99, "25", 0, -25000, "", "x", "NaN", True, None, GONE)),
}


class SecondRead:
    """DNSE's second answer about an order of the book: its executions or, where DNSE lists none,
    its detail. ``changes`` holds what it says instead, by the order's number. It stands in the
    stand-in's place, as ``Seat.answer`` or in front of ``mock``."""

    def __init__(self, mock: Any, *, listed: bool) -> None:
        self.mock, self.listed = mock, listed
        self.changes: dict[str, dict[str, Any]] = {}
        #: Orders whose executions DNSE does not list, whatever ``listed`` says.
        self.unlisted: set[str] = set()

    def __call__(self, request: httpx.Request) -> httpx.Response | None:
        found = re.fullmatch(r"/accounts/[^/]+/(executions|orders)/([^/]+)", request.url.path)
        if found is None or request.method != "GET":
            return None
        kind, number = found.groups()
        if kind == "orders":
            said = self.mock._order_detail_reply(number)
        elif self.listed and number not in self.unlisted:
            said = self.mock._executions_reply(number)
        else:
            return self.mock._error("not_found")  # type: ignore[no-any-return]
        fields = {**said.json(), **self.changes.get(number, {})}
        body = {name: value for name, value in fields.items() if value is not GONE}
        return httpx.Response(200, json=body, headers=said.headers)

    def in_front(self, request: httpx.Request) -> httpx.Response:
        """This answer, else the stand-in's."""
        return self(request) or self.mock.handler(request)


async def _read(seat: Seat, cursor: str | None) -> tuple[str, Any]:
    """The next read of the fills: ``ok`` and the page, or how it ended and the error."""
    try:
        return "ok", await seat.connector.fills_since(cursor)
    except Exception as error:  # an error without a code is a wrong end too
        return getattr(error, "code", type(error).__name__), error


async def _fits(seat: Seat, cursor: str | None = None) -> Any:
    """The next read of the fills after ``cursor`` gives a page."""
    ended, page = await _read(seat, cursor)
    assert ended == "ok", page
    return page


async def _does_not_fit(seat: Seat, cursor: str | None = None, what: str = "") -> None:
    """The next read of the fills after ``cursor`` ends as DNO-R1 says: no page, and why."""
    ended, error = await _read(seat, cursor)
    assert ended == "VENUE_UNAVAILABLE", error
    said = NOT_THE_SAME.fullmatch(str(error))
    assert said is not None, str(error)
    assert what in ("", said["what"]), said["what"]


async def _filled(seat: Seat, order: OrderRequest) -> str:
    """``order`` is sent and filled; DNSE's number of it."""
    number = str((await seat.connector.submit(order)).venue_order_id)
    seat.mock.fill(number)
    return number


async def reads_describe_the_same_order(desk: Desk, seat: Seat, *, listed: bool) -> None:
    """DNO-R1: the example of the rule and 1,000 drawn orders. While the second read describes an order
    of another number, symbol, side, quantity or price: ``VENUE_UNAVAILABLE``, no page. When it
    describes the same one, however its numbers are written: the fill, once, from the same cursor."""
    rng = random.Random(SEED)
    second = seat.answer = SecondRead(seat.mock, listed=listed)

    def written(value: Decimal) -> Any:
        return (int(value), float(value), str(value), f"{value}.00")[int(rng.random() * 4)]

    def another(order: OrderRequest, number: str) -> dict[str, Any]:
        """One to five of the compared fields, each of another order."""
        assert order.limit_price is not None
        changed, more = 1 + int(rng.random() * 31), 1 + int(rng.random() * 9)
        buy, sell = desk.words[:2]
        others = {
            "id": int(number) + more,
            "symbol": "HPG",
            "side": sell if order.side is Side.BUY else buy,
            "quantity": int(order.qty) + 100 * more,
            "price": int(order.limit_price) + 100 * more,
        }
        return {name: v for bit, (name, v) in enumerate(others.items()) if changed & 1 << bit}

    cursor: str | None = None
    for case in range(-1, CASES):
        order = desk.order("example") if case < 0 else desk.draw(rng, f"case{case}")
        number = await _filled(seat, order)
        assert order.limit_price is not None
        example = {"symbol": "HPG", "side": desk.words[1], "quantity": 300, "price": 26000}
        second.changes = {number: example if case < 0 else another(order, number)}
        await _does_not_fit(seat, cursor)
        same = {"quantity": written(order.qty), "price": written(order.limit_price)}
        if case < 0:
            same = {"quantity": 100, "price": 25000.0}
        second.changes = {number: {"id": (int(number), number)[case % 2], **same}}
        page = await _fits(seat, cursor)
        assert [(f.client_order_id, f.symbol, f.side, f.qty) for f in page.fills] == [
            (order.client_order_id, order.symbol, order.side, order.qty)
        ], (order, second.changes)
        assert (await _fits(seat, page.cursor)).fills == (), order
        seat.mock._orders.clear()
        seat.mock._executions.clear()
        cursor = page.cursor if case % 2 else None
    assert len(seat.orders) == CASES + 1


async def each_field_alone_stops_the_read(desk: Desk, seat: Seat, *, listed: bool) -> None:
    """DNO-R1, each of the five fields alone: another value, no value, one that cannot be read. A price
    that neither read has is equal; one that only one of them has is not."""
    second = seat.answer = SecondRead(seat.mock, listed=listed)
    number = await _filled(seat, desk.order("alone"))
    for field, (name, values) in OTHERS.items():
        for value in values:
            second.changes = {number: {field: value}}
            await _does_not_fit(seat, None, name)
    second.changes = {}
    assert len((await _fits(seat)).fills) == 1

    # An order of somebody else at the market, which has no price in the book.
    row = seat.mock._orders[number]
    seat.mock._orders[number] = {**row, "id": 7, "orderType": "MTL", "price": None}
    seat.mock._orders = {"7": seat.mock._orders[number]}
    seat.mock._executions = {"7": seat.mock._executions[number]}
    for price, fits in ((None, True), (GONE, True), (25000, False), (0, False)):
        second.changes = {"7": {"price": price}}
        if fits:
            (fill,) = (await _fits(seat)).fills
            assert (fill.client_order_id, fill.qty) == ("dnse-7", desk.qty)
        else:
            await _does_not_fit(seat, None, "price")


async def an_answer_that_is_no_order_does_not_fit(desk: Desk, seat: Seat) -> None:
    """DNO-R1: an executions answer that is not an object describes no order."""
    await _filled(seat, desk.order("none"))
    for body in ("null", "[]", '"x"', "5", "<html>", ""):
        reply = httpx.Response(200, content=body.encode())
        seat.answer = lambda request, r=reply: r if "/executions/" in request.url.path else None
        await _does_not_fit(seat, None, "second one is not an order")
    seat.answer = None
    assert len((await _fits(seat)).fills) == 1


async def through_the_service_a_read_that_does_not_fit_stores_nothing(
    desk: Desk,
    service: ConnectorService,
    target: str,
    second: SecondRead,
    home: Path,
    *,
    time_decides: bool,
) -> None:
    """DNO-R1 through the service that every vth command uses, on an account that may order. One fill
    is stored. The next order's two reads do not fit: an error, and the fill journal and the cursor are
    as before. Then they fit: its fill is stored once, also when it is read again. ``time_decides`` says
    whether a creation time 2 seconds away, with the constant as it is shipped, does not fit either."""
    mark = "metadata-of-an-answer"

    async def filled(name: str) -> str:
        said = await service.submit(target, desk.order(name), dry_run=False)
        number = str(said["ack"]["venue_order_id"])
        second.mock.fill(number)
        second.changes[number] = {"metadata": {"note": mark}}
        return number

    def stored() -> list[str]:
        fills, unreadable = service.fill_journal(target).read()
        assert unreadable == 0
        return [fill["client_order_id"] for fill in fills]

    await filled("c-1")
    cursor = (await service.fills(target))["cursor"]
    assert stored() == ["c-1"]
    second.mock.clock.advance(timedelta(minutes=1))
    number = await filled("c-2")
    kept, before = dict(second.changes[number]), _files(home)
    wrong: list[dict[str, Any]] = [
        {"symbol": "HPG", "side": "NS", "quantity": 300, "price": 26000},
        {"id": 1},
    ]
    if time_decides:
        wrong.append({"createdDate": _moved(second.mock._orders[number], 2)})
    for changes in wrong:
        second.changes[number] = {**kept, **changes}
        for start in (cursor, None):
            with pytest.raises(VenueUnavailable) as refused:
                await service.fills(target, start)
            assert refused.value.code == "VENUE_UNAVAILABLE"
            assert "Nothing was stored. Read the fills again." in str(refused.value)
            assert stored() == ["c-1"]
    assert _files(home) == before
    near = _moved(second.mock._orders[number], 0.4 if time_decides else 7200)
    second.changes[number] = {**kept, "createdDate": near}
    page = await service.fills(target, cursor)
    assert [fill["client_order_id"] for fill in page["fills"]] == ["c-2"]
    await service.fills(target, cursor)
    await service.fills(target)
    assert sorted(stored()) == ["c-1", "c-2"]
    assert not any(mark.encode() in content for content in _files(home).values())


def _files(home: Path) -> dict[str, bytes]:
    """Every file of the home with its content; a lock file holds nothing."""
    return {
        path.relative_to(home).as_posix(): path.read_bytes()
        for path in sorted(home.rglob("*"))
        if path.is_file() and path.suffix != ".lock"
    }


def created_date_lines(caplog: pytest.LogCaptureFixture) -> list[dict[str, str]]:
    """The lines of DNO-R2, each as its fields. A line that is not made of fields fails."""
    found = [r for r in caplog.records if "created_date" in r.getMessage()]
    assert {record.levelno for record in found} <= {logging.WARNING}
    return [dict(part.split("=") for part in r.getMessage().split(" ")) for r in found]


def _line(seat: Seat, read: str, apart: str, orders: int = 1) -> dict[str, str]:
    """The six fields of the line."""
    return {
        "event": "dnse_created_date_differs",
        "connector": seat.connector.id,
        "environment": seat.connector.config.environment.value.lower(),
        "read": read,
        "apart": apart,
        "orders": str(orders),
    }


def _moved(row: dict[str, Any], seconds: float) -> str:
    """The ``createdDate`` of ``row``, moved by ``seconds``."""
    at = datetime.fromisoformat(row["createdDate"]) + timedelta(seconds=seconds)
    return at.isoformat(timespec="microseconds").replace("+00:00", "Z")


#: The second creation time less the first in seconds, and the word for it when it differs. The order
#: is created at 10:00:00 at DNSE, which is 03:00:00 in UTC.
APART: Final[tuple[tuple[float, str | None], ...]] = (
    (0, None), (0.4, None), (-0.4, None), (1, None), (-1, None),
    (1.000001, "under_1m"), (-1.000001, "under_1m"), (2, "under_1m"), (59.999999, "under_1m"),
    (60, "under_1h"), (-60, "under_1h"), (3599.999999, "under_1h"),
    (3600, "same_day"), (7200, "same_day"), (-36000, "same_day"), (50399, "same_day"),
    (-36001, "other_day"), (50400, "other_day"), (86400, "other_day"), (-864000, "other_day"),
)  # fmt: skip
#: What stands for a creation time that is not there or cannot be read.
NO_TIME: Final = (
    GONE,
    None,
    "",
    "yesterday",
    5,
    "9999-12-31T23:59:59Z",
    "0001-01-01T00:00:00+14:00",
)


async def the_time_decides_only_where_it_was_checked(
    desk: Desk,
    seat: Seat,
    base: ModuleType,
    patch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    *,
    listed: bool,
) -> None:
    """DNO-R2 as a table: before and after the gate, each difference, and each missing time, in the
    book, in the second read and in both. The content always fits."""
    sandbox = seat.connector.config.environment is Environment.SANDBOX
    second = seat.answer = SecondRead(seat.mock, listed=listed)
    number = await _filled(seat, desk.order("timed"))
    row = seat.mock._orders[number]
    created = row["createdDate"]
    caplog.set_level(logging.DEBUG)
    for checked in (False, True):
        patch.setattr(base, "_TIME_DECIDES", frozenset({Environment.SANDBOX} if checked else ()))
        for seconds, word in APART:
            caplog.clear()
            second.changes = {number: {"createdDate": _moved(row, seconds)}}
            if checked and sandbox and word is not None:
                await _does_not_fit(seat, None, "creation time")
                assert created_date_lines(caplog) == [], seconds
                continue
            assert len((await _fits(seat)).fills) == 1, seconds
            lines = [_line(seat, "executions" if listed else "detail", word)] if word else []
            assert created_date_lines(caplog) == lines, seconds
        caplog.clear()
        for value in NO_TIME:
            for first, other in ((created, value), (value, created), (value, value)):
                seat.mock._orders[number] = {**row, "createdDate": None if first is GONE else first}
                second.changes = {number: {"createdDate": other}}
                assert len((await _fits(seat)).fills) == 1, (first, other)
        assert created_date_lines(caplog) == []
        seat.mock._orders[number] = row


async def a_live_time_never_stops_a_read(
    desk: Desk, seat: Seat, base: ModuleType, caplog: pytest.LogCaptureFixture
) -> None:
    """DNO-R2 on live, with the constant as it is shipped: 1,000 drawn differences up to 400 days, and
    every missing time. The content fits, so the fill is always returned."""
    assert seat.connector.config.environment is Environment.LIVE
    assert Environment.LIVE not in base._TIME_DECIDES
    rng, second = random.Random(SEED), SecondRead(seat.mock, listed=True)
    seat.answer = second
    number = await _filled(seat, desk.order("live"))
    row = seat.mock._orders[number]
    drawn = [(rng.random() * 2 - 1) * 10 ** (rng.random() * 7.5) for _ in range(CASES)]
    for value in (*(_moved(row, seconds) for seconds in drawn), *NO_TIME):
        second.changes = {number: {"createdDate": value}}
        (fill,) = (await _fits(seat)).fills
        assert (fill.client_order_id, fill.qty) == ("live", desk.qty), value
    assert len(created_date_lines(caplog)) == sum(abs(seconds) > 1 for seconds in drawn)


async def one_line_for_one_read(
    desk: Desk,
    seat: Seat,
    base: ModuleType,
    patch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """DNO-R2, the log line: one for a read, about the largest difference, with the number of orders
    that differ. It has its six fields, and no line of any level has a value of an answer."""
    patch.setattr(base, "_TIME_DECIDES", frozenset())
    caplog.set_level(logging.DEBUG)
    second = seat.answer = SecondRead(seat.mock, listed=True)
    numbers = [await _filled(seat, desk.order(f"c-{index}")) for index in range(4)]
    note = {"metadata": {"note": "metadata-of-an-answer"}}

    def moved(*seconds: float) -> None:
        for number, away in zip(numbers, seconds, strict=True):
            at = _moved(seat.mock._orders[number], away)
            second.changes[number] = {"createdDate": at, **note}

    sandbox = seat.connector.config.environment is Environment.SANDBOX
    second.unlisted = {numbers[2]} if sandbox else set()  # on live DNSE must list them
    for seconds, read, apart, orders in (
        ((2, 0.5, -7200, 90), "detail" if sandbox else "executions", "same_day", 3),
        ((90, 2, 3, -100), "executions", "under_1h", 4),
        ((0, 1, 0, -2), "executions", "under_1m", 1),
        ((0, 0, 0, 0), "", "", 0),
    ):
        caplog.clear()
        moved(*seconds)
        page = await _fits(seat)
        assert page.fills
        wanted = [_line(seat, read, apart, orders)] if orders else []
        assert created_date_lines(caplog) == wanted, seconds
        row = seat.mock._orders[numbers[0]]
        for value in ("metadata", str(row["createdDate"])[:16], str(row["price"]), "10:0"):
            assert value not in "\n".join(r.getMessage() for r in _own(caplog, base)), value
        for number in numbers:
            assert number not in "\n".join(r.getMessage() for r in _own(caplog, base))
    # The line is there too when a later order of the same read does not fit.
    caplog.clear()
    moved(2, 0, 0, 0)
    second.changes[numbers[3]]["symbol"] = "HPG"
    await _does_not_fit(seat, None, "symbol")
    assert created_date_lines(caplog) == [_line(seat, "executions", "under_1m")]


def _own(caplog: pytest.LogCaptureFixture, base: ModuleType) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.name == base.__name__]


async def an_order_is_looked_for_5_minutes(desk: Desk, seat: Seat) -> None:
    """DNO-R3: the examples of the rule, then 1,000 drawn delays, clock differences and times of the
    read. An equal order of the book is the one that was sent when DNSE created it from the send to 5
    minutes after it. A clock of DNSE that is ahead moves that limit later, one that is behind moves it
    not at all."""
    rng, mock, sent_at = random.Random(SEED), seat.mock, seat.clock()
    order = desk.order("lost")
    ahead = took = timedelta(0)

    def answer(request: httpx.Request) -> httpx.Response | None:
        if not re.fullmatch(r"/accounts/[^/]+/orders", request.url.path):
            return None
        said: httpx.Response = mock.handler(request)
        mock.clock.advance(took)
        said.headers["date"] = format_datetime(mock.clock() + ahead, usegmt=True)
        return said

    def in_the_book(*created: float) -> None:
        """Equal orders that nobody here sent, each created so many seconds after the send."""
        mock._orders.clear()
        for seconds in created:
            body = {"symbol": order.symbol, "side": desk.words[0], "orderType": desk.words[2],
                    "price": 25000, "quantity": 100, "loanPackageId": 1}  # fmt: skip
            number = str(mock._create_order(body).json()["id"])
            at = sent_at + timedelta(seconds=seconds)
            mock._orders[number]["createdDate"] = at.isoformat().replace("+00:00", "Z")

    async def found(*created: float) -> bool:
        in_the_book(*created)
        mock.clock._now = sent_at + timedelta(minutes=1)
        state = await seat.connector.find_order(order, sent_at)
        assert state is None or state.client_order_id == "lost"
        return state is not None

    seat.answer = answer
    for minutes, seconds, wanted in (
        (0, 4 * 60 + 59, True),
        (0, 300, True),
        (0, 300.000001, False),
        (0, 301, False),
        (0, 3 * 3600, False),
        (4, 8 * 60, True),
        (4, 540, True),
        (4, 541, False),
        (-4, 300, True),
        (-4, 301, False),
        (-4, -240, True),
        (-4, -241, False),
    ):
        ahead = timedelta(minutes=minutes)
        assert await found(seconds) is wanted, (minutes, seconds)
    ahead = timedelta(0)
    assert await found(200, 301) is True  # one of the two is outside
    with pytest.raises(UnknownOrderState) as two:
        await found(200, 300)
    assert two.value.details["reason"] == "ambiguous"

    for case in range(CASES):
        slow = int(rng.random() * 61)
        away = int(rng.random() * (601 - slow)) - 300
        ahead, took = timedelta(seconds=away), timedelta(seconds=slow)
        first, last = min(0, away), 300 + max(0, away + slow)
        edge = (first, last)[int(rng.random() * 2)] + (-1, 0, 1)[int(rng.random() * 3)]
        created = edge if case % 2 else int(rng.random() * 1200) - 400
        assert await found(created) is (first <= created <= last), (away, slow, created)


async def through_the_service_an_order_is_looked_for_5_minutes(
    desk: Desk, service: ConnectorService, target: str, mock: Any, lose: Callable[[bool], None]
) -> None:
    """DNO-R3 through the service, on an account that may order. The answer to the order is lost. DNSE
    has an equal order, created 4:59 after the send: it is the one. Created 3 hours after it: none."""
    lose(True)
    with pytest.raises(VenueUnavailable):
        await service.submit(target, desk.order("lost"), dry_run=False)
    lose(False)
    (row,) = mock._orders.values()
    sent = dict(row)
    for seconds, wanted in ((4 * 60 + 59, "lost"), (3 * 3600, None)):
        row["createdDate"] = _moved(sent, seconds)
        state = await service.find_order(target, "lost")
        assert (state and state["client_order_id"]) == wanted, seconds


# ---------------------------------------------------------------------- DNO-R7 to DNO-R9, for DNSE

#: The reads of an order, by the end of their address, in the order in which they are made.
LIST, BAND, ACCOUNTS, PACKAGES = "/market/instruments", "/secdef", "/accounts", "/loan-packages"
_READS: Final = (LIST, BAND, ACCOUNTS, PACKAGES)
_CASH: Final = {"id": 5757, "initialRate": 1}
_MARGIN: Final = {"id": 1775, "initialRate": 0.5}
#: How a read ends that DNSE answers with the recorded error of this name.
_ENDS: Final = {
    "unavailable": "VENUE_UNAVAILABLE",
    "rate_limited": "CONNECTOR_RATE_LIMITED",
    "quota_used_up": "CONNECTOR_RATE_LIMITED",
    "unauthorized": "CONNECTOR_AUTH_FAILED",
    "not_found": "CONNECTOR_CONFIG",
}
#: What makes a good order one that is refused whatever DNSE answers.
_WRONG: Final[dict[str, dict[str, Any]]] = {
    "reduce only": {"reduce_only": True},
    "at the market": {"type": OrderType.MARKET, "limit_price": None},
    "another time in force": {"tif": TimeInForce.GTC},
    "part of a lot": {"qty": Decimal(150)},
    "between two ticks": {"limit_price": Decimal(25050)},
    "a future": {"symbol": "VN30F1M"},
    "reduce only and part of a lot": {"reduce_only": True, "qty": Decimal(150)},
}


def _one(rng: random.Random, items: Any) -> Any:
    return items[int(rng.random() * len(items))]


class Market:
    """What DNSE answers to the reads of an order. As it starts, DNSE lists every share, 25,000 VND is
    in the price band and there is a cash package. It is a ``Seat.answer``."""

    def __init__(self, seat: Seat) -> None:
        self.mock = seat.mock
        self.sandbox = seat.connector.config.environment is Environment.SANDBOX
        self.open_day()

    def open_day(self) -> None:
        self.band: dict[str, Any] = {"floorPrice": 20, "ceilingPrice": 30, "basicPrice": 25}
        self.packages: list[dict[str, Any]] = [_MARGIN, _CASH]
        #: The recorded error that a read gets, by the end of its address.
        self.fails: dict[str, str] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response | None:
        path, symbol = request.url.path, request.url.params.get("symbol")
        for end, name in self.fails.items():
            if request.method == "GET" and path.endswith(end):
                return self.mock._error(name)  # type: ignore[no-any-return]
        if path == LIST:
            stock = {"symbol": symbol, "marketId": "STO", "securityGroupId": "ST"}
            rows = [stock] if symbol != FUTURES["dnse"] else []
            return httpx.Response(200, json={"data": rows, "total": len(rows)})
        if path.endswith(BAND):
            row = {"symbol": path.split("/")[2], "boardId": "G1", **self.band}
            return httpx.Response(200, json=[row])
        if path.endswith(PACKAGES):
            return httpx.Response(200, json={"loanPackages": self.packages})
        return None

    def draw(self, rng: random.Random, price: Decimal) -> None:
        """Another day at DNSE: the band is drawn around ``price``, and one read may fail."""
        self.open_day()
        floor = price + _one(rng, (-5000, -5000, -100, 0, 0, 100))
        ceiling = max(floor, price + _one(rng, (5000, 5000, 100, 0, 0, -100)))
        self.band = {
            "floorPrice": str(floor / 1000),
            "ceilingPrice": str(ceiling / 1000),
            "basicPrice": str((floor + ceiling) / 2000),
            "securityStatus": _one(rng, ["NO_HALT"] * 9 + ["HALT"]),
            "symbolTradingSanctionStatusCode": _one(rng, ["NRM"] * 8 + ["SUS", "DTL"]),
        }
        if rng.random() < 0.1:
            self.band = _one(rng, [{}, {**self.band, "ceilingPrice": None}])
        self.packages = _one(rng, [[_MARGIN, _CASH], [_CASH], [_CASH], [_MARGIN], []])
        if rng.random() < 0.3:
            self.fails = {_one(rng, _READS): _one(rng, list(_ENDS))}

    def ends(self, order: OrderRequest, package: str | None = None) -> str:
        """How an order with a new id ends, as NOTES.md says; written apart from the connector."""
        limit_day = order.type is OrderType.LIMIT and order.tif is TimeInForce.DAY
        if order.reduce_only or not limit_day:
            return "ORDER_CONSTRAINT"
        # DNSE's sandbox has no market data: there a 404 of the first two reads says so.
        no_data = [end for end in (LIST, BAND) if self.fails.get(end) == "not_found"]
        no_data = no_data if self.sandbox else []
        if LIST in self.fails and LIST not in no_data:
            return _ENDS[self.fails[LIST]]
        if order.symbol == FUTURES["dnse"]:
            return "CONNECTOR_CONFIG"
        assert order.limit_price is not None
        if order.qty % 100 or order.limit_price % 100:
            return "ORDER_CONSTRAINT"
        if BAND in self.fails and BAND not in no_data:
            return _ENDS[self.fails[BAND]]
        prices = [self.band.get(name) for name in ("floorPrice", "ceilingPrice", "basicPrice")]
        if BAND not in no_data and None not in prices:
            if {"HALT", "SUS", "DTL"} & {str(value) for value in self.band.values()}:
                return "CONNECTOR_HALTED"
            floor, ceiling = (Decimal(str(price)) * 1000 for price in prices[:2])
            if not floor <= order.limit_price <= ceiling:
                return "ORDER_REJECTED"
        if ACCOUNTS in self.fails:
            return _ENDS[self.fails[ACCOUNTS]]
        if package is not None:
            return "ok" if package.isdigit() else "CONNECTOR_CONFIG"
        if PACKAGES in self.fails:
            return _ENDS[self.fails[PACKAGES]]
        return "ok" if _CASH in self.packages else "CONNECTOR_CONFIG"


class HandClocks:
    """The two clocks of a connector, moved by hand: ``base`` is its module, ``mock`` DNSE's stand-in
    with the clock that the connector tells the time by."""

    def __init__(self, base: ModuleType, patch: pytest.MonkeyPatch, mock: Any) -> None:
        self.wall, self.ticks = mock.clock, 1000.0
        patch.setattr(base, "time", SimpleNamespace(monotonic=lambda: self.ticks))

    def pass_(self, seconds: float) -> None:
        self.wall.advance(timedelta(seconds=seconds))
        self.ticks += seconds

    def set_(self, seconds: float) -> None:
        """Somebody sets the machine's clock, or the machine sleeps: only one of the two moves."""
        self.wall.advance(timedelta(seconds=seconds))


async def _said(call: Coroutine[Any, Any, Any]) -> tuple[str, str, Any]:
    """How a call ended: ``ok``, or the code, the words and the details of its refusal."""
    try:
        await call
    except Exception as wrong:  # an error without a code is a wrong end too
        code = getattr(wrong, "code", type(wrong).__name__)
        return code, str(wrong), getattr(wrong, "details", None)
    return "ok", "", None


def _asked(seat: Seat) -> list[tuple[str, str]]:
    """The method and the address of every request since the last look."""
    seen = [(request.method, str(request.url)) for request in seat.tape]
    seat.tape.clear()
    return seen


def _methods(seat: Seat) -> list[str]:
    return [method for method, _ in _asked(seat)]


async def _next_process(first: Seat, **options: str) -> Seat:
    """A seat of a later process, with the token that vth stored: it has read nothing yet."""
    config = first.connector.config
    seat = Seat(
        first.desk, type(first.connector), first.testing,
        mock=first.mock, environment=config.environment,
    )  # fmt: skip
    seat.connector.config = replace(config, options={**config.options, **options})
    await seat.connector.connect()
    assert seat.connector.restore_session(*first.connector.export_session())
    seat.answer = first.answer
    return seat


async def the_check_refuses_what_submit_refuses(desk: Desk, first: Seat) -> None:
    """DNO-R7: 1,000 drawn orders, bands, packages, used ids and failing reads. The check of one process
    and the ``submit`` of another, which makes no check of its own, end alike: the code, the words,
    the details and the reads. The check sends ``GET`` only. An order that passed is sent with one
    request."""
    rng, seen = random.Random(SEED), set()
    market = first.answer = Market(first)
    for case in range(CASES):
        order = desk.draw(rng, f"case{case}")
        if rng.random() < 0.4:
            order = replace(order, **_one(rng, list(_WRONG.values())))
        package = _one(rng, (None, None, None, "5757", "cash"))
        options = {} if package is None else {"loan_package_id": package}
        alone, checks = [await _next_process(first, **options) for _ in range(2)]
        market.draw(rng, order.limit_price or desk.price)
        ended, repeat = market.ends(order, package), False
        if ended == "ok" and rng.random() < 0.4:
            used = _one(
                rng, (order, replace(order, side=_other(order.side)), replace(order, note="x"))
            )
            for seat in (alone, checks):
                await seat.connector.submit(used)
            repeat = used == order
            ended = "ok" if repeat else "ORDER_DUPLICATE"
            market.fails = dict.fromkeys(_READS, "unavailable")
        _asked(alone), _asked(checks)
        refused = await _said(alone.connector.submit(order))
        checked = await _said(checks.connector.check_order(order))
        assert checked == refused, (order, market.__dict__)
        assert checked[0] == ended, (order, market.__dict__)
        sent, reads = _asked(alone), _asked(checks)
        assert {method for method, _ in reads} <= {"GET"}, order
        assert reads == [request for request in sent if request[0] == "GET"], order
        posts = [request for request in sent if request[0] != "GET"]
        assert len(posts) == (ended == "ok" and not repeat), order
        if ended == "ok":
            assert (await checks.connector.submit(order)).duplicate is repeat, order
            assert _asked(checks) == posts, order
        seen.add("repeat" if repeat else ended)
    assert seen == {
        "ok", "repeat", "ORDER_DUPLICATE", "ORDER_CONSTRAINT", "ORDER_REJECTED", "CONNECTOR_HALTED",
        *_ENDS.values(),
    }  # fmt: skip


def _other(side: Side) -> Side:
    return Side.SELL if side is Side.BUY else Side.BUY


async def every_refusal_comes_at_the_check(desk: Desk, first: Seat) -> None:
    """DNO-R7, each refusal of ``submit`` once: its code at the check, the reads before it, no other
    request, and the same words from ``submit``. The first row is the example of the rule."""
    market = first.answer = Market(first)
    up_to = {None: 0, LIST: 1, BAND: 2, ACCOUNTS: 3, PACKAGES: 4}
    halted = {**market.band, "securityStatus": "HALT"}
    table: list[tuple[dict[str, Any], dict[str, Any], dict[str, str], str, str | None]] = [
        ({"reduce_only": True}, {}, {}, "ORDER_CONSTRAINT", None),
        (_WRONG["at the market"], {}, {}, "ORDER_CONSTRAINT", None),
        (_WRONG["another time in force"], {}, {}, "ORDER_CONSTRAINT", None),
        (_WRONG["a future"], {}, {}, "CONNECTOR_CONFIG", LIST),
        (_WRONG["part of a lot"], {}, {}, "ORDER_CONSTRAINT", LIST),
        (_WRONG["between two ticks"], {}, {}, "ORDER_CONSTRAINT", LIST),
        ({}, {"band": halted}, {}, "CONNECTOR_HALTED", BAND),
        ({"limit_price": Decimal(30100)}, {}, {}, "ORDER_REJECTED", BAND),
        ({"limit_price": Decimal(19900)}, {}, {}, "ORDER_REJECTED", BAND),
        ({}, {}, {"account_no": "none"}, "CONNECTOR_CONFIG", ACCOUNTS),
        ({}, {}, {"loan_package_id": "cash"}, "CONNECTOR_CONFIG", ACCOUNTS),
        ({}, {"packages": [_MARGIN]}, {}, "CONNECTOR_CONFIG", PACKAGES),
        ({}, {"packages": [{"id": "x", "initialRate": 1}]}, {}, "ValueError", PACKAGES),
        *(({}, {"fails": {end: "unavailable"}}, {}, "VENUE_UNAVAILABLE", end) for end in _READS),
    ]
    for changes, day, options, code, last in table:
        market.open_day()
        for name, value in day.items():
            setattr(market, name, value)
        order = desk.order("c-1", **changes)
        said = []
        for call in ("check_order", "submit"):
            seat = await _next_process(first, **options)
            said.append(await _said(getattr(seat.connector, call)(order)))
            assert said[-1][0] == code, (call, changes, day, options, said)
            assert _methods(seat) == ["GET"] * up_to[last], (call, changes, day, options)
        assert said[0] == said[1], (changes, day, options)
    market.open_day()

    # A sign-in that is missing, or a token that is over: no request at all.
    seat = await _next_process(first)
    seat.connector.drop_session()
    for call in (
        seat.connector.check_order(desk.order("c-1")),
        seat.connector.submit(desk.order("c-1")),
        seat.connector.check_cancel("c-1"),
        seat.connector.cancel("c-1"),
    ):
        assert (await _said(call))[0] == "CONNECTOR_AUTH_REQUIRED"
    assert _asked(seat) == []


async def submit_uses_only_its_own_check(
    desk: Desk, first: Seat, base: ModuleType, patch: pytest.MonkeyPatch
) -> None:
    """DNO-R8: 1,000 drawn calls about two ids at a time and three contents, with time between them, a
    clock that is set, and a price band that moves. An order whose own latest check passed at most 60
    seconds before is sent with one request and no read, whatever the band is now. Every other order
    is checked again, and sent only when that check passes."""
    rng, seen = random.Random(SEED), set()
    market = first.answer = Market(first)
    clocks = HandClocks(base, patch, first.mock)
    held: dict[str, tuple[OrderRequest, Any, float]] = {}
    sent: dict[str, OrderRequest] = {}
    contents = [
        desk.order("any"),
        desk.order("any", limit_price=Decimal(27000)),
        desk.order("any", qty=Decimal(200)),
    ]
    seat, names = first, ["first", "second"]
    for case in range(CASES):
        if case % 100 == 0:  # the token lives 8 hours, and a new process knows no check
            first.connector._session.expires_at = clocks.wall() + timedelta(hours=8)
            seat = await _next_process(first)
            held.clear(), sent.clear()
        if rng.random() < 0.3:
            market.band["ceilingPrice"] = _one(rng, (26, 30))
        if rng.random() < 0.1:
            clocks.set_(_one(rng, (-90, -30, -1, 30, 61)))
        clocks.pass_(_one(rng, (0, 0, 0, 1, 29, 30, 59, 60, 60.000001, 61)))
        slot = int(rng.random() * 2)
        if names[slot] in sent and rng.random() < 0.7:  # most ids are used once
            names[slot] = f"id{case}"
        name = names[slot]
        order = replace(_one(rng, contents), client_order_id=name)
        if name in held and rng.random() < 0.7:  # most checks are about the order that follows
            order = held[name][0]
        allowed = market.ends(order) == "ok"
        _asked(seat)
        if rng.random() < 0.5:
            ended = (await _said(seat.connector.check_order(order)))[0]
            methods = _methods(seat)
            assert "POST" not in methods, case
            held.pop(name, None)
            if name in sent:
                assert (ended, methods) == ("ok" if sent[name] == order else "ORDER_DUPLICATE", [])
                continue
            assert ended == ("ok" if allowed else "ORDER_REJECTED"), case
            if allowed:
                held[name] = (order, clocks.wall(), clocks.ticks)
            continue
        checked = held.pop(name, None)
        ended, methods = (await _said(seat.connector.submit(order)))[0], _methods(seat)
        if name in sent:
            assert (ended, methods) == ("ok" if sent[name] == order else "ORDER_DUPLICATE", [])
            seen.add("used id")
            continue
        fresh = checked is not None and checked[0] == order
        if checked is not None:
            age = (clocks.wall() - checked[1]).total_seconds()
            fresh = fresh and 0 <= age <= 60 and clocks.ticks - checked[2] <= 60
            edge = {60.0: "at 60 s", 60.000001: "just over 60 s"}.get(age, "")
            seen.add(edge if checked[0] == order else "other content")
        if fresh:
            assert (ended, methods) == ("ok", ["POST"]), (case, order, checked)
            seen.add("sent at once" if allowed else "sent at once, the band moved")
        else:
            assert methods[0] == "GET", (case, order, checked)
            assert methods.count("POST") == allowed, (case, order, checked)
            assert ended == ("ok" if allowed else "ORDER_REJECTED"), case
            seen.add("checked again")
        if ended == "ok":
            sent[name] = order
    assert seen - {""} == {
        "used id", "other content", "sent at once", "sent at once, the band moved", "checked again",
        "at 60 s", "just over 60 s",
    }, seen  # fmt: skip


@contextmanager
def another_key(seat: Seat) -> Iterator[None]:
    """The connector has the key of another account, one that DNSE does not take here."""
    connector = seat.connector
    own = connector._key, connector._secret
    connector._key, connector._secret = "another key", "another secret"
    try:
        yield
    finally:
        connector._key, connector._secret = own


async def an_order_leaves_after_its_own_check_only(
    desk: Desk, first: Seat, base: ModuleType, patch: pytest.MonkeyPatch
) -> None:
    """DNO-R8 by its examples: 59 and 60 seconds, 1 second more, other content, a check that is used
    twice, one that is asked again and refused, another key, each clock alone, a token that is over,
    and checks that nobody uses."""
    market = first.answer = Market(first)
    clocks = HandClocks(base, patch, first.mock)
    order, reads = desk.order("c-1"), ["GET"] * 4

    async def checked() -> Seat:
        seat = await _next_process(first)
        await seat.connector.check_order(order)
        assert _methods(seat) == reads
        return seat

    async def ends(seat: Seat, asked: OrderRequest, *methods: str, code: str = "ok") -> None:
        assert (await _said(seat.connector.submit(asked)))[0] == code, methods
        assert _methods(seat) == list(methods)

    # A second check of the same process reads the account and the package from memory.
    again = ["GET"] * 2
    for seconds, methods in ((0, ()), (59, ()), (60, ()), (60.000001, again), (61, again)):
        seat = await checked()
        clocks.pass_(seconds)
        await ends(seat, order, *methods, "POST")

    seat = await checked()
    await ends(seat, replace(order, limit_price=Decimal(99000)), *again, code="ORDER_REJECTED")
    await ends(seat, order, *again, "POST")  # that submit used the check up

    for other in (
        replace(order, qty=Decimal(200)), replace(order, side=Side.SELL), replace(order, note="x"),
        replace(order, limit_price=Decimal(25100)), replace(order, client_order_id="c-2"),
    ):  # fmt: skip
        await ends(await checked(), other, *again, "POST")
    await ends(await checked(), replace(order, symbol="HPG"), "GET", "GET", "GET", "POST")

    # Used once: the order is refused by DNSE, and the same id is checked again before it is sent.
    seat = await checked()
    first.mock.reject_next_order_with_code("OA-003")
    await ends(seat, order, "POST", code="ORDER_REJECTED")
    await ends(seat, order, *again, "POST")
    await ends(seat, order)  # a repeat of the order that was sent

    # The latest answer counts: the band moved, and the second check refused.
    seat = await checked()
    market.band["ceilingPrice"] = 24
    assert (await _said(seat.connector.check_order(order)))[0] == "ORDER_REJECTED"
    market.open_day()
    _asked(seat)
    await ends(seat, order, *again, "POST")

    # The machine's clock is set back, or it goes on while the other one stands still.
    for wall, ticks, methods in ((-1, 0, again), (-30, 61, again), (61, 0, again), (30, 30, ())):
        seat = await checked()
        clocks.set_(wall)
        clocks.ticks += ticks
        await ends(seat, order, *methods, "POST")
        clocks.set_(-min(wall, 0))

    # The check was made for the account of another key.
    seat = await checked()
    with another_key(seat):
        await ends(seat, order, *again, "POST", code="CONNECTOR_AUTH_REQUIRED")

    # The token ends after the check: the one refusal that ``submit`` makes alone.
    seat = await checked()
    seat.connector._session.expires_at = clocks.wall()
    await ends(seat, order, code="CONNECTOR_AUTH_REQUIRED")

    # Checks that nobody uses do not pile up.
    seat = await _next_process(first)
    for number in range(200):
        await seat.connector.check_order(desk.order(f"dry{number}"))
        clocks.pass_(1)
        assert len(seat.connector._checked_orders) <= 61


async def a_check_changes_no_request(desk: Desk, first: Seat) -> None:
    """What is sent for an order and a cancel is the same with a check before it and without one, byte
    by byte and in the same order: the reads, then the write."""
    first.answer = Market(first)
    fields = fields_of(desk, first.testing)
    tapes = []
    for checks in (False, True):
        seat = await _next_process(first)
        first.mock._next_order = 1001
        with counted_nonces():
            for name in ("c-1", "c-2"):
                order = desk.order(name, limit_price=Decimal("25000.00"))
                if checks:
                    await seat.connector.check_order(order)
                await seat.connector.submit(order)
            if checks:
                await seat.connector.check_cancel("c-1")
            await seat.connector.cancel("c-1")
        tapes.append([document(request, fields) for request in seat.tape])
    assert tapes[0] == tapes[1]
    assert [request["method"] for request in tapes[0]] == [
        *["GET"] * 4, "POST", *["GET"] * 2, "POST", "GET", "DELETE",
    ]  # fmt: skip
    assert "body" not in tapes[0][-1]


_OPEN: Final = ("Pending", "PendingNew", "New", "PartiallyFilled")


async def a_cancel_follows_its_check(
    desk: Desk, first: Seat, base: ModuleType, patch: pytest.MonkeyPatch
) -> None:
    """DNO-R9: 1,000 drawn orders in drawn states, with a content that is the order's or another one,
    some unknown here, in the process that sent them or a new one. A check passes for an open order
    that is the one that was sent. A cancel at most 60 seconds after its check is one request, and
    every other cancel reads the order first and is sent only when that check passes."""
    rng, seen = random.Random(SEED), set()
    clocks = HandClocks(base, patch, first.mock)
    statuses = first.testing.VENUE_STATUSES
    for case in range(CASES):
        if case % 50 == 0:
            first.connector._session.expires_at = clocks.wall() + timedelta(hours=8)
            sender = await _next_process(first)
        order = desk.draw(rng, f"case{case}")
        number, seat = str((await sender.connector.submit(order)).venue_order_id), sender
        known = rng.random() < 0.9
        if later := not known or rng.random() < 0.3:
            seat = await _next_process(first)
            if known:
                seat.connector.remember_orders({order.client_order_id: (number, order)})

        def at_dnse(seat: Seat = seat, order: OrderRequest = order, number: str = number) -> bool:
            """DNSE's order gets a drawn state and content; whether it can be cancelled."""
            same = rng.random() < 0.7
            now_holds(seat.mock, desk, number, order if same else _another(desk, rng, order))
            status = _one(rng, (*_OPEN, *_OPEN, *statuses))
            seat.mock._orders[number]["orderStatus"] = status
            return same and status in _OPEN

        name, good = order.client_order_id, at_dnse()
        reads = ["GET"] * (1 + later) if known else []
        _asked(seat)
        checked = rng.random() < 0.8
        if checked:
            ended = (await _said(seat.connector.check_cancel(name)))[0]
            assert ended == ("ok" if known and good else "ORDER_UNKNOWN"), (case, order)
            assert _methods(seat) == reads, case
            reads = reads[:1]
        passed, away = checked and known and good, _one(rng, (0, 1, 59, 60, 60.000001, 61))
        clocks.pass_(away)
        if rng.random() < 0.3:
            good = at_dnse()  # it changed after the check
        ended = (await _said(seat.connector.cancel(name)))[0]
        if passed and away <= 60:
            assert (ended, _methods(seat)) == ("ok", ["DELETE"]), (case, away)
            seen.add("cancelled at once")
        else:
            sent = known and good
            assert ended == ("ok" if sent else "ORDER_UNKNOWN"), (case, away)
            assert _methods(seat) == [*reads, *["DELETE"] * sent], (case, away)
            seen.add(f"checked again: {ended}")
    assert seen == {"cancelled at once", "checked again: ok", "checked again: ORDER_UNKNOWN"}


async def a_cancel_leaves_after_its_own_check_only(
    desk: Desk, first: Seat, base: ModuleType, patch: pytest.MonkeyPatch
) -> None:
    """DNO-R9 by its examples: open and filled, 60 seconds and 1 second more, a check that is used
    twice, one that is asked again and refused, another id, another key, a number that names another
    order now, an order remembered anew, a token that is over."""
    clocks = HandClocks(base, patch, first.mock)
    order = desk.order("c-1")

    async def sent(status: str = "New") -> tuple[Seat, dict[str, Any]]:
        seat = await _next_process(first)
        for name in ("c-1", "c-2"):
            number = str((await seat.connector.submit(replace(order, client_order_id=name)))
                         .venue_order_id)  # fmt: skip
            first.mock._orders[number]["orderStatus"] = status
        _asked(seat)
        return seat, first.mock._orders[str(int(number) - 1)]

    async def ends(seat: Seat, call: str, name: str, *methods: str, code: str = "ok") -> None:
        assert (await _said(getattr(seat.connector, call)(name)))[0] == code, (call, name)
        assert _methods(seat) == list(methods), (call, name)

    unknown = "ORDER_UNKNOWN"
    seat, row = await sent()
    await ends(seat, "check_cancel", "c-1", "GET")
    await ends(seat, "cancel", "c-1", "DELETE")
    await ends(seat, "cancel", "c-1", "GET", code=unknown)  # the check is used up; it is cancelled
    for status in ("Filled", "Canceled", "Rejected", "Expired", "PendingCancel"):
        seat, row = await sent(status)
        for call in ("check_cancel", "cancel"):
            await ends(seat, call, "c-1", "GET", code=unknown)
    for name in ("never", "1001", "dnse-1001"):
        for call in ("check_cancel", "cancel"):
            await ends(seat, call, name, code=unknown)

    for seconds, methods in ((60, ()), (60.000001, ("GET",)), (61, ("GET",))):
        seat, row = await sent()
        await ends(seat, "check_cancel", "c-1", "GET")
        clocks.pass_(seconds)
        await ends(seat, "cancel", "c-1", *methods, "DELETE")

    seat, row = await sent()
    await ends(seat, "check_cancel", "c-1", "GET")
    await ends(seat, "cancel", "c-2", "GET", "DELETE")  # the check of another id
    row["orderStatus"] = "Filled"
    await ends(seat, "check_cancel", "c-1", "GET", code=unknown)
    await ends(seat, "cancel", "c-1", "GET", code=unknown)  # the latest answer counts

    seat, row = await sent()
    await ends(seat, "check_cancel", "c-1", "GET")
    first.mock._next_order = row["id"]  # DNSE gives the number again
    await seat.connector.submit(replace(order, client_order_id="c-3"))
    _asked(seat)
    await ends(seat, "cancel", "c-1", code=unknown)

    seat, row = await sent()
    await ends(seat, "check_cancel", "c-1", "GET")
    with another_key(seat):
        await ends(seat, "cancel", "c-1", "GET", code="CONNECTOR_AUTH_FAILED")
    await ends(seat, "cancel", "c-1", "GET", "DELETE")

    # Another process sent the orders. The check was about DNSE's first number and the content then.
    _, row = await sent()
    number, following = str(row["id"]), str(int(row["id"]) + 1)
    for then, code, methods in (
        ((following, order), "ok", ("GET", "DELETE")),
        ((number, replace(order, limit_price=Decimal(25100))), unknown, ("GET",)),
    ):
        seat = await _next_process(first)
        await seat.connector.account()
        seat.connector.remember_orders({"c-1": (number, order)})
        _asked(seat)
        await ends(seat, "check_cancel", "c-1", "GET")
        seat.connector.remember_orders({"c-1": then})
        await ends(seat, "cancel", "c-1", *methods, code=code)

    seat, row = await sent()
    await ends(seat, "check_cancel", "c-1", "GET")
    seat.connector._session.expires_at = clocks.wall()
    await ends(seat, "cancel", "c-1", code="CONNECTOR_AUTH_REQUIRED")


class NextCore:
    """vth's connector service as it calls a connector that has both checks (FINAL-7201): the check
    while only ``GET`` may leave, then the line in the journal, then the order or the cancel. A dry run
    ends after the check."""

    def __init__(self, seat: Seat) -> None:
        self.seat, self.journal = seat, []  # type: tuple[Seat, list[str]]
        assert all(callable(getattr(seat.connector, n)) for n in ("check_order", "check_cancel"))

    async def _check(self, call: Coroutine[Any, Any, Any]) -> None:
        before = len(self.seat.tape)
        try:
            assert await call is None
        finally:
            assert {request.method for request in self.seat.tape[before:]} <= {"GET"}

    async def submit(self, order: OrderRequest, *, dry_run: bool = False) -> Any:
        await self._check(self.seat.connector.check_order(order))
        if dry_run:
            return None
        self.journal.append(f"order {order.client_order_id}")
        return await self.seat.connector.submit(order)

    async def cancel(self, name: str) -> None:
        await self._check(self.seat.connector.check_cancel(name))
        self.journal.append(f"cancel {name}")
        await self.seat.connector.cancel(name)


async def a_caller_that_checks_first_stores_no_refused_order(desk: Desk, first: Seat) -> None:
    """The plugin with ``NextCore``: a refused order or cancel is in no journal, a dry run sends nothing,
    and an order and a cancel are each one write after their reads."""
    first.answer = Market(first)
    seat = await _next_process(first)
    core = NextCore(seat)
    for index, wrong in enumerate(_WRONG.values()):
        for dry_run in (True, False):
            ended = await _said(core.submit(desk.order(f"wrong{index}", **wrong), dry_run=dry_run))
            assert ended[0] in ("ORDER_CONSTRAINT", "CONNECTOR_CONFIG"), wrong
    assert (await _said(core.cancel("wrong0")))[0] == "ORDER_UNKNOWN"
    assert (core.journal, set(_methods(seat))) == ([], {"GET"})
    good = desk.order("c-1")
    await core.submit(good, dry_run=True)
    assert set(_methods(seat)) == {"GET"}
    assert (await core.submit(good)).venue_order_id
    assert _methods(seat) == ["GET", "GET", "POST"]
    await core.cancel("c-1")
    assert _methods(seat) == ["GET", "DELETE"]
    assert core.journal == ["order c-1", "cancel c-1"]
    number = str((await core.submit(desk.order("c-2"))).venue_order_id)
    seat.mock.fill(number)
    assert (await _said(core.cancel("c-2")))[0] == "ORDER_UNKNOWN"
    assert core.journal == ["order c-1", "cancel c-1", "order c-2"]
    assert seat.cancels == []


class Rules(DemoOnly):
    """Subclass it as ``Test<Name>`` and set the four values."""

    #: The core's class of the same id, ``<module>:<class>`` below its venues.
    core_class: ClassVar[str]

    def saved(self) -> dict[str, Any]:
        """What the core's class sent (``fixtures/requests.json`` of the plugin's copy)."""
        path = Path(str(self.testing.__file__)).parent / "fixtures" / "requests.json"
        walks: dict[str, dict[str, Any]] = json.loads(path.read_text("utf-8"))["connectors"]
        return walks[self.connector_class.id]

    # ------------------------------------------------------------------ SPL-R1

    def test_r1_every_request_equals_the_one_the_core_sent(self) -> None:
        cls = as_it_was_saved(self.desk, self.connector_class)
        ours, core = record(self.desk, cls, self.testing), self.saved()
        assert [step["step"] for step in ours["steps"]] == [s["step"] for s in core["steps"]]
        for mine, saved in zip(ours["steps"], core["steps"], strict=True):
            assert mine == saved, mine["step"]
        assert ours["drawn"]["orders"] == CASES
        assert ours["drawn"] == core["drawn"]

    def test_r1_drawn_orders_equal_those_of_the_core_that_is_installed(self) -> None:
        """The same 1,000 orders side by side, while the core still has the class."""
        module, _, name = self.core_class.partition(":")
        venues = "vector_trading.connectors.venues"
        core = getattr(pytest.importorskip(f"{venues}.{module}"), name)
        testing = importlib.import_module(f"{venues}.{self.venue}.testing")
        sides = []
        for cls, side in ((self.connector_class, self.testing), (core, testing)):
            with counted_nonces():
                sides.append(run(drawn(self.desk, cls, side, Environment.SANDBOX)))
        assert len(sides[0]) == CASES
        for number, (mine, theirs) in enumerate(zip(*sides, strict=True)):
            assert mine == theirs, f"order {number}"

    def test_r1_the_same_number_written_otherwise_is_another_request(self) -> None:
        """The refused case: ``100.0`` for ``100``, or the signed fields in another order."""
        url, fields = "https://venue.invalid/order", fields_of(self.desk, self.testing)

        def shown(query: str, body: str) -> dict[str, Any]:
            return document(httpx.Request("POST", f"{url}?{query}", content=body), fields)

        right = shown("a=1&b=2", '{"quantity":100}')
        assert right == shown("a=1&b=2", '{"quantity":100}')
        assert right != shown("a=1&b=2", '{"quantity":100.0}')
        assert right != shown("b=2&a=1", '{"quantity":100}')

    # ------------------------------------------------------------------ SPL-R2

    def test_r2_the_amount_is_sent_as_it_was_asked(self) -> None:
        desk, rng = self.desk, random.Random(SEED)

        async def work() -> None:
            for block in range(CASES // 100):
                seat = await self.signed_in()
                for number in range(100):
                    order = desk.draw(rng, f"case{block}x{number}")
                    before = len(seat.orders)
                    await seat.connector.submit(order)
                    (request,) = seat.orders[before:]
                    sent = desk.sent(request)
                    symbol, side, kind, price, qty = (sent.get(key) for key in desk.keys)
                    buy, sell, limit, market = desk.words
                    assert symbol == order.symbol
                    assert side == (buy if order.side.value == "BUY" else sell)
                    assert kind == (limit if order.limit_price is not None else market) or (
                        # OKX names an immediate limit order by its time in force.
                        self.venue == "okx" and kind == order.tif.value.lower()
                    )
                    for text, value in ((qty, order.qty), (price, order.limit_price)):
                        if value is None:
                            assert text is None
                            continue
                        assert re.fullmatch(r"\d+(\.\d+)?", str(text)), (order, text)
                        assert Decimal(str(text)) == value, (order, text)

        run(work())

    def test_r2_an_amount_between_two_steps_or_ticks_is_refused_before_a_request(self) -> None:
        desk, rng = self.desk, random.Random(SEED)

        async def work() -> None:
            seat = await self.signed_in()
            for number in range(CASES):
                part = Decimal(1 + int(rng.random() * 999)) / 1000
                if number % 2:
                    qty = desk.step * (desk.steps[0] + int(rng.random() * 1000)) + desk.step * part
                    order = desk.order(f"case{number}", qty=qty)
                else:
                    tick = desk.ticks[0] + int(rng.random() * (desk.ticks[1] - desk.ticks[0]))
                    order = desk.order(f"case{number}", limit_price=desk.tick * (tick + part))
                with pytest.raises(ConstraintViolation) as refused:
                    await seat.connector.submit(order)
                assert refused.value.code == "ORDER_CONSTRAINT"
                assert seat.orders == [], order

        run(work())

    # ------------------------------------------------------------------ SPL-R3

    def _drawn_answer(self, rng: random.Random) -> Any:
        """What a venue or a network may do with an order request: any answer, or none."""
        codes: list[Any] = [
            0, -1, -1003, -1021, -2010, -2015, 1, 10002, 10006, 10016, 170131, "0", "1", "50011",
            "50013", "50102", "50110", "51008", "51016", "OA-400", "OA-401", "OA-500", None, "",
        ]  # fmt: skip
        failures: list[type[httpx.TransportError]] = [
            httpx.ReadTimeout, httpx.WriteTimeout, httpx.ReadError, httpx.RemoteProtocolError,
            httpx.ConnectError, httpx.ConnectTimeout,
        ]  # fmt: skip

        def pick(items: list[Any]) -> Any:
            return items[int(rng.random() * len(items))]

        shape = pick(["fail", "text", "empty", "json", "json", "json", "json"])
        status = pick([200, 200, 201, 302, 400, 401, 403, 404, 408, 409, 418, 429, 500, 502, 504])
        failure, code, row_code = pick(failures), pick(codes), pick(codes)
        rows = pick([[], [{}], [{"sCode": row_code, "sMsg": "x"}], None, "x"])

        def answer(request: httpx.Request) -> httpx.Response:
            if shape == "fail":
                raise failure("no answer", request=request)
            if shape == "text":
                return httpx.Response(status, text="<html>no</html>")
            if shape == "empty":
                return httpx.Response(status)
            body = {"code": code, "msg": "x", "retCode": code, "retMsg": "x", "message": "x"}
            return httpx.Response(status, json={**body, "data": rows, "result": rows})

        return answer

    def test_r3_one_submit_makes_at_most_one_order_request_whatever_the_answer(self) -> None:
        rng = random.Random(SEED)

        async def work() -> set[str]:
            seen = set()
            seat = await self.signed_in()
            for number in range(CASES):
                before = len(seat.orders)
                seat.answer = fails(seat, self.desk.create, self._drawn_answer(rng))
                try:
                    await seat.connector.submit(self.desk.order(f"case{number}"))
                    ended = "ok"
                except Exception as exc:  # the service reads any other error as an unknown order
                    ended = getattr(exc, "code", type(exc).__name__)
                seen.add(ended)
                sent = len(seat.orders) - before
                assert sent <= 1, f"case {number}: {sent} order requests, ended {ended}"
                if not seat.connector.authenticated:  # a refused key ends the session
                    seat = await self.signed_in()
            return seen

        assert {self.desk.lost.code, "CONNECTOR_RATE_LIMITED"} <= run(work())

    def test_r3_an_order_without_an_answer_is_unknown(self) -> None:
        async def work() -> None:
            seat = await self.signed_in()
            seat.answer = fails(seat, self.desk.create, lost)
            with pytest.raises(self.desk.lost) as unknown:
                await seat.connector.submit(self.desk.order("lost"))
            assert "unknown" in str(unknown.value) or "may have" in str(unknown.value)
            assert len(seat.orders) == 1

        run(work())

    @property
    def _target(self) -> str:
        return f"{self.connector_class.id}:main"

    def _service(
        self, home: Path, mock: Any, handle: Callable[[httpx.Request], httpx.Response]
    ) -> ConnectorService:
        """The core's service with this connector alone; ``handle`` stands for the network."""
        desk, connector_id = self.desk, self.connector_class.id
        return ConnectorService(
            home, clock=mock.clock if desk.venue == "dnse" else mock.client_clock,
            overrides={connector_id: fields_of(desk, self.testing)},
            connectors={connector_id: self.connector_class},
            demo_transport=httpx.MockTransport(handle), order_proof=lambda _id, _cls: None,
        )  # fmt: skip

    async def _sign_in(self, vth: ConnectorService) -> None:
        if (await vth.auth(self._target))["step"] is not None:
            await vth.auth(self._target, {"otp_type": "email_otp"})
            code = {"otp_type": "email_otp", "passcode": self.testing.OTP_CODE}
            await vth.auth(self._target, code)

    async def _add_account(self, vth: ConnectorService) -> None:
        """An account that may order, signed in, whose cap is the worth of the desk's good order."""
        desk = self.desk
        caps = {"max_order_value": desk.price * desk.qty, "caps_currency": desk.currency}
        vth.add_account(self._target, environment="SANDBOX", **caps)
        await self._sign_in(vth)
        if ORDER_ROWS[self.connector_class.id].right is Right.AFTER_ENABLE:
            vth.enable_live(self._target, **caps)

    def test_r3_vth_never_sends_an_order_without_an_answer_again(self, tmp_path: Path) -> None:
        """Through the connector service: the venue took the order, the answer was lost, and the
        same id again is ``ORDER_UNKNOWN`` with no second order request, in a new process too."""
        desk, target, order = self.desk, self._target, self.desk.order("lost")
        mock, orders = stand_in(desk, self.testing, Environment.SANDBOX), []

        def handle(request: httpx.Request) -> httpx.Response:
            response: httpx.Response = mock.handler(request)
            if desk.matches(desk.create, request):
                orders.append(request)
                return lost(request)
            return response

        async def work() -> None:
            async with self._service(tmp_path, mock, handle) as vth:
                await self._add_account(vth)
                with pytest.raises(desk.lost):
                    await vth.submit(target, order, dry_run=False)
                assert len(orders) == 1
                with pytest.raises(UnknownOrderState):
                    await vth.submit(target, order, dry_run=False)
            async with self._service(tmp_path, mock, handle) as vth:
                await self._sign_in(vth)
                with pytest.raises(UnknownOrderState):
                    await vth.submit(target, order, dry_run=False)
            assert len(orders) == 1

        run(work())

    # ------------------------------------------------------------------ SPL-R4

    def limits(self) -> list[str]:
        """The names of the recorded answers that say a limit is used up."""
        errors = self.testing.fixture("errors")
        return [name for name in ("rate_limited", "quota_used_up") if name in errors]

    def test_r4_a_used_up_limit_is_a_rate_limit_and_the_sign_in_stays(self) -> None:
        async def work() -> None:
            for name in self.limits():
                seat = await self.signed_in()
                recorded = self.testing.fixture("errors")[name]
                reply = httpx.Response(
                    recorded["status"], json=recorded["body"], headers=recorded.get("headers") or {}
                )
                seat.answer = fails(seat, self.desk.create, lambda _request, r=reply: r)
                with pytest.raises(RateLimited) as limited:
                    await seat.connector.submit(self.desk.order("limited"))
                assert limited.value.code == "CONNECTOR_RATE_LIMITED", name
                assert len(seat.orders) == 1, name
                assert seat.connector.authenticated, name
                # The sign-in is still good: the next order goes out with no new sign-in.
                seat.answer, before = None, len(seat.tape)
                await seat.connector.submit(self.desk.order("next"))
                assert len(seat.orders) == 2, name
                assert not any("/registration/" in r.url.path for r in seat.tape[before:])

        assert self.limits()
        run(work())

    # ------------------------------------------------------------------ SPL-R5

    async def _pages(self, seat: Seat, cursor: str | None) -> tuple[list[Any], str | None]:
        """Every fill after ``cursor`` and the last cursor."""
        found: list[Any] = []
        while True:
            page = await seat.connector.fills_since(cursor)
            if not page.fills:
                return found, page.cursor
            found += page.fills
            cursor = page.cursor

    def test_r5_two_fills_of_one_order_are_read_once(self) -> None:
        """The example of the rule: an order of three parts fills one part, then two."""

        async def work() -> None:
            seat, part = await self.signed_in(), self.desk.step * self.desk.steps[0]
            order = self.desk.order("parts", qty=part * 3)
            ack = await seat.connector.submit(order)
            for size in (part, part * 2):
                seat.fill_part(order, ack.venue_order_id, size)
            first = await seat.connector.fills_since(None)
            assert [fill.qty for fill in first.fills] == [part, part * 2]
            assert {fill.client_order_id for fill in first.fills} == {"parts"}
            again = await seat.connector.fills_since(first.cursor)
            assert (again.fills, again.cursor) == ((), first.cursor)

        run(work())

    def test_r5_a_fill_is_given_once_and_its_quantity_never_changes(self) -> None:
        """Drawn orders fill in drawn parts while a reader with a cursor reads at drawn moments."""
        desk, rng = self.desk, random.Random(SEED)

        async def work() -> None:
            seat, cursor, given, made = await self.signed_in(), None, [], []
            for case in range(CASES):
                if case % 25 == 0:
                    seat, cursor, given, made = await self.signed_in(), None, [], []
                parts = [
                    desk.step * (desk.steps[0] + int(rng.random() * 50))
                    for _ in range(1 + int(rng.random() * 3))
                ]
                order = desk.order(f"case{case}", qty=sum(parts, Decimal(0)))
                ack = await seat.connector.submit(order)
                for part in parts:
                    seat.fill_part(order, ack.venue_order_id, part)
                    made.append((order.client_order_id, part))
                    if rng.random() < 0.5:
                        continue
                    fresh, cursor = await self._pages(seat, cursor)
                    given += fresh
                    assert [(f.client_order_id, f.qty) for f in given] == made, f"case {case}"
                    assert len({f.fill_id for f in given}) == len(given), f"case {case}"
            whole, _ = await self._pages(seat, None)
            assert whole[: len(given)] == given

        run(work())

    # ------------------------------------------------------------------ SPL-R6

    def test_r6_a_word_the_table_does_not_know_is_unknown(self) -> None:
        wire = importlib.import_module(f"{self.testing.__package__}.wire")
        for word, status in self.testing.VENUE_STATUSES.items():
            assert wire.map_status(word) is status, word
        assert wire.map_status(self.desk.filled) is OrderStatus.FILLED
        for word in ("Settling", "settling", "", " ", self.desk.filled + " ", "0"):
            assert wire.map_status(word) is OrderStatus.UNKNOWN, word

    def test_r6_an_order_in_an_unknown_state_is_shown_as_unknown(self) -> None:
        async def work() -> None:
            seat = await self.signed_in()
            await seat.connector.submit(self.desk.order("settling"))
            seat.mock.force_venue_status("settling", "Settling")
            (state,) = await seat.connector.open_orders()
            assert (state.client_order_id, state.status) == ("settling", OrderStatus.UNKNOWN)

        run(work())

    # ------------------------------------------------------------------ SPL-R8

    def test_r8_a_cancel_goes_out_for_an_open_order_of_this_home_only(self) -> None:
        async def work() -> None:
            seat = await self.signed_in()
            await seat.connector.submit(self.desk.order("open"))
            await seat.connector.cancel("open")
            assert len(seat.cancels) == 1
            with pytest.raises(UnknownOrderState):
                await seat.connector.cancel("never-sent")
            assert len(seat.cancels) == 1

        run(work())

    def test_r8_a_later_process_cancels_only_what_is_still_open(self) -> None:
        """Drawn orders, open, filled or cancelled, then a cancel of each from a new process that
        has the home's journal: one request for an open one and none for any other id."""
        desk, rng = self.desk, random.Random(SEED)

        async def work() -> None:
            first = await self.signed_in()
            for case in range(0, CASES, 10):
                orders, acks, still_open = {}, {}, set()
                for number in range(9):
                    order_id = f"case{case + number}"
                    orders[order_id] = desk.order(order_id)
                    acks[order_id] = await first.connector.submit(orders[order_id])
                    fate = int(rng.random() * 3)
                    if fate == 0:
                        first.mock.fill_one([order_id])
                    elif fate == 1:
                        await first.connector.cancel(order_id)
                    else:
                        still_open.add(order_id)
                later = await self.signed_in(mock=first.mock)
                if hasattr(later.connector, "remember_orders"):  # Bybit sends the id as it is
                    later.connector.remember_orders(
                        {name: (acks[name].venue_order_id, order) for name, order in orders.items()}
                    )
                for order_id in [*orders, f"foreign{case}"]:
                    before = len(later.cancels)
                    ended, _ = await outcome(later.connector.cancel(order_id))
                    sent = len(later.cancels) - before
                    wanted = ("ok", 1) if order_id in still_open else ("ORDER_UNKNOWN", 0)
                    assert (ended, sent) == wanted, order_id
                first.attach()

        run(work())

    def test_r8_a_cancel_of_a_filled_order_changes_nothing(self) -> None:
        async def work() -> None:
            seat = await self.signed_in()
            await seat.connector.submit(self.desk.order("filled"))
            seat.mock.fill_one(["filled"])
            with pytest.raises(UnknownOrderState):
                await seat.connector.cancel("filled")
            assert len(seat.cancels) <= 1
            page = await seat.connector.fills_since(None)
            assert [(f.client_order_id, f.qty) for f in page.fills] == [("filled", self.desk.qty)]

        run(work())

    # ------------------------------------------------------------------ RED-R1

    def test_red_r1_a_reduce_only_order_is_refused_before_a_request(self) -> None:
        async def work() -> None:
            await reduce_only_is_refused(self.desk, await self.signed_in())

        run(work())

    def test_red_r1_through_the_service_the_journal_shows_the_refusal(self, tmp_path: Path) -> None:
        mock, orders = stand_in(self.desk, self.testing, Environment.SANDBOX), []

        def handle(request: httpx.Request) -> httpx.Response:
            if self.desk.matches(self.desk.create, request):
                orders.append(request)
            response: httpx.Response = mock.handler(request)
            return response

        async def work() -> None:
            async with self._service(tmp_path, mock, handle) as vth:
                await self._add_account(vth)
                await reduce_only_is_journaled(self.desk, vth, self._target, lambda: len(orders))

        run(work())
