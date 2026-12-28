"""The rules of an order, LSO-R1 to LSO-R11 and DNO-R1 to DNO-R3, each with its allowed and its refused
case.

They run through vth's connector service, which every command and tool uses, on scratch homes and DNSE's
stand-in. A property runs ``CASES`` drawn cases from a fixed seed, and a failure names its case.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import re
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from email.utils import format_datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from test_stream import GUIDE_SIGNED_IN, GUIDE_WELCOME, Line
from test_stream import order as order_message
from vector_trading.connectors import stream
from vector_trading.connectors.errors import (
    ORDERS_REFUSED,
    AccountHalted,
    AuthRequired,
    ConnectorError,
    ConstraintViolation,
)
from vector_trading.connectors.models import Environment, OrderRequest, OrderType, TimeInForce
from vector_trading.connectors.models import Side as Way
from vector_trading.connectors.service import AccountRef, ConnectorService
from venue import CODE, FIELDS, ORDER, Accounts, Venue, error, order

from vth.community_kimnt93.dnse_lightspeed_api_v2._dnse import base, testing
from vth.community_kimnt93.dnse_lightspeed_api_v2.reads import Side

CASES, SEED = 1000, 5508
SYMBOLS = ("ACB", "HPG", "FPT")
HOST = "sb-openapi.dnse.com.vn"


@pytest.fixture(autouse=True)
def no_wait_for_the_disk(monkeypatch: pytest.MonkeyPatch) -> None:
    """vth waits for the disk at every journal line; thousands of drawn orders need not."""
    monkeypatch.setattr(os, "fsync", lambda _descriptor: None)


def run(work: Awaitable[None]) -> None:
    async def whole() -> None:
        await work

    asyncio.run(whole())


async def outcome(call: Awaitable[Any]) -> str:
    """``ok``, or the code of the refusal."""
    try:
        await call
    except ConnectorError as exc:
        return exc.code
    return "ok"


def draw(rng: random.Random, client_order_id: str, **changes: Any) -> OrderRequest:
    """A good order: whole lots, on the price step, for the day."""
    good = order(
        client_order_id,
        symbol=rng.choice(SYMBOLS),
        side=rng.choice((Way.BUY, Way.SELL)),
        qty=Decimal(100 * rng.randint(1, 50)),
        limit_price=Decimal(100 * rng.randint(10, 2000)),
    )
    return replace(good, **changes)


def homes(tmp_path: Path, size: int) -> Iterator[tuple[Accounts, range]]:
    """A new home for every ``size`` cases: the core reads the journals again for each order."""
    for first in range(0, CASES, size):
        yield Accounts(tmp_path / f"home{first}"), range(first, min(first + size, CASES))


async def submit(service: ConnectorService, request: OrderRequest, target: str = "") -> Any:
    said = await service.submit(target or Accounts.sandbox, request, dry_run=False)
    return said["ack"]


def body(request: httpx.Request) -> dict[str, Any]:
    fields: dict[str, Any] = json.loads(request.content)
    return fields


# ---------------------------------------------------------------- LSO-R1: only the sandbox connector


@pytest.mark.parametrize("demo_only", ["", "1"], ids=["demo-only-off", "demo-only-on"])
def test_r1_an_order_and_a_cancel_of_the_sandbox_connector_reach_the_sandbox_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, demo_only: str
) -> None:
    monkeypatch.setenv("VT_DEMO_ONLY", demo_only)

    async def work() -> None:
        async with accounts.process() as service:
            await accounts.sign_in(service)
            service.enable_live(accounts.sandbox, max_order_value="2500000", caps_currency="VND")
            assert venue.writes("POST") == []  # an enable sets the caps and sends nothing
            assert not (await submit(service, ORDER))["duplicate"]
            await service.cancel(accounts.sandbox, ORDER.client_order_id)

    accounts = Accounts(tmp_path)
    venue = accounts.venue
    run(work())
    (sent,), (cancelled,) = venue.writes("POST"), venue.writes("DELETE")
    assert sent.url.host == cancelled.url.host == HOST
    assert accounts.live_venue.requests == []


@pytest.mark.parametrize("demo_only", ["", "1"], ids=["demo-only-off", "demo-only-on"])
@pytest.mark.parametrize("call", ["submit", "cancel", "enable"])
def test_r1_the_live_connector_sends_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, call: str, demo_only: str
) -> None:
    """The account is signed in, ``live_enabled`` is true and it has a cap."""
    monkeypatch.setenv("VT_DEMO_ONLY", demo_only)

    async def make(service: ConnectorService) -> None:
        if call == "submit":
            await submit(service, ORDER, accounts.live)
        elif call == "cancel":
            await service.cancel(accounts.live, ORDER.client_order_id)
        else:
            service.enable_live(accounts.live, max_order_value="2500000", caps_currency="VND")

    async def work() -> None:
        async with accounts.process() as service:
            with pytest.raises(AccountHalted) as refused:
                await make(service)
            assert refused.value.details["reason"] == ORDERS_REFUSED

    accounts = Accounts(tmp_path)
    run(work())
    assert accounts.live_venue.requests == accounts.venue.requests == []


def test_r1_drawn_orders_and_cancels_leave_from_the_sandbox_connector_only(tmp_path: Path) -> None:
    rng = random.Random(SEED)

    async def work() -> None:
        for accounts, cases in homes(tmp_path, 25):
            sent, cancelled = 0, 0
            async with accounts.process() as service:
                await accounts.sign_in(service)
                for case in cases:
                    drawn, live = draw(rng, f"case{case}"), rng.random() < 0.5
                    target = accounts.live if live else accounts.sandbox
                    ended = [await outcome(submit(service, drawn, target))]
                    if rng.random() < 0.5:
                        ended.append(await outcome(service.cancel(target, drawn.client_order_id)))
                        cancelled += not live
                    sent += not live
                    assert set(ended) == {"CONNECTOR_HALTED" if live else "ok"}, case
                    assert len(accounts.venue.writes("POST")) == sent, case
                    assert len(accounts.venue.writes("DELETE")) == cancelled, case
            assert accounts.live_venue.requests == []
            assert {r.url.host for r in accounts.venue.requests} == {HOST}

    run(work())


# --------------------------------------------------- LSO-R2: a LIMIT day order, whole lots, on the step

#: What makes a good order one that DNSE is never asked for, and the field the refusal names.
WRONG: dict[str, tuple[Callable[[random.Random, OrderRequest], OrderRequest], str]] = {
    "lot": (lambda rng, o: replace(o, qty=o.qty + rng.randint(1, 99)), "qty"),
    "less than a lot": (lambda rng, o: replace(o, qty=Decimal(rng.randint(1, 99))), "qty"),
    "price step": (
        lambda rng, o: replace(o, limit_price=_price(o) + rng.randint(1, 99)),
        "limit_price",
    ),
    "part of a dong": (
        lambda rng, o: replace(o, limit_price=_price(o) + Decimal(rng.randint(1, 9)) / 10),
        "limit_price",
    ),
    "market": (lambda _rng, o: replace(o, type=OrderType.MARKET, limit_price=None), "type"),
    "time in force": (
        lambda rng, o: replace(
            o, tif=rng.choice([tif for tif in TimeInForce if tif is not TimeInForce.DAY])
        ),
        "type",
    ),
    "reduce only": (lambda _rng, o: replace(o, reduce_only=True), "reduce_only"),
}


def _price(request: OrderRequest) -> Decimal:
    assert request.limit_price is not None
    return request.limit_price


def test_r2_200_shares_at_25000_are_sent(tmp_path: Path) -> None:
    async def work() -> None:
        async with accounts.process() as service:
            await accounts.sign_in(service)
            await submit(service, order("c-2", qty=Decimal("200")))

    accounts = Accounts(tmp_path)
    run(work())
    (sent,) = accounts.venue.writes("POST")
    fields = body(sent)
    assert (fields["quantity"], fields["price"], fields["orderType"]) == (200, 25000, "LO")
    assert dict(sent.url.params) == {"marketType": "STOCK", "orderCategory": "NORMAL"}


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"qty": Decimal("150")}, "ORDER_CONSTRAINT"),
        ({"limit_price": Decimal("25050")}, "ORDER_CONSTRAINT"),
        ({"tif": TimeInForce.GTC}, "ORDER_CONSTRAINT"),
        ({"reduce_only": True}, "ORDER_CONSTRAINT"),
        # The core cannot value a market order without market data and refuses it before that.
        ({"type": OrderType.MARKET, "limit_price": None}, "CONNECTOR_CONFIG"),
    ],
    ids=["150-shares", "25050-dong", "good-till-cancelled", "reduce-only", "market"],
)
def test_r2_another_order_is_refused_and_the_journals_show_no_send(
    tmp_path: Path, changes: dict[str, Any], code: str
) -> None:
    async def work() -> None:
        async with accounts.process() as service:
            await accounts.sign_in(service)
            wrong = order("wrong", **changes)
            assert await outcome(submit(service, wrong)) == code
            assert accounts.venue.writes("POST") == []
            (row,) = service.audit(accounts.sandbox).read()
            assert (row["client_order_id"], row["error"]["code"]) == ("wrong", code)
            assert "result" not in row
            assert await outcome(submit(service, order("right"))) == "ok"
            assert len(accounts.venue.writes("POST")) == 1

    accounts = Accounts(tmp_path)
    run(work())


def test_r2_drawn_orders_are_sent_when_they_are_good_and_refused_when_not() -> None:
    """At the connector itself: a wrong order makes no order request; one of a wrong kind, such as
    reduce-only, makes no request of any sort."""
    rng, names = random.Random(SEED), list(WRONG)
    seen: set[str] = set()

    async def work() -> None:
        connector = await venue.signed_in()
        for case in range(CASES):
            drawn, sent = draw(rng, f"case{case}"), len(venue.writes("POST"))
            if case % 2:
                await connector.submit(drawn)
                assert len(venue.writes("POST")) == sent + 1, case
                continue
            name = rng.choice(names)
            change, field = WRONG[name]
            before = len(venue.requests)
            with pytest.raises(ConstraintViolation) as refused:
                await connector.submit(change(rng, drawn))
            assert refused.value.code == "ORDER_CONSTRAINT"
            assert field in {problem["field"] for problem in refused.value.problems}, (case, name)
            assert len(venue.writes("POST")) == sent, (case, name)
            if field in ("type", "reduce_only"):
                assert len(venue.requests) == before, (case, name)
            seen.add(name)

    venue = Venue(Side.SANDBOX)
    run(work())
    assert seen == set(WRONG)


# ------------------------------------------------------------ LSO-R3: price and quantity as given


def test_r3_drawn_numbers_reach_dnse_as_whole_dong_and_shares() -> None:
    """However the number is written, ``25000.00`` or ``2.5E+4``, DNSE reads ``25000``."""
    rng = random.Random(SEED)

    def written(value: Decimal) -> Decimal:
        return rng.choice([value, value.normalize(), Decimal(f"{value}.0"), Decimal(f"{value}.00")])

    async def work() -> None:
        connector = await venue.signed_in()
        for case in range(CASES):
            drawn = draw(rng, f"case{case}")
            price, qty = int(_price(drawn)), int(drawn.qty)
            await connector.submit(
                replace(drawn, qty=written(drawn.qty), limit_price=written(_price(drawn)))
            )
            text = venue.writes("POST")[-1].content.decode()
            assert re.findall(r'"price": ?([^,}]+)', text) == [str(price)], case
            assert re.findall(r'"quantity": ?([^,}]+)', text) == [str(qty)], case
            fields = json.loads(text)
            assert fields["symbol"] == drawn.symbol, case
            assert fields["side"] == ("NB" if drawn.side is Way.BUY else "NS"), case
            assert set(fields) == {
                "symbol", "side", "orderType", "price", "quantity", "loanPackageId",
            }  # fmt: skip

    venue = Venue(Side.SANDBOX)
    run(work())


@pytest.mark.parametrize(
    "changes",
    [{"limit_price": Decimal("25")}, {"limit_price": Decimal("25000.5")}, {"qty": Decimal("1")}],
    ids=["thousands-of-dong", "half-a-dong", "lots"],
)
def test_r3_a_number_in_another_unit_is_refused_and_not_changed(changes: dict[str, Any]) -> None:
    async def work() -> None:
        connector = await venue.signed_in()
        assert await outcome(connector.submit(order("unit", **changes))) == "ORDER_CONSTRAINT"

    venue = Venue(Side.SANDBOX)
    run(work())
    assert venue.writes("POST") == []


# ----------------------------------------------------------------------- LSO-R4: at most the cap


@pytest.mark.parametrize(
    ("cap", "ended", "sent"), [("2500000", "ok", 1), ("2499999", "ORDER_CONSTRAINT", 0)]
)
def test_r4_100_shares_at_25000_and_the_cap(
    tmp_path: Path, cap: str, ended: str, sent: int
) -> None:
    async def work() -> None:
        async with accounts.process() as service:
            await accounts.sign_in(service)
            service.enable_live(accounts.sandbox, max_order_value=cap, caps_currency="VND")
            assert await outcome(submit(service, ORDER)) == ended

    accounts = Accounts(tmp_path)
    run(work())
    assert len(accounts.venue.writes("POST")) == sent


def test_r4_drawn_values_around_drawn_caps(tmp_path: Path) -> None:
    rng = random.Random(SEED)
    ends = set()

    async def work() -> None:
        for accounts, cases in homes(tmp_path, 25):
            sent = 0
            async with accounts.process() as service:
                await accounts.sign_in(service)
                for case in cases:
                    drawn = draw(rng, f"case{case}")
                    value = drawn.qty * _price(drawn)
                    away = rng.choice([-1, 0, 1]) * rng.choice([0, 1, 100, 10**6])
                    cap = max(value + away, Decimal(1))
                    service.enable_live(
                        accounts.sandbox, max_order_value=str(cap), caps_currency="VND"
                    )
                    ended = await outcome(submit(service, drawn))
                    sent += value <= cap
                    ends.add(ended)
                    assert ended == ("ok" if value <= cap else "ORDER_CONSTRAINT"), case
                    assert len(accounts.venue.writes("POST")) == sent, case

    run(work())
    assert ends == {"ok", "ORDER_CONSTRAINT"}


# ----------------------------------------------------------------- LSO-R5: one id, one order request


def test_r5_an_id_twice_and_the_id_with_another_quantity(tmp_path: Path) -> None:
    async def work() -> None:
        async with accounts.process() as service:
            await accounts.sign_in(service)
            first, again = await submit(service, ORDER), await submit(service, ORDER)
            assert (first["duplicate"], again["duplicate"]) == (False, True)
            assert first["venue_order_id"] == again["venue_order_id"]
            other = replace(ORDER, qty=Decimal("200"))
            assert await outcome(submit(service, other)) == "ORDER_DUPLICATE"

    accounts = Accounts(tmp_path)
    run(work())
    (sent,) = accounts.venue.writes("POST")
    assert body(sent)["quantity"] == 100


def test_r5_drawn_repeats_in_one_process_and_the_next(tmp_path: Path) -> None:
    rng = random.Random(SEED)
    ends = set()

    async def work() -> None:
        for accounts, cases in homes(tmp_path, 25):
            #: What the first order of each id was, and DNSE's number of it.
            known: dict[str, tuple[OrderRequest, str]] = {}
            contents = [draw(rng, "any") for _ in range(3)]
            service = accounts.process()
            await accounts.sign_in(service)
            for case in cases:
                if rng.random() < 0.1:
                    await service.aclose()
                    service = accounts.process()  # the same home; no new one-time code
                name = f"id{rng.randint(0, 19)}"
                drawn = replace(rng.choice(contents), client_order_id=name)
                first = known.get(name)
                try:
                    ack = await submit(service, drawn)
                except ConnectorError as refused:
                    assert refused.code == "ORDER_DUPLICATE", case
                    assert first is not None and first[0] != drawn, case
                    ends.add("another order")
                else:
                    assert ack["duplicate"] is (first is not None), case
                    assert first is None or first == (drawn, ack["venue_order_id"]), case
                    known.setdefault(name, (drawn, ack["venue_order_id"]))
                    ends.add("repeat" if first else "first")
                assert len(accounts.venue.writes("POST")) == len(known), case
            await service.aclose()

    run(work())
    assert ends == {"first", "repeat", "another order"}


# --------------------------------------------- LSO-R6: an unknown outcome stays unknown, never sent again


def _no_answer(kind: type[httpx.TransportError]) -> Callable[[httpx.Request], httpx.Response]:
    def answer(request: httpx.Request) -> httpx.Response:
        raise kind("no answer", request=request)

    return answer


UNKNOWN: dict[str, tuple[Callable[[httpx.Request], httpx.Response], str]] = {
    "read-timeout": (_no_answer(httpx.ReadTimeout), "VENUE_UNAVAILABLE"),
    "write-timeout": (_no_answer(httpx.WriteTimeout), "VENUE_UNAVAILABLE"),
    "connection-lost": (_no_answer(httpx.ReadError), "VENUE_UNAVAILABLE"),
    **{
        str(status): (
            lambda _request, status=status: httpx.Response(status, json={"message": "x"}),
            "VENUE_UNAVAILABLE",
        )
        for status in (500, 502, 503, 504)
    },
    "no-id": (lambda _request: httpx.Response(200, json={"symbol": "ACB"}), "ORDER_UNKNOWN"),
    "empty-id": (lambda _request: httpx.Response(200, json={"id": ""}), "ORDER_UNKNOWN"),
    "not-json": (lambda _request: httpx.Response(200, text="<html>"), "ORDER_UNKNOWN"),
    "no-body": (lambda _request: httpx.Response(200), "ORDER_UNKNOWN"),
}


@pytest.mark.parametrize("taken", [False, True], ids=["dnse-has-no-order", "dnse-has-the-order"])
@pytest.mark.parametrize("name", UNKNOWN)
def test_r6_an_order_without_a_clear_answer_is_unknown_and_never_sent_again(
    tmp_path: Path, name: str, taken: bool
) -> None:
    answer, code = UNKNOWN[name]
    accounts = Accounts(tmp_path)
    venue = accounts.venue

    def lost(request: httpx.Request) -> httpx.Response | None:
        if request.method != "POST" or not request.url.path.endswith("/orders"):
            return None
        if taken:
            venue.mock.handler(request)
        return answer(request)

    async def work() -> None:
        async with accounts.process() as service:
            await accounts.sign_in(service)
            venue.answer = lost
            with pytest.raises(ConnectorError) as first:
                await submit(service, ORDER)
            assert first.value.code == code
            if code == "VENUE_UNAVAILABLE":
                assert "outcome is unknown" in str(first.value)
            venue.answer = lambda _request: None  # DNSE answers again
            assert await outcome(submit(service, ORDER)) == "ORDER_UNKNOWN"
            await service.open_orders(accounts.sandbox)
        async with accounts.process() as service:
            assert await outcome(submit(service, ORDER)) == "ORDER_UNKNOWN"
            assert (await service.fills(accounts.sandbox, None))["fills"] == []
            rows = service.audit(accounts.sandbox).read()
            assert len(rows) == 3 and not any("result" in row for row in rows)

    run(work())
    assert len(venue.writes("POST")) == 1


# ----------------------------------------------------- LSO-R7: a used-up limit keeps the trading token


@pytest.mark.parametrize("limit", ["quota_used_up", "rate_limited"])
@pytest.mark.parametrize("method", ["POST", "DELETE"], ids=["order", "cancel"])
def test_r7_a_used_up_limit_is_not_tried_again_and_keeps_the_token(
    tmp_path: Path, method: str, limit: str
) -> None:
    async def work() -> None:
        async with accounts.process() as service:
            await accounts.sign_in(service)
            await submit(service, order("open"))
            venue.requests.clear()
            venue.mock.limit_next(method, limit)
            if method == "POST":
                ended = await outcome(submit(service, order("limited")))
            else:
                ended = await outcome(service.cancel(accounts.sandbox, "open"))
            assert ended == "CONNECTOR_RATE_LIMITED"
            assert len(venue.writes(method)) == 1
            if method == "POST":  # the same id is not sent again
                assert await outcome(submit(service, order("limited"))) == "ORDER_UNKNOWN"
                assert len(venue.writes("POST")) == 1
            venue.requests.clear()
            await submit(service, order("next"))
            await service.cancel(accounts.sandbox, "next")
            assert (len(venue.writes("POST")), len(venue.writes("DELETE"))) == (1, 1)
            assert not any("registration" in r.url.path for r in venue.requests)

    accounts = Accounts(tmp_path)
    venue = accounts.venue
    run(work())
    assert venue.mock.tokens_minted == 1


@pytest.mark.parametrize("method", ["POST", "DELETE"], ids=["order", "cancel"])
def test_r7_a_refused_token_asks_for_a_new_code(tmp_path: Path, method: str) -> None:
    """The other 403: DNSE does not take the token any more, so nothing goes out before a new code."""

    def refuse(request: httpx.Request) -> httpx.Response | None:
        return error("unauthorized") if request.method == method else None

    async def work() -> None:
        async with accounts.process() as service:
            await accounts.sign_in(service)
            await submit(service, order("open"))
            venue.answer = refuse
            call = (
                submit(service, order("refused"))
                if method == "POST"
                else service.cancel(accounts.sandbox, "open")
            )
            assert await outcome(call) == "CONNECTOR_AUTH_REQUIRED"
            venue.answer = lambda _request: None
            sent = len(venue.requests)
            assert await outcome(submit(service, order("next"))) == "CONNECTOR_AUTH_REQUIRED"
            assert len(venue.requests) == sent

    accounts = Accounts(tmp_path)
    venue = accounts.venue
    run(work())
    assert venue.mock.emails_sent == 0


# --------------------------------------- LSO-R8: a cancel only for an open order that is still the same

OPEN = ("Pending", "PendingNew", "New", "PartiallyFilled")
CHANGES: dict[str, dict[str, Any]] = {
    "symbol": {"symbol": "FPT"},
    "side": {"side": "NS"},
    "quantity": {"quantity": 300},
    "price": {"price": 24900},
    "symbol-and-quantity": {"symbol": "FPT", "quantity": 300},
}


async def _cancel_17(accounts: Accounts, row: dict[str, Any], new_process: bool) -> str:
    """This home's order 17 is ``row`` at DNSE now; how its cancel ends."""
    accounts.venue.mock._next_order = 17
    service = accounts.process()
    await accounts.sign_in(service)
    assert (await submit(service, ORDER))["venue_order_id"] == "17"
    accounts.venue.mock._orders["17"].update(row)
    if new_process:
        await service.aclose()
        service = accounts.process()
    try:
        return await outcome(service.cancel(accounts.sandbox, ORDER.client_order_id))
    finally:
        await service.aclose()


