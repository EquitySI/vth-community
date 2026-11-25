# Venue template: core is the source

This directory is a pointer, not a copy. The one template for both halves lives in a
`vector-trading` checkout at `docs/venue-template/` (Spec 34, section 7), together with
`scripts/render_venue_template.py`.

This repository ships **live halves only**, so render the `live` mode:

```bash
python scripts/render_venue_template.py --mode live --venue <id> --out /tmp/<id>
```

`--mode live` emits one self-contained half that declares `environments=(LIVE,)`, imports the
core `<V>Base` and the core `wire` mapping, keeps the base's complete `hosts` and
`sandbox_headers` (C14), declares `base_urls[LIVE]` and `contract_revision = 2`. Copy the result
into `vector_trading_connectors/<id>/`, then follow `docs/ADD_A_CONNECTOR.md`.

A render is a starting point: a real venue needs its `ContractCase`, its venue tests and a
truthful host table. Never keep a second copy of `wire.py`, the parsers or the error table here;
the mapping is written once, in core.
