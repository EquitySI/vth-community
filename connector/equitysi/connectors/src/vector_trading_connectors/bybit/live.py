"""The Bybit v5 spot LIVE connector ``bybit``: mainnet, real money, and nothing else.

It serves exactly ``(LIVE,)`` (Spec 34, section 12); a ``SANDBOX`` account never resolves to it and
the constructor refuses one with ``CONNECTOR_ENVIRONMENT_UNAVAILABLE``. Test money is a connector of
its own, ``bybit-sandbox``. The wire mapping, the flow and the complete host table are in the
private folder ``_bybit`` (:class:`BybitBase` and its ``wire``), a copy of ``shared/bybit`` of the
repository: change it there, then run ``make vendor``. Bybit demo trading has its own host
(``api-demo.bybit.com``), so a live request carries no marker (C13).

The descriptor below is this connector's own. It shares a base with ``bybit-sandbox``, so the
credential fields, the auth plan and every capability but ``environments`` and ``notes`` match those
of ``bybit-sandbox``, and ``tests/test_contract.py`` holds them to it.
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

from .._bybit.base import BybitBase

__all__ = ["BybitLive"]

_CREDENTIAL_FIELDS = (
    FieldSpec(
        name="api_key",
        label="API key",
        kind=FieldKind.TEXT,
        required=True,
        help=(
            "A Bybit mainnet API key with Read and Orders permissions, for a LIVE account. Create "
            "it at https://www.bybit.com/app/user/api-management. Not a Demo Trading or testnet "
            "key."
        ),
    ),
    FieldSpec(
        name="api_secret",
        label="API secret",
        kind=FieldKind.SECRET,
        required=True,
        help="The secret of that key. It signs every request and is never stored in the account.",
    ),
)


class BybitLive(BybitBase):
    """Bybit v5 spot on mainnet: real money."""

    id: ClassVar[str] = "bybit"
    name: ClassVar[str] = "Bybit"
    version: ClassVar[str] = "0.1.0"
    description: ClassVar[str] = (
        "Bybit v5 spot trading with real money over REST with an HMAC-SHA256 key: market and "
        "limit orders, balances, open orders and fills."
    )
    fields: ClassVar[tuple[FieldSpec, ...]] = _CREDENTIAL_FIELDS
    auth_steps: ClassVar[tuple[AuthStep, ...]] = (
        AuthStep(
            id="credentials",
            kind=AuthKind.CREDENTIALS,
            title="API key and secret",
            description=(
                "Enter the mainnet API key and secret of this LIVE account. They are checked with "
                "one signed wallet-balance read before the account is marked authenticated."
            ),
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
            "SPOT only, UNIFIED account. LIVE is Bybit mainnet on https://api.bybit.com with a "
            "mainnet key. client_order_id is sent unchanged as orderLinkId (1 to 36 of A-Z a-z "
            "0-9 - _). A MARKET qty is always the base quantity (marketUnit=baseCoin). Spot has "
            "no day order: tif DAY is sent as GTC and the ack says so. The touch is GET "
            "/v5/market/tickers (public; the response time is Quote.at). "
            "Options: fills_page_size (1..100, default 100)."
        ),
    )
    contract_revision: ClassVar[int] = 2
    #: The complete host table and markers come from the base (C14); a connector never narrows them.
    base_urls: ClassVar[dict[Environment, str]] = {
        Environment.LIVE: "https://api.bybit.com",
    }
