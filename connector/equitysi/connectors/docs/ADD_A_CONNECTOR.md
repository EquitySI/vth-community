# Adding a connector

Read [`AGENTS.md`](../AGENTS.md), then Spec 33 (the connector contract) and Spec 34 (the
sandbox/live split) in a `vector-trading` checkout. This package ships **live halves only**.
The wire mapping, the fixtures and the mock of a venue are written once, in `shared/<id>/` at the
root of the repository, and `make vendor` writes the copy `src/vector_trading_connectors/_<id>/`: change
`shared/<id>/`, never the copy. Never edit core here; a missing capability is an issue on
`EquitySI/vth`.

## 1. Render the live half from core's template

The template is not copied into this repository. In a `vector-trading` checkout:

```bash
python scripts/render_venue_template.py --mode live --venue <id> --out /tmp/<id>
```

`--mode live` is the only mode that ships here (`docs/venue-template/README.md`). Copy the result to
`src/vector_trading_connectors/<id>/`. Use a lowercase id matching `[a-z0-9-]+` that is also a valid
Python package name; it must equal the connector's `id`.

## 2. Files

| File | What it holds |
|---|---|
| `__init__.py` | `CONNECTOR = <V>Live`. Nothing else is required. |
| `live.py` | `<V>Live(<V>Base)`, the class. The flow and the mapping are inherited from `_<id>/`. |
| `testing.py` | `ContractCase` over the mock and fixtures of `_<id>/`, with a `LIVE` config. |
| `test_<venue>.py` | The live half's tests; they replay the fixtures of `_<id>/` through `httpx.MockTransport`. |

There is **no** `wire.py`, `models.py`, `errors.py`, `fixtures/` or sandbox class in this folder. Those
live in `shared/<id>/`, and the half imports them from the copy `.._<id>`. A venue without a sandbox
API (SSI) is the exception: it stays a whole `Connector` because it shares no base.

## 3. The half declaration (C14)

```python
from vector_trading.connectors.models import Capabilities, Environment

from .._example.base import ExampleBase


class ExampleLive(ExampleBase):
    id = "example"
    name = "Example"
    version = "0.1.0"
    description = "..."              # byte-identical to the core sandbox half
    fields = (... )                  # byte-identical to the core sandbox half
    auth_steps = (...)               # byte-identical to the core sandbox half
    capabilities = Capabilities(
        ...,
        supports_quote=True,          # the venue publishes a touch; SSI leaves it False
        environments=(Environment.LIVE,),
    )
    contract_revision = 2
    base_urls = {Environment.LIVE: "https://api.example.invalid"}
```

Rules:

- **Import the base and the wire mapping from `.._<id>`.** A half never defines `sign`, a `parse_*`,
  `map_status`, `map_error`/`ERROR_TABLE`, the fills cursor, `HOSTS` or `MARKERS`; behaviour 27
  fails a second definition.
- **Keep the complete host table.** `hosts` and `sandbox_headers` are inherited from the base and
  describe the venue, not the half. A half never narrows them; C14 requires the LIVE entries even
  on a sandbox-only class and the SANDBOX entries here.
- **`base_urls` holds only `LIVE`** plus the documented production URL. A `SANDBOX` config is
  refused by the class fence with `CONNECTOR_ENVIRONMENT_UNAVAILABLE` before any request; core's
  `details.install` names the distribution that ships the sandbox half.
- **No marker.** A live request must not carry the sandbox marker; the base applies markers only to
  a `SANDBOX` request on a shared host. Do not add one by hand.
