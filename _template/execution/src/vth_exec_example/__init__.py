"""An execution algorithm for vth, written from the template (Spec 35 section 12, Spec 41 section 2.3).

The entry point is `algorithms()`. Importing this module must not import `vector_trading`: the
core may be absent when something only lists the package.

Rename: replace `example` by your name in `pyproject.toml`, in `algo.py` (the `name`) and in
`tests/test_package.py`, and rename this folder to `vth_exec_<your name>`.
"""

from __future__ import annotations

from typing import Any

__version__ = "0.1.0"


def algorithms() -> list[Any]:
    """The algorithms of this package; vth reads this function through the entry point."""
    from vth_exec_example.algo import ALGORITHM

    return [ALGORITHM]
