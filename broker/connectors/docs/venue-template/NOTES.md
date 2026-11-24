# <venue> notes

Fill every section. No secrets, no account numbers, no real email addresses, no request signatures.
Every value is a placeholder or a rule.

## Environments, hosts and base URLs

| Environment | Host(s) | Base URL | Marker |
|---|---|---|---|
| `LIVE` | | | |
| `SANDBOX` | | | |

`hosts` in `client.py` lists the lowercase hostname of every environment; `base_urls` supplies the
default URL. The constructor refuses a `base_url` whose host is not declared for that environment.

## Sandbox marker

Only needed when a demo runs on a production host: list the same host under `LIVE` and `SANDBOX`,
declare the exact header(s) in `sandbox_headers`, and say here which endpoints honour the demo
environment. A distinct sandbox host has `sandbox_headers = {}`; a venue with no test host declares
`LIVE` only and refuses a `SANDBOX` config.

## Pinned source

- Document URL:
- Section(s) read:
- Commit SHA or date read:
- Related SDK or PDF (version and date):

## Signing scheme

The exact string, header names, encoding and timestamp window. State which requests are signed and
which are not.

## Auth steps

The ordered `auth_steps`: every field, which step issues a challenge, the token lifetime, and how
`refresh()` behaves. A fake request/response transcript with placeholders is useful; never paste a
real signature or token.

## Rate limits

Per endpoint or per account, the header the venue returns on a breach, and how `retry_after` is
derived. Say if the connector has no local limiter and only reacts to the venue's response.

## Permission requirements

API key permissions, IP allowlist, 2FA or OTP registration, trading token, and the venue error code
each refusal produces. Name the fix, not a credential.

## Field mapping

| Venue field | Normalized field | Notes |
|---|---|---|
| | | |

Cover account, positions, instruments, constraints, orders, fills, statuses and units.

## Order payload and time in force

How each core `OrderType`/`TimeInForce` maps to the venue body, what is refused locally, and how a
`client_order_id` becomes a venue id (deterministic mapping only).

## Fills cursor

The page order, the resume token format, what a foreign cursor does, and the cap on a backfill.

## Error mapping

The closed table: venue code or HTTP status to the core error class, `retry_after`, `venue_code`,
and the cases that stay `ORDER_UNKNOWN`. The venue's own message is never copied.

## `doctor()`

What `credentials`, `permissions`, `clock_skew` and `ip_allowlist` prove, and what is reported as
not checked rather than green.

## Fixtures and tests

List the fixture files and the request they answer. State that values are placeholders, that the
mock verifies the signature/auth headers, and which tests are `@pytest.mark.network` (public hosts
only, never a real account).

## Known limitations and deltas

Card text versus the pinned document, any capability the normalized model cannot express, and any
conservative local rule. Never claim a venue support the code does not implement.
