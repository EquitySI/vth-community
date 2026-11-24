# connector-contrib

`vector-trading-connectors` is the venue-connector package for `vector-trading`. One package, one
subpackage per venue, all built on the core `Connector` contract (Spec 33): signed REST calls, venue
payloads parsed into the normalized models, and a closed error table. A connector maps, signs and
translates; it never decides whether an order is allowed — rounding, constraint checks, caps, halts,
dry-run and idempotency live in core (decision C7).

The package has one entry point, `cn = "vector_trading_connectors:connectors"`. `connectors()`
imports every venue subpackage that exists and returns its `CONNECTOR` class. There is no per-venue
entry point and no registry file to edit.

## Venues

Only merged venues are listed. Bybit is not included in this release.

| Venue | Environments | Authentication | Proven |
|---|---|---|---|
| **OKX Spot** (`okx`) | `SANDBOX` is OKX demo trading on the production host `openapi.okx.com`, marked with `x-simulated-trading: 1`; `LIVE` is the same host without the marker | API key + secret + passphrase (HMAC-SHA256, ISO-8601 millisecond timestamp) | Fixture-tested contract and venue suites; an opt-in `@pytest.mark.network` test reads public demo instruments. No demo account has been used. |
| **Binance Spot** (`binance`) | `SANDBOX` is the spot testnet `testnet.binance.vision`; `LIVE` is `api.binance.com` and its documented mirrors | API key + secret (HMAC-SHA256) | Fixture-tested contract and venue suites; an opt-in `@pytest.mark.network` test reads the public testnet clock and `exchangeInfo`. No testnet account has been used. |
| **DNSE OpenAPI** (`dnse`) | `SANDBOX` is the UAT host `openapi-uat.dnse.com.vn`; `LIVE` is `openapi.dnse.com.vn` | API key + secret (HMAC-SHA256 `X-Signature`), then an email or Smart OTP that mints the 8-hour trading token required for order writes | Fixture-tested only; the UAT host has not been exercised. No account has been used. |
| **SSI FastConnect** (`ssi`) | `LIVE` only (`fc-tradeapi.ssi.com.vn`); SSI publishes no public test host for FastConnect Trading | ConsumerID + ConsumerSecret + RSA private key (SSI's base64 XML `RSAKeyValue` form), then a PIN, SMS, email or Smart OTP second factor that issues the 8-hour access token | Fixture-tested only. No account has been used. |

**No venue has been run against a real account yet.** All four suites replay sanitized fixtures
through `httpx.MockTransport`. The two opt-in network tests call public market-data endpoints only
(OKX demo, Binance spot testnet) and need no credentials. SSI and DNSE are fixture-proven only: SSI
has no test host, and DNSE's UAT host has not been exercised.

## Install

The core (`vector-trading`) is private and not on PyPI. Install it from a checkout first.

```bash
export VT_CORE_PATH=/path/to/vector-trading
make install-core          # pip install -e "$VT_CORE_PATH"
pip install -e .           # this package; use .[dev] for the test and lint tools
```

`make check` needs the core installed and runs `ruff`, `mypy` and the network-free pytest suite.
`pytest -q -m network` is opt-in and reads public test hosts only.

Once installed, the core CLI lists the discovered venues:

```bash
pbt connectors list
```

## Safety

Not financial advice. A live submit or cancel is irreversible: an exchange order that has reached the
matching engine cannot be recalled by this package. The dry-run gate, `live_enabled` and
`max_order_value` live in the connector service, not in a venue package.

## Documentation

- [`docs/ADD_A_CONNECTOR.md`](docs/ADD_A_CONNECTOR.md) — the venue checklist, including the C13 host
  and sandbox-marker rules.
- [`docs/SECURITY.md`](docs/SECURITY.md) — what a connector may store, log and send, and the
  per-venue permission requirements.
- [`docs/venue-template/`](docs/venue-template/) — the directory to copy for a new venue.
- [`CHANGELOG.md`](CHANGELOG.md) — release notes.
- [`AGENTS.md`](AGENTS.md) — the repository rules (the core is not edited here).
