# ruff: noqa: S101  # a pytest module shipped inside the package: its checks are asserts
"""The Bybit LIVE half's tests: the descriptor, the host fence, orders, the touch and redaction.

Everything replays the ``fixtures/`` of ``_bybit`` through its ``BybitMock`` on
``httpx.MockTransport``; nothing opens a socket and no test is marked ``network``. The flow and the
mapping are the shared ones; these tests prove the live half customises neither (Spec 34, section 6)
and that a LIVE account reaches ``api.bybit.com`` and nothing else.
"""

from __future__ import annotations

import ast
import asyncio
import logging
from collections.abc import Callable, Coroutine
from decimal import Decimal
from pathlib import Path
from typing import Any, TypeVar

import httpx
import pytest
from vector_trading.connectors import registry
from vector_trading.connectors.contract import assert_single_source
from vector_trading.connectors.errors import (
    AuthFailed,
    ConnectorConfigError,
    ConnectorEnvironmentUnavailable,
    ConnectorError,
    OrderRejected,
    UnknownOrderState,
)
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderRequest,
    OrderStatus,
    OrderType,
    Quote,
    Side,
    TimeInForce,
)
from vector_trading.connectors.venues import SEALED, SEALED_PREFIXES

from .._bybit.base import BybitBase
from . import CONNECTOR
from .live import BybitLive
from .testing import API_KEY, API_SECRET, MARKER, BybitMock, fixture, live_mock

T = TypeVar("T")
LIVE_URL = "https://api.bybit.com"
CREATE = ("POST", "/v5/order/create")
#: What a half may declare (Spec 34, sections 3 and 7); everything else is the base's.
DECLARED = {
    "id",
    "name",
    "version",
    "description",
    "fields",
    "auth_steps",
    "capabilities",
    "contract_revision",
    "base_urls",
}


def run(coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def make(
    mock: BybitMock | None = None,
    *,
    environment: Environment = Environment.LIVE,
    base_url: str | None = None,
    handler: Callable[[httpx.Request], httpx.Response] | None = None,
    follow_redirects: bool = False,
) -> tuple[BybitLive, BybitMock]:
    venue = mock or live_mock()
    config = ConnectorConfig(
        connector_id="bybit",
        account="main",
        environment=environment,
        fields={"api_key": API_KEY, "api_secret": API_SECRET},
        options={},
        base_url=base_url,
    )
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(handler or venue.handler),
        follow_redirects=follow_redirects,
    )
    return BybitLive(config, http=http, clock=venue.client_clock), venue


async def login(connector: BybitLive) -> None:
    await connector.connect()
    await connector.auth({"api_key": API_KEY, "api_secret": API_SECRET})


def limit(client_id: str = "order-1", **changes: Any) -> OrderRequest:
    base: dict[str, Any] = {
        "client_order_id": client_id,
        "symbol": "BTCUSDT",
        "side": Side.BUY,
        "type": OrderType.LIMIT,
        "qty": Decimal("0.01"),
        "limit_price": Decimal("1000"),
        "tif": TimeInForce.GTC,
    }
    return OrderRequest(**{**base, **changes})


def market(client_id: str, side: Side) -> OrderRequest:
    return OrderRequest(client_id, "BTCUSDT", side, OrderType.MARKET, Decimal("0.01"))


def creates(venue: BybitMock) -> list[Any]:
    return [r for r in venue.requests if (r.method, r.path) == CREATE]


def answering_create(
    venue: BybitMock, answer: Callable[[], httpx.Response] | Exception
) -> Callable[[httpx.Request], httpx.Response]:
    """A handler that records every request, answers the create itself and passes the rest."""

    def handler(request: httpx.Request) -> httpx.Response:
        if (request.method, request.url.path) != CREATE:
            return venue.handler(request)
        venue.handler(request)  # recorded and checked as the venue would; the reply is replaced
        if isinstance(answer, Exception):
            raise answer
        return answer()

    return handler


