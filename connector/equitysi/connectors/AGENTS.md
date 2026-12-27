# AGENTS.md: developer guide

This repository holds the **live connectors** of `vector-trading`: `binance`, `okx`, `bybit`,
`dnse` and `ssi`. One package, one subpackage per venue. The test-money connectors
(`<venue>-sandbox`) are not in it (Spec 34, D-115).

**The wire code** of Binance, OKX, Bybit and DNSE (signing, requests, mapping, host table, fixtures
and mock) lies in `src/vector_trading_connectors/_<venue>/`, and the test kit in `tests/_kit/`. Both are copies of
`shared/<name>/` at the root of the repository, which the test-money connectors copy too. Never edit a
copy: change `shared/<name>/`, then run `make vendor` at the root; `make check` compares them byte
for byte. SSI has no copy: its wire code is `ssi/`.

## Read first

- Core `specs/33_LIVE_CONNECTORS.md` (the contract), `specs/34_SANDBOX_LIVE_SPLIT.md` (the split;
  section 12 replaces the shared id of sections 2 to 5), `specs/37_PLUGIN_PACKAGES.md`,
  `specs/19_CODING_RULES.md` §3 and §9, `specs/20_TESTING_AND_QUALITY.md`.
- Core `vector_trading/connectors/{models,base,errors,registry,contract}.py`, at the commit in
  `CORE_REVISION` at the root of the repository. Core advertises `CONTRACT_REVISION = 2`.
- `shared/<venue>/` at the root, with its `NOTES.md`: what the venue documents and what it does.

## Rules

- **Never edit the core here.** A missing capability is an issue on `EquitySI/vth`, not a
  patch. Do not copy core models; import them.
- **No pandas, no numpy, no `requests`.** HTTP is `httpx` only (`httpx.AsyncClient`).
- **`Decimal` for every price, quantity and amount.** Parse venue numbers from strings; never `float`.
  Timestamps are UTC and serialize ending in `Z`.
- **A venue maps, signs and translates.** It does not decide whether an order is allowed: rounding,
  constraint checks, caps, halts and idempotency live in core (epic decision C7).
- **`print` is forbidden; use `logging`, and never log a field value.**
- The package imports nothing from another venue, and `vector_trading_connectors/__init__.py` imports
  no venue at import time.

## The live connector rule (Spec 34, section 12)

- A live connector serves **only `LIVE`** under the venue id (`binance`); its id never ends in
  `-sandbox` and no sandbox class or sandbox host is written here. A `SANDBOX` account is refused
  with `CONNECTOR_ENVIRONMENT_UNAVAILABLE`; test money is `<venue>-sandbox`.
- `<V>Live(<V>Base)` imports the base and the `wire.py` mapping from `.._<venue>`, and nothing of a
  venue from core: no module here imports `vector_trading.connectors.venues.<venue>`
  (`tests/test_package.py` checks it). It declares `environments=(LIVE,)`, `base_urls[LIVE]` and `contract_revision = 2`; it defines none
  of the sealed names (`sign`, every `parse_*`, `map_status`, `map_error`/`ERROR_TABLE`, the fills
  cursor, `HOSTS`, `MARKERS`).
- `hosts` and `sandbox_headers` are inherited from the base, complete for the venue (C14). A live
  request carries no sandbox marker (C13).
- The descriptor is the connector's own: `name`, `description`, field help, auth step text and
  capability notes are written here, and `name` and `description` never say "sandbox".
- The rules behind the words are shared: the credential field names and kinds, the auth steps and
  every capability except `environments` and `notes` equal those of `<venue>-sandbox`
  (`tests/test_contract.py` checks it while core ships that connector).
- SSI has no test environment: it is a whole `Connector` here. It declares `environments=(LIVE,)`,
  a non-empty `hosts[LIVE]`, `base_urls[LIVE]`, empty `sandbox_headers` and
  `contract_revision = 2`.

## Venue layout

```
src/vector_trading_connectors/<venue>/
  __init__.py     CONNECTOR = <V>Live
  live.py         `<V>Live(<V>Base)`: its descriptor, base_urls, contract_revision
  testing.py      ContractCase over the shared mock and fixtures, with a LIVE config
  test_<venue>.py live connector tests (shared fixtures through httpx.MockTransport)
src/vector_trading_connectors/_<venue>/
                  the copy of shared/<venue>/: base, wire, fixtures, mock; written by `make vendor`
```

A `<venue>/` folder has no `wire.py`, `models.py`, `errors.py`, `fixtures/` or sandbox class. A whole
connector (SSI) keeps its own modules and `client.py` because it shares no base.

Start from core's `docs/venue-template/` in the `live` mode (this repository keeps only a pointer);
`docs/ADD_A_CONNECTOR.md` has the checklist. The single entry point is `cn` in `pyproject.toml`;
`connectors()` picks up any subpackage that exists. **Do not add a per-venue entry point or edit
`pyproject.toml` for a venue.**

## Fixtures and tests

- The fixtures, the mock and the mapping are those of `shared/<venue>/`. A venue test imports the
  mock of the copy (for example `BinanceMock` of `_binance/testing.py`) and replays its fixtures
  through `httpx.MockTransport`; it never calls a live host.
- There is no `@pytest.mark.network` test in this repository. A test that would call a live host
  belongs in a manual run, not `make check`.
- `testing.py` subclasses the shared `ContractCase`, switches the config to `LIVE` and defines
  `make_connector`, which gives the core a connector on a mock transport. A suite overrides no
  behaviour of the core's contract.
- `tests/test_rules.py` compares every request with those of 0.1.2, saved in
  `tests/fixtures/requests/`. That folder and `tests/fixtures/connectors-0.1.2/` (the release that
  `tests/test_functional.py` updates from) are never written again to make a test pass.
- A redaction test uses `ConnectorContract.secret_marker` and proves the marker is in no `str`,
  `repr`, error, `details`, log line or serialized model.

## Security

- Secrets are inputs, never outputs: read them from `ConnectorConfig.fields`; never print, log, return
  or put them in an exception message.
- Every venue has a redaction test using the contract's marker string.
- No credential, token, account number or real PEM in code, fixtures, issues, PRs or logs.
- A `SANDBOX` config must never reach a production host.

## Verify

```
export VT_CORE_PATH=<path to a vector-trading checkout at the pinned commit>
make install-core && make install
make check
```

One command checks one exact commit in a clean checkout and records the result as the commit
status `local/make-check`:

```
scripts/check_head.sh [--no-post] <40-hex sha>
```

It reads the repository from `gh`, and the core and its pin from the pinned URL in that commit's
`.github/workflows/check.yml`. It runs only a commit on one of this repository's own branches, and
`--no-post` posts nothing. The states:

- `success` (exit 0): `make check` exited 0 at that commit.
- `failure` (exit 1): this repository's `make install` or `make check` failed, or `CORE_REVISION`
  differs from the pin: the code is wrong.
- `error` (exit 3): it could not run: the core did not install, a download or the network failed,
  or a step outside the code broke. Exit 2 means it refused and posted nothing.

While hosted jobs do not start, each pull request head and each new `main` head is checked with it.
A `check` job with 0 steps and the annotation "The job was not started" never ran the code: it is
no result.
