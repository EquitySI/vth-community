"""DNSE OpenAPI cash-equity connector.

``CONNECTOR`` is what ``vector_trading_connectors.connectors()`` returns for this subpackage;
there is no entry point of its own (Spec 33 C1).
"""

from __future__ import annotations

from .client import DnseConnector

CONNECTOR = DnseConnector

__all__ = ["CONNECTOR", "DnseConnector"]
