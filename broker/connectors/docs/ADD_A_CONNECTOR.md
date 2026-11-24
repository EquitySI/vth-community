# Adding a connector

Read [`AGENTS.md`](../AGENTS.md) and the core contract first: `specs/33_LIVE_CONNECTORS.md`
(C9/C13, D7, D9, D10) in the `vector-trading` checkout. A venue is a directory in this repository;
there is no registry file and no `pyproject.toml` edit. Never edit the core here: a missing
capability is an issue on `EquitySI/vector-trading`.

## 1. Copy the template

```bash
cp -r docs/venue-template vector_trading_connectors/<venue>
```

Use a lowercase id matching `[a-z0-9-]+` that is also a valid Python package name; it must equal the
connector's `id`. Export the class as `CONNECTOR` in `__init__.py`.

## 2. Files

| File | What it holds |
|---|---|
| `__init__.py` | `CONNECTOR = <the Connector class>`. Nothing else is required. |
| `client.py` | The `Connector` subclass, `hosts`, `sandbox_headers`, `base_urls`, and the signed `httpx` calls. Every request header comes from `self.request_headers(extra)`. |
| `models.py` | Venue payloads parsed into core models. Numbers from strings into `Decimal`; UTC datetimes; unknown status words stay `UNKNOWN`. |
| `errors.py` | The closed venue-code-to-core-error table. Only core classes are raised. |
| `NOTES.md` | The sections below, filled and pinned to a source. |
| `fixtures/` | Sanitized request/response pairs. |
| `testing.py` | `ContractCase(ConnectorContract)` plus the mock transport that replays the fixtures. |
| `test_<venue>.py` | The venue's own tests, including the redaction test. |
| `signing.py`, `transport.py`, `descriptors.py` | Optional splits when one file gets too large; same rules. |

Import the core models; never copy them. A venue package imports nothing from another venue.

## 3. Hosts, base URLs and the sandbox marker (C13)

Declare the venue's own host set per `Environment`; do not build URLs from a separate list.

```python
hosts: ClassVar[Mapping[Environment, tuple[str, ...]]] = {
    Environment.LIVE: ("api.example.invalid",),
    Environment.SANDBOX: ("api.example.invalid",),
}
sandbox_headers: ClassVar[Mapping[str, str]] = {"x-example-sandbox": "1"}
base_urls: ClassVar[Mapping[Environment, str]] = {
    Environment.LIVE: "https://api.example.invalid",
    Environment.SANDBOX: "https://api.example.invalid",
}
```

There are three shapes:

- **Distinct sandbox host** (Binance, DNSE): a different hostname per environment and
  `sandbox_headers = {}`. No marker is sent.
