---
kind: dataset
title: "Yahoo Finance market data"
summary: "Global stocks, ETFs, indices, FX and crypto bars from Yahoo Finance's unofficial chart address; no key and no login."
tags: [global, yahoo, ohlcv]
license: MIT
support_url: https://github.com/EquitySI/vth-community/issues
changelog:
  "0.1.0": |-
    The first version in the community catalog. The code is that of the source `yahoo` in the vth core, so the bars are
    the same and a dataset already downloaded from it stays as it is.
---

Yahoo Finance market data is a data source for vth, id `yahoo`: historical bars of any ticker that Yahoo knows, such as
`AAPL`, `^GSPC`, `EURUSD=X` or `BTC-USD`.

**The addresses it reads are not an official API.** Yahoo may limit, change or close them at any time. Check Yahoo's
terms before you rely on this source.

- One market, `global`. Search by name, or type the ticker.
- Prices are as Yahoo quotes them: adjusted for splits, not for dividends.
- A daily bar ends at 00:00 UTC of the next day, so that symbols of different exchanges line up.
- Minute bars go back about 7 days. vth makes larger minute sizes from the 1m bars.

## Install

```sh
vth plugins install equitysi/yahoo-market-data
```

The source id stays `yahoo`, so your datasets and recipes need no change. `vth sources list` shows the source. While
your version of vth still has a source `yahoo` of its own, this package takes its place.

## What it sends

It sends GET requests with no key: the symbols, the bar size and the time range you ask for to
`query1.finance.yahoo.com`, and the text you type in the symbol search to `query2.finance.yahoo.com`. It reaches no other
host.
