# Changelog

All notable changes to `vector-trading-connectors`. The format follows Keep a Changelog, and the
package version follows Semantic Versioning.

## Unreleased

## 0.1.0 - 2026-11-25

The first release. Four venue connectors, the release documentation and the C13 venue template.

### Added

- **OKX Spot** (`okx`): market and limit orders on spot, balances, positions, open orders and
  fills. Sandbox is OKX demo trading on the production host, selected by
  `x-simulated-trading: 1`.
- **Binance Spot** (`binance`): market and limit orders, balances, open orders and fills. Sandbox
  is the Binance spot testnet, a distinct host.
- **DNSE OpenAPI** (`dnse`): cash-equity limit orders on HOSE, HNX and UPCoM, balances, positions
  and executions. A key and secret sign every request; an email or Smart OTP mints the 8-hour
  trading token that order entry needs.
- **SSI FastConnect** (`ssi`): cash-equity limit orders, cancels, open orders, fills, balances and
  positions. ConsumerID and secret plus an RSA-signed request; a second factor issues the 8-hour
  access token.
- Release documentation: `README.md`, `docs/ADD_A_CONNECTOR.md`, `docs/SECURITY.md`, and a
  `docs/venue-template/` that declares `hosts`, `sandbox_headers` and `base_urls` and builds every
  request through `request_headers(extra)` (Spec 33 C13).

### Changed

- The CI core pin and the documentation target the connector contract through Spec 33 C13. The
  pinned core is `1a27ea9`; a newer core may be used locally if it still carries that contract.

### Known limits

- **Fixture-proven only.** No venue has been run against a real account. All four suites replay
  sanitized fixtures through `httpx.MockTransport`; the opt-in `@pytest.mark.network` tests read
  public market data and use no credentials. SSI and DNSE are fixture-proven only: SSI publishes no
  test host, and DNSE's UAT host has not been exercised.
- **GitHub Actions is unavailable repo-wide** (billing). The workflow in
  `.github/workflows/check.yml` is kept correct but has not run; `make check` locally is the
  evidence for this release.
- **The CI pin tracks a core SHA.** It must be bumped in the same change as a breaking connector
  contract. It stays at `1a27ea9` here: later cores add the `ContractTransport.fill_one` attribution
  probe (D9), which the venue mocks do not implement yet; bumping it needs a change to the mocks,
  not a documentation change.
- SSI instruments come from the connector's configured `symbols` option: the FastConnect Trading
  API publishes no symbol-list endpoint.
