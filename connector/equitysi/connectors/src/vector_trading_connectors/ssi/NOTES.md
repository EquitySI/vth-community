# SSI FastConnect (`ssi`)

No secrets and no account numbers in this file. Every value below is a placeholder or a rule.

## Base URLs and hosts

`hosts = {LIVE: ("fc-tradeapi.ssi.com.vn",)}` (C13) and `base_urls = {LIVE: "https://fc-tradeapi.ssi.com.vn"}`.
There is no sandbox tuple and no `sandbox_headers`: SSI publishes no test host, so a `SANDBOX`
config is refused with `CONNECTOR_CONFIG` on `environment` before any request. A `base_url` outside
the declared host is refused on `base_url`. Every request is built through
`Connector.request_headers(extra)` so the C13 marker rule cannot be bypassed by an endpoint; with
no markers declared it only adds the connector's own headers.

| Purpose | URL | Used here |
|---|---|---|
| FastConnect Trading REST | `https://fc-tradeapi.ssi.com.vn` | yes, `LIVE` only |
| FastConnect Trading streaming | `wss://fc-tradehub.ssi.com.vn` | no (this card polls; no stream) |

SSI publishes **no public test host** for FastConnect Trading. The connector therefore declares
`capabilities.environments = ("LIVE",)` and a `SANDBOX` config is refused at construction. The
contract suite is fixture-proven (the mock applies the documented signing, token and business
rules); its two sandbox-host checks are replaced by LIVE equivalents in `testing.py`, and the SSI
`SANDBOX` refusal is one of them.

## Pinned source (read 2026-11-24)

All pages are GitBook; the `.md` variant of each URL was read. The index is
<https://guide.ssi.com.vn/ssi-products/llms.txt>.

| Document | URL | Notes |
|---|---|---|
| Connection guide | <https://guide.ssi.com.vn/ssi-products/fastconnect-trading/connection-guide> | endpoints, 8 h token, `isSave`, signing scope |
| API Specs | <https://guide.ssi.com.vn/ssi-products/fastconnect-trading/api-specs> | the current published API list and request/response fields |
| General Information | <https://guide.ssi.com.vn/ssi-products/general-information> | keys, RSA + SHA256, rate limits, 1-year service term |
| OrderType | <https://guide.ssi.com.vn/ssi-products/fastconnect-trading/data-mapping/ordertype> | order codes |
| OrderStatus | <https://guide.ssi.com.vn/ssi-products/fastconnect-trading/data-mapping/orderstatus> | status words mapped in `models.STATUS_MAP` |
| ErrorCode | <https://guide.ssi.com.vn/ssi-products/fastconnect-trading/data-mapping/errorcode> | `ORDxxx`/`ERRxxx`/`ORE078` table |
| Device ID | <https://guide.ssi.com.vn/ssi-products/supplement-info/device-id> | what `deviceID` may be |
| Vendor sample client | `python-fctrading` 2.5.3 (2024-06-18), `dist/ssi-fctrading-2.5.3.tar.gz` | two-token flow, key parsing, exact signing bytes |
| Its bundled spec | `SSI_FastConnectTrading_Specs_v2.4.pdf` (in the 2.5.3 zip) | current vendor PDF; **the 3-year-old v2.2 PDF was not used** |

Spec-vs-card deltas are listed at the end; the published specification wins.

## Credentials and the private key

* `ConsumerID` and `ConsumerSecret` are the iBoard API connection key.
* `PrivateKey` is **not PEM**: SSI issues a base64-encoded XML `RSAKeyValue` document whose
  `Modulus`, `Exponent`, `D`, `P` and `Q` are base64 big-endian integers. The SSI guide names only
  `PrivateKey` and RSA; the evidence for the wire format is the vendor sample client 2.5.3
  (2024-06-18), whose `core_crypto.getRSAKey` base64-decodes the value and parses exactly those
  XML elements with `ElementTree` before `pkcs1_15`. `signing.PrivateKey.from_ssi` accepts the
  base64 form (newlines allowed) and the raw XML form, rejects a PEM, requires at least 2048 bits,
  and checks `P * Q == N`.
