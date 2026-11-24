# ruff: noqa: PT018, S101, S105  # a pytest module: asserts and placeholders
"""DNSE venue tests: signing, the two-step OTP auth, the token, bands, account and doctor.

Everything replays ``fixtures/`` through ``httpx.MockTransport``; nothing opens a socket and no
test is marked ``network``. The contract case in ``testing.py`` is run by
``tests/test_contract.py`` through the single ``cn`` entry point.
"""

from __future__ import annotations

import ast
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
from collections.abc import Awaitable, Callable, Coroutine, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import quote

import httpx
import pytest
from vector_trading.connectors.errors import (  # type: ignore[import-untyped, unused-ignore]
    AccountHalted,
    AuthFailed,
    AuthRequired,
    ConnectorConfigError,
    ConnectorError,
    ConstraintViolation,
    OrderRejected,
    UnknownOrderState,
)
from vector_trading.connectors.models import (  # type: ignore[import-untyped, unused-ignore]
    AuthKind,
    ConnectorConfig,
    Environment,
    FieldKind,
    OrderRequest,
    OrderStatus,
    OrderType,
    Side,
    TimeInForce,
)

from . import CONNECTOR
from .client import (
    API_VERSION,
    PRODUCTION_HOST,
    SANDBOX_HOST,
    TOKEN_TTL,
    DnseConnector,
    sign,
)
from .models import Band, dec, loads, order_state, parse_time, position
from .testing import (
    ACCOUNT_NO,
    API_KEY,
    API_SECRET,
    MARKER,
    OTP_CODE,
    TOKEN,
    DnseMock,
    fixture,
)

T = TypeVar("T")
CREDS: dict[str, str] = {"api_key": API_KEY, "api_secret": API_SECRET}
ANSWER: dict[str, str] = {"otp_type": "email_otp", "passcode": OTP_CODE}
PRICE = Decimal("1000000")
_RFC1123 = re.compile(r"^[A-Z][a-z]{2}, \d{2} [A-Z][a-z]{2} \d{4} \d{2}:\d{2}:\d{2} GMT$")
_FORBIDDEN = {"requests", "pandas", "numpy"}


def run(coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


async def raises(awaitable: Awaitable[Any], error: type[ConnectorError]) -> ConnectorError:
    try:
        await awaitable
    except error as exc:
        return exc
    raise AssertionError(f"expected {error.__name__}")


async def login(connector: DnseConnector, *, send_email: bool = False) -> None:
    """Walk credentials and the otp step; ``send_email`` exercises the separate OTP send."""
    await connector.connect()
    step = await connector.auth(CREDS)
    assert step is not None and step.id == "otp"
    if send_email:
        sent = await connector.auth({"otp_type": "email_otp"})
        assert sent is not None and sent.id == "otp"
    done = await connector.auth(dict(ANSWER))
    assert done is None and connector.authenticated


def limit(
    client_id: str = "order-1",
    *,
    symbol: str = "ACB",
    price: Decimal = PRICE,
    qty: Decimal = Decimal("100"),
    **changes: Any,
) -> OrderRequest:
    base = OrderRequest(
        client_order_id=client_id,
        symbol=symbol,
        side=Side.BUY,
        type=OrderType.LIMIT,
        qty=qty,
        limit_price=price,
    )
    return replace(base, **changes)


@pytest.fixture
def opener() -> Iterator[Callable[..., DnseConnector]]:
    """Build connectors over one mock, closing every injected HTTP client at teardown."""
    clients: list[httpx.AsyncClient] = []

    def open_connector(
        mock: DnseMock,
        *,
        environment: Environment = Environment.SANDBOX,
        fields: dict[str, str] | None = None,
        options: dict[str, str] | None = None,
        base_url: str | None = None,
    ) -> DnseConnector:
        config = ConnectorConfig(
            connector_id="dnse",
            account="main",
            environment=environment,
            fields=dict(CREDS) if fields is None else dict(fields),
            options={} if options is None else dict(options),
            base_url=base_url,
        )
        base = base_url or DnseConnector.base_urls[environment]
        http = httpx.AsyncClient(base_url=base, transport=httpx.MockTransport(mock.handler))
        clients.append(http)
        return DnseConnector(config, http=http, clock=mock.clock)

    yield open_connector
    for client in clients:
        asyncio.run(client.aclose())


# ---------------------------------------------------------------------- descriptors and packaging


def test_connector_is_the_class_and_declares_the_two_factor_plan() -> None:
    assert CONNECTOR is DnseConnector
    assert DnseConnector.id == "dnse"
    assert [field.name for field in DnseConnector.fields] == ["api_key", "api_secret"]
    assert [field.kind for field in DnseConnector.fields] == [
        FieldKind.TEXT,
        FieldKind.SECRET,
    ]
    assert [step.kind for step in DnseConnector.auth_steps] == [
        AuthKind.CREDENTIALS,
        AuthKind.CHALLENGE,
        AuthKind.COMPLETE,
    ]
    otp = DnseConnector.auth_steps[1]
    assert otp.id == "otp"
    assert [field.name for field in otp.fields] == ["otp_type", "passcode"]
    assert otp.fields[0].kind is FieldKind.SELECT
    assert otp.fields[0].options == ("email_otp", "smart_otp")
    assert otp.fields[1].kind is FieldKind.OTP
    assert otp.fields[1].pattern == "^[0-9]{6}$"
    assert otp.fields[1].required is False
    capabilities = DnseConnector.capabilities
    assert capabilities.markets == ("hose", "hnx", "upcom")
    assert capabilities.order_types == (OrderType.LIMIT,)
    assert capabilities.tifs == (TimeInForce.DAY,)
    assert capabilities.environments == (Environment.SANDBOX, Environment.LIVE)
    assert capabilities.supports_cancel is True
    assert capabilities.supports_partial_fill is True
    assert capabilities.instrument_source == "venue"
    assert DnseConnector.hosts == {
        Environment.SANDBOX: (SANDBOX_HOST,),
        Environment.LIVE: (PRODUCTION_HOST,),
    }
    assert DnseConnector.sandbox_headers == {}


def test_package_imports_httpx_only_and_no_other_venue() -> None:
    root = Path(__file__).parent
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "print"
            ):
                raise AssertionError(f"print() in {path}")
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module]
            for name in names:
                assert name.split(".")[0] not in _FORBIDDEN, f"{name} imported in {path}"
                if name.startswith("vector_trading_connectors."):
                    assert name.startswith("vector_trading_connectors.dnse"), f"{name} in {path}"


