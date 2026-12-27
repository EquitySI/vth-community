"""The four venues as the tests see them: what an order request looks like there, a good order, and
a connector seated in front of the venue's stand-in with every request on a tape.

The words of a request are written here a second time, apart from the connector's own wire module, so
a test that reads them does not repeat the code it checks.
"""

from __future__ import annotations

import asyncio
import json
import random
import re
from collections.abc import Callable, Coroutine, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal
from types import ModuleType
from typing import Any, Final
from urllib.parse import parse_qsl

import httpx

from vector_trading.connectors.errors import (
    ConnectorError,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderRequest,
    OrderType,
    Side,
    TimeInForce,
)

ACCOUNT: Final = "main"
#: The drawn cases of a property, and the seed they come from.
CASES: Final = 1000
SEED: Final = 47
GOOD_TIFS: Final = (TimeInForce.GTC, TimeInForce.IOC, TimeInForce.FOK)


@dataclass(frozen=True)
class Desk:
    """One venue: its order requests and the range the drawn orders come from."""

    venue: str
    symbol: str
    currency: str
    tick: Decimal
    step: Decimal
    #: The lowest and the highest drawn price and quantity, in ticks and in steps.
    ticks: tuple[int, int]
    steps: tuple[int, int]
    price: Decimal
    qty: Decimal
    #: A quantity and a price between two steps and two ticks.
    off_step: Decimal
    off_tick: Decimal
    create: tuple[str, str]
    cancel: tuple[str, str]
    #: The names of symbol, side, type, price and quantity in a create request.
    keys: tuple[str, str, str, str, str]
    #: The venue's words for BUY, SELL, LIMIT and MARKET.
    words: tuple[str, str, str, str]
    tifs: tuple[TimeInForce, ...] = GOOD_TIFS
    types: tuple[OrderType, ...] = (OrderType.LIMIT, OrderType.MARKET)
    #: The headers a request of the demo environment must have.
    marker: Mapping[str, str] = field(default_factory=dict)
    #: What the class raises when no answer came to an order. DNSE's says so in its message; the
    #: connector service refuses the same id again for each of them.
    lost: type[ConnectorError] = UnknownOrderState
    #: The word the venue uses for a filled order.
    filled: str = "Filled"

    def matches(self, rule: tuple[str, str], request: httpx.Request) -> bool:
        return request.method == rule[0] and re.fullmatch(rule[1], request.url.path) is not None

    def sent(self, request: httpx.Request) -> dict[str, Any]:
        """The fields of an order request, each as the text the venue reads."""
        if request.content:
            fields: dict[str, Any] = json.loads(request.content, parse_int=str, parse_float=str)
            return fields
        return dict(parse_qsl(request.url.query.decode()))

    def order(self, order_id: str, **changes: Any) -> OrderRequest:
        """A good order: BUY LIMIT, open until it is filled or cancelled."""
        good = OrderRequest(
            order_id, self.symbol, Side.BUY, OrderType.LIMIT, self.qty, self.price, self.tifs[0]
        )
        return replace(good, **changes)

    def draw(self, rng: random.Random, order_id: str) -> OrderRequest:
        """A valid order. Only ``rng.random()`` is read: its numbers are the same on every Python."""

        def pick(low: int, high: int) -> int:
            return low + int(rng.random() * (high - low + 1))

        kind = self.types[pick(0, len(self.types) - 1)]
        limit = kind is OrderType.LIMIT
        return OrderRequest(
            client_order_id=order_id,
            symbol=self.symbol,
            side=(Side.BUY, Side.SELL)[pick(0, 1)],
            type=kind,
            qty=self.step * pick(*self.steps),
            limit_price=self.tick * pick(*self.ticks) if limit else None,
            tif=self.tifs[pick(0, len(self.tifs) - 1)] if limit else self.tifs[0],
        )


def _crypto(venue: str, symbol: str, **more: Any) -> Desk:
    return Desk(venue, symbol, "USDT", price=Decimal("20000"), qty=Decimal("0.005"), **more)


