"""The rules SPL-R1 to SPL-R8 and RED-R1 on one connector class, each with its allowed and its
refused case, and the checks of REMB-R1, DNO-R1 to DNO-R19 and DNO-R21, which the tests of the DNSE
connectors call.

A plugin's ``tests/test_rules.py`` subclasses ``Rules`` once for each connector it has. A property runs
``CASES`` drawn cases from a fixed seed; a failure names the case. SPL-R9, the copies, is
``scripts/tests/test_vendor.py`` in EquitySI/vth-community.
"""

from __future__ import annotations

import asyncio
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
from threading import Thread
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
    marked order is refused, the order audit holds it and its refusal, and the next is sent.

    DNSE's connectors refuse it at their check (DNO-R7), so the dry run says it, it is not stored as
    sent, and a second try gets the same refusal. The others refuse it as it is sent."""
    marked, checks = desk.order("marked", reduce_only=True), desk.venue == "dnse"
    if checks:
        dry = await service.submit(target, marked, dry_run=True)
        assert dry["would_submit"] is False
    for _ in range(1 + checks):
        with pytest.raises(ConstraintViolation) as refused:
            await service.submit(target, marked, dry_run=False)
        assert refused.value.code == "ORDER_CONSTRAINT"
        assert str(refused.value).startswith("reduce_only is not available on ")
    assert orders() == 0
    journal = service.send_journal(target).read()
    if checks:
        assert journal == {}
    else:
        assert journal["marked"].request["reduce_only"] is True
    rows = [r for r in service.audit(target).read() if not r["dry_run"] and r["action"] == "submit"]
    assert [row["client_order_id"] for row in rows] == ["marked"] * (1 + checks)
    for row in rows:
        assert (row["sent"], "result" in row) == (not checks, False)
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


# ---------------------------------------------------------------------- DNO-R4 to DNO-R6, for DNSE

#: What DNSE may hold under the number of ``desk.order`` when that is another order.
_OTHER_ROW: Final = {"symbol": "HPG", "side": "NS", "quantity": 200, "price": 25100}


def send_time_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The lines about a send time, whole."""
    found = [r for r in caplog.records if "send_time" in r.getMessage()]
    assert {record.levelno for record in found} <= {logging.WARNING}
    return [record.getMessage() for record in found]


def _send_time_line(seat: Seat, call: str, apart: str, orders: int = 1) -> str:
    """The event and its five other fields, and nothing else."""
    environment = seat.connector.config.environment.value.lower()
    return (
        f"event=dnse_send_time_differs connector={seat.connector.id} environment={environment} "
        f"call={call} apart={apart} orders={orders}"
    )


class _SentOrders:
    """Orders of one home at DNSE's stand-in, one at a time. ``sender`` is the process that sends them."""

    def __init__(
        self, desk: Desk, first: Seat, base: ModuleType, patch: pytest.MonkeyPatch
    ) -> None:
        self.desk, self.first, self.mock = desk, first, first.mock
        self.base, self.patch, self.sender = base, patch, first
        environment = first.connector.config.environment
        assert {Environment.SANDBOX} == base._TIME_DECIDES
        self.decides = environment is Environment.SANDBOX
        first.answer = SecondRead(first.mock, listed=not self.decides)

    async def send(self, name: str) -> None:
        """Send the desk's order; it is the only one that DNSE has."""
        self.mock._orders.clear()
        self.mock._executions.clear()
        a_new_process(self.base, self.patch)
        self.sender.connector._session.expires_at = self.mock.clock() + timedelta(hours=8)
        self.order = self.desk.order(name)
        ack = await self.sender.connector.submit(self.order)
        self.name, self.number, self.at = name, str(ack.venue_order_id), ack.submitted_at
        self.row = self.mock._orders[self.number]

    def created(self, seconds: float) -> None:
        """DNSE created the order so many seconds after its send."""
        at = self.at + timedelta(seconds=seconds)
        self.row["createdDate"] = at.isoformat(timespec="microseconds").replace("+00:00", "Z")

    async def asked(self, *, later: bool, at: datetime | None = None) -> Seat:
        """The process that is asked: the sender, or a new one that has the send time ``at``."""
        if not later:
            return self.sender
        self.first.connector._session.expires_at = self.mock.clock() + timedelta(hours=8)
        seat = await _next_process(self.first)
        seat.connector.remember_send_times({self.name: at or self.at})
        seat.connector.remember_orders({self.name: (self.number, self.order)})
        return seat

    async def names(self, seat: Seat) -> set[str]:
        """The names that the three reads give the order, each in the state that it needs."""
        self.row.update(orderStatus="New", fillQuantity=0)
        (state,) = await seat.connector.open_orders()
        self.mock.fill(self.number)
        (fill,) = (await seat.connector.fills_since(None)).fills
        found = await seat.connector.find_order(self.order, self.at)
        self.row.update(orderStatus="New", fillQuantity=0)
        names = {state.client_order_id, fill.client_order_id}
        return names if found is None else names | {found.client_order_id}


def _drawn_times(rng: random.Random) -> Iterator[tuple[int, float]]:
    """How far DNSE's clock is ahead, and the creation less the send in seconds: the examples and the
    edges of DNO-R4, then ``CASES`` drawn ones."""
    yield from ((0, 2), (0, 83700))  # sent 28 December 10:00:00: 10:00:02, and 29 December 09:15:00
    for ahead, edges in (
        (0, (-300, -300.001, -301, 300, 300.001, 301)),
        (240, (-300, -301, 540, 541)),
        (-240, (-540, -541, 300, 301)),
    ):
        yield from ((ahead, apart) for apart in edges)
    for _ in range(CASES):
        ahead = _one(rng, (0, int(rng.random() * 601) - 300))
        low, high = -300 + min(0, ahead), 300 + max(0, ahead)
        yield (
            ahead,
            _one(rng, (0, low, low - 1, high, high + 1, int(rng.random() * 180001) - 90000)),
        )


def _is_near(ahead: float, apart: float) -> bool:
    """DNO-R4, written here a second time."""
    return -300 + min(0, ahead) <= apart <= 300 + max(0, ahead)


async def an_order_is_named_by_number_day_and_send_time(
    desk: Desk, first: Seat, base: ModuleType, patch: pytest.MonkeyPatch, *, later: bool
) -> None:
    """DNO-R4 over times, contents and clocks, in the process that sent the order or, with ``later``, in a
    new one each time. Where the time decides, the order has our id when its content is that of the order
    and it was created at most 5 minutes before or after the send, on DNSE's clock. On live its content
    alone decides (DNO-R6). Every read gives the order."""
    rng, seen = random.Random(SEED), set()
    sent = _SentOrders(desk, first, base, patch)
    for index, (ahead, apart) in enumerate(_drawn_times(rng)):
        if index % 50 == 0:
            sent.sender = await _next_process(first)
        first.mock.ahead = timedelta(seconds=ahead)
        await sent.send(f"c-{index}")
        sent.created(apart)
        other = {name for name in _OTHER_ROW if index > 20 and rng.random() < 0.1}
        sent.row.update({name: _OTHER_ROW[name] for name in other})
        near = _is_near(ahead, apart)
        ours = not other and (near or not sent.decides)
        names = await sent.names(await sent.asked(later=later))
        assert names == {sent.name if ours else f"dnse-{sent.number}"}, (index, ahead, apart, other)
        seen.add((near, bool(other)))
    assert len(seen) == 4


async def a_cancel_uses_the_send_time(
    desk: Desk, first: Seat, base: ModuleType, patch: pytest.MonkeyPatch, *, later: bool
) -> None:
    """DNO-R5 over times, states and clocks, with and without a check before. An open order that DNO-R4
    names: 1 cancel request. Any other: ``ORDER_UNKNOWN`` with 0 cancel requests, and where the time does
    not fit the words say that nothing was cancelled."""
    rng, seen = random.Random(SEED), set()
    sent = _SentOrders(desk, first, base, patch)
    for index, (ahead, apart) in enumerate(_drawn_times(rng)):
        if index % 50 == 0:
            sent.sender = await _next_process(first)
        first.mock.ahead = timedelta(seconds=ahead)
        await sent.send(f"c-{index}")
        sent.created(apart)
        seat = await sent.asked(later=later)
        sent.row["orderStatus"] = status = (
            "New" if index < 20 else _one(rng, ("New", "New", "Filled"))
        )
        fits = _is_near(ahead, apart) or not sent.decides
        good = fits and status == "New"
        _asked(seat)
        checked = rng.random() < 0.5
        for call in ("check_cancel", "cancel") if checked else ("cancel",):
            ended, words, _ = await _said(getattr(seat.connector, call)(sent.name))
            assert ended == ("ok" if good else "ORDER_UNKNOWN"), (index, ahead, apart, status)
            assert ("Nothing was cancelled" in words) is not fits, (index, words)
        methods = ["GET"] * (1 + later) + ["GET"] * (checked and not good) + ["DELETE"] * good
        assert _methods(seat) == methods, (index, ahead, apart, status)
        seen.add((fits, status))
    assert len(seen) == (4 if sent.decides else 2)


