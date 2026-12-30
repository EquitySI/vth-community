"""The rules of FINAL-5504 on the five live connectors, each with its allowed and refused case.

LIV-R1 the requests are those of 0.1.2, LIV-R2 ``enable`` and the cap, LIV-R3 live hosts and no demo
mark, LIV-R4 one order request for one ``submit``, LIV-R6 only the client that the core passes.
RED-R1 of FINAL-5519: a reduce-only order is refused before any request (SSI names it with a code of
its own, in its own suite). REMB-R1 of FINAL-5523, for DNSE, whose own number is the only link to an
order: a cancel goes out, and a fill has our id, only while that number holds the order that was sent.
DNO-R1 to DNO-R3 of FINAL-5526, for DNSE: both reads describe the same order, a creation time never
stops a live read, and an order without an answer is looked for from its send to 5 minutes after it.
DNO-R4 to DNO-R6 of FINAL-5527, for DNSE: on live the number and the content name an order and allow its
cancel, and a creation time that does not fit the send time is only logged.
DNO-R7 to DNO-R9 of FINAL-5528, for DNSE: the check refuses what ``submit`` refuses, and an order and a
cancel leave only after their own check.
DNO-R10 to DNO-R13 of FINAL-5529, for DNSE: a read of the fills asks for the orders that can have a new
one, its fills are those of a read that asks for all, and the order list is read to its end.
DNO-R14 to DNO-R17 and DNO-R19 of FINAL-5531, for DNSE: a page of fills is complete up to its cursor. DNSE
lists the executions on live, so DNO-R18, about the order detail, has no case here. Nor has DNO-R20 of
FINAL-5536: tick and lot without market data are for the sandbox, and on live a stock that DNSE does not
list is refused.
DNO-R21 of FINAL-5537, for DNSE: only on the sandbox can an order without a price be settled. The cases here are
the refused ones of live, where such an order is asked for at every read.
LIV-R5, the update from 0.1.2, is ``test_functional.py``. A property runs 1,000 drawn cases from a
fixed seed. Made-up keys and recorded answers only: nothing opens a socket.
"""

from __future__ import annotations

import ast
import asyncio
import json
import random
from collections import Counter
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
import ssi_walk
from _kit.desk import Seat, fields_of
from _kit.record import document, record
from _kit.rules import (
    Rules,
    SecondRead,
    a_caller_that_checks_first_stores_no_refused_order,
    a_cancel_follows_its_check,
    a_cancel_leaves_after_its_own_check_only,
    a_cancel_uses_the_send_time,
    a_check_changes_no_request,
    a_later_fill_is_booked_once,
    a_live_time_never_stops_a_read,
    a_page_is_complete_up_to_its_cursor,
    an_answer_that_is_no_order_does_not_fit,
    an_execution_without_a_price_is_asked_for,
    an_open_order_gives_what_the_list_names,
    an_order_is_kept_by_its_examples,
    an_order_is_looked_for_5_minutes,
    an_order_is_named_by_number_day_and_send_time,
    an_order_is_waited_for_at_most_two_minutes,
    an_order_leaves_after_its_own_check_only,
    an_order_without_a_price_is_asked_for_on_live,
    an_unknown_price_can_be_settled,
    as_it_was_saved,
    each_field_alone_stops_the_read,
    every_refusal_comes_at_the_check,
    old_orders_cost_no_requests,
    one_line_for_one_read,
    one_send_time_line_for_one_call,
    only_a_settled_order_is_kept,
    only_the_fills_wait,
    only_the_order_that_was_sent,
    reads_describe_the_same_order,
    reduce_only_is_journaled,
    reduce_only_is_refused,
    submit_uses_only_its_own_check,
    the_check_refuses_what_submit_refuses,
    the_fills_are_those_of_a_full_read,
    the_name_is_worked_out_at_each_read,
    the_order_list_is_read_to_its_end,
    the_time_decides_only_where_it_was_checked,
    through_the_service_a_filled_order_and_a_named_page,
    through_the_service_a_read_that_does_not_fit_stores_nothing,
    through_the_service_an_order_is_looked_for_5_minutes,
    through_the_service_old_orders_are_asked_once,
    through_the_service_only_the_order_that_was_sent,
    through_the_service_the_send_time_names_the_order,
    through_the_service_the_three_orders,
    two_accounts_never_share_an_order,
    two_reads_at_the_same_time,
    without_a_time_the_content_decides,
)
from bench import BENCHES, SAVED, Bench, SsiWithOptions, watched
from vector_trading.connectors import demo_guard
from vector_trading.connectors.demo_guard import ClientRule
from vector_trading.connectors.errors import ConnectorError, UnknownOrderState
from vector_trading.connectors.models import ConnectorConfig, Environment
from vector_trading.connectors.service import ConnectorService

