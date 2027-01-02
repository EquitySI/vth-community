"""The package contract: the manifest, one entry point, the public imports, the core's checks."""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

from vector_trading.extensions.testing import check_algo
from vector_trading.services.execution import EXEC_CONTRACT_REVISION

import vth.community_equitysi.twap as package
from vth.community_equitysi.twap import TwapAlgo

PROJECT = tomllib.loads(
    (Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8")
)


def test_the_core_accepts_the_algorithm_and_its_lint_finds_nothing() -> None:
    check_algo(TwapAlgo)


def test_the_algorithm_declares_what_the_core_s_did_but_for_its_version_and_revision() -> None:
    algo = TwapAlgo()
    assert (algo.name, algo.version, algo.contract_revision) == ("twap", "2.0.0", 2)
    assert dict(algo.options_schema) == {}
    assert getattr(algo, "needs_touch", False) is False
    # The revision is written out: the core's own number for a class without next_step stays 1.
    assert EXEC_CONTRACT_REVISION == 1
    assert callable(algo.next_step)


def test_the_manifest_reaches_no_host_and_sends_nothing() -> None:
    assert PROJECT["project"]["version"] == "2.0.0"
    assert PROJECT["project"]["entry-points"] == {
        "vector_trading.execution": {"twap": "vth.community_equitysi.twap:TwapAlgo"}
    }
    assert PROJECT["tool"]["vth"] == {
        "kind": "execution",
        "contract_revision": 2,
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
