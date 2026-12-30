"""The package contract: the manifest, one entry point, the public imports, the core's checks."""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

from vector_trading.extensions.testing import check_algo

import vth.community_equitysi.vwap as package
from vth.community_equitysi.vwap import VwapAlgo

PROJECT = tomllib.loads(
    (Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8")
)


def test_the_core_accepts_the_algorithm_and_its_lint_finds_nothing() -> None:
    check_algo(VwapAlgo)


def test_the_algorithm_declares_what_the_core_s_did_but_for_its_version() -> None:
    algo = VwapAlgo()
    assert (algo.name, algo.version, algo.contract_revision) == ("vwap", "1.0.1", 1)
    assert dict(algo.options_schema) == {"lookback_days": "int", "fallback": "enum"}
    assert getattr(algo, "needs_touch", False) is False


def test_the_manifest_reaches_no_host_and_sends_nothing() -> None:
    assert PROJECT["project"]["version"] == "1.0.1"
    assert PROJECT["project"]["entry-points"] == {
        "vector_trading.execution": {"vwap": "vth.community_equitysi.vwap:VwapAlgo"}
    }
    assert PROJECT["tool"]["vth"] == {
        "kind": "execution",
        "contract_revision": 1,
        "hosts": [],
        "sends": "Nothing.",
        "credentials": [],
    }


def test_every_name_of_the_core_comes_from_the_public_package() -> None:
    tree = ast.parse(Path(package.__file__).read_text(encoding="utf-8"))
    modules = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    modules |= {name.name for n in ast.walk(tree) if isinstance(n, ast.Import) for name in n.names}
    ours = {name for name in modules if name and name.startswith(("vector_trading", "vth"))}
    assert ours == {"vector_trading.services.execution"}