import vector_trading_connectors
from vector_trading_connectors._dnse import base, testing
from vector_trading_connectors._okx.wire import MARKERS as OKX_MARK

CASES = 1000
SEED = 5504


@pytest.fixture(params=sorted(BENCHES))
def venue(request: pytest.FixtureRequest) -> str:
    return str(request.param)


@pytest.fixture
def bench(venue: str) -> Bench:
    return BENCHES[venue]


# ---------------------------------------------------------------------- LIV-R1


def _saved(venue: str) -> dict[str, Any]:
    walks: dict[str, Any] = json.loads((SAVED / f"{venue}.json").read_text())["connectors"]
    return walks[venue]


def test_r1_every_request_equals_that_of_0_1_2(bench: Bench) -> None:
    """The walk step by step, then the digests of the requests of 1,000 drawn orders."""
    if bench.testing is None:
        ours = ssi_walk.record()
    else:
        cls = as_it_was_saved(bench.desk, bench.cls)
        ours = record(bench.desk, cls, bench.testing, Environment.LIVE)
    saved = _saved(bench.venue)
    assert [step["step"] for step in ours["steps"]] == [step["step"] for step in saved["steps"]]
    for mine, theirs in zip(ours["steps"], saved["steps"], strict=True):
        assert mine == theirs, mine["step"]
    assert ours["drawn"]["orders"] == CASES
    assert ours["drawn"] == saved["drawn"]


#: What 0.1.2 sent for BUY 0.005 BTCUSDT at 60000.10 with the stand-in's key and clock.
SENT_BY_0_1_2 = [
    "symbol=BTCUSDT",
    "side=BUY",
    "type=LIMIT",
    "quantity=0.005",
    "newClientOrderId=b-7",
    "newOrderRespType=FULL",
    "price=60000.1",
    "timeInForce=GTC",
    "recvWindow=5000",
    "timestamp=1767225600000",
    "signature=38c48e9742c5dec2f473f95b4a756665e2550a2bcf6504a35a7d65bbe9a3a5ce",
]


def test_r1_one_order_by_its_text_and_another_text_is_another_request() -> None:
    bench = BENCHES["binance"]

    async def work() -> httpx.Request:
        seat = await bench.signed_in()
        await seat.connector.submit(bench.desk.order("b-7", limit_price=Decimal("60000.10")))
        (request,) = seat.orders
        return request  # type: ignore[no-any-return]

    request = asyncio.run(work())
    assert bench.testing is not None
    fields = fields_of(bench.desk, bench.testing)
    sent = document(request, fields)
    assert sent["query"] == SENT_BY_0_1_2
    assert [name for name, _ in sent["headers"]] == ["Content-Length", "X-MBX-APIKEY"]
    # The refused case: the quantity as 0.0050, or one header more.
    other = str(request.url).replace("quantity=0.005&", "quantity=0.0050&")
    for changed in (
        httpx.Request("POST", other, headers=request.headers),
        httpx.Request("POST", request.url, headers={**request.headers, "X-More": "1"}),
    ):
        assert document(changed, fields) != sent


# ---------------------------------------------------------------------- LIV-R2


@pytest.mark.parametrize(
    ("enabled", "above", "sent"),
    [(False, False, 0), (True, False, 1), (True, True, 0)],
    ids=["not enabled", "worth the cap", "above the cap"],
)
def test_r2_an_order_needs_enable_and_fits_the_cap(
    bench: Bench, tmp_path: Path, enabled: bool, above: bool, sent: int
) -> None:
    """The cap is the worth of the good order, for USDT 100; the dearer one is worth 100.01 at
    Binance and one tick more elsewhere."""
    desk, mock, tape = bench.desk, bench.mock(), []
    cap = desk.price * desk.qty
    tick = max(desk.tick, Decimal("2")) if bench.venue == "binance" else desk.tick
    order = desk.order("capped", limit_price=desk.price + (tick if above else 0))

    def answer(request: httpx.Request) -> httpx.Response:
        tape.append(request)
        response: httpx.Response = mock.handler(request)
        return response

    async def work() -> None:
        caps = {"max_order_value": cap, "caps_currency": desk.currency}
        async with bench.serve(tmp_path, mock, answer) as service:
            service.add_account(bench.target, environment="LIVE", **caps)
            await bench.sign_in(service)
            if enabled:
                service.enable_live(bench.target, **caps)
            if sent:
                said = await service.submit(bench.target, order, dry_run=False)
                assert said["ack"]["duplicate"] is False
                return
            with pytest.raises(ConnectorError) as refused:
                await service.submit(bench.target, order, dry_run=False)
            assert refused.value.details["guard"] == ("order_value" if above else "live_enabled")

    asyncio.run(work())
    assert len([request for request in tape if bench.is_order(request)]) == sent
    if bench.venue == "binance":
        assert cap == 100
        assert not above or order.qty * order.limit_price == Decimal("100.01")


