"""The rules SPL-R1 to SPL-R8 on this package's connector (`_kit/rules.py`)."""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal

import httpx
import pytest
from _kit.desk import DESKS, Seat
from vector_trading.connectors.errors import RateLimited, UnknownOrderState

from _kit.rules import Rules
from vth.community_equitysi.dnse_sandbox import DnseSandbox
from vth.community_equitysi.dnse_sandbox._dnse import testing


class TestSandboxRules(Rules):
    connector_class = DnseSandbox
    testing = testing
    venue = "dnse"
    core_class = "dnse.sandbox:DnseSandbox"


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