# ---------------------------------------------------------------------- the half's shape


def test_connector_is_the_live_half_and_serves_only_live() -> None:
    assert CONNECTOR is BybitLive
    assert issubclass(BybitLive, BybitBase)
    assert BybitLive.id == "bybit"
    assert BybitLive.contract_revision == 2
    assert tuple(BybitLive.capabilities.environments) == (Environment.LIVE,)
    assert BybitLive.capabilities.supports_quote is True
    assert BybitLive.base_urls == {Environment.LIVE: LIVE_URL}


def test_the_half_declares_only_descriptor_data_and_overrides_no_flow() -> None:
    # ``_abc_impl`` is the ABCMeta cache every Connector subclass gets; nothing the half wrote.
    own = {name for name in vars(BybitLive) if not name.startswith("__") and name != "_abc_impl"}
    assert own <= DECLARED, f"the live half must not define {sorted(own - DECLARED)}"
    for name in own:
        assert name not in SEALED
        assert not any(name.startswith(prefix) for prefix in SEALED_PREFIXES)
    for method in ("submit", "cancel", "open_orders", "fills_since", "quote", "_send", "_create"):
        assert getattr(BybitLive, method) is getattr(BybitBase, method)


def test_the_module_defines_no_sealed_name_and_no_function() -> None:
    for module in ("live.py", "__init__.py"):
        tree = ast.parse((Path(__file__).parent / module).read_text(encoding="utf-8"))
        names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names.add(node.name)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                names.add(node.id)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                names.add(node.target.id)
        assert not any(isinstance(n, ast.FunctionDef) for n in ast.walk(tree)), module
        sealed = {n for n in names if n in SEALED or n.startswith(SEALED_PREFIXES)}
        assert not sealed, f"{module} redefines {sorted(sealed)}"
    assert_single_source(BybitLive)


def _sandbox() -> type[Any]:
    """The connector ``bybit-sandbox``: the core's, or a plugin's of its own."""
    found = registry.discover().get(("bybit-sandbox", Environment.SANDBOX))
    if found is None:
        pytest.skip("no connector serves bybit-sandbox here")
    return found


def test_the_descriptor_is_its_own_and_names_no_test_environment_in_its_name() -> None:
    sandbox = _sandbox()
    assert BybitLive.name == "Bybit"
    assert BybitLive.name != sandbox.name
    assert BybitLive.description != sandbox.description
    assert BybitLive.capabilities.environments == (Environment.LIVE,)
    assert [(f.name, f.kind.value, f.secret) for f in BybitLive.fields] == [
        ("api_key", "text", False),
        ("api_secret", "secret", True),
    ]
    for where, text in _live_texts().items():
        assert "sandbox" not in text.lower(), where


def test_the_registry_lists_the_live_id_apart_from_the_sandbox_id() -> None:
    assert registry.resolve("bybit", Environment.LIVE) is BybitLive
    assert not issubclass(_sandbox(), BybitLive)
    rows = {row["id"]: row for row in registry.describe_all()}
    row = rows["bybit"]
    assert (row["kind"], row["venue"], row["installed"]) == ("live", "bybit", True)
    assert row["capabilities"]["environments"] == ["LIVE"]
    assert [(half["environment"], half["side"]) for half in row["halves"]] == [("LIVE", "external")]
    assert row["halves"][0]["module"] == BybitLive.__module__
    assert rows["bybit-sandbox"]["kind"] == "sandbox"


# ---------------------------------------------------------------------- what a LIVE account reads

#: Demo-only wording core used before 82e3c31; a LIVE account must never be shown it.
DEMO_ONLY = (
    "not served",
    "does not work",
    "enter the demo trading key",
    "demo trading needs",
    "a sandbox account needs a key",
)


