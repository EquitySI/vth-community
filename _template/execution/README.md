# Execution algorithm template

A working execution algorithm for vth. It is a template: **copy** it, never install it from here.

```text
cp -r _template/execution execution/<name>
mv execution/<name>/src/vth_exec_example execution/<name>/src/vth_exec_<name>
```

Then, in `execution/<name>`: replace `example` by `<name>` in `pyproject.toml`,
`src/vth_exec_<name>/__init__.py`, `src/vth_exec_<name>/algo.py` and `tests/test_package.py`, and write your
`validate`, `plan` and `decide`. Run `pytest` in the folder: it calls `check_algo`, the conformance function
of the execution contract, and runs the algorithm over scripted snapshots with `run_algo`.

The step-by-step guide is `docs/extending/execution-algo.md` in the vth repository.

| File | What it is |
|---|---|
| `pyproject.toml` | setuptools only, the entry point of group `vector_trading.execution`, the `[tool.vth]` manifest |
| `src/vth_exec_example/__init__.py` | `algorithms()`, the entry point |
| `src/vth_exec_example/algo.py` | the algorithm: `validate`, `plan`, `decide`; pure, no clock, no I/O |
| `tests/test_package.py` | `check_algo`, and a run of the algorithm |

An algorithm opens no connection and imports neither `vector_trading.connectors`, `httpx`, `socket`, `time`
nor `random` (the core's `lint_algo` refuses them). The manifest says `hosts = []` and `sends = "Nothing."`.
