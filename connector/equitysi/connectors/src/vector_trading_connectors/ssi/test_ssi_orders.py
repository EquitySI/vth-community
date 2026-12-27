# ruff: noqa: S101  # a pytest module: asserts and fake test values
"""SSI constraints, account, order, fill, error and doctor tests.

Everything replays ``fixtures/`` through ``httpx.MockTransport``; nothing opens a socket.
"""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from vector_trading.connectors.errors import (
    AccountHalted,
    AuthFailed,
    ConnectorConfigError,
    ConstraintViolation,
    DuplicateOrder,
    OrderRejected,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import OrderRequest, OrderStatus, OrderType, Side

from .errors import map_ssi_error
from .testing import (
    ACCOUNT_NO,
    CONSUMER_SECRET,
    KEY_MARKER,
    KEY_TEXT,
    MARKER,
    login,
    make_connector,
    run,
)


def test_constraints_follow_the_exchange_rules() -> None:
    connector, _ = make_connector()

    async def body() -> None:
        await connector.connect()
        hose = await connector.constraints("SSI")
        hnx = await connector.constraints("PVS")
        upcom = await connector.constraints("ACB")
        assert (hose.tick_size, hose.step_size, hose.min_qty) == (
            Decimal("10"),
            Decimal("100"),
            Decimal("100"),
        )
        assert (hnx.tick_size, hnx.step_size) == (Decimal("100"), Decimal("100"))
        assert (upcom.tick_size, upcom.step_size) == (Decimal("100"), Decimal("100"))
        for row in (hose, hnx, upcom):
            assert row.max_qty == Decimal("500000")
            assert row.min_notional == Decimal("0")
        with pytest.raises(ConnectorConfigError) as caught:
            await connector.constraints("NO-SUCH")
        assert caught.value.field == "symbol"

    run(body())


def test_instruments_work_without_auth_for_the_static_probe() -> None:
    connector, _ = make_connector()

    async def body() -> None:
        await connector.connect()
        rows = await connector.instruments()
        assert [row.symbol for row in rows] == ["SSI", "PVS", "ACB"]
        assert [row.market for row in rows] == ["hose", "hnx", "upcom"]

    run(body())


def test_account_maps_vnd_cash_and_positions() -> None:
    connector, _ = make_connector()

    async def body() -> None:
        await login(connector)
        snapshot = await connector.account()
        assert snapshot.account_id == "ssi:main"
        assert snapshot.currency == "VND"
        assert (snapshot.cash, snapshot.equity, snapshot.buying_power) == (
            Decimal("500000000"),
            Decimal("1500000000"),
            Decimal("490000000"),
        )
        position = snapshot.positions[0]
        assert position.symbol == "SSI"
        assert (position.qty, position.avg_price) == (Decimal("1000"), Decimal("95000"))
        assert position.market_value == Decimal("120000000")
        document = snapshot.to_dict()
        assert document["cash"] == "500000000"
        assert json.loads(json.dumps(document, allow_nan=False)) == document

    run(body())


def test_submit_ack_is_pending_and_cancel_uses_the_bound_venue_order_id() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        instrument = (await connector.instruments())[0]
        order = OrderRequest(
            client_order_id="cancel-me",
            symbol=instrument.symbol,
            side=Side.BUY,
            type=OrderType.LIMIT,
            qty=Decimal("100"),
            limit_price=Decimal("100000"),
        )
        ack = await connector.submit(order)
        assert ack.status is OrderStatus.PENDING
        assert ack.venue_order_id is None
        assert mock.last_order_body is not None
        submit_request_id = mock.last_order_body["requestID"]
        await connector.cancel("cancel-me")
        assert mock.last_cancel_body is not None
        assert mock.last_cancel_body["orderID"] == "ORDER-0001"
        assert mock.last_cancel_body["marketID"] == "VN"
        assert mock.last_cancel_body["requestID"] != submit_request_id
        assert len(mock.last_cancel_body["requestID"]) == 8
        assert "price" not in mock.last_cancel_body
        assert "cancel-me" not in [item.client_order_id for item in await connector.open_orders()]

    run(body())


def test_duplicate_and_foreign_orders() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        instrument = (await connector.instruments())[0]
        order = OrderRequest(
            client_order_id="dup-1",
            symbol=instrument.symbol,
            side=Side.BUY,
            type=OrderType.LIMIT,
            qty=Decimal("100"),
            limit_price=Decimal("100000"),
        )
        first = await connector.submit(order)
        second = await connector.submit(order)
        assert second.duplicate is True
        assert replace(second, duplicate=False) == first
        with pytest.raises(DuplicateOrder):
            await connector.submit(replace(order, limit_price=Decimal("100100")))
        assert mock.writes == 1
        with pytest.raises(UnknownOrderState) as caught:
            await connector.cancel("never-sent")
        assert caught.value.exit_code == 5

    run(body())


def test_constraints_reject_before_the_venue() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        instrument = (await connector.instruments())[0]
        order = OrderRequest(
            client_order_id="bad-1",
            symbol=instrument.symbol,
            side=Side.BUY,
            type=OrderType.LIMIT,
            qty=Decimal("150"),
            limit_price=Decimal("100000"),
        )
        with pytest.raises(ConstraintViolation) as caught:
            await connector.submit(order)
        assert caught.value.details["problems"][0]["field"] == "qty"
        assert mock.writes == 0

    run(body())


def test_fills_derive_from_cumulative_fills_with_a_resume_cursor() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        instrument = (await connector.instruments())[0]
        await connector.submit(
            OrderRequest(
                client_order_id="fill-me",
                symbol=instrument.symbol,
                side=Side.BUY,
                type=OrderType.LIMIT,
                qty=Decimal("100"),
                limit_price=Decimal("100000"),
            )
        )
        empty = await connector.fills_since(None)
        assert empty.fills == ()
        assert empty.cursor is None
        mock.fill("fill-me", 40, Decimal("120000"))
        page = await connector.fills_since(None)
        assert len(page.fills) == 1
        assert page.cursor == "ssi:1"
        assert page.fills[0].qty == Decimal("40")
        assert page.fills[0].price == Decimal("120000")
        assert page.fills[0].fee == Decimal("0")
        assert page.fills[0].fee_currency == "VND"
        with pytest.raises(ConnectorConfigError):
            await connector.fills_since("ssi:0")
        mock.fill("fill-me", 100, Decimal("120000"))
        page = await connector.fills_since("ssi:1")
        assert [item.qty for item in page.fills] == [Decimal("60")]
        assert page.cursor == "ssi:2"
        again = await connector.fills_since("ssi:2")
        assert again.fills == ()
        assert again.cursor == "ssi:2"
        with pytest.raises(ConnectorConfigError) as caught:
            await connector.fills_since("not-my-cursor")
        assert caught.value.field == "cursor"
        with pytest.raises(ConnectorConfigError):
            await connector.fills_since("ssi:99")

    run(body())


@pytest.mark.parametrize(
    ("status", "message", "context", "kind", "code"),
    [
        (400, "ORD003: Giá vượt giá trần", "order", OrderRejected, "ORD003"),
        (400, "ORD002: Giá dưới giá sàn", "order", OrderRejected, "ORD002"),
        (400, "ORD026: Client status not allow to trade", "order", AccountHalted, "ORD026"),
        (400, "ORD013: Order Is Null Error!", "cancel", UnknownOrderState, "ORD013"),
        (400, "ConsumerID is invalid", "auth", AuthFailed, "400"),
        (503, "InternalServerError", "query", VenueUnavailable, "503"),
        (503, "InternalServerError", "auth", VenueUnavailable, "503"),
    ],
)
def test_error_table(
    status: int, message: str, context: str, kind: type[Exception], code: str
) -> None:
    error = map_ssi_error(
        status=status,
        message=message,
        context=context,  # type: ignore[arg-type]  # parametrized literal
        retry_after=None,
        secrets=(ACCOUNT_NO,),
    )
    assert isinstance(error, kind)
    if isinstance(error, OrderRejected):
        assert error.details["venue_code"] == code
        assert "venue_message" in error.details
        assert error.details["retryable"] is False
    if isinstance(error, VenueUnavailable):
        assert code in str(error)
    if isinstance(error, AccountHalted):
        assert error.code == "CONNECTOR_HALTED"
    if isinstance(error, UnknownOrderState):
        assert error.exit_code == 5


def test_rate_limit_and_account_scrubbing() -> None:
    limited = map_ssi_error(
        status=429,
        message="API calls quota exceeded! maximum admitted 5 per 1s",
        context="query",
        retry_after=2.0,
    )
    assert isinstance(limited, RateLimited)
    assert limited.details["retry_after"] == 2.0
    assert limited.exit_code == 5
    scrubbed = map_ssi_error(
        status=400,
        message=f"ORD006: account {ACCOUNT_NO} is invalid",
        context="order",
        secrets=(ACCOUNT_NO,),
    )
    assert isinstance(scrubbed, OrderRejected)
    assert ACCOUNT_NO not in json.dumps(scrubbed.to_dict())
    assert "***" in json.dumps(scrubbed.to_dict())
    config_error = map_ssi_error(
        status=400,
        message="ORD025: The trading account not opened yet",
        context="query",
    )
    assert isinstance(config_error, ConnectorConfigError)
    assert config_error.field == "account_no"


def test_private_key_and_signature_never_leak(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        instrument = (await connector.instruments())[0]
        await connector.submit(
            OrderRequest(
                client_order_id="secret-1",
                symbol=instrument.symbol,
                side=Side.BUY,
                type=OrderType.LIMIT,
                qty=Decimal("100"),
                limit_price=Decimal("100000"),
            )
        )
        error = map_ssi_error(
            status=400,
            message=f"ConsumerID is invalid {MARKER}",
            context="auth",
            secrets=(MARKER, CONSUMER_SECRET, KEY_TEXT),
        )
        outputs = [
            repr(connector),
            str(connector),
            json.dumps(connector.describe()),
            json.dumps(connector.config.to_dict()),
            repr(connector.config),
            str(error),
            repr(error),
            json.dumps(error.to_dict()),
        ]
        for text in outputs:
            assert MARKER not in text
            assert KEY_MARKER not in text
            assert KEY_TEXT not in text
            assert CONSUMER_SECRET not in text
            assert mock.last_signature is not None
            assert mock.last_signature not in text
        assert MARKER not in caplog.text
        assert KEY_MARKER not in caplog.text
        assert KEY_TEXT not in caplog.text
        assert CONSUMER_SECRET not in caplog.text

    run(body())


def test_doctor_reports_token_saved_code_and_account() -> None:
    connector, _ = make_connector()

    async def body() -> None:
        await login(connector)
        checks = {check.name: check for check in await connector.doctor()}
        assert {
            "credentials",
            "account",
            "permissions",
            "session",
            "auth_code_saved",
            "clock_skew",
            "ip_allowlist",
        } <= set(checks)
        assert checks["credentials"].ok
        assert checks["permissions"].ok
        assert checks["auth_code_saved"].ok
        assert checks["session"].ok
        assert "2026-03-02T15:00:00Z" in checks["session"].detail
        for check in checks.values():
            document = json.dumps(check.to_dict())
            assert MARKER not in document
            assert KEY_MARKER not in document
            assert ACCOUNT_NO not in document

    run(body())


def test_the_mock_reports_a_fill_row_and_a_resting_order() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        instrument = (await connector.instruments())[0]
        await connector.submit(
            OrderRequest(
                client_order_id="rest-1",
                symbol=instrument.symbol,
                side=Side.BUY,
                type=OrderType.LIMIT,
                qty=Decimal("100"),
                limit_price=Decimal("100000"),
            )
        )
        states = await connector.open_orders()
        assert [state.client_order_id for state in states] == ["rest-1"]
        assert states[0].status is OrderStatus.NEW
        assert states[0].venue_order_id == "ORDER-0001"
        mock.fill("rest-1", 100, Decimal("120000"))
        assert await connector.open_orders() == []
        page = await connector.fills_since(None)
        assert page.fills[0].fill_id.startswith("ORDER-0001-")
        assert page.fills[0].client_order_id == "rest-1"

    run(body())


@pytest.mark.parametrize("filled", ["identical-A", "identical-B"])
def test_identical_orders_are_never_attributed(filled: str) -> None:
    """Two orders SSI cannot tell apart stay UNKNOWN and are never cancelled by guess."""
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        order = OrderRequest(
            client_order_id="identical-A",
            symbol="SSI",
            side=Side.BUY,
            type=OrderType.LIMIT,
            qty=Decimal("100"),
            limit_price=Decimal("100000"),
        )
        await connector.submit(order)
        await connector.submit(replace(order, client_order_id="identical-B"))
        mock.advance(timedelta(minutes=1))
        mock.fill(filled, 100, Decimal("120000"))
        page = await connector.fills_since(None)
        assert len(page.fills) == 1
        assert page.fills[0].client_order_id not in {"identical-A", "identical-B"}
        states = {state.client_order_id: state for state in await connector.open_orders()}
        assert {"identical-A", "identical-B"} <= set(states)
        for client_id in ("identical-A", "identical-B"):
            assert states[client_id].status is OrderStatus.UNKNOWN
            assert states[client_id].venue_order_id is None
        filled_row = "ORDER-0001" if filled == "identical-A" else "ORDER-0002"
        resting_row = "ORDER-0002" if filled_row == "ORDER-0001" else "ORDER-0001"
        assert filled_row not in states
        assert states[resting_row].status is OrderStatus.NEW
        writes = mock.writes
        for client_id in ("identical-A", "identical-B"):
            with pytest.raises(UnknownOrderState) as caught:
                await connector.cancel(client_id)
            assert "ORDER-0001" in str(caught.value)
            assert "ORDER-0002" in str(caught.value)
        assert mock.writes == writes
        # The venue id is a proven target: the caller may cancel it explicitly.
        await connector.cancel(resting_row)
        assert mock.last_cancel_body is not None
        assert mock.last_cancel_body["orderID"] == resting_row

    run(body())


def test_a_fresh_process_cancels_by_the_venue_order_id() -> None:
    """SSI keeps no client id; the venue order id shown by open_orders is the persisted handle."""
    first, mock = make_connector()

    async def setup() -> None:
        await login(first)
        await first.submit(
            OrderRequest(
                client_order_id="before-restart",
                symbol="SSI",
                side=Side.BUY,
                type=OrderType.LIMIT,
                qty=Decimal("100"),
                limit_price=Decimal("100000"),
            )
        )
        states = await first.open_orders()
        assert states[0].venue_order_id == "ORDER-0001"

    run(setup())
    second, _ = make_connector(mock=mock)

    async def after() -> None:
        await login(second)
        states = await second.open_orders()
        assert [state.client_order_id for state in states] == ["ORDER-0001"]
        assert states[0].status is OrderStatus.NEW
        await second.cancel("ORDER-0001")
        assert mock.last_cancel_body is not None
        assert mock.last_cancel_body["orderID"] == "ORDER-0001"
        assert await second.open_orders() == []

    run(after())


def test_venue_echo_of_the_token_and_signature_is_scrubbed() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        token = connector._transport.token("trade")
        assert token is not None
        mock.echo_next_order_headers()
        with pytest.raises(OrderRejected) as caught:
            await connector.submit(
                OrderRequest(
                    client_order_id="echo-1",
                    symbol="SSI",
                    side=Side.BUY,
                    type=OrderType.LIMIT,
                    qty=Decimal("100"),
                    limit_price=Decimal("100000"),
                )
            )
        assert mock.last_signature is not None
        signature = mock.last_signature
        texts = [str(caught.value), json.dumps(caught.value.to_dict())]
        for text in texts:
            assert token not in text
            assert signature not in text
        assert "***" in json.dumps(caught.value.details)

    run(body())


def test_an_empty_204_query_is_a_config_error() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        mock.empty_next_query()
        with pytest.raises(ConnectorConfigError) as caught:
            await connector.account()
        assert caught.value.field == "account_no"

    run(body())


def test_a_venue_cancel_gone_names_the_client_order() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        await connector.submit(
            OrderRequest(
                client_order_id="gone-at-venue",
                symbol="SSI",
                side=Side.BUY,
                type=OrderType.LIMIT,
                qty=Decimal("100"),
                limit_price=Decimal("100000"),
            )
        )
        await connector.open_orders()
        mock.reject_next_cancel()
        with pytest.raises(UnknownOrderState) as caught:
            await connector.cancel("gone-at-venue")
        assert caught.value.details["client_order_id"] == "gone-at-venue"
        assert caught.value.exit_code == 5

    run(body())


def test_hose_tiered_tick_boundaries() -> None:
    connector, mock = make_connector()

    async def body() -> None:
        await login(connector)
        accepted = ("9990", "10000", "49950", "50000", "100000", "100100")
        rejected = ("9995", "10010", "49960", "50050", "100050")
        writes = mock.writes
        for index, price in enumerate(accepted):
            ack = await connector.submit(
                OrderRequest(
                    client_order_id=f"tick-ok-{index}",
                    symbol="SSI",
                    side=Side.BUY,
                    type=OrderType.LIMIT,
                    qty=Decimal("100"),
                    limit_price=Decimal(price),
                )
            )
            assert ack.status is OrderStatus.PENDING
        assert mock.writes == writes + len(accepted)
        for index, price in enumerate(rejected):
            with pytest.raises(ConstraintViolation) as caught:
                await connector.submit(
                    OrderRequest(
                        client_order_id=f"tick-no-{index}",
                        symbol="SSI",
                        side=Side.BUY,
                        type=OrderType.LIMIT,
                        qty=Decimal("100"),
                        limit_price=Decimal(price),
                    )
                )
            assert caught.value.details["problems"][0]["field"] == "limit_price"
        assert mock.writes == writes + len(accepted)

    run(body())
