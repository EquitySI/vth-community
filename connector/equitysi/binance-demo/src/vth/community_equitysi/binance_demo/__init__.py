"""Binance spot with test money: the connectors `binance-demo` and `binance-sandbox`.

Each class holds only what is its own: its id, its one host, its sign-in and its texts. The wire
code is ``_binance/``, a copy of ``shared/binance/`` of EquitySI/vth-community (``make vendor``).
"""

from __future__ import annotations

from vector_trading.connectors.base import Connector

from .demo import BinanceDemo
from .sandbox import BinanceSandbox

__all__ = ["BinanceDemo", "BinanceSandbox", "connectors"]


def connectors() -> list[type[Connector]]:
    """The connector classes of this package: what its one entry point gives vth."""
    return [BinanceDemo, BinanceSandbox]
