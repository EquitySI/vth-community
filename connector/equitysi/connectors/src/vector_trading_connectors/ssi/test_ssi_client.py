# ruff: noqa: S101  # a pytest module: asserts and fake test values
"""The HTTP client of the SSI connector: it uses the one that the core passes and makes none.

The last test compares each request of a full round with the ones 0.1.1 sent (``SENT_BY_0_1_1``).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from string import Template
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from vector_trading.connectors import base, demo_guard
from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.models import (
    ConnectorConfig,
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
    DEFAULT_OPTIONS,
    KEY_TEXT,
    PUBLIC_KEY,
    SsiMock,
    login,
    make_connector,
    run,
)

FIELDS = {"consumer_id": CONSUMER_ID, "consumer_secret": CONSUMER_SECRET, "private_key": KEY_TEXT}
ORDER = OrderRequest(
    client_order_id="round-1",
    symbol="SSI",
    side=Side.BUY,
    type=OrderType.LIMIT,
    qty=Decimal("100"),
    limit_price=Decimal("100000"),
)


@pytest.fixture
def made(monkeypatch: pytest.MonkeyPatch) -> list[httpx.AsyncClient]:
    """Every ``httpx.AsyncClient`` that is made during the test, by whomever."""
    clients: list[httpx.AsyncClient] = []
    init = httpx.AsyncClient.__init__

    def record(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
        clients.append(self)
        init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", record)
    return clients


# ---------------------------------------------------------------------- no client, a closed one


def test_connect_without_a_client_raises_and_sends_nothing(made: list[httpx.AsyncClient]) -> None:
    config = make_connector()[0].config
    made.clear()
    connector = SsiConnector(config)
    with pytest.raises(ConnectorConfigError) as caught:
        run(connector.connect())
    assert str(caught.value) == str(base.no_client("ssi"))
    assert not connector.connected
    assert made == []


def test_connect_with_a_closed_client_raises_and_sends_nothing(
    made: list[httpx.AsyncClient],
) -> None:
    config = make_connector()[0].config
    made.clear()
    venue = SsiMock()

    async def body() -> None:
        http = httpx.AsyncClient(transport=httpx.MockTransport(venue.handler))
        await http.aclose()
        connector = SsiConnector(config, http=http, clock=venue.clock)
        with pytest.raises(ConnectorConfigError) as caught:
            await connector.connect()
        assert str(caught.value) == str(base.no_client("ssi"))
        assert not connector.connected
        assert made == [http]

    run(body())
    assert venue.hosts == []


def test_a_core_without_the_error_gets_one_that_names_the_update(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = make_connector()[0].config
    monkeypatch.delattr(base, "no_client")
    with pytest.raises(ConnectorConfigError, match="Update vth"):
        run(SsiConnector(config).connect())


# ---------------------------------------------------------------------- closed, connected again


def test_a_closed_connector_connects_again_on_the_same_client(
    made: list[httpx.AsyncClient],
) -> None:
    connector, venue = make_connector()

    async def body() -> None:
        await login(connector)
        await connector.close()
        sent = len(venue.hosts)
        assert connector._transport.token("trade") is None
        assert not connector._transport.saved_code
        await login(connector)
        assert await connector.account() is not None
        assert len(venue.hosts) > sent

    run(body())
    assert len(made) == 1


class _WithOptions(SsiConnector):
    """The connector with its options: the core's service stores the fields of an account only."""

    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(replace(config, options=dict(DEFAULT_OPTIONS)), http=http, clock=clock)


