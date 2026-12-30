# ruff: noqa: S101  # a pytest module: asserts and fake test values
"""The account number and the symbols as fields of an SSI account.

The core's connector service builds a connector from the stored fields only, so the tests that go
through it set no ``options``. Every request goes to ``SsiMock``; the account number is made up.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from vector_trading.connectors.credentials import AccountDocument, PendingStep
from vector_trading.connectors.errors import (
    AuthRequired,
    ChallengeExpired,
    ConnectorConfigError,
    ConnectorError,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderRequest,
    OrderType,
    Side,
)
from vector_trading.connectors.service import ConnectorService

from .client import SsiConnector
from .testing import (
    AUTH_CODE,
    CONSUMER_ID,
    CONSUMER_SECRET,
    KEY_TEXT,
    SsiMock,
    make_connector,
    run,
)

NUMBER = "ACC-TEST-1"
SYMBOLS = "SSI:hose,PVS:hnx"
KEYS = {"consumer_id": CONSUMER_ID, "consumer_secret": CONSUMER_SECRET, "private_key": KEY_TEXT}
FIELDS = {**KEYS, "account_no": NUMBER, "symbols": SYMBOLS}
CODE = {"method": "Smart OTP", "code": AUTH_CODE}
TARGET = "ssi:main"

BAD_SYMBOLS = (
    "SSI",
    "SSI:nyse",
    "SSI:hose,",
    "SSI:hose,SSI:hnx",
    "SSI:hose;PVS:hnx",
    "NaN",
    "Infinity",
    "-1",
    "-SSI:hose",
    "SSI:hose,buy everything",
)
BAD_NUMBERS = (
    "NaN",
    "nan",
    "Infinity",
    "-Infinity",
    "-1",
    "-0901351",
    "+1",
    "1.5",
    "my account",
    "account",
    "   ",
    "ACC TEST 1",
    "ACC-TEST-1\nX",
    "ACC-TEST-1&account=2",
    "\uff11\uff12\uff13",
    "9" * 33,
)


class Venue:
    """``SsiMock`` with the account ``NUMBER`` and every request on ``tape``."""

    def __init__(self) -> None:
        self.mock = SsiMock()
        self.mock.account_no = NUMBER
        self.tape: list[httpx.Request] = []
        #: Answers a request in place of the mock; ``None`` leaves it to the mock.
        self.answer: Callable[[httpx.Request], httpx.Response | None] = lambda _request: None

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.tape.append(request)
        return self.answer(request) or self.mock.handler(request)

    @property
    def accounts(self) -> set[str]:
        """Each account number that a query named."""
        return {r.url.params["account"] for r in self.tape if "account" in r.url.params}

    def service(self, home: Path) -> ConnectorService:
        """The core's service as a new process has it, with the released class and no options."""
        return ConnectorService(
            home,
            clock=self.mock.clock,
            connectors={"ssi": SsiConnector},
            demo_transport=httpx.MockTransport(self.handler),
            order_proof=lambda _id, _cls: None,
        )

    def connector(
        self, fields: dict[str, str], options: dict[str, str] | None = None
    ) -> SsiConnector:
        config = ConnectorConfig("ssi", "main", Environment.LIVE, fields, options or {})
        http = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        return SsiConnector(config, http=http, clock=self.mock.clock)


def stored(service: ConnectorService) -> AccountDocument:
    document = service.store.load("ssi", "main")
    assert document is not None
    return document


def file_of(service: ConnectorService) -> bytes:
    """The stored account, byte for byte."""
    path: Path = service.store.path("ssi", "main")  # type: ignore[attr-defined]
    return path.read_bytes()


def account_from_before(service: ConnectorService, venue: Venue) -> AccountDocument:
    """An account as 0.2.5 left it: the three keys, signed in, with caps, enabled."""
    service.add_account(
        TARGET,
        environment="LIVE",
        fields=KEYS,
        max_order_value="10000000",
        max_orders_per_day=3,
        caps_currency="VND",
    )
    document = replace(
        stored(service),
        live_enabled=True,
        authenticated_at=venue.mock.clock(),
        session={"expires_at": None, "method": "challenge", "step_id": "challenge"},
    )
    service.store.save(document)
    venue.mock._saved_code = True
    return document