* The card said "PEM"; the operated key format is XML. PEM is refused with a clear
  `CONNECTOR_CONFIG` on `private_key`.

## Signature (proved against the recorded request)

The exact rule, restated from the vendor client and the signed-body contract:

1. Build the JSON body; the bytes put on the wire are the bytes signed. `signing.encode_body`
   writes `Decimal` as an exact JSON number (never through `float`) with `json.dumps` default
   spacing, and `transport.send` signs the result before sending it.
2. `X-Signature` = lowercase hex of `RSASSA-PKCS1-v1_5` with SHA-256 over those UTF-8 bytes
   (the vendor client uses `Crypto.Signature.pkcs1_15` over `SHA256` and `.hex()`).
3. Send `Authorization: Bearer <trade token>`, `Content-Type: application/json`,
   `X-Signature`, and the body unchanged.

Signed endpoints in scope: `POST /api/v2/Trading/NewOrder` and
`POST /api/v2/Trading/CancelOrder`. Queries are not signed; they carry only the read token.
Cash, stock-transfer and right-subscription calls are signed the same way but are out of scope.

Proof in `test_ssi.py::test_signature_is_pkcs1_v1_5_sha256_over_the_exact_body`: the test mock
verifies every signed request with OpenSSL (`cryptography` PKCS1v15/SHA256) against a generated
public key; the test then re-encodes the parsed body and asserts it equals the signed bytes, and
that one flipped byte fails verification. No real key or signature is stored anywhere.

## Authentication steps

| Step | Fields | Behaviour |
|---|---|---|
| `credentials` | `consumer_id` (text), `consumer_secret` (secret), `private_key` (secret, multiline), `account_no` (text), `symbols` (text, optional) | refuses a wrong account number or symbol list on its field with nothing sent, parses the key, then `POST AccessToken {consumerID, consumerSecret, twoFactorType: 1, isSave: false}` as a read-token probe. A rejected key pair is `CONNECTOR_AUTH_FAILED`. |
| `challenge` | `method` (select: `PIN`, `SMS OTP`, `Email OTP`, `Smart OTP`), `code` (OTP, optional) | PIN and Smart OTP need `code` now. For SMS/Email, a call with only `method` invokes `POST GetOTP` and leaves the same step pending (five-minute window, hint set); the next call carries `method + code`. `twoFactorType` is 0 for PIN and 1 for every OTP method. On success both tokens are stored and the plan completes. |
| `complete` | none | descriptor only: the 8-hour token was issued. |

Fake transcript (placeholders; no real value, no signature):

```
POST /api/v2/Trading/AccessToken
{"consumerID": "<consumer-id>", "consumerSecret": "<consumer-secret>",
 "twoFactorType": 1, "isSave": false}
-> {"message": "Success", "status": 200, "data": {"accessToken": "***"}}

POST /api/v2/Trading/GetOTP
{"consumerID": "<consumer-id>", "consumerSecret": "<consumer-secret>"}
-> {"message": "Success", "status": 200}

POST /api/v2/Trading/AccessToken
{"consumerID": "<consumer-id>", "consumerSecret": "<consumer-secret>",
 "twoFactorType": 1, "code": "<fake-otp>", "isSave": true}
-> {"message": "Success", "status": 200, "data": {"accessToken": "***"}}
```

### Two tokens, eight hours each

The vendor client obtains **two** tokens from the same endpoint: a **read** token with
`isSave=false` (queries, no authentication code) and a **trading** token with `isSave=true` and the
code (signed place/cancel calls). The connector keeps both, uses each where the vendor client does,
and reads each expiry from the JWT `exp` (falling back to `now + 8 h`). `doctor()` reports the
trading token's expiry.

`isSave=true` asks SSI to keep the authentication code. `refresh()` then calls `AccessToken` with
`isSave=true` and **no code**: SSI renews both tokens without a human. When SSI refuses (no saved
code), the connector resets the pending step to `challenge` and raises `AuthRequired` carrying that
step — an interactive PIN/OTP is never replayed silently (Spec 33 C8). The registered method is not
persisted by the core between processes; `options.two_factor_type` (0/1, default 1) supplies it for
a silent renewal. The code itself is never stored by this connector.

