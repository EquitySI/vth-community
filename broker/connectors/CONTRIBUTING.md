# Contributing: adding a venue

Read `AGENTS.md` first. A venue is a directory; there is no registry file and no `pyproject.toml` edit.

## Steps

1. `cp -r docs/venue-template vector_trading_connectors/<venue>` (lowercase id, `[a-z0-9-]`, a valid
   package name).
2. Fill `NOTES.md`: base URLs (sandbox and production), the pinned source document (URL plus commit SHA or
   date), signing scheme, auth steps, rate limits, permission requirements (IP allowlist, 2FA, trading
   token), and the venue-to-normalized field map. No secrets, no account numbers.
3. Record fixtures into `fixtures/`, sanitized (see Security).
4. Implement `client.py`, `models.py`, `errors.py`; export the class as `CONNECTOR` in `__init__.py`.
   The existing `cn` entry point finds it; add nothing to `pyproject.toml`.
5. Write `testing.py` with `ContractCase(ConnectorContract)` and venue tests in `test_<venue>.py`.
6. Run `make check` with `VT_CORE_PATH` set and the core installed (`make install-core`). It collects
   every venue's own `test_*.py` next to the venue, not just `tests/`; `tests/test_contract.py` only
   proves the contract case.
7. Open a PR.

The CI core pin in `.github/workflows/check.yml` is a core commit SHA that must include the contract
version the venues target; a breaking core change bumps it in the same PR.

## PR checklist

- [ ] `make check` passes, network-free
- [ ] `ConnectorContract` runs for the venue through `tests/test_contract.py`
- [ ] `NOTES.md` complete, source pinned
- [ ] Fixtures sanitized; redaction test present
- [ ] `Decimal` everywhere, no float; `httpx` only; no pandas/numpy/requests
- [ ] Sandbox listed in `capabilities.environments` when a test host exists
- [ ] Nothing imported from another venue; core untouched
- [ ] A reviewer has read the money path (no secret in any output)

## Security

- No credential, token, signature, account number or real key in fixtures, code, issues, PRs or logs.
- Strip `Authorization`, API key, signature and cookie headers and any account identifier from recorded
  fixtures before committing; use placeholders.
- The redaction test authenticates with values containing the contract marker and asserts it appears in no
  `str`, `repr`, `details`, log line or serialized model.
- Found a leaked secret? Rotate it first, then tell the maintainers; do not paste it into an issue.
