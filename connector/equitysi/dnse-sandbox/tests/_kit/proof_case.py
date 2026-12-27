"""The sandbox proof on a venue's recorded answers, and the part that a person runs.

A plugin's ``tests/test_sandbox_proof.py`` subclasses ``Proof`` with its ``Venue``. Every test here opens
no connection: an audit hook refuses one. ``test_the_sandbox`` is the only one that lifts the hook, and
only for ``-m "network and live"`` with every key of the venue set and ``CI`` not set.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import socket
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from decimal import Decimal
from types import ModuleType
from typing import Any, ClassVar

import httpx
import pytest

from vector_trading.connectors.demo_guard import ORDER_ROWS
from vector_trading.connectors.models import Environment, OrderType, Side

from .desk import DESKS, fields_of, stand_in
from .proof import (
    NO_KEYS,
    STEPS,
    Fence,
    FenceError,
    ProofFailed,
    Report,
    Run,
    ask_passcode,
    describe,
    opted_in,
    run_proof,
    sandbox_keys,
)
from .venue import Venue

#: Venue order ids start here, so a test can tell one from a price or a time.
ORDER_ID = 987654321000

Handler = Callable[[httpx.Request], httpx.Response]


class NoSocket(RuntimeError):
    """A connection or name lookup was attempted in an offline test."""


class Guard:
    """Refuses every connection and name lookup of this process while ``active``.

    An audit hook sees the C calls themselves, so no library can open a socket around it. It
    cannot be removed once added, hence the flag.
    """

    EVENTS: ClassVar = (
        "socket.connect",
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.sendto",
        "socket.sendmsg",
    )

    def __init__(self) -> None:
        self.active = False
        self.installed = False
        self.attempts: list[str] = []

    def hook(self, event: str, args: tuple[Any, ...]) -> None:
        if self.active and event in self.EVENTS:
            self.attempts.append(event)
            raise NoSocket(f"{event} refused: this test opens no socket")


GUARD = Guard()


@dataclass
class Recorded:
    mock: Any
    environ: dict[str, str]
    run: Run


async def _no_pause(seconds: float) -> None:
    return None


def _unavailable(request: httpx.Request) -> httpx.Response:
    return httpx.Response(503, json={})


class Proof:
    """Subclass it as ``Test<Name>`` and set the values."""

    venue: ClassVar[Venue]
    #: The name of the venue in ``DESKS`` and its ``testing`` module.
    desk: ClassVar[str]
    testing: ClassVar[ModuleType]
    #: The symbol the recorded answers have, when it is not the one a person's run orders.
    recorded_symbol: ClassVar[str | None] = None
    #: What a repeat of the id reads before the journal answers it.
    repeat_reads: ClassVar[list[tuple[str, str, int]]] = []
    #: Whether the venue keeps the client id of an order whose answer was lost.
    keeps_client_id: ClassVar[bool] = True
    #: Addresses the fence refuses, each with the word its reason has.
    refused_urls: ClassVar[tuple[tuple[str, str], ...]]

    @pytest.fixture(autouse=True)
    def no_socket(self) -> Iterator[Guard]:
        if not GUARD.installed:
            sys.addaudithook(GUARD.hook)
            GUARD.installed = True
        GUARD.attempts.clear()
        GUARD.active = True
        try:
            yield GUARD
        finally:
            GUARD.active = False
        if GUARD.attempts:
            pytest.fail(f"a connection was attempted: {GUARD.attempts}")

    def recorded(self, around: Callable[[Handler], Handler] | None = None) -> Recorded:
        """The venue's recorded answers; ``around`` wraps its handler to inject a failure."""
        desk = DESKS[self.desk]
        mock = stand_in(desk, self.testing, Environment.SANDBOX)
        mock._next_order = ORDER_ID
        prefix = f"VT_CONNECTORS_{self.venue.connector.id.upper().replace('-', '_')}_"
        fields = fields_of(desk, self.testing)
        environ = {prefix + name.upper(): value for name, value in fields.items()}
        if self.recorded_symbol is not None:
            environ[f"VT_SANDBOX_PROOF_{self.venue.name}_SYMBOL"] = self.recorded_symbol
        run = Run(
            passcode=lambda: str(self.testing.OTP_CODE),
            clock=mock.clock if self.desk == "dnse" else mock.client_clock,
            pause=_no_pause,
            answer=httpx.MockTransport(mock.handler if around is None else around(mock.handler)),
        )
        return Recorded(mock, environ, run)

    def _is(self, rule: tuple[str, str], request: httpx.Request) -> bool:
        return request.method == rule[0] and re.fullmatch(rule[1], request.url.path) is not None

    # ------------------------------------------------------------------ the sandbox run

    @pytest.mark.network
    @pytest.mark.live
    def test_the_sandbox(self, request: pytest.FixtureRequest, no_socket: Guard) -> None:
        if not opted_in(request.config.option.markexpr, os.environ):
            pytest.skip('run by hand with -m "network and live", never in CI')
        if sandbox_keys(self.venue, os.environ) is None:
            pytest.skip(NO_KEYS)
        no_socket.active = False
        name = self.venue.connector.id
        try:
            report = run_proof(self.venue, os.environ, Run(passcode=ask_passcode))
        except Exception as error:
            pytest.fail(f"{name}: {describe(error)}", pytrace=False)
        print(f"{name}: passed: {', '.join(report.steps)}")

    # ------------------------------------------------------------------ recorded answers

    def test_the_proof_on_recorded_answers(self) -> None:
        case = self.recorded()

        report = run_proof(self.venue, case.environ, case.run)

        assert report.steps == STEPS
        assert report.fence.refusals == []
        assert report.fence.creates == 1
        assert case.mock.writes == 2  # the order and its cancel
        order = report.fence.order
        assert order is not None and report.touch is not None
        assert (order.side, order.type) == (Side.BUY, OrderType.LIMIT)
        assert order.limit_price <= report.touch.bid * Decimal("0.9")
        assert order.limit_price * order.qty <= self.venue.max_value
        assert report.repeated == self.repeat_reads
        assert report.home is not None and not report.home.exists()

    def test_a_failed_step_still_cancels_the_order(self) -> None:
        """The first listing after the order fails."""
        listing = r"/api/v3/openOrders|/api/v5/trade/orders-pending|.*/orders|.*/realtime"

        def around(handler: Handler) -> Handler:
            seen = {"created": False, "failed": False}

            def handle(request: httpx.Request) -> httpx.Response:
                if seen["created"] and not seen["failed"] and self._is(("GET", listing), request):
                    seen["failed"] = True
                    return _unavailable(request)
                response = handler(request)
                seen["created"] |= self._is(self.venue.wire.create, request)
                return response

            return handle

        case = self.recorded(around)
        with pytest.raises(ProofFailed) as failure:
            run_proof(self.venue, case.environ, case.run)

        assert "step 'open orders'" in str(failure.value)
        assert "The cleanup left no such order open." in str(failure.value)
        assert case.mock.writes == 2

    def test_a_lost_answer_to_the_order_is_cancelled_or_reported(self) -> None:
        """The venue takes the order and the answer never arrives."""

        def around(handler: Handler) -> Handler:
            def handle(request: httpx.Request) -> httpx.Response:
                response = handler(request)
                if self._is(self.venue.wire.create, request):
                    raise httpx.ReadTimeout("lost", request=request)
                return response

            return handle

        case = self.recorded(around)
        with pytest.raises(ProofFailed) as failure:
            run_proof(self.venue, case.environ, case.run)

        if self.keeps_client_id:
            assert "The cleanup left no such order open." in str(failure.value)
            assert case.mock.writes == 2
        else:  # the order cannot be proven, so it is not touched
            assert "AN ORDER MAY STILL BE OPEN" in str(failure.value)
            assert case.mock.writes == 1

    def test_a_cancel_that_fails_says_what_to_cancel_by_hand(self) -> None:
        def around(handler: Handler) -> Handler:
            return lambda request: (
                _unavailable(request)
                if self._is(self.venue.wire.cancel, request)
                else handler(request)
            )

        case = self.recorded(around)
        with pytest.raises(ProofFailed) as failure:
            run_proof(self.venue, case.environ, case.run)

        assert "step 'cancel'" in str(failure.value)
        assert "AN ORDER MAY STILL BE OPEN" in str(failure.value)
        assert "client_order_id vtproof" in str(failure.value)

    def test_nothing_printed_names_a_key_an_account_or_a_venue_order(
        self, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
    ) -> None:
        """A passing run and a refused order whose venue message repeats the secrets."""
        caplog.set_level(logging.DEBUG)
        named = ("API_KEY", "API_SECRET", "PASSPHRASE", "MARKER", "TOKEN", "OTP_CODE", "ACCOUNT_NO")
        secrets = [getattr(self.testing, name) for name in named if hasattr(self.testing, name)]
        secrets += [str(ORDER_ID)[:9], "signature"]
        case = self.recorded()
        report: Report = run_proof(self.venue, case.environ, case.run)

        def around(handler: Handler) -> Handler:
            def handle(request: httpx.Request) -> httpx.Response:
                if self._is(self.venue.wire.create, request):
                    said = dict.fromkeys(("code", "msg", "retMsg", "message"), " ".join(secrets))
                    return httpx.Response(400, json=said)
                return handler(request)

            return handle

        case = self.recorded(around)
        with pytest.raises(ProofFailed) as failure:
            run_proof(self.venue, case.environ, case.run)

        output = capsys.readouterr()
        printed = "\n".join(
            [str(failure.value), report.requests(), output.out, output.err, caplog.text]
        )
        assert "step 'order'" in printed
        assert "The cancel was not confirmed" in printed
        for secret in secrets:
            assert secret not in printed

    # ------------------------------------------------------------------ the fence and the keys

    def test_the_fence_stops_another_address(self) -> None:
        for url, why in self.refused_urls:
            fence = Fence(self.venue)
            with pytest.raises(FenceError, match=why):
                fence.check(httpx.Request("GET", url))

    def _create(self, symbol: str, kind: str) -> httpx.Request:
        """An order request as the venue's own API has it."""
        wire = self.venue.wire
        values = (symbol, wire.words[0], kind, "1", "1")
        sent = dict(zip(wire.keys, values, strict=True))
        method, path = wire.create
        url = f"https://{self.venue.host}{path.replace('[^/]+', '1')}"
        if wire.carrier == "query":
            return httpx.Request(method, url, params=sent, headers=dict(self.venue.marker))
        body = json.dumps(sent)
        return httpx.Request(method, url, content=body, headers=dict(self.venue.marker))

    def test_the_fence_passes_the_planned_order_once(self) -> None:
        fence, desk = Fence(self.venue), DESKS[self.desk]
        right = self._create(desk.symbol, self.venue.wire.words[1])
        with pytest.raises(FenceError, match="not the planned"):
            fence.check(right)  # nothing is planned yet
        fence.order = desk.order("planned", qty=Decimal(1), limit_price=Decimal(1))
        for wrong in (self._create(desk.symbol, "MARKET"), self._create("OTHER", "LIMIT")):
            with pytest.raises(FenceError, match="not the planned"):
                fence.check(wrong)
        fence.check(right)
        with pytest.raises(FenceError, match="a second order"):
            fence.check(right)
        elsewhere = f"https://{self.venue.host}/withdraw/apply"
        with pytest.raises(FenceError, match="a write"):
            fence.check(httpx.Request("POST", elsewhere, headers=dict(self.venue.marker)))

    def test_a_live_connector_is_refused_before_anything(self) -> None:
        cls = self.venue.connector
        live = replace(cls.capabilities, environments=(Environment.LIVE,))
        venue = replace(self.venue, connector=type("Live", (cls,), {"capabilities": live}))
        case = self.recorded()
        with pytest.raises(ProofFailed, match="not a sandbox-only connector"):
            run_proof(venue, case.environ, case.run)
        assert case.mock.requests == []

    def test_only_the_documented_selection_runs_the_sandbox(self) -> None:
        assert opted_in("network and live", {})
        assert opted_in("live  and network", {})
        for expression in ("", "not slow", "not slow and not serial", "network", "not network"):
            assert not opted_in(expression, {})
        assert not opted_in("network and live", {"CI": "true"})

    def test_every_field_is_needed_from_the_connectors_own_variables(self) -> None:
        environ = self.recorded().environ
        assert sandbox_keys(self.venue, environ) is not None
        assert sandbox_keys(self.venue, {}) is None
        secret = next(name for name in environ if name.endswith("_API_SECRET"))
        assert sandbox_keys(self.venue, {**environ, secret: ""}) is None
        # The variables of the live connector of the venue are not read.
        live = {name.replace("_SANDBOX_", "_"): value for name, value in environ.items()}
        assert sandbox_keys(self.venue, live) is None

    def test_the_core_lets_this_connector_order(self) -> None:
        """A connector that sends an order needs its row in the core's table."""
        assert ORDER_ROWS[self.venue.connector.id].environment is Environment.SANDBOX

    def test_the_guard_stops_a_connection_before_it_leaves(self, no_socket: Guard) -> None:
        """Addresses that reach nobody even without the guard (RFC 5737 and RFC 2606)."""

        async def over_httpx() -> None:
            async with httpx.AsyncClient() as client:
                await client.get("https://guard.invalid/")

        with socket.socket() as raw, pytest.raises(NoSocket):
            raw.connect(("192.0.2.1", 9))
        with pytest.raises(NoSocket):
            asyncio.run(over_httpx())
        assert len(no_socket.attempts) == 2
        no_socket.attempts.clear()
