---
kind: dataset
title: "Vietnam SSI data source"
summary: "Vietnamese stocks, ETFs, VN30 futures and indices from the public SSI iboard API; no key and no login."
tags: [vietnam, stocks, ohlcv]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "Vietnam SSI data source cover: the markets it serves and the one host it reaches"}
screenshots:
  - {file: assets/shot-1.webp, alt: "Download new data with the Vietnam (SSI iboard) source chosen: its markets and notes"}
  - {file: assets/shot-2.webp, alt: "VN30 futures chosen with VN30F1M and VN30F2M ticked and the price scale of 100,000"}
changelog:
  "0.1.0": |-
    The first version in the community catalog: the source left the vth core with its code and
    tests (COM-09; the source id `vietnam`, host iboard-api.ssi.com.vn and iboard-query.ssi.com.vn). A dataset already downloaded from `vietnam` stays readable without
    this package; installing it restores refresh and new downloads.
---

Vietnam (SSI iboard) is a data source for vth, id `vietnam`: historical OHLCV bars of Vietnamese stocks, ETFs, VN30 index futures and indices from the SSI iboard price board.

It reads public market data only: no key, no login, no account. It reaches iboard-api.ssi.com.vn and iboard-query.ssi.com.vn and
nothing else, and sends there the symbols you ask for, the interval and the time range.

Markets: hose, hnx and upcom (stocks), etf, futures (VN30 index futures) and index.

After `vth plugins install equitysi.vietnam-ssi`, `vth sources list` lists `vietnam` and the Datasets
page offers it in a new download. A download runs the core's own download job: the core checks
the request, pages through the history with retries and a rate limit, and writes a dataset in the
core's format (UTC bar end, symbol, open, high, low, close, volume). A dataset already downloaded
from `vietnam` stays readable if the package is removed; refresh and new downloads need it.

Prices are converted from thousand VND to VND. Futures are continuous contracts scaled by 100,000, so one contract is its value in VND; indices are data only. Pair a stock dataset with the built-in profile of its exchange (vn_stock_hose, vn_stock_hnx, vn_stock_upcom) and a futures dataset with vn_futures_vn30.

It was part of the vth core and moved to this repository (COM-09). Its tests replay recorded
answers and never open a socket. It places no order and reads no account.
