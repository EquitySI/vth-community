"""The sandbox proof of a venue connector (Spec 33 section 14.3 step 1): the scenario and its fence.

One scenario through ``ConnectorService`` in a temporary home: authentication, account, instruments,
quote, one LIMIT order that cannot fill, open orders, its cancel, a repeat of the same id and
``fills_since``. The plugin's ``tests/test_sandbox_proof.py`` names its ``Venue`` and runs the scenario
on the venue's recorded answers through ``httpx.MockTransport``, with every connection refused. A
person runs it against the sandbox with ``-m "network and live"`` (the plugin's
``docs/SANDBOX_PROOF.md``); no other selection and no CI job runs that part.

Both runs pass the same ``Fence``: https to the venue's one sandbox host (with the demo marker on
OKX), at most one order, that order a BUY LIMIT at the planned price, and no other write but its
cancel and DNSE's two sign-in calls. Nothing printed holds a key, a token, an account number or a
venue order id: logging is off, assertions are not used on venue data and errors are shown as
their code and a few named details.
"""

from __future__ import annotations

import asyncio
import contextlib
import getpass
import json
import logging
import re
import tempfile
import uuid
import warnings
from collections.abc import Awaitable, Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl

import httpx
import pytest

from vector_trading.connectors import valuation
from vector_trading.connectors.base import hostname
from vector_trading.connectors.credentials import env_field_overrides
from vector_trading.connectors.demo_guard import ORDER_ROWS, Right
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.models import (
    Environment,
    OrderRequest,
    OrderType,
    Quote,
    Side,
)
from vector_trading.connectors.service import ConnectorService, utc_now

from .venue import Venue

ACCOUNT = "proof"
NO_KEYS = "no sandbox keys"
OPT_IN = ("network and live", "live and network")
#: The order rests at least this far below the bid.
MIN_DISTANCE = Decimal("0.10")
POLLS = 10
STEPS = [
    "authentication",
    "account",
    "instruments",
    "quote",
    "order",
    "open orders",
    "cancel",
    "open orders after the cancel",
    "repeat",
    "fills",
]


# ---------------------------------------------------------------------------- safety


class ProofFailed(Exception):
    """A step did not hold; the message is safe to print."""


class FenceError(RuntimeError):
    """A request the proof must not send; it never leaves."""


def require(condition: object, message: str) -> None:
    if not condition:
        raise ProofFailed(message)


def masked(path: str) -> str:
    """``path`` without its account and order ids."""
    return re.sub(r"/(accounts|orders|executions)/[^/]+", r"/\1/{id}", path)


class Fence:
    """What may leave the process during one proof, checked on every request."""

    def __init__(self, venue: Venue) -> None:
        self.venue = venue
        self.order: OrderRequest | None = None
        self.creates = 0
        self.refusals: list[str] = []
        self.requests: list[tuple[str, str, int | None]] = []
        self._signed_in: set[tuple[str, str]] = set()

    def _refuse(self, why: str) -> None:
        self.refusals.append(why)
        raise FenceError(why)

    def check(self, request: httpx.Request) -> None:
        url = request.url
        venue = self.venue
        if url.scheme != "https" or url.host != venue.host or url.port not in (None, 443):
            self._refuse("a host that is not the venue's sandbox host")
        if any(request.headers.get(name) != value for name, value in venue.marker.items()):
            self._refuse("no sandbox marker header")
        if request.method == "GET":
            return

        def matches(rule: tuple[str, str]) -> bool:
            return request.method == rule[0] and re.fullmatch(rule[1], url.path) is not None

        if matches(venue.wire.create):
            if self.creates:
                self._refuse("a second order")
            if not self._is_planned(request):
                self._refuse("an order that is not the planned BUY LIMIT")
            self.creates += 1
            return
        if matches(venue.wire.cancel):
            return
        for rule in venue.wire.sign_in:
            if matches(rule) and rule not in self._signed_in:
                self._signed_in.add(rule)
                return
        self._refuse("a write the proof does not make")

    def _is_planned(self, request: httpx.Request) -> bool:
        order = self.order
        wire = self.venue.wire
        if order is None:
            return False
        try:
            if wire.carrier == "query":
                sent = dict(parse_qsl(request.url.query.decode()))
            else:
                sent = json.loads(request.content, parse_float=Decimal)
            symbol, side, kind, price, qty = (sent[key] for key in wire.keys)
            return (
                (symbol, side, kind) == (order.symbol, *wire.words)
                and Decimal(str(price)) == order.limit_price
                and Decimal(str(qty)) == order.qty
            )
        except (KeyError, TypeError, ValueError, ArithmeticError):
            return False


