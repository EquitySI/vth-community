"""What the tests need beside this package: the older core that release 0.1.2 runs on, and the
sandbox plugins of this repository, installed."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Final

import pytest
from _kit.functional import install

#: The sandbox plugins, beside this package in the repository.
PLUGINS: Final = ("binance-demo", "bybit-sandbox", "dnse-sandbox", "okx-sandbox")
#: The last commit of the core that has the venue code; 0.1.2 imports it from there.
CORE_WITH_VENUES: Final = "1921e319256af62cad7bb2dcc6cd33c4b274be5b"
#: The setting that names a checkout of the core at that commit.
SETTING: Final = "VTH_CORE_WITH_VENUES"


def core_with_venues() -> Path:
    """The folder ``vector_trading`` of the checkout that ``SETTING`` names.

    The tests open no connection, so the ``connectors`` job of ``.github/workflows/check.yml`` fetches
    the checkout before they run. Without it a test fails and is never skipped. Nothing is built: the
    tests give this folder the compiled module of the installed core, and the Rust code (``crates/``)
    of the two commits is the same git tree.
    """
    folder = os.environ.get(SETTING)
    if not folder:
        pytest.fail(f"set {SETTING} to a checkout of EquitySI/vth at {CORE_WITH_VENUES}")
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],  # noqa: S607
        cwd=folder,
        capture_output=True,
        text=True,
        check=True,
    )
    assert head.stdout.strip() == CORE_WITH_VENUES
    return Path(folder).resolve() / "vector_trading"


def install_sandboxes(site: Path) -> Path:
    """``site`` with the four sandbox plugins as pip leaves them, to put on the path."""
    beside = Path(__file__).resolve().parents[2]
    if not (beside / PLUGINS[0]).is_dir():
        pytest.skip("the package is not in its repository here")
    for name in PLUGINS:
        install(beside / name, site)
    return site