PROCESS = pytest.mark.parametrize("new_process", [False, True], ids=["one-process", "a-new-one"])


@PROCESS
@pytest.mark.parametrize("status", testing.VENUE_STATUSES)
def test_r8_a_cancel_is_sent_for_an_open_order_only(
    tmp_path: Path, status: str, new_process: bool
) -> None:
    accounts = Accounts(tmp_path)
    ended = asyncio.run(_cancel_17(accounts, {"orderStatus": status}, new_process))
    cancels = accounts.venue.writes("DELETE")
    if status in OPEN:
        assert ended == "ok"
        assert [r.url.path for r in cancels] == ["/accounts/0000000001/orders/17"]
    else:
        assert (ended, cancels) == ("ORDER_UNKNOWN", [])


@PROCESS
@pytest.mark.parametrize("change", CHANGES)
def test_r8_no_cancel_when_the_number_is_another_order_now(
    tmp_path: Path, change: str, new_process: bool
) -> None:
    accounts = Accounts(tmp_path)
    row = {"orderStatus": "New", **CHANGES[change]}
    assert asyncio.run(_cancel_17(accounts, row, new_process)) == "ORDER_UNKNOWN"
    assert accounts.venue.writes("DELETE") == []


def test_r8_no_cancel_for_an_order_of_somebody_else(tmp_path: Path) -> None:
    async def work() -> None:
        async with accounts.process() as service:
            await accounts.sign_in(service)
            number = accounts.venue.order(filled=False)
            (listed,) = await service.open_orders(accounts.sandbox)
            for name in ("never-sent", number, listed["client_order_id"]):
                assert await outcome(service.cancel(accounts.sandbox, name)) == "ORDER_UNKNOWN"

    accounts = Accounts(tmp_path)
    run(work())
    assert accounts.venue.writes("DELETE") == []


