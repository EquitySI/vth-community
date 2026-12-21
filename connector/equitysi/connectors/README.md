---
kind: connector
title: "Venue connectors"
summary: "Live-trading connectors for Binance Spot, OKX Spot, Bybit, DNSE OpenAPI and SSI FastConnect: real money, LIVE accounts only."
tags: [broker, live-trading, crypto, vietnam]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "Venue connectors cover: the five live connectors and the hosts they reach"}
screenshots:
  - {file: assets/shot-1.webp, alt: "Plugins page: the Connectors package installed from git with its five live connectors"}
  - {file: assets/shot-2.webp, alt: "Add account with the live Binance connector chosen: real money, API key and secret"}
changelog:
  "Unreleased": |-
    ### Changed: live connectors serve only LIVE accounts (NEXT-13)

    - `binance`, `okx`, `bybit`, `dnse` and `ssi` are connectors of their own that serve only `LIVE`
      (core D-115). Test money is core's `binance-sandbox`, `okx-sandbox`, `bybit-sandbox` and
      `dnse-sandbox`, each a separate connector with its own accounts.
    - `binance`, `okx`, `bybit` and `dnse` write their own descriptor instead of taking it from core's
      sandbox class, so no live name or description says "sandbox". The names stay `Binance Spot`,
      `OKX Spot`, `Bybit` and `DNSE OpenAPI`; field help, auth step text and capability notes now speak
      of the live account only. Credential field names and kinds, auth steps, order types, times in
      force and every other capability are unchanged, as are signing, order mapping, the fills cursor
      and the host tables.
    - The CI core pin is `e2b119a` (NEXT-12), and CI checks the split: core's sandbox connectors are
      `{venue}-sandbox` and `KNOWN_LIVE` names this distribution. A core older than the pin is not
      supported. An account made before the split with `SANDBOX` is served by core's sandbox connector.

    ### Added

    - `bybit`: the Bybit v5 spot LIVE half, `BybitLive(BybitBase)`, on `https://api.bybit.com` only.
      It imports the base, the wire mapping, the mock and the fixtures from core, declares
      `environments=(LIVE,)`, `supports_quote = True` and `contract_revision = 2`, and takes its
      descriptor from core's `BybitSandbox`. The CI core pin is `82e3c31` (CNX-07): it carries the
      Bybit sandbox half, and its key text names a Demo Trading key for SANDBOX and a mainnet key for
      LIVE, so the LIVE half no longer shows demo-only advice. CI checks `bybit` with the other
      venues.

    ### Changed

    - The core repository is `EquitySI/vth` (CI installs it from there at the same pin) and the core
      command is `vth`.
    - The package ships **live halves only**. `binance`, `okx` and `dnse` are now
      `{V}Live({V}Base)`: each imports the base and the wire mapping from core
      (`vector_trading.connectors.venues.{venue}`), declares `environments=(LIVE,)`,
      `base_urls[LIVE]` and `contract_revision = 2`, and inherits the complete `hosts` and
      `sandbox_headers` table (C14). Descriptors stay byte-identical to the core halves.
    - The live halves declare the touch they inherit: `binance`, `okx` and `dnse` publish
      `supports_quote = True` and keep core's `quote()` and fixture, so a LIVE `best-bid-ask` is no
      longer refused `EXEC_NO_QUOTE` while the same venue's sandbox half serves a touch. `ssi` stays
      `False`: FastConnect Trading publishes no touch, and the flag is asserted so a copy-paste cannot
      invent one.
    - The CI core pin is `7ef27eb`, the merge of core #217: it carries `Connector.quote()`,
      `Capabilities.supports_quote = true` on the three core halves and the touch fixtures the live
      halves replay, on top of the halves, registry key and revision 2 that `fc5598c` brought. It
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
  "0.1.0": |-
    - 2026-11-25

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
---

Venue connectors is the package vector-trading-connectors: the live connectors of vth, one per
venue, on the core's connector contract (revision 2). Each one signs, maps and translates
requests for an account you add; it never decides whether an order is allowed. Rounding,
constraint checks, caps, halts, dry runs and idempotency stay in the vth core.

Connectors and the hosts each one reaches:
- Binance Spot (binance): api.binance.com and its documented mirrors api-gcp, api1 to api4.
- OKX Spot (okx): openapi.okx.com.
- Bybit (bybit): api.bybit.com, with a mainnet API key.
- DNSE OpenAPI (dnse): openapi.dnse.com.vn.
- SSI FastConnect (ssi): fc-tradeapi.ssi.com.vn.

What it sends there: signed order, cancel, balance, fill and quote requests (symbols, sizes,
prices and your account queries). What it needs: the credentials of your own account at the
venue (API key and secret, a passphrase for OKX, a consumer id, secret and private key for
SSI), which the core keeps in its secret store; none is in this package.

These connectors serve LIVE accounts only: real money. Test money is the core's own sandbox
connectors (binance-sandbox, okx-sandbox, bybit-sandbox, dnse-sandbox); SSI has no test host.
A SANDBOX account on a connector of this package is refused before any request.

How it was proven: every connector passes the core's contract suite and its venue suite over
sanitized recorded fixtures, offline. No venue has been run against a real account yet. A live
submit or cancel is irreversible. Not financial advice.
