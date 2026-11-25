# ruff: noqa: S101  # a pytest helper module: asserts and fake test values
"""A stateful SSI FastConnect stand-in over ``httpx.MockTransport``, and the contract case.

``SsiMock`` answers from ``fixtures/`` (sanitized recorded shapes) and behaves like the venue:
it checks the ConsumerID/secret, the read/trade token scopes, the RSA ``X-Signature`` over the raw
body, the eight-digit ``requestID``, the order book and the ticket state. It never opens a socket
and never stores a real credential. It implements the ``ContractTransport`` surface (``writes``,
``hosts``, ``venue_statuses``, ``inject``, ``expire_challenge``, ``force_venue_status``).

The RSA key pair is generated per test session and is not a credential: the marker used by the
redaction tests is a substring of the generated key text, so a leaked private key would fail them.
"""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import Coroutine, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar, TypeVar

import httpx
import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from vector_trading.connectors.base import Connector
from vector_trading.connectors.contract import ConnectorContract, ContractTransport
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderRequest,
    OrderStatus,
    OrderType,
)

from .client import SsiConnector
from .models import STATUS_MAP
from .orders import request_id_for
from .signing import encode_body

__all__ = [
    "AUTH_CODE",
    "CONSUMER_ID",
    "CONSUMER_SECRET",
    "KEY_TEXT",
    "MARKER",
    "ContractCase",
    "SsiMock",
    "fixture",
]

FIXTURES = Path(__file__).parent / "fixtures"
ACCOUNT_NO = "ACCOUNT-PLACEHOLDER"
AUTH_CODE = "864209"
_BASE_TIME = datetime(2026, 3, 2, 7, 0, tzinfo=UTC)
T = TypeVar("T")


def run(coro: Coroutine[Any, Any, T]) -> T:
    """Run one async test body on its own loop."""
    return asyncio.run(coro)


DEFAULT_OPTIONS = {
    "account_no": ACCOUNT_NO,
    "symbols": "SSI:hose,PVS:hnx,ACB:upcom",
    "device_id": "test-device-01",
    "two_factor_type": "1",
}
_TERMINAL = {OrderStatus.FILLED, OrderStatus.CANCELED, OrderStatus.REJECTED, OrderStatus.EXPIRED}


def fixture(name: str) -> Any:
    """Load ``fixtures/<name>.json`` with venue numbers kept as ``Decimal``."""
    text = (FIXTURES / f"{name}.json").read_text(encoding="utf-8")
    return json.loads(text, parse_float=Decimal)


