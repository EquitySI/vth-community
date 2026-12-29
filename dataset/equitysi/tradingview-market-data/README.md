---
kind: dataset
title: "TradingView market data"
summary: "Recent bars of global stocks, futures, FX and crypto from TradingView's unofficial quote scanner; no key and no login."
tags: [global, tradingview, ohlcv]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "0.1.0": |-
    The first version in the community catalog. The code is that of the source `tradingview` in the vth core, so the bars are
    the same and a dataset already downloaded from it stays as it is.
---

TradingView market data is a data source for vth, id `tradingview`: the most recent bars of a symbol typed as
`EXCHANGE:TICKER`, such as `NASDAQ:AAPL`, `BINANCE:BTCUSDT` or `HOSE:VNM`.

**The address it reads is not an official API.** TradingView may limit, change or close it at any time. Check
TradingView's terms before you rely on this source.

- One market, `global`. There is no symbol list or search: type the symbol.
- Recent bars only: the last three daily bars, and the latest bar of a minute size. It is not a source for a long
  history.
- TradingView does not say whether its bars are adjusted for splits and dividends.
- Quotes are delayed where the exchange requires it, often by 15 minutes.

## Install

```sh
vth plugins install equitysi/tradingview-market-data
```

The source id stays `tradingview`, so your datasets and recipes need no change. `vth sources list` shows the source. While
your version of vth still has a source `tradingview` of its own, this package takes its place.

## What it sends

It sends one POST request a symbol to `scanner.tradingview.com`, with no key: the symbol and the names of the columns it
wants. It reaches no other host.
