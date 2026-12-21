---
kind: dataset
title: "VN30 futures basis, 1 minute"
summary: "1-minute bars of the VN30F1M and VN30F2M futures and of the VN30 index from 2024, for the basis; from DNSE."
tags: [vietnam, futures, vn30, basis, intraday]
license: Proprietary
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "VN30 basis cover: VN30F1M, VN30F2M and the VN30 index at 1m from 2024, one host"}
screenshots:
  - {file: assets/shot-1.webp, alt: "VN30F1M one-minute candles from the vn30-basis-1m dataset on its Chart tab"}
  - {file: assets/shot-2.webp, alt: "The vn30-basis-1m dataset's rows with its facts: a panel of dnse futures and index"}
changelog:
  "1.0.0": |-
    The first version: DNSE futures VN30F1M and VN30F2M and the index VN30, 1m bars from 2024-01-01.
---

VN30 futures basis, 1 minute, is a dataset recipe for vth: 1-minute OHLCV bars of the two
nearest VN30 index futures (VN30F1M and VN30F2M, continuous contracts) and of the VN30 index
itself, from 2024-01-01 to today, in one dataset: what you need to study the basis between the
futures and the index.

Source: the core's `dnse` source, two requests at the same interval: market `futures` (VN30F1M,
VN30F2M) and market `index` (VN30). The dataset is a panel of the two venues.

Units differ, by the core's rule: the futures are scaled by 100,000, so a futures price is the
value of one contract in VND, while the index stays in points. To compare them, divide a futures
price by 100,000 first. A continuous contract rolls from one month to the next, so the basis
can jump at each roll. The index is data only: it cannot be traded. Backtest the futures with the
built-in profile vn_futures_vn30.

It is large: about 240 bars a day for VN30F1M and the index, fewer for the thinner VN30F2M, so
expect several hundred thousand rows (about 450,000 at the end of 2026).

How it runs: `vth plugins install equitysi/vn30-basis-1m` reads this recipe, checks it and runs the
core's own download job (the one behind `vth data download` and the Datasets page) into the
dataset `vn30-basis-1m`. The core refuses a recipe that names a host other than the one it knows for
the source. The recipe starts no live feed. No key, no login and no account
is needed.

What it sends: the symbols, the interval and the date range, to the DNSE price board's chart API. No account data, no dataset contents and no token.
