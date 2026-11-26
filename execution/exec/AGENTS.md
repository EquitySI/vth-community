# AGENTS.md: developer guide

This repository holds **external execution algorithms** for `vector-trading`, one module per
algorithm. Core owns the runtime, the service, the journal and the five built-in algorithms; this
repository owns the algorithms that are not in core and the tests that prove them on core's
harness.

## Read first

- Core `specs/35_EXECUTION_MODEL.md` — §3 models, §4 `ExecutionAlgo`, §8 built-ins, §12 the
  external seam and its AST lint.
- Core `specs/19_CODING_RULES.md` §3 and §9, `specs/20_TESTING_AND_QUALITY.md`.
- Core `vector_trading/services/execution/{models,plan,testing}.py` and
  `vector_trading/services/execution/algos/base.py`.
- Pinned core commit: `CORE_REVISION` (currently `aa92738`, EXE-02 on `main`). Contract revision
  **1**.

## Rules

- **Never edit the core here.** A missing capability or seam is an issue on
  [`EquitySI/vector-trading`](https://github.com/EquitySI/vector-trading), not a patch. Do not
  copy core models; import them.
- **An algorithm may not reach a connector or a clock.** No connector handle, no service, no
  `MarketSource`, no clock, no sleeper, no network, no filesystem, no logging. The only inputs are
  `(parent, constraints)`, `(snapshot, state)` and the parent's own options.
- **The banned imports are the spec's lint:** `vector_trading.connectors`, `httpx`, `socket`,
  `time`, `random`, and calls to `datetime.now`. `tests/test_package.py` parses every file in
  `vector_trading_exec/` and fails on them. Do not weaken the check.
- **`Decimal` for every price, quantity and weight.** A `float` or `bool` is refused, never
  coerced. Parse an option from a decimal string; never round a parent silently.
- **Pure and deterministic.** `validate`, `plan` and `decide` are synchronous and total over the
  states the runtime can present. The same inputs give the same slices, the same indexes and the
  same `content_hash`. No state outside the parent; a rerun reuses the plan.
- **`decide` returns exactly one `Send`, `Wait`, `Finish` or `Refuse`.** A `Wait(until)` is
  strictly after `snapshot.at`; a `Send` matches the planned slice's index, quantity and price
  rule; `Finish` is not `DONE` (the runtime reconciles the terminal state).
- **One module per algorithm.** Every public module in `vector_trading_exec/` must expose
  `ALGORITHM` (an instance). A helper module starts with `_`. There is one entry point, `xa =
  "vector_trading_exec:algorithms"`; **never add a per-algorithm entry point** and never edit
  `pyproject.toml` to add an algorithm.
- **The core pin is a rule.** `contract_revision` is core's `EXEC_CONTRACT_REVISION` (1). A core
  bump updates `CORE_REVISION` and `.github/workflows/check.yml` in the same PR, with a note on
  what changed; a mismatch is `EXEC_PLUGIN` at load time.
- **The core must not import this package.** Do not add `vector_trading-exec` to core's
  dependencies, tests, fixtures or docs. The acceptance line is: uninstall it and core's suite
  still passes.

## Layout

```
vector_trading_exec/
  __init__.py     algorithms(): import each public module, return its ALGORITHM
  _options.py     the one option parser (EXEC_PARAM names the option)
  iceberg.py      the reference algorithm and its ALGORITHM instance
  py.typed
tests/
  harness.py      one parent, constraints, scripted snapshots
  test_iceberg.py plan, decide, refusals, reproducibility, FakeClock
  test_package.py entry point, contract revision, AST lint, no core import
docs/
  ADD_AN_ALGORITHM.md
```

## Tests

- Use core's own harness: `ScriptedSource`, `FakeClock`, `run_algo`, or the pure models directly.
  **No network, no `sleep`, no live venue, no `pytest.mark.network` test.**
- Every algorithm needs: a plan whose slices sum exactly to the parent with the remainder on the
  last slice; a `decide` sequence that waits, sends and finishes; an `EXEC_PARAM` naming the field
  for a bad option; and a reproducibility check (`content_hash` equal for equal inputs).
- Tests may import `vector_trading.connectors.models` to build fixtures; the AST lint applies to
  the package under `vector_trading_exec/`, not to `tests/`.
- `tests/test_package.py` also asserts that importing `vector_trading_exec` does not import
  `vector_trading`, and that the installed distribution declares exactly one `xa` entry point.

## Verify

```bash
export VT_CORE_PATH=<path to a vector-trading checkout at the pin>
make install-core
pip install -e ".[dev]"
env -u VT_HOME -u VT_ALPHAS_DIR -u VT_CONNECTORS make check
env -u VT_HOME -u VT_ALPHAS_DIR -u VT_CONNECTORS pytest -q
```

One command checks one exact commit in a clean checkout and records the result as the commit
status `local/make-check`:

```bash
scripts/check_head.sh [--no-post] <40-hex sha>
```

It reads the repository from `gh`, and the core and its pin from the pinned URL in that commit's
`.github/workflows/check.yml`. It runs only a commit on one of this repository's own branches, and
`--no-post` posts nothing. The states:

- `success` (exit 0): `make check` exited 0 at that commit.
- `failure` (exit 1): this repository's `make install` or `make check` failed, or `CORE_REVISION`
  differs from the pin: the code is wrong.
- `error` (exit 3): it could not run: the core did not install, a download or the network failed,
  or a step outside the code broke. Exit 2 means it refused and posted nothing.

While hosted jobs do not start, each pull request head and each new `main` head is checked with it.
A `check` job with 0 steps and the annotation "The job was not started" never ran the code: it is
no result.
