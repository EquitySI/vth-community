# ruff: noqa: S101, S105  # a pytest module shipped inside the package: asserts and placeholders
"""OKX venue tests: signing, host split, filters, statuses, ids, idempotency, errors, redaction.

Everything replays ``fixtures/`` through ``httpx.MockTransport``; nothing opens a socket. The one
``network`` test reads the public instrument list from the demo host by hand and is excluded from
``make check``.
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
from collections.abc import Callable, Coroutine, Iterator, Mapping
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any, TypeVar

import httpx
import pytest
from vector_trading.connectors.errors import (
    AccountHalted,
    AuthFailed,
    ConnectorConfigError,
    ConnectorError,
    ConstraintViolation,
    DuplicateOrder,
    OrderRejected,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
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
from .client import OkxConnector
from .errors import Context, map_error
from .models import (
    STATUS_MAP,
    map_status,
    parse_fill,
    parse_order_state,
    sign,
    signing_payload,
    venue_client_order_id,
)
from .testing import API_KEY, API_SECRET, MARKER, PASSPHRASE, OkxMock, fixture

T = TypeVar("T")
PLACEHOLDER_SECRET = "PLACEHOLDER-SECRET"
CREDS = {"api_key": API_KEY, "api_secret": API_SECRET, "passphrase": PASSPHRASE}
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
_FORBIDDEN = {"requests", "pandas", "numpy"}


def run(coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


async def login(connector: OkxConnector) -> None:
    await connector.connect()
    step = await connector.auth(CREDS)
    assert step is None


def limit(client_id: str = "order-1", **changes: Any) -> OrderRequest:
    base = OrderRequest(
        client_order_id=client_id,
        symbol="BTC-USDT",
        side=Side.BUY,
        type=OrderType.LIMIT,
        qty=Decimal("0.001"),
        limit_price=Decimal("50000"),
    )
    return replace(base, **changes)


def market(client_id: str = "order-m", **changes: Any) -> OrderRequest:
    base = OrderRequest(
        client_order_id=client_id,
        symbol="BTC-USDT",
        side=Side.BUY,
        type=OrderType.MARKET,
        qty=Decimal("0.001"),
    )
    return replace(base, **changes)


@pytest.fixture
def opener() -> Iterator[Callable[..., OkxConnector]]:
    """Build connectors over one mock, with every injected HTTP client closed at teardown."""
    clients: list[httpx.AsyncClient] = []

    def open_connector(
        mock: OkxMock,
        *,
        environment: Environment = Environment.SANDBOX,
        fields: dict[str, str] | None = None,
        options: dict[str, str] | None = None,
        base_url: str | None = None,
    ) -> OkxConnector:
        config = ConnectorConfig(
            connector_id="okx",
            account="main",
            environment=environment,
            fields=dict(CREDS) if fields is None else dict(fields),
            options={"fills_page_size": "100"} if options is None else dict(options),
            base_url=base_url,
        )
        http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
        clients.append(http)
        return OkxConnector(config, http=http, clock=mock.client_clock)

    yield open_connector
    for client in clients:
        asyncio.run(client.aclose())


# ---------------------------------------------------------------------- descriptors and packaging


def test_connector_is_the_class_and_declares_the_contract_fields() -> None:
    assert CONNECTOR is OkxConnector
    assert OkxConnector.id == "okx"
    assert [field.name for field in OkxConnector.fields] == [
        "api_key",
        "api_secret",
        "passphrase",
    ]
    assert [field.kind for field in OkxConnector.fields] == [
        FieldKind.TEXT,
        FieldKind.SECRET,
        FieldKind.SECRET,
    ]
    assert OkxConnector.auth_steps[0].kind is AuthKind.CREDENTIALS
    capabilities = OkxConnector.capabilities
    assert capabilities.markets == ("spot",)
    assert capabilities.order_types == (OrderType.MARKET, OrderType.LIMIT)
    assert capabilities.tifs == (TimeInForce.GTC, TimeInForce.IOC, TimeInForce.FOK)
    assert capabilities.environments == (Environment.SANDBOX, Environment.LIVE)
    assert capabilities.supports_cancel is True
    assert capabilities.supports_partial_fill is True
    assert capabilities.supports_stream is False
    assert OkxConnector.hosts == {
        Environment.LIVE: ("openapi.okx.com",),
        Environment.SANDBOX: ("openapi.okx.com",),
    }
    assert OkxConnector.sandbox_headers == {"x-simulated-trading": "1"}


def test_every_dependency_is_httpx_only_and_no_other_venue() -> None:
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
                    assert name.startswith("vector_trading_connectors.okx"), f"{name} in {path}"


# ---------------------------------------------------------------------- signing and hosts


def test_signature_matches_an_independent_hmac_vector() -> None:
    payload = signing_payload(
        "2020-12-08T09:08:57.715Z", "GET", "/api/v5/account/balance?ccy=BTC", ""
    )
    assert payload == "2020-12-08T09:08:57.715ZGET/api/v5/account/balance?ccy=BTC"
    expected = base64.b64encode(
        hmac.new(PLACEHOLDER_SECRET.encode(), payload.encode(), hashlib.sha256).digest()
    ).decode("ascii")
    assert sign(PLACEHOLDER_SECRET, payload) == expected


def test_signed_requests_carry_the_four_headers_and_a_verifiable_signature(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> None:
        await login(connector)
        await connector.open_orders()
        await connector.submit(limit("sig-1"))

    run(go())
    balance = next(
        request
        for request in mock.requests
        if request.path == "/api/v5/account/balance" and request.method == "GET"
    )
    assert balance.key == API_KEY
    assert balance.passphrase == PASSPHRASE
    assert balance.timestamp is not None
    assert _TIMESTAMP.fullmatch(balance.timestamp)
    assert balance.simulated == "1"
    assert balance.signature is not None
    expected_balance = sign(
        API_SECRET,
        signing_payload(balance.timestamp, "GET", balance.path, balance.body),
    )
    assert hmac.compare_digest(balance.signature, expected_balance)

    pending = next(
        request for request in mock.requests if request.path == "/api/v5/trade/orders-pending"
    )
    assert pending.timestamp is not None
    assert pending.signature is not None
    expected_pending = sign(
        API_SECRET,
        signing_payload(pending.timestamp, "GET", f"{pending.path}?{pending.query}", pending.body),
    )
    assert hmac.compare_digest(pending.signature, expected_pending)

    place = next(
        request
        for request in mock.requests
        if request.method == "POST" and request.path == "/api/v5/trade/order"
    )
    assert place.timestamp is not None
    assert place.signature is not None
    assert place.body
    expected_place = sign(
        API_SECRET, signing_payload(place.timestamp, "POST", place.path, place.body)
    )
    assert hmac.compare_digest(place.signature, expected_place)


def test_public_calls_are_unsigned(opener: Callable[..., OkxConnector]) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> None:
        await login(connector)
        await connector.instruments()

    run(go())
    server_time = next(
        request for request in mock.requests if request.path == "/api/v5/public/time"
    )
    instruments = next(
        request for request in mock.requests if request.path == "/api/v5/public/instruments"
    )
    assert server_time.key is None
    assert server_time.signature is None
    assert instruments.key is None
    assert instruments.signature is None


@pytest.mark.parametrize(
    ("environment", "host", "demo"),
    [
        (Environment.SANDBOX, "openapi.okx.com", True),
        (Environment.LIVE, "openapi.okx.com", False),
    ],
)
def test_the_demo_header_matches_the_environment(
    opener: Callable[..., OkxConnector],
    environment: Environment,
    host: str,
    demo: bool,
) -> None:
    mock = OkxMock(environment=environment)
    connector = opener(mock, environment=environment)
    run(login(connector))
    assert mock.hosts
    assert set(mock.hosts) == {host}
    assert all((request.simulated == "1") is demo for request in mock.requests)


def test_both_environments_resolve_to_the_documented_shared_host(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    sandbox = opener(mock)
    assert sandbox.resolve_base_url(Environment.SANDBOX) == "https://openapi.okx.com"
    assert sandbox.resolve_base_url(Environment.LIVE) == "https://openapi.okx.com"
    foreign = ConnectorConfig(
        connector_id="okx",
        account="main",
        environment=Environment.SANDBOX,
        fields=dict(CREDS),
        base_url="https://www.okx.com",
    )
    with pytest.raises(ConnectorConfigError) as caught:
        OkxConnector(foreign)
    assert caught.value.code == "CONNECTOR_CONFIG"
    assert caught.value.details["field"] == "base_url"
    live = opener(mock, environment=Environment.LIVE)
    assert live.resolve_base_url(Environment.LIVE) == "https://openapi.okx.com"


def test_a_shared_host_sandbox_without_the_marker_is_refused(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    config = ConnectorConfig(
        connector_id="okx",
        account="main",
        environment=Environment.SANDBOX,
        fields=dict(CREDS),
    )
    variant = type("NoMarkerOkx", (OkxConnector,), {"sandbox_headers": {}})
    with pytest.raises(ConnectorConfigError) as caught:
        variant(config)
    assert caught.value.code == "CONNECTOR_CONFIG"
    assert mock.requests == []


def test_a_live_request_with_the_marker_is_refused(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock(environment=Environment.LIVE)

    def leaky(self: OkxConnector, extra: Mapping[str, str] | None = None) -> dict[str, str]:
        headers = OkxConnector.request_headers(self, extra)
        headers["x-simulated-trading"] = "1"
        return headers

    variant = type("LeakyOkx", (OkxConnector,), {"request_headers": leaky})
    config = ConnectorConfig(
        connector_id="okx",
        account="main",
        environment=Environment.LIVE,
        fields=dict(CREDS),
    )
    with pytest.raises(ConnectorConfigError) as caught:
        variant(config)
    assert caught.value.code == "CONNECTOR_CONFIG"
    assert mock.requests == []


def test_every_sandbox_request_carries_the_marker(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> None:
        await login(connector)
        await connector.instruments()
        await connector.account()
        await connector.submit(limit("host-1"))
        await connector.cancel("host-1")
        await connector.open_orders()
        await connector.fills_since(None)

    run(go())
    assert mock.hosts
    assert set(mock.hosts) == {"openapi.okx.com"}
    assert mock.headers
    for headers in mock.headers:
        assert headers.get("x-simulated-trading") == "1"


def test_every_live_request_omits_the_marker(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock(environment=Environment.LIVE)
    connector = opener(mock, environment=Environment.LIVE)

    async def go() -> None:
        await login(connector)
        await connector.instruments()
        await connector.account()
        await connector.submit(limit("live-1"))
        await connector.cancel("live-1")
        await connector.open_orders()
        await connector.fills_since(None)

    run(go())
    assert mock.hosts
    assert set(mock.hosts) == {"openapi.okx.com"}
    assert mock.headers
    for headers in mock.headers:
        assert "x-simulated-trading" not in headers


# ---------------------------------------------------------------------- instruments and parsing


def test_instruments_map_to_decimals_and_skip_unusable(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> list[Any]:
        await login(connector)
        return await connector.instruments()

    instruments = run(go())
    assert [instrument.symbol for instrument in instruments] == ["BTC-USDT", "ETH-USDT"]
    btc = instruments[0]
    assert btc.tick_size == Decimal("0.1")
    assert btc.step_size == Decimal("0.00000001")
    assert btc.min_qty == Decimal("0.00001")
    assert btc.max_qty == Decimal("10")
    assert btc.min_notional == Decimal(0)
    for instrument in instruments:
        for name in ("tick_size", "step_size", "min_qty", "max_qty", "min_notional"):
            assert isinstance(getattr(instrument, name), Decimal), name


def test_instruments_are_cached_for_an_hour(opener: Callable[..., OkxConnector]) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> None:
        await login(connector)
        await connector.instruments()
        await connector.instruments()

    run(go())
    assert sum(request.path == "/api/v5/public/instruments" for request in mock.requests) == 1


def test_unknown_symbol_is_a_config_error_naming_the_field(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    connector = opener(mock)
    run(login(connector))
    with pytest.raises(ConnectorConfigError) as caught:
        run(connector.constraints("NOPE-USDT"))
    assert caught.value.details["field"] == "symbol"


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("live", OrderStatus.NEW),
        ("partially_filled", OrderStatus.PARTIALLY_FILLED),
        ("filled", OrderStatus.FILLED),
        ("canceled", OrderStatus.CANCELED),
        ("mmp_canceled", OrderStatus.CANCELED),
        ("A_WORD_OKX_NEVER_SENT", OrderStatus.UNKNOWN),
    ],
)
def test_status_words_map_into_the_eight_statuses(word: str, expected: OrderStatus) -> None:
    assert map_status(word) is expected
    assert STATUS_MAP.get(word, OrderStatus.UNKNOWN) is expected


def test_order_and_fill_parsing_from_fixtures() -> None:
    row = fixture("orders_pending")["response"]["body"]["data"][0]
    state = parse_order_state(row)
    assert state.client_order_id == "order-1"
    assert state.status is OrderStatus.NEW
    assert state.type is OrderType.LIMIT
    assert state.qty == Decimal("0.001")
    assert state.limit_price == Decimal("50000")
    assert state.avg_fill_price is None
    fill_row = fixture("fills_history")["response"]["body"]["data"][0]
    fill = parse_fill(fill_row, "order-1")
    assert fill.fill_id == "BTC-USDT:744876980"
    assert fill.fee == Decimal("0.025")
    assert fill.fee_currency == "USDT"
    assert fill.side is Side.BUY


def test_an_unlisted_status_word_stays_visible_as_unknown(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> list[Any]:
        await login(connector)
        await connector.submit(limit("unknown-1"))
        mock.force_venue_status("unknown-1", "A_WORD_OKX_NEVER_SENT")
        return await connector.open_orders()

    found = [order for order in run(go()) if order.client_order_id == "unknown-1"]
    assert [order.status for order in found] == [OrderStatus.UNKNOWN]


# ---------------------------------------------------------------------- clock


def test_clock_offset_is_measured_and_applied(opener: Callable[..., OkxConnector]) -> None:
    mock = OkxMock(clock_behind_ms=5000)
    connector = opener(mock)

    async def go() -> list[Any]:
        await login(connector)
        await connector.account()
        return await connector.doctor()

    checks = {check.name: check for check in run(go())}
    assert checks["clock_skew"].ok is True
    assert "+5000" in checks["clock_skew"].detail


def test_a_rejected_timestamp_is_a_config_error_with_the_clock_fix_and_resyncs(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> None:
        await login(connector)
        mock.reject_timestamp_once()
        with pytest.raises(ConnectorConfigError) as caught:
            await connector.account()
        assert "clock" in str(caught.value)
        assert connector._synced_at is None
        await connector.account()

    run(go())


# ---------------------------------------------------------------------- ids and payloads


@pytest.mark.parametrize(
    "client_id",
    ["abc123", "A" * 32, "0", "a" * 33, "order:1", "with space"],
)
def test_client_order_id_mapping(client_id: str) -> None:
    venue = venue_client_order_id(client_id)
    assert 1 <= len(venue) <= 32
    assert venue.isalnum()
    assert venue == venue_client_order_id(client_id)
    if client_id.isalnum() and 1 <= len(client_id) <= 32:
        assert venue == client_id
    else:
        expected = (
            base64.b32encode(hashlib.sha256(client_id.encode()).digest())
            .decode("ascii")
            .rstrip("=")[:32]
        )
        assert venue == expected


def test_a_limit_order_is_sent_with_cash_plain_decimals_and_no_tgt_ccy(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> Any:
        await login(connector)
        return await connector.submit(limit("limit1"))

    ack = run(go())
    place = next(
        request
        for request in mock.requests
        if request.method == "POST" and request.path == "/api/v5/trade/order"
    )
    assert place.payload == {
        "instId": "BTC-USDT",
        "tdMode": "cash",
        "clOrdId": "limit1",
        "side": "buy",
        "ordType": "limit",
        "sz": "0.001",
        "px": "50000",
    }
    assert ack.client_order_id == "limit1"
    assert ack.venue_order_id
    assert ack.duplicate is False
    assert mock.writes == 1


def test_a_market_order_is_base_denominated_and_fills(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> tuple[Any, Any, list[Any]]:
        await login(connector)
        ack = await connector.submit(market("market-1"))
        page = await connector.fills_since(None)
        orders = await connector.open_orders()
        return ack, page, orders

    ack, page, orders = run(go())
    place = next(
        request
        for request in mock.requests
        if request.method == "POST" and request.path == "/api/v5/trade/order"
    )
    assert place.payload["ordType"] == "market"
    assert place.payload["tgtCcy"] == "base_ccy"
    assert place.payload["banAmend"] is True
    assert isinstance(place.payload["banAmend"], bool)
    assert "px" not in place.payload
    assert ack.duplicate is False
    assert len(page.fills) == 1
    fill = page.fills[0]
    assert fill.client_order_id == "market-1"
    assert fill.fee > 0
    assert fill.fee_currency == "USDT"
    assert orders == []


def test_the_fixture_rejects_a_string_ban_amend() -> None:
    mock = OkxMock()
    response = mock._place_order(
        {
            "instId": "BTC-USDT",
            "tdMode": "cash",
            "clOrdId": "bool-1",
            "side": "buy",
            "ordType": "market",
            "sz": "0.001",
            "tgtCcy": "base_ccy",
            "banAmend": "true",
        }
    )
    assert response.status_code == 200
    assert response.json()["code"] == "51000"
    assert mock.writes == 0


def test_day_is_sent_as_gtc_with_a_warning(opener: Callable[..., OkxConnector]) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> Any:
        await login(connector)
        return await connector.submit(limit("day-1", tif=TimeInForce.DAY))

    ack = run(go())
    place = next(
        request
        for request in mock.requests
        if request.method == "POST" and request.path == "/api/v5/trade/order"
    )
    assert place.payload["ordType"] == "limit"
    assert any("DAY" in warning for warning in ack.warnings)


def test_market_fok_is_refused_before_any_request(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> Any:
        await login(connector)
        with pytest.raises(ConstraintViolation) as caught:
            await connector.submit(market("fok-1", tif=TimeInForce.FOK))
        return caught.value

    error = run(go())
    assert error.code == "ORDER_CONSTRAINT"
    assert mock.writes == 0
    assert not any(
        request.method == "POST" and request.path == "/api/v5/trade/order"
        for request in mock.requests
    )


def test_reduce_only_is_refused_before_any_request(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> None:
        await login(connector)
        with pytest.raises(ConstraintViolation):
            await connector.submit(replace(limit("ro-1"), reduce_only=True))

    run(go())
    assert mock.writes == 0


# ---------------------------------------------------------------------- idempotency and cancel


def test_submit_after_a_restart_does_not_send_a_second_order(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    first = opener(mock)
    second = opener(mock)

    async def go() -> Any:
        await login(first)
        await first.submit(limit("again-1"))
        await login(second)
        return await second.submit(limit("again-1"))

    ack = run(go())
    assert ack.duplicate is True
    assert mock.writes == 1
    assert (
        sum(
            request.method == "POST" and request.path == "/api/v5/trade/order"
            for request in mock.requests
        )
        == 1
    )


def test_a_filled_order_is_not_resent_after_a_restart(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    first = opener(mock)
    second = opener(mock)

    async def go() -> Any:
        await login(first)
        await first.submit(market("filled-1"))
        await login(second)
        return await second.submit(market("filled-1"))

    ack = run(go())
    assert ack.duplicate is True
    assert ack.status is OrderStatus.FILLED
    assert mock.writes == 1


def test_same_id_other_content_after_a_restart_is_order_duplicate(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    first = opener(mock)
    second = opener(mock)

    async def go() -> None:
        await login(first)
        await first.submit(limit("dup-1"))
        await login(second)
        with pytest.raises(DuplicateOrder):
            await second.submit(limit("dup-1", qty=Decimal("0.002")))

    run(go())
    assert mock.writes == 1


def test_a_duplicate_sent_race_is_reconciled_not_rejected(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> Any:
        await login(connector)
        mock.duplicate_next_place()
        return await connector.submit(limit("race-1"))

    ack = run(go())
    assert ack.duplicate is True
    assert mock.writes == 1


def test_cancel_finds_an_order_this_session_never_sent_through_open_orders(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    mock.add_order(
        instId="BTC-USDT",
        clOrdId="external1",
        side="buy",
        ordType="limit",
        sz="0.001",
        px="50000",
    )
    connector = opener(mock)

    async def go() -> list[Any]:
        await login(connector)
        await connector.cancel("external1")
        return await connector.open_orders()

    assert run(go()) == []


def test_cancel_of_a_gone_order_is_order_unknown_never_a_canceled_state(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> tuple[Any, Any]:
        await login(connector)
        with pytest.raises(UnknownOrderState) as never:
            await connector.cancel("never-sent")
        await connector.submit(limit("gone-1"))
        await connector.cancel("gone-1")
        with pytest.raises(UnknownOrderState) as again:
            await connector.cancel("gone-1")
        return never.value, again.value

    never, again = run(go())
    assert never.code == "ORDER_UNKNOWN"
    assert never.exit_code == 5
    assert again.code == "ORDER_UNKNOWN"


# ---------------------------------------------------------------------- errors and doctor


@pytest.mark.parametrize(
    ("status", "code", "context", "expected"),
    [
        (429, "50011", Context.READ, RateLimited),
        (200, "50027", Context.SUBMIT, AccountHalted),
        (200, "51400", Context.CANCEL, UnknownOrderState),
        (200, "51603", Context.QUERY, UnknownOrderState),
        (200, "51008", Context.SUBMIT, OrderRejected),
        (200, "51022", Context.SUBMIT, OrderRejected),
        (200, "50105", Context.AUTH, AuthFailed),
        (200, "50110", Context.AUTH, AuthFailed),
        (200, "50101", Context.AUTH, AuthFailed),
        (200, "50102", Context.AUTH, ConnectorConfigError),
        (503, None, Context.READ, VenueUnavailable),
        (503, None, Context.SUBMIT, UnknownOrderState),
        (200, "51001", Context.READ, ConnectorConfigError),
    ],
)
def test_venue_errors_map_into_the_core_table(
    status: int, code: str | None, context: Context, expected: type[ConnectorError]
) -> None:
    error = map_error(status, code, None, None, context)
    assert isinstance(error, expected)
    assert error.code
    assert isinstance(error.exit_code, int)
    json.dumps(error.to_dict(), allow_nan=False)
    if isinstance(error, RateLimited):
        assert error.details["retry_after"] > 0
    if isinstance(error, OrderRejected):
        assert error.details["venue_code"] == code
        assert isinstance(error.details["retryable"], bool)


def test_auth_messages_name_the_fix() -> None:
    assert "allowlist" in str(map_error(200, "50110", None, None, Context.AUTH))
    assert "Demo Trading" in str(map_error(200, "50101", None, None, Context.AUTH))
    assert "passphrase" in str(map_error(200, "50105", None, None, Context.AUTH))
    assert "clock" in str(map_error(200, "50102", None, None, Context.AUTH))


def test_a_bad_passphrase_is_auth_failed_without_leaking_the_marker(
    opener: Callable[..., OkxConnector], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    mock = OkxMock()
    connector = opener(mock)
    wrong = {**CREDS, "passphrase": f"wrong-{MARKER}"}

    async def go() -> Any:
        await connector.connect()
        with pytest.raises(AuthFailed) as caught:
            await connector.auth(wrong)
        return caught.value

    error = run(go())
    assert error.code == "CONNECTOR_AUTH_FAILED"
    for text in (
        str(error),
        repr(error),
        json.dumps(error.details),
        json.dumps(error.to_dict()),
    ):
        assert MARKER not in text
    assert MARKER not in caplog.text


def test_a_blocked_ip_is_auth_failed_with_the_allowlist_fix(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    mock.block_ip()
    connector = opener(mock)

    async def go() -> Any:
        await connector.connect()
        with pytest.raises(AuthFailed) as caught:
            await connector.auth(CREDS)
        return caught.value

    error = run(go())
    assert "allowlist" in str(error)


def test_doctor_names_an_ip_refusal(opener: Callable[..., OkxConnector]) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> list[Any]:
        await login(connector)
        mock.block_ip()
        return await connector.doctor()

    checks = {check.name: check for check in run(go())}
    assert checks["credentials"].ok is False
    assert checks["ip_allowlist"].ok is False
    assert "50110" in checks["ip_allowlist"].detail


def test_doctor_reports_a_read_only_key_and_the_environment(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock(perm="read_only")
    connector = opener(mock)

    async def go() -> list[Any]:
        await login(connector)
        return await connector.doctor()

    checks = {check.name: check for check in run(go())}
    assert checks["credentials"].ok is True
    assert checks["permissions"].ok is False
    assert "Trade" in checks["permissions"].fix
    assert checks["ip_allowlist"].ok is True
    assert checks["clock_skew"].ok is True
    assert checks["environment"].ok is True


def test_doctor_before_auth_does_not_raise(opener: Callable[..., OkxConnector]) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> list[Any]:
        await connector.connect()
        return await connector.doctor()

    checks = {check.name: check for check in run(go())}
    assert checks["credentials"].ok is False
    assert checks["permissions"].ok is False
    assert checks["ip_allowlist"].ok is False


# ---------------------------------------------------------------------- account, fills, redaction


def test_account_values_cash_positions_and_equity_from_total_index(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> Any:
        await login(connector)
        return await connector.account()

    account = run(go())
    assert account.currency == "USD"
    assert account.cash == Decimal("10000")
    assert account.equity == Decimal("60000")
    assert account.buying_power == Decimal("9000")
    assert [
        (
            position.symbol,
            position.qty,
            position.avg_price,
            position.market_price,
            position.market_value,
        )
        for position in account.positions
    ] == [("BTC", Decimal("1"), Decimal("45000"), Decimal("50000"), Decimal("50000"))]
    assert account.to_dict()["at"].endswith("Z")


def test_an_unpriced_balance_has_null_marks_not_a_guess(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    mock.account_body = fixture("balance_unpriced")["response"]["body"]
    connector = opener(mock)

    async def go() -> Any:
        await login(connector)
        return await connector.account()

    account = run(go())
    positions = {position.symbol: position for position in account.positions}
    assert set(positions) == {"BTC", "XYZ"}
    xyz = positions["XYZ"]
    assert xyz.qty == Decimal("5")
    assert xyz.avg_price == Decimal("1.5")
    assert xyz.market_price is None
    assert xyz.market_value is None
    assert isinstance(account.equity, Decimal)
    assert account.equity == Decimal("60000")
    document = account.to_dict()
    xyz_document = next(item for item in document["positions"] if item["symbol"] == "XYZ")
    assert xyz_document["market_price"] is None
    assert xyz_document["market_value"] is None
    roundtrip = json.loads(json.dumps(document))
    xyz_again = next(item for item in roundtrip["positions"] if item["symbol"] == "XYZ")
    assert xyz_again["market_price"] is None
    assert xyz_again["market_value"] is None
    assert any("XYZ" in warning for warning in connector.last_account_warnings)


@pytest.mark.parametrize("value", ["0", "101", "x"])
def test_options_are_validated(opener: Callable[..., OkxConnector], value: str) -> None:
    with pytest.raises(ConnectorConfigError):
        opener(OkxMock(), options={"fills_page_size": value})


def test_fills_cursor_is_strictly_after_and_a_foreign_cursor_is_refused(
    opener: Callable[..., OkxConnector],
) -> None:
    mock = OkxMock()
    connector = opener(mock, options={"fills_page_size": "2"})

    async def go() -> tuple[Any, Any, Any, Any]:
        await login(connector)
        for index in range(3):
            await connector.submit(market(f"page-{index}"))
        first = await connector.fills_since(None)
        second = await connector.fills_since(first.cursor)
        empty = await connector.fills_since(second.cursor)
        with pytest.raises(ConnectorConfigError) as caught:
            await connector.fills_since("not-a-cursor")
        return first, second, empty, caught.value

    first, second, empty, error = run(go())
    assert len(first.fills) == 2
    assert first.cursor is not None
    assert first.cursor.startswith("okx1:")
    assert len(second.fills) == 1
    assert second.cursor is not None
    assert empty.fills == ()
    assert empty.cursor == second.cursor
    assert error.details["field"] == "cursor"


def test_the_marker_appears_in_no_output(
    opener: Callable[..., OkxConnector], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> tuple[Any, ...]:
        await login(connector)
        ack = await connector.submit(limit("marker-1"))
        account = await connector.account()
        orders = await connector.open_orders()
        fills = await connector.fills_since(None)
        checks = await connector.doctor()
        return ack, account, orders, fills, checks

    ack, account, orders, fills, checks = run(go())
    documents: list[dict[str, Any]] = [
        ack.to_dict(),
        account.to_dict(),
        fills.to_dict(),
        connector.describe(),
        connector.config.to_dict(),
        *[order.to_dict() for order in orders],
        *[check.to_dict() for check in checks],
    ]
    for document in documents:
        assert MARKER not in json.dumps(document)
    for text in (repr(connector), repr(connector.config), str(connector.config)):
        assert MARKER not in text
    assert MARKER not in caplog.text


def test_close_forgets_the_credentials(opener: Callable[..., OkxConnector]) -> None:
    mock = OkxMock()
    connector = opener(mock)

    async def go() -> None:
        await login(connector)
        await connector.close()
        with pytest.raises(VenueUnavailable):
            await connector.account()

    run(go())
    assert connector._key is None
    assert connector._secret is None
    assert connector._passphrase is None


def test_no_error_class_is_added_here() -> None:
    from vector_trading.connectors.errors import ConnectorError

    from . import errors as okx_errors

    for value in vars(okx_errors).values():
        if isinstance(value, type) and issubclass(value, ConnectorError):
            assert value.__module__ == "vector_trading.connectors.errors"


@pytest.mark.network
def test_public_instruments_smoke() -> None:
    async def go() -> list[str]:
        config = ConnectorConfig(
            connector_id="okx",
            account="smoke",
            environment=Environment.SANDBOX,
            fields={},
            options={},
        )
        http = httpx.AsyncClient(timeout=20.0)
        connector = OkxConnector(config, http=http)
        try:
            await connector.connect()
            instruments = await connector.instruments()
            return [instrument.symbol for instrument in instruments]
        finally:
            await connector.close()
            await http.aclose()

    symbols = run(go())
    assert "BTC-USDT" in symbols
    assert len(symbols) > 10