def says_it_is_missing(error: ConnectorError) -> None:
    """The message for an account from before: what is missing, that nothing is lost, what to do."""
    text = str(error)
    assert "account number" in text
    assert "symbols" in text
    assert "kept" in text
    step = error.details["step"]
    assert step["id"] == "credentials"
    assert [field["name"] for field in step["fields"]] == ["account_no", "symbols"]
    assert "kept" in step["hint"]


# ---------------------------------------------------------------------- the first sign-in step


def test_the_first_step_asks_for_both_as_fields_that_are_no_secrets() -> None:
    step = SsiConnector.auth_steps[0]
    assert step.fields == SsiConnector.fields
    asked = {field.name: field for field in step.fields}
    assert list(asked) == ["consumer_id", "consumer_secret", "private_key", "account_no", "symbols"]
    assert (asked["account_no"].required, asked["account_no"].secret) == (True, False)
    assert (asked["symbols"].required, asked["symbols"].secret) == (False, False)
    assert "SSI:hose,PVS:hnx" in f"{asked['symbols'].help} {asked['symbols'].placeholder}"


def test_a_sign_in_without_the_account_number_names_it_and_sends_nothing(tmp_path: Path) -> None:
    venue = Venue()

    async def body() -> None:
        connector = venue.connector({})
        await connector.connect()
        with pytest.raises(ConnectorConfigError) as caught:
            await connector.auth(dict(KEYS))
        assert caught.value.field == "account_no"
        async with venue.service(tmp_path) as service:
            service.add_account(TARGET, environment="LIVE")
            with pytest.raises(ConnectorConfigError) as caught:
                await service.auth(TARGET, KEYS)
            assert caught.value.field == "account_no"
            assert stored(service).fields == {}

    run(body())
    assert venue.tape == []


# ---------------------------------------------------------------------- through the core's service


def test_an_account_added_in_vth_reads_balance_positions_and_instruments(tmp_path: Path) -> None:
    """No ``options`` anywhere: the core stores the fields, and a new process reads them."""
    venue = Venue()

    async def read(service: ConnectorService) -> None:
        snapshot = await service.account_snapshot(TARGET)
        assert snapshot["currency"] == "VND"
        assert Decimal(snapshot["cash"]) > 0
        assert snapshot["positions"]
        listed = await service.instruments(TARGET)
        assert [(item["symbol"], item["market"]) for item in listed] == [
            ("PVS", "hnx"),
            ("SSI", "hose"),
        ]
        assert await service.open_orders(TARGET) == []

    async def body() -> None:
        async with venue.service(tmp_path) as service:
            service.add_account(TARGET, environment="LIVE")
            said = await service.auth(TARGET, FIELDS)
            assert said["step"]["id"] == "challenge"
            said = await service.auth(TARGET, CODE)
            assert said["authenticated"]
            assert stored(service).fields == FIELDS
            await read(service)
        async with venue.service(tmp_path) as service:
            await read(service)
            checks = {row["name"]: row for row in await service.doctor(TARGET)}
            for name in ("fields", "account", "permissions"):
                assert checks[name]["ok"], checks[name]

    run(body())
    assert venue.accounts == {NUMBER}
    assert {request.url.host for request in venue.tape} == {"fc-tradeapi.ssi.com.vn"}


def test_the_fields_given_when_the_account_is_added_are_used(tmp_path: Path) -> None:
    venue = Venue()

    async def body() -> None:
        async with venue.service(tmp_path) as service:
            service.add_account(TARGET, environment="LIVE", fields=FIELDS)
            assert (await service.auth(TARGET))["step"]["id"] == "challenge"
            assert (await service.auth(TARGET, CODE))["authenticated"]
            assert (await service.account_snapshot(TARGET))["positions"]

    run(body())
    assert venue.accounts == {NUMBER}


# ---------------------------------------------------------------------- fields, then options