def _live_texts() -> dict[str, str]:
    texts = {
        "description": BybitLive.description,
        "capabilities.notes": BybitLive.capabilities.notes,
    }
    for spec in BybitLive.fields:
        texts[f"fields.{spec.name}.help"] = spec.help
    for step in BybitLive.auth_steps:
        texts[f"auth_steps.{step.id}.title"] = step.title
        texts[f"auth_steps.{step.id}.description"] = step.description
        for spec in step.fields:
            texts[f"auth_steps.{step.id}.{spec.name}.help"] = spec.help
    return texts


def test_the_descriptor_never_tells_a_live_account_it_is_unserved_or_demo_only() -> None:
    for where, text in _live_texts().items():
        for phrase in DEMO_ONLY:
            assert phrase not in text.lower(), f"{where} says {phrase!r}"
    texts = _live_texts()
    for where in (
        "fields.api_key.help",
        "auth_steps.credentials.description",
        "capabilities.notes",
    ):
        assert "mainnet" in texts[where], where
        assert "LIVE" in texts[where], where


def test_live_key_and_account_errors_name_the_mainnet_not_only_demo() -> None:
    venue = live_mock()
    connector, _ = make(venue)

    async def go() -> tuple[str, str]:
        await connector.connect()
        with pytest.raises(AuthFailed) as rejected:
            await connector.auth({"api_key": API_KEY, "api_secret": f"wrong-{MARKER}"})
        account_type = {"retCode": 10028, "retMsg": "x", "result": {}}
        venue.reply_next(httpx.Response(200, json=account_type))
        with pytest.raises(ConnectorConfigError) as refused:
            await connector.auth({"api_key": API_KEY, "api_secret": API_SECRET})
        return str(rejected.value), str(refused.value)

    rejected, refused = run(go())
    assert "mainnet" in rejected
    assert "LIVE" in rejected
    assert "LIVE" in refused
    for text in (rejected, refused):
        for phrase in DEMO_ONLY:
            assert phrase not in text.lower(), phrase


# ---------------------------------------------------------------------- the host fence


def test_a_sandbox_account_is_refused_by_the_live_half() -> None:
    venue = live_mock()
    with pytest.raises(ConnectorEnvironmentUnavailable) as caught:
        make(venue, environment=Environment.SANDBOX)
    assert caught.value.code == "CONNECTOR_ENVIRONMENT_UNAVAILABLE"
    assert caught.value.details["served"] == ["LIVE"]
    assert caught.value.details["install"] is None  # sandbox is core's
    assert venue.requests == []


def test_hosts_are_the_complete_core_table_and_carry_no_marker() -> None:
    assert BybitLive.hosts == BybitBase.hosts
    assert BybitLive.hosts[Environment.LIVE] == ("api.bybit.com",)
    assert BybitLive.hosts[Environment.SANDBOX] == ("api-demo.bybit.com",)
    assert dict(BybitLive.sandbox_headers) == {}
    connector, _ = make()
    assert connector.resolve_base_url(Environment.LIVE) == LIVE_URL


@pytest.mark.parametrize(
    "url",
    [
        "https://api-demo.bybit.com",
        "https://api-testnet.bybit.com",
        "https://api.bytick.com",
        "https://api.bybit.com.example.invalid",
        "https://example.invalid",
        "http://api.bybit.com",
    ],
)
def test_a_live_account_cannot_be_pointed_at_another_host(url: str) -> None:
    venue = live_mock()

    async def go() -> None:
        connector, _ = make(venue, base_url=url)
        await login(connector)

    with pytest.raises(ConnectorConfigError) as caught:
        run(go())
    assert caught.value.details["field"] == "base_url"
    assert venue.requests == []


def test_every_live_request_reaches_only_the_live_host_with_no_marker() -> None:
    connector, venue = make()

    async def go() -> None:
        await login(connector)
        await connector.account()
        await connector.instruments()
        await connector.quote("BTCUSDT")
        await connector.submit(limit("host-1"))
        await connector.open_orders()
        await connector.cancel("host-1")
        await connector.fills_since(None)
        await connector.doctor()

    run(go())
    assert venue.requests
    assert set(venue.hosts) == {"api.bybit.com"}
    for headers in venue.headers:
        assert not [name for name in headers if "demo" in name or "simulated" in name]
        for name in BybitBase.sandbox_headers:
            assert name.lower() not in headers


