# exec-contrib

`vector-trading-exec` is the external algorithm package for `vector-trading`'s execution seam
(Spec 35 §12). One module per algorithm; core discovers the package through one entry point and
never imports it. An algorithm is a pure scheduler over core's frozen models: no connector, no
clock, no I/O, no signal.

This repository ships one reference algorithm the core does not ship. The core already has
`market`, `limit`, `best-bid-ask`, `twap` and `vwap`.

| Algorithm | Slices | Price rule | TIF | Proven |
|---|---|---|---|---|
| **`iceberg`** | `clip_qty` repeated, remainder on the last clip, one per `window.interval`; `n = ceil(qty / clip_qty)` must fit the window | `LIMIT@parent.limit_price` (required) | `GTC`; the runtime cancels its own unfilled tip before the next clip and at window end | `run_algo` on `ScriptedSource` + `FakeClock`. No live run. |

**Fixture-proven, no live run.** The algorithm tests use core's `ScriptedSource`, `FakeClock`,
`run_algo` and the pure models; the package tests are metadata, AST and subprocess checks. No test
opens a socket, sleeps, or submits an order to a venue. No live account has been used. `iceberg`
slices an order; it is not a strategy, a signal or an alpha.

## Discovery

`pyproject.toml` declares one entry point in the group Spec 35 §12 loads after the built-ins:

```toml
[project.entry-points."vector_trading.execution"]
xa = "vector_trading_exec:algorithms"
```

`algorithms()` imports every public module in `vector_trading_exec` and returns its `ALGORITHM`.
Adding an algorithm is one file; there is no registry to edit, no per-algorithm entry point and no
second value in the group. Core validates the returned algorithm's `name`, `version`,
`options_schema` and `contract_revision`; a broken package is `EXEC_PLUGIN`, never a bare
`ImportError`.

The algorithm package imports only `vector_trading.services.execution` (the seam, models, errors
and test helpers). Spec 35 §12's lint refuses `vector_trading.connectors`, `httpx`, `socket`,
`time`, `random` and calls to `datetime.now`; `tests/test_package.py` runs the core's `lint_algo`
on every file in this package, and checks that it refuses `from vector_trading import connectors`
(plain and aliased) and `from vector_trading.connectors import ...`. The core's loader runs the
same `lint_algo` before it accepts the algorithm. `lint_algo` is a review gate, not isolation:
`import vector_trading` followed by attribute access, or a dynamic import, can still reach a
connector, and a hostile package needs a process boundary (Spec 35 §12).

## The core pin

This package is proven against core commit **`b9f88d8bd2e6f875ed53dca5753a318942fb42b0`** (short
`b9f88d8`, EXE-06 on `main`: the external algorithm loader `discover_algos`, `lint_algo`, and the
`OrderType` and `TimeInForce` exports). The pin is:

- `CORE_REVISION` — the full SHA, read by `make core-revision`;
- `.github/workflows/check.yml` — installs exactly that commit and refuses a different one.

The algorithm's `contract_revision` is core's `EXEC_CONTRACT_REVISION`, currently **1**. A core
bump is a change here: update `CORE_REVISION` and the workflow SHA, re-run `make check`, and say
what changed. Core's loader refuses a revision above or below its own with `EXEC_PLUGIN` naming
both numbers. The core is never edited here; a missing seam is an issue on
[`EquitySI/vth`](https://github.com/EquitySI/vth).

Core must not import this package: uninstall `vector-trading-exec` and core's own suite still
passes. The verification is in the report for the card and in the workflow's
`Core works without this package` step; it is the acceptance line that keeps the seam honest.

## Install and verify

The core is private and unpublished, so install it from a checkout at the pinned commit:

```bash
export VT_CORE_PATH=/path/to/vector-trading
make install-core            # pip install -e "$VT_CORE_PATH"
pip install -e ".[dev]"
env -u VT_HOME -u VT_ALPHAS_DIR -u VT_CONNECTORS make check
env -u VT_HOME -u VT_ALPHAS_DIR -u VT_CONNECTORS pytest -q
```

`make check` runs `ruff check`, `ruff format --check`, `mypy vector_trading_exec` and
`pytest -q -m "not network"`. `make install` is `pip install -e ".[dev]"` when the core is already
installed. There is no `network`-marked test in this repository.

## Safety

Not financial advice. A dry run and every guard (halt, `live_enabled`, caps, daily caps, lock,
idempotency) live in core's connector service, not here. An order that reaches a matching engine
cannot be recalled by this package.

## Documentation

- [`NOTES.md`](NOTES.md) — the `iceberg` rule, its parameters, arithmetic and failure modes, and
  why it is an iceberg rather than a POV schedule.
- [`docs/ADD_AN_ALGORITHM.md`](docs/ADD_AN_ALGORITHM.md) — the checklist for the next algorithm.
- [`AGENTS.md`](AGENTS.md) — the repository rules (the core is not edited here; an algorithm may
  not reach a connector or a clock).
- [`CHANGELOG.md`](CHANGELOG.md) — release notes.
