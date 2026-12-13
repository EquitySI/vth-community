# Contributing

Read [`AGENTS.md`](AGENTS.md) first: it holds the repository rules (no core edits, no pandas/numpy/
requests, `Decimal` everywhere, `httpx` only).

The full walkthrough — file list, `NOTES.md` sections, fixtures, `testing.ContractCase`, the C13
`hosts`/`sandbox_headers`/`base_urls` rules, the security checklist and the review checklist — is in
[`docs/ADD_A_CONNECTOR.md`](docs/ADD_A_CONNECTOR.md).

Start a venue from [`docs/venue-template/`](docs/venue-template/). Open a PR with the checks in
that guide, and keep every credential and account identifier out of the diff.
