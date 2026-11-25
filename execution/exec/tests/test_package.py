"""The package contract: one entry point, the core revision, and Spec 35's import lint."""

from __future__ import annotations

import ast
import importlib.metadata
import re
import subprocess
import sys
from pathlib import Path

from vector_trading.services.execution import BUILTIN_ALGOS, EXEC_CONTRACT_REVISION

import vector_trading_exec
from vector_trading_exec import algorithms
from vector_trading_exec.iceberg import ALGORITHM

ROOT = Path(vector_trading_exec.__file__).parent
FORBIDDEN = ("vector_trading.connectors", "httpx", "socket", "time", "random")


def test_algorithms_returns_the_iceberg() -> None:
    result = algorithms()
    assert result == [ALGORITHM]
    assert result[0] is ALGORITHM


def test_the_declared_contract_matches_the_core() -> None:
    assert ALGORITHM.name == "iceberg"
    assert re.fullmatch(r"[a-z0-9-]+", ALGORITHM.name)
    assert ALGORITHM.name not in BUILTIN_ALGOS
    assert ALGORITHM.version
    assert dict(ALGORITHM.options_schema) == {"clip_qty": "decimal"}
    assert ALGORITHM.contract_revision == EXEC_CONTRACT_REVISION == 1
    assert ALGORITHM.plan_with_history is None


def test_the_distribution_declares_one_entry_point() -> None:
    entries = [
        entry
        for entry in importlib.metadata.entry_points(group="vector_trading.execution")
        if entry.name == "xa"
    ]
    assert len(entries) == 1
    entry = entries[0]
    assert entry.value == "vector_trading_exec:algorithms"
    loaded = entry.load()
    assert loaded is algorithms
    assert [algorithm.name for algorithm in loaded()] == ["iceberg"]


def _forbidden(module: str) -> bool:
    return any(module == prefix or module.startswith(prefix + ".") for prefix in FORBIDDEN)


def _violations(path: Path) -> list[str]:
    """Every Spec 35 section 12 lint violation in ``path``.

    A from-import names its target in two pieces (``node.module`` plus each alias), so
    ``from vector_trading import connectors`` must be tested as the joined target; checking
    only ``node.module`` would let it through. A dotted alias or ``import a.b`` is covered by
    the direct name check.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _forbidden(alias.name):
                    found.append(f"{path}: imports {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None and _forbidden(node.module):
                found.append(f"{path}: imports {node.module}")
            module = node.module or ""
            for alias in node.names:
                target = f"{module}.{alias.name}" if module else alias.name
                if _forbidden(target):
                    found.append(f"{path}: imports {target}")
        elif isinstance(node, ast.Attribute) and node.attr == "now":
            found.append(f"{path}: accesses .now; datetime.now is banned")
    return found


def test_algorithm_sources_pass_the_spec_35_lint() -> None:
    paths = sorted(ROOT.rglob("*.py"))
    assert paths
    violations = [item for path in paths for item in _violations(path)]
    assert not violations, "\n".join(violations)


def test_the_lint_refuses_every_from_import_form(tmp_path: Path) -> None:
    cases = {
        "from_connectors.py": "from vector_trading import connectors\n",
        "from_connectors_as.py": "from vector_trading import connectors as c\n",
        "from_connectors_service.py": "from vector_trading.connectors import service\n",
        "plain_import.py": "import vector_trading.connectors.service as svc\n",
        "clean_from_import.py": "from vector_trading.services.execution import Send\n",
    }
    for name, source in cases.items():
        path = tmp_path / name
        path.write_text(source, encoding="utf-8")
        violations = _violations(path)
        if name.startswith("clean_"):
            assert violations == [], f"{name} was refused: {violations}"
            continue
        assert any("vector_trading.connectors" in item for item in violations), (
            f"{name} was not refused: {violations}"
        )


def test_importing_the_package_does_not_import_the_core() -> None:
    code = (
        "import sys\n"
        "import vector_trading_exec\n"
        "bad = [\n"
        "    name\n"
        "    for name in sys.modules\n"
        "    if name == 'vector_trading' or name.startswith('vector_trading.')\n"
        "]\n"
        "print(','.join(bad))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT.parent,
    )
    assert result.stdout.strip() == ""