def test_r8_drawn_orders_in_drawn_states(tmp_path: Path) -> None:
    rng = random.Random(SEED)
    ends = set()

    async def work() -> None:
        for accounts, cases in homes(tmp_path, 25):
            venue, sent = accounts.venue, 0
            service = accounts.process()
            await accounts.sign_in(service)
            for case in cases:
                drawn = draw(rng, f"case{case}")
                ack = await submit(service, drawn)
                row = venue.mock._orders[ack["venue_order_id"]]
                row["orderStatus"] = rng.choice([*OPEN, *testing.VENUE_STATUSES])
                changes = {
                    "symbol": rng.choice([s for s in SYMBOLS if s != drawn.symbol]),
                    "side": "NS" if row["side"] == "NB" else "NB",
                    "quantity": row["quantity"] + 100 * rng.randint(1, 9),
                    "price": row["price"] + 100 * rng.randint(1, 9),
                }
                changed = rng.sample(list(changes), rng.choice([0, 0, 1, 2]))
                row.update({name: changes[name] for name in changed})
                if rng.random() < 0.2:
                    await service.aclose()
                    service = accounts.process()
                good = row["orderStatus"] in OPEN and not changed
                ended = await outcome(service.cancel(accounts.sandbox, drawn.client_order_id))
                sent += good
                ends.add(ended)
                assert ended == ("ok" if good else "ORDER_UNKNOWN"), (case, row)
                assert len(venue.writes("DELETE")) == sent, (case, row)
            await service.aclose()

    run(work())
    assert ends == {"ok", "ORDER_UNKNOWN"}


