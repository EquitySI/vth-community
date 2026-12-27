"""The plugin installed in a new Python process and used through vth's connector service."""

from __future__ import annotations

from pathlib import Path

from _kit.functional import Functional


class TestSandboxFunctional(Functional):
    venue = "bybit"
    connector_id = "bybit-sandbox"
    host = "api-demo.bybit.com"
    module = "vth.community_equitysi.bybit_sandbox"
    class_module = "vth.community_equitysi.bybit_sandbox"
    copy = "_bybit"
    project = Path(__file__).resolve().parents[1]
