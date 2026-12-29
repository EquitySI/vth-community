"""Test step ``B18-CREATED``: do the two reads of one order at DNSE's sandbox agree?

It reads the account's newest filled order twice, in the order book and by its number, and prints three
words and no value:

    content=<same|differs> created_date=<same|differs|missing> created_recently=<yes|no>

A person who tests runs it, right after one order was filled, with ``-m "network and live"``
(``docs/SANDBOX_PROOF.md``). It sends three ``GET`` requests to the sandbox and nothing else, and asks for
no one-time code. Every other test here runs on recorded answers and opens no connection.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
from collections.abc import Callable, Iterator, Mapping
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
import pytest
import test_sandbox_proof
from _kit import proof_case
from _kit.desk import DESKS, stand_in
from _kit.proof import (
    NO_KEYS,
    FenceError,
    ProofFailed,
    describe,
    opted_in,
    quiet_logs,
    require,
    sandbox_keys,
)
from _kit.rules import GONE, SecondRead
from vector_trading.connectors import demo_guard
from vector_trading.connectors.models import ConnectorConfig, Environment
from vector_trading.connectors.service import utc_now
from vth.community_equitysi.dnse_sandbox import DnseSandbox
from vth.community_equitysi.dnse_sandbox._dnse import base, testing, wire

HOST = "sb-openapi.dnse.com.vn"
VENUE = test_sandbox_proof.TestSandboxProof.venue
#: The three reads: the account's number, the order book and one order by its number.
READS = (r"/accounts", BOOK := r"/accounts/[^/]+/orders", r"/accounts/[^/]+/orders/[^/]+")
RECENT = timedelta(minutes=5)
#: DNSE's ``Date`` header has whole seconds, so an order of the same second may look later than it.
WHOLE_SECOND = timedelta(seconds=1)


class OnlyTheReads(httpx.AsyncBaseTransport):
    """Lets the three reads through and refuses every other request before it leaves. The order book may
    have several pages; the other two reads are sent once."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self.inner = inner
        self.sent: list[str] = []
        self.date: str | None = None

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if (url.scheme, url.host, url.port) != ("https", HOST, None):
            raise FenceError("a host that is not the sandbox")
        read = next((rule for rule in READS if re.fullmatch(rule, url.path)), None)
        if request.method != "GET" or request.content or read is None:
            raise FenceError("a request that is not one of the three reads")
        if read in self.sent and read != BOOK:
            raise FenceError("a second read of the same")
        self.sent.append(read)
        response = await self.inner.handle_async_request(request)
        self.date = response.headers.get("date")
        return response

    async def aclose(self) -> None:
        await self.inner.aclose()


def three_words(row: dict[str, Any], detail: dict[str, Any], date: str | None) -> str:
    """The result, from the two answers and the ``Date`` header of the second one."""
    try:
        wire.require_same_order(row, detail)
        content = "same"
    except ValueError:
        content = "differs"
    times = wire.created_times(row, detail)
    if times is None:
        return f"content={content} created_date=missing created_recently=no"
    created = "same" if abs(times[0] - times[1]) <= base._SAME_TIME else "differs"
    try:
        age = parsedate_to_datetime(date or "") - times[1]
    except (TypeError, ValueError):
        recently = "no"
    else:
        recently = "yes" if -WHOLE_SECOND < age <= RECENT else "no"
    return f"content={content} created_date={created} created_recently={recently}"


def _newest_filled(rows: list[dict[str, Any]]) -> dict[str, Any]:
    filled = [row for row in rows if wire.dec(row.get("fillQuantity", 0), "fillQuantity") > 0]
    require(filled, "the order book has no filled order of today")
    return max(filled, key=lambda row: str(row.get("createdDate") or ""))


async def ask(
    keys: Mapping[str, str],
    inner: httpx.AsyncBaseTransport,
    clock: Callable[[], datetime] = utc_now,
) -> tuple[str, list[str]]:
    """The three words, and the reads that were sent for them."""
    fence = OnlyTheReads(inner)
    # The core's own client: this host only, no write and no redirect.
    rule = demo_guard.ClientRule((HOST,), writes=False)
    async with demo_guard.account_client(DnseSandbox.id, rule, f"https://{HOST}", fence) as http:
        connector = DnseSandbox(
            ConnectorConfig(
                connector_id=DnseSandbox.id,
                account="step",
                environment=Environment.SANDBOX,
                fields=dict(keys),
            ),
            http=http,
            clock=clock,
        )
        await connector.connect()
        account_no = await connector._account_no_or_fetch()
        row = _newest_filled(await connector._order_book())
        detail = await connector._order(account_no, str(row.get("id")))
        return three_words(row, detail, fence.date), fence.sent


