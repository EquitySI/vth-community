---
kind: dataset
title: "DEX data source"
summary: "OHLCV bars of decentralised exchange liquidity pools from the public GeckoTerminal API; no key and no login."
tags: [crypto, defi, ohlcv]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "DEX data source cover: the markets it serves and the one host it reaches"}
screenshots:
  - {file: assets/shot-1.webp, alt: "Download new data with the DEX pools source chosen: its markets and notes"}
  - {file: assets/shot-2.webp, alt: "DEX pools chosen with 1m bars: the notes on the 180-day history and the rate limit"}
changelog:
  "Unreleased": |-
    - Declares `adjusted = false` in `[tool.vth]`: crypto prices have no splits or dividends to
      adjust for (PLG-40).
    - Its tests read the two public pool addresses from `tests/fixtures/`, where the core's
      secret check lets a long public value through (PLG-40).
  "0.1.0": |-
    The first version in the community catalog: the source left the vth core with its code and
    tests (COM-09; the source id `dex`, host api.geckoterminal.com). A dataset already downloaded from `dex` stays readable without
    this package; installing it restores refresh and new downloads.
---

DEX pools is a data source for vth, id `dex`: historical OHLCV bars of DEX liquidity pools, as GeckoTerminal aggregates them.

It reads public market data only: no key, no login, no account. It reaches api.geckoterminal.com and
nothing else, and sends there the network, the pool addresses you ask for and the time range.

Markets: pools (a pool is named by its network and address).

After `vth plugins install equitysi.dex`, `vth sources list` lists `dex` and the Datasets
page offers it in a new download. A download runs the core's own download job: the core checks
the request, pages through the history with retries and a rate limit, and writes a dataset in the
core's format (UTC bar end, symbol, open, high, low, close, volume). A dataset already downloaded
from `dex` stays readable if the package is removed; refresh and new downloads need it.

Prices are in USD. GeckoTerminal's public API keeps a limited history and limits the request rate strictly, so a long 1m download is slow; an older start date is clamped. Volume is in base tokens, estimated from the vendor's USD volume.

It was part of the vth core and moved to this repository (COM-09). Its tests replay recorded
answers and never open a socket. It places no order and reads no account.
