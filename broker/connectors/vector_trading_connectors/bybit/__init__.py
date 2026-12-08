"""The Bybit v5 spot LIVE connector ``bybit``; the wire mapping and mock are core's.

``CONNECTOR`` is the class; ``vector_trading_connectors.connectors()`` collects it. Do not add an
entry point for it.
"""

from .live import BybitLive

CONNECTOR = BybitLive

__all__ = ["CONNECTOR", "BybitLive"]