def run(
    environ: Mapping[str, str],
    inner: httpx.AsyncBaseTransport,
    clock: Callable[[], datetime] = utc_now,
) -> tuple[str, list[str]]:
    keys = sandbox_keys(VENUE, environ)
    require(keys is not None, NO_KEYS)
    with quiet_logs():  # a request's address holds the account's and the order's number
        return asyncio.run(ask(keys or {}, inner, clock))


@pytest.fixture(autouse=True)
def no_socket() -> Iterator[proof_case.Guard]:
    """No test but the step itself may open a connection (``_kit/proof_case.py``)."""
    guard = proof_case.GUARD
    if not guard.installed:
        sys.addaudithook(guard.hook)
        guard.installed = True
    guard.attempts.clear()
    guard.active = True
    try:
        yield guard
    finally:
        guard.active = False
    assert guard.attempts == []


@pytest.mark.network
@pytest.mark.live
def test_the_step(request: pytest.FixtureRequest, no_socket: proof_case.Guard) -> None:
    if not opted_in(request.config.option.markexpr, os.environ):
        pytest.skip('run by hand with -m "network and live", never in CI')
    if sandbox_keys(VENUE, os.environ) is None:
        pytest.skip(NO_KEYS)
    no_socket.active = False
    try:
        words, _ = run(os.environ, httpx.AsyncHTTPTransport())
    except Exception as error:
        pytest.fail(f"B18-CREATED: {describe(error)}", pytrace=False)
    print(words)


# ---------------------------------------------------------------------- on recorded answers

PREFIX = "VT_CONNECTORS_DNSE_SANDBOX_"
KEYS = {f"{PREFIX}API_KEY": testing.API_KEY, f"{PREFIX}API_SECRET": testing.API_SECRET}


class Recorded:
    """DNSE's sandbox with one order of today, BUY 100 ACB at 25,000, which was just filled."""

    def __init__(self) -> None:
        self.mock = stand_in(DESKS["dnse"], testing, Environment.SANDBOX)
        self.mock.as_seen = True  # the list and the detail in the shape that the sandbox sent
        self.second = SecondRead(self.mock, listed=False)
        self.tape: list[tuple[str, str]] = []
        self.number = self.order()

    def order(self, *, filled: bool = True) -> str:
        body = {"symbol": "ACB", "side": "NB", "orderType": "LO", "price": 25000,
                "quantity": 100, "loanPackageId": 1}  # fmt: skip
        number = str(self.mock._create_order(body).json()["id"])
        if filled:
            self.mock.fill(number)
        return number

    def says(self, **changes: Any) -> None:
        """What the order's detail says instead."""
        self.second.changes = {self.number: changes}

    def answer(self, request: httpx.Request) -> httpx.Response:
        self.tape.append((request.method, request.url.path))
        return self.second.in_front(request)

    def words(self) -> str:
        self.tape.clear()
        return run(KEYS, httpx.MockTransport(self.answer), self.mock.clock)[0]


def _later(seconds: float) -> str:
    """A creation time so long after that of the order, which is the stand-in's start."""
    at = testing.MockClock()() + timedelta(seconds=seconds)
    return at.isoformat(timespec="microseconds").replace("+00:00", "Z")


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        ({}, "same same yes"),
        ({"price": 25000.0, "quantity": "100"}, "same same yes"),
        ({"symbol": "HPG"}, "differs same yes"),
        ({"side": "NS"}, "differs same yes"),
        ({"quantity": 300}, "differs same yes"),
        ({"price": 26000}, "differs same yes"),
        ({"price": GONE}, "differs same yes"),
        ({"id": 7}, "differs same yes"),
        ({"createdDate": _later(-1)}, "same same yes"),
        ({"createdDate": _later(-1.1)}, "same differs yes"),
        ({"createdDate": _later(-301)}, "same differs no"),
        ({"createdDate": _later(7 * 3600)}, "same differs no"),
        ({"createdDate": GONE}, "same missing no"),
        ({"createdDate": "today"}, "same missing no"),
        ({"price": 26000, "createdDate": None}, "differs missing no"),
    ],
    ids=str,
)
def test_the_three_words(changes: dict[str, Any], words: str) -> None:
    case = Recorded()
    case.says(**changes)
    names = ("content", "created_date", "created_recently")
    said = " ".join(f"{k}={v}" for k, v in zip(names, words.split(), strict=True))
    assert case.words() == said  # the words and nothing else: no value of an answer