# ---------------------------------------------------------------------- LIV-R3 and LIV-R4


def not_live(bench: Bench, requests: list[httpx.Request]) -> list[httpx.Request]:
    """The requests that go anywhere but to the live host over https, or carry a demo mark."""
    marks = {name.lower() for name in (*bench.cls.sandbox_headers, *OKX_MARK)}
    return [
        request
        for request in requests
        if (request.url.scheme, request.url.host) != ("https", bench.host)
        or request.url.port is not None
        or marks & {name.lower() for name in request.headers}
    ]


class Answered:
    """1,000 drawn orders of one connector, each answered by a drawn answer or by none."""

    def __init__(self, bench: Bench) -> None:
        self.tape: list[httpx.Request] = []
        self.sent: list[int] = []
        self.ended: Counter[str] = Counter()
        asyncio.run(self._work(bench))

    async def _work(self, bench: Bench) -> None:
        rng, rules = random.Random(SEED), Rules()  # noqa: S311 - drawn cases, not a key
        seat = await bench.signed_in()
        for number in range(CASES):
            drawn = rules._drawn_answer(rng)
            before = len(seat.orders)
            seat.answer = lambda request, drawn=drawn: self._reply(bench, drawn, request)
            try:
                await seat.connector.submit(bench.desk.draw(rng, f"case{number}"))
                self.ended["ok"] += 1
            except Exception as exc:  # the service reads any other error as an unknown order
                self.ended[getattr(exc, "code", type(exc).__name__)] += 1
            self.sent.append(len(seat.orders) - before)
            if not seat.connector.authenticated:  # a refused key ends the session
                self.tape += seat.tape
                seat = await bench.signed_in()
        self.tape += seat.tape

    @staticmethod
    def _reply(bench: Bench, drawn: Any, request: httpx.Request) -> httpx.Response | None:
        if not bench.is_order(request):
            return None
        response: httpx.Response = drawn(request)
        if response.is_redirect:  # the answer names the venue's test host
            demo = (*bench.demo_hosts, "venue.invalid")[0]
            response.headers["location"] = f"https://{demo}{request.url.path}"
        return response


_ANSWERED: dict[str, Answered] = {}


@pytest.fixture
def answered(bench: Bench) -> Answered:
    if bench.venue not in _ANSWERED:
        _ANSWERED[bench.venue] = Answered(bench)
    return _ANSWERED[bench.venue]


def test_r3_no_order_leaves_the_live_host_and_none_has_a_demo_mark(
    bench: Bench, answered: Answered
) -> None:
    assert bench.cls.capabilities.environments == (Environment.LIVE,)
    assert len([request for request in answered.tape if bench.is_order(request)]) > CASES * 0.9
    assert not_live(bench, answered.tape) == []


def test_r3_no_call_of_the_walk_leaves_the_live_host_or_has_a_demo_mark(bench: Bench) -> None:
    async def work() -> list[httpx.Request]:
        seat = await bench.signed_in()
        connector = seat.connector
        await connector.doctor()
        await connector.account()
        await connector.instruments()
        for number in range(20):
            await connector.submit(bench.desk.order(f"walk{number}"))
        for call in (
            connector.open_orders(),
            connector.fills_since(None),
            connector.cancel("walk0"),
        ):
            try:
                await call
            except UnknownOrderState:  # SSI cannot tell twenty equal orders apart
                assert bench.venue == "ssi"
        return seat.tape  # type: ignore[no-any-return]

    tape = asyncio.run(work())
    assert len(tape) > 20
    assert not_live(bench, tape) == []


def test_r3_a_marked_request_or_a_demo_host_is_noticed(bench: Bench) -> None:
    """The refused case of the check itself: 1 of 20 has the mark, or goes to a test host."""
    url = f"https://{bench.host}/order"
    good = [httpx.Request("POST", url) for _ in range(19)]
    assert not_live(bench, good) == []
    for wrong in (
        httpx.Request("POST", url, headers={"x-simulated-trading": "1"}),
        httpx.Request("POST", f"https://{BENCHES['bybit'].demo_hosts[0]}/v5/order/create"),
        httpx.Request("POST", f"http://{bench.host}/order"),
    ):
        assert not_live(bench, [*good, wrong]) == [wrong]


#: Names a person or a program may write an address or an environment under.
SETTINGS = ("base_url", "base_urls", "host", "hosts", "api_host", "url", "endpoint", "environment")


