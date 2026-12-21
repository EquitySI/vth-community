---
kind: dataset
title: "Hyperliquid data source"
summary: "Hyperliquid perpetual and spot OHLCV bars from the public Info API; no key, no wallet and no login."
tags: [crypto, hyperliquid, ohlcv]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "Hyperliquid data source cover: the markets it serves and the one host it reaches"}
screenshots:
  - {file: assets/shot-1.webp, alt: "Download new data with the Hyperliquid source chosen: its markets and notes"}
  - {file: assets/shot-2.webp, alt: "Hyperliquid perpetuals chosen with BTC, ETH and SOL typed, ready to download"}
changelog:
  "Unreleased": |-
    - Declares `adjusted = false` in `[tool.vth]`: crypto prices have no splits or dividends to
      adjust for (PLG-40).
    - Adds `tests/fixtures/check.json`, recorded from its own test handler, so the core's frame
      check runs the source offline (PLG-40).
    - Types its retry hook with a Protocol instead of an httpx import, which the core's network
      check reads as network use; what it requests is unchanged (PLG-40).
  "0.1.0": |-
    The first version in the community catalog: the source left the vth core with its code and
    tests (COM-09; the source id `hyperliquid`, host api.hyperliquid.xyz). A dataset already downloaded from `hyperliquid` stays readable without
    this package; installing it restores refresh and new downloads.
---

Hyperliquid is a data source for vth, id `hyperliquid`: historical OHLCV bars of Hyperliquid perpetuals and spot pairs.

It reads public market data only: no key, no login, no account. It reaches api.hyperliquid.xyz and
nothing else, and sends there the coins you ask for, the interval and the time range.

Markets: perp-usdc (perpetuals) and spot-usdc (spot pairs).

After `vth plugins install equitysi.hyperliquid`, `vth sources list` lists `hyperliquid` and the Datasets
page offers it in a new download. A download runs the core's own download job: the core checks
the request, pages through the history with retries and a rate limit, and writes a dataset in the
core's format (UTC bar end, symbol, open, high, low, close, volume). A dataset already downloaded
from `hyperliquid` stays readable if the package is removed; refresh and new downloads need it.

Prices are in USDC. Hyperliquid keeps up to 5,000 candles per coin and interval (about 3.5 days of 1m bars); an older start date is clamped.

It was part of the vth core and moved to this repository (COM-09). Its tests replay recorded
answers and never open a socket. It places no order and reads no account.
