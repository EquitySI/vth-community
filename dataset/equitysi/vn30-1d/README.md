---
kind: dataset
title: "VN30 stocks, daily"
summary: "Daily OHLCV bars of the VN30 stocks on HOSE from 2015, from the DNSE price board; a recipe the core downloads."
tags: [vietnam, stocks, vn30, daily]
license: Proprietary
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "VN30 daily cover: the DNSE source, the VN30 group, 1d bars from 2015 and the one host"}
screenshots:
  - {file: assets/shot-1.webp, alt: "FPT daily candles from the vn30-1d dataset on its Chart tab, 2015 to 2026"}
  - {file: assets/shot-2.webp, alt: "The vn30-1d dataset's rows with its facts: 30 symbols, first and last bar, size"}
changelog:
  "1.0.0": |-
    The first version: the VN30 group of DNSE's hose market, 1d bars from 2015-01-01.
---

VN30 stocks, daily, is a dataset recipe for vth: daily OHLCV bars of the stocks of the VN30
index (the 30 largest and most liquid stocks of the Ho Chi Minh Stock Exchange), from 2015-01-01
to today.

Source: the core's `dnse` source, market `hose`, group `VN30`, interval 1d. The group is read
from DNSE when the recipe runs, so the dataset holds the members of today, back to 2015 (or to
the day each was listed). A study over it has survivorship bias: stocks that left the index are
not in it.

Prices are in VND (DNSE quotes thousands; the core converts them). DNSE does not document
whether its history is adjusted for splits and stock dividends; compare a few bars with another
source before you rely on raw price levels. A bar ends at the close of the session. Backtest it
with the built-in profile vn_stock_hose.

How it runs: `vth plugins install equitysi/vn30-1d` reads this recipe, checks it and runs the
core's own download job (the one behind `vth data download` and the Datasets page) into the
dataset `vn30-1d`. The core refuses a recipe that names a host other than the one it knows for
the source. The recipe starts no live feed. No key, no login and no account
is needed.

What it sends: the symbols, the interval and the date range, to the DNSE price board's chart API. No account data, no dataset contents and no token.