The card asked for `expires_at = now + 8 h` on the account session. The connector tracks the
venue-issued expiry and reports it in `doctor()`, but the account document's `session.expires_at`
is written by the core `AuthMachine` (it stores `None` on completion). That is a core gap in D4/C8,
not something a connector can write; it needs an issue on `EquitySI/vth`.

## Endpoints used

| Endpoint | Method | Token | Purpose |
|---|---|---|---|
| `/api/v2/Trading/AccessToken` | POST | none | read and trading tokens (`isSave` selects) |
| `/api/v2/Trading/GetOTP` | POST | none | request an SMS/Email OTP |
| `/api/v2/Trading/NewOrder` | POST + signature | trade | place a limit order |
| `/api/v2/Trading/CancelOrder` | POST + signature | trade | cancel a bound venue order |
| `/api/v2/Trading/orderBook` | GET, `?account=` | read | open orders and cumulative fills |
| `/api/v2/Trading/cashAcctBal` | GET, `?account=` | read | cash, buying power, total assets |
| `/api/v2/Trading/stockPosition` | GET, `?account=` | read | settled stock positions |

Documentation conflicts, resolved in favour of the working vendor client:

* The API list says `GET orderBook`, while its section is headed `POST OrderBook`; the client uses
  GET with `account` as a parameter. GET is used here.
* The `CancelOrder` table lists `market`, `price`, `quantity`, `orderType`; the vendor client sends
  `marketID` plus the order id and side only. This connector follows the vendor client and records
  the difference: `CancelOrder` sends `account, requestID, orderID, marketID, instrumentID, buySell,
  deviceId, userAgent`.
* The tables spell `deviceID`; the vendor client sends `deviceId`; the connector sends `deviceId`.

## Venue field to normalized field

| SSI field | Normalized |
|---|---|
| `buySell` `B`/`S` | `Side.BUY` / `Side.SELL` |
| `orderType` `LO` | `OrderType.LIMIT` (only LO is normalized; see below) |
| `orderStatus` (`WA`, `RS`, `SD`, `Qu`, `PF`, `FF`, `FFPC`, `WM`, `WC`, `CL`, `RJ`, `EX`, `SOR`, `SOS`, `IAV`, `SOI`) | `OrderStatus` per `models.STATUS_MAP`; any unknown word is `UNKNOWN` |
| `quantity`, `filledQty` | `OrderState.qty`, `filled_qty`; a new `filledQty` increment is a `Fill.qty` |
| `price`, `avgPrice` | `OrderState.limit_price`, `avg_fill_price`; a fill uses `avgPrice`, else `price` |
| `inputTime`, `modifiedTime` (epoch ms) | aware UTC `OrderState.updated_at`, `Fill.at` |
| `instrumentID` | `symbol` (upper case) |
| `orderID` | `OrderState.venue_order_id` |
| `requestID` | derived from `client_order_id` (below); not returned in the order book |
| `cashBal`, `totalAssets`/`totalAsset`, `purchasingPower` | `AccountSnapshot.cash`, `equity`, `buying_power` (VND) |
| `stockPositions[].onHand`, `avgPrice`, `marketPrice` | `Position.qty`, `avg_price`, `market_price`; `market_value = marketPrice * onHand` |
| `rejectReason` | `OrderState.reject_reason` |

`Fill.fee` is `0` in VND: the cash Trading API exposes no per-execution commission. `Fill.fill_id`
is `orderID-cumulativeFilledQty`, stable for the same order book row.

### `client_order_id` and SSI's `requestID`

The NewOrder table says `requestID` is "8 random digits"; the bundled v2.4 spec says its maximum
length is 8 and its sample uses seven (`1678195`). This connector always sends **eight**
zero-padded digits and does not return the value from `orderBook`. It derives the id
deterministically from `client_order_id`
(`sha256(client_order_id + "\0" + salt)[:4] mod 10^8`) and resolves a collision with the next
salt; a retry of the same intent therefore sends the same id, which the venue can recognise.

