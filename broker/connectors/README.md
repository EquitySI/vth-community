# connector-contrib

`vector-trading-connectors` is the **live-half** package for `vector-trading`. One subpackage per
venue, built on the core `Connector` contract (Spec 33) and the sandbox/live split (Spec 34): core
ships each venue's sandbox half, its `wire.py` mapping, its fixtures and its mock; this repository
ships only the production half. A half declares the environment it serves, signs, maps and
translates; it never decides whether an order is allowed — rounding, constraint checks, caps,
halts, dry-run and idempotency live in core (decision C7).

The package has one entry point, `cn = "vector_trading_connectors:connectors"`. `connectors()`
imports every venue subpackage that exists and returns its `CONNECTOR` class. There is no per-venue
entry point and no registry file to edit. Every class declares `contract_revision = 2`, the
registry key of `(id, environment)` and the named environment fence.

## Venues

Only merged venues are listed. Each row is the LIVE half; the SANDBOX half is in core at
`vector_trading/connectors/venues/<id>/` for Binance, OKX, DNSE and Bybit. SSI has no test host and is a
whole LIVE-only connector here.

| Venue | Live environment | Sandbox | Authentication | Proven |
|---|---|---|---|---|
| **OKX Spot** (`okx`) | `https://openapi.okx.com`, no demo marker | Core: same host with `x-simulated-trading: 1` | API key + secret + passphrase (HMAC-SHA256, ISO-8601 millisecond timestamp) | Fixture-tested contract and venue suites over core's mock. No live account has been used. |
| **Binance Spot** (`binance`) | `https://api.binance.com` and its documented mirrors | Core: the spot testnet host | API key + secret (HMAC-SHA256) | Fixture-tested contract and venue suites over core's mock. No live account has been used. |
| **DNSE OpenAPI** (`dnse`) | `https://openapi.dnse.com.vn` | Core: the UAT host | API key + secret (HMAC-SHA256 `X-Signature`), then an email or Smart OTP that mints the 8-hour trading token required for order writes | Fixture-tested contract and venue suites over core's mock. No live account has been used. |
| **Bybit v5 Spot** (`bybit`) | `https://api.bybit.com` only, no marker; needs a mainnet API key (see Safety) | Core: demo trading on `https://api-demo.bybit.com` | API key + secret (HMAC-SHA256 `X-BAPI-SIGN`), UNIFIED account | Fixture-tested contract and venue suites over core's mock. No live account has been used and nothing was tried against Bybit. |
| **SSI FastConnect** (`ssi`) | `https://fc-tradeapi.ssi.com.vn`; SSI publishes no public test host for FastConnect Trading | None; a `SANDBOX` account is refused with `CONNECTOR_ENVIRONMENT_UNAVAILABLE` | ConsumerID + ConsumerSecret + RSA private key (SSI's base64 XML `RSAKeyValue` form), then a PIN, SMS, email or Smart OTP second factor that issues the 8-hour access token | Fixture-tested contract and venue suite; no account has been used. |

**No venue has been run against a real account yet.** All five suites replay core's sanitized
fixtures through `httpx.MockTransport`; no test is marked `network`, and `make check` never opens a
socket. A `SANDBOX` account in this package refuses with `CONNECTOR_ENVIRONMENT_UNAVAILABLE` and
`details.install` naming `vector-trading`, before any request.

## Install

The core (`vector-trading`) is private and not on PyPI. Install it from a checkout at the pinned
commit in `.github/workflows/check.yml` (the commit that carries the four sandbox halves and
`CONTRACT_REVISION = 2`).

```bash
export VT_CORE_PATH=/path/to/vector-trading
make install-core          # pip install -e "$VT_CORE_PATH"
make install               # pip install -e ".[dev]"
```

`make check` runs `ruff`, `mypy` and the network-free pytest suite. Once installed, the core CLI
shows both halves of each id:

```bash
vth connectors list
vth connectors show binance     # core SANDBOX line + external LIVE line
vth connectors show bybit       # the same pair for Bybit
```

## Safety

The `bybit` field help and auth step come from core's sandbox half, which the LIVE half must
match: they ask for a *demo trading* key and say a mainnet key does not work. That text is written
for the SANDBOX half. A LIVE `bybit` account needs a **mainnet** key, created on Bybit's mainnet
API management page (<https://www.bybit.com/app/user/api-management>, per the Bybit v5
Integration Guidance), with Read and Orders permissions. Bybit's Demo Trading page says demo
trading is "an isolated module" with its own user id, and a key created there is for
`api-demo.bybit.com`; a testnet key is created on `testnet.bybit.com` for
`api-testnet.bybit.com`. The LIVE half refuses both hosts.

Not financial advice. A live submit or cancel is irreversible: an exchange order that has reached the
matching engine cannot be recalled by this package. The dry-run gate, `live_enabled` and
`max_order_value` live in the connector service, not in a venue package.

## Documentation

- [`docs/ADD_A_CONNECTOR.md`](docs/ADD_A_CONNECTOR.md) — the live-half checklist and the C13/C14
  host and marker rules.
- [`docs/SECURITY.md`](docs/SECURITY.md) — what a connector may store, log and send, and the
  per-venue permission requirements.
- [`docs/venue-template/`](docs/venue-template/) — a pointer to core's one template, used in the
  `live` mode. This repository keeps no copy.
- [`CHANGELOG.md`](CHANGELOG.md) — release notes.
- [`AGENTS.md`](AGENTS.md) — the repository rules (the core is not edited here).
