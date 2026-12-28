"""The rules SPL-R1 to SPL-R8 and RED-R1 on one connector class, each with its allowed and its
refused case, and the two checks of REMB-R1, which the tests of the DNSE connectors call.

A plugin's ``tests/test_rules.py`` subclasses ``Rules`` once for each connector it has. A property runs
``CASES`` drawn cases from a fixed seed; a failure names the case. SPL-R9, the copies, is
``scripts/tests/test_vendor.py`` in EquitySI/vth-community.
"""

from __future__ import annotations

import importlib
import json
import random
import re
from collections.abc import Callable, Coroutine
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar, Final

import httpx
import pytest

from vector_trading.connectors.demo_guard import ORDER_ROWS, Right
from vector_trading.connectors.errors import (
    ConstraintViolation,
    RateLimited,
    UnknownOrderState,
)
from vector_trading.connectors.models import Environment, OrderRequest, OrderStatus, Side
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