def test_the_fields_win_over_the_options() -> None:
    venue = Venue()

    async def body() -> None:
        options = {"account_no": "ACC-TEST-2", "symbols": "ACB:upcom"}
        connector = venue.connector(FIELDS, options)
        await connector.connect()
        await connector.auth(dict(KEYS))
        await connector.auth(dict(CODE))
        await connector.account()
        await connector.open_orders()
        assert [item.symbol for item in await connector.instruments()] == ["SSI", "PVS"]

    run(body())
    assert venue.accounts == {NUMBER}


def test_the_fields_of_the_sign_in_win_over_the_options() -> None:
    venue = Venue()

    async def body() -> None:
        options = {"account_no": "ACC-TEST-2", "symbols": "ACB:upcom"}
        connector = venue.connector({}, options)
        await connector.connect()
        await connector.auth(dict(FIELDS))
        await connector.auth(dict(CODE))
        await connector.account()
        assert [item.symbol for item in await connector.instruments()] == ["SSI", "PVS"]

    run(body())
    assert venue.accounts == {NUMBER}


def test_a_caller_that_sets_the_options_sees_no_change() -> None:
    """The keys alone sign it in, and a value that a field would refuse is still taken."""
    connector, mock = make_connector()
    assert connector.config.options["account_no"] == mock.account_no == "ACCOUNT-PLACEHOLDER"

    async def body() -> None:
        await connector.connect()
        step = await connector.auth(dict(KEYS))
        assert step is not None
        assert step.id == "challenge"
        assert await connector.auth(dict(CODE)) is None
        assert (await connector.account()).currency == "VND"
        assert [item.symbol for item in await connector.instruments()] == ["SSI", "PVS", "ACB"]

    run(body())


def test_the_fields_send_the_same_requests_as_the_options() -> None:
    """Method, address, headers and body of each request, the signed order and cancel included."""

    async def sent(fields: dict[str, str], options: dict[str, str]) -> list[object]:
        venue = Venue()
        connector = venue.connector(fields, options)
        await connector.connect()
        await connector.auth(dict(KEYS))
        await connector.auth(dict(CODE))
        await connector.doctor()
        await connector.account()
        await connector.submit(order("same-1"))
        await connector.open_orders()
        await connector.fills_since(None)
        await connector.cancel("same-1")
        return [(r.method, str(r.url), r.headers.raw, r.content) for r in venue.tape]

    async def body() -> None:
        by_fields = await sent(FIELDS, {})
        assert by_fields == await sent(KEYS, {"account_no": NUMBER, "symbols": SYMBOLS})
        assert len(by_fields) == 11

    run(body())


def test_a_caller_with_the_symbols_option_alone_signs_in_and_lists_them() -> None:
    connector, _ = make_connector(options={"symbols": "ACB:upcom"})

    async def body() -> None:
        await connector.connect()
        await connector.auth(dict(KEYS))
        assert await connector.auth(dict(CODE)) is None
        assert await connector.refresh()
        assert [item.symbol for item in await connector.instruments()] == ["ACB"]
        with pytest.raises(ConnectorConfigError) as caught:
            await connector.account()
        assert caught.value.field == "account_no"

    run(body())


# ---------------------------------------------------------------------- values that are refused


@pytest.mark.parametrize(
    ("field", "value"),
    [
        *(("symbols", value) for value in BAD_SYMBOLS),
        *(("account_no", value) for value in BAD_NUMBERS),
    ],
)
def test_a_wrong_value_is_refused_with_its_field_and_no_request(
    field: str, value: str, tmp_path: Path
) -> None:
    venue = Venue()

    async def body() -> None:
        async with venue.service(tmp_path) as service:
            with pytest.raises(ConnectorConfigError) as caught:
                service.add_account(TARGET, environment="LIVE", fields={**FIELDS, field: value})
            assert caught.value.field == field
            assert service.store.load("ssi", "main") is None

            service.add_account(TARGET, environment="LIVE")
            before = file_of(service)
            with pytest.raises(ConnectorConfigError) as caught:
                await service.auth(TARGET, {**FIELDS, field: value})
            assert caught.value.field == field
            assert f"'{field}'" in str(caught.value)
            assert file_of(service) == before

    run(body())
    assert venue.tape == []


