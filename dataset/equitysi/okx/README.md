---
kind: dataset
title: "OKX data source"
summary: "OKX spot and USDT perpetual swap OHLCV bars from OKX's public market-data API; no key and no login."
tags: [crypto, okx, ohlcv]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "OKX data source cover: the markets it serves and the one host it reaches"}
screenshots:
  - {file: assets/shot-1.webp, alt: "Download new data with the OKX source chosen: its markets and notes"}
  - {file: assets/shot-2.webp, alt: "OKX perpetual swaps chosen with three typed tickers, ready to download"}
changelog:
  "Unreleased": |-
    - Declares `adjusted = false` in `[tool.vth]`: crypto prices have no splits or dividends to
      adjust for (PLG-40).
    - Adds `tests/fixtures/check.json`, recorded from its own test handler, so the core's frame
      check runs the source offline (PLG-40).
  "0.1.0": |-
    The first version in the community catalog: the source left the vth core with its code and
    tests (COM-09; the source id `okx`, host www.okx.com). A dataset already downloaded from `okx` stays readable without
    this package; installing it restores refresh and new downloads.
---

OKX is a data source for vth, id `okx`: historical OHLCV bars of OKX spot pairs and USDT-margined perpetual swaps.

It reads public market data only: no key, no login, no account. It reaches www.okx.com and
nothing else, and sends there the instrument type, the symbols you ask for and the time range.

Markets: spot-usdt (spot pairs quoted in USDT) and perp-usdt (USDT perpetual swaps).

After `vth plugins install equitysi.okx`, `vth sources list` lists `okx` and the Datasets
page offers it in a new download. A download runs the core's own download job: the core checks
the request, pages through the history with retries and a rate limit, and writes a dataset in the
core's format (UTC bar end, symbol, open, high, low, close, volume). A dataset already downloaded
from `okx` stays readable if the package is removed; refresh and new downloads need it.

Prices are in USDT. Daily bars use OKX's 1Dutc bars, so a bar ends at 00:00 UTC. Old candles come from OKX's history endpoint and recent ones from its current one.

It was part of the vth core and moved to this repository (COM-09). Its tests replay recorded
answers and never open a socket. It places no order and reads no account.
