# equitysi.iceberg

`equitysi.iceberg` is an execution algorithm package for vth's execution seam (Spec 35 section
12). It ships one algorithm the core does not have, **`iceberg`**: a fixed visible clip at the
parent's limit price, one clip per window interval, with the remainder on the last clip. The core
already has `market` and `limit`; `best-bid-ask`, `twap` and `vwap` are plugins of this repository.

| Algorithm | Slices | Price rule | TIF | Proven |
|---|---|---|---|---|
| **`iceberg`** | `clip_qty` repeated, remainder on the last clip, one per `window.interval`; `n = ceil(qty / clip_qty)` must fit the window | `LIMIT@parent.limit_price` (required) | `GTC`; the runtime cancels its own unfilled tip before the next clip and at window end | `run_algo` on `ScriptedSource` + `FakeClock`. No live run. |

**Fixture-proven, no live run.** The algorithm tests use the core's `ScriptedSource`, `FakeClock`,
`run_algo` and the pure models; the package tests are metadata, AST and subprocess checks. No test
opens a socket, sleeps, or submits an order to a venue. `iceberg` slices an order; it is not a
strategy, a signal or an alpha.

## A re-release of vector-trading-exec

This package is `vector-trading-exec` 0.1.0 (the former `execution/exec` folder) laid out as an
entry of the community template: the id `equitysi.iceberg`, the import path
`vth.community_equitysi.iceberg`, one entry point per algorithm and no core pin of its own (the
repository's `CORE_REVISION` is the one pin). The algorithm is unchanged: its name stays
`iceberg`, its version `1.0.0`, its options `{"clip_qty": "decimal"}`, so a journal that names
`iceberg` still matches. Do not install both packages: each registers `iceberg`.

## Discovery

```toml
[project.entry-points."vector_trading.execution"]
iceberg = "vth.community_equitysi.iceberg.iceberg:IcebergAlgo"
```

The core loads the class, validates its `name`, `version`, `options_schema` and
`contract_revision` (the core's `EXEC_CONTRACT_REVISION`, 1) and runs its `lint_algo` on the
source first. A broken package is `EXEC_PLUGIN`, never a bare `ImportError`. Importing
`vth.community_equitysi.iceberg` does not import `vector_trading`.

The algorithm imports only `vector_trading.services.execution`. The lint refuses
`vector_trading.connectors`, `httpx`, `socket`, `time`, `random` and calls to `datetime.now`;
`tests/test_package.py` runs it on every file of the package. `lint_algo` is a review gate, not
isolation (Spec 35 section 12).

## Check it

At the repository root, with the core at `CORE_REVISION` installed (`make install`):

```bash
make check TYPE=execution ENTRY=execution/equitysi/iceberg
make build TYPE=execution ENTRY=execution/equitysi/iceberg
make check-iceberg    # this folder's gate: ruff, ruff format, mypy, pytest with the package installed
```

## Safety

Not financial advice. A dry run and every guard (halt, `live_enabled`, caps, daily caps, lock,
idempotency) live in the core's connector service, not here. An order that reaches a matching
engine cannot be recalled by this package.

## Documentation

- [`NOTES.md`](../NOTES.md): the rule, its parameters, arithmetic and failure modes.
- [`AGENTS.md`](../AGENTS.md): the rules for a change here.
- [`CHANGELOG.md`](../CHANGELOG.md): release notes.
