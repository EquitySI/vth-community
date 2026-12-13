"""Run both packages' suites in one pytest process from the repository root.

Each package keeps its tests in ``tests/`` with a ``harness.py`` beside them, imported as the
top-level module ``harness``, and both have a ``tests/test_package.py``. Run apart, each is the
only ``harness`` and the only ``test_package``. Run together, the second would find the first
package's ``harness`` in ``sys.modules``. ``--import-mode=importlib`` (pytest.ini) gives every test
module a name from its path; this hook gives each package its own ``harness`` while its tests are
imported. No test file or helper of a package changes.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_HELPERS = ("harness",)


@pytest.hookimpl(tryfirst=True)
def pytest_collectstart(collector: pytest.Collector) -> None:
    if not isinstance(collector, pytest.Module):
        return
    folder = Path(str(collector.path)).parent
    if not (folder / "harness.py").is_file():
        return
    for name in _HELPERS:
        loaded = sys.modules.get(name)
        if loaded is not None and Path(getattr(loaded, "__file__", "")).parent != folder:
            del sys.modules[name]
    entry = str(folder)
    if entry in sys.path:
        sys.path.remove(entry)
    sys.path.insert(0, entry)