def test_a_wrong_symbol_list_names_the_entry_and_repeats_no_value() -> None:
    connector = Venue().connector({})

    async def body() -> None:
        await connector.connect()
        with pytest.raises(ConnectorConfigError, match="entry 2") as caught:
            await connector.auth({**FIELDS, "symbols": f"SSI:hose,{CONSUMER_SECRET}"})
        assert CONSUMER_SECRET not in str(caught.value.to_dict())
        with pytest.raises(ConnectorConfigError) as caught:
            await connector.auth({**FIELDS, "account_no": f"x {CONSUMER_SECRET}"})
        assert CONSUMER_SECRET not in str(caught.value.to_dict())

    run(body())


# ---------------------------------------------------------------------- an account from before


def test_an_account_from_before_says_what_is_missing_and_keeps_every_value(tmp_path: Path) -> None:
    venue = Venue()

    async def body() -> None:
        async with venue.service(tmp_path) as service:
            before = account_from_before(service, venue)
        async with venue.service(tmp_path) as service:
            written = file_of(service)
            for read in (service.account_snapshot, service.open_orders, service.instruments):
                with pytest.raises(AuthRequired) as caught:
                    await read(TARGET)
                says_it_is_missing(caught.value)
            assert file_of(service) == written
            assert stored(service) == before
            assert venue.tape == []

            # The sign-in with nothing typed asks for the two fields and sends nothing.
            said = await service.auth(TARGET)
            assert not said["authenticated"]
            assert [f["name"] for f in said["step"]["fields"]] == ["account_no", "symbols"]
            assert "kept" in said["step"]["hint"]
            assert stored(service).fields == KEYS
            assert venue.tape == []

        # A new process, as each vth command is one, takes the two values and nothing else.
        async with venue.service(tmp_path) as service:
            said = await service.auth(TARGET, {"account_no": NUMBER, "symbols": SYMBOLS})
            assert said["step"]["id"] == "challenge"
            assert (await service.auth(TARGET, CODE))["authenticated"]
            assert (await service.account_snapshot(TARGET))["positions"]
            after = stored(service)
        assert after.fields == {**KEYS, "account_no": NUMBER, "symbols": SYMBOLS}
        kept = ("created_at", "live_enabled", "max_order_value", "max_orders_per_day")
        for name in (*kept, "max_notional_per_day", "caps_currency", "environment"):
            assert getattr(after, name) == getattr(before, name), name

        # It is asked once: the next process reads at once.
        async with venue.service(tmp_path) as service:
            assert (await service.account_snapshot(TARGET))["positions"]

    run(body())
    assert venue.accounts == {NUMBER}


def test_the_symbols_alone_do_not_replace_the_account_number(tmp_path: Path) -> None:
    """Nor is a new key, which SSI did not check, stored in place of the old one."""
    venue = Venue()

    async def body() -> None:
        async with venue.service(tmp_path) as service:
            account_from_before(service, venue)
            written = file_of(service)
            for typed in ({"symbols": SYMBOLS}, {"consumer_secret": "another"}):
                with pytest.raises(ConnectorConfigError) as caught:
                    await service.auth(TARGET, typed)
                assert caught.value.field == "account_no"
                assert file_of(service) == written

    run(body())
    assert venue.tape == []


@pytest.mark.parametrize("enabled", [True, False])
def test_the_two_fields_give_no_right_to_order(enabled: bool, tmp_path: Path) -> None:
    """The order leaves only from an account that a person enabled, once, for the typed number."""
    venue = Venue()

    async def body() -> None:
        async with venue.service(tmp_path) as service:
            document = account_from_before(service, venue)
            service.store.save(replace(document, live_enabled=enabled))
            await service.auth(TARGET, {"account_no": NUMBER, "symbols": SYMBOLS})
            await service.auth(TARGET, CODE)
            assert stored(service).live_enabled is enabled
            if enabled:
                await service.submit(TARGET, order("after-1"), dry_run=False)
                assert venue.mock.last_order_body is not None
                assert venue.mock.last_order_body["account"] == NUMBER
            else:
                with pytest.raises(ConnectorError) as caught:
                    await service.submit(TARGET, order("after-1"), dry_run=False)
                assert caught.value.details["guard"] == "live_enabled"

    run(body())
    assert venue.mock.writes == int(enabled)


