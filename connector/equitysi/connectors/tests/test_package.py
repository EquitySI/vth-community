"""The package imports with no venue and keeps the language rules."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import vector_trading_connectors

ROOT = Path(vector_trading_connectors.__file__).parent
FORBIDDEN = {"requests", "pandas", "numpy"}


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


def test_no_connector_module_takes_anything_from_a_core_sandbox_class() -> None:
    """A live connector is its own: base and wire come from core, the descriptor does not."""
    for path in sorted(ROOT.rglob("*.py")):
        if path.name.startswith("test_"):
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [f"{node.module}.{alias.name}" for alias in node.names]
            for name in names:
                assert "sandbox" not in name.lower(), f"{name} imported in {path}"


def test_vth_lists_each_live_connector_beside_the_core_sandbox_ones(tmp_path: Path) -> None:
    """``vth connectors list --json`` over the installed package, in a temporary home."""
    completed = subprocess.run(
        [
            str(Path(sys.executable).parent / "vth"),
            "connectors",
            "list",
            "--json",
            "--home",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
        # Nothing of the caller's shell: no real home, no VT_CONNECTORS, no credential.
        env={"HOME": str(tmp_path), "VT_HOME": str(tmp_path), "PATH": ""},
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    document = json.loads(completed.stdout)
    rows = {row["id"]: row for row in document["data"]["connectors"]}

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
            ("SANDBOX", "core")
        ]
