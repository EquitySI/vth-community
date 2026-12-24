"""The Binance spot LIVE connector ``binance``; the wire mapping and mock are core's.

``CONNECTOR`` is the class; ``vector_trading_connectors.connectors()`` collects it. Do not add an
entry point for it.
"""

from .live import BinanceLive

CONNECTOR = BinanceLive

__all__ = ["CONNECTOR", "BinanceLive"]