# ---------------------------------------------------------------------- signing and hosts


def test_signature_matches_the_vendor_sdk_rule() -> None:
    secret = "PLACEHOLDER-SECRET"
    date = "Wed, 18 Mar 2026 16:14:37 GMT"
    nonce = "0123456789abcdef0123456789abcdef"
    message = f"(request-target): get /accounts\nx-aux-date: {date}\nnonce: {nonce}"
    digest = hmac.new(secret.encode(), message.encode(), hashlib.sha256).digest()
    expected = quote(base64.b64encode(digest).decode(), safe="")
    assert sign(secret, "GET", "/accounts", date, nonce) == expected


def test_signed_request_carries_the_documented_headers(
    opener: Callable[..., DnseConnector],
) -> None:
    mock = DnseMock()
    connector = opener(mock)

    run(login(connector, send_email=True))

    accounts = next(request for request in mock.requests if request.path == "/accounts")
    assert accounts.key == API_KEY
    assert accounts.date is not None and _RFC1123.fullmatch(accounts.date)
    assert accounts.date.endswith("GMT")
    assert accounts.version == API_VERSION
    fields = accounts.signature_fields
    assert fields["key"] == API_KEY
    assert fields["algorithm"] == "hmac-sha256"
    assert fields["headers"] == "(request-target) x-aux-date"
    assert fields["nonce"]
    expected = sign(API_SECRET, "GET", "/accounts", accounts.date, fields["nonce"])
    assert hmac.compare_digest(fields["signature"], expected)

    token_request = next(
        request for request in mock.requests if request.path == "/registration/trading-token"
    )
    assert token_request.trading_token is None
    assert token_request.payload == {"otpType": "email_otp", "passcode": OTP_CODE}
    assert "otpType" not in token_request.query


