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
  "0.3.0": |-
    An SSI account that you add in vth can read its balance, positions and symbols. The sign-in now asks
    for the number of your SSI account and for the symbols you use, such as `SSI:hose,PVS:hnx`.

    - An SSI account from before asks for these two once. Until you type them its reads say what is missing.
      Every stored value is kept: the keys, the limits and whether the account may order. Sign in again, type
      the two values and complete the second factor. After that an account that you enabled before can send
      orders, which was not possible until now.
    - A wrong account number or symbol list is refused at once, and nothing is sent.

    Nothing changes for Binance, OKX, Bybit and DNSE. Every request is the same as in 0.2.5.
  "0.2.5": |-
    A finished order of DNSE's sandbox is read once, also when DNSE gives no price of its fill: a change of the
    DNSE code that this package shares with the sandbox plugins. Nothing changes for the five live connectors.
    Every request is the same as in 0.2.4.
  "0.2.4": |-
    A stock order on DNSE's sandbox works again with a vth that ships no market profile: the DNSE code that
    this package shares with the sandbox plugins reads none. Nothing changes for the five live connectors.
    Every request is the same as in 0.2.3.
  "0.2.3": |-
    Only the DNSE connector changes:

    - An order at DNSE is the one you sent when its number, symbol, side, size and price fit, as before. The
      time you sent it is now compared with the time DNSE created it, and more than 5 minutes between them is
      only logged.
    - vth can now ask before it sends whether an order or a cancel would be refused. A vth that asks does
      not store a refused one as sent, and its order plan says the refusal.
    - When DNSE cannot be reached, a sign-in, a read and an order plan say that they ordered nothing and
      that you can try again. Only an order or a cancel that was sent says that its outcome is unknown.
    - An order that got no answer is looked for among the orders that DNSE created up to 5 minutes after
      it was sent.
    - When DNSE does not send the cash or the debt of an account, reading the account is an error that
      names the field. It showed zero before.
    - The fills are read only when DNSE's two answers about an order describe the same one: the same number,
      symbol, side, size and price. Else reading them is an error that says to read again, and nothing is
      stored.
    - Fills that have a price are read once when their order finished more than 2 minutes ago, and not again
      at every read.
    - A list of more than 100 orders is read to its end.
    - A page of fills is complete up to its cursor. While the fills of a finished order are not all there,
      the page ends before that order for up to 2 minutes, then it goes on. It names the order under the
      new key `incomplete`.

    Every request of the five connectors is the same as in 0.2.2.
  "0.2.2": |-
    DNSE cancels an order, and shows a fill under your order id, only when the order at DNSE is the one
    you sent: the same symbol, side, size and price. Every request is the same as in 0.2.1.
  "0.2.1": |-
    DNSE refuses an order that is marked reduce-only, before anything is sent, as Binance, OKX and
    Bybit do: DNSE has no such order.
  "0.2.0": |-
    The package holds its own wire code. Nothing you see changes. It needs a vth with FINAL-5501
    (EquitySI/vth#1189); the next vth needs this version.
  "0.1.2": |-
    SSI uses the HTTP client that vth passes and makes none, as the other four connectors do. It
    needs a vth of 2026-12-26 or later: update vth first if you use SSI. The test suites of
    Binance, Bybit, OKX and SSI changed too. Every request is the same as in 0.1.1.
  "0.1.1": |-
    The code moved to `src/`; it works as before.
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
SSI), which the core keeps in its secret store; none is in this package. SSI also needs the
number of your account and the symbols you use, such as SSI:hose,PVS:hnx.

These connectors serve LIVE accounts only: real money. Test money is the core's own sandbox
connectors (binance-sandbox, okx-sandbox, bybit-sandbox, dnse-sandbox); SSI has no test host.
A SANDBOX account on a connector of this package is refused before any request.

How it was proven: every connector passes the core's contract suite and its venue suite over
sanitized recorded fixtures, offline. No venue has been run against a real account yet. A live
submit or cancel is irreversible. Not financial advice.
