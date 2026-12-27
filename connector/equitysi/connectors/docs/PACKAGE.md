# connector-contrib

`vector-trading-connectors` holds the **live connectors** of `vector-trading`: real money, one
subpackage per venue, built on the core `Connector` contract (Spec 33) and the sandbox/live split
(Spec 34, section 12). The package ships only the connector that serves `LIVE`, under
the venue id, and its own wire code: `src/vector_trading_connectors/_<venue>/` is a copy of
`shared/<venue>/` at the root of the repository (change it there, then run `make vendor`). The
test-money connectors (`<venue>-sandbox`) are not in it. A connector signs, maps and translates; it never decides whether
an order is allowed: rounding, constraint checks, caps, halts, dry-run and idempotency live in
core (decision C7).

The package has one entry point, `cn = "vector_trading_connectors:connectors"`. `connectors()`
imports every venue subpackage that exists and returns its `CONNECTOR` class. There is no per-venue
entry point and no registry file to edit. Every class declares `contract_revision = 2` and is
registered as `(id, LIVE)`.

## Venues

Only merged venues are listed. Each row is a connector of this package; core's test-money
connector beside it is `binance-sandbox`, `okx-sandbox`, `dnse-sandbox` or `bybit-sandbox`. SSI has
no test host and no sandbox connector.

| Connector | Live environment | Test money (core) | Authentication | Proven |
|---|---|---|---|---|
| **OKX Spot** (`okx`) | `https://openapi.okx.com`, no demo marker | `okx-sandbox`: same host with `x-simulated-trading: 1` | API key + secret + passphrase (HMAC-SHA256, ISO-8601 millisecond timestamp) | Fixture-tested contract and venue suites over the shared mock. No live account has been used. |
| **Binance Spot** (`binance`) | `https://api.binance.com` and its documented mirrors | `binance-sandbox`: the spot testnet host | API key + secret (HMAC-SHA256) | Fixture-tested contract and venue suites over the shared mock. No live account has been used. |
| **DNSE OpenAPI** (`dnse`) | `https://openapi.dnse.com.vn` | `dnse-sandbox`: the UAT host | API key + secret (HMAC-SHA256 `X-Signature`), then an email or Smart OTP that mints the 8-hour trading token required for order writes | Fixture-tested contract and venue suites over the shared mock. No live account has been used. |
| **Bybit** (`bybit`) | `https://api.bybit.com` only, no marker; needs a mainnet API key (see Safety) | `bybit-sandbox`: demo trading on `https://api-demo.bybit.com` | API key + secret (HMAC-SHA256 `X-BAPI-SIGN`), UNIFIED account | Fixture-tested contract and venue suites over the shared mock. No live account has been used and nothing was tried against Bybit. |
| **SSI FastConnect** (`ssi`) | `https://fc-tradeapi.ssi.com.vn`; SSI publishes no public test host for FastConnect Trading | None | ConsumerID + ConsumerSecret + RSA private key (SSI's base64 XML `RSAKeyValue` form), then a PIN, SMS, email or Smart OTP second factor that issues the 8-hour access token | Fixture-tested contract and venue suite; no account has been used. |

**No venue has been run against a real account yet.** All five suites replay sanitized fixtures
through `httpx.MockTransport`; no test is marked `network`, and `make check` never opens a socket.
A `SANDBOX` account on any connector of this package is refused with
`CONNECTOR_ENVIRONMENT_UNAVAILABLE` before any request. An account made before the split (a venue
id such as `binance` with `SANDBOX`) is served by core's sandbox connector, never by this package.

## Install

The core (`vector-trading`) is private and not on PyPI. Install it from a checkout at the pinned
commit in `.github/workflows/check.yml` (`e2b119a`: sandbox and live connectors are separate).

```bash
export VT_CORE_PATH=/path/to/vector-trading
make install-core          # pip install -e "$VT_CORE_PATH"
make install               # pip install -e ".[dev]"
```

`make check` runs `ruff`, `mypy` and the network-free pytest suite. Once installed, the core CLI
lists each live connector beside the sandbox one:

```bash
vth connectors list                  # binance (live) and binance-sandbox (sandbox), and so on
vth connectors show binance          # real money, from this package
vth connectors show binance-sandbox  # test money, from core
```

## Safety

Which Bybit key to use: a `bybit` account (this package, `api.bybit.com`) takes a mainnet
key, created at <https://www.bybit.com/app/user/api-management> (Bybit v5 Integration Guidance).
A `bybit-sandbox` account (core, `api-demo.bybit.com`) takes a key created in Demo Trading; Bybit's Demo
Trading page calls demo trading an isolated module whose keys connect to `api-demo.bybit.com`.
Testnet keys are created on `testnet.bybit.com` for `api-testnet.bybit.com`, a host neither
connector uses.

Not financial advice. A live submit or cancel is irreversible: an exchange order that has reached the
matching engine cannot be recalled by this package. The dry-run gate, `live_enabled` and
`max_order_value` live in the connector service, not in a venue package.

## Documentation

- [`docs/ADD_A_CONNECTOR.md`](ADD_A_CONNECTOR.md) — the live connector checklist and the C13/C14
  host and marker rules.
- [`docs/SECURITY.md`](SECURITY.md) — what a connector may store, log and send, and the
  per-venue permission requirements.
- [`docs/venue-template/`](venue-template/) — a pointer to core's one template, used in the
  `live` mode. This repository keeps no copy.
- [`CHANGELOG.md`](../CHANGELOG.md) — release notes.
- [`AGENTS.md`](../AGENTS.md) — the repository rules (the core is not edited here).
