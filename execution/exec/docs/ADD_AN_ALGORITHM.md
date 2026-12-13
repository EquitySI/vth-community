# Adding an algorithm

Read [`AGENTS.md`](../AGENTS.md), then Spec 35 §4 (the protocol), §8 (what the built-ins already
do) and §12 (the external seam) in a `vector-trading` checkout. This repository owns algorithms the
core does not ship; never edit core here.

## 1. Copy the reference module

```bash
cp vector_trading_exec/iceberg.py vector_trading_exec/<name>.py
```

Set:

```python
class <Name>Algo(ExecutionAlgo):
    name = "<name>"                 # [a-z0-9-]+, not one of market, limit, best-bid-ask, twap, vwap
    version = "1.0.0"
    options_schema = MappingProxyType({...})   # every option and its type
    contract_revision = EXEC_CONTRACT_REVISION
    plan_with_history = None       # or a callable(parent, constraints, history) -> slices
```

and end the module with `ALGORITHM = <Name>Algo()`. The module is public (no leading `_`), so
`algorithms()` picks it up.

## 2. Declare the entry point (once, already done)

`pyproject.toml` has the one entry point:

```toml
[project.entry-points."vector_trading.execution"]
xa = "vector_trading_exec:algorithms"
```

Every public module is imported by `algorithms()` and its `ALGORITHM` returned. **Do not add a
second entry point and do not edit `pyproject.toml` for a new algorithm.** A separate
distribution declares its own entry point in the same group; core loads them after the five
built-ins.

## 3. Keep the algorithm pure

- `validate(parent, constraints)` checks the parent's arithmetic (symbol, `qty` on `step_size`,
  `limit_price` on `tick_size`, window, interval, every option) and raises `EXEC_PARAM` with
  `details.field` naming the field.
- `plan(parent, constraints)` returns the whole parent up front. Every slice's `index` is its
  position; `due_at` is inside `[window.start, window.end)`; quantities are `Decimal`, positive,
  on `step_size`, and sum exactly to `qty` with the remainder on the last slice (the core's
  `validate_plan` enforces this).
- `decide(snapshot, state)` is total: `Wait(until)` with `until > snapshot.at`, `Send` naming the
  next unsent slice with its planned quantity and price rule, `Finish` when the plan or the window
  ends, `Refuse` with an `EXEC_*` code when the snapshot cannot be traded.
- No I/O, no clock, no random, no connector, no service, no state outside the parent. The banned
  imports are in `AGENTS.md`; `tests/test_package.py` is the AST gate.

## 4. Add the tests

Use core's harness, not a mock service:

```python
from vector_trading.services.execution import (
    FakeClock, ScriptedSource, Send, Wait, Finish, Refuse, ExecutionParam,
    content_hash, run_algo,
)

def test_plan_sums_to_the_parent_with_the_remainder_last(): ...
def test_decide_waits_sends_and_finishes(): ...
def test_a_bad_option_is_exec_param_naming_the_field(): ...
def test_the_same_inputs_make_the_same_plan_and_hash(): ...
```

Also cover the arithmetic refusals that matter for your algorithm (step, tick, window,
`min_qty`/`min_notional`, a bad enum) and at least one `Refuse` or `Finish("window-end")` path.
No network, no `sleep`, no live venue. `tests/harness.py` has the parent and snapshot factories.

## 5. Document it

- Add a row to the README table and the "fixture-proven, no live run" line stays true.
- Add `<name>.md` or a `NOTES.md` section: the rule, the parameters, the arithmetic, the failure
  modes and why this algorithm is not already in core.
- Add a `CHANGELOG.md` entry.

## 6. Pass the gate

```bash
export VT_CORE_PATH=<checkout at CORE_REVISION>
make install-core
pip install -e ".[dev]"
env -u VT_HOME -u VT_ALPHAS_DIR -u VT_CONNECTORS make check
```

## Review checklist

- [ ] `name` is valid, not reserved, and `version` is non-empty.
- [ ] `options_schema` declares **every** option with `int`, `decimal`, `str` or `enum`; every
      option is parsed, type-checked and range-checked; a bad one is `EXEC_PARAM` naming it.
- [ ] `contract_revision == EXEC_CONTRACT_REVISION` (1) and the core pin is unchanged.
- [ ] `validate` checks symbol, `qty`/`step_size`, `limit_price`/`tick_size`, the window, the
      interval and every option; nothing is rounded silently.
- [ ] `plan` is deterministic, indexes are 0..n-1, due times are in the window, quantities sum to
      `qty` and the remainder is on the last slice.
- [ ] `decide` is total; `Wait` is future; `Send` matches the plan; `Finish`/`Refuse` use the
      spec's values and codes.
- [ ] No `float`/`bool`, no banned import, no `datetime.now`, no connector, no clock, no I/O.
- [ ] The tests prove plan, decide, a named refusal and a reproducible `content_hash`; no network,
      no `sleep`.
- [ ] README, NOTES and CHANGELOG are updated; `make check` is green.
