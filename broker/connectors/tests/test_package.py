"""The package imports with no venue and keeps the language rules."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import vector_trading_connectors

ROOT = Path(vector_trading_connectors.__file__).parent
FORBIDDEN = {"requests", "pandas", "numpy"}


def test_imports_without_venue() -> None:
    assert vector_trading_connectors.__version__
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