@pytest.mark.parametrize("target", ["https://api-demo.bybit.com", "https://example.invalid"])
def test_a_redirect_on_a_create_is_never_followed_and_is_order_unknown(target: str) -> None:
    venue = live_mock()

    def moved() -> httpx.Response:
        return httpx.Response(307, headers={"Location": f"{target}/v5/order/create"})

    connector, _ = make(venue, handler=answering_create(venue, moved), follow_redirects=True)

    async def go() -> None:
        await login(connector)
        with pytest.raises(UnknownOrderState):
            await connector.submit(limit("moved-1"))

    run(go())
    assert len(creates(venue)) == 1
    assert set(venue.hosts) == {"api.bybit.com"}


def test_a_redirect_on_a_read_is_never_followed() -> None:
    venue = live_mock()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v5/account/wallet-balance":
            venue.handler(request)
            return httpx.Response(302, headers={"Location": "https://api-demo.bybit.com/"})
        return venue.handler(request)

    connector, _ = make(venue, handler=handler, follow_redirects=True)
    with pytest.raises(ConnectorError):
        run(login(connector))
    assert set(venue.hosts) == {"api.bybit.com"}


# ---------------------------------------------------------------------- orders


@pytest.mark.parametrize("side", [Side.BUY, Side.SELL], ids=["buy", "sell"])
def test_a_market_order_sends_the_base_quantity(side: Side) -> None:
    connector, venue = make()

    async def go() -> Any:
        await login(connector)
        return await connector.submit(market(f"mkt-{side.value.lower()}", side))

    ack = run(go())
    sent = creates(venue)
    assert len(sent) == 1
    payload = sent[0].payload
    assert payload["orderType"] == "Market"
    assert payload["side"] == ("Buy" if side is Side.BUY else "Sell")
    assert payload["marketUnit"] == "baseCoin"
    assert payload["qty"] == "0.01"
    assert payload["timeInForce"] == "IOC"
    assert "price" not in payload
    assert payload["category"] == "spot"
    assert payload["orderLinkId"] == f"mkt-{side.value.lower()}"
    assert ack.status is OrderStatus.PENDING
    assert ack.venue_order_id


def test_a_limit_order_is_sent_with_plain_decimals_and_replays_once() -> None:
    connector, venue = make()

    async def go() -> tuple[Any, Any]:
        await login(connector)
        first = await connector.submit(limit("lim-1"))
        again = await connector.submit(limit("lim-1"))
        return first, again

    first, again = run(go())
    sent = creates(venue)
    assert len(sent) == 1
    assert sent[0].body == (
        '{"category":"spot","symbol":"BTCUSDT","side":"Buy","orderType":"Limit","qty":"0.01",'
        '"price":"1000","timeInForce":"GTC","orderLinkId":"lim-1","isLeverage":0,'
        '"orderFilter":"Order"}'
    )
    assert again.duplicate is True
    assert again.venue_order_id == first.venue_order_id


def _unknown_retcode() -> httpx.Response:
    return httpx.Response(200, json={"retCode": 987654, "retMsg": "x", "result": {}})


def _no_echo() -> httpx.Response:
    return httpx.Response(200, json={"retCode": 0, "retMsg": "OK", "result": {}, "time": 1})


def _server_error() -> httpx.Response:
    return httpx.Response(502, text="bad gateway")


def _unreadable() -> httpx.Response:
    return httpx.Response(200, text="<html>")


def _documented_timeout() -> httpx.Response:
    entry = fixture("errors")["timeout"]
    return httpx.Response(entry["status"], json=entry["body"])


