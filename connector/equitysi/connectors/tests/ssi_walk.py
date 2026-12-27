"""Every request the SSI connector makes on one walk, written down as ``fixtures/requests/ssi.json``.

``scripts/save_requests.py`` of the repository saves the other four connectors; its desks have no SSI,
so this module does the same for it: sign-in, reads, orders, cancels, fills, a second process, the
failures of the venue and 1,000 drawn orders, on ``SsiMock`` with its fixed clock and made-up keys.
Nothing is sent. The file was written from 0.1.2, before the package held its own wire code, and is
not written again to make a test pass:

    python tests/ssi_walk.py > tests/fixtures/requests/ssi.json

The mock makes an RSA key per run, so a signature is checked against the body it signs and shown as
those words. A made-up credential stands as its field name in braces, a token as its number.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
import sys
from collections.abc import Awaitable, Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

import httpx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.models import OrderRequest, OrderType, Side, TimeInForce

from vector_trading_connectors.ssi import SsiConnector
from vector_trading_connectors.ssi.testing import (
    AUTH_CODE,
    CONSUMER_ID,
    CONSUMER_SECRET,
    KEY_TEXT,
    PUBLIC_KEY,
    SsiMock,
    make_connector,
)

SCHEMA = "vth.connector.requests.v1"
SEED = 5504
DRAWN = 1000
BLOCK = 100
#: Headers that are the HTTP client's own.
_DEFAULTS = ("accept-encoding", "connection", "host", "user-agent")
FIELDS = {
    "consumer_id": CONSUMER_ID,
    "consumer_secret": CONSUMER_SECRET,
    "private_key": KEY_TEXT,
}
Answer = Callable[[httpx.Request], httpx.Response | None]


class Seat:
    """One connector in front of one ``SsiMock``, with every request it sends on ``tape``."""

    def __init__(self, mock: SsiMock | None = None, fields: dict[str, str] | None = None) -> None:
        self.mock = mock or SsiMock()
        self.tape: list[httpx.Request] = []
        self.answer: Answer | None = None
        self.fields = fields or FIELDS
        config = make_connector(self.mock, fields=dict(self.fields))[0].config
        http = httpx.AsyncClient(transport=httpx.MockTransport(self._handle))
        self.connector = SsiConnector(config, http=http, clock=self.mock.clock)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.tape.append(request)
        answered = self.answer(request) if self.answer is not None else None
        return self.mock.handler(request) if answered is None else answered

    @property
    def orders(self) -> list[httpx.Request]:
        return [request for request in self.tape if is_order(request)]

    async def sign_in(self) -> None:
        await self.connector.connect()
        await self.connector.auth(dict(self.fields))
        await self.connector.auth({"method": "SMS OTP"})
        await self.connector.auth({"method": "SMS OTP", "code": AUTH_CODE})

    def shown(self, request: httpx.Request) -> dict[str, Any]:
        """One request as the document shows it."""
        tokens = {token: f"{{token {n}}}" for n, token in enumerate(self.mock.tokens, start=1)}
        body = request.content
        headers = []
        for raw_name, raw_value in request.headers.raw:
            name, value = raw_name.decode("latin-1"), raw_value.decode("latin-1")
            if name.lower() in _DEFAULTS:
                continue
            if name.lower() == "x-signature":
                assert value == PUBLIC_KEY.sign(body, padding.PKCS1v15(), hashes.SHA256()).hex()
                value = "RSA PKCS1v15 SHA-256 of the body, in hex"
            headers.append([name, _named(value, tokens)])
        query = request.url.query.decode("ascii")
        document: dict[str, Any] = {
            "method": request.method,
            "url": str(request.url).partition("?")[0],
            "query": query.split("&") if query else [],
            "headers": headers,
        }
        if body:
            document["body"] = _named(body.decode("utf-8"), {})
        return document


def is_order(request: httpx.Request) -> bool:
    return request.method == "POST" and request.url.path.endswith("/NewOrder")


def lost(request: httpx.Request) -> httpx.Response | None:
    """An order that left and got no answer within the time limit."""
    if is_order(request):
        raise httpx.ReadTimeout("no answer", request=request)
    return None


def _named(text: str, tokens: dict[str, str]) -> str:
    hidden = {"consumer_id": CONSUMER_ID, "consumer_secret": CONSUMER_SECRET}
    known = {**{value: f"{{{name}}}" for name, value in hidden.items()}, **tokens}
    for value, name in known.items():
        text = text.replace(value, name)
    return text


def order(order_id: str, **changes: Any) -> OrderRequest:
    """A good order that rests in the book: BUY 100 SSI at 100,000 VND."""
    fields: dict[str, Any] = {
        "client_order_id": order_id,
        "symbol": "SSI",
        "side": Side.BUY,
        "type": OrderType.LIMIT,
        "qty": Decimal("100"),
        "limit_price": Decimal("100000"),
        "tif": TimeInForce.DAY,
    }
    return OrderRequest(**{**fields, **changes})


def draw(rng: random.Random, order_id: str) -> OrderRequest:
    """A valid order on one of the three exchanges, on a tick that each of them has."""

    def pick(low: int, high: int) -> int:
        return low + int(rng.random() * (high - low + 1))

    return order(
        order_id,
        symbol=("SSI", "PVS", "ACB")[pick(0, 2)],
        side=(Side.BUY, Side.SELL)[pick(0, 1)],
        qty=Decimal(100 * pick(1, 50)),
        limit_price=Decimal(100 * pick(100, 2000)),
    )


async def drawn(count: int = DRAWN) -> list[list[dict[str, Any]]]:
    """The requests of ``count`` drawn orders, the same orders in every run."""
    rng, found = random.Random(SEED), []  # noqa: S311 - drawn test orders, not a key
    for start in range(0, count, BLOCK):
        seat = Seat()
        await seat.sign_in()
        for number in range(start, min(start + BLOCK, count)):
            before = len(seat.tape)
            await seat.connector.submit(draw(rng, f"drawn{number}"))
            found.append([seat.shown(request) for request in seat.tape[before:]])
        await seat.connector.close()
    return found


async def _walk() -> dict[str, Any]:
    steps: list[dict[str, Any]] = []

    async def step(seat: Seat, name: str, call: Callable[[], Awaitable[Any]]) -> Any:
        before, result = len(seat.tape), None
        try:
            result = await call()
            ended = "ok"
        except ConnectorError as exc:
            ended = exc.code
        sent = [seat.shown(request) for request in seat.tape[before:]]
        steps.append({"step": name, "ended": ended, "requests": sent})
        return result

    seat = Seat()
    connector = seat.connector

    async def submit(name: str, order_id: str, **changes: Any) -> None:
        await step(seat, name, lambda: connector.submit(order(order_id, **changes)))

    await step(seat, "sign in", seat.sign_in)
    for name in ("doctor", "account", "instruments"):
        await step(seat, name, getattr(connector, name))
    await step(seat, "constraints", lambda: connector.constraints("SSI"))
    await submit("BUY on HOSE", "buy")
    await submit("SELL on HNX", "sell", side=Side.SELL, symbol="PVS", limit_price=Decimal("15100"))
    await submit("BUY on UPCOM", "upcom", symbol="ACB", limit_price=Decimal("24900"))
    await submit("the same order again", "buy")
    await submit("the same id with other content", "buy", qty=Decimal("200"))
    await submit("a quantity between two lots", "offstep", qty=Decimal("150"))
    await submit("a price between two ticks", "offtick", limit_price=Decimal("100050"))
    await submit("a market order", "market", type=OrderType.MARKET, limit_price=None)
    await submit("reduce only", "reduce", reduce_only=True)
    await step(seat, "open orders", connector.open_orders)
    await step(seat, "cancel", lambda: connector.cancel("buy"))
    await step(seat, "cancel again", lambda: connector.cancel("buy"))
    await step(seat, "cancel an id that was never sent", lambda: connector.cancel("never"))
    for number in range(3):
        await submit("an order to fill", f"fill{number}", qty=Decimal(100 * (number + 2)))
        seat.mock.fill_one([f"fill{number}"])
    cursor = None
    for _ in range(3):
        at = cursor
        page = await step(seat, "fills", lambda at=at: connector.fills_since(at))
        cursor = page.cursor
    await step(seat, "cancel a filled order", lambda: connector.cancel("fill0"))
    later = Seat(seat.mock)
    await step(later, "next process: sign in", later.sign_in)
    await step(later, "next process: open orders", later.connector.open_orders)
    await step(later, "next process: cancel", lambda: later.connector.cancel("ORDER-0002"))
    seat.mock.advance(timedelta(hours=8))
    await step(seat, "renew the tokens", connector.refresh)

    for failure in ("rate_limited", "unavailable", "rejected", "halted", "lost"):
        seat = Seat()
        failing = seat.connector
        await seat.sign_in()
        if failure == "lost":
            seat.answer = lost
        else:
            seat.mock.inject(failure)
        await step(seat, f"{failure}: order", lambda c=failing: c.submit(order("failing")))
        seat.answer = None
        await step(seat, f"{failure}: open orders", failing.open_orders)
    wrong = Seat(fields={**FIELDS, "consumer_secret": "wrong-secret"})
    await step(wrong, "a wrong secret: sign in", wrong.sign_in)

    orders = await drawn()
    blocks = [digest(orders[at : at + BLOCK]) for at in range(0, len(orders), BLOCK)]
    return {
        "steps": steps,
        "drawn": {"seed": SEED, "orders": len(orders), "sha256_per_100": blocks},
    }


def digest(requests: list[Any]) -> str:
    text = json.dumps(requests, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def record() -> dict[str, Any]:
    """Every request ``SsiConnector`` makes on the walk, and the digest of the drawn orders'."""
    return asyncio.run(_walk())


if __name__ == "__main__":
    document = {"schema": SCHEMA, "venue": "ssi", "connectors": {"ssi": record()}}
    sys.stdout.write(json.dumps(document, ensure_ascii=True, indent=1) + "\n")
