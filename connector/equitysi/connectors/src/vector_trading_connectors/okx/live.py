"""The OKX v5 spot LIVE connector ``okx``: production, real money, on the shared REST host.

It serves exactly ``(LIVE,)`` (Spec 34, section 12); a ``SANDBOX`` account never resolves to it and
the constructor refuses one with ``CONNECTOR_ENVIRONMENT_UNAVAILABLE``. Test money is a connector of
its own, ``okx-sandbox``. The wire mapping, the flow and the complete host table are in the private
folder ``_okx`` (:class:`OkxBase` and its ``wire``), a copy of ``shared/okx`` of the repository:
change it there, then run ``make vendor``. OKX runs demo trading and production on
``openapi.okx.com``; the marker belongs to ``okx-sandbox`` and a live request must not carry it
(C13), which the base's ``_markers_for`` enforces.

The descriptor below is this connector's own. It shares a base with ``okx-sandbox``, so the
credential fields, the auth plan and every capability but ``environments`` and ``notes`` match those
of ``okx-sandbox``, and ``tests/test_contract.py`` holds them to it.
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

from .._okx.base import OkxBase

__all__ = ["OkxLive"]

_CREDENTIAL_FIELDS = (
    FieldSpec(
        name="api_key",
        label="API key",
        kind=FieldKind.TEXT,
        required=True,
        help="OKX API key of your real trading account. Not a Demo Trading key.",
    ),
    FieldSpec(
        name="api_secret",
        label="API secret",
        kind=FieldKind.SECRET,
        required=True,
        help="The secret of that key. The key needs Read, and Trade to place orders.",
    ),
    FieldSpec(
        name="passphrase",
        label="Passphrase",
        kind=FieldKind.SECRET,
        required=True,
        help="The passphrase you set when creating the API key; it is not the secret key.",
    ),
)


class OkxLive(OkxBase):
    """OKX v5 spot on production: real money."""

    id: ClassVar[str] = "okx"
    name: ClassVar[str] = "OKX Spot"
    version: ClassVar[str] = "0.1.0"
    description: ClassVar[str] = (
        "OKX v5 spot trading with real money over REST with an HMAC-SHA256 key and passphrase: "
        "market and limit orders, balances, open orders and fills."
    )
    fields: ClassVar[tuple[FieldSpec, ...]] = _CREDENTIAL_FIELDS
    auth_steps: ClassVar[tuple[AuthStep, ...]] = (
        AuthStep(
            id="credentials",
            kind=AuthKind.CREDENTIALS,
            title="API key, secret and passphrase",
            description=(
                "Enter the OKX API key, its secret and the passphrase. They are checked with a "
                "signed balance call."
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
            "SPOT only, on https://openapi.okx.com with no demo trading header. Spot has no day "
            "order: tif DAY is sent as GTC and the ack says so. The touch is GET "
            "/api/v5/market/ticker (public; ts is the venue stamp used as Quote.at). "
            "Options: fills_page_size (1..100, default 100)."
        ),
    )
    contract_revision: ClassVar[int] = 2
    #: The complete host table and markers come from the base (C13/C14); never narrowed here.
    base_urls: ClassVar[dict[Environment, str]] = {
        Environment.LIVE: "https://openapi.okx.com",
    }