async def without_a_time_the_content_decides(
    desk: Desk,
    first: Seat,
    base: ModuleType,
    patch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """DNO-R6 as a table: the gate, the send time, the creation time and the content, for the name and for
    the cancel. A time that does not fit is one line for a call, wherever it decides. A creation time
    that is there and cannot be read is in doubt: where the time decides, the order is not ours."""
    sent = _SentOrders(desk, first, base, patch)
    await sent.send("c-1")
    at_send = sent.row["createdDate"]
    sent.created(86400)
    a_day_later, price = sent.row["createdDate"], sent.row["price"]
    for checked in (True, False):
        patch.setattr(base, "_TIME_DECIDES", frozenset({Environment.SANDBOX} if checked else ()))
        decides = checked and sent.decides
        for given in (True, False):
            for created in (at_send, a_day_later, None, "", "yesterday", 5):
                for same in (True, False):
                    sent.row.update(createdDate=created, price=price + 100 * (not same))
                    seat = await _next_process(first)
                    seat.connector.remember_send_times({"c-1": sent.at} if given else {})
                    seat.connector.remember_orders({"c-1": (sent.number, sent.order)})
                    fits = not given or created in (at_send, None, "")
                    ours, what = same and (fits or not decides), (checked, given, created, same)
                    caplog.clear()
                    (state,) = await seat.connector.open_orders()
                    assert state.client_order_id == ("c-1" if ours else f"dnse-{sent.number}"), what
                    ended = (await _said(seat.connector.check_cancel("c-1")))[0]
                    assert ended == ("ok" if ours else "ORDER_UNKNOWN"), what
                    lines = [
                        _send_time_line(seat, call, "other_day") for call in ("orders", "cancel")
                    ]
                    differs = given and same and created == a_day_later
                    assert send_time_lines(caplog) == (lines if differs else []), what


async def one_send_time_line_for_one_call(
    desk: Desk,
    first: Seat,
    base: ModuleType,
    patch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """DNO-R6, the log line: one for a call, about the largest difference, with the number of orders that
    differ. It has its six fields, and no line of any level has a value of an order."""
    caplog.set_level(logging.DEBUG)
    sent, mock = _SentOrders(desk, first, base, patch), first.mock
    await sent.send("ours-1")
    ours = {"ours-1": (sent.number, sent.order)}
    for name in ("ours-2", "ours-3"):
        order = desk.order(name)
        ours[name] = (str((await first.connector.submit(order)).venue_order_id), order)
    numbers = [number for number, _ in ours.values()]
    for apart, word, orders in (
        ((301, 0, -1), "under_1h", 1),
        ((-3599, 300, -301), "under_1h", 2),
        ((3600, 0, -301), "same_day", 2),
        ((400, -86400, 7200), "other_day", 3),
        ((0, 300, -300), "", 0),
    ):
        seat = await _next_process(first)
        seat.connector.remember_send_times(dict.fromkeys(ours, sent.at))
        seat.connector.remember_orders(ours)
        for number, seconds in zip(numbers, apart, strict=True):
            sent.row = mock._orders[number]
            sent.row.update(orderStatus="New", fillQuantity=0)
            sent.created(seconds)
        for call, read in (
            ("orders", seat.connector.open_orders()),
            ("find", seat.connector.find_order(desk.order("never", qty=Decimal(900)), sent.at)),
            ("fills", seat.connector.fills_since(None)),
        ):
            if call == "fills":
                for number in numbers:
                    mock.fill(number)
            caplog.clear()
            await read
            wanted = [_send_time_line(seat, call, word, orders)] if orders else []
            assert send_time_lines(caplog) == wanted, (call, apart)
            own = "\n".join(record.getMessage() for record in _own(caplog, base))
            for value in (*numbers, "ours", desk.symbol, "25000", "2026-"):
                assert value not in own, (call, value)


class _NoSendTimes:
    """In place of ``RemembersSendTimes``: a vth without FINAL-7101 asks no connector for the times."""


def _audited(service: ConnectorService, target: str) -> tuple[str, str, bool]:
    """The last line of the order audit: action, client id, and whether it counts as sent."""
    *_, row = service.audit(target).read()
    return row["action"], row["client_order_id"], row["sent"]


async def through_the_service_the_send_time_names_the_order(
    desk: Desk,
    serve: Callable[[], ConnectorService],
    prepare: Callable[[ConnectorService], Coroutine[Any, Any, Any]],
    sign_in: Callable[[ConnectorService], Coroutine[Any, Any, Any]],
    target: str,
    mock: Any,
    base: ModuleType,
    patch: pytest.MonkeyPatch,
    *,
    gives_times: bool,
    decides: bool,
) -> None:
    """DNO-R4 to DNO-R6 through the service that every vth command uses, with a vth that gives the send
    times and one that does not. DNSE gives one number on two days, to ``c-1`` and to its equal ``c-2``:
    two fills in the journal. On a third day the number is an equal order that nobody here sent. With
    the times, on the sandbox, it is not ours, and its cancel is ``ORDER_UNKNOWN``, 0 requests, not
    stored as sent. Else the content decides, as before."""
    if not gives_times:
        patch.setattr("vector_trading.connectors.service.RemembersSendTimes", _NoSendTimes)
    ours = not (gives_times and decides)
    number = str(mock._next_order)
    for index, name in enumerate(("c-1", "c-2", "somebody else's")):
        mock.clock.advance(timedelta(days=1))
        async with serve() as service:
            await (sign_in if index else prepare)(service)
            if index < 2:
                mock._orders.clear()
                mock._executions.clear()
                mock._next_order = int(number)
                said = await service.submit(target, desk.order(name), dry_run=False)
                assert said["ack"]["venue_order_id"] == number
            else:
                row = mock._orders[number]
                row.update(orderStatus="New", fillQuantity=0, createdDate=mock._stamp())
                mock._executions.clear()
        a_new_process(base, patch)
        name = name if index < 2 else "c-2" if ours else f"dnse-{number}"
        async with serve() as service:
            (state,) = await service.open_orders(target)
            mock.fill(number)
            (fill,) = (await service.fills(target))["fills"]
            assert (state["client_order_id"], fill["client_order_id"]) == (name, name)
            kept, unreadable = service.fill_journal(target).read()
            wanted = ["c-1", "c-2", name][: index + 1]
            assert ([one["client_order_id"] for one in kept], unreadable) == (wanted, 0)
            assert {one["fill_id"] for one in kept} == {f"{number}-{desk.qty}"}
    before = len([request for request in mock.requests if request.method == "DELETE"])
    mock._orders[number].update(orderStatus="New", fillQuantity=0)
    async with serve() as service:
        ended, words, _ = await _said(service.cancel(target, "c-2"))
        assert (ended, "Nothing was cancelled" in words) == (
            ("ok", False) if ours else ("ORDER_UNKNOWN", True)
        )
        assert _audited(service, target) == ("cancel", "c-2", ours)
    assert len([r for r in mock.requests if r.method == "DELETE"]) - before == ours


async def through_the_service_a_filled_order_and_a_named_page(
    desk: Desk,
    serve: Callable[[], ConnectorService],
    prepare: Callable[[ConnectorService], Coroutine[Any, Any, Any]],
    target: str,
    mock: Any,
    base: ModuleType,
    patch: pytest.MonkeyPatch,
) -> None:
    """DNO-R9 and DNO-R16 through the service. A cancel of a filled order is not stored as sent. A page
    that names an order in ``incomplete`` stores its fills and moves no state of the journal; the fill
    that comes later is stored once, and then the state moves."""
    async with serve() as service:
        await prepare(service)
        said = await service.submit(target, desk.order("c-1"), dry_run=False)
        number = str(said["ack"]["venue_order_id"])
        mock.fill(number)
        with pytest.raises(UnknownOrderState):
            await service.cancel(target, "c-1")
        assert _audited(service, target) == ("cancel", "c-1", False)
        assert "DELETE" not in {request.method for request in mock.requests}
        page = await service.fills(target)
        journal = service.fill_journal(target)
        before = journal.state()
        mock.clock.advance(timedelta(hours=1))
        now = mock.clock()
        late = mock.past_order(now - timedelta(minutes=20), 200)
        there = mock.past_order(now - timedelta(minutes=10), 100)
        mock.late = {late: 200}
        for cursor in (page["cursor"], None):
            a_new_process(base, patch)
            short = await service.fills(target, cursor)
            assert short["incomplete"] == [f"dnse-{late}"]
            stored = [fill["fill_id"] for fill in journal.read()[0]]
            assert (stored, journal.state()) == ([f"{number}-100", f"{there}-100"], before)
        mock.late = {}
        for _ in range(2):
            whole = await service.fills(target, page["cursor"])
            assert "incomplete" not in whole
            stored = [fill["fill_id"] for fill in journal.read()[0]]
            assert stored == [f"{number}-100", f"{late}-200", f"{there}-100"]
            assert journal.state().cursor == whole["cursor"]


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
    own, seat.connector._key = seat.connector._key, "another key"
    try:
        yield
    finally:
        seat.connector._key = own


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


# ---------------------------------------------------------------------- DNO-R10 to DNO-R13, for DNSE

#: How long the last change of a final order must be over, written here a second time.
_GRACE: Final = timedelta(minutes=2)
_FINISHED: Final = ("Filled", "Canceled", "Cancelled", "Rejected", "Expired", "DoneForDay")


def a_new_process(base: ModuleType, patch: pytest.MonkeyPatch) -> None:
    """From now on it is as in a new process of vth: nothing is in memory."""
    patch.setattr(base.settled, "KEPT", base.settled.Kept())


def _asked_for(seat: Seat) -> list[str]:
    """The numbers of the orders whose fills were asked for since the last look, one for each order."""
    found = [re.search(r"/(executions|orders)/([^/]+)$", r.url.path) for r in seat.tape]
    assert {request.method for request in seat.tape} <= {"GET"}
    seat.tape.clear()
    return list(dict.fromkeys(match[2] for match in found if match))


async def _counted(seat: Seat, cursor: str | None = None) -> tuple[int, Any]:
    """The requests of the next read of the fills, and its page."""
    seat.tape.clear()
    page = await _fits(seat, cursor)
    count = len(seat.tape)
    _asked_for(seat)
    return count, page


def _finished(mock: Any, count: int = 24, **fields: Any) -> list[str]:
    """Orders that finished 10 minutes apart, the last one 10 minutes ago; their numbers."""
    first = mock.clock() - timedelta(minutes=10 * count)
    return [
        mock.past_order(first + timedelta(minutes=10 * index), 100, **fields)
        for index in range(count)
    ]


async def old_orders_cost_no_requests(
    desk: Desk, first: Seat, base: ModuleType, patch: pytest.MonkeyPatch, *, listed: bool
) -> None:
    """DNO-R12 and the example of DNO-R10: 24 orders that finished 10 minutes apart, each read by a new
    connector. With and without executions: at most 50 requests, then at most 2 in the process, and at
    most 4 in a new one that has the last cursor. When one order changes, that one is asked."""
    first.answer = SecondRead(first.mock, listed=listed)
    a_new_process(base, patch)
    numbers, each = _finished(first.mock), 1 if listed else 2

    async def read(cursor: str | None = None) -> tuple[int, Any]:
        return await _counted(await _next_process(first, fills_page_size="50"), cursor)

    count, page = await read()
    assert [fill.fill_id for fill in page.fills] == [f"{number}-100" for number in numbers]
    assert count == 2 + 24 * each <= 50
    for _ in range(2):
        assert await read() == (2, page)
    count, after = await read(page.cursor)
    assert (count, after.fills, after.cursor) == (2, (), page.cursor)

    # One is filled 100 more: that one is asked, and the 24 orders' fills are all there.
    row, reports = first.mock._orders[numbers[7]], first.mock._executions[numbers[7]]
    row.update(quantity=200, fillQuantity=200)
    reports.append({**reports[0], "lastQuantity": 100, "fillQuantity": 200})
    seat = await _next_process(first, fills_page_size="50")
    changed = await _fits(seat)
    assert _asked_for(seat) == [numbers[7]]
    of_it = [f.fill_id for f in changed.fills if f.fill_id.startswith(numbers[7])]
    assert of_it == [f"{numbers[7]}-{total}" for total in ((100, 200) if listed else (200,))]
    others = [f for f in page.fills if not f.fill_id.startswith(numbers[7])]
    assert [f for f in changed.fills if f.fill_id not in of_it] == others
    assert await read() == (2, changed)

    a_new_process(base, patch)
    count, after = await read(page.cursor)
    assert (count, after.fills, after.cursor) == (2 + each, (), page.cursor)
    assert count <= 4
    a_new_process(base, patch)
    count, again = await read()  # a new process without a cursor asks for every order once
    assert (count, again) == (2 + 24 * each, changed)


class _Days:
    """Orders of several days at DNSE that change at drawn moments, for the property of DNO-R10."""

    def __init__(self, desk: Desk, rng: random.Random, mock: Any) -> None:
        self.desk, self.rng, self.mock = desk, rng, mock

    def event(self) -> None:
        """A new order, a part of an open one, its end, a total that arrives, or an order that goes."""
        rng, mock = self.rng, self.mock
        mock.clock.advance(
            timedelta(seconds=_one(rng, (0, 1, 30, 119, 120, 121, 600, 3600, 86400)))
        )
        numbers = list(mock._orders)
        what = _one(rng, ("new", "new", "new", "more", "more", "arrives", "arrives", "goes"))
        what = "goes" if len(numbers) > 7 else what
        if what == "new" or not numbers:
            self._new()
        elif what == "more":
            self._more(_one(rng, numbers))
        elif what == "arrives" and mock.late:
            number = _one(rng, list(mock.late))
            mock.late[number] -= mock.late[number] if rng.random() < 0.7 else 100
            mock.late = {name: late for name, late in mock.late.items() if late}
        elif what == "goes":
            gone = _one(rng, numbers)
            mock.late.pop(gone, None)
            del mock._orders[gone]

    def _new(self) -> None:
        rng, mock = self.rng, self.mock
        parts = [100 * (1 + int(rng.random() * 3)) for _ in range(int(rng.random() * 4))]
        status = _one(rng, (*_FINISHED, *["Filled"] * 6, "New", "PartiallyFilled", "Settling"))
        rest = 0 if status == "Filled" else 100 * int(rng.random() * 3)
        rest = rest if parts or rest or status == "Filled" else 100
        if status == "Filled" and not parts:
            parts = [100]
        ago = timedelta(seconds=_one(rng, (0, 1, 119, 120, 121, 3600, 90000)))
        number = mock.past_order(
            mock.clock() - ago, *parts, quantity=sum(parts) + rest, orderStatus=status,
            side=_one(rng, self.desk.words[:2]),
        )  # fmt: skip
        if rng.random() < 0.3:
            mock._orders[number].pop("averagePrice")
        if len(parts) and rng.random() < 0.4:
            mock.late[number] = _one(rng, (100, sum(parts)))

    def _more(self, number: str) -> None:
        """The order changes now: 100 shares more, or only its state."""
        rng, mock, row = self.rng, self.mock, self.mock._orders[number]
        stamp = mock._stamp()
        if rng.random() < 0.6:
            done = row["fillQuantity"] + 100
            row.update(fillQuantity=done, quantity=max(done, row["quantity"]))
            report = dict(self.mock_report)
            report.update(
                lastQuantity=100, fillQuantity=done, lastPrice=25100, createdDate=stamp,
                modifiedDate=stamp,
            )  # fmt: skip
            mock._executions[number].append(report)
        full = row["fillQuantity"] == row["quantity"]
        row["orderStatus"] = "Filled" if full else _one(rng, ("Canceled", "Expired", "New"))
        row["modifiedDate"] = stamp

    @property
    def mock_report(self) -> dict[str, Any]:
        reports: Any = [r for some in self.mock._executions.values() for r in some]
        return dict(reports[0]) if reports else {"feeRate": 0}


async def the_fills_are_those_of_a_full_read(
    desk: Desk, first: Seat, base: ModuleType, patch: pytest.MonkeyPatch, *, listed: bool
) -> None:
    """DNO-R10: 1,000 reads of drawn orders in drawn states, whose totals come late, with drawn cursors,
    each by a new connector of this process or of a new one. The page is that of a read that asks for
    every order, under the same names, and it asks for fewer."""
    rng, seen = random.Random(SEED), set()
    wire = importlib.import_module(f"{first.testing.__package__}.wire")
    first.answer = SecondRead(first.mock, listed=listed)
    first.connector._session.expires_at += timedelta(days=5000)
    patch.setattr(base, "TOKEN_TTL", timedelta(days=9000))
    order, left_out = desk.order("any"), 0
    for case in range(CASES):
        if case % 100 == 0:
            days, cursors = _Days(desk, rng, first.mock), [None]  # type: _Days, list[str | None]
            first.mock._orders.clear(), first.mock._executions.clear(), first.mock.late.clear()
            a_new_process(base, patch)
        for _ in range(1 + int(rng.random() * 3)):
            days.event()
        size = _one(rng, (1, 3, 50))
        ours = {
            f"ours{case % 3}-{number}": (number, replace(order, qty=Decimal(row["quantity"])))
            for number, row in first.mock._orders.items()
            if int(number) % 3
        }  # the name of an order is another one in each home
        whole, seat = [await _next_process(first, fills_page_size=str(n)) for n in (9999, size)]
        for one in (whole, seat):
            one.connector.remember_orders(ours)
        kept = base.settled.KEPT
        a_new_process(base, patch)
        every = (await _fits(whole)).fills  # this one leaves nothing out
        base.settled.KEPT = kept
        if rng.random() < 0.15:
            a_new_process(base, patch)
            seen.add("a new process")
        cursor = _one(rng, cursors[-4:])
        if every and rng.random() < 0.3:
            cursor = wire.fills_cursor(_one(rng, every))
        after = None if cursor is None else wire.parse_cursor(cursor)
        wanted = [fill for fill in every if after is None or wire.fill_key(fill) > after][:size]
        page = await _fits(seat, cursor)
        assert list(page.fills) == wanted, (case, cursor)
        assert page.cursor == (wire.fills_cursor(wanted[-1]) if wanted else cursor), case
        cursors.append(page.cursor)
        everything, asked = _asked_for(whole), _asked_for(seat)
        assert set(asked) <= set(everything), case
        left_out += len(everything) - len(asked)
        for fill in every:
            seen.add("our name" if fill.client_order_id in ours else "DNSE's name")
        seen.update({"late"} if first.mock.late else set(), {"a page"} if wanted else {"no fill"})
    assert seen == {"a new process", "our name", "DNSE's name", "late", "a page", "no fill"}
    assert left_out > CASES  # orders that were not asked for


class _Dated:
    """DNSE's answers with the time of its own clock, which is ``ahead`` of the connector's; ``None``:
    without a time."""

    def __init__(self, second: SecondRead, ahead: float | None) -> None:
        self.second, self.ahead = second, ahead

    def __call__(self, request: httpx.Request) -> httpx.Response:
        said = self.second.in_front(request)
        said.headers.pop("date", None)
        if self.ahead is not None:
            at = self.second.mock.clock() + timedelta(seconds=self.ahead)
            said.headers["date"] = format_datetime(at, usegmt=True)
        return said


async def only_a_settled_order_is_kept(
    desk: Desk, first: Seat, base: ModuleType, patch: pytest.MonkeyPatch, *, listed: bool
) -> None:
    """DNO-R11: 1,000 drawn orders: state, quantity, filled, the shares that the second read shows, the
    age of the last change and the clock of DNSE. One that is final, whose fills add up and that changed
    2 minutes ago or more is not asked again. Every other one is asked at each read, until it is."""
    rng, seen = random.Random(SEED), set()
    states = list(first.testing.VENUE_STATUSES)
    second = SecondRead(first.mock, listed=listed)
    for case in range(CASES):
        first.mock._orders.clear(), first.mock._executions.clear(), first.mock.late.clear()
        a_new_process(base, patch)
        status = _one(rng, (*states, *_FINISHED, "Filled", "Filled"))
        parts = [100] * (1 + int(rng.random() * 3))
        quantity = sum(parts) + _one(rng, (0, 0, 100))
        late = _one(rng, (0, 0, 100, sum(parts)))
        ahead = _one(rng, (0, 0, 0, 240, -240, 300, -300, 301, -301, None))
        age = _one(rng, (-60, 0, 60, 119, 119.999999, 120, 120, 121, 3600, 259200))
        at = first.mock.clock() + timedelta(seconds=(ahead or 0) - age)
        number = first.mock.past_order(at, *parts, quantity=quantity, orderStatus=status)
        first.mock.late = {number: late}
        first.answer = _Dated(second, ahead)

        def settled(age: float, late: int, *drawn: Any) -> bool:
            status, quantity, filled, ahead = drawn
            whole = status != "Filled" or quantity == filled
            fresh = ahead is None or abs(ahead) > 300
            return status in _FINISHED and whole and not late and age >= 120 and not fresh

        drawn = (status, quantity, sum(parts), ahead)
        wanted = settled(age, late, *drawn)
        for turn in range(3):
            seat = await _next_process(first)
            await _fits(seat)
            asked = [] if turn and wanted else [number]
            assert _asked_for(seat) == asked, (case, turn, drawn, age, late)
        seen.add((wanted, status in _FINISHED, bool(late), age >= 120))
        # The totals arrive and time goes by: an order that is final now settles.
        first.mock.late.clear()
        first.mock.clock.advance(timedelta(seconds=240))
        for turn in range(2):
            seat = await _next_process(first)
            await _fits(seat)
            done = wanted or (turn and settled(age + 240, 0, *drawn))
            assert _asked_for(seat) == ([] if done else [number]), (case, turn, drawn, age, late)
        first.connector._session.expires_at = first.mock.clock() + timedelta(hours=8)
    assert len(seen) == 9, seen


async def an_order_is_kept_by_its_examples(
    desk: Desk, first: Seat, base: ModuleType, patch: pytest.MonkeyPatch, *, listed: bool
) -> None:
    """DNO-R11 by its examples: exactly 2 minutes and 1 second less, sums of 0 and 60, a cancelled order
    that filled in part, a price that is not there, each kept field, an order that leaves the list,
    a time of creation that differs. And the 2 minutes before a cursor, in a new process."""
    mock = first.mock
    second = first.answer = SecondRead(mock, listed=listed)
    filled = {"quantity": 100, "orderStatus": "Filled"}

    async def asked(cursor: str | None = None) -> bool:
        seat = await _next_process(first)
        await _fits(seat, cursor)
        return bool(_asked_for(seat))

    def one(ago: float, *parts: int, **fields: Any) -> str:
        mock._orders.clear(), mock._executions.clear(), mock.late.clear()
        second.changes.clear()
        a_new_process(base, patch)
        return str(mock.past_order(mock.clock() - timedelta(seconds=ago), *parts, **fields))

    cancelled = {"quantity": 100, "orderStatus": "Canceled"}
    for ago, late, fields, kept in (
        (120, 0, filled, True),
        (119, 0, filled, False),
        (120, 100, filled, False),
        (120, 40, filled, False),
        (120, 0, {**filled, "quantity": 200}, False),
        (120, 0, {**filled, "modifiedDate": None}, False),
        (120, 0, {**filled, "modifiedDate": "yesterday"}, False),
        (120, 0, {**filled, "orderStatus": "PartiallyFilled"}, False),
        (120, 0, {**filled, "orderStatus": "Settling"}, False),
    ):
        number = one(ago, 60, 40, **fields)
        mock.late = {number: late}
        if "modifiedDate" in fields:  # the list alone has no time that can be read
            stamp = mock._executions[number][-1]["modifiedDate"]
            second.changes = {number: {"modifiedDate": stamp}}
        assert [await asked(), await asked()] == [True, not kept], (ago, late, fields)
    for ago, late, kept in ((120, 0, True), (119, 0, False), (120, 60, False)):
        number = one(ago, 60, **cancelled)  # it filled in part
        mock.late = {number: late}
        assert [await asked(), await asked()] == [True, not kept], (ago, late)

    # A fill without a price, and on live a creation time that differs, are asked again.
    for name, value in (("averagePrice", 0), ("lastPrice", 0), ("lastPrice", GONE)):
        number = one(3600, 100)
        for report in mock._executions[number]:
            report.pop("lastPrice") if value is GONE else report.update({name: value})
        if not listed:
            second.changes = {number: {"averagePrice": value}}
        unclear = not listed or name == "lastPrice"
        assert [await asked(), await asked()] == [True, unclear], (name, value)
    number = one(3600, 100)
    second.changes = {number: {"createdDate": _moved(mock._orders[number], 2)}}
    patch.setattr(base, "_TIME_DECIDES", frozenset())
    assert [await asked(), await asked()] == [True, True]

    # Each kept field alone: what was kept is dropped, also when the old line comes back.
    for name, value in (
        ("createdDate", "2026-03-20T03:00:00.000000Z"),
        ("modifiedDate", "2026-03-20T03:00:00.000000Z"),
        ("orderStatus", "Canceled"), ("side", desk.words[1]), ("symbol", "HPG"),
        ("quantity", 100.0), ("price", 24900), ("fillQuantity", "100"), ("averagePrice", 24900),
        ("averagePrice", None),
    ):  # fmt: skip
        number = one(3600, 100)
        second.changes = {number: {"averagePrice": 25000}}
        assert [await asked(), await asked()] == [True, False]
        row = mock._orders[number]
        mock._orders[number] = {**row, name: value}
        assert [await asked(), await asked()] == [True, False], name
        mock._orders[number] = row
        assert [await asked(), await asked()] == [True, False], name
    number = one(3600, 100)
    assert [await asked(), await asked()] == [True, False]
    row = mock._orders.pop(number)
    assert await asked() is False
    assert [len(orders) for orders in base.settled.KEPT._accounts.values()] == [0]
    mock._orders[number] = row
    assert [await asked(), await asked()] == [True, False]
    mock._orders[number] = {
        **row,
        "orderStatus": "Canceled",
        "fillQuantity": 0,
    }  # nothing to ask for
    assert await asked() is False
    mock._orders[number] = {
        **row,
        "fillQuantity": 0,
    }  # it is filled and the list is behind (DNO-R14)
    assert [await asked(), await asked()] == [True, True]
    mock._orders[number] = row
    assert await asked() is True

    # A kept order whose line changed is asked for, also when it is older than the cursor.
    number = one(3600, 100)
    cursor = f"dnse1|{mock.clock():%Y-%m-%dT%H:%M:%S.%f}Z|9999-100"
    assert [await asked(), await asked(cursor)] == [True, False]
    mock._orders[number].update(modifiedDate="2026-03-20T03:00:00.000000Z")
    assert [await asked(cursor), await asked(cursor)] == [True, False]

    # In a new process with a cursor: 2 minutes before it, 1 second less, and an open order.
    wire = importlib.import_module(f"{first.testing.__package__}.wire")
    for ago, status, leaves_out in (
        (120, "Filled", True),
        (120.000001, "Expired", True),
        (119, "Filled", False),
        (119.999999, "Canceled", False),
        (0, "Filled", False),
        (3600, "New", False),
        (3600, "Settling", False),
    ):
        number = one(3600 + ago, 100, orderStatus=status)
        last = wire.parse_time(mock._orders[number]["modifiedDate"]) + timedelta(seconds=ago)
        cursor = f"dnse1|{last:%Y-%m-%dT%H:%M:%S.%f}Z|9999-100"
        mock.clock.advance(timedelta(seconds=1))
        for _ in range(2):
            a_new_process(base, patch)
            assert await asked(cursor) is not leaves_out, (ago, status)
    a_new_process(base, patch)
    number = one(3600, 100)
    assert await asked("dnse1|2026-99-99T00:00:00Z|9999-100") is True  # no time to compare with


async def the_name_is_worked_out_at_each_read(
    desk: Desk, first: Seat, base: ModuleType, patch: pytest.MonkeyPatch
) -> None:
    """REMB-R1 on an order that is answered from memory: each home has its own name for it, and one that
    sent another order has DNSE's. No name is kept."""
    a_new_process(base, patch)
    number = first.mock.past_order(first.mock.clock() - timedelta(hours=1), 100)
    order = desk.order("ours")
    for turn, (names, name) in enumerate(
        (
            ({"ours": (number, order)}, "ours"),
            ({}, f"dnse-{number}"),
            ({"theirs": (number, order)}, "theirs"),
            ({"ours": (number, replace(order, symbol="HPG"))}, f"dnse-{number}"),
            ({}, f"dnse-{number}"),
        )
    ):
        seat = await _next_process(first)
        seat.connector.remember_orders(names)
        (fill,) = (await _fits(seat)).fills
        assert (fill.client_order_id, bool(_asked_for(seat))) == (name, turn == 0), turn
    (orders,) = base.settled.KEPT._accounts.values()
    assert {f.client_order_id for one in orders.values() for f in one.fills} == {f"dnse-{number}"}


class _House:
    """DNSE for one key and one account number: the same order numbers and times as for any other, and
    fills at a price of its own. It takes every key."""

    def __init__(self, first: Seat, price: int) -> None:
        self.mock = type(first.mock)(first.mock.clock)
        self.numbers = _finished(self.mock, 3, averagePrice=None)
        for report in (r for some in self.mock._executions.values() for r in some):
            report["lastPrice"] = price
        self.second = SecondRead(self.mock, listed=True)

    def __call__(self, request: httpx.Request) -> httpx.Response | None:
        if re.fullmatch(r"/accounts/[^/]+/orders", request.url.path):
            return self.mock._order_book_reply(dict(request.url.params))  # type: ignore[no-any-return]
        return self.second(request)


async def two_accounts_never_share_an_order(
    first: Seat, base: ModuleType, patch: pytest.MonkeyPatch
) -> None:
    """Two keys and two account numbers in one process, whose lists are equal to the last letter: each
    gets its own fills, the first time and from memory. At most 64 accounts are kept."""
    a_new_process(base, patch)
    houses = {
        (key, number): _House(first, 25000 + 100 * index)
        for index, (key, number) in enumerate(
            (key, number) for key in ("key-a", "key-b") for number in ("0000000001", "0000000002")
        )
    }
    lists = [h.mock._order_book_reply({}).content for h in houses.values()]
    assert lists.count(lists[0]) == 4
    for asked in (True, False):
        for (key, number), house in houses.items():
            seat = await _next_process(first, fills_page_size="50")
            seat.connector._key, seat.connector._account_no = key, number
            seat.answer = house
            page = await _fits(seat)
            prices = {fill.price for fill in page.fills}
            assert (len(page.fills), len(prices)) == (3, 1)
            assert prices == {Decimal(house.mock._executions[house.numbers[0]][0]["lastPrice"])}
            assert _asked_for(seat) == (house.numbers if asked else []), (key, number)
    said = repr(base.settled.KEPT.__dict__)
    assert "key-a" not in said and "key-b" not in said

    seat = await _next_process(first, fills_page_size="50")
    seat.answer = houses["key-a", "0000000001"]
    seat.connector._account_no = "0000000001"
    for index in range(64):
        seat.connector._key = f"key-{index}"
        await _fits(seat)
    _asked_for(seat)
    assert len(base.settled.KEPT._accounts) == 64
    for key, asked in (("key-0", False), ("key-63", False), ("key-a", True), ("key-1", True)):
        seat.connector._key = key
        await _fits(seat)
        assert bool(_asked_for(seat)) is asked, key


async def two_reads_at_the_same_time(
    first: Seat, base: ModuleType, patch: pytest.MonkeyPatch, *, listed: bool
) -> None:
    """Four tasks, then four threads, read at the same time, one of them from an older list, while an
    order changes. Each page is whole. The next read has the new fill once and asks for what changed
    at most."""
    rng, mock = random.Random(SEED), first.mock
    first.answer = SecondRead(mock, listed=listed)
    a_new_process(base, patch)
    numbers = _finished(mock)

    async def reader() -> Seat:
        seat = await _next_process(first, fills_page_size="99")
        call = seat.connector._call

        async def slowly(*args: Any, **how: Any) -> Any:
            for _ in range(int(rng.random() * 5)):
                await asyncio.sleep(0)
            return await call(*args, **how)

        seat.connector._call = slowly
        return seat

    def ids(page: Any) -> list[str]:
        return [fill.fill_id for fill in page.fills]

    async def changes(number: str) -> None:
        for _ in range(40):
            await asyncio.sleep(0)
        row, reports = mock._orders[number], mock._executions[number]
        reports.append({**reports[0], "lastQuantity": 100, "fillQuantity": 200})
        row.update(quantity=200, fillQuantity=200)

    before = ids(await _fits(await reader()))
    assert before == [f"{number}-100" for number in numbers]
    for turn, number in enumerate(numbers[:12]):
        if turn % 3 == 0:
            a_new_process(base, patch)
        ended = await asyncio.gather(
            *[_read(await reader(), None) for _ in range(4)], changes(number)
        )
        after = _numbers(ids(await _fits(await reader())))
        assert after == numbers
        for code, page in ended[:4]:  # a list and a second read of two states fit no order
            assert code == "VENUE_UNAVAILABLE" or _numbers(ids(page)) == numbers, (turn, page)
        assert (await _counted(await reader()))[0] == 2, turn
    whole = await _fits(await reader())
    assert sum(fill.qty for fill in whole.fills) == 100 * (24 + 12)

    a_new_process(base, patch)
    seats = [await reader() for _ in range(4)]
    pages: list[Any] = []
    threads = [
        Thread(target=lambda seat=seat: pages.append(asyncio.run(_read(seat, None))))
        for seat in seats
    ]
    [thread.start() for thread in threads], [thread.join(60) for thread in threads]
    assert pages == [("ok", whole)] * 4
    assert await _counted(await reader()) == (2, whole)

    # Another read keeps an order, or drops the account, in the middle of a comparison.
    settled = base.settled
    account = next(iter(settled.KEPT._accounts))
    one, other = (dict(mock._orders[number]) for number in numbers[:2])
    for meanwhile in (
        lambda kept: kept.keep(account, other, ()),
        lambda kept: kept.compare(account, []),
        lambda kept: kept._accounts.clear(),
    ):
        kept = settled.Kept()
        kept.compare(account, [one])
        kept.keep(account, one, whole.fills[:1])

        class Meets(tuple):  # type: ignore[type-arg]
            """The kept line; the other read comes when it is compared."""

            __hash__ = tuple.__hash__

            def __eq__(self, line: object, kept: Any = kept, todo: Any = [meanwhile]) -> bool:  # noqa: B006
                while todo:  # once
                    todo.pop()(kept)
                return tuple(self) == line

        orders = kept._accounts[account]
        orders[settled.order_of(one)] = settled._Settled(
            Meets(settled._line_of(one)), whole.fills[:1]
        )
        try:
            said: Any = kept.compare(account, [one, other])
        except (RuntimeError, KeyError) as error:
            said = error
        assert said == ({settled.order_of(one): whole.fills[:1]}, set())
    kept = settled.Kept()  # an account that is gone keeps nothing, and that is no error
    kept.keep(account, one, whole.fills[:1])
    assert kept.compare(account, [one]) == ({}, set())


def _numbers(fill_ids: list[str]) -> list[str]:
    """The orders of ``fill_ids``, each once, by number."""
    return sorted({name.partition("-")[0] for name in fill_ids})


async def the_order_list_is_read_to_its_end(
    desk: Desk, first: Seat, base: ModuleType, patch: pytest.MonkeyPatch
) -> None:
    """DNO-R13 as a table: lists of 0 to 250 orders, with and without a number of pages and of orders,
    for each call that reads the list. All of them are read, each page once. A page that repeats an
    order, too many pages, and a page after which an order could be missing: ``VENUE_UNAVAILABLE``."""
    mock, sent_at = first.mock, first.mock.clock()
    both = ("totalPages", "totalRecords")
    order = desk.order("lost")

    def in_the_book(count: int) -> None:
        mock._orders.clear(), mock._executions.clear()
        a_new_process(base, patch)
        for _ in range(count):
            mock.past_order(sent_at - timedelta(hours=1), 100, quantity=200, orderStatus="New")

    async def reads(name: str) -> tuple[str, Any, list[str]]:
        seat = await _next_process(first, fills_page_size="999")
        call = {
            "open": seat.connector.open_orders,
            "fills": lambda: seat.connector.fills_since(None),
            "find": lambda: seat.connector.find_order(order, sent_at),
        }[name]
        try:
            ended, said = await outcome(call())
        except Exception as error:  # not one of the connector's own: no row of the table takes it
            ended, said = type(error).__name__, error
        pages = [r.url.params["pageIndex"] for r in seat.tape if r.url.path.endswith("/orders")]
        assert all(r.url.params.get("pageSize", "100") == "100" for r in seat.tape)
        return ended, said, pages

    for count in (0, 1, 99, 100, 101, 140, 200, 250):
        for counts in (both, both[:1], both[1:], ()):
            in_the_book(count)
            mock.counts = counts
            named = max(1, -(-count // 100))
            pages = [str(n) for n in range(named if both[0] in counts else count // 100 + 1)]
            ended, states, asked = await reads("open")
            assert (ended, asked) == ("ok", pages), (count, counts, states)
            assert len(states) == count
            assert len({state.venue_order_id for state in states}) == count
            if count in (0, 100, 140):
                ended, page, asked = await reads("fills")
                assert (ended, asked) == ("ok", pages), (count, counts, page)
                assert len(page.fills) == count
            assert await reads("find") == ("ok", None, pages), (count, counts)
            if count:  # the one that is looked for is on the last page
                last = list(mock._orders.values())[-1]
                last.update(quantity=100, createdDate=mock._stamp())
                ended, state, _ = await reads("find")
                assert (ended, state.venue_order_id) == ("ok", str(last["id"])), (count, counts)

    async def fails(change: Callable[[int, dict[str, Any]], Any], asked: list[str]) -> None:
        """Each call fails when ``change`` makes the pages of 140 orders."""

        def answer(request: httpx.Request) -> httpx.Response | None:
            if not request.url.path.endswith("/orders"):
                return None
            params = dict(request.url.params)
            said = mock._order_book_reply(params)
            return httpx.Response(200, json=change(int(params["pageIndex"]), said.json()))

        first.answer = answer
        for name in ("open", "fills", "find"):
            ended, said, pages = await reads(name)
            assert (ended, pages) == ("VENUE_UNAVAILABLE", asked), (name, said)
        first.answer = None

    in_the_book(140)
    mock.counts = ()
    page_1 = mock._order_book_reply({}).json()["orders"]
    row = page_1[0]
    two, one = ["0", "1"], ["0"]
    await fails(lambda n, said: {**said, "orders": page_1}, two)
    await fails(lambda n, said: {**said, "orders": said["orders"] + [row] * n}, two)
    await fails(lambda n, said: {**said, "orders": [row, row]}, one)
    await fails(lambda n, said: {} if n else said, two)
    await fails(lambda n, said: [] if n else said, two)
    await fails(lambda n, said: {**said, "orders": [row, None] if n else said["orders"]}, two)
    await fails(lambda n, said: {**said, "orders": "none" if n else said["orders"]}, two)
    await fails(lambda n, said: {**said, "totalPages": 1, "totalRecords": 140}, one)
    await fails(lambda n, said: {**said, "totalPages": 3, "orders": []}, one)
    for wrong in (101, -1, "2", 1.5, True):
        await fails(lambda n, said, w=wrong: {**said, "totalPages": w}, one)
    await fails(lambda n, said: {**said, "totalPages": 2 - n}, two)  # page 2 of 1
    for unnamed in (None, 0):  # no number of pages, however it is said
        first.answer = lambda r, u=unnamed: (
            httpx.Response(
                200, json={**mock._order_book_reply(dict(r.url.params)).json(), "totalPages": u}
            )
            if r.url.path.endswith("/orders")
            else None
        )
        ended, states, asked = await reads("open")
        assert (ended, asked) == ("ok", two), (unnamed, states)
        assert len(states) == 140
    first.answer = lambda r: (
        httpx.Response(200, json={"orders": None}) if r.url.path.endswith("/orders") else None
    )
    assert [(await reads(name))[0] for name in ("open", "fills")] == ["ok", "ok"]
    assert (await reads("find"))[0] == "VENUE_UNAVAILABLE"
    first.answer = None

    # DNSE gives a number again on another day: two orders, and no page is repeated.
    in_the_book(2)
    book = list(mock._orders.values())
    book[1].update(id=book[0]["id"], createdDate="2026-03-20T03:00:00.000000Z")
    ended, states, _ = await reads("open")
    assert ended == "ok", states
    assert len(states) == 2

    # 100 pages are read, one more is refused. A page holds one order here.
    patch.setattr(base, "_ORDERS_PAGE_SIZE", 1)
    mock.counts = ()
    for count, code in ((100, "ok"), (101, "VENUE_UNAVAILABLE")):
        in_the_book(count)
        seat = await _next_process(first)
        ended, states = await outcome(seat.connector.open_orders())
        assert ended == code, count
        assert len([r for r in seat.tape if "pageIndex" in r.url.params]) == 101
    assert base._MAX_BOOK_PAGES == 100


async def through_the_service_old_orders_are_asked_once(
    desk: Desk,
    serve: Callable[[], ConnectorService],
    prepare: Callable[[ConnectorService], Coroutine[Any, Any, Any]],
    sign_in: Callable[[ConnectorService], Coroutine[Any, Any, Any]],
    target: str,
    mock: Any,
    tape: list[httpx.Request],
    base: ModuleType,
    patch: pytest.MonkeyPatch,
    home: Path,
) -> None:
    """DNO-R10 and DNO-R12 through the service that every vth command uses: 24 orders of three days, read
    three times by new connectors in one process, then by a new process with the last cursor. Each
    fill is in the journal once, and no file but the journal has it."""
    a_new_process(base, patch)
    now = mock.clock()
    numbers = [
        mock.past_order(now - timedelta(days=2 - day, minutes=10 * (8 - index)), 60, 40)
        for day in range(3)
        for index in range(8)
    ]

    async def read(cursor: str | None, first: bool = False) -> tuple[int, dict[str, Any]]:
        async with serve() as service:
            await (prepare if first else sign_in)(service)
            tape.clear()
            page = await service.fills(target, cursor)
            assert {request.method for request in tape} == {"GET"}
            kept, unreadable = service.fill_journal(target).read()
            ids = [fill["fill_id"] for fill in kept]
            assert (unreadable, len(ids), len(set(ids))) == (0, len(ids), len(ids))
            assert {name.partition("-")[0] for name in ids} == set(numbers)
            return len(tape), page

    count, page = await read(None, first=True)
    assert 24 < count <= 50
    names = set(_files(home))
    for _ in range(2):
        again, same = await read(None)
        assert (again <= 2, same["fills"]) == (True, page["fills"]), again
    a_new_process(base, patch)
    count, last = await read(page["cursor"])
    assert (count <= 4, last["fills"], last["cursor"]) == (True, [], page["cursor"]), count
    assert set(_files(home)) == names


# ---------------------------------------------------------------------- DNO-R14 to DNO-R19, for DNSE


def _a_new_day(first: Seat, base: ModuleType, patch: pytest.MonkeyPatch, *, listed: bool) -> None:
    """An empty book, clocks that agree, a new process and a trading token that lasts."""
    mock = first.mock
    for kept in (mock._orders, mock._executions, mock.late, mock.in_list, mock.in_detail):
        kept.clear()
    mock.ahead, mock._next_order = timedelta(0), 1001
    first.answer = SecondRead(mock, listed=listed)
    first.connector._session.expires_at = mock.clock() + timedelta(days=5000)
    patch.setattr(base, "TOKEN_TTL", timedelta(days=9000))
    a_new_process(base, patch)


def _ids(page: Any) -> list[str]:
    return [fill.fill_id for fill in page.fills]


def _incomplete(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The lines about fills that are not all there, since the last look."""
    found = [r for r in caplog.records if "incomplete" in r.getMessage()]
    assert {record.levelno for record in found} <= {logging.WARNING}
    lines = [record.getMessage() for record in found]
    caplog.clear()
    return lines


def _said_incomplete(seat: Seat, clock: str = "known", orders: int = 1) -> str:
    """The whole line: its event and the other four fields."""
    environment = seat.connector.config.environment.value.lower()
    return (
        f"event=dnse_fills_incomplete connector={seat.connector.id} environment={environment} "
        f"clock={clock} orders={orders}"
    )


async def a_page_is_complete_up_to_its_cursor(
    desk: Desk,
    first: Seat,
    base: ModuleType,
    patch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    *,
    listed: bool,
) -> None:
    """DNO-R14 with DNO-R15, R18 and R19: drawn orders whose fills come later than their state, or earlier
    than the list says, clock differences, page sizes, and reads that go on from the last cursor. Each
    page is the one that ``LateFills`` works out from DNSE's answers, no fill is passed whose order is not
    named, and there is one line when an order is named that is not waited for."""
    rng, seen = random.Random(SEED), set()
    late = first.testing.LateFills(first.mock, rng, listed=listed)
    _a_new_day(first, base, patch, listed=listed)
    for case in range(CASES // 5):
        late.begin()
        for _ in range(1 + int(rng.random() * 5)):
            late.order()
        size, cursor = _one(rng, ("1", "2", "50")), None
        for turn in range(5):
            if rng.random() < 0.3:
                a_new_process(base, patch)
            if rng.random() < 0.3:
                late.between()
            late.look()
            seat = await _next_process(first, fills_page_size=size)
            names = {number: f"dnse-{number}" for number in first.mock._orders}
            for number, row in list(first.mock._orders.items())[::2]:
                names[number] = name = f"ours-{number}"
                sent = desk.order(name, qty=Decimal(row["quantity"]))
                seat.connector.remember_orders({name: (number, sent)})
            caplog.clear()
            page, wanted = await _fits(seat, cursor), late.wanted(cursor, int(size))
            assert (_ids(page), page.cursor) == (wanted.fills, wanted.cursor), (case, turn)
            assert page.incomplete == tuple(sorted(names[n] for n in wanted.named)), (case, turn)
            passed = len(wanted.passed)
            line = [_said_incomplete(seat, wanted.clock, passed)] if passed else []
            assert _incomplete(caplog) == line, (case, turn)
            first.testing.nothing_is_passed(cursor, wanted)
            seen.add((len(wanted.named) > passed, passed > 0, bool(wanted.fills)))
            cursor = page.cursor
            late.pass_(_one(rng, (1, 30, 60, 119, 120, 121, 300)))
    assert len(seen) == 8, seen


async def an_order_is_waited_for_at_most_two_minutes(
    first: Seat,
    base: ModuleType,
    patch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    *,
    listed: bool,
) -> None:
    """DNO-R14 and DNO-R15 by their examples: 1002 without its fills at 10:02:00 and 10:03:10, on clocks
    that agree, 4 minutes apart either way, and without a measured difference. Then its last change 1 and
    2 seconds and 1 hour ahead, 119 and 120 seconds ago, and a time in the list that cannot be read."""
    mock = first.mock

    async def read(waits: bool, clock: str = "known") -> None:
        a_new_process(base, patch)
        seat = await _next_process(first, fills_page_size="50")
        caplog.clear()
        page = await _fits(seat)
        assert _ids(page) == (["1001-100"] if waits else ["1001-100", "1003-100"])
        assert page.incomplete == ("dnse-1002",)
        assert page.to_dict()["incomplete"] == ["dnse-1002"]
        assert _incomplete(caplog) == ([] if waits else [_said_incomplete(seat, clock)])

    for ahead in (0, 240, -240, 301, None):
        for seconds, soon in ((120, True), (189, True), (190, False), (900, False)):
            _a_new_day(first, base, patch, listed=listed)
            start = mock.clock()
            mock.clock.advance(timedelta(seconds=ahead or 0))  # the orders have DNSE's times
            first.testing.the_three_orders(mock)
            mock.clock._now = start + timedelta(seconds=seconds)
            mock.ahead = None if ahead is None else timedelta(seconds=ahead)
            known = ahead not in (None, 301)
            await read(soon and known, "known" if known else "unknown")
    for changed, waits in (
        (-1, True), (-1.000001, False), (-2, False), (-3600, False), (0, True), (119, True),
        (119.999999, True), (120, False), ("no time", False), (None, False),
    ):  # fmt: skip
        _a_new_day(first, base, patch, listed=listed)
        first.testing.the_three_orders(mock)
        mock.clock.advance(timedelta(minutes=2))
        if changed is None or isinstance(changed, str):
            for name in ("modifiedDate", "createdDate"):
                mock.in_list["1002"] = {name: changed}
                await read(waits)
            continue
        stamp = (mock.clock() - timedelta(seconds=changed)).isoformat()
        mock.in_list["1002"] = {"modifiedDate": stamp}
        await read(waits)


async def a_later_fill_is_booked_once(
    first: Seat, base: ModuleType, patch: pytest.MonkeyPatch, *, listed: bool
) -> None:
    """DNO-R16: the 200 of 1002 come at a drawn time up to 15 minutes later. Reads without a cursor and
    reads that go on from the last cursor, in this process and in new ones, book each fill once by its
    id. In the end 3 fills with 400 shares are there and no order is named."""
    rng, mock = random.Random(SEED), first.mock
    for case in range(CASES // 10):
        _a_new_day(first, base, patch, listed=listed)
        first.testing.the_three_orders(mock)
        comes = 300 if case == 0 else 70 + int(rng.random() * 900)
        times = [91 + int(rng.random() * 900) for _ in range(5)] if case else [120, 190, 300]
        booked: dict[str, Any] = {}
        chain, now = None, 0
        for seconds in [*sorted(times), 1000]:
            mock.clock.advance(timedelta(seconds=seconds - now))
            now, mock.late = seconds, {"1002": 200} if seconds < comes else {}
            if rng.random() < 0.4:
                a_new_process(base, patch)
            for start in (chain, None):
                page = await _fits(await _next_process(first, fills_page_size="50"), start)
                for fill in page.fills:
                    assert booked.setdefault(fill.fill_id, fill) == fill, case
            assert page.incomplete == (("dnse-1002",) if now < comes else ()), (case, now)
            wanted = ["1001-100", "1002-200", "1003-100"]
            if now < comes:
                wanted = wanted[:1] if now < 190 else [wanted[0], wanted[2]]
            assert _ids(page) == wanted, (case, now, comes)
            chain = page.cursor
        assert (len(booked), sum(fill.qty for fill in booked.values())) == (3, 400), case


async def only_the_fills_wait(
    desk: Desk,
    signed_in: Callable[[], Coroutine[Any, Any, Seat]],
    patch: pytest.MonkeyPatch,
    *,
    listed: bool,
) -> None:
    """DNO-R17 as a table: 1002 waits and 1004 is open. The open orders, the account, the search of an
    order, an order and a cancel answer as they do when 1002 is complete, with the same requests."""
    calls: dict[str, Callable[[Any], Any]] = {
        "open orders": lambda c: c.open_orders(),
        "account": lambda c: c.account(),
        "find order": lambda c: c.find_order(desk.order("lost", qty=Decimal(700)), c.now()),
        "submit": lambda c: c.submit(desk.order("new")),
        "cancel": lambda c: c.cancel("ours"),
    }

    async def one(name: str, *, waits: bool) -> tuple[Any, list[Any], Any]:
        seat = await signed_in()
        mock = seat.mock
        seat.answer = SecondRead(mock, listed=listed)
        _, two, _ = seat.testing.the_three_orders(mock)
        four = mock.past_order(mock.clock(), quantity=100, orderStatus="New")
        seat.connector.remember_orders({"ours": (four, desk.order("ours"))})
        mock.clock.advance(timedelta(minutes=2))
        mock.late = {two: 200} if waits else {}
        seat.tape.clear()
        with patch.context() as fixed:
            numbers = iter(range(1, 99))
            uuid = importlib.import_module("uuid")
            fixed.setattr(uuid, "uuid4", lambda: uuid.UUID(int=next(numbers), version=4))
            said = await calls[name](seat.connector)
        sent = [(r.method, str(r.url), r.headers.raw, r.content) for r in seat.tape]
        if name == "open orders":
            assert [state.venue_order_id for state in said] == [four]
        return said, sent, await _fits(seat)

    for name in calls:
        said, sent, page = await one(name, waits=True)
        assert (said, sent) == (await one(name, waits=False))[:2], name
        assert (len(page.fills), page.incomplete, bool(sent)) == (1, ("dnse-1002",), True), name


async def the_detail_and_the_list_name_one_quantity(
    first: Seat, base: ModuleType, patch: pytest.MonkeyPatch
) -> None:
    """DNO-R18, where DNSE lists no executions: drawn states and quantities in the list and in the detail
    at drawn ages. The fill comes when both are finished and the detail has what the list names. Else no
    fill of the order comes and the page names it. When both say the same it comes once."""
    rng, seen, mock = random.Random(SEED), set(), first.mock
    examples: list[tuple[str, int, str, int, int]] = [
        ("Canceled", 60, "Canceled", 60, 0),
        ("Canceled", 60, "Canceled", 40, 0),
        ("Rejected", 60, "Rejected", 40, 119),
        ("Filled", 0, "Filled", 100, 0),
        ("PartiallyFilled", 60, "Filled", 100, 119),
        ("PartiallyFilled", 60, "Canceled", 60, 120),
        ("PartiallyFilled", 60, "PartiallyFilled", 60, 0),
    ]
    states = (*_FINISHED, "Filled", "Filled", "New", "Settling")
    for case in range(CASES // 2):
        _a_new_day(first, base, patch, listed=False)
        in_list, named, in_detail, filled, age = (
            examples[case]
            if case < len(examples)
            else (
                _one(rng, states), _one(rng, (20, 60, 100)), _one(rng, states),
                _one(rng, (20, 60, 100)), _one(rng, (0, 1, 119, 120, 121, 900)),
            )
        )  # fmt: skip
        changed = mock.clock() - timedelta(seconds=age)
        mock.past_order(changed - timedelta(minutes=5), 100)
        number = mock.past_order(changed, 60, quantity=100)
        mock.past_order(changed + timedelta(seconds=1), 100)
        mock.in_list[number] = {"orderStatus": in_list, "fillQuantity": named}
        mock.in_detail[number] = {"orderStatus": in_detail, "fillQuantity": filled}
        page = await _fits(await _next_process(first, fills_page_size="50"))
        target = 100 if in_list == "Filled" else named
        ended = in_list in _FINISHED, in_detail in _FINISHED
        whole = all(ended) and filled == target and (in_detail != "Filled" or filled == 100)
        short = any(ended) and not whole
        ids = ["1001-100", *[f"1002-{target}"] * whole, *["1003-100"] * (not short or age >= 120)]
        assert _ids(page) == ids, (case, in_list, named, in_detail, filled, age)
        assert page.incomplete == (("dnse-1002",) if short else ()), (case, in_list, in_detail)
        seen.add((*ended, whole, short and age < 120))
        mock.in_list[number] = mock.in_detail[number] = {
            "orderStatus": "Canceled",
            "fillQuantity": 60,
        }
        for _ in range(2):
            page = await _fits(await _next_process(first, fills_page_size="50"))
            assert _ids(page) == ["1001-100", "1002-60", "1003-100"], case
            assert page.incomplete == (), case
    assert len(seen) == 8, seen


async def an_open_order_gives_what_the_list_names(
    first: Seat, base: ModuleType, patch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """DNO-R19: an open order with drawn executions, of which the list names a part, and one that finished
    at a drawn time. An execution above the list that is less than 2 minutes old is held back, and the
    page ends before the first one. Without a measured clock none is. The order is never named."""
    rng, seen, mock = random.Random(SEED), set(), first.mock
    examples: list[tuple[tuple[int, ...], int, Any]] = [
        ((60, 0), 60, 0),
        ((130, 119), 60, 0),
        ((130, 120), 60, 0),
        ((60, 0), 100, 0),
        ((60, 0), 60, None),
        ((60, 0), 60, 240),
        ((60, 0), 60, -240),
        ((60, -1), 60, 0),
        ((60, -3600), 60, 0),
    ]
    for case in range(CASES // 2):
        _a_new_day(first, base, patch, listed=True)
        ages, named, ahead = (
            examples[case]
            if case < len(examples)
            else (
                tuple(sorted((_one(rng, (0, 1, 119, 120, 121, 600)) for _ in range(3)), reverse=True)),
                _one(rng, (50, 60, 100, 140)),
                _one(rng, (0, 0, 240, -240, 301, None)),
            )
        )  # fmt: skip
        mock.ahead = None if ahead is None else timedelta(seconds=ahead)
        now = mock.clock() + timedelta(seconds=ahead or 0)
        parts = (60, 40, 40)[: len(ages)]
        number = mock.past_order(now, *parts, quantity=500, orderStatus="PartiallyFilled")
        for report, age in zip(mock._executions[number], ages, strict=True):
            report["modifiedDate"] = (now - timedelta(seconds=age)).isoformat()
        other = _one(rng, (0, 1, 119, 700))
        mock.past_order(now - timedelta(seconds=other), 100)
        mock.in_list[number] = {"fillQuantity": named}
        known, totals = ahead not in (301, None), (60, 100, 140)
        held = [
            age
            for age, total in zip(ages, totals, strict=False)
            if total > named and known and -1 <= age < 120
        ]
        there = [(-age, f"{number}-{total}") for age, total in zip(ages, totals, strict=False)]
        there = [one for one in there if -one[0] not in held or int(one[1][5:]) <= named]
        there.append((-other, "1002-100"))
        ends = min((-age for age in held), default=9999)
        seat = await _next_process(first, fills_page_size="50")
        caplog.clear()
        page = await _fits(seat)
        wanted = [name for at, name in sorted(there) if at < ends]
        assert _ids(page) == wanted, (case, ages, named, ahead, other)
        assert (page.incomplete, _incomplete(caplog)) == ((), []), case
        seen.add((bool(held), len(wanted) < len(there), known))
        mock.in_list.clear()  # the next read, with a list that has them all
        rest = await _fits(await _next_process(first, fills_page_size="50"), page.cursor)
        if held and min(ages) >= 0:
            both = [*_ids(page), *_ids(rest)]
            assert sorted(both) == sorted(
                [*(f"{number}-{t}" for t in totals[: len(ages)]), "1002-100"]
            )
    assert len(seen) == 4, seen


async def through_the_service_the_three_orders(
    serve: Callable[[], ConnectorService],
    prepare: Callable[[ConnectorService], Coroutine[Any, Any, Any]],
    sign_in: Callable[[ConnectorService], Coroutine[Any, Any, Any]],
    target: str,
    mock: Any,
    three_orders: Callable[[Any], Any],
    base: ModuleType,
    patch: pytest.MonkeyPatch,
    *,
    later: bool,
) -> None:
    """DNO-R14 to DNO-R16 through the service that every vth command uses: the three orders of the
    examples at 10:02:00, 10:03:10 and 10:05:00, in one process or, with ``later``, in a new one each
    time. The pages of the rules, and each fill once in the journal."""
    a_new_process(base, patch)
    three_orders(mock)
    start, first = mock.clock(), None
    for seconds, wanted, booked in (
        (120, ["1001-100"], 1),
        (190, ["1001-100", "1003-100"], 2),
        (300, ["1001-100", "1002-200", "1003-100"], 3),
    ):
        mock.clock._now = start + timedelta(seconds=seconds)
        mock.late = {"1002": 200} if seconds < 300 else {}
        if later:
            a_new_process(base, patch)
        async with serve() as service:
            await (prepare if first is None else sign_in)(service)
            page = await service.fills(target, None)
            assert [fill["fill_id"] for fill in page["fills"]] == wanted, seconds
            assert page.get("incomplete") == (["dnse-1002"] if seconds < 300 else None), seconds
            first = first or page["cursor"]
            if seconds == 300:  # and on from the first page, before the fill
                page = await service.fills(target, first)
                assert [fill["fill_id"] for fill in page["fills"]] == wanted[1:]
            stored, unreadable = service.fill_journal(target).read()
            assert (len(stored), unreadable) == (booked, 0), seconds
            assert sorted(fill["fill_id"] for fill in stored) == wanted, seconds
    assert sum(Decimal(fill["qty"]) for fill in stored) == 400


# ---------------------------------------------------------------------- DNO-R21, for DNSE

#: What DNSE may write as the price of a fill of an order at 25,000; ``GONE``: the field is not there.
_FILL_PRICES: Final = (GONE, GONE, None, None, 0, -100, 24900)


def _is_unknown(price: Any) -> bool:
    """Whether DNSE names no price at all: 0 is a price that it wrote."""
    return price is GONE or price is None


async def _reader(first: Seat, base: ModuleType, unlisted: set[str]) -> Seat:
    """A new connector of this process. On live DNSE lists every execution, so there the orders in
    ``unlisted`` take the way of the order detail by hand."""
    seat = await _next_process(first, fills_page_size="50")
    call = seat.connector._call

    async def without_executions(method: str, path: str, **how: Any) -> Any:
        if "/executions/" in path and path.rpartition("/")[2] in unlisted:
            raise base._NotOnSandbox("not found")
        return await call(method, path, **how)

    if seat.connector.config.environment is Environment.LIVE:
        seat.connector._call = without_executions
    return seat


async def an_unknown_price_can_be_settled(
    desk: Desk, seats: tuple[Seat, ...], base: ModuleType, patch: pytest.MonkeyPatch
) -> None:
    """DNO-R21: 1,000 drawn orders at 25,000 over the environments of ``seats``, the source of the fill,
    its price in the list and in the second read, and the age of the last change. Each is read by new
    connectors of one process, against a read that asks for all: the same page, or the same error.

    A fill without a price is kept only on the sandbox, from the order detail, 2 minutes after the last
    change and while neither answer names a price. Its price and its fee stay unknown. When DNSE names a
    price later, the order is asked for and the page has that price."""
    rng, seen = random.Random(SEED), set()
    for seat in seats:
        seat.answer = SecondRead(seat.mock, listed=True)

    async def read(first: Seat, number: str, asks: bool, case: Any) -> Any:
        """The next read, which asks for the order or not, and what a read that asks for all gives."""
        kept, seat = base.settled.KEPT, await _reader(first, base, first.answer.unlisted)
        a_new_process(base, patch)
        every = await _read(await _reader(first, base, first.answer.unlisted), None)
        patch.setattr(base.settled, "KEPT", kept)
        ended, page = await _read(seat, None)
        assert _asked_for(seat) == ([number] if asks else []), case
        assert ended == every[0], case
        assert ended != "ok" or page == every[1], case
        return page if ended == "ok" else None

    for number_of_case in range(CASES):
        first = _one(rng, seats)
        environment, mock = first.connector.config.environment, first.mock
        mock._orders.clear(), mock._executions.clear(), mock.late.clear()
        a_new_process(base, patch)
        source, in_list, price = (
            _one(rng, ("order", "order", "execution")), _one(rng, _FILL_PRICES),
            _one(rng, _FILL_PRICES),
        )  # fmt: skip
        age = _one(rng, (0, 60, 119, 119.999999, 120, 120, 120.000001, 3600, 259200))
        rest, late = _one(rng, (0, 0, 100)), _one(rng, (0, 0, 0, 100))
        case = (number_of_case, environment.value, source, in_list, price, age, rest, late)
        number = mock.past_order(
            mock.clock() - timedelta(seconds=age), 100, quantity=100 + rest,
            orderStatus="Canceled" if rest else "Filled",
        )  # fmt: skip
        row, (report,), mock.late = mock._orders[number], mock._executions[number], {number: late}
        for fields, name, value in ((row, "averagePrice", in_list), (report, "lastPrice", price)):
            fields.pop(name) if value is GONE else fields.update({name: value})
        first.answer.unlisted = {number} if source == "order" else set()
        first.answer.changes = {number: {"averagePrice": price}}

        named = not _is_unknown(price) and price > 0
        unknown = source == "order" and _is_unknown(price) and _is_unknown(in_list)
        fits = named or (unknown and environment is Environment.SANDBOX)
        kept = fits and age >= 120 and not late
        for turn in range(3):
            page = await read(first, number, not (turn and kept), case)
            for fill in page.fills if page else ():
                if source == "order":
                    assert fill.to_dict()["source"] == "order", case
                    assert fill.price == (24900 if named else None), case
                    assert (fill.fee is None) is (not named), case
                else:
                    assert fill.price == (0 if _is_unknown(price) else price), case
        seen.add((environment, source, unknown, age >= 120, kept))

        # DNSE names a price later: the line differs, and the page has that price.
        row["averagePrice"] = report["lastPrice"] = 24800
        mock.late, first.answer.changes = {}, {}
        for turn in range(2):
            page = await read(first, number, not (turn and age >= 120), case)
            assert [fill.price for fill in page.fills] == [24800], case
    for seat in seats:
        environment = seat.connector.config.environment
        for age_fits in (True, False):
            kept = age_fits and environment is Environment.SANDBOX
            assert (environment, "order", True, age_fits, kept) in seen


async def _reads_of_one_order(
    first: Seat,
    base: ModuleType,
    patch: pytest.MonkeyPatch,
    *,
    in_list: Any = GONE,
    in_detail: Any = GONE,
    ago: float = 120,
    listed: bool = False,
) -> list[tuple[bool, Any, Any]]:
    """Three reads by new connectors of one new process: whether each asked for the order, and the price
    and the fee of its fill. The order is 100 of 100 at 25,000, filled ``ago`` seconds before the first
    read. With ``listed`` its execution has no price either."""
    a_new_process(base, patch)
    first.mock._orders.clear(), first.mock._executions.clear()
    first.answer = SecondRead(first.mock, listed=True)
    number = first.mock.past_order(first.mock.clock() - timedelta(seconds=ago), 100)
    first.mock._orders[number].update(averagePrice=in_list)
    if in_list is GONE:
        del first.mock._orders[number]["averagePrice"]
    for report in first.mock._executions[number]:
        del report["lastPrice"]
    first.answer.changes = {number: {"averagePrice": in_detail}}
    first.answer.unlisted = set() if listed else {number}
    return [await _one_read(first, base) for _ in range(3)]


async def _one_read(first: Seat, base: ModuleType) -> tuple[bool, Any, Any]:
    """The next read by a new connector: whether it asked for the one order, its price and its fee."""
    seat = await _reader(first, base, first.answer.unlisted)
    (fill,) = (await _fits(seat)).fills
    return bool(_asked_for(seat)), fill.price, fill.fee


#: What a read gives that asked for an order without a price, and one that did not.
_ASKED: Final = (True, None, None)
_FROM_MEMORY: Final = (False, None, None)


async def an_order_without_a_price_by_its_examples(
    first: Seat, base: ModuleType, patch: pytest.MonkeyPatch
) -> None:
    """DNO-R21 by its example: a sandbox order that filled 100 of 100 for 2 minutes, without a price, is
    asked for once and costs no request at the next read. Its price and its fee stay unknown. One second
    less: it is asked for again, until the 2 minutes are over. A new process asks for it once."""
    for price in (GONE, None):
        said = await _reads_of_one_order(first, base, patch, in_list=price, in_detail=price)
        assert said == [_ASKED, _FROM_MEMORY, _FROM_MEMORY], price
        a_new_process(base, patch)
        assert await _one_read(first, base) == _ASKED
        assert await _one_read(first, base) == _FROM_MEMORY
        said = await _reads_of_one_order(
            first, base, patch, in_list=price, in_detail=price, ago=119
        )
        assert said == [_ASKED] * 3, price
        first.mock.clock.advance(timedelta(seconds=1))
        assert await _one_read(first, base) == _ASKED
        assert await _one_read(first, base) == _FROM_MEMORY


async def an_order_without_a_price_is_asked_for_on_live(
    first: Seat, base: ModuleType, patch: pytest.MonkeyPatch
) -> None:
    """DNO-R21, refused: the same order on ``LIVE`` is asked for at every read."""
    assert first.connector.config.environment is Environment.LIVE
    for ago in (120, 3600):
        assert await _reads_of_one_order(first, base, patch, ago=ago) == [_ASKED] * 3


async def an_execution_without_a_price_is_asked_for(
    first: Seat, base: ModuleType, patch: pytest.MonkeyPatch
) -> None:
    """DNO-R21, refused: a fill of an execution without a price, on the sandbox and on live, also when the
    other part of the order has one. And no price without an order detail that says so."""
    said = await _reads_of_one_order(first, base, patch, ago=3600, listed=True)
    assert said == [(True, 0, 0)] * 3
    for without in (0, 1):
        a_new_process(base, patch)
        first.mock._orders.clear(), first.mock._executions.clear()
        ended = first.mock.clock() - timedelta(hours=1)
        number = first.mock.past_order(ended, 60, 40)
        del first.mock._executions[number][without]["lastPrice"]
        for _ in range(3):
            seat = await _reader(first, base, set())
            assert len((await _fits(seat)).fills) == 2
            assert _asked_for(seat) == [number], without

    row = {**first.mock.order(number), "averagePrice": None}
    fills = (base.wire.order_fill(row, row, "of the order"),)
    assert fills[0].price is None
    for detail, environment, settled in (
        (row, Environment.SANDBOX, True),
        (None, Environment.SANDBOX, False),
        (row, Environment.LIVE, False),
        (None, Environment.LIVE, False),
    ):
        said = base.settled.is_settled(row, detail, fills, first.mock.clock(), environment)
        assert said is settled, (detail is None, environment)


async def a_price_of_0_in_the_detail_is_asked_for(
    first: Seat, base: ModuleType, patch: pytest.MonkeyPatch
) -> None:
    """DNO-R21, refused: the order detail names a price of 0. The price of the fill is unknown, as before,
    and the order is asked for at every read, whatever the list has."""
    for in_list in (GONE, None, 0, 24900):
        for zero in (0, "0", "0.00"):
            said = await _reads_of_one_order(
                first, base, patch, in_list=in_list, in_detail=zero, ago=3600
            )
            assert said == [_ASKED] * 3, (in_list, zero)


async def a_price_that_only_the_list_names_is_asked_for(
    first: Seat, base: ModuleType, patch: pytest.MonkeyPatch
) -> None:
    """DNO-R21, refused: the list names a price and the order detail none, so the price is not unknown.
    The order is asked for at every read, until the detail has the price."""
    for in_list in (24900, "24900", 0):
        for in_detail in (GONE, None):
            said = await _reads_of_one_order(
                first, base, patch, in_list=in_list, in_detail=in_detail, ago=3600
            )
            assert said == [_ASKED] * 3, (in_list, in_detail)
        first.answer.changes = {}
        for number in first.mock._orders:
            first.mock._orders[number]["averagePrice"] = 24900
        said = [await _one_read(first, base) for _ in range(2)]
        assert [(asked, price) for asked, price, _ in said] == [(True, 24900), (False, 24900)]


async def a_price_that_is_named_later_is_read(
    first: Seat, base: ModuleType, patch: pytest.MonkeyPatch, *, later: bool
) -> None:
    """DNO-R21: an order without a price is in memory, or with ``later`` a new process reads it. DNSE names
    a price: the order is asked for, the fill has this price and its fee, and the next read costs no
    request. DNSE names another one, and none: each time the page has what DNSE says now."""
    said = await _reads_of_one_order(first, base, patch, ago=3600)
    assert said == [_ASKED, _FROM_MEMORY, _FROM_MEMORY]
    first.answer.changes, (row,) = {}, first.mock._orders.values()
    for price in (24900, 24800, None):
        row.update(averagePrice=price)
        if later:
            a_new_process(base, patch)
        first_one, second = [await _one_read(first, base) for _ in range(2)]
        assert first_one[:2] == (True, price)
        assert (first_one[2] is None) is (price is None)
        assert second == (False, *first_one[1:])


#: What DNO-R21 refuses, each as a change of the code that the property must notice.
FAULTS_OF_AN_UNKNOWN_PRICE: Final = (
    "kept on live",
    "kept at a price of 0",
    "kept while the list alone names a price",
    "kept without the price of an execution",
    "kept 1 second before the 2 minutes",
    "kept while its fills do not add up",
    "kept when a price is named later",
    "not kept at all",
    "the limit price is the price of the fill",
    "the limit price is kept as the price of the fill",
    "a fee of 0 is kept",
)


def plant(base: ModuleType, patch: pytest.MonkeyPatch, fault: str) -> None:
    """From now on the DNSE code has ``fault``, one of ``FAULTS_OF_AN_UNKNOWN_PRICE``."""
    assert fault in FAULTS_OF_AN_UNKNOWN_PRICE
    settled, wire = base.settled, base.wire
    is_settled, keep, order_fill = settled.is_settled, settled.Kept.keep, wire.order_fill

    def without(row: Any, *prices: Any) -> Any:
        named = row is not None and row.get("averagePrice") in prices
        return {**row, "averagePrice": None} if named else row

    def settles(row: Any, detail: Any, fills: Any, at: Any, environment: Any) -> bool:
        if fault == "kept on live":
            environment = Environment.SANDBOX
        if fault == "kept at a price of 0":
            row, detail = without(row, 0), without(detail, 0)
        if fault == "kept while the list alone names a price":
            row = without(row, row.get("averagePrice"))
        if fault == "kept without the price of an execution" and detail is None:
            fills = [replace(fill, price=fill.price or Decimal(1)) for fill in fills]
        if fault == "kept 1 second before the 2 minutes" and at is not None:
            at += timedelta(seconds=1)
        if fault == "kept while its fills do not add up":
            row = {**row, "quantity": sum(fill.qty for fill in fills)}
            row["fillQuantity"] = row["quantity"] = int(row["quantity"])
        if fault == "not kept at all" and any(fill.price is None for fill in fills):
            return False
        return bool(is_settled(row, detail, fills, at, environment))

    def at_the_limit(row: Any, fill: Any) -> Any:
        if fill is None or fill.price is not None:
            return fill
        if fault == "a fee of 0 is kept":
            return replace(fill, fee=Decimal(0))
        return replace(fill, price=Decimal(row["price"]), fee=Decimal(0))

    patch.setattr(settled, "is_settled", settles)
    if fault == "kept when a price is named later":
        patch.setattr(settled, "_LINE", tuple(n for n in settled._LINE if n != "averagePrice"))
    if fault == "the limit price is the price of the fill":
        patch.setattr(wire, "order_fill", lambda row, *a: at_the_limit(row, order_fill(row, *a)))
    if fault in ("the limit price is kept as the price of the fill", "a fee of 0 is kept"):
        patch.setattr(
            settled.Kept, "keep",
            lambda kept, account, row, fills: keep(
                kept, account, row, [at_the_limit(row, fill) for fill in fills]
            ),
        )  # fmt: skip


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
