"""The Binance spot LIVE half; the sandbox half, wire mapping and mock are core's.

``CONNECTOR`` is the class; ``vector_trading_connectors.connectors()`` collects it. Do not add an
entry point for it.
"""

from .live import BinanceLive

CONNECTOR = BinanceLive

__all__ = ["CONNECTOR", "BinanceLive"]