# --------------------------------------------- LSO-R9: no order and no cancel without a valid token

LIFE = timedelta(hours=8)


async def _at_age(accounts: Accounts, age: timedelta, call: str, new_process: bool) -> str | None:
    """An order or a cancel with a token of that age: ``None`` when it went out, else the step."""
    venue, service = accounts.venue, accounts.process()
    await accounts.sign_in(service)
    await submit(service, order("open"))
    venue.requests.clear()
    venue.mock.clock.advance(age)
    if new_process:
        await service.aclose()
        service = accounts.process()
    try:
        await (
            submit(service, order("new"))
            if call == "submit"
            else service.cancel(accounts.sandbox, "open")
        )
    except AuthRequired as refused:
        assert venue.requests == []
        assert set(service.send_journal(accounts.sandbox).read()) == {"open"}
        return str(refused.details["step"]["id"])
    finally:
        await service.aclose()
    assert len(venue.writes("POST" if call == "submit" else "DELETE")) == 1
    return None


@pytest.mark.parametrize("call", ["submit", "cancel"])
@pytest.mark.parametrize(
    ("age", "step"),
    [
        (LIFE - timedelta(minutes=1), None),
        (LIFE - timedelta(seconds=1), None),
        (LIFE, "otp"),
        (LIFE + timedelta(minutes=1), "otp"),
    ],
    ids=str,
)
def test_r9_a_token_of_almost_8_hours_and_of_8_hours(
    tmp_path: Path, age: timedelta, step: str | None, call: str
) -> None:
    assert asyncio.run(_at_age(Accounts(tmp_path), age, call, False)) == step


