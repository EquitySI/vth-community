"""OKX v5 spot connector (demo trading and production). See ``NOTES.md``.

``CONNECTOR`` is the class; ``vector_trading_connectors.connectors()`` collects it. Do not add an
entry point for it.
"""

from .client import OkxConnector

CONNECTOR = OkxConnector

__all__ = ["CONNECTOR", "OkxConnector"]