- **`contract_revision = 2`.** Core refuses a class above its own revision ("built for a newer
  core") and below its minimum ("too old") at registration.
- **Descriptors agree with core.** `describe_all()` refuses halves of one id that disagree on
  `name`, `description`, `fields`, `auth_steps` or a capability other than `environments`. Keep
  them identical to the core half, even where the text mentions the sandbox.
- **Declare the touch.** `supports_quote` is part of `venue.toml`'s `[capabilities]`: `true` when
  the venue publishes a touch the shared base serves with `quote()` (do not reimplement it here),
  `false` when it publishes none. The flag is the declaration that keeps a LIVE `best-bid-ask`
  from refusing `EXEC_NO_QUOTE`; `pytest -q -k "quote and live"` proves it.

## 4. Hosts and the environment fence

- Declare the venue's host set in `shared/<id>/wire.py`, not here. The half inherits it.
- A config `base_url` must resolve to a declared host: the constructor raises `CONNECTOR_CONFIG`
  on `base_url`.
- A `SANDBOX` account on the live half, or a `LIVE` account on the core half, raises
  `CONNECTOR_ENVIRONMENT_UNAVAILABLE` with `served`, `environment`, `connector_id` and `install`.
  Three checks use the same rule: registry resolution, service add/get, and the constructor.

## 5. Tests

- `testing.py` subclasses the `ContractCase` of `.._<id>.testing`, sets `config` to `LIVE` (and the
  `mock` and `connector` fixtures where the shared ones assume the sandbox class) and defines
  `make_connector`, which gives the core a connector on a mock transport, so no test can reach a
  real host. A suite overrides no behaviour of the core's contract.
- The venue suite replays the `fixtures/` of `_<id>/` through `httpx.MockTransport`. Nothing calls a live
  host, and `make check` excludes `-m network`; this repository has no `network` test.
- The contract marker test: every credential value contains `ConnectorContract.secret_marker` and
  the marker appears in no `str`, `repr`, error, `details`, log line or serialized model.

## 6. The entry point

Nothing to add. `pyproject.toml` already declares:

```toml
[project.entry-points."vector_trading.connectors"]
cn = "vector_trading_connectors:connectors"
```

`connectors()` imports each venue subpackage that exists and returns its `CONNECTOR` class. Adding
a directory is the registration. Never add a per-venue entry point.

## 7. `make check`

```bash
export VT_CORE_PATH=/path/to/vector-trading   # at the pinned commit (see check.yml)
make install-core
make install
make check
```

`make check` is network-free:

1. `ruff check .`
2. `ruff format --check .`
3. `mypy src`
4. `pytest -q -m "not network"`

`tests/test_contract.py` discovers every class through the entry point and runs the venue's
`ContractCase`. A registered venue without one, or one that fails a behaviour, fails the suite.
There is no opt-out.

Run the venue suite directly before opening the PR:

```bash
pytest -q -k <venue>
```

## 8. Security checklist

The full policy is in [`docs/SECURITY.md`](SECURITY.md).

- [ ] Secrets are read from `ConnectorConfig.fields` only; never printed, logged, returned or put in
      an exception, `details` or fixture.
- [ ] No `print`; `logging` only, and no field value in a log line.
- [ ] No credential, token, signature, account number or real PEM in code, fixtures, the issue or
      the PR.
- [ ] A redaction test uses `ConnectorContract.secret_marker`.
- [ ] A live request carries no sandbox marker; every request is built through
      `self.request_headers(extra)`.
- [ ] Adding an account for `SANDBOX` refuses with `CONNECTOR_ENVIRONMENT_UNAVAILABLE` and zero
      network.

## 9. Review checklist

- [ ] `make check` passes and `pytest -q -k <venue>` passes.
- [ ] `ConnectorContract` runs for the venue through `tests/test_contract.py`.
- [ ] The half defines none of the sealed names; `shared/<id>/wire.py` is the only mapping, and
      `make vendor` leaves no difference.
- [ ] `hosts`, `sandbox_headers` and `base_urls` are truthful; `base_urls` names only `LIVE`.
- [ ] `supports_quote` matches the venue: `true` only when the shared base serves `quote()` and the
      venue publishes a touch; `false` (SSI) is a declaration, not an omission.
- [ ] `Decimal` for every price, quantity and amount; no `float`; `httpx` only; no
      pandas/numpy/requests.
- [ ] Status mapping keeps unknown words `UNKNOWN`; an already-gone order is `ORDER_UNKNOWN`, never
      a guessed `CANCELED`.
- [ ] Nothing imported from another venue; the core is untouched.
- [ ] A reviewer has read the money path: submit, cancel, fills cursor and every error message.