def test_an_account_from_before_sends_no_order_and_no_cancel(tmp_path: Path) -> None:
    venue = Venue()

    async def body() -> None:
        async with venue.service(tmp_path) as service:
            account_from_before(service, venue)
            with pytest.raises(ConnectorError):
                await service.submit(TARGET, order("before-1"), dry_run=False)
            with pytest.raises(ConnectorError):
                await service.cancel(TARGET, "before-1")

    run(body())
    assert venue.tape == []


def test_a_sign_in_that_the_update_cut_in_two_starts_again(tmp_path: Path) -> None:
    """0.2.5 left the account at the code: the code is not sent, and every value is kept."""
    venue = Venue()

    async def body() -> None:
        async with venue.service(tmp_path) as service:
            document = account_from_before(service, venue)
            waiting = PendingStep("challenge", started_at=venue.mock.clock(), expires_at=None)
            service.store.save(replace(document, pending=waiting, authenticated_at=None))
        async with venue.service(tmp_path) as service:
            with pytest.raises(ChallengeExpired, match="account number"):
                await service.auth(TARGET, CODE)
            assert stored(service).pending is None
            assert stored(service).fields == KEYS
            assert venue.tape == []
            said = await service.auth(TARGET, {"account_no": NUMBER, "symbols": SYMBOLS})
            assert said["step"]["id"] == "challenge"

    run(body())


def test_doctor_says_that_the_account_number_is_missing(tmp_path: Path) -> None:
    venue = Venue()

    async def body() -> None:
        async with venue.service(tmp_path) as service:
            account_from_before(service, venue)
            checks = {row["name"]: row for row in await service.doctor(TARGET)}
        assert not checks["fields"]["ok"]
        assert "account_no" in checks["fields"]["detail"]
        assert not checks["account"]["ok"]
        assert "account number" in checks["account"]["fix"]

    run(body())


# ---------------------------------------------------------------------- another account number


def order(order_id: str) -> OrderRequest:
    return OrderRequest(
        client_order_id=order_id,
        symbol="SSI",
        side=Side.BUY,
        type=OrderType.LIMIT,
        qty=Decimal("100"),
        limit_price=Decimal("100000"),
    )


def test_a_failed_sign_in_does_not_change_the_account_that_is_read() -> None:
    venue = Venue()

    async def body() -> None:
        connector = venue.connector(FIELDS)
        await connector.connect()
        await connector.auth(dict(KEYS))
        await connector.auth(dict(CODE))
        connector.reset_pending()
        venue.mock.inject("unavailable")
        with pytest.raises(VenueUnavailable):
            await connector.auth({**FIELDS, "account_no": "ACC-TEST-2", "symbols": "ACB:upcom"})
        assert await connector.refresh()
        assert (await connector.account()).currency == "VND"
        assert [item.symbol for item in await connector.instruments()] == ["SSI", "PVS"]

    run(body())
    assert venue.accounts == {NUMBER}


def test_another_account_number_starts_with_no_order_of_the_first() -> None:
    """A cancel by the id of an order of the first account reaches no order of the second."""
    venue = Venue()

    async def body() -> None:
        connector = venue.connector(FIELDS)
        await connector.connect()
        await connector.auth(dict(KEYS))
        await connector.auth(dict(CODE))
        await connector.submit(order("first-1"))
        connector.reset_pending()
        venue.mock.account_no = "ACC-TEST-2"
        await connector.auth({**FIELDS, "account_no": "ACC-TEST-2"})
        await connector.auth(dict(CODE))
        assert [state.client_order_id for state in await connector.open_orders()] == ["ORDER-0001"]
        writes = venue.mock.writes
        with pytest.raises(ConnectorError):
            await connector.cancel("first-1")
        assert venue.mock.writes == writes

    run(body())


# ---------------------------------------------------------------------- a venue that answers badly


