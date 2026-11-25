# 0.1.0

- Add the `vector-trading-exec` distribution: `vector_trading_exec.algorithms()` and the single
  `xa` entry point in the `vector_trading.execution` group (Spec 35 §12).
- Add `iceberg`, the reference algorithm core does not ship: a fixed visible clip at the parent
  limit, one per window interval, the remainder on the last clip, `LIMIT/GTC`.
- Add the option parser, `EXEC_PARAM` refusals, the `run_algo`/`ScriptedSource`/`FakeClock` test
  suite, the reproducibility check and the Spec 35 AST lint.
- Add the core pin (`CORE_REVISION`, `aa92738`, contract revision 1) and the CI workflow.