def _base64_int(value: int) -> str:
    size = max((value.bit_length() + 7) // 8, 1)
    return base64.b64encode(value.to_bytes(size, "big")).decode()


def _generate_key() -> tuple[str, rsa.RSAPrivateKey]:
    """One throwaway RSA key in SSI's wire form; generated, never committed."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = key.private_numbers()
    xml = (
        "<RSAKeyValue>"
        f"<Modulus>{_base64_int(numbers.public_numbers.n)}</Modulus>"
        f"<Exponent>{_base64_int(numbers.public_numbers.e)}</Exponent>"
        f"<D>{_base64_int(numbers.d)}</D>"
        f"<P>{_base64_int(numbers.p)}</P>"
        f"<Q>{_base64_int(numbers.q)}</Q>"
        "</RSAKeyValue>"
    )
    return base64.b64encode(xml.encode("utf-8")).decode("ascii"), key


KEY_TEXT, PUBLIC_KEY = _generate_key()
MARKER = KEY_TEXT[100:124]
CONSUMER_ID = f"cid-{MARKER}"
CONSUMER_SECRET = f"secret-{MARKER}"


def make_connector(
    mock: SsiMock | None = None,
    *,
    options: dict[str, str] | None = None,
    fields: dict[str, str] | None = None,
) -> tuple[SsiConnector, SsiMock]:
    """A connector wired to ``mock`` with the test credentials and options."""
    venue = mock or SsiMock()
    config = ConnectorConfig(
        connector_id="ssi",
        account="main",
        environment=Environment.LIVE,
        fields=fields
        or {
            "consumer_id": CONSUMER_ID,
            "consumer_secret": CONSUMER_SECRET,
            "private_key": KEY_TEXT,
        },
        options=dict(DEFAULT_OPTIONS if options is None else options),
    )
    http = httpx.AsyncClient(transport=httpx.MockTransport(venue.handler))
    return SsiConnector(config, http=http, clock=venue.clock), venue


async def login(connector: SsiConnector) -> None:
    """Connect and walk credentials -> Smart OTP with the test code."""
    await connector.connect()
    step = await connector.auth(
        {"consumer_id": CONSUMER_ID, "consumer_secret": CONSUMER_SECRET, "private_key": KEY_TEXT}
    )
    assert step is not None
    assert step.id == "challenge"
    assert await connector.auth({"method": "Smart OTP", "code": AUTH_CODE}) is None
    assert connector.authenticated


def _reply(status: int, body: Any, headers: dict[str, str] | None = None) -> httpx.Response:
    headers = {"content-type": "application/json", **(headers or {})}
    return httpx.Response(status, content=encode_body(body), headers=headers)


class SsiMock:
    """The venue behind ``httpx.MockTransport(mock.handler)``."""

    def __init__(self) -> None:
        self.base_time = _BASE_TIME
        self._offset = timedelta(0)
        self.account_no = ACCOUNT_NO
        self.writes = 0
        self.hosts: list[str] = []
        self.headers: list[dict[str, str]] = []
        self.venue_statuses: Mapping[str, OrderStatus] = {
            **STATUS_MAP,
            "A_WORD_SSI_NEVER_SENT": OrderStatus.UNKNOWN,
        }
        self.tokens: dict[str, str] = {}
        self.read_types: list[int] = []
        self.trade_types: list[int] = []
        self.otp_requests = 0
        self.last_signed_body: bytes | None = None
        self.last_signature: str | None = None
        self.echo_order_headers = False
        self.echo_token_secret = False
        self._empty_next_query = False
        self._cancel_gone_next = False
        self.last_order_body: dict[str, Any] | None = None
        self.last_cancel_body: dict[str, Any] | None = None
        self._saved_code = False
        self._injected: str | None = None
        self._orders: dict[str, dict[str, Any]] = {}
        self._by_request: dict[str, str] = {}
        self._next_order = 1
        self._marks = {"SSI": Decimal("120000"), "PVS": Decimal("15000"), "ACB": Decimal("25000")}

    # ------------------------------------------------------------------ ContractTransport surface

    def clock(self) -> datetime:
        """The connector's injected clock."""
        return self.base_time + self._offset

    def inject(self, kind: str) -> None:
        """Fail the next matching call: rate_limited, unavailable, rejected or halted."""
        if kind not in {"rate_limited", "unavailable", "rejected", "halted"}:
            raise ValueError(kind)
        self._injected = kind

    def expire_challenge(self) -> None:
        """Advance the clock past the five-minute authentication-code window."""
        self._offset += timedelta(minutes=10)

    def echo_next_order_headers(self) -> None:
        """Make the next NewOrder error echo its Authorization and X-Signature headers."""
        self.echo_order_headers = True

    def echo_next_token_secret(self) -> None:
        """Make the next token error echo the posted consumerSecret."""
        self.echo_token_secret = True

    def empty_next_query(self) -> None:
        """Answer the next query with an empty HTTP 204 (SSI's "no such client" shape)."""
        self._empty_next_query = True

    def reject_next_cancel(self) -> None:
        """Answer the next CancelOrder with SSI's order-gone error."""
        self._cancel_gone_next = True

    def advance(self, delta: timedelta) -> None:
        """Move the venue clock (token and challenge expiry tests)."""
        self._offset += delta

    def forget_saved_code(self) -> None:
        """Forget the authentication code, as an account that never chose ``isSave`` would."""
        self._saved_code = False

    def fill(self, client_order_id: str, filled_qty: int, average: Decimal) -> None:
        """Set an order's cumulative fill, as the venue's order book eventually reports it."""
        order_id = self._by_request.get(request_id_for(client_order_id))
        if order_id is None:
            raise KeyError(client_order_id)
        order = self._orders[order_id]
        order["filledQty"] = filled_qty
        order["avgPrice"] = average
        order["orderStatus"] = "FF" if filled_qty >= int(order["quantity"]) else "PF"
        order["modifiedTime"] = self._now_ms()

    def fill_one(self, client_order_ids: Sequence[str]) -> str:
        """Fill exactly one open order among ``client_order_ids``; return its client order id."""
        for client_order_id in client_order_ids:
            order_id = self._by_request.get(request_id_for(client_order_id))
            order = self._orders.get(order_id or "")
            if order is None or str(order["orderStatus"]) not in {"Qu", "PF"}:
                continue
            symbol = str(order["instrumentID"])
            mark = self._marks.get(symbol, Decimal(str(order["price"])))
            self.fill(client_order_id, int(order["quantity"]), mark)
            return client_order_id
        raise KeyError(next(iter(client_order_ids), "no open order"))

    def force_venue_status(self, client_order_id: str, raw: str) -> None:
        """Set the venue status word of the order created for ``client_order_id``."""
        order_id = self._by_request.get(request_id_for(client_order_id))
        if order_id is None:
            raise KeyError(client_order_id)
        self._orders[order_id]["orderStatus"] = raw
        self._orders[order_id]["modifiedTime"] = self._now_ms()

    # ------------------------------------------------------------------ helpers

    def _now_ms(self) -> int:
        return int(self.clock().timestamp() * 1000)

    def _error(self, name: str) -> httpx.Response:
        entry = fixture("errors")[name]
        return _reply(entry["http"], entry["body"], entry.get("headers"))

    def _body(self, request: httpx.Request) -> dict[str, Any] | None:
        try:
            document = json.loads(request.content.decode("utf-8"), parse_float=Decimal)
        except (UnicodeDecodeError, ValueError):
            return None
        return document if isinstance(document, dict) else None

    def _verify_signature(self, request: httpx.Request) -> bool:
        signature = request.headers.get("X-Signature")
        if not signature:
            return False
        self.last_signature = signature
        self.last_signed_body = request.content
        try:
            PUBLIC_KEY.public_key().verify(
                bytes.fromhex(signature),
                request.content,
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
        except (InvalidSignature, ValueError):
            return False
        return True

    def _scope(self, request: httpx.Request) -> str | None:
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return None
        return self.tokens.get(header.removeprefix("Bearer ").strip())

    def _issue(self, scope: str) -> str:
        payload = {
            "sub": f"{scope}-token",
            "exp": int((self.clock() + timedelta(hours=8)).timestamp()),
            "jti": str(len(self.tokens) + 1),
        }

        def segment(document: dict[str, Any]) -> str:
            raw = json.dumps(document, separators=(",", ":")).encode()
            return base64.urlsafe_b64encode(raw).decode().rstrip("=")

        token = f"{segment({'alg': 'RS256', 'typ': 'JWT'})}.{segment(payload)}.c2ln"
        self.tokens[token] = scope
        return token

    # ------------------------------------------------------------------ routing

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.hosts.append(request.url.host)
        self.headers.append(dict(request.headers))
        path = request.url.path
        if self._injected in {"rate_limited", "unavailable"}:
            kind, self._injected = self._injected, None
            return self._error(kind)
        if path.endswith("/AccessToken"):
            return self._access_token(request)
        if path.endswith("/GetOTP"):
            return self._get_otp(request)
        scope = self._scope(request)
        if scope is None:
            return _reply(401, {"message": "Unauthorized", "status": 401, "data": None})
        if path.endswith("/NewOrder"):
            if scope != "trade":
                return _reply(401, {"message": "Unauthorized", "status": 401, "data": None})
            return self._new_order(request)
        if path.endswith("/CancelOrder"):
            if scope != "trade":
                return _reply(401, {"message": "Unauthorized", "status": 401, "data": None})
            return self._cancel_order(request)
        params = dict(request.url.params)
        if self._empty_next_query:
            self._empty_next_query = False
            return httpx.Response(204)
        if params.get("account") != self.account_no:
            return self._error("bad_account")
        if path.endswith("/orderBook"):
            return self._order_book()
        if path.endswith("/cashAcctBal"):
            return _reply(200, fixture("cash_acct_bal")["response"]["body"])
        if path.endswith("/stockPosition"):
            return _reply(200, fixture("stock_position")["response"]["body"])
        return _reply(404, {"message": "Not found", "status": 404, "data": None})

    # ------------------------------------------------------------------ token endpoints

    def _access_token(self, request: httpx.Request) -> httpx.Response:
        body = self._body(request)
        if body is None:
            return self._error("bad_code")
        if self.echo_token_secret:
            self.echo_token_secret = False
            return _reply(
                200,
                {
                    "message": f"rejected secret {body.get('consumerSecret')} for {CONSUMER_ID}",
                    "status": 503,
                    "data": None,
                },
            )
        if body.get("consumerID") != CONSUMER_ID or body.get("consumerSecret") != CONSUMER_SECRET:
            return self._error("bad_credentials")
        save = body.get("isSave")
        code = body.get("code")
        two_factor = int(body.get("twoFactorType", 1))
        if save:
            self.trade_types.append(two_factor)
            if code is None:
                if not self._saved_code:
                    return self._error("bad_code")
            else:
                if code != AUTH_CODE:
                    return self._error("bad_code")
                self._saved_code = True
            token = self._issue("trade")
        else:
            self.read_types.append(two_factor)
            token = self._issue("read")
        return _reply(200, {"message": "Success", "status": 200, "data": {"accessToken": token}})

    def _get_otp(self, request: httpx.Request) -> httpx.Response:
        body = self._body(request)
        if body is None:
            return self._error("bad_credentials")
        if body.get("consumerID") != CONSUMER_ID or body.get("consumerSecret") != CONSUMER_SECRET:
            return self._error("bad_credentials")
        self.otp_requests += 1
        return _reply(200, fixture("get_otp")["response"]["body"])

    # ------------------------------------------------------------------ order endpoints

    def _new_order(self, request: httpx.Request) -> httpx.Response:
        self.writes += 1
        if self._injected in {"rejected", "halted"}:
            kind, self._injected = self._injected, None
            return self._error(kind)
        if not self._verify_signature(request):
            return _reply(400, {"message": "Unauthorized signature", "status": 400, "data": None})
        if self.echo_order_headers:
            self.echo_order_headers = False
            echoed = (
                f"{request.headers.get('Authorization', '')} "
                f"{request.headers.get('X-Signature', '')}"
            )
            return _reply(
                200,
                {"message": f"ORD006: denied request {echoed}", "status": 400, "data": None},
            )
        body = self._body(request)
        if body is None:
            return self._error("bad_code")
        self.last_order_body = body
        request_id = body.get("requestID")
        if not isinstance(request_id, str) or not request_id.isdigit() or len(request_id) != 8:
            return _reply(
                200,
                {"message": "ORD006: Invalid parameters: requestID", "status": 400, "data": None},
            )
        if request_id in self._by_request:
            return self._error("duplicate_request_id")
        symbol = str(body.get("instrumentID", "")).upper()
        mark = self._marks.get(symbol)
        if mark is None:
            return _reply(
                200,
                {"message": "ORD001: Security ticker does not exist.", "status": 400, "data": None},
            )
        price = Decimal(str(body.get("price", "0")))
        quantity = int(body.get("quantity", 0))
        order_id = f"ORDER-{self._next_order:04d}"
        self._next_order += 1
        self._by_request[request_id] = order_id
        now = self._now_ms()
        order: dict[str, Any] = {
            "uniqueID": str(1000000 + self._next_order),
            "orderID": order_id,
            "buySell": body.get("buySell", "B"),
            "price": price,
            "quantity": quantity,
            "filledQty": 0,
            "orderStatus": "Qu",
            "marketID": "VN",
            "inputTime": str(now),
            "modifiedTime": str(now),
            "instrumentID": symbol,
            "orderType": "LO",
            "cancelQty": 0,
            "avgPrice": Decimal("0"),
            "isForcesell": "F",
            "isShortsell": "F",
            "rejectReason": None,
        }
        crossing = (body.get("buySell") == "B" and price >= mark) or (
            body.get("buySell") == "S" and price <= mark
        )
        if crossing:
            order["orderStatus"] = "FF"
            order["filledQty"] = quantity
            order["avgPrice"] = mark
        self._orders[order_id] = order
        return _reply(
            200,
            {
                "message": "Success",
                "status": 200,
                "data": {
                    "requestID": request_id,
                    "requestData": {
                        "instrumentID": symbol,
                        "market": body.get("market"),
                        "buySell": body.get("buySell"),
                        "orderType": body.get("orderType"),
                        "channelID": body.get("channelID"),
                        "price": price,
                        "quantity": quantity,
                        "account": self.account_no,
                        "requestID": request_id,
                    },
                },
            },
        )

    def _cancel_order(self, request: httpx.Request) -> httpx.Response:
        self.writes += 1
        if self._cancel_gone_next:
            self._cancel_gone_next = False
            return self._error("cancel_gone")
        if not self._verify_signature(request):
            return _reply(400, {"message": "Unauthorized signature", "status": 400, "data": None})
        body = self._body(request)
        if body is None:
            return self._error("cancel_gone")
        self.last_cancel_body = body
        order = self._orders.get(str(body.get("orderID", "")))
        if order is None or order["orderStatus"] in {
            "FF",
            "FFPC",
            "CL",
            "RJ",
            "EX",
        }:
            return self._error("cancel_gone")
        order["orderStatus"] = "CL"
        order["modifiedTime"] = self._now_ms()
        return _reply(
            200,
            {
                "message": "Success",
                "status": 200,
                "data": {"requestData": {"orderID": order["orderID"], "account": self.account_no}},
            },
        )

    def _order_book(self) -> httpx.Response:
        rows = [self._orders[key] for key in sorted(self._orders)]
        return _reply(
            200,
            {
                "message": "Success",
                "status": 200,
                "data": {"account": self.account_no, "orders": rows},
            },
        )


class ContractCase(ConnectorContract):
    """The core contract suite over ``SsiConnector`` and ``SsiMock`` (LIVE-only venue)."""

    connector_class: ClassVar[type[SsiConnector]] = SsiConnector
    secret_marker: ClassVar[str] = MARKER

    def sample_order(
        self,
        instrument: Any,
        client_order_id: str,
        *,
        kind: Any = OrderType.LIMIT,
    ) -> OrderRequest:
        """Distinct prices for the contract's binding cases.

        SSI's ``orderBook`` cannot attribute two identical orders, so a correct connector reports
        them ``UNKNOWN``. The core suite's ``sample_order`` differs only by ``client_order_id``;
        this override keeps each contract order attributable while the venue tests cover the
        ambiguous pair explicitly.
        """
        order = super().sample_order(instrument, client_order_id, kind=kind)
        if kind is not OrderType.LIMIT or order.limit_price is None:
            return order
        index = getattr(self, "_sample_index", 0)
        self._sample_index = index + 1
        step = Decimal("100")
        return replace(order, limit_price=order.limit_price + step * index)

    def credentials(self) -> dict[str, str]:
        return {
            "consumer_id": CONSUMER_ID,
            "consumer_secret": CONSUMER_SECRET,
            "private_key": KEY_TEXT,
        }

    def bad_credentials(self) -> dict[str, str]:
        return {**self.credentials(), "consumer_secret": f"wrong-{MARKER}"}

    def answers(self) -> dict[str, dict[str, str]]:
        return {"challenge": {"method": "Smart OTP", "code": AUTH_CODE}}

    @pytest.fixture
    def mock(self) -> SsiMock:
        return SsiMock()

    @pytest.fixture
    def config(self, mock: SsiMock) -> ConnectorConfig:
        return ConnectorConfig(
            connector_id="ssi",
            account="main",
            environment=Environment.LIVE,
            fields=self.credentials(),
            options=dict(DEFAULT_OPTIONS, account_no=mock.account_no),
        )

    @pytest.fixture
    def connector(self, config: ConnectorConfig, mock: SsiMock) -> SsiConnector:
        http = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
        return SsiConnector(config, http=http, clock=mock.clock)

    @pytest.fixture
    def transport(self, mock: SsiMock) -> ContractTransport:
        return mock

    async def _fill_orders(self, connector: Any, instrument: Any, count: int) -> None:
        """Fill by crossing the mock's mark with LIMIT orders; SSI has no MARKET order."""
        price = instrument.tick_size * Decimal("50000")
        for index in range(count):
            order: OrderRequest = self.sample_order(instrument, f"fill-{index}")
            await connector.submit(replace(order, limit_price=price))

    async def _probe_service_fence(self, cls: type[Connector], tmp_path: Path) -> None:
        """Core's 28(c) with a base URL for the synthetic sandbox half it fabricates.

        SSI is LIVE-only, so its ``base_urls`` has no SANDBOX entry; the core probe builds a
        sandbox-only subclass of the class under test and constructs it. The probe's subject is
        the service's resolution, not the URL, so supply one for that test-only class.
        """
        sandbox_urls = {**cls.base_urls, Environment.SANDBOX: "https://sandbox.fence.invalid"}
        probe = type(f"{cls.__name__}FenceBase", (cls,), {"base_urls": sandbox_urls})
        await super()._probe_service_fence(probe, tmp_path)

    def test_22d_base_url_is_normalized(
        self,
        connector: Connector,
        config: ConnectorConfig,
    ) -> None:
        """C9 with the mock transport: the core probe must never open a socket."""
        canonical = connector.resolve_base_url(config.environment)
        if canonical is None:
            pytest.skip("the connector resolves no base URL")
        assert not canonical.endswith("/")
        for suffix in ("/", "//"):
            dirty = replace(config, base_url=f"{canonical}{suffix}")
            probe = SsiMock()
            http = httpx.AsyncClient(
                base_url=canonical, transport=httpx.MockTransport(probe.handler)
            )
            variant = self.connector_class(dirty, http=http, clock=probe.clock)
            try:
                assert variant.resolve_base_url(config.environment) == canonical
                asyncio.run(self._exercise_every_request(variant))
            finally:
                asyncio.run(http.aclose())
