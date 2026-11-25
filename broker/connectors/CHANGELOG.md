# Changelog

All notable changes to `vector-trading-connectors`. The format follows Keep a Changelog, and the
package version follows Semantic Versioning.

## Unreleased

### Changed

- The package ships **live halves only**. `binance`, `okx` and `dnse` are now
  `<V>Live(<V>Base)`: each imports the base and the wire mapping from core
  (`vector_trading.connectors.venues.<venue>`), declares `environments=(LIVE,)`,
  `base_urls[LIVE]` and `contract_revision = 2`, and inherits the complete `hosts` and
  `sandbox_headers` table (C14). Descriptors stay byte-identical to the core halves.
- The CI core pin is `fc5598c`, the commit that carries the three sandbox halves, the
  `(id, environment)` registry, `CONTRACT_REVISION = 2` and the same-venue behaviour-27 scanner. It
  supersedes the pin note in 0.1.0.
- `ssi` declares `contract_revision = 2` and stays a whole LIVE-only connector. Its unattributable
  cancel now lists `details.candidates` (Spec 33 D9), and its base-URL contract probe uses the
  mock instead of a real host.
- `docs/venue-template/` is a pointer to core's one template used in the `live` mode;
  `docs/ADD_A_CONNECTOR.md` documents this repository's live-half layout.

### Removed

- The Binance, OKX and DNSE sandbox halves, their local `models.py`, `errors.py`, `fixtures/`,
  `NOTES.md`, sandbox-only tests and the two `@pytest.mark.network` tests. Those live in core now;
  this repository keeps no copy and no comment block.

### Fixed

- `make check` is network-free at the new pin: every contract probe that builds a variant connector
  supplies a mock transport.
- With core's same-venue behaviour-27 scan, behaviours 1, 22 and 27 run unmodified in all four
  `ContractCase`s (28 too for the three REST halves; SSI keeps a test-only SANDBOX base URL in 28(c)
  because its constructor requires one). The temporary `registry.discover()` scoping is gone.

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
