# Changelog

All notable changes to `vector-trading-connectors`. The format follows Keep a Changelog, and the
package version follows Semantic Versioning.

## 0.3.0

The minor version goes up, not the patch version: the sign-in of SSI has two new fields, and an account from
before must fill them in.

### Added

- SSI: the first sign-in step asks for the account number (`account_no`, required) and the symbols (`symbols`,
  such as `SSI:hose,PVS:hnx`). They are fields and no secrets, and vth stores them with the account.
- SSI: a wrong account number or symbol list is refused on its field, when the account is added and at that step,
  and nothing is sent.

### Changed

- **An SSI account that was added before asks for the two fields once.** Until then each read says that they are
  missing and sends nothing. Every stored value is kept: the keys, the caps and whether the account may order.
  Sign in again, type the two values and complete the second factor.
- A value is read from the field first, then from `ConnectorConfig.options`. A program that sets `options` sees no
  change.

### Fixed

- An SSI account that was added in vth can read its balance, positions, orders and symbols, and an order of an
  account that you enabled can be sent. The connector read both values from `options` only, which vth does not set,
  so every such call was refused.
- Every request of the five connectors is the same as in 0.2.5.

## 0.2.5

### Changed

- An unknown price keeps no order from being settled on DNSE's sandbox, when the fill comes from the order detail.
  The price stays unknown. This is in the DNSE code that this package shares with the sandbox plugins. On live an
  order without a price is asked for at every read, as before.
- The refusal of the sandbox's list of instruments says that a LIMIT order works for any stock with tick 100 VND and
  lot 100, and no longer names the profiles.
- Every request of the five connectors is the same as in 0.2.4.

## 0.2.4

### Fixed

- A stock order on DNSE's sandbox works again with a vth that ships no market profile. The DNSE code that this
  package shares with the sandbox plugins read tick and lot from three profiles of vth. It now holds the same
  values itself: 100 VND and 100 shares. Only the sandbox uses them.
- Every request of the five connectors is the same as in 0.2.3.

## 0.2.3

### Fixed

- A DNSE order is still the one that was sent when its number, symbol, side, quantity and price fit. Its send
  time, which a newer vth gives (`remember_send_times`), is now compared with DNSE's `createdDate` too. More
  than 5 minutes between them is only logged: on live the time decides neither the name nor a cancel.
- When DNSE cannot be reached, a sign-in, a read and an order plan say that this request ordered
  nothing and to try again. Only an order or a cancel that was sent says that its outcome is unknown,
  in the words of 0.2.2. The error code stays `VENUE_UNAVAILABLE`.
- When DNSE sends no `availableCash`, `totalCash` or `totalDebt`, or one that is not a number, reading
  the account is `VENUE_UNAVAILABLE` and names the field. A missing one showed zero before. A zero that
  DNSE sends stays zero.
- The fills of DNSE are read only when the order book and the order's executions describe the same order:
  number, symbol, side, quantity and price. Else the read is `VENUE_UNAVAILABLE`, nothing is stored and the
  cursor stays. A creation time that differs is logged.
- A DNSE order without a known answer is looked for among those created from its send to 5 minutes after it, on
  DNSE's clock.
- DNSE says before anything is sent whether it would refuse an order or a cancel (`check_order` and
  `check_cancel`), with `GET` requests only. A vth that asks does not store a refused one as sent, and its
  dry run says the refusal. An order and a cancel leave only after their own check, at most 60 seconds old.
- A read of DNSE's fills asks only for the orders that can have a new one. The fills of an order that is
  final, add up and did not change for 2 minutes stay in memory while its line of the order list stays the
  same. The fills that are returned are the same.
- DNSE's order list is read to its end, or the read is `VENUE_UNAVAILABLE`, also when DNSE names no number of
  pages.
- A page of DNSE's fills is complete up to its cursor. While the fills of a finished order do not add up, the
  page ends before that order, for less than 2 minutes after its last change. Then the read goes on. The page
  names the order in the new key `incomplete`, which is there only when an order is named. The executions of an
  open order are returned up to the filled quantity of the order list, and the rest with a later read.
- The shared copy holds answers in the form that DNSE's sandbox sent on 28 December 2026, for the tests. No live
  answer was seen.
- Every request of the five connectors is the same as in 0.2.2.

## 0.2.2

### Fixed

- DNSE cancels an order, and gives a fill your order id, only when the order at DNSE has the symbol,
  side, quantity and price that were sent, in every process of vth. Else the cancel is `ORDER_UNKNOWN`
  and nothing is cancelled.
- Every request of the five connectors is the same as in 0.2.1.

## 0.2.1

### Fixed

- DNSE refuses an order with `reduce_only` as `ORDER_CONSTRAINT`, before any request, as Binance, OKX
  and Bybit do: DNSE has no such order.
- Every other request of the five connectors is the same as in 0.2.0.

## 0.2.0

### Changed

- The package holds its own wire code. Nothing you see changes. It needs a vth with FINAL-5501
  (EquitySI/vth#1189); the next vth needs this version.
- Every request of the five connectors is the same as in 0.1.2.

## 0.1.2

### Changed

- SSI uses the HTTP client that the core passes and makes none, as the other four connectors do.
  With no client, or a closed one, `connect()` raises the core's error `no_client` and sends
  nothing. SSI needs a vth of 2026-12-26 or later (EquitySI/vth#1262); an older one gets an error
  that says to update vth. The other four connectors work with it as before.
- The test suites of Binance, Bybit, OKX and SSI define `make_connector` and override no behaviour
  of the core's contract.
- Every request of the five connectors is the same as in 0.1.1.

## 0.1.1

### Changed

- The code moved to `src/`; it works as before.

## Unreleased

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