Reconciliation binds an acknowledged submit to an order-book row by
`(instrumentID, buySell, LO, price, quantity)` inside a two-minutes-before / ten-minutes-after
window around the submission, **and only when that is a unique pair**: one unbound client order and
one unbound venue row. Two orders identical in symbol, side, price and quantity are
indistinguishable at SSI; both are reported `UNKNOWN` (no venue id guessed), their fills are
reported with the venue order id instead of a client id, and `cancel(client_order_id)` raises
`ORDER_UNKNOWN` naming the candidate venue ids without sending anything. `modifiedTime` is never
used to break the tie: it moves when a fill lands, which is exactly how a guess would invert.
`open_orders` lists an unattributable venue row by its **venue order id**; that id is a proven
cancel target, which is also the path after a process restart (the connector has no persisted
client-id binding and SSI returns none). The ack carries this warning.

This conservative rule is why `testing.ContractCase` overrides `sample_order` with distinct
prices: the core suite generates orders that differ only by `client_order_id`, so a correct
connector must report them `UNKNOWN`. A core-side `sample_order` change and an ambiguity case
belong to `vector-trading`; the venue tests cover the identical pair in both directions.

## Order types and time in force

SSI's cash codes are `LO`, `ATO`, `ATC`, `MP`, `MTL`, `MOK`, `MAK`, `PLO`, `GTD`. Only `LO` is a
plain limit order and it has no time-in-force field; `ATO`/`ATC`/`MP`/`MTL`/`MOK`/`MAK`/`PLO` are
session-bound and `GTD` carries a date, none of which normalize into `OrderType` + `TimeInForce`.
The connector therefore declares `order_types=(LIMIT,)`, `tifs=(DAY,)`, and refuses `MARKET`,
non-`DAY` and `reduce_only` locally with `CONNECTOR_CONFIG` naming the field. `price` must be > 0
for `LO`.

## Constraints (static)

The Trading API exposes no symbol list and no per-symbol rule endpoint, so
`instrument_source="static"` and the symbols come from the field `symbols` (`SYMBOL:exchange`). The
rules come from the core profiles and the exchange rules:

| Exchange | Tick (VND) | Board lot | Max per order | Daily band | `min_notional` |
|---|---|---|---|---|---|
| HOSE | 10 below 10,000; 50 from 10,000 to 49,950; 100 from 50,000 | 100 | 500,000 | ±7% | 0 |
| HNX | 100 | 100 | 500,000 | ±10% | 0 |
| UPCOM | 100 | 100 | 500,000 | ±15% | 0 |

Sources: the HOSE/HNX/UPCOM trading-rule table reproduced by ACBS
(<https://acbs.com.vn/acbsmedia/2026/09/Giao-dich-chung-khoanco-phieu-Trai-phieu.pdf>, read
2026-11-24: board lot 100, odd lot 1–99, HOSE max 500,000, HOSE ±7%, HNX ±10%, UPCOM ±15%, HOSE
tick bands 10/50/100, HNX and UPCOM tick 100), and the core profiles `vn_stock_hose`,
`vn_stock_hnx`, `vn_stock_upcom` (board lot 100, `min_notional: 0`).

`Instrument` carries one `tick_size`, so HOSE reports its **finest** tick (10 VND) for the core
constraint check. The connector additionally enforces HOSE's tiered tick in `submit` before any
network call: below 10,000 it is 10, from 10,000 to 49,950 it is 50, and at or above 50,000 it is
100 VND, so 49,950 and 50,000 are accepted while 50,050 is `ORDER_CONSTRAINT` with zero writes
(the ACBS/exchange table above is the citation, and both sides of each boundary are tested). The
daily price band has no field in `Constraints`: the connector does not invent a local band check
(no reference price exists; C7), the venue enforces it and answers `ORD002`/`ORD003`. The band and
the tick tiers are in `capabilities.notes`.

The card said UPCOM lot 1; both the exchange rules and the core `vn_stock_upcom` profile say 100
(odd lots are a separate board), so **100** is used. Recorded as a card delta.

