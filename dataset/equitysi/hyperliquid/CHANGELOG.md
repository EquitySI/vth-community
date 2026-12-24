# Changelog

One section per released version, newest first.

## Unreleased

- Declares `adjusted = false` in `[tool.vth]`: crypto prices have no splits or dividends to
  adjust for (PLG-40).
- Adds `tests/fixtures/check.json`, recorded from its own test handler, so the core's frame
  check runs the source offline (PLG-40).
- Types its retry hook with a Protocol instead of an httpx import, which the core's network
  check reads as network use; what it requests is unchanged (PLG-40).

## 0.1.0

The first version in the community catalog: the source left the vth core with its code and
tests (COM-09; the source id `hyperliquid`, host api.hyperliquid.xyz). A dataset already downloaded from `hyperliquid` stays readable without
this package; installing it restores refresh and new downloads.
