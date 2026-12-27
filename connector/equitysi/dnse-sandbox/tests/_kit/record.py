"""Every request a connector class makes, written down: SPL-R1.

``record`` walks a class through sign-in, reads, orders, cancels, fills, a second process and the
failures of the venue, on the stand-in's recorded answers, with the stand-in's fixed clock, counted
nonces and made-up keys. The result is a plain document: ``shared/<venue>/fixtures/requests.json``
holds the one made from the core's class before the code moved, and each plugin's test compares its
own with it.

A request is its method, its URL without the query, the raw query split at ``&``, its headers in
order and its body. A header is left out only when it is the HTTP client's own default. A made-up
credential stands as its field name in braces and a base64 signature as the hex of the same bytes,
so no line of the document looks like a key.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import itertools
import json
import random
import re
import uuid
from collections.abc import Awaitable, Callable, Iterator, Sequence
from contextlib import contextmanager
from functools import cache
from types import ModuleType
from typing import Any, Final
from unittest import mock as patching

import httpx

from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.models import Environment, OrderType, Side

from .desk import Answer, Desk, Seat, fields_of

SCHEMA: Final = "vth.connector.requests.v1"
SEED: Final = 5503
DRAWN: Final = 1000
_BLOCK: Final = 100
_DEFAULTS: Final = ("accept", "accept-encoding", "connection", "host", "user-agent")
_BASE64: Final = re.compile(r"[A-Za-z0-9+/]{43}=")


@contextmanager
def counted_nonces() -> Iterator[None]:
    """``uuid.uuid4()`` counts from 1, so a signature with a nonce is the same in every run."""
    numbers = itertools.count(1)
    with patching.patch.object(uuid, "uuid4", lambda: uuid.UUID(int=next(numbers), version=4)):
        yield


@cache
def _client_headers() -> httpx.Headers:
    return httpx.AsyncClient(transport=httpx.MockTransport(lost)).headers


def _plain(text: str, fields: dict[str, str]) -> str:
    for name, value in fields.items():
        text = text.replace(value, f"{{{name}}}")
    if _BASE64.fullmatch(text):
        return f"base64 of {base64.b64decode(text).hex()}"
    return text


def document(request: httpx.Request, fields: dict[str, str]) -> dict[str, Any]:
    """One request as the document shows it."""
    default = _client_headers()
    headers = [
        [name.decode("latin-1"), _plain(value.decode("latin-1"), fields)]
        for name, value in request.headers.raw
        if not (
            (key := name.decode("latin-1").lower()) in _DEFAULTS
            and request.headers[key] == default.get(key, request.url.netloc.decode())
        )
    ]
    query = request.url.query.decode("ascii")
    shown: dict[str, Any] = {
        "method": request.method,
        "url": str(request.url).partition("?")[0],
        "query": [_plain(part, fields) for part in query.split("&")] if query else [],
        "headers": headers,
    }
    if request.content:
        shown["body"] = _plain(request.content.decode("utf-8"), fields)
    return shown


class _Log:
    """The steps of one walk: what was called, how it ended and what it sent."""

    def __init__(self) -> None:
        self.steps: list[dict[str, Any]] = []

    async def step(self, seat: Seat, name: str, call: Callable[[], Awaitable[Any]]) -> Any:
        before, result = len(seat.tape), None
        try:
            result = await call()
            ended = "ok"
        except ConnectorError as exc:
            ended = exc.code
        fields = fields_of(seat.desk, seat.testing)
        sent = [document(request, fields) for request in seat.tape[before:]]
        self.steps.append({"step": name, "ended": ended, "requests": sent})
        return result


def fails(
    seat: Seat, rule: tuple[str, str], answer: Callable[[httpx.Request], httpx.Response]
) -> Answer:
    """Answer every request of ``rule`` with ``answer`` and let the stand-in answer the others."""
    return lambda request: answer(request) if seat.desk.matches(rule, request) else None


def lost(request: httpx.Request) -> httpx.Response:
    """The request left and no answer came back within the time limit."""
    raise httpx.ReadTimeout("no answer", request=request)


async def _day(log: _Log, seat: Seat) -> None:
    desk, connector = seat.desk, seat.connector
    await log.step(seat, "sign in", seat.sign_in)
    for name in ("doctor", "account", "instruments"):
        await log.step(seat, name, getattr(connector, name))
    for name in ("instrument", "constraints", "quote"):
        await log.step(seat, name, lambda name=name: getattr(connector, name)(desk.symbol))
    if hasattr(connector, "market_gap"):
        await log.step(seat, "market gap", lambda: connector.market_gap(desk.symbol))

    async def submit(name: str, order_id: str, **changes: Any) -> None:
        order = desk.order(order_id, **changes)
        await log.step(seat, name, lambda: connector.submit(order))

    for tif in desk.tifs:
        for side in Side:
            name = f"{side.value} LIMIT {tif.value}"
            await submit(name, f"{side.value}{tif.value}", side=side, tif=tif)
    if OrderType.MARKET in desk.types:
        for side in Side:
            await submit(
                f"{side.value} MARKET", f"{side.value}MARKET",
                side=side, type=OrderType.MARKET, limit_price=None,
            )  # fmt: skip
    first = f"BUY{desk.tifs[0].value}"
    await submit("the same order again", first)
    await submit("the same id with other content", first, qty=desk.qty * 2)
    await submit("an id with a dash", "bot-1.order-2" if desk.venue == "dnse" else "bot-1-order-2")
    await submit("a quantity between two steps", "offstep", qty=desk.off_step)
    await submit("a price between two ticks", "offtick", limit_price=desk.off_tick)
    await submit("reduce only", "reduce", reduce_only=True)
    await log.step(seat, "open orders", connector.open_orders)
    await log.step(seat, "cancel", lambda: connector.cancel(first))
    await log.step(seat, "cancel again", lambda: connector.cancel(first))
    await log.step(seat, "cancel an id that was never sent", lambda: connector.cancel("never"))
    for number in range(3):
        await submit("an order to fill", f"fill{number}", qty=desk.qty * (number + 1))
        seat.mock.fill_one([f"fill{number}"])
    cursor = None
    for _ in range(4):
        at = cursor
        page = await log.step(seat, "fills", lambda at=at: connector.fills_since(at))
        cursor = page.cursor if page is not None else cursor
    await log.step(seat, "cancel a filled order", lambda: connector.cancel("fill0"))
    await _find(log, seat, "fill0")


async def _find(log: _Log, seat: Seat, order_id: str) -> None:
    if hasattr(seat.connector, "find_order"):
        order = seat.desk.order(order_id)
        await log.step(
            seat, "find an order", lambda: seat.connector.find_order(order, seat.clock())
        )


async def _next_process(log: _Log, seat: Seat, first: Seat) -> None:
    """A second process of the same home: it knows only what the home's journal tells it."""
    desk, connector = seat.desk, seat.connector
    orders = {name: desk.order(name) for name in ("open1", "open2", "done")}
    acks = {name: await first.connector.submit(order) for name, order in orders.items()}
    first.attach()
    first.mock.fill_one(["done"])
    seat.attach()
    await log.step(seat, "next process: sign in", seat.sign_in)
    if hasattr(connector, "remember_orders"):
        connector.remember_orders(
            {name: (acks[name].venue_order_id or "", order) for name, order in orders.items()}
        )
    await log.step(seat, "next process: open orders", connector.open_orders)
    await log.step(seat, "next process: cancel", lambda: connector.cancel("open1"))
    await log.step(seat, "next process: cancel a filled order", lambda: connector.cancel("done"))
    await log.step(seat, "next process: fills", lambda: connector.fills_since(None))
    if desk.venue != "dnse":  # DNSE keeps no client id, so there the journal answers a repeat
        again = orders["open2"]
        await log.step(seat, "next process: the same order", lambda: connector.submit(again))
    await _find(log, seat, "open2")


