"""The OKX v5 spot LIVE connector ``okx``; the wire mapping and mock are core's.

``CONNECTOR`` is the class; ``vector_trading_connectors.connectors()`` collects it. Do not add an
entry point for it.
"""

from .live import OkxLive

CONNECTOR = OkxLive

__all__ = ["CONNECTOR", "OkxLive"]