@pytest.mark.parametrize(
    ("seconds", "recently"), [(0, "yes"), (300, "yes"), (301, "no"), (86400, "no")]
)
def test_created_recently_is_measured_on_the_clock_of_dnse(seconds: int, recently: str) -> None:
    case = Recorded()
    case.mock.clock.advance(timedelta(seconds=seconds))
    assert case.words() == f"content=same created_date=same created_recently={recently}"


def test_without_a_date_header_it_is_not_recent() -> None:
    row = Recorded().mock.order("1001")
    for date in (None, "", "yesterday"):
        assert three_words(row, row, date).endswith("created_recently=no")


def test_the_newest_filled_order_is_read_with_three_requests() -> None:
    case = Recorded()
    case.mock.clock.advance(timedelta(minutes=1))
    newest = case.order()
    case.mock.clock.advance(timedelta(minutes=1))
    case.order(filled=False)
    assert case.words() == "content=same created_date=same created_recently=yes"
    account = f"/accounts/{testing.ACCOUNT_NO}"
    assert case.tape == [
        ("GET", "/accounts"),
        ("GET", f"{account}/orders"),
        ("GET", f"{account}/orders/{newest}"),
    ]


def test_every_other_request_is_refused_before_it_leaves() -> None:
    orders, sent = f"https://{HOST}/accounts/1/orders", []

    def reached(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200)

    async def ends(request: httpx.Request, *before: str) -> str:
        fence = OnlyTheReads(httpx.MockTransport(reached))
        fence.sent += before
        try:
            await fence.handle_async_request(request)
        except FenceError:
            return "refused"
        return "sent"

    (live,) = DnseSandbox.hosts[Environment.LIVE]
    wrong = [
        *(httpx.Request(method, orders) for method in ("POST", "PUT", "PATCH", "HEAD")),
        httpx.Request("DELETE", f"{orders}/1"),
        httpx.Request("GET", orders, content=b"{}"),
        *(
            httpx.Request("GET", f"https://{HOST}{path}")
            for path in ("/", "/accounts/1/balances", "/accounts/1/executions/1", "/accounts/1/ppse",
                         "/accounts/1/orders/1/2", "/market/instruments", "/registration/trading-token")
        ),
        *(
            httpx.Request("GET", f"https://{host}/accounts")
            for host in (live, "x" + HOST, HOST + ".invalid", HOST + ":8443")
        ),
        httpx.Request("GET", f"http://{HOST}/accounts"),
    ]  # fmt: skip

    async def work() -> None:
        for request in wrong:
            assert await ends(request) == "refused", request
        for path, rule in (("/accounts", READS[0]), ("/accounts/1/orders/1", READS[2])):
            again = httpx.Request("GET", f"https://{HOST}{path}")
            assert await ends(again, rule) == "refused", path
            assert sent == []
        assert await ends(httpx.Request("GET", orders), BOOK) == "sent"

    asyncio.run(work())


def test_an_error_names_no_value() -> None:
    """No filled order, no keys, and an error of DNSE whose text repeats the account's number."""
    case = Recorded()
    case.mock._orders.clear()
    with pytest.raises(ProofFailed, match="no filled order of today"):
        case.words()
    with pytest.raises(ProofFailed, match=NO_KEYS):
        run({f"{PREFIX}API_KEY": testing.API_KEY}, httpx.MockTransport(case.answer))
    body = {"status": 500, "code": "OA-009", "message": f"account {testing.ACCOUNT_NO}"}
    broken = httpx.MockTransport(lambda _request: httpx.Response(500, json=body))
    with pytest.raises(Exception) as failed:
        run(KEYS, broken, case.mock.clock)
    assert describe(failed.value) == "VENUE_UNAVAILABLE"
