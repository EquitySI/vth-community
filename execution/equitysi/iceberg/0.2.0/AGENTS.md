# AGENTS.md: equitysi.iceberg

This version folder holds one external execution algorithm, `iceberg`, for vth. The core owns the
runtime, the service, the journal and the built-in algorithms; this package owns `iceberg` and
the tests that prove it on the core's harness. It is on the money path: change it only with its
tests and a maintainer's review.

## Read first

- The core's `specs/35_EXECUTION_MODEL.md`: section 3 models, section 4 `ExecutionAlgo`, section 8
  built-ins, section 12 the external seam and its AST lint.
- The core's `vector_trading/services/execution/{models,plan,testing}.py`.
- `_template/execution/` of this repository: the contract of an execution entry.

## Rules

- **A released version folder never changes.** A fix is a new folder, `0.2.1/`, with its note in
  the entry's `README.md` front matter.
- **Never edit the core here.** A missing seam is an issue on `EquitySI/vth`.
- **An algorithm reaches no connector and no clock.** The only inputs are `(parent, constraints)`,
  `(snapshot, state)` and the parent's own options. The lint refuses `vector_trading.connectors`,
  `httpx`, `socket`, `time`, `random` and `datetime.now`; do not weaken `tests/test_package.py`.
- **`Decimal` for every price and quantity.** A `float` or `bool` option is refused, never coerced.
- **Pure and deterministic.** The same inputs give the same slices and the same `content_hash`.
- **The name stays `iceberg`.** Journals and records name the algorithm; a rename breaks them.
- **One algorithm, one package.** Another algorithm is another entry:
  `make new TYPE=execution OWNER=<login> SLUG=<slug>`.

## Layout

```text
src/vth/community_equitysi/iceberg/
  __init__.py     the package; imports nothing of the core
  _options.py     the option parser (EXEC_PARAM names the option)
  iceberg.py      IcebergAlgo and its ALGORITHM instance
tests/
  harness.py      one parent, constraints, scripted snapshots
  test_iceberg.py plan, decide, refusals, reproducibility, FakeClock
  test_package.py the entry point, the contract revision, the lint, no core import
```

## Verify

```bash
make install-legacy      # at the root: this package and its dev tools, editable
make check-iceberg       # ruff, ruff format, mypy and pytest in this folder
```
