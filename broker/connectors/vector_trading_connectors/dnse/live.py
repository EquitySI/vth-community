"""The DNSE OpenAPI LIVE half: the production host, and nothing else.

The half serves exactly ``(LIVE,)`` (Spec 34, C15); a ``SANDBOX`` account never resolves to it
and the constructor refuses one with ``CONNECTOR_ENVIRONMENT_UNAVAILABLE``. The signing, parsing,
error table and the auth plan are core's (Spec 34, section 6): :class:`DnseBase`, the auth steps
and :mod:`vector_trading.connectors.venues.dnse.wire` are imported, never copied. UAT and
production are distinct hosts, so the live half sends no marker (C13).

The id's descriptor (name, description, fields, auth steps and every capability except
``environments``) is the core sandbox half's: ``describe_all()`` refuses two halves that disagree
(Spec 34, section 2.2), so the live half derives it rather than keeping a second copy.
"""

from __future__ import annotations

from dataclasses import replace
from typing import ClassVar

from vector_trading.connectors.models import Capabilities, Environment
from vector_trading.connectors.venues.dnse.base import DnseBase
from vector_trading.connectors.venues.dnse.sandbox import DnseSandbox as _CoreHalf
from vector_trading.connectors.venues.dnse.wire import PRODUCTION_HOST

__all__ = ["DnseLive"]


class DnseLive(DnseBase):
    """DNSE OpenAPI cash equities on production; the external half of the ``dnse`` id."""

    id: ClassVar[str] = "dnse"
    name: ClassVar[str] = _CoreHalf.name
    version: ClassVar[str] = "0.1.0"
    description: ClassVar[str] = _CoreHalf.description
    fields: ClassVar = _CoreHalf.fields
    auth_steps: ClassVar = _CoreHalf.auth_steps
    #: ``quote()`` is the base's; the same venue read answers in either environment, so the LIVE
    #: half declares the touch core's ``quotes/latest`` serves (Spec 35 C20) and ``best-bid-ask``
    #: does not refuse ``EXEC_NO_QUOTE`` for a LIVE account.
    capabilities: ClassVar[Capabilities] = replace(
        _CoreHalf.capabilities, environments=(Environment.LIVE,), supports_quote=True
    )
    contract_revision: ClassVar[int] = 2
    #: The production host, from the complete table the base inherits (C14); no marker (C13).
    base_urls: ClassVar[dict[Environment, str]] = {
        Environment.LIVE: f"https://{PRODUCTION_HOST}",
    }
