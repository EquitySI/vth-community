---
kind: dataset
title: "Crypto majors, daily"
summary: "Daily OHLCV bars of 20 large USDT spot pairs on Binance from 2019, from Binance's public market data; no key."
tags: [crypto, binance, spot, daily]
license: Proprietary
support_url: https://github.com/EquitySI/vth-community/issues
cover: {file: assets/cover.webp, alt: "Crypto majors cover: 20 Binance USDT spot pairs, 1d bars from 2019, one host"}
screenshots:
  - {file: assets/shot-1.webp, alt: "BTCUSDT daily candles from the crypto-majors-1d dataset on its Chart tab"}
  - {file: assets/shot-2.webp, alt: "The crypto-majors-1d dataset's rows with its facts: 20 symbols, first and last bar"}
changelog:
  "1.0.0": |-
    The first version: 20 Binance USDT spot pairs, 1d bars from 2019-01-01.
---

Crypto majors, daily, is a dataset recipe for vth: daily OHLCV bars of 20 large USDT spot pairs
on Binance, from 2019-01-01 (or the day each was listed) to today: BTC, ETH, BNB, XRP, ADA,
SOL, DOGE, TRX, LTC, LINK, DOT, AVAX, BCH, XLM, ATOM, ETC, UNI, FIL, NEAR and AAVE, each against
USDT.

Source: the core's `binance` source, market `spot-usdt`, interval 1d, through Binance's public
market-data host (data-api.binance.vision). Prices and volume are in USDT and the base asset;
crypto has no splits or dividends to adjust for. A daily bar is stamped at its end, 00:00 UTC. Backtest it with
the built-in profile binance_spot.

The list is fixed and was chosen in 2026 among pairs that are large today, so a study over it
has survivorship bias: pairs that shrank or were delisted since 2019 are not in it.

How it runs: `vth plugins install equitysi/crypto-majors-1d` reads this recipe, checks it and runs the
core's own download job (the one behind `vth data download` and the Datasets page) into the
dataset `crypto-majors-1d`. The core refuses a recipe that names a host other than the one it knows for
the source. The recipe starts no live feed. No key, no login and no account
is needed.

What it sends: the symbols, the interval and the date range, to Binance's public market-data mirror. No account data, no dataset contents and no token.
