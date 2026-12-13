# Data source template

A working data source for vth. It is a template: **copy** it, never install it from here.

```text
cp -r _template/data data/<name>
mv data/<name>/src/vth_data_example data/<name>/src/vth_data_<name>
```

Then, in `data/<name>`: replace `example` by `<name>` in `pyproject.toml`, `src/vth_data_<name>/__init__.py`
and `tests/test_package.py`; set `hosts` and `sends` in `[tool.vth]` to what your source really contacts
and sends; point `BASE` and `fetch` at your vendor. Run `pytest` in the folder: it calls `check_source`, the
conformance function of the data contract.

The step-by-step guide is `docs/extending/data-source.md` in the vth repository.

| File | What it is |
|---|---|
| `pyproject.toml` | setuptools only, the entry point of group `vector_trading.sources`, the `[tool.vth]` manifest |
| `src/vth_data_example/__init__.py` | the `Source` subclass: `markets`, `plan`, `fetch` |
| `tests/test_package.py` | `check_source`, offline, over a mock transport |

No file here holds a secret, and the test opens no connection: `api.vendor.invalid` never resolves.
