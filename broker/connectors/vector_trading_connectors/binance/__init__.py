"""Binance spot connector (production and the spot testnet). See ``NOTES.md``.

``CONNECTOR`` is the class; ``vector_trading_connectors.connectors()`` collects it. Do not add an
entry point for it.
"""

from .client import BinanceConnector

CONNECTOR = BinanceConnector

__all__ = ["CONNECTOR", "BinanceConnector"]
