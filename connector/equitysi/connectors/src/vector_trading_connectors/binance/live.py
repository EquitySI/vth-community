"""The Binance spot LIVE connector ``binance``: production, real money, and nothing else.

It serves exactly ``(LIVE,)`` (Spec 34, section 12); a ``SANDBOX`` account never resolves to it and
the constructor refuses one with ``CONNECTOR_ENVIRONMENT_UNAVAILABLE``. Test money is a connector of
its own, ``binance-sandbox``. The wire mapping, the flow and the complete host table are in the
private folder ``_binance`` (:class:`BinanceBase` and its ``wire``), a copy of ``shared/binance`` of
the repository: change it there, then run ``make vendor``. Binance separates the two environments by
host, so a live request carries no marker (C13).

The descriptor below is this connector's own. It shares a base with ``binance-sandbox``, so the
credential fields, the auth plan and every capability but ``environments`` and ``notes`` match those
of ``binance-sandbox``, and ``tests/test_contract.py`` holds them to it.
"""

from __future__ import annotations

from typing import ClassVar

from vector_trading.connectors.models import (
    AuthKind,
    AuthStep,
    Capabilities,
    Environment,
    FieldKind,
    FieldSpec,
    OrderType,
    TimeInForce,
)

from .._binance.base import BinanceBase

__all__ = ["BinanceLive"]

_CREDENTIAL_FIELDS = (
    FieldSpec(
        name="api_key",
        label="API key",
        kind=FieldKind.TEXT,
        required=True,
        help="Binance Spot API key (HMAC) of your real Binance account. Not a testnet key.",
    ),
    FieldSpec(
        name="api_secret",
        label="API secret",
        kind=FieldKind.SECRET,
        required=True,
        help="The secret of that key. Enable reading, and Spot trading to place orders.",
    ),
)


class BinanceLive(BinanceBase):
    """Binance spot on production: real money."""

    id: ClassVar[str] = "binance"
    name: ClassVar[str] = "Binance Spot"
    version: ClassVar[str] = "0.1.0"
    description: ClassVar[str] = (
        "Binance spot trading with real money over the REST API with an HMAC-SHA256 key: market "
        "and limit orders, balances, open orders and fills."
    )
    fields: ClassVar[tuple[FieldSpec, ...]] = _CREDENTIAL_FIELDS
    auth_steps: ClassVar[tuple[AuthStep, ...]] = (
        AuthStep(
            id="credentials",
            kind=AuthKind.CREDENTIALS,
            title="API key and secret",
            description="Enter the Binance API key and secret. They are checked with a read call.",
            fields=_CREDENTIAL_FIELDS,
        ),
    )
    capabilities: ClassVar[Capabilities] = Capabilities(
        markets=("spot",),
        order_types=(OrderType.MARKET, OrderType.LIMIT),
        tifs=(TimeInForce.GTC, TimeInForce.IOC, TimeInForce.FOK),
        environments=(Environment.LIVE,),
        supports_cancel=True,
        supports_partial_fill=True,
        supports_stream=False,
        supports_quote=True,
        instrument_source="venue",
        notes=(
            "Spot has no day order: tif DAY is sent as GTC and the ack says so. "
            "The touch is GET /api/v3/ticker/bookTicker (public, no venue timestamp: the "
            "caller's reading is Quote.at). "
            "Options: quote_asset (default USDT), symbols (fills polling), recv_window_ms, "
            "fills_page_size."
        ),
    )
    contract_revision: ClassVar[int] = 2
    #: The complete host table and markers come from the base (C14); a connector never narrows them.
    base_urls: ClassVar[dict[Environment, str]] = {
        Environment.LIVE: "https://api.binance.com",
    }