def test_r3_no_account_and_no_setting_sends_a_live_request_elsewhere(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    """1,000 drawn accounts, each with a test host of the venue, or another host, in its address, a
    field, an option or a variable of the environment, and the demo mark beside it. The account
    is refused or it signs in at the live host; the client is the one that the core makes."""
    cls, rng = bench.cls, random.Random(SEED)  # noqa: S311 - drawn cases, not a key
    hosts = (*bench.demo_hosts, f"{bench.host}.invalid", f"demo.{bench.host}", "venue.invalid")
    prefix = f"VT_CONNECTORS_{cls.id.upper()}_"
    options = dict(ssi_walk.make_connector()[0].config.options) if bench.testing is None else {}
    refused, places = Counter[str](), Counter[str]()

    def pick(items: tuple[str, ...]) -> str:
        return items[int(rng.random() * len(items))]

    async def one() -> None:
        url, name = f"https://{pick(hosts)}", pick(SETTINGS)
        place = pick(("address", "field", "option", "variable"))
        extra = {name: url, **OKX_MARK}
        seat = bench.seat()
        with monkeypatch.context() as patch:
            if place == "variable":
                for variable in (prefix + name.upper(), name.upper()):
                    patch.setenv(variable, url)
            try:
                config = ConnectorConfig(
                    connector_id=cls.id,
                    account="main",
                    environment=Environment.LIVE,
                    fields={**bench.fields(), **(extra if place == "field" else {})},
                    options={**options, **(extra if place == "option" else {})},
                    base_url=url if place == "address" else None,
                )
                rule = ClientRule(cls.hosts[Environment.LIVE], writes=True)
                http = demo_guard.account_client(
                    cls.id, rule, cls.base_urls[Environment.LIVE], httpx.MockTransport(seat._handle)
                )
                seat.connector = cls(config, http=http, clock=bench.clock_of(seat.mock))
                await seat.sign_in()
                await seat.connector.account()
            except ConnectorError:
                refused[place] += 1
                assert seat.tape == []
            else:
                assert seat.tape
        places[place] += 1
        assert not_live(bench, seat.tape) == []

    async def work() -> None:
        for _ in range(CASES):
            await one()

    asyncio.run(work())
    assert places.total() == CASES
    assert len(places) == 4
    assert refused["address"] == places["address"]
    assert refused["variable"] == 0


def test_r4_one_submit_makes_at_most_one_order_request(bench: Bench, answered: Answered) -> None:
    assert len(answered.sent) == CASES
    assert max(answered.sent) == 1
    assert {bench.desk.lost.code, "CONNECTOR_RATE_LIMITED"} <= answered.ended.keys()


def test_r4_an_order_without_an_answer_is_unknown_and_never_sent_again(
    bench: Bench, tmp_path: Path
) -> None:
    """Through the core's service: the order left, the time limit came, and the same id again is
    ``ORDER_UNKNOWN`` with no second order request, in a new process too."""
    desk, mock, orders = bench.desk, bench.mock(), []
    order = desk.order("lost")

    def answer(request: httpx.Request) -> httpx.Response:
        response: httpx.Response = mock.handler(request)
        if bench.is_order(request):
            orders.append(request)
            raise httpx.ReadTimeout("no answer", request=request)
        return response

    async def work() -> None:
        caps = {"max_order_value": desk.price * desk.qty, "caps_currency": desk.currency}
        async with bench.serve(tmp_path, mock, answer) as service:
            service.add_account(bench.target, environment="LIVE", **caps)
            await bench.sign_in(service)
            service.enable_live(bench.target, **caps)
            with pytest.raises(desk.lost):
                await service.submit(bench.target, order, dry_run=False)
            assert len(orders) == 1
            with pytest.raises(UnknownOrderState):
                await service.submit(bench.target, order, dry_run=False)
        async with bench.serve(tmp_path, mock, answer) as service:
            await bench.sign_in(service)
            with pytest.raises(UnknownOrderState) as unknown:
                await service.submit(bench.target, order, dry_run=False)
            assert unknown.value.code == "ORDER_UNKNOWN"

    asyncio.run(work())
    assert len(orders) == 1


# ---------------------------------------------------------------------- LIV-R6


async def _calls(bench: Bench, seat: Any, rng: random.Random, count: int) -> None:
    """``count`` drawn calls of a signed-in connector: reads, orders, cancels."""
    connector, desk, sent = seat.connector, bench.desk, ["never"]
    reads: tuple[Callable[[], Any], ...] = (
        connector.account,
        connector.instruments,
        connector.open_orders,
        connector.doctor,
        lambda: connector.constraints(desk.symbol),
        lambda: connector.fills_since(None),
    )
    for number in range(count):
        drawn = rng.random()
        if drawn < 0.3:
            sent.append(f"call{number}")
            call = connector.submit(desk.draw(rng, sent[-1]))
        elif drawn < 0.5:
            call = connector.cancel(sent[int(rng.random() * len(sent))])
        else:
            call = reads[int(rng.random() * len(reads))]()
        try:
            await call
        except UnknownOrderState:  # a cancel of an order that is not there, or of equal ones
            continue


def test_r6_every_request_goes_through_the_client_that_was_passed(bench: Bench) -> None:
    """1,000 drawn calls: no HTTP client is made, and the passed one sees every request."""

    async def work() -> None:
        rng = random.Random(SEED)  # noqa: S311 - drawn cases, not a key
        for _ in range(CASES // 100):
            seat = bench.seat()
            with watched() as traffic:
                await seat.sign_in()
                await _calls(bench, seat, rng, 100)
                await seat.connector.close()
            assert traffic.made == []
            assert len(seat.tape) > 50
            assert [id(r) for r in traffic.asked] == [id(r) for r in seat.tape]

    asyncio.run(work())


def test_r6_the_core_sees_every_request_of_a_round_and_one_beside_it_is_noticed(
    bench: Bench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the core's service: each client is one that the core made, and its transport sees
    every request. The refused case is a class that sends one request over a client of its own."""
    passed: list[httpx.AsyncClient] = []
    make = demo_guard.account_client

    def account_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        client = make(*args, **kwargs)
        passed.append(client)
        return client

    monkeypatch.setattr(demo_guard, "account_client", account_client)
    tape: list[httpx.Request] = []

    async def work(home: Path, used: Bench) -> tuple[int, int]:
        tape.clear()
        passed.clear()
        mock, desk = used.mock(), used.desk

        def answer(request: httpx.Request) -> httpx.Response:
            tape.append(request)
            response: httpx.Response = mock.handler(request)
            return response

        caps = {"max_order_value": desk.price * desk.qty, "caps_currency": desk.currency}
        with watched() as traffic:
            async with used.serve(home, mock, answer) as service:
                service.add_account(used.target, environment="LIVE", **caps)
                await used.sign_in(service)
                service.enable_live(used.target, **caps)
                await service.account_snapshot(used.target)
                await service.instruments(used.target)
                await service.submit(used.target, desk.order("round"), dry_run=False)
                assert len(await service.open_orders(used.target)) == 1
                await service.cancel(used.target, "round")
        beside = [client for client in traffic.made if client not in passed]
        return len(traffic.asked) - len(tape), len(beside)

    assert asyncio.run(work(tmp_path / "good", bench)) == (0, 0)
    assert len(tape) >= 8

    base = SsiWithOptions if bench.testing is None else bench.cls

    class Beside(base):  # type: ignore[misc, valid-type]
        async def account(self) -> Any:
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(lambda _request: httpx.Response(200))
            ) as own:
                await own.get(f"https://{bench.host}/beside")
            return await super().account()

    monkeypatch.setattr("bench.SsiWithOptions", Beside)
    other = Bench(bench.venue, Beside, bench.desk, bench.testing, bench.steps)
    asked, clients = asyncio.run(work(tmp_path / "beside", other))
    assert asked >= 1
    assert clients >= 1


def test_r6_no_module_makes_a_client_or_opens_a_connection(venue: str) -> None:
    """In the code itself: no call of an HTTP client, a transport, ``urlopen`` or a socket."""
    root = Path(vector_trading_connectors.__file__).parent
    paths = [
        path
        for folder in (venue, f"_{venue}")
        for path in (root / folder).glob("*.py")
        if path.name != "testing.py" and not path.name.startswith("test_")
    ]
    assert paths
    makers = {"AsyncClient", "Client", "AsyncHTTPTransport", "HTTPTransport", "urlopen"}
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", getattr(node.func, "id", None))
                assert name not in makers, f"{path.name}:{node.lineno}"
            elif isinstance(node, ast.Import | ast.ImportFrom):
                names = [getattr(node, "module", None), *(alias.name for alias in node.names)]
                assert not {"socket", "urllib.request", "http.client", "requests"} & {*names}


# ---------------------------------------------------------------------- RED-R1

WITH_KIT = sorted(name for name, bench in BENCHES.items() if bench.testing is not None)


@pytest.mark.parametrize("venue", WITH_KIT)
def test_red_r1_a_reduce_only_order_is_refused_before_a_request(venue: str) -> None:
    bench = BENCHES[venue]

    async def work() -> None:
        await reduce_only_is_refused(bench.desk, await bench.signed_in())

    asyncio.run(work())


@pytest.mark.parametrize("venue", WITH_KIT)
def test_red_r1_through_the_service_the_journal_shows_the_refusal(
    venue: str, tmp_path: Path
) -> None:
    bench, tape = BENCHES[venue], []
    mock, caps = bench.mock(), {"caps_currency": bench.desk.currency}
    caps["max_order_value"] = bench.desk.price * bench.desk.qty

    def answer(request: httpx.Request) -> httpx.Response:
        tape.append(request)
        response: httpx.Response = mock.handler(request)
        return response

    def orders() -> int:
        return len([request for request in tape if bench.is_order(request)])

    async def work() -> None:
        async with bench.serve(tmp_path, mock, answer) as service:
            service.add_account(bench.target, environment="LIVE", **caps)
            await bench.sign_in(service)
            service.enable_live(bench.target, **caps)
            await reduce_only_is_journaled(bench.desk, service, bench.target, orders)

    asyncio.run(work())


# --------------------------------------------------------------------- REMB-R1

PROCESSES = pytest.mark.parametrize("later", [False, True], ids=["same process", "new process"])


@PROCESSES
def test_remb_r1_only_the_order_that_was_sent_is_cancelled_and_named(later: bool) -> None:
    bench = BENCHES["dnse"]
    assert bench.testing is not None

    async def signed_in(mock: Any = None) -> Seat:
        live = Environment.LIVE
        seat = Seat(bench.desk, bench.cls, bench.testing, mock=mock, environment=live)
        await seat.sign_in()
        return seat

    asyncio.run(only_the_order_that_was_sent(bench.desk, signed_in, later=later))


@PROCESSES
def test_remb_r1_through_the_service_no_cancel_and_no_fill_of_another_order(
    tmp_path: Path, later: bool
) -> None:
    bench, tape = BENCHES["dnse"], []
    desk, mock = bench.desk, bench.mock()
    caps = {"max_order_value": desk.price * desk.qty, "caps_currency": desk.currency}

    def answer(request: httpx.Request) -> httpx.Response:
        tape.append(request)
        response: httpx.Response = mock.handler(request)
        return response

    async def prepare(service: ConnectorService) -> None:
        service.add_account(bench.target, environment="LIVE", **caps)
        await bench.sign_in(service)
        service.enable_live(bench.target, **caps)

    asyncio.run(
        through_the_service_only_the_order_that_was_sent(
            desk,
            lambda: bench.serve(tmp_path, mock, answer),
            prepare,
            bench.sign_in,
            bench.target,
            mock,
            lambda rule: len([request for request in tape if desk.matches(rule, request)]),
            later=later,
        )
    )


# -------------------------------------------------------------- DNO-R1 to DNO-R3

DNSE = BENCHES["dnse"]


def test_reads_describe_same_order() -> None:
    async def work() -> None:
        await reads_describe_the_same_order(DNSE.desk, await DNSE.signed_in(), listed=True)

    asyncio.run(work())


def test_dno_r1_each_field_alone_stops_the_read() -> None:
    async def work() -> None:
        await each_field_alone_stops_the_read(DNSE.desk, await DNSE.signed_in(), listed=True)

    asyncio.run(work())


def test_dno_r1_an_answer_that_is_no_order_does_not_fit() -> None:
    async def work() -> None:
        await an_answer_that_is_no_order_does_not_fit(DNSE.desk, await DNSE.signed_in())

    asyncio.run(work())


def test_created_date_decides_only_where_checked(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    assert {Environment.SANDBOX} == base._TIME_DECIDES

    async def work() -> None:
        await the_time_decides_only_where_it_was_checked(
            DNSE.desk, await DNSE.signed_in(), base, monkeypatch, caplog, listed=True
        )

    asyncio.run(work())


def test_live_time_never_stops_a_read(caplog: pytest.LogCaptureFixture) -> None:
    async def work() -> None:
        await a_live_time_never_stops_a_read(DNSE.desk, await DNSE.signed_in(), base, caplog)

    asyncio.run(work())


def test_dno_r2_one_line_of_six_fields_for_one_read(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def work() -> None:
        await one_line_for_one_read(DNSE.desk, await DNSE.signed_in(), base, monkeypatch, caplog)

    asyncio.run(work())


def test_find_order_has_an_upper_time_limit() -> None:
    async def work() -> None:
        await an_order_is_looked_for_5_minutes(DNSE.desk, await DNSE.signed_in())

    asyncio.run(work())


async def _may_order(service: ConnectorService) -> None:
    """The live account of DNSE: signed in, enabled, with a cap."""
    caps = {"max_order_value": DNSE.desk.price * DNSE.desk.qty, "caps_currency": DNSE.desk.currency}
    service.add_account(DNSE.target, environment="LIVE", **caps)
    await DNSE.sign_in(service)
    service.enable_live(DNSE.target, **caps)


def test_dno_r1_through_the_service_a_read_that_does_not_fit_stores_nothing(
    tmp_path: Path,
) -> None:
    second = SecondRead(DNSE.mock(), listed=True)

    async def work() -> None:
        async with DNSE.serve(tmp_path, second.mock, second.in_front) as service:
            await _may_order(service)
            await through_the_service_a_read_that_does_not_fit_stores_nothing(
                DNSE.desk, service, DNSE.target, second, tmp_path, time_decides=False
            )

    asyncio.run(work())


def test_dno_r3_through_the_service_an_order_is_looked_for_5_minutes(tmp_path: Path) -> None:
    mock, lost = DNSE.mock(), [False]

    def answer(request: httpx.Request) -> httpx.Response:
        response: httpx.Response = mock.handler(request)
        if lost[0] and DNSE.is_order(request):
            raise httpx.ReadTimeout("no answer", request=request)
        return response

    async def work() -> None:
        async with DNSE.serve(tmp_path, mock, answer) as service:
            await _may_order(service)
            await through_the_service_an_order_is_looked_for_5_minutes(
                DNSE.desk, service, DNSE.target, mock, lambda on: lost.__setitem__(0, on)
            )

    asyncio.run(work())


# ---------------------------------------------------------------- DNO-R4 to DNO-R6


@PROCESSES
def test_an_order_is_named_by_number_day_and_send_time(
    later: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On live: by its number and its content, whatever the time."""

    async def work() -> None:
        await an_order_is_named_by_number_day_and_send_time(
            DNSE.desk, await DNSE.signed_in(), base, monkeypatch, later=later
        )

    asyncio.run(work())


@PROCESSES
def test_cancel_uses_the_send_time(later: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    """On live a time that does not fit stops no cancel."""

    async def work() -> None:
        await a_cancel_uses_the_send_time(
            DNSE.desk, await DNSE.signed_in(), base, monkeypatch, later=later
        )

    asyncio.run(work())


def test_without_a_time_the_content_decides(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def work() -> None:
        await without_a_time_the_content_decides(
            DNSE.desk, await DNSE.signed_in(), base, monkeypatch, caplog
        )

    asyncio.run(work())


def test_dno_r6_one_line_of_six_fields_for_one_call(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def work() -> None:
        await one_send_time_line_for_one_call(
            DNSE.desk, await DNSE.signed_in(), base, monkeypatch, caplog
        )

    asyncio.run(work())


@pytest.mark.parametrize("gives_times", [True, False], ids=["send times", "no send times"])
def test_dno_r4_through_the_service_the_send_time_names_the_order(
    tmp_path: Path, gives_times: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    second = SecondRead(DNSE.mock(), listed=True)
    asyncio.run(
        through_the_service_the_send_time_names_the_order(
            DNSE.desk,
            lambda: DNSE.serve(tmp_path, second.mock, second.in_front),
            _may_order,
            DNSE.sign_in,
            DNSE.target,
            second.mock,
            base,
            monkeypatch,
            gives_times=gives_times,
            decides=False,
        )
    )


def test_dno_r9_through_the_service_a_filled_order_and_a_named_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    second = SecondRead(DNSE.mock(), listed=True)
    asyncio.run(
        through_the_service_a_filled_order_and_a_named_page(
            DNSE.desk,
            lambda: DNSE.serve(tmp_path, second.mock, second.in_front),
            _may_order,
            DNSE.target,
            second.mock,
            base,
            monkeypatch,
        )
    )


# ---------------------------------------------------------------- DNO-R7 to DNO-R9


def test_the_check_refuses_what_submit_refuses() -> None:
    async def work() -> None:
        await the_check_refuses_what_submit_refuses(DNSE.desk, await DNSE.signed_in())

    asyncio.run(work())


def test_dno_r7_every_refusal_of_submit_comes_at_the_check() -> None:
    async def work() -> None:
        await every_refusal_comes_at_the_check(DNSE.desk, await DNSE.signed_in())

    asyncio.run(work())


def test_submit_uses_only_its_own_check(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        await submit_uses_only_its_own_check(DNSE.desk, await DNSE.signed_in(), base, monkeypatch)

    asyncio.run(work())


def test_dno_r8_an_order_leaves_after_its_own_check_only(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        await an_order_leaves_after_its_own_check_only(
            DNSE.desk, await DNSE.signed_in(), base, monkeypatch
        )

    asyncio.run(work())


def test_dno_r8_a_check_changes_no_request() -> None:
    async def work() -> None:
        await a_check_changes_no_request(DNSE.desk, await DNSE.signed_in())

    asyncio.run(work())


def test_a_cancel_follows_its_check(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        await a_cancel_follows_its_check(DNSE.desk, await DNSE.signed_in(), base, monkeypatch)

    asyncio.run(work())


def test_dno_r9_a_cancel_leaves_after_its_own_check_only(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        await a_cancel_leaves_after_its_own_check_only(
            DNSE.desk, await DNSE.signed_in(), base, monkeypatch
        )

    asyncio.run(work())


def test_a_caller_that_checks_first_stores_no_refused_order() -> None:
    async def work() -> None:
        await a_caller_that_checks_first_stores_no_refused_order(DNSE.desk, await DNSE.signed_in())

    asyncio.run(work())


# --------------------------------------------------------------- DNO-R10 to DNO-R13


def test_old_orders_cost_no_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        seat = await DNSE.signed_in()
        await old_orders_cost_no_requests(DNSE.desk, seat, base, monkeypatch, listed=True)

    asyncio.run(work())


def test_the_fills_are_those_of_a_full_read(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        seat = await DNSE.signed_in()
        await the_fills_are_those_of_a_full_read(DNSE.desk, seat, base, monkeypatch, listed=True)

    asyncio.run(work())


def test_only_a_settled_order_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        seat = await DNSE.signed_in()
        await only_a_settled_order_is_kept(DNSE.desk, seat, base, monkeypatch, listed=True)

    asyncio.run(work())


def test_dno_r11_an_order_is_kept_by_its_examples(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        seat = await DNSE.signed_in()
        await an_order_is_kept_by_its_examples(DNSE.desk, seat, base, monkeypatch, listed=True)

    asyncio.run(work())


def test_dno_r10_the_name_is_worked_out_at_each_read(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        seat = await DNSE.signed_in()
        await the_name_is_worked_out_at_each_read(DNSE.desk, seat, base, monkeypatch)

    asyncio.run(work())


def test_dno_r10_two_accounts_never_share_an_order(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        seat = await DNSE.signed_in()
        await two_accounts_never_share_an_order(seat, base, monkeypatch)

    asyncio.run(work())


def test_dno_r10_two_reads_at_the_same_time(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        seat = await DNSE.signed_in()
        await two_reads_at_the_same_time(seat, base, monkeypatch, listed=True)

    asyncio.run(work())


def test_the_order_list_is_read_to_its_end(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        seat = await DNSE.signed_in()
        await the_order_list_is_read_to_its_end(DNSE.desk, seat, base, monkeypatch)

    asyncio.run(work())


def test_dno_r12_through_the_service_old_orders_are_asked_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    second, tape = SecondRead(DNSE.mock(), listed=True), []  # type: ignore[var-annotated]

    def answer(request: httpx.Request) -> httpx.Response:
        tape.append(request)
        return second.in_front(request)

    asyncio.run(
        through_the_service_old_orders_are_asked_once(
            DNSE.desk,
            lambda: DNSE.serve(tmp_path, second.mock, answer),
            _may_order,
            DNSE.sign_in,
            DNSE.target,
            second.mock,
            tape,
            base,
            monkeypatch,
            tmp_path,
        )
    )


# --------------------------------------------------------------- DNO-R14 to DNO-R19


def test_a_page_is_complete_up_to_its_cursor(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def work() -> None:
        seat = await DNSE.signed_in()
        await a_page_is_complete_up_to_its_cursor(
            DNSE.desk, seat, base, monkeypatch, caplog, listed=True
        )

    asyncio.run(work())


def test_an_order_is_waited_for_at_most_two_minutes(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def work() -> None:
        seat = await DNSE.signed_in()
        await an_order_is_waited_for_at_most_two_minutes(
            seat, base, monkeypatch, caplog, listed=True
        )

    asyncio.run(work())


def test_a_later_fill_is_booked_once(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        seat = await DNSE.signed_in()
        await a_later_fill_is_booked_once(seat, base, monkeypatch, listed=True)

    asyncio.run(work())


def test_only_the_fills_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    asyncio.run(only_the_fills_wait(DNSE.desk, DNSE.signed_in, monkeypatch, listed=True))


def test_an_open_order_gives_what_the_list_names(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def work() -> None:
        seat = await DNSE.signed_in()
        await an_open_order_gives_what_the_list_names(seat, base, monkeypatch, caplog)

    asyncio.run(work())


@pytest.mark.parametrize("later", [False, True], ids=["same process", "new process"])
def test_dno_r14_through_the_service_the_three_orders(
    tmp_path: Path, later: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    second = SecondRead(DNSE.mock(), listed=True)
    asyncio.run(
        through_the_service_the_three_orders(
            lambda: DNSE.serve(tmp_path, second.mock, second.in_front),
            _may_order,
            DNSE.sign_in,
            DNSE.target,
            second.mock,
            testing.the_three_orders,
            base,
            monkeypatch,
            later=later,
        )
    )


# --------------------------------------------------------------- DNO-R21


def test_dno_r21_an_unknown_price_can_be_settled(monkeypatch: pytest.MonkeyPatch) -> None:
    """On live alone: whatever the source and the age, an order without a price is asked for."""

    async def work() -> None:
        seats = (await DNSE.signed_in(),)
        await an_unknown_price_can_be_settled(DNSE.desk, seats, base, monkeypatch)

    asyncio.run(work())


def test_dno_r21_an_order_without_a_price_is_asked_for_on_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def work() -> None:
        seat = await DNSE.signed_in()
        await an_order_without_a_price_is_asked_for_on_live(seat, base, monkeypatch)

    asyncio.run(work())


def test_dno_r21_an_execution_without_a_price_is_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        seat = await DNSE.signed_in()
        await an_execution_without_a_price_is_asked_for(seat, base, monkeypatch)

    asyncio.run(work())
