"""The DNSE OpenAPI LIVE connector ``dnse``; the wire mapping and mock are core's.

``CONNECTOR`` is what ``vector_trading_connectors.connectors()`` returns for this subpackage;
there is no entry point of its own (Spec 33 C1).
"""

from __future__ import annotations

from .live import DnseLive

CONNECTOR = DnseLive

__all__ = ["CONNECTOR", "DnseLive"]