def test_r9_drawn_ages(tmp_path: Path) -> None:
    """A new process has no key in memory, so it starts with the key that vth stored, then the code."""
    rng = random.Random(SEED)

    async def work() -> None:
        for case in range(CASES):
            age = timedelta(seconds=rng.choice([rng.randint(0, 57600), 28800 + rng.randint(-5, 5)]))
            call, new_process = rng.choice(["submit", "cancel"]), rng.random() < 0.3
            step = await _at_age(Accounts(tmp_path / f"home{case}"), age, call, new_process)
            wanted = "credentials" if new_process else "otp"
            assert step == (None if age < LIFE else wanted), (case, age, call, new_process)

    run(work())


@pytest.mark.parametrize("call", ["submit", "cancel"])
def test_r9_an_account_that_never_gave_a_code_sends_nothing(tmp_path: Path, call: str) -> None:
    """Also one that version 2.0.0 signed in with the key: it stays, and is asked for the code."""

    async def make(service: ConnectorService) -> str:
        if call == "submit":
            return await outcome(submit(service, ORDER))
        return await outcome(service.cancel(accounts.sandbox, ORDER.client_order_id))

    async def work() -> None:
        accounts.signed_in_with_part_one()
        async with accounts.process() as service:
            assert await make(service) == "CONNECTOR_AUTH_REQUIRED"
            assert accounts.venue.requests == []
            assert service.send_journal(accounts.sandbox).read() == {}
            step = (await service.auth(accounts.sandbox, {}))["step"]  # the key that vth stored
            assert step["id"] == "otp"
            assert await make(service) == "CONNECTOR_AUTH_REQUIRED"
            assert [r.url.path for r in accounts.venue.requests] == ["/accounts"]
            assert (await service.auth(accounts.sandbox, dict(CODE)))["authenticated"]
            await submit(service, ORDER)
        assert len(accounts.venue.writes("POST")) == 1

    accounts = Accounts(tmp_path)
    run(work())
    assert accounts.venue.mock.emails_sent == 0  # vth never asks DNSE to send a code by itself


# ------------------------------------------------------------------ LSO-R10: each fill once


class Partly:
    """Fills an order at DNSE in parts. ``listed`` says whether DNSE lists the executions."""

    def __init__(self, accounts: Accounts, listed: bool) -> None:
        self.mock = accounts.venue.mock
        if listed:
            accounts.venue.answer = self._executions

    def _executions(self, request: httpx.Request) -> httpx.Response | None:
        _, found, number = request.url.path.partition("/executions/")
        return self.mock._executions_reply(number) if found else None

    def fill(self, number: str, size: int) -> None:
        row, mock = self.mock._orders[number], self.mock
        mock._sequence += 1
        total, at = row["fillQuantity"] + size, mock._stamp(mock._sequence)
        row.update(
            orderStatus="Filled" if total == row["quantity"] else "PartiallyFilled",
            fillQuantity=total, leaveQuantity=row["quantity"] - total,
            averagePrice=row["price"], modifiedDate=at,
        )  # fmt: skip
        report = dict(testing.fixture("execution")["response"]["body"]["reports"][0])
        report.update(
            lastQuantity=size, fillQuantity=total, lastPrice=row["price"],
            averagePrice=row["price"], createdDate=at, modifiedDate=at,
        )  # fmt: skip
        mock._executions.setdefault(number, []).append(report)

    def cancel_the_rest(self, number: str) -> None:
        row = self.mock._orders[number]
        row.update(orderStatus="Canceled", leaveQuantity=0, modifiedDate=self.mock._stamp())


def _fills(service: ConnectorService) -> list[dict[str, Any]]:
    fills, unreadable = service.fill_journal(Accounts.sandbox).read()
    assert unreadable == 0
    return fills


def _journal(service: ConnectorService) -> dict[str, int]:
    """The shares that vth booked for each order."""
    booked: dict[str, int] = {}
    for fill in _fills(service):
        name = fill["client_order_id"]
        booked[name] = booked.get(name, 0) + int(Decimal(fill["qty"]))
    return booked


LISTED = pytest.mark.parametrize("listed", [False, True], ids=["no-executions", "executions"])


@LISTED
def test_r10_drawn_parts_add_up_to_what_dnse_filled(tmp_path: Path, listed: bool) -> None:
    """The fills are read at drawn moments, by the process that sent the order and by later ones."""
    rng = random.Random(SEED)

    async def work() -> None:
        for accounts, cases in homes(tmp_path, 5):
            dnse, filled = Partly(accounts, listed), {}
            service = accounts.process()
            await accounts.sign_in(service)
            for case in cases:
                parts = [100 * rng.randint(1, 9) for _ in range(rng.randint(1, 4))]
                drawn = draw(rng, f"case{case}", qty=Decimal(sum(parts)))
                number = (await submit(service, drawn))["venue_order_id"]
                last = len(parts) - (rng.random() < 0.3)  # the rest is cancelled
                for part in parts[:last]:
                    dnse.fill(number, part)
                    if rng.random() < 0.3:
                        await service.fills(accounts.sandbox, None)
                    if rng.random() < 0.1:
                        await service.aclose()
                        service = accounts.process()
                if last < len(parts):
                    dnse.cancel_the_rest(number)
                if last:
                    filled[drawn.client_order_id] = sum(parts[:last])
                await service.fills(accounts.sandbox, None)
                assert _journal(service) == filled, case
            await service.aclose()

    run(work())


