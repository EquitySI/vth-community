"""The plugin installed in a new Python process and used through vth's connector service."""

from __future__ import annotations

from pathlib import Path

from _kit.functional import Functional


class TestDemoFunctional(Functional):
    venue = "binance"
    connector_id = "binance-demo"
    host = "demo-api.binance.com"
    module = "vth.community_equitysi.binance_demo"
    class_module = "vth.community_equitysi.binance_demo.demo"
    copy = "_binance"
    project = Path(__file__).resolve().parents[1]


class TestTestnetFunctional(Functional):
    venue = "binance"
    connector_id = "binance-sandbox"
    host = "testnet.binance.vision"
    module = "vth.community_equitysi.binance_demo"
    class_module = "vth.community_equitysi.binance_demo.sandbox"
    copy = "_binance"
    project = Path(__file__).resolve().parents[1]