def test_hosts_are_environment_scoped() -> None:
    sandbox = DnseConnector(
        ConnectorConfig(
            connector_id="dnse",
            account="main",
            environment=Environment.SANDBOX,
            fields=CREDS,
        )
    )
    assert sandbox.resolve_base_url(Environment.SANDBOX) == f"https://{SANDBOX_HOST}"
    live = DnseConnector(
        ConnectorConfig(
            connector_id="dnse",
            account="main",
            environment=Environment.LIVE,
            fields=CREDS,
        )
    )
    assert live.resolve_base_url(Environment.LIVE) == f"https://{PRODUCTION_HOST}"
    for environment, host in (
        (Environment.SANDBOX, PRODUCTION_HOST),
        (Environment.LIVE, SANDBOX_HOST),
    ):
        with pytest.raises(ConnectorConfigError) as caught:
            DnseConnector(
                ConnectorConfig(
                    connector_id="dnse",
                    account="main",
                    environment=environment,
                    fields=CREDS,
                    base_url=f"https://{host}",
                )
            )
        assert caught.value.code == "CONNECTOR_CONFIG"
        assert caught.value.details["field"] == "base_url"
    assert DnseConnector.sandbox_headers == {}


# ---------------------------------------------------------------------- the two-step auth


def test_otp_send_is_its_own_step_and_never_runs_in_reads(
    opener: Callable[..., DnseConnector],
) -> None:
    mock = DnseMock()
    connector = opener(mock)

    async def go() -> None:
        await connector.connect()
        step = await connector.auth(CREDS)
        assert step is not None and step.id == "otp"
        assert mock.emails_sent == 0

        error = await raises(connector.account(), AuthRequired)
        assert error.details["step"]["id"] == "otp"
        assert mock.emails_sent == 0

        sent = await connector.auth({"otp_type": "email_otp"})
        assert sent is not None and sent.id == "otp"
        assert sent.hint is not None
        assert mock.emails_sent == 1

        invalid = await raises(
            connector.auth({"otp_type": "email_otp", "passcode": "000000"}),
            AuthFailed,
        )
        assert invalid.code == "CONNECTOR_AUTH_FAILED"
        assert mock.emails_sent == 1

        done = await connector.auth(dict(ANSWER))
        assert done is None and connector.authenticated
        before = mock.emails_sent
        await connector.account()
        await connector.doctor()
        assert mock.emails_sent == before

    run(go())


def test_smart_otp_without_a_passcode_is_refused_before_any_send(
    opener: Callable[..., DnseConnector],
) -> None:
    mock = DnseMock(registered_otp=("email_otp", "smart_otp"))
    connector = opener(mock)

    async def go() -> None:
        await connector.connect()
        await connector.auth(CREDS)
        error = await raises(connector.auth({"otp_type": "smart_otp"}), ConnectorConfigError)
        assert error.details["field"] == "passcode"
        assert mock.emails_sent == 0

    run(go())


