"""The plugin installed in a new Python process and used through vth's connector service.

The stand-in answers in the form of DNSE's document: the walk reads the list of shares, which the sandbox
does not have. `test_seen_answers.py` goes through the service on the sandbox's own shapes."""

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
