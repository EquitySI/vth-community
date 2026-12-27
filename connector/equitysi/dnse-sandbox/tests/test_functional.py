"""The plugin installed in a new Python process and used through vth's connector service."""

from __future__ import annotations

from pathlib import Path

from _kit.functional import Functional


class TestSandboxFunctional(Functional):
    venue = "dnse"
    connector_id = "dnse-sandbox"
    host = "sb-openapi.dnse.com.vn"
    module = "vth.community_equitysi.dnse_sandbox"
    class_module = "vth.community_equitysi.dnse_sandbox"
    copy = "_dnse"
    project = Path(__file__).resolve().parents[1]
