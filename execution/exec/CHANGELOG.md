# Changelog

All notable changes to `vector-trading-exec`, newest first.

## Unreleased

- Changed: the core pin is `b9f88d8` (EXE-06, contract revision 1), which loads external
  algorithms; a test proves the core's `discover_algos()` finds `iceberg` through the entry point.
  At this pin the core installs the `vth` command. `vth exec run --algo iceberg` resolves the
  algorithm but has no flag for `clip_qty`, so it is refused with `EXEC_PARAM`.
- Changed: `iceberg` builds its tips from the core's `OrderType.LIMIT` and `TimeInForce.GTC`
  instead of cast strings; what it plans and decides is unchanged.
- Changed: `tests/test_package.py` runs the core's `lint_algo` instead of a local copy of the
  Spec 35 lint.
- Rename: the repository is `EquitySI/vth-exec-contrib`, the core is installed from `EquitySI/vth`
  at the same pinned commit, and the command is `vth` (the core keeps `pbt` as an alias until
  0.3.0). At the pinned core `aa92738`, `vth` is not yet a command: the core still installs `pbt`.

## 0.1.0

- Add the `vector-trading-exec` distribution: `vector_trading_exec.algorithms()` and the single
  `xa` entry point in the `vector_trading.execution` group (Spec 35 §12).
- Add `iceberg`, the reference algorithm core does not ship: a fixed visible clip at the parent
  limit, one per window interval, the remainder on the last clip, `LIMIT/GTC`.
- Add the option parser, `EXEC_PARAM` refusals, the `run_algo`/`ScriptedSource`/`FakeClock` test
  suite, the reproducibility check and the Spec 35 AST lint.
- Add the core pin (`CORE_REVISION`, `aa92738`, contract revision 1) and the CI workflow.
