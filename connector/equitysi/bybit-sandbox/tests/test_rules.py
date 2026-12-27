"""The rules SPL-R1 to SPL-R8 on this package's connector (`_kit/rules.py`)."""

from __future__ import annotations

from _kit.rules import Rules
from vth.community_equitysi.bybit_sandbox import BybitSandbox
from vth.community_equitysi.bybit_sandbox._bybit import testing


class TestSandboxRules(Rules):
    connector_class = BybitSandbox
    testing = testing
    venue = "bybit"
    core_class = "bybit.sandbox:BybitSandbox"