def test_auth_transcript_never_leaks_the_token_or_the_marker(
    opener: Callable[..., DnseConnector], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    mock = DnseMock()
    connector = opener(mock)

    async def go() -> None:
        await connector.connect()
        first = await connector.auth(CREDS)
        assert first is not None
        second = await connector.auth({"otp_type": "email_otp"})
        assert second is not None
        done = await connector.auth(dict(ANSWER))
        assert done is None
        session = connector._session
        assert session is not None
        assert connector.session_expires_at == session.expires_at
        await connector.submit(limit("leak-1"))
        await connector.cancel("leak-1")
        await connector.account()
        await connector.doctor()

    run(go())

    assert connector._session is not None
    documents = [
        repr(connector),
        str(connector),
        repr(connector._session),
        str(connector._session),
        json.dumps(connector.describe()),
    ]
    for text in documents:
        assert TOKEN not in text
        assert MARKER not in text
    for request in mock.requests:
        assert TOKEN not in request.path
        assert TOKEN not in request.query
        assert TOKEN not in request.body
        assert MARKER not in request.body
    trading = [request for request in mock.requests if request.trading_token == TOKEN]
    assert trading
    assert all(request.method in {"POST", "DELETE"} for request in trading)
    assert TOKEN not in caplog.text
    assert MARKER not in caplog.text


def test_expired_trading_token_asks_for_the_otp_step_without_sending_one(
    opener: Callable[..., DnseConnector],
) -> None:
    mock = DnseMock()
    connector = opener(mock)

    async def go() -> None:
        await login(connector, send_email=True)
        sent = mock.emails_sent
        mock.clock.advance(TOKEN_TTL + timedelta(seconds=1))
        error = await raises(connector.account(), AuthRequired)
        assert error.details["step"]["id"] == "otp"
        assert mock.emails_sent == sent
        pending = connector.next_step()
        assert pending is not None and pending.id == "otp"
        assert await connector.refresh() is False
        done = await connector.auth(dict(ANSWER))
        assert done is None and connector.authenticated
        assert mock.emails_sent == sent

    run(go())


def test_reentering_credentials_resets_the_otp_evidence(
    opener: Callable[..., DnseConnector],
) -> None:
    mock = DnseMock()
    connector = opener(mock)

    async def go() -> None:
        await login(connector, send_email=True)
        checks = {check.name: check for check in await connector.doctor()}
        assert checks["otp_method"].ok is True
        emails, tokens = mock.emails_sent, mock.tokens_minted

        # The core AuthMachine resets the plan before new inputs on an authenticated session.
        connector.reset_pending()
        with pytest.raises(AuthFailed):
            await connector.auth({"api_key": API_KEY, "api_secret": f"wrong-{MARKER}"})
        step = await connector.auth(CREDS)
        assert step is not None and step.id == "otp"
        checks = {check.name: check for check in await connector.doctor()}
        assert checks["otp_method"].ok is False
        assert "not checked" in checks["otp_method"].detail

        sent = await connector.auth({"otp_type": "email_otp"})
        assert sent is not None and sent.id == "otp"
        assert mock.emails_sent == emails + 1
        done = await connector.auth(dict(ANSWER))
        assert done is None and connector.authenticated
        assert mock.tokens_minted == tokens + 1

    run(go())


def test_ordinary_venue_code_survives_the_scrubber(
    opener: Callable[..., DnseConnector], caplog: pytest.LogCaptureFixture
) -> None:
    mock = DnseMock()
    connector = opener(mock)

    async def go() -> None:
        await login(connector)
        mock.reject_next_order_with_code("OA-003", message="Invalid input")
        caplog.clear()
        caplog.set_level(logging.DEBUG)
        error = await raises(connector.submit(limit("ordinary-code")), OrderRejected)
        assert error.details["venue_code"] == "OA-003"
        assert error.details["venue_message"] == "Invalid input"
        assert error.to_dict()["details"]["venue_code"] == "OA-003"
        assert "OA-003" in str(error)
        assert "OA-003" in caplog.text

    run(go())


# ---------------------------------------------------------------------- constraints and orders


def test_instruments_and_constraints_are_the_stock_board(
    opener: Callable[..., DnseConnector],
) -> None:
    mock = DnseMock()
    connector = opener(mock)

    async def go() -> None:
        await login(connector)
        instruments = await connector.instruments()
        assert [item.symbol for item in instruments] == ["ACB", "HPG", "SHS"]
        assert {item.market for item in instruments} == {"hose", "hnx"}
        for item in instruments:
            assert item.kind == "stock"
            assert item.quote == "VND"
            assert item.tick_size == Decimal("100")
            assert item.step_size == Decimal("100")
            assert item.min_qty == Decimal("100")
        assert (await connector.constraints("ACB")).max_qty == Decimal("500000")
        assert (await connector.constraints("SHS")).max_qty == Decimal("0")
        error = await raises(connector.constraints("NOPE"), ConnectorConfigError)
        assert error.details["field"] == "symbol"

    run(go())


def test_price_band_and_halt_stop_the_order_before_a_write(
    opener: Callable[..., DnseConnector],
) -> None:
    mock = DnseMock()
    connector = opener(mock)

    async def go() -> None:
        await login(connector)
        writes = mock.writes
        low = await raises(
            connector.submit(limit("band-low", price=Decimal("500000"))), OrderRejected
        )
        assert low.code == "ORDER_REJECTED"
        assert low.details["floor"] == "800000"
        assert low.details["ceiling"] == "1200000"
        assert low.details["reference"] == "1000000"
        assert mock.writes == writes

        high = await raises(
            connector.submit(limit("band-high", price=Decimal("1300000"))), OrderRejected
        )
        assert high.details["ceiling"] == "1200000"
        assert mock.writes == writes

        mock.inject("halted")
        halted = await raises(connector.submit(limit("halted-1")), AccountHalted)
        assert halted.details["reason"] == "symbol_halted"
        assert mock.writes == writes

        market = await raises(
            connector.submit(limit("market-1", type=OrderType.MARKET, limit_price=None)),
            ConstraintViolation,
        )
        assert market.details["problems"][0]["field"] == "type"
        assert mock.writes == writes

    run(go())


def test_submit_maps_the_order_and_requires_the_trading_token(
    opener: Callable[..., DnseConnector],
) -> None:
    mock = DnseMock()
    connector = opener(mock)

    async def go() -> None:
        await login(connector)
        ack = await connector.submit(limit("map-1"))
        assert ack.duplicate is False
        assert ack.client_order_id == "map-1"
        assert ack.venue_order_id == "1001"
        assert ack.status is OrderStatus.PENDING
        posted = [
            request
            for request in mock.requests
            if request.method == "POST" and request.path.endswith("/orders")
        ]
        assert len(posted) == 1
        request = posted[0]
        assert request.params == {"marketType": "STOCK", "orderCategory": "NORMAL"}
        assert request.payload == {
            "symbol": "ACB",
            "side": "NB",
            "orderType": "LO",
            "quantity": 100,
            "price": 1000000,
            "loanPackageId": 5757,
        }
        assert request.trading_token == TOKEN
        secdefs = [recorded for recorded in mock.requests if recorded.path == "/price/ACB/secdef"]
        assert secdefs
        assert all(recorded.params == {"boardId": "G1"} for recorded in secdefs)

        second = await connector.submit(limit("map-1"))
        assert second.duplicate is True
        assert mock.writes == 1

        await connector.cancel("map-1")
        assert "map-1" not in [state.client_order_id for state in await connector.open_orders()]
        error = await raises(connector.cancel("map-1"), UnknownOrderState)
        assert error.exit_code == 5

    run(go())


def test_venue_code_is_scrubbed_before_errors_and_logs(
    opener: Callable[..., DnseConnector], caplog: pytest.LogCaptureFixture
) -> None:
    mock = DnseMock()
    connector = opener(mock)

    async def go() -> None:
        await login(connector)
        for index, leaked in enumerate((TOKEN, MARKER)):
            mock.reject_next_order_with_code(leaked)
            caplog.clear()
            caplog.set_level(logging.DEBUG)
            error = await raises(connector.submit(limit(f"code-leak-{index}")), OrderRejected)
            assert error.code == "ORDER_REJECTED"
            assert error.details["venue_code"] == "HTTP-400"
            assert "HTTP 400" in str(error)
            for text in (
                str(error),
                repr(error),
                json.dumps(error.details),
                json.dumps(error.to_dict()),
            ):
                assert leaked not in text
            assert leaked not in caplog.text

    run(go())


def test_unknown_order_type_is_visible_not_silently_guessed() -> None:
    base = dict(fixture("order")["detail"])
    unknown = order_state(dict(base, orderType="ATO", orderStatus="New"), "unknown-type")
    assert unknown.type is OrderType.LIMIT
    assert unknown.status is OrderStatus.NEW
    assert unknown.reject_reason is not None
    assert "ATO" in unknown.reject_reason
    assert order_state(dict(base, orderType="MOK"), "market").type is OrderType.MARKET
    assert order_state(dict(base, orderType="PLO"), "after-hours").type is OrderType.LIMIT


# ---------------------------------------------------------------------- account and doctor


def test_account_is_vnd_and_uses_the_venue_mark(
    opener: Callable[..., DnseConnector],
) -> None:
    mock = DnseMock()
    connector = opener(mock)

    async def go() -> None:
        await login(connector)
        snapshot = await connector.account()
        assert snapshot.account_id == "dnse:main"
        assert snapshot.environment is Environment.SANDBOX
        assert snapshot.currency == "VND"
        assert snapshot.cash == Decimal("316341327")
        assert snapshot.buying_power == Decimal("305167154")
        # 316338724 total cash + 37,450,000 holdings - 9,491,548 debt
        assert snapshot.equity == Decimal("344297176")
        assert snapshot.at == mock.clock()
        positions = {item.symbol: item for item in snapshot.positions}
        assert set(positions) == {"ACB", "HPG"}
        assert positions["ACB"].market_price == Decimal("25200")
        assert positions["ACB"].market_value == Decimal("25200000")
        assert positions["HPG"].market_value == Decimal("12250000")

    run(go())


def test_doctor_reports_missing_key_signature_otp_registration_and_token(
    opener: Callable[..., DnseConnector],
) -> None:
    empty = DnseMock()
    missing = opener(empty, fields={})

    async def without_key() -> None:
        await missing.connect()
        checks = {check.name: check for check in await missing.doctor()}
        assert checks["credentials"].ok is False
        assert "missing" in checks["credentials"].detail
        assert checks["trading_token"].ok is False
        assert checks["otp_method"].ok is False
        assert "not checked" in checks["otp_method"].detail
        assert checks["clock_skew"].ok is False
        assert "not checked" in checks["clock_skew"].detail
        assert empty.requests == []

    run(without_key())

    mock = DnseMock()
    connector = opener(mock)

    async def with_key() -> None:
        await connector.connect()
        before = {check.name: check for check in await connector.doctor()}
        assert before["credentials"].ok is True
        assert before["permissions"].ok is True
        assert before["trading_token"].ok is False
        assert before["otp_method"].ok is False
        assert "not checked" in before["otp_method"].detail
        await connector.auth(CREDS)
        await connector.auth(dict(ANSWER))
        after = {check.name: check for check in await connector.doctor()}
        assert after["credentials"].ok is True
        assert after["otp_method"].ok is True
        assert "email_otp" in after["otp_method"].detail
        assert after["trading_token"].ok is True
        assert "minutes" in after["trading_token"].detail
        assert after["clock_skew"].ok is True
        assert after["host"].ok is True

    run(with_key())


def test_doctor_keeps_signature_acceptance_when_the_account_option_is_wrong(
    opener: Callable[..., DnseConnector],
) -> None:
    mock = DnseMock()
    connector = opener(mock, options={"account_no": "9999999999"})

    async def go() -> None:
        await connector.connect()
        checks = {check.name: check for check in await connector.doctor()}
        assert checks["credentials"].ok is True
        assert "not a sub-account" in checks["credentials"].detail
        assert checks["permissions"].ok is False
        assert checks["trading_token"].ok is False

    run(go())


def test_doctor_names_an_unregistered_otp_method(
    opener: Callable[..., DnseConnector],
) -> None:
    mock = DnseMock(registered_otp=("smart_otp",))
    connector = opener(mock)

    async def go() -> None:
        await connector.connect()
        await connector.auth(CREDS)
        error = await raises(
            connector.auth({"otp_type": "email_otp", "passcode": OTP_CODE}), AuthFailed
        )
        assert error.code == "CONNECTOR_AUTH_FAILED"
        assert "not registered" in str(error)
        assert error.details["field"] == "otp_type"
        assert error.details["venue_code"] == "OA-100"
        checks = {check.name: check for check in await connector.doctor()}
        assert checks["otp_method"].ok is False
        assert "email_otp" in checks["otp_method"].detail
        assert checks["otp_method"].fix
        assert mock.emails_sent == 0

    run(go())


# ---------------------------------------------------------------------- fixtures and units


def test_fixtures_are_sanitized_and_hold_no_token() -> None:
    forbidden = {TOKEN, MARKER, API_KEY, API_SECRET, "0001179019", "9ab81e9c"}
    for path in sorted((Path(__file__).parent / "fixtures").glob("*.json")):
        text = path.read_text(encoding="utf-8")
        json.loads(text)
        for value in forbidden:
            assert value not in text, f"{value} in {path}"


def test_venue_numbers_and_timestamps_stay_exact() -> None:
    payload = loads('{"price": 94.1, "quantity": 100}')
    assert payload["price"] == Decimal("94.1")
    assert not isinstance(payload["price"], float)
    assert payload["quantity"] == 100
    assert dec("24250", "price") == Decimal("24250")
    assert parse_time("2026-03-24T03:15:22.226297778Z") == datetime(
        2026, 3, 24, 3, 15, 22, 226297, tzinfo=UTC
    )
    assert parse_time("2026-08-01T07:30:00.000+07:00") == datetime(2026, 8, 1, 0, 30, tzinfo=UTC)
    assert parse_time("2026-03-24T03:15:22Z") == datetime(2026, 3, 24, 3, 15, 22, tzinfo=UTC)


def test_position_without_a_mark_is_unknown_not_zero() -> None:
    row = {
        "symbol": "ACB",
        "marketType": "STOCK",
        "status": "OPEN",
        "side": "NB",
        "openQuantity": 100,
        "costPrice": 28000,
    }
    state = position(row)
    assert state is not None
    assert state.market_price is None
    assert state.market_value is None


def test_secdef_without_a_band_is_not_guessed() -> None:
    assert Band.from_secdef("ACB", [{"symbol": "ACB", "boardId": "G1"}]) is None
    assert Band.from_secdef("ACB", []) is None
    band = Band.from_secdef("ACB", fixture("secdef")["response"]["body"])
    assert band is not None
    assert band.floor == Decimal("800000")
    assert band.ceiling == Decimal("1200000")
    assert band.contains(PRICE)
    assert not band.contains(Decimal("700000"))


def test_account_number_is_a_placeholder() -> None:
    assert ACCOUNT_NO == "0000000001"
    assert DnseConnector.base_urls[Environment.SANDBOX] == f"https://{SANDBOX_HOST}"
