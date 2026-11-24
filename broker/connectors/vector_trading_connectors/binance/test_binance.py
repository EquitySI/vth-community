# ruff: noqa: S101, S105  # a pytest module shipped inside the package: asserts and test values
"""Binance venue tests: signing, filters, status mapping, clock offset, ids, errors, redaction.

Everything replays ``fixtures/`` through ``httpx.MockTransport``; nothing opens a socket. The one
``network`` test is opt-in and excluded from ``make check``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import Callable, Coroutine, Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, ClassVar, TypeVar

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
    ConnectorConfig,
    Environment,
    OrderRequest,
    OrderStatus,
    OrderType,
    Side,
    TimeInForce,
)

from . import CONNECTOR
from .client import BinanceConnector
from .errors import Context, map_error
from .models import STATUS_MAP, dec, ms_to_dt, parse_instrument, plain, venue_client_order_id
from .testing import API_KEY, API_SECRET, MARKER, BinanceMock, fixture

T = TypeVar("T")
PLACEHOLDER_SECRET = "PLACEHOLDER-SECRET"
PLACEHOLDER_KEY = "PLACEHOLDER-KEY"


def run(coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def make(
    mock: BinanceMock | None = None,
    *,
    options: dict[str, str] | None = None,
    environment: Environment = Environment.SANDBOX,
    base_url: str | None = None,
    clock: Callable[[], datetime] | None = None,
    handler: Callable[[httpx.Request], httpx.Response] | None = None,
    account: str = "main",
    api_secret: str = API_SECRET,
) -> tuple[BinanceConnector, BinanceMock]:
    venue = mock or BinanceMock()
    config = ConnectorConfig(
        connector_id="binance",
        account=account,
        environment=environment,
        fields={"api_key": API_KEY, "api_secret": api_secret},
        options=options or {},
        base_url=base_url,
    )
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler or venue.handler))
    return BinanceConnector(config, http=http, clock=clock or venue.client_clock), venue


async def login(connector: BinanceConnector, api_secret: str = API_SECRET) -> None:
    await connector.connect()
    await connector.auth({"api_key": API_KEY, "api_secret": api_secret})


def limit(client_id: str = "order-1", **changes: Any) -> OrderRequest:
    base: dict[str, Any] = {
        "client_order_id": client_id,
        "symbol": "BTCUSDT",
        "side": Side.BUY,
        "type": OrderType.LIMIT,
        "qty": Decimal("0.1"),
        "limit_price": Decimal("100"),
        "tif": TimeInForce.GTC,
    }
    return OrderRequest(**{**base, **changes})


def market(client_id: str = "order-m", side: Side = Side.BUY) -> OrderRequest:
    return OrderRequest(client_id, "BTCUSDT", side, OrderType.MARKET, Decimal("0.1"))


def override(
    mock: BinanceMock,
    route: tuple[str, str],
    answer: Callable[[], httpx.Response] | Exception,
) -> Callable[[httpx.Request], httpx.Response]:
    """A handler that answers ``route`` itself and leaves every other call to the mock."""

    def handler(request: httpx.Request) -> httpx.Response:
        if (request.method, request.url.path) == route:
            if isinstance(answer, Exception):
                raise answer
            return answer()
        return mock.handler(request)

    return handler


def failure(name: str) -> Callable[[], httpx.Response]:
    entry = fixture("errors")[name]
    return lambda: httpx.Response(entry["status"], json=entry["body"], headers=entry["headers"])


# ---------------------------------------------------------------------- package surface


def test_connector_is_the_class_and_declares_the_contract_fields() -> None:
    assert CONNECTOR is BinanceConnector
    assert [(f.name, f.kind.value, f.secret) for f in BinanceConnector.fields] == [
        ("api_key", "text", False),
        ("api_secret", "secret", True),
    ]
    assert [step.id for step in BinanceConnector.auth_steps] == ["credentials"]
    caps = BinanceConnector.capabilities
    assert caps.markets == ("spot",)
    assert [t.value for t in caps.order_types] == ["MARKET", "LIMIT"]
    assert [t.value for t in caps.tifs] == ["GTC", "IOC", "FOK"]
    assert [e.value for e in caps.environments] == ["SANDBOX", "LIVE"]
    assert caps.supports_cancel
    assert caps.supports_partial_fill
    assert caps.instrument_source == "venue"


def test_every_dependency_is_httpx_only() -> None:
    import vector_trading_connectors.binance.client as client

    with open(client.__file__, encoding="utf-8") as handle:
        source = handle.read()
    for banned in ("import requests", "import pandas", "import numpy", "print("):
        assert banned not in source


# ---------------------------------------------------------------------- signing


def test_signature_matches_an_independent_hmac_vector() -> None:
    """The expected hex was computed with ``openssl dgst -sha256 -hmac`` on a placeholder secret."""
    venue = BinanceMock(PLACEHOLDER_KEY, PLACEHOLDER_SECRET)
    config = ConnectorConfig("binance", "main", Environment.SANDBOX)
    http = httpx.AsyncClient(transport=httpx.MockTransport(venue.handler))
    connector = BinanceConnector(config, http=http, clock=venue.client_clock)

    async def go() -> None:
        await connector.connect()
        await connector.auth({"api_key": PLACEHOLDER_KEY, "api_secret": PLACEHOLDER_SECRET})

    run(go())
    signed = [r for r in venue.requests if r.path == "/api/v3/account"]
    assert signed[0].query == (
        "omitZeroBalances=true&recvWindow=5000&timestamp=1767225600000"
        "&signature=7f18bbce47b52dc400ad593afe2c4899d8e31e09423e554327b54c7cb77c0778"
    )
    assert signed[0].api_key == PLACEHOLDER_KEY


def test_signed_requests_carry_key_header_timestamp_and_trailing_signature() -> None:
    connector, venue = make()
    run(login(connector))
    signed = next(r for r in venue.requests if r.path == "/api/v3/account")
    assert signed.api_key == API_KEY
    assert signed.query.count("&signature=") == 1
    assert signed.query.rsplit("&", 1)[1].startswith("signature=")
    assert {"timestamp", "recvWindow"} <= set(signed.params)
    assert API_KEY not in signed.query
    assert API_SECRET not in signed.query
    public = next(r for r in venue.requests if r.path == "/api/v3/time")
    assert public.api_key is None
    assert "signature" not in public.query


def test_public_calls_are_unsigned() -> None:
    connector, venue = make()

    async def go() -> None:
        await connector.connect()
        await connector.instruments()

    run(go())
    assert {r.path for r in venue.requests} == {"/api/v3/exchangeInfo"}
    assert all(r.api_key is None and "signature" not in r.query for r in venue.requests)


def test_a_wrong_secret_is_refused_by_the_venue_not_by_the_connector() -> None:
    connector, _ = make()

    async def go() -> None:
        await connector.connect()
        await connector.auth({"api_key": API_KEY, "api_secret": "wrong"})

    with pytest.raises(AuthFailed) as caught:
        run(go())
    assert "-1022" in str(caught.value)
    assert not connector.authenticated


# ---------------------------------------------------------------------- filters and instruments


def test_instruments_map_filters_to_decimals_and_skip_what_core_cannot_hold() -> None:
    connector, _ = make()

    async def go() -> list[Any]:
        await connector.connect()
        return await connector.instruments()

    instruments = run(go())
    assert [i.symbol for i in instruments] == ["BTCUSDT", "ETHUSDT"]
    btc, eth = instruments
    assert (btc.tick_size, btc.step_size) == (Decimal("0.01"), Decimal("0.00001"))
    assert (btc.min_qty, btc.max_qty, btc.min_notional) == (
        Decimal("0.00001"),
        Decimal("9000"),
        Decimal("5"),
    )
    assert eth.min_notional == Decimal("10")  # MIN_NOTIONAL fallback
    assert all(isinstance(getattr(btc, n), Decimal) for n in ("tick_size", "min_notional"))
    assert btc.base == "BTC"
    assert btc.quote == "USDT"
    assert btc.market == "spot"


def test_parse_instrument_rules() -> None:
    body = fixture("exchange_info")["response"]["body"]["symbols"]
    by_name = {item["symbol"]: item for item in body}
    assert parse_instrument(by_name["HALTUSDT"]) is None  # status BREAK
    assert parse_instrument(by_name["NOTICKUSDT"]) is None  # tickSize 0 = filter disabled
    no_notional = {**by_name["BTCUSDT"], "filters": by_name["BTCUSDT"]["filters"][:2]}
    parsed = parse_instrument(no_notional)
    assert parsed is not None
    assert parsed.min_notional == Decimal(0)


def test_exchange_info_is_cached_for_an_hour() -> None:
    now = [ms_to_dt(1767225600000)]
    connector, venue = make(clock=lambda: now[0])

    async def go() -> None:
        await connector.connect()
        await connector.instruments()
        await connector.constraints("BTCUSDT")
        now[0] += timedelta(minutes=59)
        await connector.instruments()
        assert [r.path for r in venue.requests].count("/api/v3/exchangeInfo") == 1
        now[0] += timedelta(minutes=2)
        await connector.instruments()

    run(go())
    assert [r.path for r in venue.requests].count("/api/v3/exchangeInfo") == 2


def test_unknown_symbol_is_a_config_error_naming_the_field() -> None:
    connector, _ = make()

    async def go() -> None:
        await connector.connect()
        await connector.constraints("NOPE")

    with pytest.raises(ConnectorConfigError) as caught:
        run(go())
    assert caught.value.details["field"] == "symbol"


def test_decimal_helpers_refuse_float_and_never_use_exponents() -> None:
    assert dec("0.00001000") == Decimal("0.00001")
    for bad in (0.1, True, None):
        with pytest.raises(ValueError, match="expected a decimal"):
            dec(bad)
    assert plain(Decimal("1E+2")) == "100"
    assert plain(Decimal("0.00001000")) == "0.00001"
    assert plain(Decimal("0")) == "0"


# ---------------------------------------------------------------------- status mapping


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("NEW", OrderStatus.NEW),
        ("PENDING_NEW", OrderStatus.PENDING),
        ("PARTIALLY_FILLED", OrderStatus.PARTIALLY_FILLED),
        ("FILLED", OrderStatus.FILLED),
        ("CANCELED", OrderStatus.CANCELED),
        ("PENDING_CANCEL", OrderStatus.UNKNOWN),
        ("REJECTED", OrderStatus.REJECTED),
        ("EXPIRED", OrderStatus.EXPIRED),
        ("EXPIRED_IN_MATCH", OrderStatus.EXPIRED),
        ("TRADE_PREVENTION", OrderStatus.UNKNOWN),
        ("", OrderStatus.UNKNOWN),
    ],
)
def test_status_words_map_into_the_eight_statuses(word: str, expected: OrderStatus) -> None:
    from .models import map_status

    assert map_status(word) is expected
    if word not in STATUS_MAP:
        assert map_status(word) is OrderStatus.UNKNOWN  # never guessed into FILLED or CANCELED


def test_open_orders_come_from_the_fixture_sorted_filtered_and_decimal() -> None:
    venue = BinanceMock()
    for row in fixture("open_orders")["response"]["body"]:
        venue.add_order(**row)
    connector, _ = make(venue)

    async def go() -> list[Any]:
        await login(connector)
        return await connector.open_orders()

    states = run(go())
    assert [s.client_order_id for s in states] == ["order-1", "order-3"]  # FILLED row dropped
    first, second = states
    assert first.status is OrderStatus.NEW
    assert first.avg_fill_price is None
    assert second.status is OrderStatus.PARTIALLY_FILLED
    assert second.filled_qty == Decimal("0.1")
    assert second.avg_fill_price == Decimal("99.5")
    assert second.limit_price == Decimal("99.5")
    assert second.venue_order_id == "1003"
    assert second.updated_at == ms_to_dt(1767225603000)


def test_an_unlisted_status_word_stays_visible_as_unknown() -> None:
    venue = BinanceMock()
    connector, _ = make(venue)

    async def go() -> list[Any]:
        await login(connector)
        await connector.submit(limit("odd-1"))
        venue.force_venue_status("odd-1", "A_WORD_BINANCE_NEVER_SENT")
        return await connector.open_orders()

    assert [s.status for s in run(go())] == [OrderStatus.UNKNOWN]


# ---------------------------------------------------------------------- clock offset


def test_clock_offset_is_measured_and_applied() -> None:
    venue = BinanceMock(clock_behind_ms=420_000)  # local clock 7 minutes slow
    connector, _ = make(venue)
    run(login(connector))
    account = next(r for r in venue.requests if r.path == "/api/v3/account")
    assert int(account.params["timestamp"]) == venue.server_ms  # corrected, inside the window
    assert [r.path for r in venue.requests][:2] == ["/api/v3/time", "/api/v3/account"]


def test_clock_offset_is_refreshed_every_thirty_minutes_not_before() -> None:
    now = [ms_to_dt(1767225600000)]
    connector, venue = make(clock=lambda: now[0])

    async def go() -> None:
        await login(connector)
        now[0] += timedelta(minutes=29)
        venue.server_ms += 29 * 60_000
        await connector.open_orders()
        assert [r.path for r in venue.requests].count("/api/v3/time") == 1
        now[0] += timedelta(minutes=2)
        venue.server_ms += 2 * 60_000
        await connector.open_orders()

    run(go())
    assert [r.path for r in venue.requests].count("/api/v3/time") == 2


def test_a_rejected_timestamp_is_a_config_error_with_the_clock_fix_and_resyncs_next_call() -> None:
    venue = BinanceMock()
    connector, _ = make(
        venue, handler=override(venue, ("GET", "/api/v3/openOrders"), failure("timestamp"))
    )

    async def go() -> None:
        await login(connector)
        with pytest.raises(ConnectorConfigError) as caught:
            await connector.open_orders()
        assert "clock" in str(caught.value)
        assert caught.value.details["venue_code"] == "-1021"
        before = [r.path for r in venue.requests].count("/api/v3/time")
        await connector.account()
        assert [r.path for r in venue.requests].count("/api/v3/time") == before + 1

    run(go())


# ---------------------------------------------------------------------- client order id


@pytest.mark.parametrize("client_id", ["a", "order-1", "A_b-9", "x" * 36])
def test_a_matching_client_order_id_is_sent_as_is(client_id: str) -> None:
    assert venue_client_order_id(client_id) == client_id


@pytest.mark.parametrize("client_id", ["x" * 37, "has space", "slash/inside", "ünï", ""])
def test_any_other_client_order_id_becomes_a_32_char_digest(client_id: str) -> None:
    mapped = venue_client_order_id(client_id)
    assert re.fullmatch(r"[A-Z2-7]{32}", mapped)
    assert mapped == venue_client_order_id(client_id)  # deterministic: a retry maps the same
    assert mapped != venue_client_order_id(client_id + "x")


def test_digest_matches_an_independent_sha256_base32_vector() -> None:
    """Computed with ``openssl dgst -sha256 -binary`` and base32, first 32 characters."""
    assert (
        venue_client_order_id("order id with spaces/and-slash")
        == "B5DUOML7UQL7ZGR7JOFFJP4V7V5IVXPB"
    )


def test_a_digest_id_goes_on_the_wire_and_comes_back_as_the_core_id() -> None:
    connector, venue = make()
    core_id = "intent 2026-01-01/alpha#7"

    async def go() -> list[Any]:
        await login(connector)
        await connector.submit(limit(core_id))
        return await connector.open_orders()

    states = run(go())
    posted = next(r for r in venue.requests if r.method == "POST")
    assert posted.params["newClientOrderId"] == venue_client_order_id(core_id)
    assert core_id not in posted.query
    assert [s.client_order_id for s in states] == [core_id]


# ---------------------------------------------------------------------- submit


def test_a_limit_order_is_sent_with_plain_decimals_gtc_and_full_response() -> None:
    connector, venue = make()

    async def go() -> Any:
        await login(connector)
        return await connector.submit(
            limit("order-1", qty=Decimal("0.10"), limit_price=Decimal("1E+2"))
        )

    ack = run(go())
    posted = next(r for r in venue.requests if r.method == "POST").params
    assert posted["quantity"] == "0.1"
    assert posted["price"] == "100"
    assert posted["timeInForce"] == "GTC"
    assert posted["newOrderRespType"] == "FULL"
    assert (posted["symbol"], posted["side"], posted["type"]) == ("BTCUSDT", "BUY", "LIMIT")
    assert ack.status is OrderStatus.NEW
    assert ack.venue_order_id == "1000"
    assert ack.warnings == ()
    assert ack.duplicate is False


def test_a_market_order_has_no_price_or_time_in_force_and_fills() -> None:
    connector, venue = make()

    async def go() -> Any:
        await login(connector)
        return await connector.submit(market())

    ack = run(go())
    posted = next(r for r in venue.requests if r.method == "POST").params
    assert "price" not in posted
    assert "timeInForce" not in posted
    assert ack.status is OrderStatus.FILLED


def test_day_is_sent_as_gtc_with_a_warning() -> None:
    connector, venue = make()

    async def go() -> Any:
        await login(connector)
        return await connector.submit(limit("day-1", tif=TimeInForce.DAY))

    ack = run(go())
    assert next(r for r in venue.requests if r.method == "POST").params["timeInForce"] == "GTC"
    assert len(ack.warnings) == 1
    assert "DAY" in ack.warnings[0]


def test_reduce_only_is_a_constraint_violation_before_any_request() -> None:
    connector, venue = make()

    async def go() -> None:
        await login(connector)
        await connector.submit(limit("ro-1", reduce_only=True))

    with pytest.raises(ConstraintViolation) as caught:
        run(go())
    assert caught.value.problems[0]["field"] == "reduce_only"
    assert venue.writes == 0


def test_submit_after_a_restart_does_not_send_a_second_order() -> None:
    venue = BinanceMock()
    first, _ = make(venue)
    run(_submit_twice(first, limit("keep-1")))
    assert venue.writes == 1
    second, _ = make(venue)  # a new process: no local record

    async def again() -> Any:
        await login(second)
        return await second.submit(limit("keep-1"))

    ack = run(again())
    assert ack.duplicate is True
    assert ack.client_order_id == "keep-1"
    assert venue.writes == 1


async def _submit_twice(connector: BinanceConnector, order: OrderRequest) -> None:
    await login(connector)
    await connector.submit(order)


def test_a_filled_order_is_not_resent_after_a_restart_even_though_binance_would_accept_it() -> None:
    venue = BinanceMock()
    first, _ = make(venue)
    run(_submit_twice(first, market("done-1")))
    second, _ = make(venue)

    async def again() -> Any:
        await login(second)
        return await second.submit(market("done-1"))

    assert run(again()).duplicate is True
    assert venue.writes == 1


def test_same_id_other_content_after_a_restart_is_order_duplicate() -> None:
    venue = BinanceMock()
    first, _ = make(venue)
    run(_submit_twice(first, limit("keep-2")))
    second, _ = make(venue)

    async def other() -> None:
        await login(second)
        await second.submit(limit("keep-2", qty=Decimal("0.2")))

    with pytest.raises(DuplicateOrder):
        run(other())
    assert venue.writes == 1


def test_same_id_other_time_in_force_after_a_restart_is_order_duplicate() -> None:
    venue = BinanceMock()
    first, _ = make(venue)
    run(_submit_twice(first, limit("tif-1")))
    second, _ = make(venue)

    async def other() -> None:
        await login(second)
        await second.submit(limit("tif-1", tif=TimeInForce.IOC))

    with pytest.raises(DuplicateOrder):
        run(other())
    assert venue.writes == 1


def test_day_and_gtc_are_the_same_venue_content() -> None:
    """DAY is sent as GTC, so a retry with either spelling is the same existing order."""
    venue = BinanceMock()
    first, _ = make(venue)
    run(_submit_twice(first, limit("day-2", tif=TimeInForce.DAY)))
    second, _ = make(venue)

    async def again() -> Any:
        await login(second)
        return await second.submit(limit("day-2", tif=TimeInForce.GTC))

    assert run(again()).duplicate is True
    assert venue.writes == 1


def test_a_duplicate_sent_race_is_reconciled_not_rejected() -> None:
    """Binance answers -2010 'Duplicate order sent.' when another process won the race."""
    venue = BinanceMock()
    seen = {"order_lookups": 0}
    winner: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if (request.method, request.url.path) == ("GET", "/api/v3/order"):
            seen["order_lookups"] += 1
            if seen["order_lookups"] == 1:
                return httpx.Response(400, json=fixture("errors")["no_such_order"]["body"])
        if (request.method, request.url.path) == ("POST", "/api/v3/order") and not winner:
            winner["id"] = venue.add_order(
                symbol="BTCUSDT",
                clientOrderId="race-1",
                status="NEW",
                side="BUY",
                type="LIMIT",
                price="100.00000000",
                origQty="0.10000000",
                executedQty="0",
                cummulativeQuoteQty="0",
                timeInForce="GTC",
                transactTime=venue.server_ms,
                updateTime=venue.server_ms,
            )
            return httpx.Response(400, json=fixture("errors")["duplicate"]["body"])
        return venue.handler(request)

    connector, _ = make(venue, handler=handler)

    async def go() -> Any:
        await login(connector)
        return await connector.submit(limit("race-1"))

    ack = run(go())
    assert ack.duplicate is True
    assert ack.venue_order_id == str(winner["id"])


# ---------------------------------------------------------------------- cancel


def test_cancel_finds_an_order_this_session_never_sent_through_open_orders() -> None:
    venue = BinanceMock()
    first, _ = make(venue)
    run(_submit_twice(first, limit("elsewhere-1")))
    second, _ = make(venue)

    async def go() -> list[Any]:
        await login(second)
        await second.cancel("elsewhere-1")
        return await second.open_orders()

    assert run(go()) == []


def test_cancel_of_a_gone_order_is_order_unknown_never_a_canceled_state() -> None:
    venue = BinanceMock()
    connector, _ = make(
        venue, handler=override(venue, ("DELETE", "/api/v3/order"), failure("cancel_unknown"))
    )

    async def go() -> None:
        await login(connector)
        await connector.submit(limit("gone-1"))
        await connector.cancel("gone-1")

    with pytest.raises(UnknownOrderState) as caught:
        run(go())
    assert caught.value.code == "ORDER_UNKNOWN"
    assert caught.value.exit_code == 5
    assert caught.value.details["client_order_id"] == "gone-1"


# ---------------------------------------------------------------------- errors


def _raises(error: type[ConnectorError], call: Coroutine[Any, Any, Any]) -> ConnectorError:
    with pytest.raises(error) as caught:
        run(call)
    return caught.value


@pytest.mark.parametrize(
    ("name", "route", "operation", "error", "check"),
    [
        (
            "rate_limited",
            ("GET", "/api/v3/openOrders"),
            "open_orders",
            RateLimited,
            lambda e: e.details["retry_after"] == 7,
        ),
        (
            "ip_banned",
            ("GET", "/api/v3/openOrders"),
            "open_orders",
            RateLimited,
            lambda e: e.details["retry_after"] == 300,
        ),
        (
            "bad_key",
            ("GET", "/api/v3/openOrders"),
            "open_orders",
            AuthFailed,
            lambda e: "allowlist" in str(e),
        ),
        (
            "bad_signature",
            ("GET", "/api/v3/openOrders"),
            "open_orders",
            AuthFailed,
            lambda e: "api_secret" in str(e),
        ),
        (
            "unavailable",
            ("GET", "/api/v3/openOrders"),
            "open_orders",
            VenueUnavailable,
            lambda e: e.exit_code == 5,
        ),
        (
            "filter_failure",
            ("POST", "/api/v3/order"),
            "submit",
            OrderRejected,
            lambda e: e.details == {"venue_code": "-1013", "retryable": False},
        ),
        (
            "rejected",
            ("POST", "/api/v3/order"),
            "submit",
            OrderRejected,
            lambda e: e.details["venue_code"] == "-2010",
        ),
        (
            "trading_disabled",
            ("POST", "/api/v3/order"),
            "submit",
            AccountHalted,
            lambda e: e.details["reason"] == "venue_trading_disabled",
        ),
        (
            "unavailable",
            ("POST", "/api/v3/order"),
            "submit",
            UnknownOrderState,
            lambda e: e.exit_code == 5,
        ),
        (
            "timeout",
            ("POST", "/api/v3/order"),
            "submit",
            UnknownOrderState,
            lambda e: "reconcile" in str(e).lower(),
        ),
        (
            "bad_symbol",
            ("GET", "/api/v3/openOrders"),
            "open_orders",
            ConnectorConfigError,
            lambda e: e.details["field"] == "symbol",
        ),
    ],
)
def test_venue_errors_map_into_the_core_table(
    name: str,
    route: tuple[str, str],
    operation: str,
    error: type[ConnectorError],
    check: Callable[[Any], bool],
) -> None:
    venue = BinanceMock()
    connector, _ = make(venue, handler=override(venue, route, failure(name)))

    async def go() -> None:
        await login(connector)
        if operation == "submit":
            await connector.submit(limit("err-1"))
        else:
            await connector.open_orders()

    raised = _raises(error, go())
    assert check(raised)
    assert isinstance(raised.exit_code, int)
    assert raised.code


def test_a_bad_key_at_auth_is_auth_failed_with_the_fix() -> None:
    venue = BinanceMock()
    connector, _ = make(venue)

    async def go() -> None:
        await connector.connect()
        await connector.auth({"api_key": "some-other-key", "api_secret": API_SECRET})

    raised = _raises(AuthFailed, go())
    assert "-2015" in str(raised)
    assert "allowlist" in str(raised)


def test_a_dropped_connection_is_unknown_for_a_write_and_unavailable_for_a_read() -> None:
    venue = BinanceMock()
    boom = httpx.ReadTimeout("slow")
    write, _ = make(venue, handler=override(venue, ("POST", "/api/v3/order"), boom))

    async def submit() -> None:
        await login(write)
        await write.submit(limit("slow-1"))

    assert _raises(UnknownOrderState, submit()).exit_code == 5
    read, _ = make(venue, handler=override(venue, ("GET", "/api/v3/openOrders"), boom))

    async def orders() -> None:
        await login(read)
        await read.open_orders()

    assert _raises(VenueUnavailable, orders()).exit_code == 5


def test_a_retry_after_header_is_kept_and_a_missing_one_gets_a_default() -> None:
    assert map_error(429, -1003, None, 12.0, Context.READ).details["retry_after"] == 12.0
    assert map_error(429, -1003, None, None, Context.READ).details["retry_after"] == 60.0
    assert map_error(418, -1003, None, None, Context.READ).details["retry_after"] == 120.0
    assert map_error(429, -1003, None, 0.0, Context.READ).details["retry_after"] == 60.0


@pytest.mark.parametrize("code", [-2011, -2013])
def test_already_gone_codes_are_order_unknown_on_cancel_and_query(code: int) -> None:
    for context in (Context.CANCEL, Context.QUERY):
        error = map_error(400, code, "Unknown order sent.", None, context)
        assert isinstance(error, UnknownOrderState)
        assert error.code == "ORDER_UNKNOWN"


def test_no_error_class_is_added_here() -> None:
    import vector_trading_connectors.binance.errors as table

    assert not [
        name
        for name, value in vars(table).items()
        if isinstance(value, type)
        and issubclass(value, ConnectorError)
        and value.__module__ == table.__name__
    ]


# ---------------------------------------------------------------------- account


def test_account_values_cash_positions_and_equity_from_marks() -> None:
    connector, _ = make()

    async def go() -> Any:
        await login(connector)
        return await connector.account()

    snapshot = run(go())
    assert snapshot.currency == "USDT"
    assert snapshot.environment is Environment.SANDBOX
    assert snapshot.cash == Decimal("1000250")  # free + locked
    assert snapshot.buying_power == Decimal("1000000")  # free quote only
    assert {p.symbol: p.market_value for p in snapshot.positions} == {
        "BTCUSDT": Decimal("90000"),
        "ETHUSDT": Decimal("36000"),  # free 10 + locked 2, at 3000
    }
    assert snapshot.equity == Decimal("1126250")
    assert snapshot.account_id == "binance:main"
    assert "UNPRICED" in connector.last_account_warnings[0]


def test_an_unpriced_balance_is_left_out_not_valued() -> None:
    venue = BinanceMock()
    connector, _ = make(venue)

    async def go() -> Any:
        await login(connector)
        return await connector.account()

    snapshot = run(go())
    assert "UNPRICEDUSDT" not in {p.symbol for p in snapshot.positions}
    assert snapshot.equity == snapshot.cash + sum(
        (p.market_value for p in snapshot.positions), Decimal(0)
    )
    assert len(connector.last_account_warnings) == 1


def test_the_quote_asset_is_an_option() -> None:
    connector, _ = make(options={"quote_asset": "busd"})

    async def go() -> Any:
        await login(connector)
        return await connector.account()

    snapshot = run(go())
    assert snapshot.currency == "BUSD"
    assert snapshot.cash == Decimal(0)
    assert snapshot.positions == ()


def test_options_are_validated() -> None:
    for options in (
        {"recv_window_ms": "70000"},
        {"fills_page_size": "0"},
        {"symbols": "btc usdt!"},
    ):
        with pytest.raises(ConnectorConfigError):
            make(options=options)


# ---------------------------------------------------------------------- fills


def test_fills_map_side_fee_and_the_core_client_order_id() -> None:
    connector, _ = make()

    async def go() -> Any:
        await login(connector)
        await connector.submit(market("fill-a", Side.SELL))
        return await connector.fills_since(None)

    page = run(go())
    fill = page.fills[0]
    assert (fill.fill_id, fill.client_order_id, fill.side) == ("BTCUSDT:500", "fill-a", Side.SELL)
    assert fill.fee == Decimal("0.001")
    assert fill.fee_currency == "BNB"
    assert fill.price == Decimal("60000")
    assert fill.qty == Decimal("0.1")
    assert page.cursor is not None
    assert page.cursor.startswith("bn1:BTCUSDT=500:")
    assert re.fullmatch(r"[0-9a-f]{64}", page.cursor.rpartition(":")[2])


def test_fills_from_a_new_process_find_held_symbols_and_look_up_order_ids() -> None:
    venue = BinanceMock()
    first, _ = make(venue)
    run(_submit_twice(first, market("fill-b")))
    second, _ = make(venue)

    async def go() -> Any:
        await login(second)
        return await second.fills_since(None)

    page = run(go())
    assert len(page.fills) == 1
    assert page.fills[0].client_order_id == "fill-b"  # looked up by orderId, as-is mapping


def test_a_fill_whose_order_is_archived_keeps_the_venue_order_id() -> None:
    """Binance archives old orders; the fill must not disappear from the cursor stream."""
    venue = BinanceMock()
    first, _ = make(venue)
    run(_submit_twice(first, market("fill-old")))
    second, _ = make(
        venue, handler=override(venue, ("GET", "/api/v3/order"), failure("no_such_order"))
    )

    async def go() -> Any:
        await login(second)
        return await second.fills_since(None)

    page = run(go())
    assert len(page.fills) == 1
    assert page.fills[0].client_order_id == "1000"  # the venue order id, never invented
    assert page.cursor is not None
    assert page.cursor.startswith("bn1:BTCUSDT=500:")


def test_the_cursor_is_strictly_after_and_a_foreign_cursor_is_refused() -> None:
    connector, venue = make(options={"fills_page_size": "1"})

    async def go() -> list[Any]:
        await login(connector)
        for index in range(3):
            await connector.submit(market(f"f-{index}"))
        pages = [await connector.fills_since(None)]
        pages.append(await connector.fills_since(pages[-1].cursor))
        pages.append(await connector.fills_since(pages[-1].cursor))
        pages.append(await connector.fills_since(pages[-1].cursor))
        return pages

    pages = run(go())
    assert [len(p.fills) for p in pages] == [1, 1, 1, 0]
    assert pages[3].cursor == pages[2].cursor
    ids = [f.fill_id for p in pages for f in p.fills]
    assert ids == ["BTCUSDT:500", "BTCUSDT:501", "BTCUSDT:502"]
    from_ids = [
        r.params["fromId"]
        for r in venue.requests
        if r.path == "/api/v3/myTrades" and r.params["symbol"] == "BTCUSDT"
    ]
    assert from_ids == ["0", "501", "502", "503"]
    foreign = f"bn1:BTCUSDT=1:{'0' * 64}"  # well formed, MAC this connector never issued
    for bad in (
        "not-a-cursor",
        "bn1:",
        "bn1:BTCUSDT=x",
        "bn1:btc=1",
        "BTCUSDT=1",
        foreign,
    ):
        error = _raises(ConnectorConfigError, _fills_with(connector, bad))
        assert error.details["field"] == "cursor"


async def _one_fill_cursor(connector: BinanceConnector, client_id: str) -> str:
    await login(connector)
    await connector.submit(market(client_id))
    page = await connector.fills_since(None)
    assert page.cursor is not None
    return page.cursor


def test_a_tampered_cursor_mac_is_refused() -> None:
    connector, _ = make()
    cursor = run(_one_fill_cursor(connector, "cursor-1"))
    tampered = cursor[:-1] + ("0" if cursor[-1] != "0" else "1")
    error = _raises(ConnectorConfigError, _fills_with(connector, tampered))
    assert error.details["field"] == "cursor"
    assert "MAC" in str(error)


def test_a_tampered_cursor_payload_is_refused() -> None:
    connector, _ = make()
    cursor = run(_one_fill_cursor(connector, "payload-1"))
    head, _, mac = cursor.rpartition(":")
    payload = head[len("bn1:") :]
    changed = payload.replace("BTCUSDT=500", "BTCUSDT=501")
    assert changed != payload
    error = _raises(ConnectorConfigError, _fills_with(connector, f"bn1:{changed}:{mac}"))
    assert error.details["field"] == "cursor"
    assert "MAC" in str(error)


def test_a_cursor_from_another_account_is_refused() -> None:
    venue = BinanceMock()
    first, _ = make(venue, account="main")

    async def first_cursor() -> str:
        await login(first)
        await first.submit(market("acct-1"))
        page = await first.fills_since(None)
        assert page.cursor is not None
        return page.cursor

    cursor = run(first_cursor())
    second, _ = make(venue, account="other")

    async def use_foreign() -> None:
        await login(second)
        await second.fills_since(cursor)

    error = _raises(ConnectorConfigError, use_foreign())
    assert error.details["field"] == "cursor"


def test_a_cursor_from_another_secret_is_refused() -> None:
    first_venue = BinanceMock()
    first, _ = make(first_venue)
    cursor = run(_one_fill_cursor(first, "secret-1"))
    other_secret = f"other-{MARKER}"
    second_venue = BinanceMock(api_secret=other_secret)
    second, _ = make(second_venue, api_secret=other_secret)

    async def use_foreign() -> None:
        await login(second, other_secret)
        await second.fills_since(cursor)

    error = _raises(ConnectorConfigError, use_foreign())
    assert error.details["field"] == "cursor"


def test_a_cursor_survives_a_restart_with_the_same_credentials() -> None:
    venue = BinanceMock()
    first, _ = make(venue)

    async def first_cursor() -> str:
        await login(first)
        await first.submit(market("restart-1"))
        page = await first.fills_since(None)
        assert page.cursor is not None
        return page.cursor

    cursor = run(first_cursor())
    second, _ = make(venue)

    async def resume() -> Any:
        await login(second)
        return await second.fills_since(cursor)

    page = run(resume())
    assert page.fills == ()
    assert page.cursor == cursor


async def _fills_with(connector: BinanceConnector, cursor: str) -> Any:
    return await connector.fills_since(cursor)


# ---------------------------------------------------------------------- hosts


def test_default_hosts_follow_the_environment() -> None:
    assert BinanceConnector.hosts[Environment.SANDBOX] == ("testnet.binance.vision",)
    assert "api.binance.com" in BinanceConnector.hosts[Environment.LIVE]
    assert BinanceConnector.sandbox_headers == {}
    assert BinanceConnector.base_urls[Environment.SANDBOX] == "https://testnet.binance.vision"
    assert BinanceConnector.base_urls[Environment.LIVE] == "https://api.binance.com"
    sandbox, _ = make()
    live, _ = make(environment=Environment.LIVE)
    assert sandbox.resolve_base_url(Environment.SANDBOX) == "https://testnet.binance.vision"
    assert live.resolve_base_url(Environment.LIVE) == "https://api.binance.com"


@pytest.mark.parametrize(
    "url",
    [
        "https://api.binance.com",
        "https://API.BINANCE.COM",
        "https://api.binance.com.",
        "https://api.binance.com/",
        "https://api.binance.com:443",
        "https://api-gcp.binance.com",
        "https://api1.binance.com",
        "https://api4.binance.com",
    ],
)
def test_a_sandbox_account_can_never_be_built_for_a_production_host(url: str) -> None:
    with pytest.raises(ConnectorConfigError) as caught:
        make(base_url=url)
    assert caught.value.details["field"] == "base_url"


def test_a_sandbox_config_outside_the_declared_hosts_is_refused() -> None:
    with pytest.raises(ConnectorConfigError) as caught:
        make(base_url="https://new-edge.binance.com")
    assert caught.value.details["field"] == "base_url"


def test_a_live_config_outside_the_declared_hosts_is_refused() -> None:
    with pytest.raises(ConnectorConfigError) as caught:
        make(environment=Environment.LIVE, base_url="https://testnet.binance.vision")
    assert caught.value.details["field"] == "base_url"


class _SharedHostBinance(BinanceConnector):
    """The C13 shared-host shape, used only by the host/marker tests."""

    hosts: ClassVar[Mapping[Environment, tuple[str, ...]]] = {
        Environment.SANDBOX: ("testnet.binance.vision",),
        Environment.LIVE: ("testnet.binance.vision",),
    }
    sandbox_headers: ClassVar[Mapping[str, str]] = {"x-test-sandbox": "1"}
    base_urls: ClassVar[Mapping[Environment, str]] = {
        Environment.SANDBOX: "https://testnet.binance.vision",
        Environment.LIVE: "https://testnet.binance.vision",
    }


def test_every_request_carries_the_sandbox_markers_when_the_host_is_shared() -> None:
    """The shared-host shape of C13: every operation must build headers via request_headers()."""

    venue = BinanceMock()
    config = ConnectorConfig(
        "binance",
        "main",
        Environment.SANDBOX,
        fields={"api_key": API_KEY, "api_secret": API_SECRET},
    )
    http = httpx.AsyncClient(transport=httpx.MockTransport(venue.handler))
    connector = _SharedHostBinance(config, http=http, clock=venue.client_clock)

    async def go() -> None:
        await login(connector)
        await connector.instruments()
        await connector.account()
        await connector.submit(limit("marker-1"))
        await connector.cancel("marker-1")
        await connector.open_orders()
        await connector.fills_since(None)

    run(go())
    assert venue.headers
    assert all(row.get("x-test-sandbox") == "1" for row in venue.headers)
    seen = {(request.method, request.path) for request in venue.requests}
    assert {
        ("GET", "/api/v3/time"),  # auth clock
        ("GET", "/api/v3/account"),  # auth/account/fills discovery
        ("GET", "/api/v3/exchangeInfo"),  # instruments
        ("GET", "/api/v3/ticker/price"),  # account marks
        ("GET", "/api/v3/order"),  # submit pre-check
        ("POST", "/api/v3/order"),  # submit
        ("DELETE", "/api/v3/order"),  # cancel
        ("GET", "/api/v3/openOrders"),  # open orders
        ("GET", "/api/v3/myTrades"),  # fills
    } <= seen


class _NoMarkerBinance(_SharedHostBinance):
    sandbox_headers: ClassVar[Mapping[str, str]] = {}


def test_a_shared_host_without_markers_is_refused() -> None:
    config = ConnectorConfig(
        "binance",
        "main",
        Environment.SANDBOX,
        fields={"api_key": API_KEY, "api_secret": API_SECRET},
    )
    with pytest.raises(ConnectorConfigError) as caught:
        _NoMarkerBinance(config)
    assert caught.value.code == "CONNECTOR_CONFIG"
    assert "sandbox marker" in str(caught.value)


def test_a_shared_host_whose_request_headers_drop_markers_is_refused() -> None:
    def forgetful(self: BinanceConnector, extra: Mapping[str, str] | None = None) -> dict[str, str]:
        return dict(extra or {})

    dropped = type(
        "BinanceDroppedMarkers",
        (_SharedHostBinance,),
        {"request_headers": forgetful},
    )
    config = ConnectorConfig(
        "binance",
        "main",
        Environment.SANDBOX,
        fields={"api_key": API_KEY, "api_secret": API_SECRET},
    )
    with pytest.raises(ConnectorConfigError) as caught:
        dropped(config)
    assert caught.value.code == "CONNECTOR_CONFIG"
    assert "marker" in str(caught.value)


def test_a_live_request_with_a_sandbox_marker_is_refused() -> None:
    def leaky(self: BinanceConnector, extra: Mapping[str, str] | None = None) -> dict[str, str]:
        headers = BinanceConnector.request_headers(self, extra)
        headers.update(_SharedHostBinance.sandbox_headers)
        return headers

    variant = type("BinanceLeakyLive", (_SharedHostBinance,), {"request_headers": leaky})
    config = ConnectorConfig(
        "binance",
        "main",
        Environment.LIVE,
        fields={"api_key": API_KEY, "api_secret": API_SECRET},
        base_url="https://testnet.binance.vision",
    )
    with pytest.raises(ConnectorConfigError) as caught:
        variant(config)
    assert caught.value.code == "CONNECTOR_CONFIG"
    assert "sandbox marker" in str(caught.value)


def test_a_live_account_may_use_the_production_host() -> None:
    connector, _venue = make(
        environment=Environment.LIVE, handler=lambda r: BinanceMock().handler(r)
    )

    async def go() -> None:
        await login(connector)

    run(go())
    assert connector.environment is Environment.LIVE


def test_a_live_base_url_with_a_trailing_slash_uses_single_slash_paths() -> None:
    venue = BinanceMock()
    connector, _ = make(venue, environment=Environment.LIVE, base_url="https://api.binance.com/")
    run(login(connector))
    paths = [r.path for r in venue.requests]
    assert "/api/v3/time" in paths
    assert "/api/v3/account" in paths
    assert all(path.startswith("/api/v3/") for path in paths)


def test_sandbox_requests_only_reach_the_testnet_host() -> None:
    connector, venue = make()
    run(_submit_twice(connector, limit("host-1")))
    assert set(venue.hosts) == {"testnet.binance.vision"}


# ---------------------------------------------------------------------- doctor


def test_doctor_reports_the_documented_checks() -> None:
    connector, _ = make()

    async def go() -> Any:
        await login(connector)
        return await connector.doctor()

    checks = {c.name: c for c in run(go())}
    assert {"credentials", "permissions", "clock_skew", "ip_allowlist", "host_match"} <= set(checks)
    assert checks["credentials"].ok
    assert checks["permissions"].ok
    assert checks["host_match"].ok
    assert "marks" in checks
    assert not checks["marks"].ok


def test_doctor_flags_skew_and_missing_trade_permission() -> None:
    venue = BinanceMock(clock_behind_ms=5000)
    venue.account_body = {**venue.account_body, "canTrade": False}
    connector, _ = make(venue)

    async def go() -> Any:
        await login(connector)
        return await connector.doctor()

    checks = {c.name: c for c in run(go())}
    assert not checks["clock_skew"].ok
    assert "+5000" in checks["clock_skew"].detail
    assert not checks["permissions"].ok
    assert checks["permissions"].fix


def test_an_empty_permissions_list_is_unreported_not_a_refusal() -> None:
    venue = BinanceMock()
    venue.account_body = {**venue.account_body, "permissions": []}
    connector, _ = make(venue)

    async def go() -> Any:
        await login(connector)
        return await connector.doctor()

    checks = {c.name: c for c in run(go())}
    assert checks["permissions"].ok
    assert "unreported" in checks["permissions"].detail


def test_doctor_before_auth_does_not_raise() -> None:
    connector, _ = make()

    async def go() -> Any:
        await connector.connect()
        return await connector.doctor()

    checks = {c.name: c for c in run(go())}
    assert not checks["credentials"].ok
    assert not checks["permissions"].ok


# ---------------------------------------------------------------------- redaction


def test_the_marker_appears_in_no_output(caplog: pytest.LogCaptureFixture) -> None:
    """Credentials contain the marker; no str, repr, error, log line or model may show it."""
    caplog.set_level(logging.DEBUG)
    venue = BinanceMock()
    sentinel = "VENUE-TEXT-MUST-NOT-BE-ECHOED"
    rejected = httpx.Response(400, json={"code": -2010, "msg": sentinel})

    def handler(request: httpx.Request) -> httpx.Response:
        if (request.method, request.url.path) == ("POST", "/api/v3/order") and venue.writes == 1:
            return rejected
        return venue.handler(request)

    connector, _ = make(venue, handler=handler)
    outputs: list[str] = [
        repr(connector),
        str(connector),
        repr(connector.config),
        str(connector.config),
    ]

    async def go() -> None:
        await connector.connect()
        with pytest.raises(AuthFailed) as bad:
            await connector.auth({"api_key": API_KEY, "api_secret": f"wrong-{MARKER}"})
        outputs.extend([str(bad.value), repr(bad.value), str(bad.value.to_dict())])
        await connector.auth({"api_key": API_KEY, "api_secret": API_SECRET})
        outputs.append(str(await connector.account()))
        outputs.append(str(await connector.submit(limit("redact-1"))))
        venue.writes = 1
        with pytest.raises(OrderRejected) as refused:
            await connector.submit(limit("redact-2"))
        outputs.extend([str(refused.value), repr(refused.value), str(refused.value.to_dict())])
        outputs.extend(str(c) for c in await connector.doctor())
        outputs.extend(str(s) for s in await connector.open_orders())
        outputs.append(str(await connector.fills_since(None)))
        outputs.append(str(await connector.instruments()))

    run(go())
    haystack = "\n".join(outputs) + caplog.text
    assert MARKER not in haystack
    assert sentinel not in haystack
    for recorded in venue.requests:
        assert API_SECRET not in recorded.query
        assert API_KEY not in recorded.query
        assert MARKER not in recorded.path
    assert "signature=" not in caplog.text


def test_close_forgets_the_credentials() -> None:
    connector, _ = make()

    async def go() -> None:
        await login(connector)
        await connector.close()

    run(go())
    assert connector._key is None
    assert connector._secret is None
    assert not connector.authenticated


# ---------------------------------------------------------------------- opt-in network


@pytest.mark.network
def test_testnet_clock_and_exchange_info_smoke() -> None:
    """Calls the public spot testnet (no credentials). Run with ``pytest -m network``."""
    base = os.environ.get("BINANCE_TESTNET_URL", "https://testnet.binance.vision")

    async def go() -> tuple[int, int]:
        async with httpx.AsyncClient(timeout=15) as http:
            clock = (await http.get(f"{base}/api/v3/time")).json()
            info = (
                await http.get(f"{base}/api/v3/exchangeInfo", params={"symbol": "BTCUSDT"})
            ).json()
            return int(clock["serverTime"]), len(info["symbols"])

    server, symbols = run(go())
    assert server > 0
    assert symbols == 1
    assert dec("1") == 1
