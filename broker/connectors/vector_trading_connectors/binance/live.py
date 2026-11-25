"""The Binance spot LIVE half: production, and nothing else.

The half serves exactly ``(LIVE,)`` (Spec 34, C15); a ``SANDBOX`` account never resolves to it
and the constructor refuses one with ``CONNECTOR_ENVIRONMENT_UNAVAILABLE``. The wire mapping,
the flow and the complete host table are core's (Spec 34, section 6): :class:`BinanceBase` and
:mod:`vector_trading.connectors.venues.binance.wire` are imported, never copied. Binance separates
the two environments by host, so the live half sends no marker (C13).

The id's descriptor (name, description, fields, auth steps and every capability except
``environments``) is the core sandbox half's: ``describe_all()`` refuses two halves that disagree
(Spec 34, section 2.2), so the live half derives it rather than keeping a second copy.
"""

from __future__ import annotations

from dataclasses import replace
from typing import ClassVar

from vector_trading.connectors.models import Capabilities, Environment
from vector_trading.connectors.venues.binance.base import BinanceBase
from vector_trading.connectors.venues.binance.sandbox import BinanceSandbox as _CoreHalf

__all__ = ["BinanceLive"]


class BinanceLive(BinanceBase):
    """Binance spot on production; the external half of the ``binance`` id."""

    id: ClassVar[str] = "binance"
    name: ClassVar[str] = _CoreHalf.name
    version: ClassVar[str] = "0.1.0"
    description: ClassVar[str] = _CoreHalf.description
    fields: ClassVar = _CoreHalf.fields
    auth_steps: ClassVar = _CoreHalf.auth_steps
    #: ``quote()`` is the base's; the same venue read answers in either environment, so the LIVE
    #: half declares the touch core's ``bookTicker`` serves (Spec 35 C20) and ``best-bid-ask``
    #: does not refuse ``EXEC_NO_QUOTE`` for a LIVE account.
    capabilities: ClassVar[Capabilities] = replace(
        _CoreHalf.capabilities, environments=(Environment.LIVE,), supports_quote=True
    )
    contract_revision: ClassVar[int] = 2
    #: The complete host table and markers come from the base (C14); a half never narrows them.
    base_urls: ClassVar[dict[Environment, str]] = {
        Environment.LIVE: "https://api.binance.com",
    }
