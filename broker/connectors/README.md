# connector-contrib

`vector-trading-connectors`: live-trading venue connectors for `vector-trading`, one subpackage per venue,
built on the shared connector contract in the core.

## Entry point

One entry point in the group `vector_trading.connectors`:

```
cn = "vector_trading_connectors:connectors"
```

`connectors()` imports each venue subpackage that exists and returns its `CONNECTOR` class.

## Install

The core is private and not on PyPI; install it from a checkout first.

```
export VT_CORE_PATH=/path/to/vector-trading
make install-core
make install
make check
```

## Use

```
pbt connectors list
```

See `AGENTS.md` and `CONTRIBUTING.md` to add a venue.
