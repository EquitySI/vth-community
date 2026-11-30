"""The package contract: one entry point, the core revision, the core's lint and loader."""

from __future__ import annotations

import importlib.metadata
import re
import subprocess
import sys
from pathlib import Path

from vector_trading.services.execution import (
    BUILTIN_ALGOS,
    EXEC_CONTRACT_REVISION,
    discover_algos,
    lint_algo,
)

import vector_trading_exec
from vector_trading_exec import algorithms
from vector_trading_exec.iceberg import ALGORITHM

ROOT = Path(vector_trading_exec.__file__).parent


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


def test_algorithm_sources_pass_the_spec_35_lint() -> None:
    paths = sorted(ROOT.rglob("*.py"))
    assert paths
    findings = [item for path in paths for item in lint_algo(path)]
    assert not findings, "\n".join(findings)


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
        findings = lint_algo(path)
        if name.startswith("clean_"):
            assert findings == [], f"{name} was refused: {findings}"
            continue
        assert any("vector_trading.connectors" in item for item in findings), (
            f"{name} was not refused: {findings}"
        )


def test_core_discovers_the_iceberg() -> None:
    found = discover_algos()["iceberg"]
    assert found.name == ALGORITHM.name
    assert found.version == ALGORITHM.version
    assert found.contract_revision == ALGORITHM.contract_revision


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
