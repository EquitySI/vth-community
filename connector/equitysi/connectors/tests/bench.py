"""The five live connectors as the rules LIV-R1 to LIV-R6 use them.

A ``Bench`` seats one live class in front of its venue's stand-in, with made-up keys and every
request on a tape. Binance, OKX, Bybit and DNSE take the desks of ``_kit`` (the copy of
``shared/kit``); SSI, which has no copy there, takes ``ssi_walk``. ``serve`` gives the core's own
connector service over the same stand-in. No request leaves the process.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest import mock as patching

import httpx
import ssi_walk
from _kit.desk import DESKS, Desk, Seat, fields_of, stand_in
from vector_trading.connectors.errors import VenueUnavailable
from vector_trading.connectors.models import ConnectorConfig, Environment, OrderType, TimeInForce
from vector_trading.connectors.service import ConnectorService

from vector_trading_connectors._binance import testing as binance
from vector_trading_connectors._bybit import testing as bybit
from vector_trading_connectors._dnse import testing as dnse
from vector_trading_connectors._okx import testing as okx
from vector_trading_connectors.binance.live import BinanceLive
from vector_trading_connectors.bybit.live import BybitLive
from vector_trading_connectors.dnse.live import DnseLive
from vector_trading_connectors.okx.live import OkxLive
from vector_trading_connectors.ssi import SsiConnector
from vector_trading_connectors.ssi.testing import AUTH_CODE, DEFAULT_OPTIONS, SsiMock

SAVED = Path(__file__).parent / "fixtures" / "requests"

SSI_DESK = Desk(
    "ssi",
    "SSI",
    "VND",
    tick=Decimal("100"),
    step=Decimal("100"),
    ticks=(100, 2000),
    steps=(1, 50),
    price=Decimal("100000"),
    qty=Decimal("100"),
    off_step=Decimal("150"),
    off_tick=Decimal("100050"),
    create=("POST", r"/api/v2/Trading/NewOrder"),
    cancel=("POST", r"/api/v2/Trading/CancelOrder"),
    keys=("instrumentID", "buySell", "orderType", "price", "quantity"),
    words=("B", "S", "LO", ""),
    tifs=(TimeInForce.DAY,),
    types=(OrderType.LIMIT,),
    lost=VenueUnavailable,
    filled="FF",
)


class SsiWithOptions(SsiConnector):
    """SSI with its options: the core's service stores the fields of an account only."""

    def __init__(self, config: ConnectorConfig, http: Any = None, clock: Any = None) -> None:
        options = {**DEFAULT_OPTIONS, **config.options}
        super().__init__(
            ConnectorConfig(
                config.connector_id,
                config.account,
                config.environment,
                config.fields,
                options,
                config.base_url,
            ),
            http=http,
            clock=clock,
        )


@dataclass(frozen=True)
class Bench:
    venue: str
    cls: type[Any]
    desk: Desk
    testing: ModuleType | None
    #: The answers to the sign-in steps after the credentials.
    steps: tuple[dict[str, str], ...] = ()
    #: The hosts of the venue that serve test money only.
    demo_hosts: tuple[str, ...] = field(init=False)

    def __post_init__(self) -> None:
        hosts = self.cls.hosts
        live = hosts[Environment.LIVE]
        demo = tuple(h for h in hosts.get(Environment.SANDBOX, ()) if h not in live)
        object.__setattr__(self, "demo_hosts", demo)

    @property
    def host(self) -> str:
        return httpx.URL(self.cls.base_urls[Environment.LIVE]).host

    def seat(self) -> Any:
        if self.testing is None:
            return ssi_walk.Seat()
        return Seat(self.desk, self.cls, self.testing, environment=Environment.LIVE)

    async def signed_in(self) -> Any:
        seat = self.seat()
        await seat.sign_in()
        return seat

    def mock(self) -> Any:
        if self.testing is None:
            return SsiMock()
        return stand_in(self.desk, self.testing, Environment.LIVE)

    def clock_of(self, mock: Any) -> Any:
        return mock.clock if self.venue in ("dnse", "ssi") else mock.client_clock

    def fields(self) -> dict[str, str]:
        return dict(ssi_walk.FIELDS) if self.testing is None else fields_of(self.desk, self.testing)

    def is_order(self, request: httpx.Request) -> bool:
        return self.desk.matches(self.desk.create, request)

    @property
    def target(self) -> str:
        return f"{self.cls.id}:main"

    def serve(
        self, home: Path, mock: Any, answer: Callable[[httpx.Request], httpx.Response]
    ) -> ConnectorService:
        """The core's service with this connector alone; ``answer`` stands for the network."""
        cls = SsiWithOptions if self.testing is None else self.cls
        return ConnectorService(
            home,
            clock=self.clock_of(mock),
            overrides={self.cls.id: self.fields()},
            connectors={self.cls.id: cls},
            demo_transport=httpx.MockTransport(answer),
            order_proof=lambda _id, _cls: None,
        )

    async def sign_in(self, service: ConnectorService) -> None:
        said = await service.auth(self.target)
        for step in self.steps:
            if not said["authenticated"]:
                said = await service.auth(self.target, dict(step))
        assert said["authenticated"]


BENCHES = {
    bench.venue: bench
    for bench in (
        Bench("binance", BinanceLive, DESKS["binance"], binance),
        Bench("bybit", BybitLive, DESKS["bybit"], bybit),
        Bench(
            "dnse",
            DnseLive,
            DESKS["dnse"],
            dnse,
            ({"otp_type": "email_otp"}, {"otp_type": "email_otp", "passcode": dnse.OTP_CODE}),
        ),
        Bench("okx", OkxLive, DESKS["okx"], okx),
        Bench("ssi", SsiConnector, SSI_DESK, None, ({"method": "Smart OTP", "code": AUTH_CODE},)),
    )
}


@dataclass
class Traffic:
    """The HTTP clients that were made and the requests that any client was asked to send."""

    made: list[Any] = field(default_factory=list)
    asked: list[httpx.Request] = field(default_factory=list)


@contextlib.contextmanager
def watched() -> Iterator[Traffic]:
    """Every ``httpx`` client made and every request sent in the block, by whomever."""
    seen = Traffic()
    with contextlib.ExitStack() as stack:
        for kind in (httpx.AsyncClient, httpx.Client):
            made, send = kind.__init__, kind.send

            def record(self: Any, *args: Any, _made: Any = made, **kwargs: Any) -> None:
                seen.made.append(self)
                _made(self, *args, **kwargs)

            def ask(
                self: Any, request: httpx.Request, *args: Any, _send: Any = send, **kwargs: Any
            ) -> Any:
                seen.asked.append(request)
                return _send(self, request, *args, **kwargs)

            stack.enter_context(patching.patch.object(kind, "__init__", record))
            stack.enter_context(patching.patch.object(kind, "send", ask))
        yield seen
