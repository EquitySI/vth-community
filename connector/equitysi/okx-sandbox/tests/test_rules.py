"""The rules SPL-R1 to SPL-R8 on this package's connector (`_kit/rules.py`)."""

from __future__ import annotations

from _kit.rules import Rules
from vth.community_equitysi.okx_sandbox import OkxSandbox
from vth.community_equitysi.okx_sandbox._okx import testing


class TestSandboxRules(Rules):
    connector_class = OkxSandbox
    testing = testing
    venue = "okx"
    core_class = "okx.sandbox:OkxSandbox"
