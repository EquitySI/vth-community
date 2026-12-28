"""What the tests need beside this package: the older core that release 0.1.2 runs on, and the sandbox
plugins of this repository, installed."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Final

import pytest
from _kit.functional import install

#: The sandbox plugins, beside this package in the repository, and the ids that each serves.
PLUGINS: Final = {
    "binance-demo": ("binance-demo", "binance-sandbox"),
    "bybit-sandbox": ("bybit-sandbox",),
    "dnse-sandbox": ("dnse-sandbox",),
    "okx-sandbox": ("okx-sandbox",),
}
CORE: Final = "https://github.com/EquitySI/vth"
#: The last commit of the core that has the venue code; 0.1.2 imports it from there.
CORE_WITH_VENUES: Final = "1921e319256af62cad7bb2dcc6cd33c4b274be5b"


@pytest.fixture(scope="session")
def core_with_venues(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The folder ``vector_trading`` of ``CORE_WITH_VENUES``, fetched once per run by its commit from
    the public repository that ``make install-core`` reads.

    A core that cannot be fetched is an error of the test and never a skip. Nothing is built: the
    tests give this folder the compiled module of the installed core, and the Rust code
    (``crates/``) of the two commits is the same git tree.
    """
    folder = tmp_path_factory.mktemp("core-with-venues")
    for command in (
        ("init", "--quiet"),
        ("fetch", "--quiet", "--depth", "1", CORE, CORE_WITH_VENUES),
        ("checkout", "--quiet", CORE_WITH_VENUES, "--", "vector_trading"),
    ):
        done = subprocess.run(
            ["git", *command],  # noqa: S607
            cwd=folder,
            capture_output=True,
            text=True,
            timeout=300,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
        assert done.returncode == 0, f"git {command[0]} of the older core: {done.stderr}"
    return folder / "vector_trading"


@pytest.fixture(scope="session")
def sandbox_site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A folder with the four sandbox plugins as pip leaves them, to put on the path."""
    beside, site = Path(__file__).resolve().parents[2], tmp_path_factory.mktemp("plugins") / "site"
    if not (beside / "binance-demo").is_dir():
        pytest.skip("the package is not in its repository here")
    for name in PLUGINS:
        install(beside / name, site)
    return site
