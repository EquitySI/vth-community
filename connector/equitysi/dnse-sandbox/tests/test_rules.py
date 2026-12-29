"""The rules SPL-R1 to SPL-R8, RED-R1, REMB-R1 and DNO-R1 to DNO-R21 on this package's
connector (`_kit/rules.py`)."""

from __future__ import annotations

import asyncio
import json
import sys
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from _kit import desk, rules
from _kit.desk import DESKS, Seat, stand_in
from vector_trading.connectors.errors import RateLimited, UnknownOrderState
from vector_trading.connectors.models import Environment

from _kit.rules import (
    FAULTS_OF_AN_UNKNOWN_PRICE,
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
    a_price_of_0_in_the_detail_is_asked_for,
    a_price_that_is_named_later_is_read,
    a_price_that_only_the_list_names_is_asked_for,
    an_answer_that_is_no_order_does_not_fit,
    an_execution_without_a_price_is_asked_for,
    an_open_order_gives_what_the_list_names,
    an_order_is_kept_by_its_examples,
    an_order_is_looked_for_5_minutes,
    an_order_is_named_by_number_day_and_send_time,
    an_order_is_waited_for_at_most_two_minutes,
    an_order_leaves_after_its_own_check_only,
    an_order_without_a_price_by_its_examples,
    an_order_without_a_price_is_asked_for_on_live,
    an_unknown_price_can_be_settled,
    each_field_alone_stops_the_read,
    every_refusal_comes_at_the_check,
    now_holds,
    old_orders_cost_no_requests,
    one_line_for_one_read,
    one_send_time_line_for_one_call,
    only_a_settled_order_is_kept,
    only_the_fills_wait,
    only_the_order_that_was_sent,
    plant,
    reads_describe_the_same_order,
    submit_uses_only_its_own_check,
    the_check_refuses_what_submit_refuses,
    the_detail_and_the_list_name_one_quantity,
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
from vth.community_equitysi.dnse_sandbox import DnseSandbox
from vth.community_equitysi.dnse_sandbox._dnse import base, testing


PROCESSES = pytest.mark.parametrize("later", [False, True], ids=["same process", "new process"])
#: The second read of an order: its executions, or its detail where DNSE lists none.
READS = pytest.mark.parametrize("listed", [True, False], ids=["executions", "detail"])


_PRICE = "vth's own store keeps a fill only with its price"
_PARTS = "the fills of one order in parts, which are its executions"
_MICROSECONDS = "times with microseconds"
_NAMED = "a price in the list or in the detail, which may be there or not"
#: The tests that need what only the form of DNSE's document has, and what that is. A test with
#: ``listed=True`` needs the executions. Every other test of the sandbox runs on answers in the shape that
#: the sandbox sent, where a fill has no price and no fee.
DOCUMENT: dict[str, str] = {
    "test_r1_every_request_equals_the_one_the_core_sent": "the market data of the saved walk",
    "test_r1_drawn_orders_equal_those_of_the_core_that_is_installed": "the core's own stand-in",
    "test_r5_two_fills_of_one_order_are_read_once": _PARTS,
    "test_r5_a_fill_is_given_once_and_its_quantity_never_changes": _PARTS,
    "test_remb_r1_only_the_order_that_was_sent_is_cancelled_and_named": _PARTS,
    "test_remb_r1_through_the_service_no_cancel_and_no_fill_of_another_order": _PRICE,
    "test_dno_r1_through_the_service_a_read_that_does_not_fit_stores_nothing": _PRICE,
    "test_dno_r4_through_the_service_the_send_time_names_the_order": _PRICE,
    "test_dno_r9_through_the_service_a_filled_order_and_a_named_page": _PRICE,
    "test_dno_r12_through_the_service_old_orders_are_asked_once": _PRICE,
    "test_dno_r14_through_the_service_the_three_orders": _PRICE,
    "test_find_order_has_an_upper_time_limit": _MICROSECONDS,
    "test_only_a_settled_order_is_kept": _MICROSECONDS,
    "test_dno_r11_an_order_is_kept_by_its_examples": _NAMED,
    "test_the_order_list_is_read_to_its_end": _PARTS,
    "test_an_order_is_waited_for_at_most_two_minutes": _MICROSECONDS,
    "test_dno_r21_an_unknown_price_can_be_settled": _NAMED,
    "test_dno_r21_the_property_notices_a_planted_fault": _NAMED,
    "test_dno_r21_a_price_of_0_in_the_detail_is_asked_for": _NAMED,
    "test_dno_r21_a_price_that_only_the_list_names_is_asked_for": _NAMED,
    "test_dno_r21_a_price_that_is_named_later_is_read": _NAMED,
}


@pytest.fixture(autouse=True)
def _in_the_real_shape(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """The sandbox's stand-in answers as DNSE's sandbox did, unless ``DOCUMENT`` names the test or DNSE
    lists the executions in it."""
    drawn = getattr(request.node, "callspec", None)
    if request.node.originalname in DOCUMENT or (drawn and drawn.params.get("listed")):
        return

    real = stand_in

    def seen(venue: Any, module: Any, environment: Environment) -> Any:
        mock = real(venue, module, environment)
        mock.as_seen = environment is Environment.SANDBOX
        return mock

    for module in (desk, rules, sys.modules[__name__]):
        monkeypatch.setattr(module, "stand_in", seen)


class OnLive(DnseSandbox):
    """This package has no live connector; the shared code of one, for what it does on live."""

    capabilities = replace(DnseSandbox.capabilities, environments=(Environment.LIVE,))
    base_urls = {Environment.LIVE: f"https://{DnseSandbox.hosts[Environment.LIVE][0]}"}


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

    # ---------------------------------------------------- DNO-R1 to DNO-R3

    @READS
    def test_dno_r1_through_the_service_a_read_that_does_not_fit_stores_nothing(
        self, tmp_path: Path, listed: bool
    ) -> None:
        second = SecondRead(stand_in(self.desk, testing, Environment.SANDBOX), listed=listed)

        async def work() -> None:
            async with self._service(tmp_path, second.mock, second.in_front) as service:
                await self._add_account(service)
                await through_the_service_a_read_that_does_not_fit_stores_nothing(
                    self.desk, service, self._target, second, tmp_path, time_decides=True
                )

        asyncio.run(work())

    def test_dno_r3_through_the_service_an_order_is_looked_for_5_minutes(
        self, tmp_path: Path
    ) -> None:
        mock, lost = stand_in(self.desk, testing, Environment.SANDBOX), [False]

        def handle(request: httpx.Request) -> httpx.Response:
            response: httpx.Response = mock.handler(request)
            if lost[0] and self.desk.matches(self.desk.create, request):
                raise httpx.ReadTimeout("no answer", request=request)
            return response

        async def work() -> None:
            async with self._service(tmp_path, mock, handle) as service:
                await self._add_account(service)
                await through_the_service_an_order_is_looked_for_5_minutes(
                    self.desk, service, self._target, mock, lambda on: lost.__setitem__(0, on)
                )

        asyncio.run(work())

    # ---------------------------------------------------- DNO-R4 to DNO-R6, DNO-R9, DNO-R16

    @pytest.mark.parametrize("gives_times", [True, False], ids=["send times", "no send times"])
    @READS
    def test_dno_r4_through_the_service_the_send_time_names_the_order(
        self, tmp_path: Path, listed: bool, gives_times: bool, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        second = SecondRead(stand_in(self.desk, testing, Environment.SANDBOX), listed=listed)
        asyncio.run(
            through_the_service_the_send_time_names_the_order(
                self.desk,
                lambda: self._service(tmp_path, second.mock, second.in_front),
                self._add_account,
                self._sign_in,
                self._target,
                second.mock,
                base,
                monkeypatch,
                gives_times=gives_times,
                decides=True,
            )
        )

    @READS
    def test_dno_r9_through_the_service_a_filled_order_and_a_named_page(
        self, tmp_path: Path, listed: bool, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        second = SecondRead(stand_in(self.desk, testing, Environment.SANDBOX), listed=listed)
        asyncio.run(
            through_the_service_a_filled_order_and_a_named_page(
                self.desk,
                lambda: self._service(tmp_path, second.mock, second.in_front),
                self._add_account,
                self._target,
                second.mock,
                base,
                monkeypatch,
            )
        )

    # -------------------------------------------------------------- DNO-R10, DNO-R12

    @READS
    def test_dno_r12_through_the_service_old_orders_are_asked_once(
        self, tmp_path: Path, listed: bool, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        second = SecondRead(stand_in(self.desk, testing, Environment.SANDBOX), listed=listed)
        tape: list[httpx.Request] = []

        def handle(request: httpx.Request) -> httpx.Response:
            tape.append(request)
            return second.in_front(request)

        asyncio.run(
            through_the_service_old_orders_are_asked_once(
                self.desk,
                lambda: self._service(tmp_path, second.mock, handle),
                self._add_account,
                self._sign_in,
                self._target,
                second.mock,
                tape,
                base,
                monkeypatch,
                tmp_path,
            )
        )

    # -------------------------------------------------------------- DNO-R14 to DNO-R16

    @PROCESSES
    @READS
    def test_dno_r14_through_the_service_the_three_orders(
        self, tmp_path: Path, listed: bool, later: bool, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        second = SecondRead(stand_in(self.desk, testing, Environment.SANDBOX), listed=listed)
        asyncio.run(
            through_the_service_the_three_orders(
                lambda: self._service(tmp_path, second.mock, second.in_front),
                self._add_account,
                self._sign_in,
                self._target,
                second.mock,
                testing.the_three_orders,
                base,
                monkeypatch,
                later=later,
            )
        )


async def _signed_in(cls: type[DnseSandbox] = DnseSandbox) -> Seat:
    (environment,) = cls.capabilities.environments
    seat = Seat(DESKS["dnse"], cls, testing, environment=environment)
    await seat.sign_in()
    return seat


@READS
def test_reads_describe_same_order(listed: bool) -> None:
    async def work() -> None:
        await reads_describe_the_same_order(DESKS["dnse"], await _signed_in(), listed=listed)

    asyncio.run(work())


@READS
def test_dno_r1_each_field_alone_stops_the_read(listed: bool) -> None:
    async def work() -> None:
        await each_field_alone_stops_the_read(DESKS["dnse"], await _signed_in(), listed=listed)

    asyncio.run(work())


def test_dno_r1_an_answer_that_is_no_order_does_not_fit() -> None:
    async def work() -> None:
        await an_answer_that_is_no_order_does_not_fit(DESKS["dnse"], await _signed_in())

    asyncio.run(work())


@pytest.mark.parametrize(
    ("cls", "listed"),
    [(DnseSandbox, True), (DnseSandbox, False), (OnLive, True)],
    ids=["sandbox-executions", "sandbox-detail", "live"],
)
def test_created_date_decides_only_where_checked(
    cls: type[DnseSandbox],
    listed: bool,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The table; and as it is shipped, the time decides on the sandbox alone."""
    assert base._TIME_DECIDES == {Environment.SANDBOX}

    async def work() -> None:
        await the_time_decides_only_where_it_was_checked(
            DESKS["dnse"], await _signed_in(cls), base, monkeypatch, caplog, listed=listed
        )

    asyncio.run(work())


def test_live_time_never_stops_a_read(caplog: pytest.LogCaptureFixture) -> None:
    async def work() -> None:
        seat = await _signed_in(OnLive)
        await a_live_time_never_stops_a_read(DESKS["dnse"], seat, base, caplog)

    asyncio.run(work())


@pytest.mark.parametrize("cls", [DnseSandbox, OnLive], ids=["sandbox", "live"])
def test_dno_r2_one_line_of_six_fields_for_one_read(
    cls: type[DnseSandbox], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def work() -> None:
        seat = await _signed_in(cls)
        await one_line_for_one_read(DESKS["dnse"], seat, base, monkeypatch, caplog)

    asyncio.run(work())


def test_find_order_has_an_upper_time_limit() -> None:
    async def work() -> None:
        await an_order_is_looked_for_5_minutes(DESKS["dnse"], await _signed_in())

    asyncio.run(work())


# ---------------------------------------------------------------- DNO-R4 to DNO-R6

SIDES = pytest.mark.parametrize("cls", [DnseSandbox, OnLive], ids=["sandbox", "live"])


@SIDES
@PROCESSES
def test_an_order_is_named_by_number_day_and_send_time(
    cls: type[DnseSandbox], later: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def work() -> None:
        await an_order_is_named_by_number_day_and_send_time(
            DESKS["dnse"], await _signed_in(cls), base, monkeypatch, later=later
        )

    asyncio.run(work())


@SIDES
@PROCESSES
def test_cancel_uses_the_send_time(
    cls: type[DnseSandbox], later: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def work() -> None:
        await a_cancel_uses_the_send_time(
            DESKS["dnse"], await _signed_in(cls), base, monkeypatch, later=later
        )

    asyncio.run(work())


@SIDES
def test_without_a_time_the_content_decides(
    cls: type[DnseSandbox], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def work() -> None:
        await without_a_time_the_content_decides(
            DESKS["dnse"], await _signed_in(cls), base, monkeypatch, caplog
        )

    asyncio.run(work())


@SIDES
def test_dno_r6_one_line_of_six_fields_for_one_call(
    cls: type[DnseSandbox], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def work() -> None:
        await one_send_time_line_for_one_call(
            DESKS["dnse"], await _signed_in(cls), base, monkeypatch, caplog
        )

    asyncio.run(work())


# ---------------------------------------------------------------- DNO-R7 to DNO-R9


def test_the_check_refuses_what_submit_refuses() -> None:
    async def work() -> None:
        await the_check_refuses_what_submit_refuses(DESKS["dnse"], await _signed_in())

    asyncio.run(work())


def test_dno_r7_every_refusal_of_submit_comes_at_the_check() -> None:
    async def work() -> None:
        await every_refusal_comes_at_the_check(DESKS["dnse"], await _signed_in())

    asyncio.run(work())


def test_submit_uses_only_its_own_check(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        await submit_uses_only_its_own_check(DESKS["dnse"], await _signed_in(), base, monkeypatch)

    asyncio.run(work())


def test_dno_r8_an_order_leaves_after_its_own_check_only(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        await an_order_leaves_after_its_own_check_only(
            DESKS["dnse"], await _signed_in(), base, monkeypatch
        )

    asyncio.run(work())


def test_dno_r8_a_check_changes_no_request() -> None:
    async def work() -> None:
        await a_check_changes_no_request(DESKS["dnse"], await _signed_in())

    asyncio.run(work())


def test_a_cancel_follows_its_check(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        await a_cancel_follows_its_check(DESKS["dnse"], await _signed_in(), base, monkeypatch)

    asyncio.run(work())


def test_dno_r9_a_cancel_leaves_after_its_own_check_only(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        await a_cancel_leaves_after_its_own_check_only(
            DESKS["dnse"], await _signed_in(), base, monkeypatch
        )

    asyncio.run(work())


def test_a_caller_that_checks_first_stores_no_refused_order() -> None:
    async def work() -> None:
        await a_caller_that_checks_first_stores_no_refused_order(DESKS["dnse"], await _signed_in())

    asyncio.run(work())


# --------------------------------------------------------------- DNO-R10 to DNO-R13


@READS
def test_old_orders_cost_no_requests(listed: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        seat = await _signed_in()
        await old_orders_cost_no_requests(DESKS["dnse"], seat, base, monkeypatch, listed=listed)

    asyncio.run(work())


@READS
def test_the_fills_are_those_of_a_full_read(listed: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        seat = await _signed_in()
        await the_fills_are_those_of_a_full_read(
            DESKS["dnse"], seat, base, monkeypatch, listed=listed
        )

    asyncio.run(work())


@READS
def test_only_a_settled_order_is_kept(listed: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        seat = await _signed_in()
        await only_a_settled_order_is_kept(DESKS["dnse"], seat, base, monkeypatch, listed=listed)

    asyncio.run(work())


@READS
def test_dno_r11_an_order_is_kept_by_its_examples(
    listed: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def work() -> None:
        seat = await _signed_in()
        await an_order_is_kept_by_its_examples(
            DESKS["dnse"], seat, base, monkeypatch, listed=listed
        )

    asyncio.run(work())


def test_dno_r10_the_name_is_worked_out_at_each_read(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        await the_name_is_worked_out_at_each_read(
            DESKS["dnse"], await _signed_in(), base, monkeypatch
        )

    asyncio.run(work())


def test_dno_r10_two_accounts_never_share_an_order(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        await two_accounts_never_share_an_order(await _signed_in(), base, monkeypatch)

    asyncio.run(work())


@READS
def test_dno_r10_two_reads_at_the_same_time(listed: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        await two_reads_at_the_same_time(await _signed_in(), base, monkeypatch, listed=listed)

    asyncio.run(work())


def test_the_order_list_is_read_to_its_end(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        await the_order_list_is_read_to_its_end(
            DESKS["dnse"], await _signed_in(), base, monkeypatch
        )

    asyncio.run(work())


# --------------------------------------------------------------- DNO-R14 to DNO-R19


@READS
def test_a_page_is_complete_up_to_its_cursor(
    listed: bool, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def work() -> None:
        await a_page_is_complete_up_to_its_cursor(
            DESKS["dnse"], await _signed_in(), base, monkeypatch, caplog, listed=listed
        )

    asyncio.run(work())


@pytest.mark.parametrize(
    ("cls", "listed"),
    [(DnseSandbox, True), (DnseSandbox, False), (OnLive, True)],
    ids=["executions", "detail", "live"],
)
def test_an_order_is_waited_for_at_most_two_minutes(
    cls: type[DnseSandbox],
    listed: bool,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def work() -> None:
        await an_order_is_waited_for_at_most_two_minutes(
            await _signed_in(cls), base, monkeypatch, caplog, listed=listed
        )

    asyncio.run(work())


@READS
def test_a_later_fill_is_booked_once(listed: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        await a_later_fill_is_booked_once(await _signed_in(), base, monkeypatch, listed=listed)

    asyncio.run(work())


@READS
def test_only_the_fills_wait(listed: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    asyncio.run(only_the_fills_wait(DESKS["dnse"], _signed_in, monkeypatch, listed=listed))


def test_the_detail_and_the_list_name_one_quantity(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        await the_detail_and_the_list_name_one_quantity(await _signed_in(), base, monkeypatch)

    asyncio.run(work())


def test_an_open_order_gives_what_the_list_names(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def work() -> None:
        await an_open_order_gives_what_the_list_names(await _signed_in(), base, monkeypatch, caplog)

    asyncio.run(work())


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


def test_every_test_on_the_form_of_the_document_is_here() -> None:
    assert set(DOCUMENT) <= {*dir(TestSandboxRules), *globals()}


# --------------------------------------------------------------- DNO-R20


@pytest.mark.parametrize("shipped", [False, True], ids=["no profile", "profiles of other steps"])
def test_dno_r20_an_order_without_market_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shipped: bool
) -> None:
    asyncio.run(
        testing.an_order_without_market_data(DnseSandbox, monkeypatch, tmp_path, shipped=shipped)
    )


# --------------------------------------------------------------- DNO-R21


def test_dno_r21_an_unknown_price_can_be_settled(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        seats = await _signed_in(), await _signed_in(OnLive)
        await an_unknown_price_can_be_settled(DESKS["dnse"], seats, base, monkeypatch)

    asyncio.run(work())


@pytest.mark.parametrize("fault", FAULTS_OF_AN_UNKNOWN_PRICE)
def test_dno_r21_the_property_notices_a_planted_fault(
    fault: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def work() -> None:
        seats = await _signed_in(), await _signed_in(OnLive)
        plant(base, monkeypatch, fault)
        with pytest.raises(AssertionError):
            await an_unknown_price_can_be_settled(DESKS["dnse"], seats, base, monkeypatch)

    asyncio.run(work())


def test_dno_r21_an_order_without_a_price_by_its_examples(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        await an_order_without_a_price_by_its_examples(await _signed_in(), base, monkeypatch)

    asyncio.run(work())


def test_dno_r21_an_order_without_a_price_is_asked_for_on_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def work() -> None:
        seat = await _signed_in(OnLive)
        await an_order_without_a_price_is_asked_for_on_live(seat, base, monkeypatch)

    asyncio.run(work())


@SIDES
def test_dno_r21_an_execution_without_a_price_is_asked_for(
    cls: type[DnseSandbox], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def work() -> None:
        await an_execution_without_a_price_is_asked_for(await _signed_in(cls), base, monkeypatch)

    asyncio.run(work())


def test_dno_r21_a_price_of_0_in_the_detail_is_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    async def work() -> None:
        await a_price_of_0_in_the_detail_is_asked_for(await _signed_in(), base, monkeypatch)

    asyncio.run(work())


def test_dno_r21_a_price_that_only_the_list_names_is_asked_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def work() -> None:
        await a_price_that_only_the_list_names_is_asked_for(await _signed_in(), base, monkeypatch)

    asyncio.run(work())


@PROCESSES
def test_dno_r21_a_price_that_is_named_later_is_read(
    later: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def work() -> None:
        seat = await _signed_in()
        await a_price_that_is_named_later_is_read(seat, base, monkeypatch, later=later)

    asyncio.run(work())
