---
kind: dataset
title: "Bybit data source"
summary: "Bybit spot and USDT linear perpetual OHLCV bars from Bybit's public v5 market API; no key and no login."
tags: [crypto, bybit, ohlcv]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "Bybit data source cover: the markets it serves and the one host it reaches"}
screenshots:
  - {file: assets/shot-1.webp, alt: "Download new data with the Bybit source chosen: its markets and notes"}
  - {file: assets/shot-2.webp, alt: "Bybit USDT perpetuals chosen with three typed tickers, ready to download"}
changelog:
  "Unreleased": |-
    - Declares `adjusted = false` in `[tool.vth]`: crypto prices have no splits or dividends to
      adjust for (PLG-40).
    - Adds `tests/fixtures/check.json`, recorded from its own test handler, so the core's frame
      check runs the source offline (PLG-40).
  "0.1.0": |-
    The first version in the community catalog: the source left the vth core with its code and
    tests (COM-09; the source id `bybit`, host api.bybit.com). A dataset already downloaded from `bybit` stays readable without
    this package; installing it restores refresh and new downloads.
---

Bybit is a data source for vth, id `bybit`: historical OHLCV bars of Bybit spot pairs and USDT linear perpetuals.

It reads public market data only: no key, no login, no account. It reaches api.bybit.com and
nothing else, and sends there the category, the symbols you ask for and the time range.

Markets: spot-usdt (spot pairs quoted in USDT) and perp-usdt (USDT linear perpetuals).

After `vth plugins install equitysi.bybit`, `vth sources list` lists `bybit` and the Datasets
page offers it in a new download. A download runs the core's own download job: the core checks
the request, pages through the history with retries and a rate limit, and writes a dataset in the
core's format (UTC bar end, symbol, open, high, low, close, volume). A dataset already downloaded
from `bybit` stays readable if the package is removed; refresh and new downloads need it.

Prices are in USDT. Spot and perpetuals share symbols such as BTCUSDT; a panel names the perpetual BTCUSDT.PERP.

It was part of the vth core and moved to this repository (COM-09). Its tests replay recorded
answers and never open a socket. It places no order and reads no account.
