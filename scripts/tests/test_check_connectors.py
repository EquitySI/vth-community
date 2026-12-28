"""`make check-connectors` names the checkout of the core that its tests need before it runs them. The
real ``make`` runs with ``echo`` in the place of the package's own gate, so no check is run."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
SETTING = "VTH_CORE_WITH_VENUES"
#: The commit that the tests of the package ask for (its ``tests/beside.py``).
COMMIT = "1921e319256af62cad7bb2dcc6cd33c4b274be5b"
GATE = "-C connector/equitysi/connectors check"


def make(*variables: str, folder: str | None = None) -> subprocess.CompletedProcess[str]:
    # `make check` runs these tests: what it hands to a make below it is not for this one.
    leave = (SETTING, "MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES", "MAKELEVEL")
    env = {name: value for name, value in os.environ.items() if name not in leave}
    if folder is not None:
        env[SETTING] = folder
    return subprocess.run(
        ["make", "check-connectors", "MAKE=echo", *variables],
        cwd=ROOT, env=env, capture_output=True, text=True,
    )  # fmt: skip


@pytest.fixture
def checkout(tmp_path: Path) -> tuple[str, str]:
    """A git repository with one commit: its folder and the commit."""
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "one"], check=True)
    head = subprocess.run(
        [*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()
    return str(tmp_path), head


def refused(done: subprocess.CompletedProcess[str]) -> bool:
    return done.returncode != 0 and GATE not in done.stdout


@pytest.mark.parametrize("folder", [None, ""])
def test_without_the_variable_it_says_which_checkout_and_how_to_name_it(
    folder: str | None,
) -> None:
    done = make(folder=folder)
    assert refused(done)
    assert f"needs a checkout of EquitySI/vth at {COMMIT}" in done.stderr
    assert f"git -C <folder> checkout --detach {COMMIT}" in done.stderr
    assert f"{SETTING}=<folder> make check-connectors" in done.stderr
    assert "is now: not set" in done.stderr


def test_a_folder_that_is_missing_or_at_another_commit_is_named(
    checkout: tuple[str, str], tmp_path: Path
) -> None:
    for folder in (checkout[0], str(tmp_path / "missing")):
        done = make(folder=folder)
        assert refused(done)
        assert COMMIT in done.stderr and f"is now: {folder}" in done.stderr


def test_with_the_checkout_the_gate_of_the_package_runs(checkout: tuple[str, str]) -> None:
    folder, head = checkout
    done = make(f"CORE_WITH_VENUES={head}", folder=folder)
    assert (done.returncode, done.stderr) == (0, "")
    assert GATE in done.stdout