- **Sandbox on the production host** (OKX, and the core's `fake-shared`): the same hostname appears
  under `LIVE` and `SANDBOX`; `sandbox_headers` is non-empty and every request carries it.
- **Live only** (SSI): `SANDBOX` is absent from `capabilities.environments` and `hosts`; the
  constructor refuses a `SANDBOX` config before any request.

Rules the base class enforces:

- A hostname is lowercase, without a scheme. A config `base_url` must resolve to a host in
  `hosts[environment]`, otherwise the constructor raises `CONNECTOR_CONFIG` on `base_url`.
- On a shared host, a `SANDBOX` account needs non-empty `sandbox_headers`; a missing marker is
  `CONNECTOR_CONFIG` at construction. A `LIVE` account must never carry a declared marker.
- `request_headers(extra)` is final. It merges `extra` and writes the active markers last, so no
  endpoint can forget or override them. Build **every** request with it — auth, instruments,
  account, submit, cancel, open orders, fills:

  ```python
  response = await http.get(
      f"{self.resolve_base_url(self.environment)}/v1/instruments",
      headers=self.request_headers({"X-API-Key": key}),
  )
  ```

Do not keep a second header builder, and do not add a marker by hand. The contract suite's C13
probes record every request and fail a connector that leaks a marker into `LIVE` or drops one from
a shared-host `SANDBOX`.

## 4. `NOTES.md`

Fill every section in [`docs/venue-template/NOTES.md`](venue-template/NOTES.md):

- environments, hosts and base URLs, plus the sandbox marker rules;
- the pinned source: document URL, sections, commit SHA or date read, SDK/PDF version;
- the signing scheme: exact preimage, header names, encoding, timestamp window;
- auth steps: fields, challenge, token lifetime, `refresh()` behaviour;
- rate limits: per endpoint or account, the breach header, `retry_after`;
- permission requirements: key permissions, IP allowlist, OTP/2FA registration, trading token;
- the field map: account, positions, instruments, constraints, orders, fills, statuses, units;
- order payload and time-in-force mapping, including what is refused locally;
- the fills cursor: page order, token format, foreign-cursor behaviour, backfill cap;
- the closed error table, including the conditions that stay `ORDER_UNKNOWN`;
- `doctor()`: what green proves and what is reported as not checked;
- fixtures and tests, including which tests are `@pytest.mark.network`;
- known limitations and deltas from the card or the document.

No secrets, tokens, signatures, account numbers or real email addresses in `NOTES.md`.

## 5. Fixtures

- Record or transcribe request/response pairs into `fixtures/`, then sanitize: no API key, secret,
  token, signature, cookie, account number, email or IP. Replace them with obvious placeholders.
- Replays go through `httpx.MockTransport`; a test never calls a live host. The mock verifies the
  signature and auth headers the way the venue documents them, not only the response shape.
- A test that calls a test host by hand carries `@pytest.mark.network` and no credentials. `make
  check` excludes it (`-m "not network"`).
- Fixtures are test data, not evidence of a live run. Do not describe a fixture suite as a sandbox
  account test.

## 6. The contract case

`testing.py` must define `ContractCase(ConnectorContract)`:

- `credentials()`, `bad_credentials()` and `answers()` supply the auth inputs; every credential
  value contains `ConnectorContract.secret_marker`;
- the `config`, `connector` and `transport` fixtures build a `SANDBOX` account (or `LIVE` when the
  venue has no test host) and wire the mock;
- the transport exposes `writes`, `hosts`, `headers`, `venue_statuses`, `inject`,
  `expire_challenge` and `force_venue_status`;
- a redaction test proves the marker appears in no `str`, `repr`, `details`, log line or serialized
  model.

`tests/test_contract.py` discovers every class through the entry point and runs its `ContractCase`.
A registered venue without one, or one that fails a behaviour, fails the suite. There is no opt-out.

## 7. The entry point

Nothing to add. The package already declares:

```toml
[project.entry-points."vector_trading.connectors"]
cn = "vector_trading_connectors:connectors"
```

`connectors()` imports each venue subpackage that exists. Adding a directory is the registration.

## 8. `make check`

```bash
export VT_CORE_PATH=/path/to/vector-trading
make install-core
make install
make check
```

`make check` is network-free:

1. `ruff check .`
2. `ruff format --check .`
3. `mypy vector_trading_connectors`
4. `pytest -q -m "not network"`

Pytest's `testpaths` are `tests` and `vector_trading_connectors`, so each venue's own
`test_<venue>.py` is collected along with `tests/`. `tests/test_contract.py` only proves the
`ContractCase` contract; it does not replace the venue's tests.

Run the venue's suite directly before opening the PR:

```bash
pytest -q -k <venue>
```

## 9. Security checklist

The full policy is in [`docs/SECURITY.md`](SECURITY.md).

- [ ] Secrets are read from `ConnectorConfig.fields` only; never printed, logged, returned or put in
      an exception, `details` or fixture.
- [ ] Every venue-originated string is sanitized at the parse boundary before it reaches `details`,
      a log call or an error (D7).
- [ ] No `print`; `logging` only, and no field value in a log line.
- [ ] No credential, token, signature, account number or real PEM in code, fixtures, `NOTES.md`, the
      issue or the PR.
- [ ] A redaction test uses `ConnectorContract.secret_marker`.
- [ ] A `SANDBOX` config cannot reach a production host; a shared host carries the marker on every
      request.

## 10. Review checklist

- [ ] `make check` passes and `pytest -q -k <venue>` passes.
- [ ] `ConnectorContract` runs for the venue through `tests/test_contract.py`.
- [ ] `NOTES.md` covers every section and pins its source.
- [ ] `hosts`, `sandbox_headers` and `base_urls` are truthful; every request uses
      `request_headers(extra)`.
- [ ] `Decimal` for every price, quantity and amount; no `float`; `httpx` only; no
      pandas/numpy/requests.
- [ ] Status mapping keeps unknown words `UNKNOWN`; an already-gone order is `ORDER_UNKNOWN`, never
      a guessed `CANCELED`.
- [ ] Nothing imported from another venue; the core is untouched.
- [ ] A reviewer has read the money path: submit, cancel, fills cursor and every error message.

## 11. Worked shared-host example

The core's `fake-shared` connector is the worked example of the C13 shared-host shape: both
`SANDBOX` and `LIVE` resolve to `production.fake.invalid`, and every sandbox request carries
`x-fake-sandbox: 1`. The contract suite uses it to prove the marker mechanism (behaviour 22b)
without a venue. OKX is the real venue with the same shape: both environments use
`openapi.okx.com` and `SANDBOX` adds `x-simulated-trading: 1`. Binance and DNSE use distinct hosts
and declare `sandbox_headers = {}`; SSI declares `LIVE` only. Copy the matching shape into
`client.py`, then build every request through `self.request_headers(extra)`.
