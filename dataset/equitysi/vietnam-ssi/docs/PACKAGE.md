# vth-data-vietnam-ssi

Vietnam stocks, ETFs, VN30 futures and indices from SSI iboard: a data source for vth, id `vietnam`. Public endpoints only: no key, no login.

It was part of the vth core and moved here with its code and tests unchanged. A dataset already
downloaded from `vietnam` stays readable without this package; installing it restores refresh and
new downloads.

## Install

```bash
vth plugins install vth-data-vietnam-ssi --url https://github.com/EquitySI/vth-community --folder dataset/equitysi/vietnam-ssi/0.1.0
vth data sources        # lists `vietnam`
```

`vth plugins install` prints the manifest below before it installs; read it.

## What it contacts

| | |
|---|---|
| Hosts | iboard-api.ssi.com.vn, iboard-query.ssi.com.vn |
| Sends | The manifest's `sends` line: symbols, interval and time range of what you ask for. |
| Credentials | none |
| Markets | `hose`, `hnx`, `upcom`, `etf`, `futures`, `index` |

## Check

```bash
export VT_CORE_PATH=<path to a vector-trading checkout>
make install-core && make install
make check            # ruff, ruff format, mypy, the network-free tests
```

The tests use mocked transports and never open a socket. `tests/test_package.py` runs the core's
`check_source` and fails when the code names a host the manifest does not list.