UNCLEAR: dict[str, Callable[[], httpx.Response] | Exception] = {
    "connect-error": httpx.ConnectError("lost"),
    "read-timeout": httpx.ReadTimeout("slow"),
    "unknown-retcode": _unknown_retcode,
    "missing-echo": _no_echo,
    "http-502": _server_error,
    "unreadable-body": _unreadable,
    "venue-timeout-code": _documented_timeout,
}


@pytest.mark.parametrize("name", sorted(UNCLEAR))
def test_an_unclear_create_answer_is_order_unknown_after_exactly_one_create(name: str) -> None:
    venue = live_mock()
    connector, _ = make(venue, handler=answering_create(venue, UNCLEAR[name]))

    async def go() -> None:
        await login(connector)
        with pytest.raises(UnknownOrderState) as first:
            await connector.submit(limit("unclear-1"))
        assert first.value.code == "ORDER_UNKNOWN"
        with pytest.raises(UnknownOrderState):
            await connector.submit(limit("unclear-1"))
        with pytest.raises(UnknownOrderState):
            await connector.submit(market("unclear-1", Side.BUY))

    run(go())
    assert len(creates(venue)) == 1


def test_a_documented_refusal_is_rejected_not_unknown() -> None:
    connector, venue = make()

    async def go() -> None:
        await login(connector)
        venue.inject("rejected")
        with pytest.raises(OrderRejected):
            await connector.submit(limit("poor-1"))

    run(go())
    assert len(creates(venue)) == 1


def test_open_orders_cancel_and_fills_replay_the_core_mock() -> None:
    connector, venue = make()

    async def go() -> tuple[Any, Any, Any]:
        await login(connector)
        await connector.submit(limit("flow-1"))
        await connector.submit(market("flow-2", Side.BUY))
        opened = await connector.open_orders()
        await connector.cancel("flow-1")
        after = await connector.open_orders()
        page = await connector.fills_since(None)
        return opened, after, page

    opened, after, page = run(go())
    assert [state.client_order_id for state in opened] == ["flow-1"]
    assert after == []
    assert [fill.client_order_id for fill in page.fills] == ["flow-2"]
    assert page.fills[0].qty == Decimal("0.01")
    assert venue.writes == 3


def test_the_touch_is_the_core_read_on_the_live_host() -> None:
    connector, venue = make()

    async def go() -> Quote | None:
        await connector.connect()
        return await connector.quote("BTCUSDT")

    quote = run(go())
    row = fixture("tickers")["response"]["body"]["result"]["list"][0]
    assert quote is not None
    assert (quote.bid, quote.ask) == (Decimal(row["bid1Price"]), Decimal(row["ask1Price"]))
    assert venue.writes == 0
    assert set(venue.hosts) == {"api.bybit.com"}


# ---------------------------------------------------------------------- redaction


def test_the_marker_appears_in_no_output(caplog: pytest.LogCaptureFixture) -> None:
    """Credentials contain the marker; no str, repr, error, log line or model may show it."""
    caplog.set_level(logging.DEBUG)
    venue = live_mock()
    venue.ret_msg = f"echo {MARKER}"  # a venue retMsg that echoes input must not be copied
    connector, _ = make(venue)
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
        venue.inject("rejected")
        with pytest.raises(OrderRejected) as refused:
            await connector.submit(limit("redact-2"))
        outputs.extend([str(refused.value), repr(refused.value), str(refused.value.to_dict())])
        outputs.extend(str(check) for check in await connector.doctor())
        outputs.extend(str(state) for state in await connector.open_orders())
        outputs.append(str(await connector.fills_since(None)))
        outputs.append(str(await connector.quote("BTCUSDT")))

    run(go())
    haystack = "\n".join(outputs) + caplog.text
    assert MARKER not in haystack
    for recorded in venue.requests:
        assert MARKER not in recorded.query
        assert MARKER not in recorded.path
        assert MARKER not in recorded.body


def test_close_forgets_the_credentials() -> None:
    connector, _ = make()

    async def go() -> None:
        await login(connector)
        await connector.close()

    run(go())
    assert connector._key is None
    assert connector._secret is None
    assert not connector.authenticated