DESKS: Final[dict[str, Desk]] = {
    desk.venue: desk
    for desk in (
        _crypto(
            "binance",
            "BTCUSDT",
            tick=Decimal("0.01"),
            step=Decimal("0.00001"),
            ticks=(1_000_000, 3_000_000),
            steps=(100, 100_000),
            off_step=Decimal("0.005005"),
            off_tick=Decimal("20000.005"),
            create=("POST", r"/api/v3/order"),
            cancel=("DELETE", r"/api/v3/order"),
            keys=("symbol", "side", "type", "price", "quantity"),
            words=("BUY", "SELL", "LIMIT", "MARKET"),
            filled="FILLED",
        ),
        _crypto(
            "okx",
            "BTC-USDT",
            tick=Decimal("0.1"),
            step=Decimal("0.00000001"),
            ticks=(100_000, 600_000),
            steps=(100_000, 100_000_000),
            off_step=Decimal("0.005000005"),
            off_tick=Decimal("20000.05"),
            create=("POST", r"/api/v5/trade/order"),
            cancel=("POST", r"/api/v5/trade/cancel-order"),
            keys=("instId", "side", "ordType", "px", "sz"),
            words=("buy", "sell", "limit", "market"),
            marker={"x-simulated-trading": "1"},
            filled="filled",
        ),
        _crypto(
            "bybit",
            "BTCUSDT",
            tick=Decimal("0.1"),
            step=Decimal("0.000001"),
            ticks=(100_000, 300_000),
            steps=(1_000, 1_000_000),
            off_step=Decimal("0.0050005"),
            off_tick=Decimal("20000.05"),
            create=("POST", r"/v5/order/create"),
            cancel=("POST", r"/v5/order/cancel"),
            keys=("symbol", "side", "orderType", "price", "qty"),
            words=("Buy", "Sell", "Limit", "Market"),
        ),
        Desk(
            "dnse",
            "ACB",
            "VND",
            tick=Decimal("100"),
            step=Decimal("100"),
            ticks=(209, 281),
            steps=(1, 50),
            price=Decimal("25000"),
            qty=Decimal("100"),
            off_step=Decimal("150"),
            off_tick=Decimal("25050"),
            create=("POST", r"/accounts/[^/]+/orders"),
            cancel=("DELETE", r"/accounts/[^/]+/orders/[^/]+"),
            keys=("symbol", "side", "orderType", "price", "quantity"),
            words=("NB", "NS", "LO", ""),
            tifs=(TimeInForce.DAY,),
            types=(OrderType.LIMIT,),
            lost=VenueUnavailable,
        ),
    )
}


def _dnse(testing: ModuleType) -> Any:
    """DNSE's recorded answers with a price band around the recorded touch.

    The recorded security definition (about 1,000,000 VND) does not belong to the recorded quote
    (about 24,550 VND), so an order near that quote would be outside the band.
    """

    class Recorded(testing.DnseMock):  # type: ignore[misc, name-defined]
        def _secdef_reply(self, symbol: str) -> httpx.Response:
            if symbol != "ACB":
                return super()._secdef_reply(symbol)  # type: ignore[no-any-return]
            row = dict(testing.fixture("secdef")["response"]["body"][0])
            row.update(basicPrice=24.5, ceilingPrice=28.1, floorPrice=20.9)
            if self._injected == "halted":
                self._injected = None
                row["securityStatus"] = "HALT"
            return self._reply(200, [row])  # type: ignore[no-any-return]

    return Recorded(testing.MockClock())


def _bybit(testing: ModuleType, environment: Environment) -> Any:
    """Bybit's recorded answers with the touch dated now: its recorded time is months older than the
    recorded server time."""

    class Recorded(testing.BybitMock):  # type: ignore[misc, name-defined]
        def _ticker_reply(self, params: dict[str, str]) -> httpx.Response:
            reply = super()._ticker_reply(params)
            return httpx.Response(reply.status_code, json={**reply.json(), "time": self.server_ms})

    return Recorded(environment=environment)


def stand_in(desk: Desk, testing: ModuleType, environment: Environment) -> Any:
    """The venue's stand-in; ``testing`` is the venue's own ``testing`` module."""
    if desk.venue == "dnse":
        return _dnse(testing)
    if desk.venue == "bybit":
        return _bybit(testing, environment)
    if desk.venue == "okx":
        return testing.OkxMock(environment=environment)
    return testing.BinanceMock()


