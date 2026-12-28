"""The package imports with no venue and keeps the language rules."""

from __future__ import annotations

import ast
import importlib
import json
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from beside import install_sandboxes
from vector_trading.extensions.rules import Finding

import vector_trading_connectors

ROOT = Path(vector_trading_connectors.__file__).parent
PACKAGE = Path(__file__).resolve().parents[1]
#: The checker of the repository that this package lies in.
CHECKER = PACKAGE.parents[2] / "scripts" / "check_entry.py"
FORBIDDEN = {"requests", "pandas", "numpy"}
#: The copies of the venues' wire code that `make vendor` writes from `shared/`.
COPIES = {"_binance", "_bybit", "_dnse", "_okx"}


def test_imports_without_venue() -> None:
    assert callable(vector_trading_connectors.connectors)


def test_import_pulls_no_core_and_no_forbidden_library() -> None:
    code = (
        "import sys, vector_trading_connectors\n"
        "bad = [m for m in ('vector_trading', 'requests', 'pandas', 'numpy') if m in sys.modules]\n"
        "print(','.join(bad))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT.parent,
    )
    assert out.stdout.strip() == ""


def test_no_print_and_no_forbidden_imports() -> None:
    for path in sorted(ROOT.rglob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "print":
                raise AssertionError(f"print() in {path}")
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                assert name.split(".")[0] not in FORBIDDEN, f"{name} imported in {path}"


def test_connectors_returns_a_list_of_classes() -> None:
    result = vector_trading_connectors.connectors()
    assert isinstance(result, list)
    assert all(isinstance(item, type) for item in result)


def _imported(path: Path) -> list[str]:
    """Every name that the module at ``path`` imports, with the module it comes from."""
    names: list[str] = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names += [f"{node.module or ''}.{alias.name}" for alias in node.names]
    return names


def test_no_connector_module_takes_anything_from_a_core_sandbox_class() -> None:
    """A live connector is its own: base and wire come from the package's copy of the venue's code
    (``_<venue>/``, whose host table names both environments), the descriptor from nowhere else."""
    for path in sorted(ROOT.rglob("*.py")):
        if path.name.startswith("test_") or path.parent.name in COPIES:
            continue
        for name in _imported(path):
            assert "sandbox" not in name.lower(), f"{name} imported in {path}"


def test_no_module_takes_venue_code_from_the_core() -> None:
    """The package holds the wire code of its venues, so it works with a core that has none."""
    core = re.compile(r"vector_trading\.connectors\.venues\.(binance|bybit|dnse|okx)\b")
    paths = sorted(ROOT.rglob("*.py"))
    assert {path.parent.name for path in paths} >= COPIES
    for path in paths:
        for name in _imported(path):
            assert not core.match(name), f"{name} imported in {path}"


def test_a_copy_of_the_wire_code_is_no_connector() -> None:
    assert {path.name for path in ROOT.glob("_*") if (path / "__init__.py").is_file()} == COPIES
    ids = [cls.id for cls in vector_trading_connectors.connectors()]
    assert ids == ["binance", "bybit", "dnse", "okx", "ssi"]


def _listed(home: Path, *site: Path) -> dict[str, dict[str, Any]]:
    """The rows of ``vth connectors list --json`` by id, over the installed package and ``site``, in
    a temporary home."""
    completed = subprocess.run(
        [
            str(Path(sys.executable).parent / "vth"),
            "connectors",
            "list",
            "--json",
            "--home",
            str(home),
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=home,
        # Nothing of the caller's shell: no real home, no VT_CONNECTORS, no credential.
        env={
            "HOME": str(home),
            "VT_HOME": str(home),
            "PATH": "",
            "PYTHONPATH": ":".join(map(str, site)),
        },
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    document = json.loads(completed.stdout)
    return {row["id"]: row for row in document["data"]["connectors"]}


def _check_the_live_rows(rows: dict[str, dict[str, Any]]) -> None:
    live = {cls.id: cls for cls in vector_trading_connectors.connectors()}
    assert sorted(live) == ["binance", "bybit", "dnse", "okx", "ssi"]
    for venue, cls in live.items():
        row = rows[venue]
        assert (row["kind"], row["venue"], row["installed"]) == ("live", venue, True)
        assert row["name"] == cls.name
        assert row["description"] == cls.description
        assert row["install"] is None
        assert row["capabilities"]["environments"] == ["LIVE"]
        assert [(half["environment"], half["side"], half["module"]) for half in row["halves"]] == [
            ("LIVE", "external", cls.__module__)
        ]


def test_vth_lists_each_live_connector_and_the_core_has_no_sandbox_one(tmp_path: Path) -> None:
    rows = _listed(tmp_path)
    _check_the_live_rows(rows)
    assert [row["id"] for row in rows.values() if row["kind"] == "sandbox"] == []


def test_vth_lists_each_live_connector_beside_those_of_the_sandbox_plugins(tmp_path: Path) -> None:
    rows = _listed(tmp_path, install_sandboxes(tmp_path / "site"))
    _check_the_live_rows(rows)
    assert not [row for row in rows.values() if row.get("error")]
    sandboxes = sorted(row["id"] for row in rows.values() if row["kind"] == "sandbox")
    assert sandboxes == [
        "binance-demo",
        "binance-sandbox",
        "bybit-sandbox",
        "dnse-sandbox",
        "okx-sandbox",
    ]
    for sandbox in sandboxes:
        row = rows[sandbox]
        venue = sandbox.removesuffix("-sandbox").removesuffix("-demo")
        assert (row["venue"], row["installed"]) == (venue, True)
        assert row["name"] != rows[venue]["name"]
        assert row["capabilities"]["environments"] == ["SANDBOX"]
        assert [(half["environment"], half["side"]) for half in row["halves"]] == [
            ("SANDBOX", "external")
        ]


@pytest.mark.skipif(not CHECKER.is_file(), reason="the package is not in its repository here")
def test_each_exception_of_the_checker_is_for_one_text_of_one_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The named exceptions of this entry: each fits its own host or line, and another host or
    another secret in the same file is still a finding that fails the entry."""
    monkeypatch.syspath_prepend(str(CHECKER.parent))
    check_entry = importlib.import_module("check_entry")
    lines = check_entry.KNOWN_EXACT["connector/equitysi/connectors"]
    entry = SimpleNamespace(path="connector/equitysi/connectors")
    assert lines
    for line in set(lines):
        assert (PACKAGE / line.path).is_file(), line.path

        def found(rule: str, path: str, what: str) -> Finding:
            (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / path).write_text(f"{what}\n")
            message = f"names {what}, a host the manifest does not declare."
            return Finding(path, 1, rule, message if rule == "HC-URL" else "a secret")

        assert line.covers(found(line.rule, line.path, line.what), tmp_path)
        others = (
            (line.rule, line.path, "another-" + line.what.removeprefix("https://")),
            (line.rule, line.path, f"{line.what}.example"),
            (line.rule, "src/other.py", line.what),
            ("SEC-KEY", line.path, line.what),
        )
        for other in others:
            finding = found(*other)
            assert not line.covers(finding, tmp_path), other
            assert check_entry._known_exact(finding, tmp_path, list(lines)) is None
            assert check_entry._known(entry, finding) is None
