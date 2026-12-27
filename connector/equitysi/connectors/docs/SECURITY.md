# Security policy

This repository holds the **live halves** of venue connectors, not credentials. The core
(`vector-trading`) stores and protects credentials; the wire mapping and the fixtures are in
`shared/<venue>/` of the repository; a connector reads secrets for one request and never persists them.

## Secrets stay local and encrypted at rest

- Credentials and session tokens are stored by the core connector service, encrypted at rest. The
  API returns `present: true` and a masked fingerprint only; it never returns the value.
- A connector receives secrets in `ConnectorConfig.fields`. It never writes them to disk, returns
  them, puts them in a model, or serializes them. `ConnectorConfig.to_dict()` masks the fields and
  `repr` lists field names only.
- The core contract (Spec 33 D7) also covers derived material: no secret, signature, token or
  account identifier appears in logs, events, audit rows, errors or `repr`.

## What a connector may log

- `logging` only; `print` is forbidden. A log line names the operation, the connector id and the
  outcome. It never contains a field value, a secret, a token, a signature, an account number, or a
  raw request or response body.
- Every string that originates at the venue — an error `message`, a venue `code`, an order or
  request id, an echoed header, a fragment of a payload — is sanitized at the parse boundary before
  it reaches `details`, a log call, an audit row or an exception (Spec 33 D7). Sanitizing masks
  every known credential and session value, bounds the string and keeps it on one line. A venue
  `code` that fails its safe shape after masking is dropped, not logged raw.
- `details.venue_code` is kept only when it passes that safe shape. Error messages say what is
  wrong and what to do; they never quote the venue's message.
- `httpx` logs request URLs at INFO. A query-string signature must be stripped by a logger filter;
  the shared Binance base does this for `signature=...`, and its redaction test would fail without the
  filter.
- Every venue carries a redaction test using `ConnectorContract.secret_marker`: the marker is in
  every test credential and must appear in no `str`, `repr`, error, `details`, log record or
  serialized model.

## Environments and hosts

- Declare only the environment the half serves. A `SANDBOX` config on a live half is refused with
  `CONNECTOR_ENVIRONMENT_UNAVAILABLE` before any request; so is a `LIVE` config on a core sandbox
  half. A `base_url` outside `hosts[environment]` is `CONNECTOR_CONFIG`.
- The complete host table and `sandbox_headers` live on the shared `<V>Base`; a live half inherits
  them and never narrows them (Spec 34 C14). When a demo runs on the production host, the base lists
  that host under both `LIVE` and `SANDBOX` and declares the marker; the base applies it only to a
  `SANDBOX` request and refuses a `LIVE` request that would carry one (Spec 33 C13).
- A distinct sandbox host declares `sandbox_headers = {}`; a venue with no test host stays a LIVE-only
  whole connector (SSI) and refuses `SANDBOX`.
- Sending is still gated in the connector service, not here: a `SANDBOX` account needs a
  `max_order_value` cap; a `LIVE` account needs `live_enabled` and a cap, and every submit writes an
  audit row (Spec 33 D8). No connector may bypass that gate.

## Per-venue permissions

Grant the minimum; a connector never needs withdrawal or transfer permission.

| Venue | Key permissions | IP allowlist | Second factor / token |
|---|---|---|---|
| **Binance Spot** | Reading (`USER_DATA`) for account, orders and fills; Spot trading (`TRADE`) to place or cancel | Attach the machine's IP in API Management. A non-allowlisted call is `-2015`; `doctor()` names the fix | None in the request signature; account-level 2FA is outside this API |
| **OKX Spot** | Read for balances and orders; Trade to place or cancel. Do not grant Withdraw | Bind up to 20 IPs to the key. A refused IP is `50110`/`50035`/`50121`; `doctor()` reports it | The passphrase set at key creation; a demo key (core's SANDBOX half) is separate from a live key |
| **DNSE OpenAPI** | Key and secret per environment; order entry needs the trading token | The pinned document documents no IP allowlist; `doctor()` says so | The account's registered method must be `email_otp` or `smart_otp`. `OA-100` means it is not registered. The OTP mints the 8-hour trading token required for `POST`/`DELETE` |
| **SSI FastConnect** | ConsumerID and ConsumerSecret of the iBoard connection key, plus the RSA private key | Not documented for FastConnect Trading | The key's second factor (PIN, SMS OTP, Email OTP or Smart OTP) issues the 8-hour access token. The private key is SSI's base64 XML `RSAKeyValue`, at least 2048 bits; a PEM is refused |

The venue-specific error codes and the exact refusal messages are in each venue's `NOTES.md` and
error table. Do not add a credential-shaped value to an error while improving a message.

## Fixtures

- The fixtures, the mock and the wire mapping live in `shared/<venue>/` at the root of the
  repository; `make vendor` writes the copy `src/vector_trading_connectors/_<venue>/`. Do not add a
  second mock here; a live-half test imports the mock of the copy and replays its files.
- A change to a fixture's shape is made in `shared/<venue>/` and follows the sanitization rule: no API key,
  secret, token, signature, cookie, account number, email, IP, real balance or real order id. Use
  obvious placeholders.
- Never commit a real PEM, private key or `.env`; the repository's `.gitignore` covers `*.pem`,
  `*.key` and `.env`.
- Do not paste a production payload into an issue, a PR, a test or a chat to debug it. Reproduce
  with a placeholder first.

## Reporting a leak

1. **Rotate first.** Revoke the exposed key or token at the venue, then re-issue it. A leaked
   trading key is a money risk; do not wait for the repository to be cleaned.
2. **Do not paste the value.** Report the path, commit, or fixture name privately: open the
   repository's Security tab and choose "Report a vulnerability". Do not open a public issue
   containing the secret.
3. **Remove and verify.** Replace the value with a placeholder in the working tree and in history as
   directed by the maintainers, then confirm the old value is revoked at the venue. A rewritten
   commit is not a rotation.

No screenshot may show a real account, balance, order or credential. Use placeholder data in every
example.