@LISTED
def test_r10_drawn_parts_add_up_with_the_stream(tmp_path: Path, listed: bool) -> None:
    """Each part comes with an order message that has the total so far, some of them twice. Nothing but
    the stream makes the core read the fills."""
    rng = random.Random(SEED)

    async def short(seconds: float) -> None:
        await asyncio.sleep(0.001 if seconds <= 1.0 else 3600)

    async def one_home(accounts: Accounts, cases: range) -> None:
        dnse, filled, line = Partly(accounts, listed), {}, Line(GUIDE_WELCOME, GUIDE_SIGNED_IN)
        updates: list[stream.WatchUpdate] = []

        async def here(_url: str) -> Line:
            return line

        async with accounts.process() as service:
            await accounts.sign_in(service)
            ref = AccountRef.parse(accounts.sandbox)
            watching = asyncio.create_task(
                stream.watch(service, ref, updates.append, (), open_socket=here, sleep=short)
            )
            for case in cases:
                parts = [100 * rng.randint(1, 9) for _ in range(rng.randint(1, 4))]
                drawn = draw(rng, f"case{case}", qty=Decimal(sum(parts)))
                number = (await submit(service, drawn))["venue_order_id"]
                for part in parts:
                    dnse.fill(number, part)
                    for _ in range(rng.choice([1, 1, 2])):
                        line.say(order_message(accounts.venue.mock.order(number)["fillQuantity"]))
                    if rng.random() < 0.3:
                        await asyncio.sleep(0.002)
                filled[drawn.client_order_id] = sum(parts)

            def shown() -> list[str]:
                return [fill["fill_id"] for update in updates for fill in update.fills or []]

            async with asyncio.timeout(30):
                while _journal(service) != filled or len(shown()) < len(_fills(service)):
                    assert not watching.done()
                    await asyncio.sleep(0.005)
            reads = len(updates)
            line.say(order_message(300))  # one more message is one more read and no more shares
            async with asyncio.timeout(30):
                while len(updates) == reads:
                    await asyncio.sleep(0.005)
            await stream.close_all(service)
            await watching
            assert _journal(service) == filled
            assert sorted(shown()) == sorted(fill["fill_id"] for fill in _fills(service))

    async def work() -> None:
        for accounts, cases in homes(tmp_path, 5):
            await one_home(accounts, cases)

    run(work())


# --------------------------------------------------------------- LSO-R11: four writes and no other

ACCOUNT = "/accounts/0000000001"
NEVER = [
    ("PUT", f"{ACCOUNT}/orders/1001"),
    ("PATCH", f"{ACCOUNT}/orders/1001"),
    ("POST", f"{ACCOUNT}/orders/1001"),
    ("DELETE", f"{ACCOUNT}/orders"),
    ("POST", f"{ACCOUNT}/positions/1001/close"),
    ("POST", f"{ACCOUNT}/positions/1001/reverse"),
    ("POST", f"{ACCOUNT}/positions/1001/pnl-configs"),
    ("POST", f"{ACCOUNT}/pnl-configs"),
    ("PUT", f"{ACCOUNT}/pnl-configs"),
    ("DELETE", f"{ACCOUNT}/pnl-configs"),
    ("POST", f"{ACCOUNT}/conditional-orders"),
    ("POST", f"{ACCOUNT}/loan-packages"),
    ("POST", "/registration/trading-token/refresh"),
]


def test_r11_the_four_writes() -> None:
    async def work() -> None:
        connector = venue.connector()
        await connector.connect()
        for inputs in (FIELDS, {"otp_type": "email_otp"}, CODE):
            await connector.auth(dict(inputs))
        await connector.submit(ORDER)
        await connector.cancel(ORDER.client_order_id)

    venue = Venue(Side.SANDBOX)
    run(work())
    writes = [(r.method, r.url.host, r.url.path) for r in venue.requests if r.method != "GET"]
    assert writes == [
        ("POST", HOST, "/registration/send-email-otp"),
        ("POST", HOST, "/registration/trading-token"),
        ("POST", HOST, f"{ACCOUNT}/orders"),
        ("DELETE", HOST, f"{ACCOUNT}/orders/1001"),
    ]


@pytest.mark.parametrize("trading", [False, True], ids=["no-token", "token"])
@pytest.mark.parametrize(("method", "path"), NEVER)
def test_r11_another_write_is_refused(method: str, path: str, trading: bool) -> None:
    async def work() -> None:
        connector = await venue.signed_in()
        venue.requests.clear()
        with pytest.raises(AccountHalted) as refused:
            await connector._call(method, path, body={}, trading=trading)
        assert refused.value.details["reason"] == ORDERS_REFUSED

    venue = Venue(Side.SANDBOX)
    run(work())
    assert venue.requests == []


# ---------------------------------------------------------- DNO-R1: both reads describe the same order

GONE = object()
#: What the user is told; the field that does not fit stands between the brackets.
NOT_THE_SAME = re.compile(
    r"DNSE's two answers about one order of account '[^']+' do not describe the same order "
    r"\(the (?P<what>[a-z ]+) differs\)\. Nothing was stored\. Read the fills again\."
)


class SecondRead:
    """DNSE's second answer about an order, its executions or its detail, with ``changes`` in it."""

    def __init__(self, venue: Venue, listed: bool) -> None:
        self.mock, self.listed = venue.mock, listed
        self.changes: dict[str, Any] = {}
        venue.answer = self._answer

    def _answer(self, request: httpx.Request) -> httpx.Response | None:
        found = re.fullmatch(r"/accounts/[^/]+/(executions|orders)/([^/]+)", request.url.path)
        if found is None or request.method != "GET":
            return None
        kind, number = found.groups()
        if kind == "executions" and not self.listed:
            return None  # the stand-in answers as DNSE's sandbox does: 404
        listed = kind == "executions"
        said = (self.mock._executions_reply if listed else self.mock._order_detail_reply)(number)
        fields = {**said.json(), **self.changes}
        fields = {name: value for name, value in fields.items() if value is not GONE}
        return httpx.Response(200, json=fields, headers=said.headers)


def _another_order(rng: random.Random, row: dict[str, Any]) -> dict[str, Any]:
    """One to five of the number, symbol, side, quantity and price of ``row``, each another one."""
    others = {
        "id": row["id"] + rng.randint(1, 9),
        "symbol": rng.choice([s for s in SYMBOLS if s != row["symbol"]]),
        "side": "NS" if row["side"] == "NB" else "NB",
        "quantity": row["quantity"] + 100 * rng.randint(1, 9),
        "price": row["price"] + 100 * rng.randint(1, 9),
    }
    return {name: others[name] for name in rng.sample(list(others), rng.randint(1, 5))}


