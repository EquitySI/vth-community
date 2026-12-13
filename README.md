# vth-community

VTH community packages: data sources, execution algorithms and brokers, one folder per package.

This repository is private. The core (`EquitySI/vth`) names no repository; a person installs a
package from here by typing the URL (Spec 37 section 2, Spec 41 section 7).

## Layout

```text
data/<name>/        pyproject.toml  src/vth_data_<name>/   tests/    # kind source
execution/<name>/   pyproject.toml  src/vth_exec_<name>/   tests/    # kind execution
broker/<name>/      pyproject.toml  src/vth_broker_<name>/ tests/    # kind connector
```

| Folder | Distribution | Kind | Came from |
|---|---|---|---|
| `broker/connectors` | `vector-trading-connectors` (binance, bybit, dnse, okx, ssi) | `connector` | `EquitySI/vth-connector-contrib`, with history |
| `execution/exec` | `vector-trading-exec` (iceberg) | `execution` | `EquitySI/vth-exec-contrib`, with history |
| `data/okx` | `vth-data-okx` (`okx`) | `source` | core `vector_trading/services/sources/okx.py` |
| `data/bybit` | `vth-data-bybit` (`bybit`) | `source` | core `.../sources/bybit.py` |
| `data/hyperliquid` | `vth-data-hyperliquid` (`hyperliquid`) | `source` | core `.../sources/hyperliquid.py` |
| `data/dex` | `vth-data-dex` (`dex`) | `source` | core `.../sources/dex.py` |
| `data/vietnam-ssi` | `vth-data-vietnam-ssi` (`vietnam`) | `source` | core `.../sources/vietnam.py` |

The five source packages are the sources that left the core (COM-09). `vietnam-ssi` keeps the
source id `vietnam`, because the datasets already downloaded name that id in their sidecar; the
folder and the distribution say which vendor it is (SSI iboard). Core keeps `binance`, `yahoo`,
`tradingview`, `dnse` and `synthetic`. Install one with
`vth plugins install vth-data-<name> --url <this repository's URL> --folder data/<name>`.

The two moved packages keep their distribution names and their code, so every existing install and
Spec 36 stay true. Each folder keeps its own `README.md`, `AGENTS.md`, `CHANGELOG.md` and
`pyproject.toml`; the `[tool.vth]` table in that `pyproject.toml` is the manifest `vth plugins
install` shows (Spec 41 section 5). Read a folder's `AGENTS.md` before you change it.

## Check

The core (`vector-trading`) is private and not on PyPI: install it from a checkout first.

```bash
export VT_CORE_PATH=<path to a vector-trading checkout>
make install-core && make install     # install also installs the five data/<name> packages
make check              # every package: ruff, ruff format, mypy, pytest
make check-connectors   # broker/connectors only
make check-exec         # execution/exec only
make check-data         # the five data/<name> packages
make test               # pytest broker/connectors execution/exec -q
```

`pytest.ini` and `conftest.py` at the root let one `pytest` process run both suites: both packages
have a `tests/harness.py` and a `tests/test_package.py`, and the hook gives each package its own
`harness` while its tests import. Inside a package folder pytest still uses that package's own
`pyproject.toml`.

CI (`.github/workflows/check.yml`) runs one job per package on the core commit that package pins
(`broker/connectors` and `execution/exec` pin different commits). It needs the `CORE_TOKEN`
secret, a token that can read `EquitySI/vth`.

The `.github/workflows/` and `scripts/` folders inside `broker/connectors` and `execution/exec` are
the old repositories' own files, kept unchanged so the history reads straight through; GitHub runs
only the workflow at the root of this repository.
