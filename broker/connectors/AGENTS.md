# AGENTS.md: developer guide

This repository holds venue connectors for `vector-trading`. One package, one subpackage per venue.

## Read first

- Core `specs/33_LIVE_CONNECTORS.md` (the contract), `specs/19_CODING_RULES.md` §3 and §9,
  `specs/20_TESTING_AND_QUALITY.md`.
- Core `vector_trading/connectors/{models,base,errors,registry,contract}.py`. Pinned core commit:
  `1a27ea9` (the CI pin; Spec 33 C13).

## Rules

- **Never edit the core here.** A missing capability is an issue on `EquitySI/vector-trading`, not a patch.
  Do not copy core models; import them.
- **No pandas, no numpy, no `requests`.** HTTP is `httpx` only (`httpx.AsyncClient`).
- **`Decimal` for every price, quantity and amount.** Parse venue numbers from strings; never `float`.
  Timestamps are UTC and serialize ending in `Z`.
- **A venue maps, signs and translates.** It does not decide whether an order is allowed: rounding,
  constraint checks, caps, halts and idempotency live in core (epic decision C7).
- `print` is forbidden; use `logging`, and never log a field value.
- The package imports nothing from another venue, and `vector_trading_connectors/__init__.py` imports
  no venue at import time.

## Venue layout

```
vector_trading_connectors/<venue>/
  __init__.py     CONNECTOR = <the Connector class>
  client.py       the Connector subclass, signed httpx calls
  models.py       venue-specific parsing into core models
  errors.py       venue error code -> core ConnectorError mapping (the error table is closed)
  NOTES.md        base URLs, pinned source, signing, auth steps, rate limits, permissions, field map
  fixtures/       sanitized recorded request/response pairs
  testing.py      ContractCase(ConnectorContract): credentials, answers, fixture transport
  test_<venue>.py venue tests (fixtures through httpx.MockTransport)
```

Start from `docs/venue-template/`. The single entry point is `cn` in `pyproject.toml`; `connectors()` picks
up any subpackage that exists. **Do not add a per-venue entry point or edit `pyproject.toml` for a venue.**

## Fixtures

- Recorded request/response pairs, sanitized: no key, secret, token, signature, account number, email,
  or IP. Replace with obvious placeholders.
- Tests use `httpx.MockTransport`; they never call a live host. A test that calls a sandbox by hand
  carries `@pytest.mark.network` and is excluded from `make check`.

## The contract requirement

Every venue passes `vector_trading.connectors.contract.ConnectorContract`. `tests/test_contract.py`
discovers each class through the entry point and runs `<venue>.testing.ContractCase`. A venue without
that class, or one that fails it, fails the suite. A venue that cannot pass does not ship.

A venue's own tests live beside it as `test_<venue>.py`; `make check` collects them along with `tests/`,
and `tests/test_contract.py` only proves the contract case.

## Security

- Secrets are inputs, never outputs: read them from `ConnectorConfig.fields`; never print, log, return
  or put them in an exception message.
- Every venue has a redaction test using the contract's marker string.
- No credential, token, account number or real PEM in code, fixtures, issues, PRs or logs.
- A `SANDBOX` config must never reach a production host.

## Verify

```
export VT_CORE_PATH=<path to a vector-trading checkout>
make install-core && make install
make check
```
