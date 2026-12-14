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

## Catalog

`index.json` is the catalog of the packages (schema `vth.plugin.catalog.v1`, Spec 41 section 15). It is what
`vth plugins install <name> [--version V]` reads to find the versions of a package and the commit
that holds each. One entry per package: `name`, `kind` (`source`, `execution`, `connector`),
`folder`, `title`, `latest` and `versions`, each `{version, commit, yanked}`. Every package is at
`0.1.0` and each has that one line, with the commit that holds it.

```json
{"name": "vth-data-okx", "kind": "source", "folder": "data/okx", "title": "OKX data source",
 "latest": "0.1.0", "versions": [{"version": "0.1.0", "commit": "<40 hex>", "yanked": false}]}
```

### Release a version

1. Change the package, bump `[project].version` in its `pyproject.toml` (and its `CHANGELOG.md`),
   and merge the pull request. The release commit is the commit on `main` that merges it; it must hold the
   package at the new version.
2. In the next pull request, add one line to the package's `versions` with that version and that
   commit, and set `latest` to it. `latest` is not a free choice: it is the highest version that is
   neither a prerelease (`-rc.1`) nor yanked, and the validator fails any other value.
3. `make check-catalog` must pass. A commit is added to the catalog only after it is on `main`,
   so a version cannot name a commit that is not reachable from `main`.

### Yank a bad version

Never delete or edit its line. Set `"yanked": true` on it and, if it was `latest`, point `latest`
at the highest release that is not yanked in the same pull request. A yanked version is never
`latest`; it installs only when a person names it with `--version`.

### What `make check-catalog` checks

`node scripts/validate-catalog.js index.json` exits 0 when the catalog is valid and 1 when it is
not (2 on a usage error). It reads `index.json` and git, nothing else; it opens no network
connection and writes no file.

- the shape: the schema, no unknown or repeated key, a `kind` that matches the `folder`
  (`data/`, `execution/`, `broker/`), versions as `major.minor.patch[-pre]`, a 40-hex `commit`,
  no repeated version or commit;
- at each version's commit, `<folder>/pyproject.toml` has the entry's `name`, that `version`, and
  `[tool.vth] kind` equal to the entry's `kind`;
- every commit exists and is reachable from `main` (`origin/main`, else `main`; `--main REF`);
- an existing line is never edited except `yanked`, and no line or package is removed, compared
  with the catalog at the base (`origin/main`, else `main`; `--base REF`, or `CATALOG_BASE` for
  `make`); a first catalog has nothing to compare with;
- `latest` is a version, is not yanked, and is the highest non-prerelease non-yanked version.

`tests/validate-catalog.test.js` runs these rules against small git repositories it builds in a
temporary folder (`node --test tests/validate-catalog.test.js`). It needs Node 20 or newer and a
checkout with the history of `main` (CI fetches all of it).

## Check

The core (`vector-trading`) is private and not on PyPI: install it from a checkout first.

```bash
export VT_CORE_PATH=<path to a vector-trading checkout>
make install-core && make install     # install also installs the five data/<name> packages
make check              # the catalog, then every package: ruff, ruff format, mypy, pytest
make check-catalog      # index.json only: node and git, no core needed
make check-connectors   # broker/connectors only
make check-exec         # execution/exec only
make check-data         # the five data/<name> packages
make test               # pytest broker/connectors execution/exec -q
```

`pytest.ini` and `conftest.py` at the root let one `pytest` process run both suites: both packages
have a `tests/harness.py` and a `tests/test_package.py`, and the hook gives each package its own
`harness` while its tests import. Inside a package folder pytest still uses that package's own
`pyproject.toml`.

CI (`.github/workflows/check.yml`) runs a `catalog` job (no secret) and one job per package on the core commit that package pins
(`broker/connectors` and `execution/exec` pin different commits). The package jobs need the `CORE_TOKEN`
secret, a token that can read `EquitySI/vth`.

The `.github/workflows/` and `scripts/` folders inside `broker/connectors` and `execution/exec` are
the old repositories' own files, kept unchanged so the history reads straight through; GitHub runs
only the workflow at the root of this repository.
