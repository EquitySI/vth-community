"""The rules SPL-R1 to SPL-R8 on this package's connectors (`_kit/rules.py`)."""

from __future__ import annotations

from _kit.rules import Rules
from vth.community_equitysi.binance_demo import BinanceDemo, BinanceSandbox
from vth.community_equitysi.binance_demo._binance import testing


class TestDemoRules(Rules):
    connector_class = BinanceDemo
    testing = testing
    venue = "binance"
    core_class = "binance.demo:BinanceDemo"


class TestTestnetRules(Rules):
    connector_class = BinanceSandbox
    testing = testing
    venue = "binance"
    core_class = "binance.sandbox:BinanceSandbox"
