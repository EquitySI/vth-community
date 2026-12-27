# Venue template: core is the source

This directory is a pointer, not a copy. The one template for both halves lives in a
`vector-trading` checkout at `docs/venue-template/` (Spec 34, section 7), together with
`scripts/render_venue_template.py`.

This repository ships **live halves only**, so render the `live` mode:

```bash
python scripts/render_venue_template.py --mode live --venue <id> --out /tmp/<id>
```

`--mode live` emits one self-contained half that declares `environments=(LIVE,)`, imports the
`<V>Base` and the `wire` mapping, keeps the base's complete `hosts` and
`sandbox_headers` (C14), declares `base_urls[LIVE]` and `contract_revision = 2`. Copy the result
to `src/vector_trading_connectors/<id>/`, import the base and the
mapping from the copy `.._<id>` of `shared/<id>/`, then follow `docs/ADD_A_CONNECTOR.md`.

The half's capabilities are the declaration in `venue.toml`'s `[capabilities]` table, including
`supports_quote`: `true` when the venue publishes a touch that the shared base serves with `quote()`,
`false` when it publishes none (SSI). A render must carry every key of that table; when it omits
one, set it on the half and keep it equal to the core half's, because `describe_all()` refuses
halves that disagree on a capability. `pytest -q -k "quote and live"` proves each live half's flag
against the touch it actually serves.

A render is a starting point: a real venue needs its `ContractCase`, its venue tests and a
truthful host table. Never keep a second copy of `wire.py`, the parsers or the error table here;
the
mapping is written once, in `shared/<id>/` at the root of the repository, and `make vendor` copies it.