def test_an_account_closed_and_connected_again_through_the_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, made: list[httpx.AsyncClient]
) -> None:
    """Every request is seen by the client that the core passed, and nobody makes another one."""
    venue = SsiMock()
    passed: list[httpx.AsyncClient] = []
    seen: list[httpx.Request] = []
    account_client = demo_guard.account_client

    async def see(request: httpx.Request) -> None:
        seen.append(request)

    def watched(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        client = account_client(*args, **kwargs)
        client.event_hooks = {"request": [see], "response": []}
        passed.append(client)
        return client

    monkeypatch.setattr(demo_guard, "account_client", watched)

    async def round_trip(service: ConnectorService) -> int:
        before = len(seen)
        step = await service.auth("ssi:main")
        if not step["authenticated"]:
            await service.auth("ssi:main", {"method": "Smart OTP", "code": AUTH_CODE})
        snapshot = await service.account_snapshot("ssi:main")
        assert snapshot["currency"] == "VND"
        assert await service.open_orders("ssi:main") == []
        return len(seen) - before

    async def body() -> None:
        service = ConnectorService(
            tmp_path,
            clock=venue.clock,
            connectors={"ssi": _WithOptions},
            demo_transport=httpx.MockTransport(venue.handler),
            order_proof=lambda connector_id, cls: None,
        )
        service.add_account("ssi:main", environment="live", fields=FIELDS)
        assert await round_trip(service) > 0
        await service.aclose()
        assert all(client.is_closed for client in passed[1:])

        assert await round_trip(service) > 0

        await service.remove_account("ssi:main")
        service.add_account("ssi:main", environment="live", fields=FIELDS)
        assert await round_trip(service) > 0
        await service.aclose()

    run(body())
    assert len(seen) == len(venue.hosts)
    assert made == passed


# ---------------------------------------------------------------------- the requests of 0.1.1

#: Method, path, body, token and whether it is signed: what 0.1.1 sent in ``_round``. ``$`` names a
#: value of the test session: the two credentials and the n-th token that the mock issued.
SENT_BY_0_1_1 = (
    (
        "POST",
        "/api/v2/Trading/AccessToken",
        '{"consumerID": $cid, "consumerSecret": $secret, "twoFactorType": 1, "isSave": false}',
        "",
        False,
    ),
    (
        "POST",
        "/api/v2/Trading/GetOTP",
        '{"consumerID": $cid, "consumerSecret": $secret}',
        "",
        False,
    ),
    (
        "POST",
        "/api/v2/Trading/AccessToken",
        '{"consumerID": $cid, "consumerSecret": $secret, "twoFactorType": 1, "isSave": '
        'true, "code": "864209"}',
        "",
        False,
    ),
    (
        "POST",
        "/api/v2/Trading/AccessToken",
        '{"consumerID": $cid, "consumerSecret": $secret, "twoFactorType": 1, "isSave": false}',
        "",
        False,
    ),
    (
        "GET",
        "/api/v2/Trading/cashAcctBal?account=ACCOUNT-PLACEHOLDER",
        "",
        "$token3",
        False,
    ),
    (
        "GET",
        "/api/v2/Trading/cashAcctBal?account=ACCOUNT-PLACEHOLDER",
        "",
        "$token3",
        False,
    ),
    (
        "GET",
        "/api/v2/Trading/stockPosition?account=ACCOUNT-PLACEHOLDER",
        "",
        "$token3",
        False,
    ),
    (
        "POST",
        "/api/v2/Trading/NewOrder",
        '{"account": "ACCOUNT-PLACEHOLDER", "requestID": "88583331", "instrumentID": '
        '"SSI", "market": "VN", "buySell": "B", "orderType": "LO", "price": 100000, '
        '"quantity": 100, "stopOrder": false, "stopPrice": 0, "stopType": "", "stopStep":'
        ' 0, "lossStep": 0, "profitStep": 0, "channelID": "TA", "deviceId": "test-'
        'device-01", "userAgent": "vector-trading-connectors/0.1.0 (ssi)"}',
        "$token2",
        True,
    ),
    (
        "GET",
        "/api/v2/Trading/orderBook?account=ACCOUNT-PLACEHOLDER",
        "",
        "$token3",
        False,
    ),
    (
        "GET",
        "/api/v2/Trading/orderBook?account=ACCOUNT-PLACEHOLDER",
        "",
        "$token3",
        False,
    ),
    (
        "GET",
        "/api/v2/Trading/orderBook?account=ACCOUNT-PLACEHOLDER",
        "",
        "$token3",
        False,
    ),
    (
        "POST",
        "/api/v2/Trading/CancelOrder",
        '{"account": "ACCOUNT-PLACEHOLDER", "requestID": "54833545", "orderID": '
        '"ORDER-0001", "marketID": "VN", "instrumentID": "SSI", "buySell": "B", '
        '"deviceId": "test-device-01", "userAgent": "vector-trading-connectors/0.1.0 '
        '(ssi)"}',
        "$token2",
        True,
    ),
    (
        "POST",
        "/api/v2/Trading/AccessToken",
        '{"consumerID": $cid, "consumerSecret": $secret, "twoFactorType": 1, "isSave": true}',
        "",
        False,
    ),
    (
        "POST",
        "/api/v2/Trading/AccessToken",
        '{"consumerID": $cid, "consumerSecret": $secret, "twoFactorType": 1, "isSave": false}',
        "",
        False,
    ),
)


async def _round(connector: SsiConnector, venue: SsiMock) -> None:
    """All that an account asks of SSI: sign-in by SMS, reads, an order, its cancel, renewal."""
    await connector.connect()
    await connector.auth(dict(FIELDS))
    await connector.auth({"method": "SMS OTP"})
    await connector.auth({"method": "SMS OTP", "code": AUTH_CODE})
    await connector.doctor()
    await connector.instruments()
    await connector.account()
    await connector.submit(ORDER)
    await connector.open_orders()
    await connector.fills_since(None)
    await connector.cancel(ORDER.client_order_id)
    venue.advance(timedelta(hours=8))
    await connector.refresh()
    await connector.close()


def _sign(body: bytes) -> str:
    return PUBLIC_KEY.sign(body, padding.PKCS1v15(), hashes.SHA256()).hex()


def test_a_full_round_sends_the_requests_of_0_1_1() -> None:
    venue = SsiMock()
    sent: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return venue.handler(request)

    async def body() -> list[httpx.Request]:
        config = make_connector()[0].config
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
            await _round(SsiConnector(config, http=http, clock=venue.clock), venue)
            values = {"cid": json.dumps(CONSUMER_ID), "secret": json.dumps(CONSUMER_SECRET)}
            values |= {f"token{n}": token for n, token in enumerate(venue.tokens, start=1)}
            expected = []
            for method, path, text, token, signed in SENT_BY_0_1_1:
                content = Template(text).substitute(values).encode() if text else None
                headers = {"Accept": "application/json"}
                if token:
                    headers["Authorization"] = f"Bearer {Template(token).substitute(values)}"
                if content:
                    headers["Content-Type"] = "application/json"
                if content and signed:
                    headers["X-Signature"] = _sign(content)
                url = f"https://fc-tradeapi.ssi.com.vn{path}"
                expected.append(http.build_request(method, url, content=content, headers=headers))
            return expected

    expected = run(body())
    assert len(sent) == len(expected)
    for ours, theirs in zip(sent, expected, strict=True):
        assert (ours.method, str(ours.url)) == (theirs.method, str(theirs.url))
        assert ours.content == theirs.content
        assert ours.headers.raw == theirs.headers.raw