def _hangs(_request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("no answer")


def _is_no_json(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=b"<html>\x00")


def _has_no_data(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"message": "Success", "status": 200, "data": [None]})


def test_a_venue_message_never_shows_the_account_number() -> None:
    """Neither the stored one nor the one that was typed at the sign-in."""
    venue = Venue()
    text = {"message": f"ORD025: {NUMBER} is not opened", "status": 400, "data": None}

    async def body() -> None:
        for fields, typed in ((FIELDS, KEYS), ({}, FIELDS)):
            venue.answer = lambda _request: None
            connector = venue.connector(fields)
            await connector.connect()
            await connector.auth(dict(typed))
            await connector.auth(dict(CODE))
            venue.answer = lambda _request: httpx.Response(200, json=text)
            with pytest.raises(ConnectorConfigError) as caught:
                await connector.account()
            shown = str(caught.value.to_dict())
            assert NUMBER not in shown
            assert "***" in shown

    run(body())


@pytest.mark.parametrize("answer", [_hangs, _is_no_json, _has_no_data])
@pytest.mark.parametrize("path", ["cashAcctBal", "stockPosition"])
def test_one_bad_answer_leaves_the_other_reads(
    path: str, answer: Callable[[httpx.Request], httpx.Response], tmp_path: Path
) -> None:
    venue = Venue()

    async def body() -> None:
        async with venue.service(tmp_path) as service:
            service.add_account(TARGET, environment="LIVE", fields=FIELDS)
            await service.auth(TARGET)
            await service.auth(TARGET, CODE)
            venue.answer = lambda r: answer(r) if r.url.path.endswith(path) else None
            with pytest.raises(VenueUnavailable):
                await service.account_snapshot(TARGET)
            assert await service.open_orders(TARGET) == []
            assert len(await service.instruments(TARGET)) == 2
            venue.answer = lambda _request: None
            assert (await service.account_snapshot(TARGET))["positions"]

    run(body())


def test_a_read_that_never_ends_holds_up_no_other_read(tmp_path: Path) -> None:
    venue, asked, free = Venue(), asyncio.Event(), asyncio.Event()

    async def slow(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("cashAcctBal"):
            asked.set()
            await free.wait()
        return venue.handler(request)

    async def body() -> None:
        async with ConnectorService(
            tmp_path,
            clock=venue.mock.clock,
            connectors={"ssi": SsiConnector},
            demo_transport=httpx.MockTransport(slow),
            order_proof=lambda _id, _cls: None,
        ) as service:
            service.add_account(TARGET, environment="LIVE", fields=FIELDS)
            await service.auth(TARGET)
            await service.auth(TARGET, CODE)
            hanging = asyncio.create_task(service.account_snapshot(TARGET))
            await asyncio.wait_for(asked.wait(), 5)
            assert len(await asyncio.wait_for(service.instruments(TARGET), 5)) == 2
            assert await asyncio.wait_for(service.open_orders(TARGET), 5) == []
            assert not hanging.done()
            free.set()
            assert (await asyncio.wait_for(hanging, 5))["positions"]

    run(body())


def test_a_list_of_1000_symbols_is_read(tmp_path: Path) -> None:
    venue = Venue()
    names = [f"S{number:04d}" for number in range(1000)]
    many = {**FIELDS, "symbols": ", ".join(f"{name.lower()}:HOSE" for name in names)}

    async def body() -> None:
        async with venue.service(tmp_path) as service:
            service.add_account(TARGET, environment="LIVE", fields=many)
            await service.auth(TARGET)
            await service.auth(TARGET, CODE)
            assert [item["symbol"] for item in await service.instruments(TARGET)] == names
            assert (await service.account_snapshot(TARGET))["positions"]
            assert await service.open_orders(TARGET) == []
        async with venue.service(tmp_path / "wrong") as service:
            service.add_account(TARGET, environment="LIVE")
            with pytest.raises(ConnectorConfigError, match=re.escape("entry 1001")):
                await service.auth(TARGET, {**many, "symbols": many["symbols"] + ",S0000:hose"})

    run(body())
    assert venue.accounts == {NUMBER}
