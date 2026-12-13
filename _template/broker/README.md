# Broker connector template

A working broker connector for vth. It is a template: **copy** it, never install it from here.

```text
cp -r _template/broker broker/<name>
mv broker/<name>/src/vth_broker_example broker/<name>/src/vth_broker_<name>
```

Then, in `broker/<name>`: replace `example` by `<name>` in `pyproject.toml`,
`src/vth_broker_<name>/__init__.py` and `tests/test_package.py`. Run `pytest` in the folder: it calls
`check_connector`, the conformance function of the broker contract, and the `ConnectorContract` suite.

**This template trades with no venue.** `TemplateConnector` extends the core's in-memory fake: it keeps a
fake account in memory, needs no credential that means anything and opens no connection. `venue.invalid`
never resolves. To trade with a real venue, change the base class to `Connector`, implement each `async`
method, list the hosts you really contact in `hosts` and `[tool.vth]`, name every credential field in
`[tool.vth] credentials`, and keep the tests green. A connector receives the credentials of the account it
trades: a reviewer reads it before it is merged. Real keys never go in a file of this repository.

The step-by-step guide is `docs/extending/broker.md` in the vth repository.

| File | What it is |
|---|---|
| `pyproject.toml` | setuptools only, the entry point of group `vector_trading.connectors`, the `[tool.vth]` manifest |
| `src/vth_broker_example/__init__.py` | the `Connector` subclass with its id and hosts |
| `tests/test_package.py` | `check_connector`, and the shared `ConnectorContract` behaviours |