## Account

`account()` reads `cashAcctBal` and `stockPosition`: `cash = cashBal`, `equity = totalAssets`,
`buying_power = purchasingPower`, positions from settled `onHand`. Currency is `VND`;
`account_id` is the connector reference `ssi:<account>`, never the venue account number. Every
query and order needs the venue account number because SSI has no account-list endpoint; it comes
from the field `account_no` and is scrubbed from venue messages before they reach an error.

## Fills

There is no cash execution feed. `fills_since` polls `orderBook` and turns each increase of an
order's cumulative `filledQty` into one `Fill` (quantity = increase, price = `avgPrice` else
`price`, fee 0). Pages hold two fills (Spec 33 §5.4 asks a full page to be followed by another);
the cursor is `ssi:<count>`, process-local, and only a cursor this connector issued is accepted
(anything else, including a skipped count, is `CONNECTOR_CONFIG` on `cursor`); an empty page echoes
the input cursor. A fresh process starts at
`None` and therefore re-derives the orders visible in today's order book; SSI's `orderHistory` is
not used (it needs a date range and has no execution split).

## Errors

SSI answers HTTP 200 with a body `status` for most business failures (and real HTTP codes for
transport ones). `errors.map_ssi_error` keeps the venue code (`ORDxxx`/`ERRxxx`/`ORE078` when
present, else the numeric status) in `details.venue_code` and the scrubbed Vietnamese message in
`details.venue_message` where the core error class allows details.

| SSI signal | Core error |
|---|---|
| 500/502/503/504 or a 5xx code on **any** call, including auth | `VenueUnavailable` (exit 5; an outage never becomes an auth prompt) |
| `ERR001`, `ERR002`, 401, a 4xx on an auth call | `AuthFailed` |
| `ORD015`, `ORD026`, `ORE078` (channel/account blocked) | `AccountHalted` with the code as reason |
| `ORD013`, `ORD014`, `40014`, "not exist" on a cancel | `UnknownOrderState` |
| 429, `40016`, "quota", "too much action" | `RateLimited` with `retry_after` (header or 1 s) |
| timeouts, unreadable bodies | `VenueUnavailable` |
| `ORD025`, 204 on a query | `ConnectorConfigError` on `account_no` |
| every other `ORDxxx` on an order | `OrderRejected` with `venue_code`, `retryable=false` |

An empty HTTP 204 or body `status: 204` on a query is `CONNECTOR_CONFIG` on `account_no` ("no such
client"). A cancel rejected as gone carries `client_order_id` in `details` (the transport's mapped
error is re-wrapped) so the caller can reconcile. Before a venue message reaches the error, the
request's bearer token, `X-Signature` hex and the consumer secret are scrubbed (the account number
already was); the message keeps the venue code and a credential-free text, in `details` where the
core class allows it.

A timeout on `NewOrder`/`CancelOrder` says the order may have executed and points at
`open_orders`/`fills_since`; it never retries. No token, signature, credential or account number
is ever put in an error.

## Rate limits

SSI limits each API per account and answers `"API calls quota exceeded! maximum admitted x per y s"`
(or `40016 Too much action with account`) when exceeded; the documented sample is 5 requests per
1 s and 30 per 5 s. `GET /api/v2/Trading/rateLimit` reports the live limits. The connector maps a
limit to `RateLimited` and honours `Retry-After`; it does not add its own client-side throttling
(core/service owns retry policy). Streaming is recommended by SSI for real-time updates; this card
polls, as specified.

## Permissions and service facts

* An iBoard API connection key (ConsumerID, ConsumerSecret, PrivateKey); the secret and key are
  shown once.
* A registered second factor (PIN, SMS OTP, Email OTP or Smart OTP). Five unverified OTP requests
  temporarily block the OTP service.
* IP allowlist can be configured on the SSI side; it is not readable through the API, so `doctor()`
  reports it as server-side only.
* The service key is valid for one year; an expired key answers "The connection is invalid".
* The account number and `deviceID` are required on every order; `deviceID` is the operator's
  device identifier option (never a credential).

