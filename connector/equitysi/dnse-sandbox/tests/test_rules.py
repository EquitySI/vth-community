"""The rules SPL-R1 to SPL-R8, RED-R1 and REMB-R1 on this package's connector (`_kit/rules.py`)."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from _kit.desk import DESKS, Seat, stand_in
from vector_trading.connectors.errors import RateLimited, UnknownOrderState
from vector_trading.connectors.models import Environment

from _kit.rules import (
    Rules,
    now_holds,
    only_the_order_that_was_sent,
    through_the_service_only_the_order_that_was_sent,
)
from vth.community_equitysi.dnse_sandbox import DnseSandbox
from vth.community_equitysi.dnse_sandbox._dnse import testing


PROCESSES = pytest.mark.parametrize("later", [False, True], ids=["same process", "new process"])


class TestSandboxRules(Rules):
    connector_class = DnseSandbox
    testing = testing
    venue = "dnse"
    core_class = "dnse.sandbox:DnseSandbox"

    # -------------------------------------------------------------- REMB-R1

    @PROCESSES
    def test_remb_r1_only_the_order_that_was_sent_is_cancelled_and_named(self, later: bool) -> None:
        asyncio.run(only_the_order_that_was_sent(self.desk, self.signed_in, later=later))

    @PROCESSES
    def test_remb_r1_through_the_service_no_cancel_and_no_fill_of_another_order(
        self, tmp_path: Path, later: bool
    ) -> None:
        mock, tape = stand_in(self.desk, testing, Environment.SANDBOX), []

        def handle(request: httpx.Request) -> httpx.Response:
            tape.append(request)
            response: httpx.Response = mock.handler(request)
            return response

        asyncio.run(
            through_the_service_only_the_order_that_was_sent(
                self.desk,
                lambda: self._service(tmp_path, mock, handle),
                self._add_account,
                self._sign_in,
                self._target,
                mock,
                lambda rule: len([r for r in tape if self.desk.matches(rule, r)]),
                later=later,
            )
        )


async def _signed_in() -> Seat:
    seat = Seat(DESKS["dnse"], DnseSandbox, testing)
    await seat.sign_in()
    return seat


def test_r1_a_buy_of_100_at_25000_is_sent_in_whole_numbers() -> None:
    """`"price":25000,"quantity":100`, however the order wrote the two numbers."""

    async def work() -> None:
        seat = await _signed_in()
        order = seat.desk.order("buy", qty=Decimal("100.0"), limit_price=Decimal("25000.00"))
        await seat.connector.submit(order)
        (request,) = seat.orders
        text = request.content.decode()
        package = json.loads(text)["loanPackageId"]
        assert text == (
            '{"symbol":"ACB","side":"NB","orderType":"LO","price":25000,"quantity":100,'
            f'"loanPackageId":{package}}}'
        )
        assert isinstance(package, int)

    asyncio.run(work())


def test_r4_a_403_of_a_used_up_limit_keeps_the_token_and_another_403_does_not() -> None:
    """HTTP 403 with `OA-401` is a limit; a 403 that says anything else ends the session."""

    async def work(code: str) -> tuple[str, bool, int]:
        seat = await _signed_in()
        reply = httpx.Response(403, json={"status": 403, "code": code, "message": "x"})
        seat.answer = lambda r: reply if seat.desk.matches(seat.desk.create, r) else None
        with pytest.raises(Exception) as refused:
            await seat.connector.submit(seat.desk.order("limited"))
        kept = seat.connector.authenticated
        return refused.value.code, kept, len(seat.orders)

    assert asyncio.run(work("OA-401")) == (RateLimited.code, True, 1)
    assert asyncio.run(work("OA-403")) == ("CONNECTOR_AUTH_REQUIRED", False, 1)


def test_r8_an_order_number_that_now_names_another_order_is_not_cancelled() -> None:
    """DNSE's sandbox may give a number again: order 1001 of this home is another order there now."""

    async def work() -> None:
        first = await _signed_in()
        ack = await first.connector.submit(first.desk.order("ours"))
        later = Seat(DESKS["dnse"], DnseSandbox, testing, mock=first.mock)
        await later.sign_in()
        other = later.desk.order("ours", limit_price=Decimal("26000"))
        later.connector.remember_orders({"ours": (ack.venue_order_id, other)})
        with pytest.raises(UnknownOrderState) as unknown:
            await later.connector.cancel("ours")
        assert unknown.value.code == "ORDER_UNKNOWN"
        assert later.cancels == []

    asyncio.run(work())


def test_r8_a_filled_order_is_not_cancelled() -> None:
    async def work() -> None:
        seat = await _signed_in()
        await seat.connector.submit(seat.desk.order("filled"))
        seat.mock.fill_one(["filled"])
        with pytest.raises(UnknownOrderState):
            await seat.connector.cancel("filled")
        assert seat.cancels == []

    asyncio.run(work())


def test_remb_r1_a_fill_from_the_order_itself_has_the_name_of_its_order_only() -> None:
    """DNSE's sandbox lists no executions, so a finished order is its own fill (NOTES.md)."""

    async def work() -> None:
        seat = await _signed_in()
        order = seat.desk.order("c-1")
        number = str((await seat.connector.submit(order)).venue_order_id)
        seat.mock.as_seen = True
        other = replace(order, symbol="HPG", qty=Decimal(300), limit_price=Decimal(26000))
        for held, name in ((other, f"dnse-{number}"), (order, "c-1")):
            now_holds(seat.mock, seat.desk, number, held)
            seat.mock.fill(number)
            (fill,) = (await seat.connector.fills_since(None)).fills
            assert (fill.client_order_id, fill.symbol, fill.qty) == (name, held.symbol, held.qty)
        assert seat.cancels == []
        assert len(seat.orders) == 1

    asyncio.run(work())