def _written_otherwise(rng: random.Random, row: dict[str, Any]) -> dict[str, Any]:
    """The same order with its number and its amounts written in another way."""

    def written(value: int) -> Any:
        return rng.choice([value, float(value), str(value), f"{value}.00"])

    number = rng.choice([row["id"], str(row["id"])])
    return {"id": number, "quantity": written(row["quantity"]), "price": written(row["price"])}


async def _read(connector: Any, cursor: str | None = None) -> tuple[str, Any]:
    """The next read of the fills: ``ok`` and the page, or how it ended and the error."""
    try:
        return "ok", await connector.fills_since(cursor)
    except Exception as error:  # an error without a code is a wrong end too
        return getattr(error, "code", type(error).__name__), error


async def _fits(connector: Any, cursor: str | None = None) -> Any:
    """The next read of the fills gives a page."""
    ended, page = await _read(connector, cursor)
    assert ended == "ok", page
    return page


async def _differs(connector: Any, cursor: str | None = None) -> str:
    """The next read of the fills gives no page; what differs."""
    ended, error = await _read(connector, cursor)
    assert ended == "VENUE_UNAVAILABLE", error
    said = NOT_THE_SAME.fullmatch(str(error))
    assert said is not None, str(error)
    return said["what"]


@LISTED
def test_reads_describe_same_order(listed: bool) -> None:
    """The example of the rule, then drawn orders. A second answer about another order: no page. One
    about the same order, from the same cursor: its fill, once."""
    rng = random.Random(SEED)

    async def one(connector: Any, case: int, sent: OrderRequest, wrong: dict[str, Any]) -> None:
        number = (await connector.submit(sent)).venue_order_id
        venue.mock.fill(number)
        row, second.changes = venue.mock.order(number), wrong
        assert await _differs(connector) in ("number", "symbol", "side", "quantity", "price"), case
        second.changes = _written_otherwise(rng, row)
        page = await _fits(connector)
        assert [(f.client_order_id, f.symbol, f.side, f.qty) for f in page.fills] == [
            (sent.client_order_id, sent.symbol, sent.side, sent.qty)
        ], (case, second.changes)
        assert (await _fits(connector, page.cursor)).fills == (), case
        venue.mock._orders.clear()
        venue.mock._executions.clear()

    async def work() -> None:
        connector = await venue.signed_in()
        example = {"symbol": "HPG", "side": "NS", "quantity": 300, "price": 26000}
        await one(connector, -1, ORDER, example)
        for case in range(CASES):
            drawn = draw(rng, f"case{case}")
            row = {"id": venue.mock._next_order, "symbol": drawn.symbol, "side": "NB",
                   "quantity": int(drawn.qty), "price": int(_price(drawn))}  # fmt: skip
            row["side"] = "NB" if drawn.side is Way.BUY else "NS"
            await one(connector, case, drawn, _another_order(rng, row))

    venue = Venue(Side.SANDBOX)
    second = SecondRead(venue, listed)
    run(work())


READS = pytest.mark.parametrize(
    ("side", "listed"),
    [(Side.SANDBOX, True), (Side.SANDBOX, False), (Side.LIVE, True)],
    ids=["sandbox-executions", "sandbox-detail", "live"],
)


@READS
@pytest.mark.parametrize(
    ("field", "name", "values"),
    [
        ("id", "number", (1002, "1002", "", None, GONE)),
        ("symbol", "symbol", ("HPG", "acb", "", None, GONE)),
        ("side", "side", ("NS", "BUY", None, GONE)),
        ("quantity", "quantity", (300, 99.99, 0, "x", "NaN", True, None, GONE)),
        ("price", "price", (26000, 22999.99, 23, 0, "x", "NaN", True, None, GONE)),
    ],
    ids=["number", "symbol", "side", "quantity", "price"],
)
def test_dno_r1_one_field_alone_stops_the_read(
    side: Side, listed: bool, field: str, name: str, values: tuple[Any, ...]
) -> None:
    async def work() -> None:
        connector = await venue.signed_in()
        venue.order()  # BUY 100 ACB at 23,000
        for value in values:
            second.changes = {field: value}
            assert await _differs(connector) == name, value
        second.changes = {}
        assert len((await _fits(connector)).fills) == 1

    venue = Venue(side)
    second = SecondRead(venue, listed)
    run(work())


@READS
def test_dno_r1_a_price_that_neither_read_has_is_equal(side: Side, listed: bool) -> None:
    async def work() -> None:
        connector = await venue.signed_in()
        venue.mock._orders[venue.order()].update(orderType="MTL", price=None)
        for price in (None, GONE):
            second.changes = {"price": price}
            assert len((await _fits(connector)).fills) == 1
        for price in (23000, 0):
            second.changes = {"price": price}
            assert await _differs(connector) == "price"

    venue = Venue(side)
    second = SecondRead(venue, listed)
    run(work())


@LISTED
def test_dno_r1_a_read_that_does_not_fit_stores_nothing(tmp_path: Path, listed: bool) -> None:
    """Through the service: an error, and the fill journal stays. The next read, from the same cursor,
    fits and its fill is stored once."""

    async def filled(service: ConnectorService, name: str) -> None:
        accounts.venue.mock.clock.advance(timedelta(minutes=1))
        accounts.venue.mock.fill((await submit(service, order(name)))["venue_order_id"])

    async def work() -> None:
        async with accounts.process() as service:
            await accounts.sign_in(service)
            await filled(service, "c-1")
            cursor = (await service.fills(accounts.sandbox, None))["cursor"]
            await filled(service, "c-2")
            for second.changes in (
                {"symbol": "HPG", "side": "NS", "quantity": 300, "price": 26000},
                {"createdDate": _created(accounts.venue, "1002", 2)},  # as it is shipped
            ):
                for start in (cursor, None):
                    ended = await outcome(service.fills(accounts.sandbox, start))
                    assert ended == "VENUE_UNAVAILABLE", second.changes
                    assert _journal(service) == {"c-1": 100}
            second.changes = {}
            page = await service.fills(accounts.sandbox, cursor)
            assert [fill["client_order_id"] for fill in page["fills"]] == ["c-2"]
        async with accounts.process() as service:
            for start in (cursor, None):
                await service.fills(accounts.sandbox, start)
            assert _journal(service) == {"c-1": 100, "c-2": 100}
            assert len(_fills(service)) == 2

    accounts = Accounts(tmp_path)
    second = SecondRead(accounts.venue, listed)
    run(work())


# ------------------------------------- DNO-R2: the creation time decides only where it was checked