## The account number and the symbols

Both are fields of the credentials step, no secrets, stored with the account. The core's service builds
a connector from the stored fields only (`ConnectorConfig.options` stays empty there), so a value is read
from the field first and then from the option of the same name.

| Field | Required | Meaning |
|---|---|---|
| `account_no` | yes | SSI cash trading account number: 1 to 32 letters, digits and `-`, with a digit |
| `symbols` | no | `SYMBOL:exchange` list, e.g. `SSI:hose,PVS:hnx,ACB:upcom`; the static instrument source |

* A wrong value is `CONNECTOR_CONFIG` on its field, when the account is added and at the step, before a
  request. The message repeats no typed value; for the list it names the place of the wrong entry.
* An account that was stored before 0.3.0 has the three keys alone. Its reads raise `AuthRequired` with a
  message and the step `credentials` holding these two fields, and send nothing. `auth` with nothing typed
  returns that step. No stored value is changed. A sign-in that waited at the code starts again.
* A sign-in with another account number takes effect when SSI accepted the keys, and starts an empty order
  ledger: an order of the first account is never bound to a row of the second.
* A caller that sets `options` is never asked for the fields.

## Options

| Option | Default | Meaning |
|---|---|---|
| `account_no`, `symbols` | empty | used when the field of that name is not set; the number is not checked |
| `device_id` | `vector-trading` | value of `deviceId` on orders; set a stable device identifier |
| `two_factor_type` | `1` | 0 PIN / 1 OTP, used only for a silent `refresh()` in a new process |

## Logging and fixtures

The connector logs method, path, status and token expiry only; no field value, body, header,
signature or account number. Fixtures are sanitized recorded shapes: `accessToken` is `***`,
`X-Signature` is `***`, the account is `ACCOUNT-PLACEHOLDER`, and no key or JWT appears. The
redaction marker is a substring of the **generated** test key, so the contract redaction tests fail
if the private key or a signature is ever printed. Note: `httpx` logs the full request URL at INFO,
and SSI requires the account in the query string, so keep the `httpx` logger at WARNING where
account numbers are sensitive (a host logging decision, not a connector field).

## Card deltas (recorded, spec wins)

1. **Private key format**: base64 XML `RSAKeyValue`, not PEM. PEM is refused.
2. **UPCOM lot**: 100, not 1 (exchange rules and core profile).
3. **Two tokens**, not one: read token for queries, trading token for signed calls; both 8 h.
4. **Price band**: not representable in `Constraints`; the venue enforces it, documented in the
   capability notes. No local band check (C7).
5. **No symbol or account list endpoint**: symbols and the account number are typed by the person.
6. **`requestID`**: up to eight digits (the table says eight, the v2.4 sample uses seven; eight are
   always sent), not echoed by `orderBook`; derived from `client_order_id`, and a client order is
   bound only when the attributes identify exactly one venue order. Identical orders stay `UNKNOWN`
   and are cancelled only by venue order id; the core contract's identical-order `sample_order`
   needs a core change (the SSI contract case uses distinct prices).
7. **Session expiry**: the connector tracks both token expiries and `doctor()` reports the trading
   one; the account document's `session.expires_at` is written by core (`AuthMachine` stores
   `None`) and cannot be set by a connector, and a complete-step `expires_at` is not surfaced
   (core gap, needs a core field/issue). `refresh()` uses the method that succeeded in the
   challenge for silent renewal, not only the option. `doctor()`'s `auth_code_saved` is cleared
   when SSI refuses a no-code renewal; `clock_skew` is reported as not measurable (SSI has no
   server-clock endpoint) and `ip_allowlist` as proven only by an accepted authentication.
8. **`orderBook`/`CancelOrder` field conflicts**: resolved with the vendor client (GET, `marketID`,
   no `price`/`quantity`/`orderType` in the cancel).
9. **HOSE tiered tick**: `Instrument` carries one tick, so it reports the finest (10 VND) and the
   connector enforces the 10/50/100 tiers itself before sending; both sides of each boundary are
   tested.
