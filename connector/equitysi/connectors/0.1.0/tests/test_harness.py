"""Mutation test: the harness must fail a deliberately wrong venue, and pass the right one."""

from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

HERE = Path(__file__).parent

PRELUDE = """
from dataclasses import replace
from harness import FakeBackedContract
from vector_trading.connectors.fake import FakeConnector
"""

CASES = {
    "control": """
        class TestControl(FakeBackedContract):
            connector_class = FakeConnector
    """,
    "bad_descriptor": """
        class BadId(FakeConnector):
            id = "Bad_ID"

        class TestBadDescriptor(FakeBackedContract):
            connector_class = BadId
    """,
    "wrong_duplicate": """
        class NoDuplicateFlag(FakeConnector):
            async def submit(self, order):
                ack = await super().submit(order)
                return replace(ack, duplicate=False)

        class TestWrongDuplicate(FakeBackedContract):
            connector_class = NoDuplicateFlag
    """,
}


def _run(tmp_path: Path, body: str) -> subprocess.CompletedProcess[str]:
    module = tmp_path / "test_case.py"
    module.write_text(PRELUDE + textwrap.dedent(body))
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "--rootdir",
            str(tmp_path),
            str(module),
        ],
        capture_output=True,
        text=True,
        cwd=HERE,
        env={"PYTHONPATH": str(HERE), "PATH": ""},
        check=False,
    )


def test_control_passes(tmp_path: Path) -> None:
    result = _run(tmp_path, CASES["control"])
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("name", ["bad_descriptor", "wrong_duplicate"])
def test_wrong_venue_fails_the_contract(tmp_path: Path, name: str) -> None:
    result = _run(tmp_path, CASES[name])
    assert result.returncode != 0, f"{name} passed the contract: harness is toothless"
    assert "failed" in result.stdout or "error" in result.stdout
