# Changelog

One section per released version, newest first.

## Unreleased

- Declares `adjusted = false` in `[tool.vth]`: crypto prices have no splits or dividends to
  adjust for (PLG-40).
- Its tests read the two public pool addresses from `tests/fixtures/`, where the core's
  secret check lets a long public value through (PLG-40).

## 0.1.0

The first version in the community catalog: the source left the vth core with its code and
tests (COM-09; the source id `dex`, host api.geckoterminal.com). A dataset already downloaded from `dex` stays readable without
this package; installing it restores refresh and new downloads.