def _created(venue: Venue, number: str, seconds: float) -> str:
    """The creation time of an order of the book, moved by ``seconds``."""
    at = datetime.fromisoformat(venue.mock.order(number)["createdDate"])
    moved = at + timedelta(seconds=seconds)
    return moved.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _lines(caplog: pytest.LogCaptureFixture) -> list[dict[str, str]]:
    """The lines about a creation time, each as its fields."""
    found = [r for r in caplog.records if "created_date" in r.getMessage()]
    assert all(record.levelno == logging.WARNING for record in found)
    return [dict(part.split("=") for part in r.getMessage().split(" ")) for r in found]


def _line(side: Side, listed: bool, apart: str) -> dict[str, str]:
    return {
        "event": "dnse_created_date_differs",
        "connector": Venue(side).cls.id,
        "environment": "live" if side is Side.LIVE else "sandbox",
        "read": "executions" if listed else "detail",
        "apart": apart,
        "orders": "1",
    }


@READS
@pytest.mark.parametrize("checked", [False, True], ids=["before-the-gate", "after-the-gate"])
def test_created_date_decides_only_where_checked(
    side: Side,
    listed: bool,
    checked: bool,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The content fits in every row. As it is shipped, the time decides on the sandbox alone."""
    assert base._TIME_DECIDES == {Environment.SANDBOX}
    monkeypatch.setattr(
        base, "_TIME_DECIDES", frozenset({Environment.SANDBOX} if checked else set())
    )

    async def work() -> None:
        connector = await venue.signed_in()
        number = venue.order()
        for seconds, apart in (
            (0, None),
            (0.4, None),
            (-0.4, None),
            (1, None),
            (-1, None),
            (1.000001, "under_1m"),
            (2, "under_1m"),
            (-2, "under_1m"),
            (60, "under_1h"),
            (7200, "same_day"),
            (-7200, "same_day"),
            (14 * 3600, "other_day"),
        ):
            caplog.clear()
            second.changes = {"createdDate": _created(venue, number, seconds)}
            if apart and checked and side is Side.SANDBOX:
                assert await _differs(connector) == "creation time", seconds
                assert _lines(caplog) == [], seconds
            else:
                assert len((await _fits(connector)).fills) == 1, seconds
                wanted = [_line(side, listed, apart)] if apart else []
                assert _lines(caplog) == wanted, seconds
        caplog.clear()
        for missing in (GONE, None, "", "today", 5):
            second.changes = {"createdDate": missing}
            assert len((await _fits(connector)).fills) == 1, missing
        assert _lines(caplog) == []

    venue = Venue(side)
    second = SecondRead(venue, listed)
    run(work())


def test_live_time_never_stops_a_read(caplog: pytest.LogCaptureFixture) -> None:
    """With the constant as it is shipped: drawn differences up to 400 days, and no time at all."""
    assert Environment.LIVE not in base._TIME_DECIDES
    rng = random.Random(SEED)

    async def work() -> None:
        connector = await venue.signed_in()
        number = venue.order()
        drawn = [rng.choice([-1, 1]) * 10 ** rng.uniform(-1, 7.5) for _ in range(CASES)]
        for value in (
            *(_created(venue, number, s) for s in drawn),
            None,
            GONE,
            "",
            "0001-01-01T00:00:00+14:00",
        ):
            second.changes = {"createdDate": value}
            assert len((await _fits(connector)).fills) == 1, value
        assert len(_lines(caplog)) == sum(abs(seconds) > 1 for seconds in drawn)

    venue = Venue(Side.LIVE)
    second = SecondRead(venue, True)
    run(work())


# --------------------------- DNO-R3: an order without an answer is looked for 5 minutes from its send


def test_find_order_has_an_upper_time_limit() -> None:
    """Drawn creation times and clocks of DNSE. ``ahead`` is how far its clock is ahead of ours."""
    rng = random.Random(SEED)
    venue, ahead = Venue(Side.SANDBOX), timedelta(0)
    sent_at = venue.mock.clock()  # 10:00:00 at DNSE

    def answer(request: httpx.Request) -> httpx.Response:
        said = venue.mock.handler(request)
        said.headers["date"] = format_datetime(sent_at + ahead, usegmt=True)
        return said

    async def found(connector: Any, seconds: float, number: str) -> bool:
        at = sent_at + timedelta(seconds=seconds)
        venue.mock._orders[number]["createdDate"] = at.isoformat().replace("+00:00", "Z")
        lost = order("lost", limit_price=Decimal(23000))
        state = await connector.find_order(lost, sent_at)
        assert state is None or (state.client_order_id, state.venue_order_id) == ("lost", number)
        return state is not None

    async def work() -> None:
        nonlocal ahead
        connector = await venue.signed_in()
        venue.answer = answer
        number = venue.order(filled=False)
        for minutes, seconds, wanted in (
            (0, 299, True),
            (0, 300, True),
            (0, 301, False),
            (0, 3 * 3600, False),
            (4, 480, True),
            (4, 540, True),
            (4, 541, False),
            (-4, 300, True),
            (-4, 301, False),
        ):
            ahead = timedelta(minutes=minutes)
            assert await found(connector, seconds, number) is wanted, (minutes, seconds)
        for case in range(CASES):
            away = rng.randint(-300, 300)
            ahead = timedelta(seconds=away)
            first, last = min(0, away), 300 + max(0, away)
            seconds = rng.choice([rng.randint(-400, 800), first, first - 1, last, last + 1])
            assert await found(connector, seconds, number) is (first <= seconds <= last), (
                case,
                away,
                seconds,
            )

    run(work())


def test_dno_r3_through_the_service_an_order_is_looked_for_5_minutes(tmp_path: Path) -> None:
    async def work() -> None:
        async with accounts.process() as service:
            await accounts.sign_in(service)
            venue.answer = lost
            assert await outcome(submit(service, ORDER)) == "VENUE_UNAVAILABLE"
            venue.answer = lambda _request: None
            (row,) = venue.mock._orders.values()
            sent = str(row["id"])
            at_4_59, at_3_hours = (_created(venue, sent, s) for s in (299, 3 * 3600))
            row["createdDate"] = at_4_59
            state = await service.find_order(accounts.sandbox, ORDER.client_order_id)
            assert state is not None and state["venue_order_id"] == sent
            row["createdDate"] = at_3_hours
            assert await service.find_order(accounts.sandbox, ORDER.client_order_id) is None

    def lost(request: httpx.Request) -> httpx.Response:
        said = venue.mock.handler(request)
        if request.method == "POST" and request.url.path.endswith("/orders"):
            raise httpx.ReadTimeout("no answer", request=request)
        return said

    accounts = Accounts(tmp_path)
    venue = accounts.venue
    run(work())