@contextlib.contextmanager
def fenced(fence: Fence, answer: httpx.MockTransport | None) -> Iterator[None]:
    """Put ``fence`` in front of every connector's transport; ``answer`` replaces the network."""
    real = httpx.AsyncHTTPTransport.handle_async_request

    async def handle(transport: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        fence.check(request)
        status: int | None = None
        try:
            if answer is None:
                response = await real(transport, request)
            else:
                response = await answer.handle_async_request(request)
            status = response.status_code
            return response
        finally:
            fence.requests.append((request.method, masked(request.url.path), status))

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
        yield


@contextlib.contextmanager
def quiet_logs() -> Iterator[None]:
    """No log record at all: a request URL holds account numbers and order ids."""
    before = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        yield
    finally:
        logging.disable(before)


_SHOWN = ("guard", "field", "reason", "venue_code", "cause", "floor", "ceiling", "reference")


def describe(error: BaseException) -> str:
    """An error without its message, which may repeat what the venue said."""
    if isinstance(error, ProofFailed):
        return str(error)
    if not isinstance(error, ConnectorError):
        return type(error).__name__
    shown = [
        f"{name}={value}"
        for name in _SHOWN
        if isinstance(value := error.details.get(name), str)
        and re.fullmatch(r"-?[A-Za-z0-9_.]{1,20}", value)
        and not re.search(r"\d{7}", value)
    ]
    shown += [f"problem={item.get('field')}" for item in error.details.get("problems", [])]
    return " ".join([error.code, *shown])


# ---------------------------------------------------------------------------- the scenario


def opted_in(markexpr: str, environ: Mapping[str, str]) -> bool:
    """Only the documented selection runs the real part, and never in CI.

    ``make check`` selects ``not slow and not serial``, which would otherwise take these tests
    along on a machine whose shell holds sandbox keys.
    """
    return " ".join(markexpr.split()) in OPT_IN and not environ.get("CI")


def sandbox_keys(venue: Venue, environ: Mapping[str, str]) -> dict[str, str] | None:
    """The ``VT_CONNECTORS_<ID>_<FIELD>`` values, or ``None`` unless every field has one."""
    names = [spec.name for spec in venue.connector.fields]
    found = env_field_overrides(environ, venue.connector.id, names)
    return found if len(found) == len(names) else None


def setting(venue: Venue, environ: Mapping[str, str], name: str, default: str) -> str:
    return environ.get(f"VT_SANDBOX_PROOF_{venue.name}_{name}") or default


def require_sandbox(venue: Venue) -> None:
    """Refuse a connector that could serve anything but this venue's sandbox."""
    cls = venue.connector
    require(
        cls.id.endswith("-sandbox")
        and cls.capabilities.environments == (Environment.SANDBOX,)
        and hostname(cls.base_urls.get(Environment.SANDBOX)) == venue.host,
        f"'{cls.id}' is not a sandbox-only connector of {venue.host}; nothing was sent",
    )


def _to_unit(value: Decimal, unit: Decimal, rounding: str) -> Decimal:
    return (value / unit).to_integral_value(rounding=rounding) * unit


def plan_order(venue: Venue, instrument: Mapping[str, Any], touch: Quote) -> OrderRequest:
    """The smallest BUY LIMIT far enough below the bid that it cannot fill."""
    price = _to_unit(
        touch.bid * (1 - venue.distance), Decimal(instrument["tick_size"]), ROUND_FLOOR
    )
    require(
        0 < price <= touch.bid * (1 - MIN_DISTANCE) and price < touch.ask,
        "no price rests far enough below the bid; nothing was sent",
    )
    step = Decimal(instrument["step_size"])
    aim = max(venue.aim_value, 2 * Decimal(instrument["min_notional"]))
    qty = max(
        _to_unit(aim / price, step, ROUND_CEILING),
        _to_unit(Decimal(instrument["min_qty"]), step, ROUND_CEILING),
    )
    require(
        qty * price <= venue.max_value,
        f"the smallest order is worth more than {venue.max_value} {venue.currency}; "
        "nothing was sent",
    )
    return OrderRequest(
        client_order_id=f"vtproof{uuid.uuid4().hex[:12]}",
        symbol=str(instrument["symbol"]),
        side=Side.BUY,
        type=OrderType.LIMIT,
        qty=qty,
        limit_price=price,
        tif=venue.tif,
    )


@dataclass
class Report:
    fence: Fence
    steps: list[str] = field(default_factory=list)
    home: Path | None = None
    touch: Quote | None = None
    #: The order is shown gone from the venue's open orders.
    gone: bool = False
    #: What the repeat of the id sent.
    repeated: list[tuple[str, str, int | None]] = field(default_factory=list)

    @property
    def step(self) -> str:
        return self.steps[-1] if self.steps else "setup"

    def requests(self) -> str:
        lines = [f"  {m} {path} -> {status}" for m, path, status in self.fence.requests[-12:]]
        return "\n".join(["last requests:", *lines])


@dataclass(frozen=True)
class Run:
    """What differs between the sandbox run and the offline one."""

    passcode: Callable[[], str]
    clock: Callable[[], datetime] = utc_now
    pause: Callable[[float], Awaitable[None]] = asyncio.sleep
    answer: httpx.MockTransport | None = None


async def _sign_in(
    service: ConnectorService,
    target: str,
    venue: Venue,
    environ: Mapping[str, str],
    passcode: Callable[[], str],
) -> None:
    result = await service.auth(target)
    if result["step"] is not None and result["step"]["id"] == "otp":
        otp_type = setting(venue, environ, "OTP_TYPE", "email_otp")
        require(otp_type in ("email_otp", "smart_otp"), "OTP_TYPE is email_otp or smart_otp")
        if otp_type == "email_otp":
            await service.auth(target, {"otp_type": otp_type})
        result = await service.auth(target, {"otp_type": otp_type, "passcode": passcode()})
    require(result["authenticated"], "authentication did not complete")


def _resembles(state: Mapping[str, Any], order: OrderRequest) -> bool:
    """An open order that could be this one: DNSE keeps no client id past a lost answer."""
    return (
        state["symbol"] == order.symbol
        and state["side"] == order.side.value
        and state["limit_price"] is not None
        and Decimal(state["limit_price"]) == order.limit_price
        and Decimal(state["qty"]) == order.qty
    )


async def _open_orders_show(
    service: ConnectorService,
    target: str,
    order: OrderRequest,
    pause: Callable[[float], Awaitable[None]],
    *,
    resting: bool,
) -> bool:
    """Poll until the open orders list the order (``resting``) or nothing that could be it."""
    for _ in range(POLLS):
        states = await service.open_orders(target)
        listed = any(
            state["client_order_id"] == order.client_order_id
            or (not resting and _resembles(state, order))
            for state in states
        )
        if listed is resting:
            return True
        await pause(1.0)
    return False


async def _clean_up(
    service: ConnectorService,
    target: str,
    order: OrderRequest,
    pause: Callable[[float], Awaitable[None]],
) -> tuple[bool, str]:
    """Cancel after a failure. ``True`` only for a confirmed cancel that open orders agree with."""
    cancelled = False
    with contextlib.suppress(Exception):
        await service.cancel(target, order.client_order_id)
        cancelled = True
    gone = False
    with contextlib.suppress(Exception):
        gone = await _open_orders_show(service, target, order, pause, resting=False)
    if cancelled and gone:
        return True, "The cleanup left no such order open."
    named = (
        f"{order.side.value} {order.qty} {order.symbol} at {order.limit_price}, "
        f"client_order_id {order.client_order_id}"
    )
    if gone:
        # A venue may list a new order late, so an empty list alone proves nothing.
        return False, (
            "The cancel was not confirmed, though open_orders lists no such order. "
            f"Check the venue's sandbox for: {named}."
        )
    return False, f"AN ORDER MAY STILL BE OPEN. Cancel it by hand in the venue's sandbox: {named}."


async def _steps(
    service: ConnectorService,
    venue: Venue,
    environ: Mapping[str, str],
    run: Run,
    report: Report,
) -> None:
    connector_id = venue.connector.id
    target = f"{connector_id}:{ACCOUNT}"
    fence = report.fence

    report.steps.append("authentication")
    added = service.add_account(
        target,
        environment=Environment.SANDBOX,
        max_order_value=venue.max_value,
        max_orders_per_day=1,
        max_notional_per_day=venue.max_value,
        caps_currency=venue.currency,
    )
    require(added["environment"] == "SANDBOX", "the account is not a SANDBOX account")
    await _sign_in(service, target, venue, environ, run.passcode)
    stored = service.store.load(connector_id, ACCOUNT)
    require(stored is not None and not stored.fields, "a key was written to the account file")
    if ORDER_ROWS[connector_id].right is Right.AFTER_ENABLE:
        service.enable_live(
            target,
            max_order_value=venue.max_value,
            max_orders_per_day=1,
            max_notional_per_day=venue.max_value,
            caps_currency=venue.currency,
        )

    report.steps.append("account")
    snapshot = await service.account_snapshot(target)
    require(snapshot["environment"] == "SANDBOX", "the account answer is not SANDBOX")

    report.steps.append("instruments")
    symbol = setting(venue, environ, "SYMBOL", venue.symbol)
    rows = await service.instruments(target)
    instrument = next((row for row in rows if row["symbol"] == symbol), None)
    require(instrument is not None, f"instruments do not list {symbol}")
    require(instrument["quote"] == venue.currency, f"{symbol} is not quoted in {venue.currency}")

    report.steps.append("quote")
    touch = await service.quote(target, symbol, at=run.clock())
    problem = valuation.touch_problem(touch, symbol=symbol, now=run.clock())
    require(touch is not None and problem is None, f"no usable touch for {symbol}: {problem}")
    report.touch = touch

    report.steps.append("order")
    order = fence.order = plan_order(venue, instrument, touch)
    sent = await service.submit(target, order, dry_run=False)
    require(sent["environment"] == "SANDBOX", "the order was not a SANDBOX order")
    require(sent["ack"]["duplicate"] is False, "the first send answered as a duplicate")

    report.steps.append("open orders")
    require(
        await _open_orders_show(service, target, order, run.pause, resting=True),
        "open_orders does not list the order",
    )
    report.steps.append("cancel")
    await service.cancel(target, order.client_order_id)
    report.steps.append("open orders after the cancel")
    require(
        await _open_orders_show(service, target, order, run.pause, resting=False),
        "open_orders still lists the cancelled order",
    )
    report.gone = True

    report.steps.append("repeat")
    before = len(fence.requests)
    repeat = await service.submit(target, order, dry_run=False)
    require(repeat["ack"]["duplicate"] is True, "a repeat of the id was not a duplicate")
    report.repeated = fence.requests[before:]
    require(
        not any(re.fullmatch(venue.wire.orders, path) for _, path, _ in report.repeated),
        "the repeat made an order request to the venue",
    )

    report.steps.append("fills")
    page = await service.fills(target, None)
    after = await service.fills(target, page["cursor"])
    require(
        all(f["client_order_id"] != order.client_order_id for f in page["fills"] + after["fills"]),
        "the order that cannot fill has a fill",
    )
    require(not fence.refusals, "the fence refused a request")


async def _session(
    venue: Venue,
    environ: Mapping[str, str],
    keys: dict[str, str],
    run: Run,
    report: Report,
    home: Path,
) -> None:
    connector_id = venue.connector.id
    async with ConnectorService(
        home,
        clock=run.clock,
        overrides={connector_id: keys},
        connectors={connector_id: venue.connector},
        order_proof=lambda connector_id, cls: None,
    ) as service:
        try:
            await _steps(service, venue, environ, run, report)
        except BaseException as error:
            clean, note = True, ""
            order = report.fence.order
            if order is not None and report.fence.creates and not report.gone:
                target = f"{connector_id}:{ACCOUNT}"
                clean, note = await _clean_up(service, target, order, run.pause)
            if clean and not isinstance(error, Exception):
                raise
            refused = "".join(f" Refused: {why}." for why in report.fence.refusals)
            raise ProofFailed(
                f"step '{report.step}': {describe(error)}.{refused} {note}\n{report.requests()}"
            ) from None


def run_proof(venue: Venue, environ: Mapping[str, str], run: Run) -> Report:
    """The scenario in a temporary home that is removed afterwards, with its journals."""
    require_sandbox(venue)
    keys = sandbox_keys(venue, environ)
    require(keys is not None, NO_KEYS)
    report = Report(Fence(venue))
    with (
        quiet_logs(),
        fenced(report.fence, run.answer),
        tempfile.TemporaryDirectory(prefix="vt-sandbox-proof-") as home,
    ):
        report.home = Path(home)
        asyncio.run(_session(venue, environ, keys, run, report, report.home))
    return report


def ask_passcode() -> str:
    """The one-time code from the terminal, never echoed (getpass reads past pytest)."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass("DNSE one-time code (6 digits): ").strip()