def fields_of(desk: Desk, testing: ModuleType) -> dict[str, str]:
    """The made-up key the stand-in knows."""
    fields = {"api_key": testing.API_KEY, "api_secret": testing.API_SECRET}
    return {**fields, "passphrase": testing.PASSPHRASE} if desk.venue == "okx" else fields


#: Answers a request in the venue's place, or returns ``None`` to let the stand-in answer.
Answer = Callable[[httpx.Request], httpx.Response | None]


class Seat:
    """One connector in front of one stand-in, with every request it sends on ``tape``.

    ``mock`` lets a second seat, a later process of the same home, sit at the same venue.
    """

    def __init__(
        self,
        desk: Desk,
        connector_class: type[Any],
        testing: ModuleType,
        *,
        mock: Any = None,
        fields: Mapping[str, str] | None = None,
        environment: Environment = Environment.SANDBOX,
    ) -> None:
        self.desk, self.testing = desk, testing
        self.mock = mock or stand_in(desk, testing, environment)
        self.clock = self.mock.clock if desk.venue == "dnse" else self.mock.client_clock
        self.tape: list[httpx.Request] = []
        self.answer: Answer | None = None
        config = ConnectorConfig(
            connector_id=connector_class.id,
            account=ACCOUNT,
            environment=environment,
            fields=dict(fields or fields_of(desk, testing)),
            options={"fills_page_size": "2"},
        )
        base = connector_class.base_urls[environment]
        http = httpx.AsyncClient(base_url=base, transport=httpx.MockTransport(self._handle))
        self.connector = connector_class(config, http=http, clock=self.clock)
        self.attach()

    def attach(self) -> None:
        """Let DNSE's stand-in, which sees no client id, ask this connector for the names."""
        if self.desk.venue == "dnse":
            self.mock.attach(self.connector)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.tape.append(request)
        answered = self.answer(request) if self.answer is not None else None
        return self.mock.handler(request) if answered is None else answered  # type: ignore[no-any-return]

    def fill_part(self, order: OrderRequest, venue_order_id: str, qty: Decimal) -> None:
        """Fill ``qty`` more of an open LIMIT order at its price: one execution of its own."""
        mock, price = self.mock, order.limit_price
        if self.desk.venue == "binance":
            row = mock._orders[int(venue_order_id)]
            mock._trade({**row, "origQty": str(qty)}, price)
            return
        row = mock._orders[venue_order_id]
        if self.desk.venue == "okx":
            mock._add_fill({**row, "sz": str(qty), "tradeId": str(len(mock._fills) + 1)}, price)
        elif self.desk.venue == "bybit":
            mock._execute({**row, "qty": str(qty)}, price)
        else:
            mock._sequence += 1
            done, at = int(row["fillQuantity"]) + int(qty), mock._stamp(mock._sequence)
            row.update(orderStatus="PartiallyFilled", fillQuantity=done, modifiedDate=at)
            report = dict(self.testing.fixture("execution")["response"]["body"]["reports"][0])
            report.update(
                lastQuantity=int(qty), fillQuantity=done, lastPrice=int(price),
                createdDate=at, modifiedDate=at,
            )  # fmt: skip
            mock._executions.setdefault(venue_order_id, []).append(report)

    @property
    def orders(self) -> list[httpx.Request]:
        return [r for r in self.tape if self.desk.matches(self.desk.create, r)]

    @property
    def cancels(self) -> list[httpx.Request]:
        return [r for r in self.tape if self.desk.matches(self.desk.cancel, r)]

    async def sign_in(self) -> None:
        """Every step of the venue's sign-in, with the stand-in's own passcode."""
        await self.connector.connect()
        step = await self.connector.auth(dict(self.connector.config.fields))
        if step is not None:
            await self.connector.auth({"otp_type": "email_otp"})
            code = {"otp_type": "email_otp", "passcode": self.testing.OTP_CODE}
            await self.connector.auth(code)


def run(work: Coroutine[Any, Any, Any]) -> Any:
    return asyncio.run(work)


async def outcome(call: Coroutine[Any, Any, Any]) -> tuple[str, Any]:
    """``("ok", result)`` or the code of the connector's error and the error."""
    try:
        return "ok", await call
    except ConnectorError as exc:
        return exc.code, exc