async def _failure(log: _Log, seat: Seat, name: str) -> None:
    connector, order = seat.connector, seat.desk.order("failing")
    await seat.sign_in()
    if name == "lost":
        seat.answer = fails(seat, seat.desk.create, lost)
    elif name == "quota_used_up":
        seat.mock.limit_next("POST", name)
    else:
        seat.mock.inject(name)
    await log.step(seat, f"{name}: order", lambda: connector.submit(order))
    seat.answer = None
    await log.step(seat, f"{name}: open orders", connector.open_orders)
    await log.step(seat, f"{name}: the same order", lambda: connector.submit(order))


async def _refused_key(log: _Log, seat: Seat) -> None:
    await log.step(seat, "a wrong secret: sign in", seat.sign_in)


async def drawn(
    desk: Desk, connector_class: type[Any], testing: ModuleType, environment: Environment,
    count: int = DRAWN,
) -> list[list[dict[str, Any]]]:  # fmt: skip
    """The requests of ``count`` drawn orders, the same orders in every run."""
    rng, found = random.Random(SEED), []
    fields = fields_of(desk, testing)
    for start in range(0, count, _BLOCK):
        seat = Seat(desk, connector_class, testing, environment=environment)
        await seat.sign_in()
        for number in range(start, min(start + _BLOCK, count)):
            before = len(seat.tape)
            await seat.connector.submit(desk.draw(rng, f"drawn{number}"))
            found.append([document(request, fields) for request in seat.tape[before:]])
        await seat.connector.close()
    return found


def digest(requests: Sequence[Any]) -> str:
    text = json.dumps(requests, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


async def _walk(
    desk: Desk, cls: type[Any], testing: ModuleType, environment: Environment
) -> dict[str, Any]:
    log = _Log()

    def seat(**more: Any) -> Seat:
        return Seat(desk, cls, testing, environment=environment, **more)

    await _day(log, seat())
    first = seat()
    await first.sign_in()
    await _next_process(log, seat(mock=first.mock), first)
    failures = ["rate_limited", "unavailable", "rejected", "halted", "lost"]
    for name in failures + (["quota_used_up"] if desk.venue == "dnse" else []):
        await _failure(log, seat(), name)
    wrong = {**fields_of(desk, testing), "api_secret": "wrong-secret"}
    await _refused_key(log, seat(fields=wrong))
    orders = await drawn(desk, cls, testing, environment)
    blocks = [digest(orders[at : at + _BLOCK]) for at in range(0, len(orders), _BLOCK)]
    return {
        "steps": log.steps,
        "drawn": {"seed": SEED, "orders": len(orders), "sha256_per_100": blocks},
    }


def record(
    desk: Desk,
    connector_class: type[Any],
    testing: ModuleType,
    environment: Environment = Environment.SANDBOX,
) -> dict[str, Any]:
    """Every request ``connector_class`` makes on the walk, and the digest of the drawn orders'."""
    with counted_nonces():
        return asyncio.run(_walk(desk, connector_class, testing, environment))
