# Contributing

Read [`AGENTS.md`](AGENTS.md) first: it holds the repository rules (never edit core, an algorithm
may not reach a connector or a clock, `Decimal` everywhere, one module per algorithm, no
per-algorithm entry point).

The full walkthrough — the module shape, `options_schema`, the plan/decide contract, the
`run_algo` tests, the AST lint and the review checklist — is in
[`docs/ADD_AN_ALGORITHM.md`](docs/ADD_AN_ALGORITHM.md).

Start a new algorithm from `vector_trading_exec/iceberg.py`. Keep the core pin in `CORE_REVISION`
and `.github/workflows/check.yml` in sync, and run `make check` before opening a PR.
