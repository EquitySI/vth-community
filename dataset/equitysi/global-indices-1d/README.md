---
kind: dataset
title: "Global indices, daily"
summary: "Daily bars of the S&P 500, Nasdaq-100, VIX and EUR/USD from 2010, from Yahoo Finance's chart API; data only."
tags: [indices, fx, yahoo, daily]
license: Proprietary
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "Global indices cover: ^GSPC, ^NDX, ^VIX and EURUSD=X, 1d bars from 2010, one host"}
screenshots:
  - {file: assets/shot-1.webp, alt: "S&P 500 (^GSPC) daily candles from the global-indices-1d dataset on its Chart tab"}
  - {file: assets/shot-2.webp, alt: "The global-indices-1d dataset's rows with its facts: 4 symbols from 2010"}
changelog:
  "1.0.0": |-
    The first version: Yahoo's ^GSPC, ^NDX, ^VIX and EURUSD=X, 1d bars from 2010-01-01.
---

Global indices, daily, is a dataset recipe for vth: daily OHLCV bars of four benchmarks from
2010-01-01 to today: the S&P 500 (^GSPC), the Nasdaq-100 (^NDX), the CBOE volatility index
(^VIX) and the euro in US dollars (EURUSD=X).

Source: the core's `yahoo` source, market `global`, interval 1d, through Yahoo Finance's chart
API (query1.finance.yahoo.com). Prices are as Yahoo quotes them: the indices in points, EUR/USD
in dollars per euro. Yahoo reports no volume for the VIX and EUR/USD, so their volume is zero.
A daily bar is stamped at its end, 00:00 UTC after its day.

Use it as a benchmark, a regime signal or a hedge reference beside another dataset: the indices
themselves cannot be traded. The data is Yahoo's: check Yahoo's terms of use before you
redistribute it.

How it runs: `vth plugins install equitysi/global-indices-1d` reads this recipe, checks it and runs the
core's own download job (the one behind `vth data download` and the Datasets page) into the
dataset `global-indices-1d`. The core refuses a recipe that names a host other than the one it knows for
the source. The recipe starts no live feed. No key, no login and no account
is needed.

What it sends: the symbols, the interval and the date range, to Yahoo Finance's chart API. No account data, no dataset contents and no token.
